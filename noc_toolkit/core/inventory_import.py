"""Importa equipamentos de um arquivo TXT para o inventário (devices.yaml).

Formato (uma linha por equipamento; linhas vazias e iniciadas por # são ignoradas):

    nome  ip  plataforma  grupo  site  porta  tags  credencial  jump_host

- Separador: ";" , "|", tabulação ou "," — ou espaços (use aspas para valores com espaço: "Filial Norte").
- Cabeçalho opcional: se a 1ª linha tiver os nomes das colunas (nome/name/host, ip, plataforma/platform,
  grupo/group, site/pop, porta/port, tags/marcacao, credencial/credential, funcao/role), a ordem é lida dele.
- grupo, site, porta, tags e credencial podem ficar vazios ou "-". Porta vazia = --default-port (22).
- Sem cabeçalho, a coluna porta pode ser omitida (nome ip plataforma grupo site tags [credencial]): 6º valor que não
  é número e tem letras é lido como tags, com aviso.
- Tags novas são criadas na hora: não há cadastro prévio de tags.
- tags: uma ou mais marcações na mesma coluna, separadas por "+", "," ou espaço (ex.: senha-legada+regiao-sul).
  Nos já cadastrados as tags são SOMADAS às que existem (--replace-tags substitui).
- Só marcar quem já está cadastrado: deixe ip e plataforma vazios ("-") — ou use um cabeçalho só com
  nome e tags/credencial. Nome que não está no inventário é avisado e ignorado.
- jump_host: nome de um jump host de jump_hosts (settings.yaml), "direto" (sem jump host) ou vazio (mantém o do
  grupo/padrão). --jump-host / a opção do painel aplicam um jump host às linhas que vierem sem.
"""
from __future__ import annotations

import ipaddress
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .inventory import PLATFORMS, SERIES, normalize_tag, resolve_platform
from .i18n import N_, gettext as _

COLUMNS = ("name", "host", "platform", "group", "site", "port", "tags", "credential", "jump_host")
HEADER_ALIASES = {
    "name": ("nome", "name", "hostname", "equipamento", "device", "dispositivo"),
    "host": ("ip", "host", "endereco", "endereço", "address", "ip_gerencia", "ip_gerência", "mgmt",
             "endereco_ip", "endereço_ip", "ip_de_gerencia", "ip_de_gerência", "ip_address"),
    "platform": ("plataforma", "platform", "tipo", "fabricante", "vendor"),
    "group": ("grupo", "group"),
    "site": ("site", "pop", "local"),
    "port": ("porta", "port", "porta_ssh", "ssh_port", "ssh"),
    "role": ("funcao", "função", "role"),
    "tags": ("tags", "tag", "marcacao", "marcação", "marcacoes", "marcações"),
    "credential": ("credencial", "credential", "perfil"),
    "jump_host": ("jump_host", "jump", "jumphost", "jump-host", "bastiao", "bastião", "gateway", "gateway_ssh",
                  "proxy", "proxy_ssh"),
}
_JUMP = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,31}$")
NO_JUMP = ("direto", "nenhum", "none", "sem")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
_TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")


class ImportFileError(Exception):
    pass


@dataclass
class Entry:
    line: int
    name: str
    host: str
    platform: str
    group: str = ""
    site: str = ""
    port: int | None = 22
    role: str = ""
    tags: list[str] = field(default_factory=list)
    credential: str = ""
    jump_host: str = ""                 # "" = não mexe; "direto" = sem jump host (anula o do grupo/padrão)

    @property
    def partial(self) -> bool:
        """Só marca/atualiza um equipamento já cadastrado (sem ip e plataforma)."""
        return not self.host and not self.platform

    def as_yaml(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name}
        for k in ("host", "platform"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.port is not None:
            d["port"] = self.port
        if self.group:
            d["group"] = self.group
        if self.site:
            d["site"] = self.site
        if self.role:
            d["role"] = self.role
        if self.tags:
            d["tags"] = self.tags
        if self.credential:
            d["credential"] = self.credential
        if self.jump_host:
            d["jump_host"] = self.jump_host
        return d


@dataclass
class ParseResult:
    entries: list[Entry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    delimiter: str = ""
    header: list[str] | None = None
    order: list[str] = field(default_factory=list)       # o mapeamento de colunas usado


# nomes aceitos em --columns e no cabeçalho do arquivo (não mudam com o idioma); o painel traduz só ao mostrar
COLUMN_LABELS = {"": N_("(ignorar)"), "name": N_("nome"), "host": "ip", "platform": N_("plataforma"),
                 "group": N_("grupo"), "site": "site", "port": N_("porta"), "role": N_("funcao"), "tags": "tags",
                 "credential": N_("credencial"),
                 "jump_host": "jump_host"}
XLSX_MAX_BYTES = 5 * 1024 * 1024


def xlsx_to_text(data: bytes) -> str:
    """1ª planilha do .xlsx em texto separado por ";" (para o mesmo parse_txt). Fórmulas: o valor calculado."""
    import csv
    import io
    import zipfile

    if len(data) > XLSX_MAX_BYTES:
        raise ImportFileError(_("planilha maior que {xlsx_max_bytes} MB", xlsx_max_bytes=XLSX_MAX_BYTES // 1048576))
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        if sum(i.file_size for i in zf.infolist()) > 50 * 1024 * 1024:      # zip bomb
            raise ImportFileError(_("planilha descompactada grande demais"))
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except ImportFileError:
        raise
    except Exception as exc:  # noqa: BLE001 — arquivo corrompido, não é xlsx, xls antigo...
        raise ImportFileError(_("não é uma planilha .xlsx válida ({exc}) — no Excel, Salvar como > Pasta de Trabalho do Excel (.xlsx) ou CSV", exc=type(exc).__name__)) from exc
    ws = wb.worksheets[0]
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\n")
    for row in ws.iter_rows(values_only=True):
        cells = []
        for v in row:
            if v is None:
                cells.append("")
            elif isinstance(v, float) and v.is_integer():
                cells.append(str(int(v)))                # porta 22 vem como 22.0
            else:
                cells.append(str(v).strip())
        while cells and not cells[-1]:
            cells.pop()
        if cells:
            w.writerow(cells)
    wb.close()
    return out.getvalue()


def decode_upload(data: bytes, filename: str) -> str:
    """Texto do arquivo enviado: .xlsx convertido; TXT/CSV em UTF-8 ou Windows-1252 (Excel)."""
    if filename.lower().endswith((".xlsx", ".xlsm")) or data[:4] == b"PK\x03\x04":
        return xlsx_to_text(data)
    if filename.lower().endswith(".xls"):
        raise ImportFileError(_("planilha .xls antiga não é aceita — no Excel, Salvar como > .xlsx ou CSV"))
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def suggest_columns(text: str, delimiter: str | None = None, samples: int = 3) -> dict[str, Any]:
    """Mapeamento sugerido para a tela de importação: a ordem detectada (cabeçalho, padrão ou sem porta), se a 1ª
    linha é cabeçalho e alguns valores de cada coluna."""
    lines = [ln.strip().lstrip("\ufeff") for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("#")]
    delim = delimiter or detect_delimiter(lines)
    rows = [_split(ln, delim) for ln in lines[:200]]
    if not rows:
        return {"order": list(COLUMNS), "header": False, "samples": [], "ncols": 0, "delimiter": delim}
    hdr = _header_map(rows[0])
    if not hdr and len(rows) > 1:
        # cabeçalho com títulos que não reconhecemos (ex.: "Modelo", "Etiquetas"): a 1ª linha não tem nenhum
        # IP/host válido e a maioria das outras tem
        def has_host(r: list[str]) -> bool:
            return any(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+", c.strip()) for c in r)
        rest = rows[1:]
        if not has_host(rows[0]) and sum(1 for r in rest if has_host(r)) > len(rest) / 2:
            hdr = [next((k for k, al in HEADER_ALIASES.items() if c.strip().lower().replace(" ", "_") in al), "")
                   for c in rows[0]]
    body = rows[1:] if hdr else rows
    ncols = max((len(r) for r in rows), default=0)
    if hdr:
        order = list(hdr)
        if "host" not in order:                     # sem título reconhecível para o IP: a coluna com IPs
            for i in range(ncols):
                vals = [r[i] for r in body if i < len(r) and r[i].strip()]
                if vals and order[i] == "" and all(_valid_host(v.strip()) and re.search(r"\d", v) for v in vals[:20]):
                    order[i] = "host"
                    break
    else:
        order = list(COLUMNS)
        sixth = [r[5].strip() for r in body if len(r) > 5 and r[5].strip() not in ("", "-", "--")]
        if sixth and sum(1 for v in sixth if not v.isdigit() and re.search(r"[A-Za-z]", v)) > len(sixth) / 2:
            order = ["name", "host", "platform", "group", "site", "tags", "credential", "jump_host"]
    order = (order + [""] * ncols)[:max(ncols, len(order))]
    cols = [[r[i].strip() for r in body if i < len(r) and r[i].strip()][:samples] for i in range(ncols)]
    return {"order": order[:ncols], "header": bool(hdr), "samples": cols, "ncols": ncols, "delimiter": delim,
            "header_cells": rows[0] if hdr else None}


def new_tags(entries: list[Entry], existing: Iterable[str]) -> list[dict[str, Any]]:
    """Tags do arquivo que ainda não existem no inventário, com quantos equipamentos e a parecida já existente."""
    have = {str(t).lower() for t in existing}
    squash = {re.sub(r"[^a-z0-9]", "", t): t for t in have}
    count: dict[str, int] = {}
    for e in entries:
        for t in e.tags:
            if t.lower() not in have:
                count[t.lower()] = count.get(t.lower(), 0) + 1
    out = []
    for t, n in sorted(count.items()):
        sim = squash.get(re.sub(r"[^a-z0-9]", "", t))
        out.append({"tag": t, "count": n, "similar": sim})
    return out


def parse_tag_map(items: Iterable[str]) -> dict[str, str]:
    """["regiaosul=regiao-sul", ...] → {"regiaosul": "regiao-sul"} (normalizado; ignora vazios e a=a)."""
    out: dict[str, str] = {}
    for it in items:
        if "=" not in str(it):
            raise ImportFileError(_("troca de tag '{it}': use velha=nova", it=it))
        a, b = (normalize_tag(x.strip()) for x in str(it).split("=", 1))
        if not a or not b or not _TAG.match(a) or not _TAG.match(b):
            raise ImportFileError(_("troca de tag '{it}' inválida", it=it))
        if a != b:
            out[a] = b
    return out


def apply_tag_map(entries: list[Entry], mapping: dict[str, str]) -> dict[str, int]:
    """Troca as tags das entradas conforme o mapa (sem repetir); devolve quantos equipamentos tiveram cada troca."""
    used: dict[str, int] = {}
    if not mapping:
        return used
    for e in entries:
        new: list[str] = []
        for t in e.tags:
            m = mapping.get(t.lower())
            if m:
                used[t.lower()] = used.get(t.lower(), 0) + 1
            if (m or t) not in new:
                new.append(m or t)
        e.tags = new
    return used


def inventory_tags(data: Any) -> set[str]:
    """Todas as tags do devices.yaml (equipamentos, grupos e defaults)."""
    out: set[str] = set()
    if not isinstance(data, dict):
        return out
    nodes = [data.get("defaults") or {}, *((data.get("groups") or {}).values()), *(data.get("devices") or [])]
    for n in nodes:
        if isinstance(n, dict):
            t = n.get("tags")
            for x in ([t] if isinstance(t, str) else (t or [])):
                out.update(y.lower() for y in re.split(r"[\s,;|+]+", str(x)) if y)
    return out


def _split(line: str, delim: str) -> list[str]:
    if delim == " ":
        try:
            return shlex.split(line, posix=True)
        except ValueError:
            return line.split()
    # CSV (planilha): respeita aspas — "Filial, Norte" e "a,b" ficam numa célula só
    import csv
    row = next(csv.reader([line], delimiter=delim, quotechar='"', skipinitialspace=True), [])
    return [c.strip().strip("'") for c in row]


def detect_delimiter(lines: list[str]) -> str:
    sample = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")][:20]
    for d in (";", "\t", "|", ","):
        if sample and all(d in ln for ln in sample):
            return d
    return " "


def _header_map(cells: list[str]) -> list[str] | None:
    keys = []
    for c in cells:
        low = c.strip().lower().replace(" ", "_")
        key = next((k for k, al in HEADER_ALIASES.items() if low in al), None)
        keys.append(key or "")
    found = {k for k in keys if k}
    # cabeçalho completo (nome, ip, ...) ou só para marcar os já cadastrados (nome + tags/credencial)
    if "name" in found and ({"host"} <= found and len(found) >= 3 or found & {"tags", "credential", "jump_host"}):
        return keys
    return None


def _valid_host(h: str) -> bool:
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return bool(_HOSTNAME.match(h)) and not re.fullmatch(r"[\d.]+", h)


def read_source(path: Path) -> tuple[str, str]:
    """Texto do TXT/CSV e a codificação usada: UTF-8 (com ou sem BOM) ou, se não for, Windows-1252 — o
    padrão do "CSV (separado por vírgulas)" do Excel em português, que salva acentos nessa codificação.
    Planilha .xlsx: a 1ª aba, convertida."""
    raw = path.read_bytes()
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return xlsx_to_text(raw), _("planilha .xlsx")
    if path.suffix.lower() == ".xls":
        raise ImportFileError(_("planilha .xls antiga não é aceita — no Excel, Salvar como > .xlsx ou CSV"))
    try:
        return raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "Windows-1252 (Excel)"


def parse_txt(text: str, default_port: int = 22, delimiter: str | None = None,
              normalize_tags: bool = True, columns: list[str] | None = None,
              skip_header: bool | None = None, jump_hosts: Iterable[str] | None = None,
              default_jump: str = "", jump_problems: dict[str, str] | None = None) -> ParseResult:
    """columns: mapeamento explícito (uma chave de COLUMN_LABELS por coluna, "" = ignorar); skip_header: com
    mapeamento explícito, se a 1ª linha é cabeçalho (None = detecta). jump_hosts: nomes cadastrados (valida a coluna
    jump_host; None = não valida); default_jump: jump host dos equipamentos novos/linhas sem a coluna preenchida
    ("direto" = grava sem jump host); jump_problems: jump host → motivo de o caminho não funcionar (encadeamento
    inválido): as linhas são importadas, com um aviso por jump host."""
    known_jumps = set(jump_hosts) if jump_hosts is not None else None
    default_jump = (default_jump or "").strip().lower()
    if default_jump in NO_JUMP:
        default_jump = "direto"
    if default_jump and default_jump != "direto" and (
            not _JUMP.match(default_jump) or (known_jumps is not None and default_jump not in known_jumps)):
        raise ImportFileError(_("jump host '{default_jump}' não existe (Configurações → Jump hosts)", default_jump=default_jump))
    lines = text.splitlines()
    bad_chain: dict[str, list[int]] = {}
    res = ParseResult(delimiter=delimiter or detect_delimiter(lines))
    if columns is not None:
        bad = [c for c in columns if c not in COLUMN_LABELS]
        keys = [c for c in columns if c]
        if bad or "name" not in keys or len(keys) != len(set(keys)):
            raise ImportFileError(_("mapeamento de colunas inválido: precisa de 'nome' e cada campo uma vez só"))
    order: list[str] = list(columns) if columns is not None else list(COLUMNS)
    seen_names: dict[str, int] = {}
    seen_addr: dict[tuple[str, int], int] = {}
    first = True
    no_port: list[int] = []
    for no, raw in enumerate(lines, 1):
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith("#"):
            continue
        cells = _split(line, res.delimiter)
        if first:
            first = False
            hdr = _header_map(cells)
            if columns is not None:
                # cabeçalho: algum título bate com o campo escolhido para a coluna (ex.: "IP" na coluna ip)
                looks_hdr = bool(hdr) or any(
                    k and c.strip().lower().replace(" ", "_") in HEADER_ALIASES.get(k, ())
                    for k, c in zip(columns, cells))
                if skip_header or (skip_header is None and looks_hdr):
                    res.header = cells
                    continue
            elif hdr:
                order, res.header = hdr, cells
                continue
        where = _("linha {n}", n=no)
        if res.header is None and columns is None and len(cells) > 5:
            # sem cabeçalho e sem a coluna porta (nome ip plataforma grupo site tags [credencial]): o 6º valor não é
            # número de porta e parece tag → a porta ficou de fora; as colunas seguintes andam uma casa
            p6 = cells[5].strip()
            if p6 and p6 not in ("-", "--") and not p6.isdigit() and re.search(r"[A-Za-z]", p6):
                cells = cells[:5] + [""] + cells[5:]
                no_port.append(no)
        vals = {k: (cells[i].strip() if i < len(cells) else "") for i, k in enumerate(order) if k}
        vals = {k: ("" if v in ("-", "--") else v) for k, v in vals.items()}
        extra = [c for i, c in enumerate(cells) if i >= len(order) and c.strip()]
        if extra:
            res.warnings.append(_("{where}: colunas a mais ignoradas: {extra}", where=where, extra=' '.join(extra)))
        name, host, plat = vals.get("name", ""), vals.get("host", ""), vals.get("platform", "")
        partial = bool(name) and not host and not plat
        if not name or (not partial and (not host or not plat)):
            res.errors.append(_("{where}: nome, IP e plataforma são obrigatórios — ou só o nome (com IP e plataforma vazios) para marcar um já cadastrado ({raw!r})", where=where, raw=raw.strip()))
            continue
        if not _NAME.match(name):
            res.errors.append(_("{where}: nome '{v}' inválido (use letras, números, '-', '_' ou '.', sem espaços)", where=where, v=name))
            continue
        if not partial and not _valid_host(host):
            res.errors.append(_("{where}: IP/host '{host}' inválido", where=where, host=host))
            continue
        if not partial:
            p, series = resolve_platform(plat)
            if p not in PLATFORMS or (series and series not in SERIES.get(p, set())):
                res.errors.append(_("{where}: plataforma '{plat}' inválida", where=where, plat=plat))
                continue
        tags = [t for t in re.split(r"[\s,;|+]+", vals.get("tags", "")) if t and t not in ("-", "--")]
        bad_tags = [t for t in tags if not _TAG.match(t)]
        if bad_tags:
            res.errors.append(_("{where}: tag inválida: {bad_tags} (letras, números, '-', '_', '.', ':')", where=where, bad_tags=', '.join(bad_tags)))
            continue
        if normalize_tags:
            fixed = [(t, normalize_tag(t)) for t in tags]
            changed = [f"{a} → {b}" for a, b in fixed if a != b]
            if changed:
                res.warnings.append(_("{where}: tag gravada na grafia padrão: {changed}", where=where, changed=', '.join(changed)))
            tags = list(dict.fromkeys(b for _unused, b in fixed))
        cred = vals.get("credential", "")
        if cred and not _NAME.match(cred):
            res.errors.append(_("{where}: perfil de credencial '{cred}' inválido", where=where, cred=cred))
            continue
        jump = vals.get("jump_host", "").strip().lower()
        if jump in NO_JUMP:
            jump = "direto"
        if jump and jump != "direto":
            if not _JUMP.match(jump):
                res.errors.append(_("{where}: jump host '{jump}' inválido", where=where, jump=jump))
                continue
            if known_jumps is not None and jump not in known_jumps:
                res.errors.append(_("{where}: jump host '{jump}' não existe (cadastre em Configurações → Jump hosts)", where=where, jump=jump))
                continue
        if not jump and default_jump:
            jump = default_jump
        if partial and not (tags or cred or jump or any(vals.get(k) for k in ("group", "site", "port", "role"))):
            res.errors.append(_("{where}: só o nome '{v}', sem nada para atualizar", where=where, v=name))
            continue
        port_s = vals.get("port", "")
        if port_s:
            if not port_s.isdigit() or not 1 <= int(port_s) <= 65535:
                hint = (_(" — parece tag: a coluna porta vem antes de tags (deixe vazia ou '-' para 22)")
                        if re.search(r"[A-Za-z]", port_s) else "")
                res.errors.append(_("{where}: porta '{port_s}' inválida (1 a 65535){hint}", where=where, port_s=port_s, hint=hint))
                continue
            port = int(port_s)
        else:
            port = None if partial else default_port
        key = name.lower()
        if key in seen_names:
            res.errors.append(_("{where}: nome '{v}' repetido (já na linha {key})", where=where, v=name, key=seen_names[key]))
            continue
        seen_names[key] = no
        if not partial:
            if (host, port) in seen_addr:
                res.warnings.append(_("{where}: {host}:{port} também está na linha {port2}", where=where, host=host, port=port, port2=seen_addr[(host, port)]))
            seen_addr.setdefault((host, port), no)
        res.entries.append(Entry(no, name, host, plat.strip().lower(), vals.get("group", ""), vals.get("site", ""),
                                 port, vals.get("role", ""), tags, cred, jump))
        if jump and jump_problems and jump in jump_problems:
            bad_chain.setdefault(jump, []).append(no)
    res.order = order
    for jn, nos in bad_chain.items():
        lst = ", ".join(map(str, nos[:10])) + (_(" e mais {n}", n=len(nos) - 10) if len(nos) > 10 else "")
        res.warnings.append(_("jump host '{jn}' com caminho inválido ({jn2}): {n} equipamento(s) não vão conectar até corrigir em Configurações → Jump hosts — linha(s) {lst}", jn=jn, jn2=(jump_problems or {})[jn], n=len(nos), lst=lst))
    if no_port:
        lst = ", ".join(map(str, no_port[:10])) + (_(" e mais {n}", n=len(no_port) - 10) if len(no_port) > 10 else "")
        res.warnings.insert(0, _("{n} linha(s) sem a coluna porta (nome ip plataforma grupo site tags [credencial]): a 6ª coluna foi lida como tags e a porta ficou {default_port} — linhas {lst}", n=len(no_port), default_port=default_port, lst=lst))
    return res


@dataclass
class ImportReport:
    added: list[str] = field(default_factory=list)
    updated: list[tuple[str, list[str]]] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    groups_created: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)     # só-marcação de nome que não está no inventário


NEW_INVENTORY = ("# Inventário de equipamentos do NOC Automation Toolkit (gerado por: noc-toolkit inventory-import)\n# Senhas NÃO são aceitas aqui.\ndefaults:\n  credential: default\n  port: 22\ngroups: {}\ndevices: []\n")


def apply_entries(data: Any, entries: list[Entry], only_new: bool = False, replace_tags: bool = False) -> ImportReport:
    """Mescla as entradas no YAML (ruamel, round-trip). Atualiza só host, plataforma, grupo, site e porta
    (e funcao/tags/credencial, quando vierem no TXT) dos equipamentos que já existem; o resto é mantido.
    As tags do TXT são somadas às que o equipamento já tem (``replace_tags`` substitui)."""
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    rep = ImportReport()
    if data.get("devices") is None:
        data["devices"] = CommentedSeq()
    if data.get("groups") is None:
        data["groups"] = CommentedMap()
    devices, groups = data["devices"], data["groups"]
    index = {str(d.get("name", "")).lower(): d for d in devices if isinstance(d, dict)}
    for e in entries:
        if e.group and e.group not in groups:
            g = CommentedMap()
            g["role"] = e.group
            g["tags"] = CommentedSeq([e.group])
            g["tags"].fa.set_flow_style()
            groups[e.group] = g
            rep.groups_created.append(e.group)
        cur = index.get(e.name.lower())
        new = e.as_yaml()
        if cur is None and e.partial:
            rep.not_found.append(e.name)
            continue
        if cur is not None and "tags" in new and not replace_tags:
            old_tags = [str(t) for t in (cur.get("tags") or [])]
            have = {normalize_tag(o) for o in old_tags}         # Regiao_Sul já conta como regiao-sul
            new["tags"] = old_tags + [t for t in new["tags"] if normalize_tag(t) not in have]
        if cur is None:
            node = CommentedMap()
            for k, v in new.items():
                if k == "tags":
                    v = CommentedSeq(v)
                    v.fa.set_flow_style()
                node[k] = v
            devices.append(node)
            index[e.name.lower()] = node
            rep.added.append(e.name)
            continue
        if only_new and not e.partial:
            rep.skipped.append(e.name)
            continue
        changes = []
        for k in ("host", "platform", "group", "site", "port", "role", "tags", "credential", "jump_host"):
            if k not in new:
                continue
            old = cur.get(k)
            if (list(old) if k == "tags" and old is not None else old) != new[k] and str(old) != str(new[k]):
                show = (lambda v: ", ".join(map(str, v)) if isinstance(v, (list, tuple)) or
                        hasattr(v, "append") else v)
                changes.append(f"{k}: {show(old) if old is not None else '—'} → {show(new[k])}")
                v = new[k]
                if k == "tags":
                    v = CommentedSeq(v)
                    v.fa.set_flow_style()
                if k in cur:
                    cur[k] = v
                else:                       # campo novo: entra logo após o vizinho lógico (ex.: port após platform)
                    order = ["name", "host", "platform", "port", "group", "site", "role", "tags", "credential",
                             "jump_host"]
                    prev = [x for x in order[:order.index(k)] if x in cur]
                    pos = list(cur.keys()).index(prev[-1]) + 1 if prev else len(cur)
                    cur.insert(pos, k, v)
        if changes:
            rep.updated.append((e.name, changes))
        else:
            rep.unchanged.append(e.name)
    return rep


@dataclass
class RenameChange:
    where: str              # "defaults", "grupo borda", "SW-01"
    before: list[str]
    after: list[str]


def rename_tag(data: Any, old: str, new: str | None, exact: bool = False) -> list[RenameChange]:
    """Troca a tag ``old`` por ``new`` em defaults, groups e devices (sem duplicar; comentários mantidos).

    Por padrão casa todas as grafias parecidas de ``old`` (Regiao_Sul, regiao-sul, REGIAO.SUL);
    com ``exact`` só a grafia informada (sem diferenciar maiúsculas). ``new=None`` remove a tag (tag-remove);
    a lista que fica vazia sai do arquivo."""
    from ruamel.yaml.comments import CommentedSeq

    key = old.lower() if exact else normalize_tag(old)
    match = (lambda t: t.lower() == key) if exact else (lambda t: normalize_tag(t) == key)
    nodes: list[tuple[str, Any]] = []
    if isinstance(data.get("defaults"), dict):
        nodes.append(("defaults", data["defaults"]))
    for gname, g in (data.get("groups") or {}).items():
        if isinstance(g, dict):
            nodes.append((f"grupo {gname}", g))
    for d in data.get("devices") or []:
        if isinstance(d, dict):
            nodes.append((str(d.get("name", "?")), d))
    changes = []
    for where, node in nodes:
        tags = node.get("tags")
        if tags is None:
            continue
        before = [str(tags)] if isinstance(tags, str) else [str(t) for t in tags]
        if not any(match(t) for t in before):
            continue
        after: list[str] = []
        for t in before:
            t2 = new if match(t) else t
            if t2 is not None and t2.lower() not in {a.lower() for a in after}:
                after.append(t2)
        if after == before:
            continue
        if not after:
            del node["tags"]
            changes.append(RenameChange(where, before, after))
            continue
        seq = CommentedSeq(after)
        flow = getattr(getattr(tags, "fa", None), "flow_style", lambda: True)()
        if flow or flow is None:
            seq.fa.set_flow_style()
        node["tags"] = seq
        changes.append(RenameChange(where, before, after))
    return changes


def _tag_nodes(data: Any) -> list[tuple[str, Any]]:
    nodes: list[tuple[str, Any]] = []
    if isinstance(data.get("defaults"), dict):
        nodes.append(("defaults", data["defaults"]))
    for gname, g in (data.get("groups") or {}).items():
        if isinstance(g, dict):
            nodes.append((f"grupo {gname}", g))
    for d in data.get("devices") or []:
        if isinstance(d, dict):
            nodes.append((str(d.get("name", "?")), d))
    return nodes


def fix_tags(data: Any, normalize: bool = False) -> list[RenameChange]:
    """Separa tags juntadas (``[a+b]``, ``"a, b"``, ``[a b]``) em defaults, groups e devices; texto vira lista.
    ``normalize`` também aplica a grafia padrão (minúsculas, '-'). Sem duplicar; comentários mantidos."""
    from ruamel.yaml.comments import CommentedSeq

    changes = []
    for where, node in _tag_nodes(data):
        tags = node.get("tags")
        if tags is None:
            continue
        is_text = isinstance(tags, str)
        before = [str(tags)] if is_text else [str(t) for t in tags]
        after: list[str] = []
        for t in before:
            for part in re.split(r"[\s,;|+]+", t):
                part = normalize_tag(part) if normalize else part.strip()
                if part and part.lower() not in {a.lower() for a in after}:
                    after.append(part)
        if after == before and not is_text:
            continue
        seq = CommentedSeq(after)
        flow = True if is_text else getattr(getattr(tags, "fa", None), "flow_style", lambda: True)()
        if flow or flow is None:
            seq.fa.set_flow_style()
        node["tags"] = seq
        changes.append(RenameChange(where, before, after))
    return changes


def ensure_inventory(path: Path) -> bool:
    """Cria um inventário vazio (permissão 640) se não existir. Retorna True se criou."""
    if path.exists():
        return False
    from .filelock import locked
    with locked(path, mode=0o640):
        if path.exists():                    # outro processo criou enquanto esta esperava a trava
            return False
        path.write_text(NEW_INVENTORY, encoding="utf-8")
        path.chmod(0o640)
    return True
