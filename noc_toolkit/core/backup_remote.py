"""Envio dos backups para um servidor externo: FTP (com ou sem TLS), SFTP, SCP ou Amazon S3 (e compatíveis).

Configuração em ``backup.remote`` do settings.yaml; senhas e chaves de acesso só no .env (nomes em ``*_env``).
SFTP/SCP conferem a host key do servidor no known_hosts do toolkit (nunca aceitam chave desconhecida sozinhos).
O arquivo é enviado com nome temporário e renomeado no fim (FTP/SFTP), para um envio interrompido não parecer
um backup completo. Retenção remota (``keep``) só apaga backups automáticos (``*_automatico.tar.gz``).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import posixpath
import re
import socket
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

PROTOCOLS = {"ftp": "FTP", "sftp": "SFTP", "scp": "SCP", "s3": "Amazon S3 (ou compatível)"}
DEFAULT_PORT = {"ftp": 21, "sftp": 22, "scp": 22, "s3": 443}
AUTO_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}_automatico\.tar\.gz$")
PASSWORD_ENV = "NOC_BACKUP_REMOTE_PASSWORD"
S3_ACCESS_ENV = "NOC_BACKUP_S3_ACCESS_KEY"
S3_SECRET_ENV = "NOC_BACKUP_S3_SECRET_KEY"

REMOTE_DEFAULTS: dict[str, Any] = {
    "enabled": False, "protocol": "sftp", "host": "", "port": 0, "username": "", "password_env": PASSWORD_ENV,
    "key_file": "", "path": "noc-toolkit", "tls": True, "passive": True, "keep": 0, "timeout": 60,
    "bucket": "", "region": "us-east-1", "endpoint": "", "access_key_env": S3_ACCESS_ENV,
    "secret_key_env": S3_SECRET_ENV,
}


class RemoteError(Exception):
    pass


class UnknownHostKey(RemoteError):
    def __init__(self, host: str, port: int, key: Any, fingerprint: str) -> None:
        super().__init__(f"host key de {host}:{port} desconhecida ({key.get_name()} {fingerprint}); confira a "
                         "fingerprint com o administrador do servidor e use 'Confiar nesta chave'")
        self.host, self.port, self.key, self.fingerprint = host, port, key, fingerprint


def config(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(REMOTE_DEFAULTS)
    cfg.update({k: v for k, v in (((settings.get("backup") or {}).get("remote")) or {}).items() if v is not None})
    cfg["protocol"] = str(cfg.get("protocol") or "sftp").lower()
    cfg["port"] = int(cfg.get("port") or 0) or DEFAULT_PORT.get(cfg["protocol"], 22)
    cfg["keep"] = max(0, int(cfg.get("keep") or 0))
    cfg["timeout"] = max(5, int(cfg.get("timeout") or 60))
    return cfg


def problems(cfg: dict[str, Any], env: dict[str, str]) -> list[str]:
    """O que falta para enviar (sem conectar)."""
    p = cfg["protocol"]
    out = []
    if p not in PROTOCOLS:
        return [f"protocolo '{p}' inválido (use {', '.join(PROTOCOLS)})"]
    if p == "s3":
        if not cfg.get("bucket"):
            out.append("informe o bucket")
        if not env.get(str(cfg.get("access_key_env") or "")) or not env.get(str(cfg.get("secret_key_env") or "")):
            out.append(f"grave a access key e a secret key (.env: {cfg.get('access_key_env')}, "
                       f"{cfg.get('secret_key_env')})")
        return out
    if not cfg.get("host"):
        out.append("informe o servidor")
    if not cfg.get("username"):
        out.append("informe o usuário")
    has_pw = bool(env.get(str(cfg.get("password_env") or "")))
    if p == "ftp" and not has_pw:
        out.append(f"grave a senha (.env: {cfg.get('password_env')})")
    if p in ("sftp", "scp") and not has_pw and not cfg.get("key_file"):
        out.append("grave a senha ou informe a chave SSH")
    if cfg.get("key_file") and not Path(str(cfg["key_file"])).expanduser().is_file():
        out.append(f"chave SSH {cfg['key_file']} não encontrada")
    return out


def describe(cfg: dict[str, Any]) -> str:
    p = cfg["protocol"]
    if p == "s3":
        where = cfg.get("endpoint") or f"região {cfg.get('region')}"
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


def send(path: Path, cfg: dict[str, Any], env: dict[str, str], ssh_cfg: dict[str, Any] | None = None,
         progress: Callable[[str], None] | None = None) -> Result:
    """Envia `path` e aplica a retenção remota. Levanta RemoteError com a causa em português."""
    bad = problems(cfg, env)
    if bad:
        raise RemoteError("; ".join(bad))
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
        raise RemoteError(f"falha de rede com {cfg.get('host') or cfg.get('endpoint') or 's3'}: {exc}") from exc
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
            _delete_one(c, env, ssh_cfg or {}, f.name)
            return f"envio e remoção de um arquivo de teste em {res.location} OK"
        except Exception as exc:  # noqa: BLE001
            return (f"envio OK em {res.location}, mas não consegui apagar o arquivo de teste {f.name} "
                    f"({exc}); apague à mão")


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
        return done, f"envio OK, mas a retenção remota falhou: {exc}"
    return done, ""


def _to_prune(names: list[str], keep: int) -> list[str]:
    autos = sorted(n for n in names if AUTO_RE.match(n))
    return autos[:-keep] if keep and len(autos) > keep else []


# ------------------------------------------------------------------------------------------------- FTP
def _ftp_connect(cfg: dict[str, Any], env: dict[str, str]):
    import ftplib
    cls = ftplib.FTP_TLS if cfg.get("tls") else ftplib.FTP
    ftp = cls(timeout=cfg["timeout"])
    ftp.connect(str(cfg["host"]), int(cfg["port"]))
    ftp.login(str(cfg["username"]), env.get(str(cfg["password_env"]), ""))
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
    import ftplib
    try:
        ftp = _ftp_connect(cfg, env)
    except ftplib.error_perm as exc:
        raise RemoteError(f"FTP recusou o login ou a pasta: {exc}") from exc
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
                raise RemoteError(f"HOST KEY DIFERENTE em {host}:{port}: o servidor apresentou {key.get_name()} "
                                  f"{fingerprint(key)} e o known_hosts tem outra. Conexão recusada.")
            raise UnknownHostKey(host, port, key, fingerprint(key))
        if stored.asbytes() != key.asbytes():
            raise RemoteError(f"HOST KEY TROCADA em {host}:{port} ({fingerprint(key)}). Conexão recusada — "
                              "confirme com o administrador do servidor antes de trocar no known_hosts.")
        user = str(cfg["username"])
        pw = env.get(str(cfg.get("password_env") or ""))
        tried = []
        if cfg.get("key_file"):
            pkey = _load_key(Path(str(cfg["key_file"])).expanduser(), env.get("NOC_BACKUP_KEY_PASSPHRASE"))
            try:
                t.auth_publickey(user, pkey)
            except paramiko.AuthenticationException:
                tried.append(f"chave {pkey.get_name().removeprefix('ssh-')} recusada")
        if not t.is_authenticated() and pw and t.is_active():
            try:
                t.auth_password(user, pw)
            except paramiko.AuthenticationException:
                tried.append("senha recusada")
        if not t.is_authenticated():
            raise RemoteError("login recusado pelo servidor: " + ("; ".join(tried) or "nenhum método disponível"))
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
            raise RemoteError(f"a chave {path} tem senha: grave em NOC_BACKUP_KEY_PASSPHRASE no .env") from exc
        except (paramiko.SSHException, ValueError):
            continue
    raise RemoteError(f"{path} não é uma chave privada SSH suportada (ed25519, ECDSA ou RSA)")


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
            note = "retenção remota não disponível por SCP (use SFTP para apagar os antigos)" if cfg["keep"] else ""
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
        raise RemoteError(f"SCP recusou {stage}: {msg.decode(errors='replace').strip() or 'conexão encerrada'}")
    try:
        ch.exec_command(f"scp -t {shlex.quote(d or '.')}")
        ack("o início (scp existe no servidor?)")
        size = path.stat().st_size
        ch.sendall(f"C0600 {size} {path.name}\n".encode())
        ack(f"o arquivo em {d or '.'} (a pasta existe e tem permissão de escrita?)")
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                ch.sendall(chunk)
        ch.sendall(b"\0")
        ack("o conteúdo")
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


def _s3_request(cfg: dict[str, Any], env: dict[str, str], method: str, key: str = "",
                query: dict[str, str] | None = None, body: Any = b"", size: int | None = None,
                payload_hash: str | None = None) -> bytes:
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
        with urllib.request.urlopen(req, timeout=cfg["timeout"]) as r:  # noqa: S310 — URL montada do settings
            return r.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:2000].decode(errors="replace")
        code = re.search(r"<Code>([^<]+)</Code>", detail)
        msg = re.search(r"<Message>([^<]+)</Message>", detail)
        raise RemoteError(f"S3 respondeu {exc.code}: {code.group(1) if code else exc.reason}"
                          + (f" — {msg.group(1)}" if msg else "")) from exc
    except urllib.error.URLError as exc:
        raise RemoteError(f"S3 inacessível ({base}): {exc.reason}") from exc


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _s3_list(cfg: dict[str, Any], env: dict[str, str]) -> list[str]:
    out, token = [], None
    pfx = _s3_prefix(cfg)
    for _ in range(50):
        q = {"list-type": "2", "prefix": pfx}
        if token:
            q["continuation-token"] = token
        root = ET.fromstring(_s3_request(cfg, env, "GET", query=q))
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
        out += [(c.findtext(f"{ns}Key") or "") for c in root.findall(f"{ns}Contents")]
        if (root.findtext(f"{ns}IsTruncated") or "").lower() != "true":
            break
        token = root.findtext(f"{ns}NextContinuationToken")
    return [k[len(pfx):] for k in out if k.startswith(pfx) and "/" not in k[len(pfx):]]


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
        raise RemoteError("SCP não apaga arquivos")

