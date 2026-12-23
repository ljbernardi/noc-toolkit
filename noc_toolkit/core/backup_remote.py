"""Envio dos backups para um servidor externo: FTP (com ou sem TLS), SFTP, SCP ou Amazon S3 (e compatíveis).

Configuração em ``backup.remote`` do settings.yaml; senhas e chaves de acesso só no .env (nomes em ``*_env``).
SFTP/SCP conferem a host key do servidor no known_hosts do toolkit (nunca aceitam chave desconhecida sozinhos).
FTPS confere o certificado do servidor: pela cadeia de CAs (do sistema ou ``ca_file``) e pelo nome, ou pela
fingerprint SHA-256 fixada em ``tls_fingerprint`` (certificado autoassinado), no canal de controle e no de dados.
O arquivo é enviado com nome temporário e renomeado no fim (FTP/SFTP), para um envio interrompido não parecer
um backup completo. Retenção remota (``keep``) só apaga backups automáticos (``*_automatico.tar.gz``).
"""
from __future__ import annotations

from .i18n import N_

import datetime as _dt
import hashlib
import os
import hmac
import posixpath
import re
import socket
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from .i18n import gettext as _

PROTOCOLS = {"ftp": "FTP", "sftp": "SFTP", "scp": "SCP", "s3": N_("Amazon S3 (ou compatível)")}
DEFAULT_PORT = {"ftp": 21, "sftp": 22, "scp": 22, "s3": 443}
AUTO_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}_automatico\.tar\.gz(?:\.enc)?$")
# qualquer backup do toolkit no destino (para listar e restaurar), cifrado ou não
REMOTE_NAME_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}(?:_[a-z0-9-]{1,40})?\.tar\.gz(?:\.enc)?$")
PASSWORD_ENV = "NOC_BACKUP_REMOTE_PASSWORD"
S3_ACCESS_ENV = "NOC_BACKUP_S3_ACCESS_KEY"
S3_SECRET_ENV = "NOC_BACKUP_S3_SECRET_KEY"

REMOTE_DEFAULTS: dict[str, Any] = {
    "enabled": False, "protocol": "sftp", "host": "", "port": 0, "username": "", "password_env": PASSWORD_ENV,
    "key_file": "", "path": "noc-toolkit", "tls": True, "tls_verify": True, "tls_fingerprint": "", "ca_file": "",
    "passive": True, "keep": 0, "timeout": 60,
    "bucket": "", "region": "us-east-1", "endpoint": "", "allow_http": False, "access_key_env": S3_ACCESS_ENV,
    "secret_key_env": S3_SECRET_ENV, "encrypt": "auto",
}


class RemoteError(Exception):
    pass


class UnknownHostKey(RemoteError):
    def __init__(self, host: str, port: int, key: Any, fingerprint: str) -> None:
        super().__init__(_("host key de {host}:{port} desconhecida ({get_name} {fingerprint}); confira a fingerprint com o administrador do servidor e use 'Confiar nesta chave'", host=host, port=port, get_name=key.get_name(), fingerprint=fingerprint))
        self.host, self.port, self.key, self.fingerprint = host, port, key, fingerprint


class UnknownCert(RemoteError):
    """FTPS: o certificado não passou na verificação pela cadeia de CAs (ex.: autoassinado)."""

    def __init__(self, host: str, port: int, fingerprint: str, reason: str) -> None:
        super().__init__(_("certificado TLS de {host}:{port} não confere ({reason}); fingerprint {fingerprint} — confira com o administrador do servidor e use 'Confiar neste certificado'", host=host, port=port, reason=reason, fingerprint=fingerprint))
        self.host, self.port, self.fingerprint, self.reason = host, port, fingerprint, reason


TLS_FP_RE = re.compile(r"^(?:sha256:)?(?:[0-9a-f]{2}:?){32}$", re.I)


def norm_fingerprint(value: Any) -> str:
    """Fingerprint SHA-256 de certificado em hex minúsculo sem separador ('' se vazia; ValueError se inválida).
    Aceita 'SHA256:AA:BB:...' (openssl x509 -fingerprint -sha256), com ou sem ':'."""
    v = str(value or "").strip()
    if not v:
        return ""
    if not TLS_FP_RE.match(v):
        raise ValueError(_("fingerprint do certificado inválida (SHA-256: 64 dígitos hexadecimais)"))
    v = v.lower().removeprefix("sha256:").replace(":", "")
    if len(v) != 64:
        raise ValueError(_("fingerprint do certificado inválida (SHA-256: 64 dígitos hexadecimais)"))
    return v


def show_fingerprint(hex64: str) -> str:
    """Formato do openssl: SHA256:AA:BB:..."""
    return "SHA256:" + ":".join(hex64[i:i + 2] for i in range(0, len(hex64), 2)).upper()


def config(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(REMOTE_DEFAULTS)
    cfg.update({k: v for k, v in (((settings.get("backup") or {}).get("remote")) or {}).items() if v is not None})
    cfg["protocol"] = str(cfg.get("protocol") or "sftp").lower()
    cfg["port"] = int(cfg.get("port") or 0) or DEFAULT_PORT.get(cfg["protocol"], 22)
    cfg["keep"] = max(0, int(cfg.get("keep") or 0))
    cfg["timeout"] = max(5, int(cfg.get("timeout") or 60))
    e = cfg.get("encrypt", "auto")
    if not isinstance(e, bool):
        txt = str(e).strip().lower()
        e = True if txt in ("true", "1", "yes", "sim") else False if txt in ("false", "0", "no", "nao", "não") \
            else "auto"
    cfg["encrypt"] = e
    cfg["tls_verify"] = cfg.get("tls_verify") is not False
    cfg["allow_http"] = cfg.get("allow_http") is True
    cfg["ca_file"] = str(cfg.get("ca_file") or "")
    try:
        cfg["tls_fingerprint"] = norm_fingerprint(cfg.get("tls_fingerprint"))
    except ValueError:
        cfg["tls_fingerprint"] = "!"          # inválida: problems() aponta e nada conecta
    return cfg


def will_encrypt(cfg: dict[str, Any], env: dict[str, str]) -> bool:
    """Cifra no envio? true: sempre (sem senha = erro); false: nunca; auto (padrão): sempre que houver senha."""
    from .backup_crypt import PASSWORD_ENV as ENC_ENV
    if cfg.get("encrypt") == "auto":
        return len(env.get(ENC_ENV) or "") >= 12
    return bool(cfg.get("encrypt"))


def warnings(cfg: dict[str, Any], env: dict[str, str]) -> list[str]:
    """Riscos da configuração do envio (não impedem o envio)."""
    out = []
    if not will_encrypt(cfg, env):
        out.append(_("os backups saem do servidor SEM criptografia (levam o .env com as senhas dos equipamentos e as chaves SSH): gere a senha de criptografia e deixe 'Cifrar antes de enviar' marcado"))
    if cfg["protocol"] == "ftp" and not cfg.get("tls"):
        out.append(_("FTP sem TLS: usuário, senha e o arquivo passam em texto claro — marque 'FTP com TLS' ou use SFTP"))
    if cfg["protocol"] == "ftp" and cfg.get("tls") and not cfg.get("tls_verify") and not cfg.get("tls_fingerprint"):
        out.append(_("FTPS sem conferir o certificado: quem estiver no caminho pode se passar pelo servidor (pega a senha e troca os backups) — ligue 'Conferir o certificado' ou fixe a fingerprint"))
    if cfg["protocol"] == "s3" and str(cfg.get("endpoint") or "").lower().startswith("http://") and cfg["allow_http"]:
        out.append(_("endpoint S3 por http:// liberado (backup.remote.allow_http: true): chaves assinadas e o arquivo passam sem TLS — só para laboratório; em produção use https://"))
    return out


def http_blocked(cfg: dict[str, Any]) -> bool:
    """Endpoint S3 por http:// sem a liberação explícita (backup.remote.allow_http: true)."""
    return cfg.get("protocol") == "s3" and str(cfg.get("endpoint") or "").strip().lower().startswith("http://") \
        and not cfg.get("allow_http")


HTTP_BLOCKED_MSG = (N_("endpoint S3 por http:// bloqueado: sem TLS, quem estiver no caminho lê e troca os backups. Use https://. Só em laboratório: backup.remote.allow_http: true"))


def problems(cfg: dict[str, Any], env: dict[str, str]) -> list[str]:
    """O que falta para enviar (sem conectar)."""
    from .backup_crypt import PASSWORD_ENV as ENC_ENV
    p = cfg["protocol"]
    out = []
    if p not in PROTOCOLS:
        return [_("protocolo '{p}' inválido (use {protocols})", p=p, protocols=', '.join(PROTOCOLS))]
    if cfg.get("encrypt") is True and len(env.get(ENC_ENV) or "") < 12:
        out.append(_("criptografia ligada sem senha (.env: {enc_env}, mínimo 12 caracteres)", enc_env=ENC_ENV))
    if p == "s3":
        if not cfg.get("bucket"):
            out.append(_("informe o bucket"))
        if not env.get(str(cfg.get("access_key_env") or "")) or not env.get(str(cfg.get("secret_key_env") or "")):
            out.append(_("grave a access key e a secret key (.env: {access}, {secret})",
                         access=cfg.get("access_key_env"), secret=cfg.get("secret_key_env")))
        if http_blocked(cfg):
            out.append(_(HTTP_BLOCKED_MSG))
        return out
    if not cfg.get("host"):
        out.append(_("informe o servidor"))
    if not cfg.get("username"):
        out.append(_("informe o usuário"))
    has_pw = bool(env.get(str(cfg.get("password_env") or "")))
    if p == "ftp" and not has_pw:
        out.append(_("grave a senha (.env: {password_env})", password_env=cfg.get('password_env')))
    if p == "ftp" and cfg.get("tls_fingerprint") == "!":
        out.append(_("tls_fingerprint inválida (SHA-256 do certificado: 64 dígitos hexadecimais)"))
    if p == "ftp" and cfg.get("tls") and cfg.get("ca_file") and \
            not Path(str(cfg["ca_file"])).expanduser().is_file():
        out.append(_("ca_file {ca_file} não encontrado", ca_file=cfg['ca_file']))
    if p in ("sftp", "scp") and not has_pw and not cfg.get("key_file"):
        out.append(_("grave a senha ou informe a chave SSH"))
    if cfg.get("key_file") and not Path(str(cfg["key_file"])).expanduser().is_file():
        out.append(_("chave SSH {key_file} não encontrada", key_file=cfg['key_file']))
    return out


def describe(cfg: dict[str, Any]) -> str:
    p = cfg["protocol"]
    if p == "s3":
        where = cfg.get("endpoint") or _("região {region}", region=cfg.get('region'))
        return f"S3 s3://{cfg.get('bucket')}/{_s3_prefix(cfg)} ({where})"
    return f"{PROTOCOLS.get(p, p)} {cfg.get('username')}@{cfg.get('host')}:{cfg.get('port')}{_rdir(cfg)}"


def _rdir(cfg: dict[str, Any]) -> str:
    """Pasta remota: absoluta (/backups) ou relativa à pasta inicial do usuário (backups/noc)."""
    return str(cfg.get("path") or "").strip().rstrip("/")


# ------------------------------------------------------------------------------------------------- interface
@dataclass
class Result:
    location: str
    pruned: list[str]
    prune_note: str = ""
    encrypted: bool = False


def send(path: Path, cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any] | None = None,
         progress: Callable[[str], None] | None = None) -> Result:
    """Envia `path` e aplica a retenção remota. Levanta RemoteError com a causa em português."""
    bad = problems(cfg, env)
    if bad:
        raise RemoteError("; ".join(bad))
    if will_encrypt(cfg, env) and not path.name.endswith(".enc"):
        import tempfile

        from .backup_crypt import PASSWORD_ENV as ENC_ENV, CryptError, encrypt_file
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".enviar-") as td:
            enc = Path(td) / (path.name + ".enc")
            try:
                encrypt_file(path, enc, env[ENC_ENV])
            except (CryptError, OSError) as exc:
                raise RemoteError(_("não consegui cifrar o backup: {exc}", exc=exc)) from exc
            res = send(enc, dict(cfg, encrypt=False), env, ssh_cfg, progress)
            res.encrypted = True
            return res
    p = cfg["protocol"]
    try:
        if p == "ftp":
            return _ftp(path, cfg, env)
        if p in ("sftp", "scp"):
            return _ssh(path, cfg, env, ssh_cfg or {}, scp=(p == "scp"))
        return _s3_send(path, cfg, env)
    except RemoteError:
        raise
    except (OSError, EOFError) as exc:
        raise RemoteError(_("falha de rede com {s3}: {exc}", s3=cfg.get('host') or cfg.get('endpoint') or 's3', exc=exc)) from exc
    except Exception as exc:  # noqa: BLE001 — erro de biblioteca (ftplib/paramiko) vira mensagem
        raise RemoteError(f"{type(exc).__name__}: {exc}") from exc


def test(cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any] | None = None,
         tmp_dir: Path | None = None) -> str:
    """Envia e apaga um arquivo pequeno para conferir acesso, pasta e permissão de escrita."""
    import tempfile
    with tempfile.TemporaryDirectory(dir=tmp_dir) as td:
        f = Path(td) / f"noc-toolkit-teste_{_dt.datetime.now():%Y%m%d_%H%M%S}.txt"
        f.write_text("teste de envio do NOC Automation Toolkit; pode apagar\n")
        c = dict(cfg, keep=0)
        res = send(f, c, env, ssh_cfg)
        try:
            _delete_one(c, env, ssh_cfg or {}, posixpath.basename(res.location))
            return (_("envio e remoção de um arquivo de teste em {location} OK", location=res.location)
                    + (_(" (cifrado com AES-256-GCM)") if res.encrypted else ""))
        except Exception as exc:  # noqa: BLE001
            return (_("envio OK em {location}, mas não consegui apagar o arquivo de teste {f} ({exc}); apague à mão", location=res.location, f=f.name, exc=exc))


def _prune(keep: int, lister: Callable[[], list[str]], deleter: Callable[[str], Any]) -> tuple[list[str], str]:
    """Retenção remota depois do envio: um erro aqui não desfaz o envio (vira observação no resultado)."""
    if not keep:
        return [], ""
    done: list[str] = []
    try:
        for n in _to_prune(lister(), keep):
            deleter(n)
            done.append(n)
    except Exception as exc:  # noqa: BLE001
        return done, _("envio OK, mas a retenção remota falhou: {exc}", exc=exc)
    return done, ""


def _to_prune(names: list[str], keep: int) -> list[str]:
    autos = sorted(n for n in names if AUTO_RE.match(n))
    return autos[:-keep] if keep and len(autos) > keep else []


# ------------------------------------------------------------------------------------------------- FTP
def tls_context(cfg: dict[str, Any]) -> tuple[Any, str]:
    """(contexto TLS do FTPS, fingerprint fixada). Com fingerprint, a cadeia não é conferida (certificado
    autoassinado), mas o certificado tem de ser exatamente aquele; sem ela, CAs do sistema (ou ca_file) e nome."""
    import ssl
    pin = cfg.get("tls_fingerprint") or ""
    if pin == "!":
        raise RemoteError(_("tls_fingerprint inválida (SHA-256 do certificado: 64 dígitos hexadecimais)"))
    if pin or not cfg.get("tls_verify", True):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE   # com pin: conferido pela fingerprint em _check; sem: escolha do admin  # nosec B501
    else:
        ca = str(cfg.get("ca_file") or "")
        ctx = ssl.create_default_context(cafile=str(Path(ca).expanduser()) if ca else None)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx, pin


def _ftps_class():
    import ftplib  # nosec B402

    class PinnedFTPS(ftplib.FTP_TLS):
        """FTP_TLS que confere a fingerprint fixada no canal de controle e em cada canal de dados."""
        pin = ""

        def _check(self, sock: Any) -> None:
            if not self.pin:
                return
            der = sock.getpeercert(binary_form=True) or b""
            got = hashlib.sha256(der).hexdigest()
            if not hmac.compare_digest(got, self.pin):
                raise RemoteError(_("CERTIFICADO DIFERENTE em {host}: o servidor apresentou {got}, e o fixado é {pin}. Conexão recusada — confirme com o administrador do servidor antes de trocar a fingerprint.", host=self.host, got=show_fingerprint(got), pin=show_fingerprint(self.pin)))

        def auth(self):  # noqa: ANN201
            resp = super().auth()
            self._check(self.sock)
            return resp

        def ntransfercmd(self, cmd, rest=None):  # noqa: ANN001, ANN201
            conn, size = super().ntransfercmd(cmd, rest)
            if self._prot_p:
                try:
                    self._check(conn)
                except RemoteError:
                    conn.close()
                    raise
            return conn, size

    return PinnedFTPS


def probe_cert(host: str, port: int, timeout: float = 15) -> str:
    """Fingerprint SHA-256 (hex) do certificado que o servidor FTPS apresenta, sem conferir nada (só para mostrar)."""
    import ssl
    with socket.create_connection((host, port), timeout=timeout) as raw:
        fh = raw.makefile("rb")
        def line() -> str:
            txt = fh.readline(8192).decode("latin-1")
            while len(txt) > 3 and txt[3] == "-":           # resposta de várias linhas
                txt = fh.readline(8192).decode("latin-1")
            return txt
        if not line().startswith("220"):
            raise RemoteError(_("o servidor não respondeu como FTP"))
        raw.sendall(b"AUTH TLS\r\n")
        if not line().startswith("234"):
            raise RemoteError(_("o servidor não aceitou AUTH TLS (sem FTPS explícito)"))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE   # só lê o certificado para mostrar a fingerprint; nada é enviado  # nosec B501
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            return hashlib.sha256(tls.getpeercert(binary_form=True) or b"").hexdigest()


def _ftp_connect(cfg: dict[str, Any], env: dict[str, str]):
    import ftplib  # opção do admin; FTPS (TLS) é o padrão e FTP sem TLS gera aviso  # nosec B402
    import ssl
    host, port = str(cfg["host"]), int(cfg["port"])
    if cfg.get("tls"):
        ctx, pin = tls_context(cfg)
        ftp = _ftps_class()(timeout=cfg["timeout"], context=ctx)
        ftp.pin = pin
    else:
        ftp = ftplib.FTP(timeout=cfg["timeout"])  # FTP sem TLS: escolha do admin, com aviso na aba Backup  # nosec B321
    ftp.connect(host, port)
    try:
        ftp.login(str(cfg["username"]), env.get(str(cfg["password_env"]), ""))   # FTPS: TLS antes do USER/PASS
    except ssl.SSLCertVerificationError as exc:
        ftp.close()
        try:
            fp = show_fingerprint(probe_cert(host, port, cfg["timeout"]))
        except Exception:  # noqa: BLE001
            raise RemoteError(_("certificado TLS de {host}:{port} não confere ({verify_message})", host=host, port=port, verify_message=exc.verify_message)) from None
        raise UnknownCert(host, port, fp, str(exc.verify_message or exc)) from None
    except RemoteError:
        ftp.close()
        raise
    if cfg.get("tls"):
        ftp.prot_p()                       # canal de dados também cifrado
    ftp.set_pasv(bool(cfg.get("passive", True)))
    d = _rdir(cfg)
    if d:
        if d.startswith("/"):
            ftp.cwd("/")
        for part in [x for x in d.split("/") if x]:
            try:
                ftp.cwd(part)
            except ftplib.error_perm:
                ftp.mkd(part)
                ftp.cwd(part)
    return ftp


def _ftp(path: Path, cfg: dict[str, Any], env: dict[str, str]) -> Result:
    import ftplib  # opção do admin; FTPS (TLS) é o padrão e FTP sem TLS gera aviso  # nosec B402
    try:
        ftp = _ftp_connect(cfg, env)
    except ftplib.error_perm as exc:
        raise RemoteError(_("FTP recusou o login ou a pasta: {exc}", exc=exc)) from exc
    try:
        tmp = path.name + ".part"
        with path.open("rb") as fh:
            ftp.storbinary(f"STOR {tmp}", fh)
        try:
            ftp.delete(path.name)
        except ftplib.error_perm:
            pass
        ftp.rename(tmp, path.name)
        pruned, note = _prune(cfg["keep"], lambda: [posixpath.basename(x) for x in ftp.nlst()], ftp.delete)
        return Result(f"ftp{'s' if cfg.get('tls') else ''}://{cfg['host']}:{cfg['port']}{_join(_rdir(cfg), path.name)}",
                      pruned, note)
    finally:
        try:
            ftp.quit()
        except Exception:  # noqa: BLE001
            ftp.close()


def _join(d: str, name: str) -> str:
    return posixpath.join(d or ".", name) if d else name


# ------------------------------------------------------------------------------------------------- SFTP / SCP
def _ssh_transport(cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any]):
    import paramiko

    from .jumphost import _host_keys, fingerprint, hostspec
    host, port = str(cfg["host"]), int(cfg["port"])
    sock = socket.create_connection((host, port), timeout=cfg["timeout"])
    t = paramiko.Transport(sock)
    t.banner_timeout = cfg["timeout"]
    try:
        t.start_client(timeout=cfg["timeout"])
        key = t.get_remote_server_key()
        known = _host_keys(ssh_cfg).lookup(hostspec(host, port)) or {}
        stored = known.get(key.get_name())
        if stored is None:
            if known:
                raise RemoteError(_("HOST KEY DIFERENTE em {host}:{port}: o servidor apresentou {get_name} {key} e o known_hosts tem outra. Conexão recusada.", host=host, port=port, get_name=key.get_name(), key=fingerprint(key)))
            raise UnknownHostKey(host, port, key, fingerprint(key))
        if stored.asbytes() != key.asbytes():
            raise RemoteError(_("HOST KEY TROCADA em {host}:{port} ({key}). Conexão recusada — confirme com o administrador do servidor antes de trocar no known_hosts.", host=host, port=port, key=fingerprint(key)))
        user = str(cfg["username"])
        pw = env.get(str(cfg.get("password_env") or ""))
        tried = []
        if cfg.get("key_file"):
            pkey = _load_key(Path(str(cfg["key_file"])).expanduser(), env.get("NOC_BACKUP_KEY_PASSPHRASE"))
            try:
                t.auth_publickey(user, pkey)
            except paramiko.AuthenticationException:
                tried.append(_("chave {kind} recusada", kind=pkey.get_name().removeprefix("ssh-")))
        if not t.is_authenticated() and pw and t.is_active():
            try:
                t.auth_password(user, pw)
            except paramiko.AuthenticationException:
                tried.append(_("senha recusada"))
        if not t.is_authenticated():
            raise RemoteError(_("login recusado pelo servidor: ") + ("; ".join(tried) or _("nenhum método disponível")))
        return t
    except BaseException:
        t.close()
        raise


def _load_key(path: Path, passphrase: str | None):
    import paramiko
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return cls.from_private_key_file(str(path), password=passphrase)
        except paramiko.PasswordRequiredException as exc:
            raise RemoteError(_("a chave {path} tem senha: grave em NOC_BACKUP_KEY_PASSPHRASE no .env", path=path)) from exc
        except (paramiko.SSHException, ValueError):
            continue
    raise RemoteError(_("{path} não é uma chave privada SSH suportada (ed25519, ECDSA ou RSA)", path=path))


def _sftp_mkdirs(sftp: Any, d: str) -> None:
    if not d:
        return
    cur = "/" if d.startswith("/") else ""
    for part in [x for x in d.split("/") if x]:
        cur = posixpath.join(cur, part) if cur else part
        try:
            sftp.stat(cur)
        except OSError:
            sftp.mkdir(cur)


def _ssh(path: Path, cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any], scp: bool) -> Result:
    import paramiko
    t = _ssh_transport(cfg, env, ssh_cfg)
    d = _rdir(cfg)
    try:
        if scp:
            _scp_put(t, path, d, cfg["timeout"])
            note = _("retenção remota não disponível por SCP (use SFTP para apagar os antigos)") if cfg["keep"] else ""
            return Result(f"scp://{cfg['host']}:{cfg['port']}{_join(d, path.name)}", [], note)
        sftp = paramiko.SFTPClient.from_transport(t)
        try:
            _sftp_mkdirs(sftp, d)
            dest = _join(d, path.name)
            tmp = dest + ".part"
            sftp.put(str(path), tmp, confirm=True)
            try:
                sftp.posix_rename(tmp, dest)
            except OSError:
                try:
                    sftp.remove(dest)
                except OSError:
                    pass
                sftp.rename(tmp, dest)
            pruned, note = _prune(cfg["keep"], lambda: sftp.listdir(d or "."), lambda n: sftp.remove(_join(d, n)))
            return Result(f"sftp://{cfg['host']}:{cfg['port']}{dest if dest.startswith('/') else '/' + dest}", pruned,
                          note)
        finally:
            sftp.close()
    finally:
        t.close()


def _scp_put(t: Any, path: Path, d: str, timeout: int) -> None:
    """Protocolo SCP (sink) direto no canal SSH: scp -t <pasta>; a pasta precisa existir."""
    import shlex
    ch = t.open_session(timeout=timeout)
    ch.settimeout(timeout)

    def ack(stage: str) -> None:
        b = ch.recv(1)
        if b == b"\0":
            return
        msg = b""
        if b in (b"\x01", b"\x02"):
            while not msg.endswith(b"\n"):
                c = ch.recv(1)
                if not c:
                    break
                msg += c
        raise RemoteError(_("SCP recusou {stage}: {encerrada}", stage=stage, encerrada=msg.decode(errors='replace').strip() or _('conexão encerrada')))
    try:
        ch.exec_command(f"scp -t {shlex.quote(d or '.')}")  # pasta passada por shlex.quote  # nosec B601
        ack(_("o início (scp existe no servidor?)"))
        size = path.stat().st_size
        ch.sendall(f"C0600 {size} {path.name}\n".encode())
        ack(_("o arquivo em {v} (a pasta existe e tem permissão de escrita?)", v=d or '.'))
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                ch.sendall(chunk)
        ch.sendall(b"\0")
        ack(_("o conteúdo"))
    finally:
        ch.close()


# ------------------------------------------------------------------------------------------------- S3 (SigV4)
def _s3_prefix(cfg: dict[str, Any]) -> str:
    p = str(cfg.get("path") or "").strip("/")
    return p + "/" if p else ""


def _s3_base(cfg: dict[str, Any]) -> tuple[str, str, str]:
    """(scheme://host, host para assinar, prefixo do caminho). Endpoint próprio = estilo caminho (/bucket/...)."""
    bucket = str(cfg["bucket"])
    ep = str(cfg.get("endpoint") or "").rstrip("/")
    if ep:
        if "://" not in ep:
            ep = "https://" + ep
        u = urllib.parse.urlsplit(ep)
        if u.scheme not in ("https", "http") or not u.netloc:
            raise RemoteError(_("endpoint S3 inválido: {ep} (use https://servidor[:porta])", ep=ep))
        if u.scheme == "http" and not cfg.get("allow_http"):
            raise RemoteError(_(HTTP_BLOCKED_MSG))
        return f"{u.scheme}://{u.netloc}", u.netloc, "/" + bucket
    host = f"{bucket}.s3.{cfg.get('region') or 'us-east-1'}.amazonaws.com"
    return f"https://{host}", host, ""


def _uri(path: str) -> str:
    return urllib.parse.quote(path, safe="/-_.~")


def _canon_query(query: dict[str, str]) -> str:
    return "&".join(f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}"
                    for k, v in sorted(query.items()))


def sigv4(method: str, host: str, path: str, query: dict[str, str], headers: dict[str, str], payload_hash: str,
          access: str, secret: str, region: str, amz_date: str, service: str = "s3") -> str:
    """Valor do cabeçalho Authorization (AWS Signature Version 4)."""
    h = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    h["host"] = host
    h["x-amz-content-sha256"] = payload_hash
    h["x-amz-date"] = amz_date
    signed = ";".join(sorted(h))
    canon_q = _canon_query(query)
    canon = "\n".join([method, _uri(path), canon_q, "".join(f"{k}:{h[k]}\n" for k in sorted(h)), signed,
                       payload_hash])
    day = amz_date[:8]
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canon.encode()).hexdigest()])

    def hm(k: bytes, m: str) -> bytes:
        return hmac.new(k, m.encode(), hashlib.sha256).digest()
    k = hm(hm(hm(hm(("AWS4" + secret).encode(), day), region), service), "aws4_request")
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    return f"AWS4-HMAC-SHA256 Credential={access}/{scope}, SignedHeaders={signed}, Signature={sig}"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        raise urllib.error.HTTPError(req.full_url, code, _("redirecionamento para {newurl} recusado", newurl=newurl), headers, fp)


_NO_REDIRECT = urllib.request.build_opener(_NoRedirectHandler)


def _s3_request(cfg: dict[str, Any], env: dict[str, str], method: str, key: str = "",
                query: dict[str, str] | None = None, body: Any = b"", size: int | None = None,
                payload_hash: str | None = None, sink: Any = None) -> bytes:
    base, host, pfx = _s3_base(cfg)
    path = f"{pfx}/{key}" if key else (pfx + "/" if pfx else "/")
    q = query or {}
    if payload_hash is None:
        payload_hash = hashlib.sha256(body if isinstance(body, bytes) else b"").hexdigest()
    amz = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    auth = sigv4(method, host, path, q, {}, payload_hash, env[str(cfg["access_key_env"])],
                 env[str(cfg["secret_key_env"])], str(cfg.get("region") or "us-east-1"), amz)
    url = base + _uri(path) + ("?" + _canon_query(q) if q else "")
    req = urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method)
    req.add_header("Authorization", auth)
    req.add_header("x-amz-content-sha256", payload_hash)
    req.add_header("x-amz-date", amz)
    if size is not None:
        req.add_header("Content-Length", str(size))
    try:
        # sem seguir redirecionamento: levaria a assinatura (Authorization) para outro endereço, até por http://
        with _NO_REDIRECT.open(req, timeout=cfg["timeout"]) as r:  # só http(s): _s3_base  # nosec B310
            if sink is not None:
                for chunk in iter(lambda: r.read(1 << 20), b""):
                    sink.write(chunk)
                return b""
            return r.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:2000].decode(errors="replace")
        code = re.search(r"<Code>([^<]+)</Code>", detail)
        msg = re.search(r"<Message>([^<]+)</Message>", detail)
        raise RemoteError(_("S3 respondeu {code}: {reason}", code=exc.code, reason=code.group(1) if code else exc.reason)
                          + (f" — {msg.group(1)}" if msg else "")) from exc
    except urllib.error.URLError as exc:
        raise RemoteError(_("S3 inacessível ({base}): {reason}", base=base, reason=exc.reason)) from exc


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _s3_list(cfg: dict[str, Any], env: dict[str, str]) -> list[str]:
    return list(_s3_list_sizes(cfg, env))


def _s3_list_sizes(cfg: dict[str, Any], env: dict[str, str]) -> dict[str, int]:
    out: list[tuple[str, int]] = []
    token = None
    pfx = _s3_prefix(cfg)
    for _unused in range(50):
        q = {"list-type": "2", "prefix": pfx}
        if token:
            q["continuation-token"] = token
        from defusedxml import ElementTree as DET      # resposta do servidor S3: sem entidades/DTD (XXE, "billion laughs")
        root = DET.fromstring(_s3_request(cfg, env, "GET", query=q))
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
        out += [((c.findtext(f"{ns}Key") or ""), int(c.findtext(f"{ns}Size") or 0))
                for c in root.findall(f"{ns}Contents")]
        if (root.findtext(f"{ns}IsTruncated") or "").lower() != "true":
            break
        token = root.findtext(f"{ns}NextContinuationToken")
    return {k[len(pfx):]: sz for k, sz in out if k.startswith(pfx) and "/" not in k[len(pfx):]}


def _s3_send(path: Path, cfg: dict[str, Any], env: dict[str, str]) -> Result:
    key = _s3_prefix(cfg) + path.name
    size = path.stat().st_size
    with path.open("rb") as fh:
        _s3_request(cfg, env, "PUT", key, body=fh, size=size, payload_hash=_sha_file(path))
    pruned, note = _prune(cfg["keep"], lambda: _s3_list(cfg, env),
                          lambda n: _s3_request(cfg, env, "DELETE", _s3_prefix(cfg) + n))
    return Result(f"s3://{cfg['bucket']}/{key}", pruned, note)


# ------------------------------------------------------------------------------------------------- remoção (teste)
def _delete_one(cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any], name: str) -> None:
    p = cfg["protocol"]
    if p == "ftp":
        ftp = _ftp_connect(cfg, env)
        try:
            ftp.delete(name)
        finally:
            ftp.close()
    elif p == "s3":
        _s3_request(cfg, env, "DELETE", _s3_prefix(cfg) + name)
    elif p == "sftp":
        import paramiko
        t = _ssh_transport(cfg, env, ssh_cfg)
        try:
            sftp = paramiko.SFTPClient.from_transport(t)
            sftp.remove(_join(_rdir(cfg), name))
            sftp.close()
        finally:
            t.close()
    else:
        raise RemoteError(_("SCP não apaga arquivos"))



# ------------------------------------------------------------------------------------------------- restaurar do destino
def list_remote(cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Backups do toolkit no destino (mais novo primeiro): [{"name", "size", "encrypted"}]."""
    p = cfg["protocol"]
    bad = [x for x in problems(cfg, env) if not x.startswith("criptografia")]
    if bad:
        raise RemoteError("; ".join(bad))
    try:
        if p == "scp":
            raise RemoteError(_("SCP não lista arquivos: use SFTP no mesmo servidor para restaurar de lá"))
        if p == "ftp":
            ftp = _ftp_connect(cfg, env)
            try:
                found = {}
                for n in [posixpath.basename(x) for x in ftp.nlst()]:
                    if REMOTE_NAME_RE.match(n):
                        try:
                            found[n] = int(ftp.size(n) or 0)
                        except Exception:  # noqa: BLE001
                            found[n] = 0
            finally:
                ftp.close()
        elif p == "sftp":
            import paramiko
            t = _ssh_transport(cfg, env, ssh_cfg or {})
            try:
                sftp = paramiko.SFTPClient.from_transport(t)
                try:
                    found = {a.filename: int(a.st_size or 0) for a in sftp.listdir_attr(_rdir(cfg) or ".")
                             if REMOTE_NAME_RE.match(a.filename)}
                except FileNotFoundError:
                    found = {}
                sftp.close()
            finally:
                t.close()
        else:
            found = {n: sz for n, sz in _s3_list_sizes(cfg, env).items() if REMOTE_NAME_RE.match(n)}
    except RemoteError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RemoteError(f"{type(exc).__name__}: {exc}") from exc
    return [{"name": n, "size": found[n], "encrypted": n.endswith(".enc")}
            for n in sorted(found, key=lambda x: x.split("_", 1)[1], reverse=True)]


def fetch(cfg: dict[str, Any], env: dict[str, str], name: str, dest_dir: Path,
          ssh_cfg: dict[str, Any] | None = None) -> Path:
    """Baixa um backup do destino para dest_dir (nome conferido; arquivo parcial nunca fica com o nome final)."""
    if not REMOTE_NAME_RE.match(name):
        raise RemoteError(_("nome de backup inválido"))
    p = cfg["protocol"]
    dest = Path(dest_dir) / name
    tmp = dest.with_name(dest.name + ".baixando")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            if p == "ftp":
                ftp = _ftp_connect(cfg, env)
                try:
                    ftp.retrbinary(f"RETR {name}", out.write)
                finally:
                    ftp.close()
            elif p == "sftp":
                import paramiko
                t = _ssh_transport(cfg, env, ssh_cfg or {})
                try:
                    sftp = paramiko.SFTPClient.from_transport(t)
                    sftp.getfo(_join(_rdir(cfg), name), out)
                    sftp.close()
                finally:
                    t.close()
            elif p == "s3":
                _s3_request(cfg, env, "GET", _s3_prefix(cfg) + name, sink=out)
            else:
                raise RemoteError(_("SCP não baixa arquivos pelo painel: use SFTP no mesmo servidor"))
        os.replace(tmp, dest)
    except RemoteError:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise RemoteError(_("download de {v} falhou: {exc}: {exc2}", v=name, exc=type(exc).__name__, exc2=exc)) from exc
    return dest
