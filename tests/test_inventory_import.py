from pathlib import Path

import pytest

from noc_toolkit.cli import main
from noc_toolkit.core.inventory import InventoryError, load_inventory
from noc_toolkit.core.inventory_import import detect_delimiter, parse_txt

ROOT = Path(__file__).resolve().parents[1]


def test_parse_spaces_quotes_and_defaults():
    r = parse_txt('# comentário\nA-01 10.0.0.1 huawei_ne borda "Filial Norte" 2222\nB-01 10.0.0.2 juniper - - \n',
                  default_port=2200)
    assert not r.errors and r.delimiter == " "
    a, b = r.entries
    assert (a.name, a.host, a.platform, a.group, a.site, a.port) == ("A-01", "10.0.0.1", "huawei_ne", "borda",
                                                                       "Filial Norte", 2222)
    assert (b.group, b.site, b.port) == ("", "", 2200)


@pytest.mark.parametrize("sep", [";", ",", "|", "\t"])
def test_delimiters_and_header(sep):
    text = sep.join(["Porta", "Nome", "IP", "Plataforma", "Site", "Grupo"]) + "\n" + \
        sep.join(["2022", "OLT-1", "10.30.0.1", "huawei_olt", "Filial Sul", "olt"]) + "\n"
    r = parse_txt(text)
    assert detect_delimiter(text.splitlines()) == sep and r.header
    e = r.entries[0]
    assert (e.name, e.port, e.site, e.group, e.platform) == ("OLT-1", 2022, "Filial Sul", "olt", "huawei_olt")


def test_validation_errors():
    r = parse_txt("A 10.0.0.300 huawei\nB 10.0.0.2 mikrotik\nC 10.0.0.3 huawei g s 0\nD 10.0.0.4 huawei g s 70000\n"
                  "E 10.0.0.5\nF 10.0.0.6 huawei\nF 10.0.0.7 huawei\n'G H' 10.0.0.8 huawei\nI 10.0.0.6 huawei\n")
    msgs = " | ".join(r.errors)
    assert "10.0.0.300" in msgs and "mikrotik" in msgs and "'0'" in msgs and "'70000'" in msgs
    assert "obrigatórios" in msgs and "repetido" in msgs and "inválido (use letras" in msgs
    assert [e.name for e in r.entries] == ["F", "I"]
    assert any("10.0.0.6:22" in w for w in r.warnings)                # mesmo IP:porta em dois nomes


def test_hostnames_and_ipv6():
    r = parse_txt("A olt01.noc.local zte_c600\nB 2001:db8::1 nokia\n")
    assert not r.errors and r.entries[1].host == "2001:db8::1"


def test_cli_creates_inventory_with_port(tmp_path):
    inv = tmp_path / "inventory" / "devices.yaml"
    txt = tmp_path / "lista.txt"
    txt.write_text("SW-1 10.40.0.7 huawei_s acesso Matriz 22022\nRT-1 10.0.0.1 cisco_xr core - \n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 0
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["SW-1"].port == 22022 and devs["SW-1"].series == "s" and devs["SW-1"].role == "acesso"
    assert devs["RT-1"].port == 22 and devs["RT-1"].site == ""
    assert "port: 22022" in inv.read_text() and oct(inv.stat().st_mode & 0o777) == "0o640"


def test_cli_updates_preserving_comments(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text((ROOT / "inventory" / "devices.example.yaml").read_text())
    before = inv.read_text()
    txt = tmp_path / "l.txt"
    txt.write_text("BORDA-JN-01;10.255.0.11;juniper_mx;borda;Matriz;2222\nNOVO;10.9.9.9;huawei;agg;Matriz;\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 0
    after = inv.read_text()
    assert after.count("#") == before.count("#")                       # comentários preservados
    assert "expected_peers" in after and list(tmp_path.glob("devices.yaml.bak-*"))
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["BORDA-JN-01"].port == 2222 and devs["BORDA-JN-01"].credential == "juniper"
    assert devs["NOVO"].port == 22
    block = after[after.index("name: BORDA-JN-01"):]
    assert block.index("port: 2222") < block.index("group: borda")     # inserida no lugar lógico
    # idempotente
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--no-backup"]) == 0
    assert inv.read_text() == after


def test_cli_errors_dry_run_only_new(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    txt = tmp_path / "l.txt"
    txt.write_text("A 10.0.0.1 huawei g s 22\nB 10.0.0.300 huawei\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 3 and not inv.exists()
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--skip-invalid", "--dry-run"]) == 0
    assert not inv.exists() and "name: A" in capsys.readouterr().out
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--skip-invalid"]) == 0
    txt.write_text("A 10.0.0.99 huawei g s 2222\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--only-new", "--no-backup"]) == 0
    assert load_inventory(inv)[0].host == "10.0.0.1"


def test_inventory_rejects_bad_port(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text("devices:\n  - {name: A, host: 10.0.0.1, platform: huawei, port: 70000}\n")
    with pytest.raises(InventoryError, match="porta"):
        load_inventory(inv)


def test_ssh_session_uses_inventory_port():
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    s = SSHSession(Device("A", "10.0.0.1", "huawei", port=2222), Credential("default", "u", password="x"), {})
    assert s._params()["port"] == 2222


def test_example_txt_is_valid():
    r = parse_txt((ROOT / "inventory" / "devices.example.txt").read_text())
    assert not r.errors and len(r.entries) == 7 and r.entries[1].port == 2222
    assert [e.platform for e in r.entries[-2:]] == ["a10", "juniper_srx"]        # CGNAT dedicado


# ---- marcações (tags) e credencial ---------------------------------------------------------------------------

MANUAL = """# cadastrado à mão
defaults:
  credential: default
groups:
  borda: {role: borda, tags: [borda]}
devices:
  - name: BORDA-HW-01   # comentário manual
    host: 10.255.0.1
    platform: huawei_ne
    group: borda
    bgp: {expected_peers: [192.0.2.1]}
  - name: SW-01
    host: 10.40.0.7
    platform: huawei_s
    tags: [manual]
"""


def test_parse_tags_and_credential_positional():
    r = parse_txt('A 10.0.0.1 huawei_s g s 22 "senha-legada+regiao-sul" legado\n'
                  "B 10.0.0.2 huawei_s - - - regiao-norte,x\n"
                  "C - - - - - regiao-sul\n")
    assert not r.errors, r.errors
    a, b, c = r.entries
    assert (a.tags, a.credential) == (["senha-legada", "regiao-sul"], "legado")
    assert b.tags == ["regiao-norte", "x"] and b.port == 22
    assert c.partial and c.tags == ["regiao-sul"] and c.port is None and c.as_yaml() == {"name": "C",
                                                                                         "tags": ["regiao-sul"]}


@pytest.mark.parametrize("line,msg", [
    ("A 10.0.0.1 - - - - x", "obrigatórios"),               # IP sem plataforma
    ("A - - - - -", "sem nada para atualizar"),
    ("A 10.0.0.1 huawei_s - - - tag/ruim", "tag inválida"),
    ("A 10.0.0.1 huawei_s - - - ok perfil/ruim", "credencial"),
])
def test_parse_tag_errors(line, msg):
    r = parse_txt(line + "\n")
    assert r.errors and msg in r.errors[0], r.errors


def test_header_only_name_and_tags():
    r = parse_txt("nome;tags;credencial\nBORDA-HW-01;senha-legada;legado\nSW-01;regiao-sul;\n")
    assert not r.errors and [e.partial for e in r.entries] == [True, True]


def _inv(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(MANUAL, encoding="utf-8")
    return inv


def test_mark_existing_keeps_manual_fields_and_sums_tags(tmp_path, capsys):
    inv = _inv(tmp_path)
    src = tmp_path / "marcar.txt"
    src.write_text("nome;tags;credencial\nBORDA-HW-01;senha-legada+regiao-sul;legado\nsw-01;regiao-sul;\n"
                   "NAO-EXISTE;regiao-sul;\n", encoding="utf-8")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"]) == 0
    out = capsys.readouterr()
    assert "1 não cadastrado(s)" in out.out and "NAO-EXISTE" in out.err
    text = inv.read_text(encoding="utf-8")
    assert "# comentário manual" in text and "expected_peers" in text and "NAO-EXISTE" not in text
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["BORDA-HW-01"].tags == ["borda", "senha-legada", "regiao-sul"]       # grupo + marcação
    assert devs["BORDA-HW-01"].credential == "legado" and devs["BORDA-HW-01"].host == "10.255.0.1"
    assert devs["SW-01"].tags == ["manual", "regiao-sul"]                              # somou
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"]) == 0  # idempotente
    assert "0 atualizado(s), 2 sem alteração" in capsys.readouterr().out

    src.write_text("SW-01 - - - - - so-esta\n", encoding="utf-8")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup", "--replace-tags"]) == 0
    assert {d.name: d for d in load_inventory(inv)}["SW-01"].tags == ["so-esta"]


def test_only_new_still_marks_existing(tmp_path):
    inv = _inv(tmp_path)
    src = tmp_path / "x.txt"
    src.write_text("SW-01 10.9.9.9 huawei_s - - - nova\nSW-01X - - - - - y\nNOVO 10.1.1.1 huawei_s - - - z\n"
                   .replace("SW-01X", "BORDA-HW-01"), encoding="utf-8")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup", "--only-new"]) == 0
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["SW-01"].host == "10.40.0.7" and "nova" not in devs["SW-01"].tags    # cadastro completo: mantido
    assert "y" in devs["BORDA-HW-01"].tags and devs["NOVO"].tags == ["z"]


def test_filters_tag_and_credential(tmp_path, capsys):
    inv = _inv(tmp_path)
    src = tmp_path / "m.txt"
    src.write_text("nome;tags;credencial\nBORDA-HW-01;regiao-sul;legado\nSW-01;regiao-sul;\n", encoding="utf-8")
    main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"])
    capsys.readouterr()

    def targets(*flt):
        main(["system", "--dry-run", "--inventory", str(inv), *flt])
        return sorted(ln.split()[0] for ln in capsys.readouterr().out.splitlines()[1:] if ln.startswith("  "))
    assert targets("-t", "REGIAO-SUL") == ["BORDA-HW-01", "SW-01"]
    assert targets("-c", "legado") == ["BORDA-HW-01"]
    assert targets("-t", "regiao-sul", "-c", "default") == ["SW-01"]
    assert targets("-t", "borda") == ["BORDA-HW-01"]                    # tag do grupo continua valendo


# ---- grafia padrão das tags e tag-rename -----------------------------------------------------------------------

def test_import_normalizes_tags_and_merges_by_spelling(tmp_path, capsys):
    from noc_toolkit.core.inventory import normalize_tag
    assert normalize_tag(" Regiao_Sul ") == "regiao-sul" == normalize_tag("REGIAO.SUL") == normalize_tag("regiao--sul")
    r = parse_txt("A 10.0.0.1 huawei_s - - - Regiao_Sul+regiao-sul+X.Y\n")
    assert r.entries[0].tags == ["regiao-sul", "x-y"] and "grafia padrão" in r.warnings[0]
    r = parse_txt("A 10.0.0.1 huawei_s - - - Regiao_Sul\n", normalize_tags=False)
    assert r.entries[0].tags == ["Regiao_Sul"] and not r.warnings

    inv = _inv(tmp_path)
    inv.write_text(inv.read_text().replace("tags: [manual]", "tags: [manual, Regiao_Sul]"), encoding="utf-8")
    src = tmp_path / "m.txt"
    src.write_text("SW-01 - - - - - regiao-sul+nova\n", encoding="utf-8")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"]) == 0
    assert {d.name: d for d in load_inventory(inv)}["SW-01"].tags == ["manual", "Regiao_Sul", "nova"]  # sem duplicar
    src.write_text("SW-01 - - - - - Outra_Tag\n", encoding="utf-8")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup", "--no-normalize-tags"]) == 0
    assert "Outra_Tag" in {d.name: d for d in load_inventory(inv)}["SW-01"].tags


TAGGED = """# inventário manual
defaults:
  tags: [rede]
groups:
  borda:
    role: borda
    tags:           # bloco, não fluxo
      - borda
      - Regiao_Sul
devices:
  - name: A   # comentário
    host: 10.0.0.1
    platform: huawei_s
    group: borda
    tags: [regiao-sul, x]
  - name: B
    host: 10.0.0.2
    platform: huawei_s
    tags: [REGIAO.SUL, regiao-norte]
  - name: C
    host: 10.0.0.3
    platform: huawei_s
"""


def test_tag_rename_all_spellings_keeps_comments_and_backup(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    inv.write_text(TAGGED, encoding="utf-8")
    assert main(["tag-rename", "Regiao_Sul", "sul", "--inventory", str(inv), "--dry-run"]) == 0
    assert "3 ponto(s) do inventário mudariam" in capsys.readouterr().out and inv.read_text() == TAGGED
    assert main(["tag-rename", "Regiao_Sul", "sul", "--inventory", str(inv)]) == 0
    out = capsys.readouterr().out
    assert "grupo borda" in out and "Backup:" in out and list(tmp_path.glob("devices.yaml.bak-*"))
    text = inv.read_text()
    assert "# comentário" in text and "# bloco, não fluxo" in text and "      - sul" in text   # bloco mantido
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["A"].tags == ["rede", "borda", "sul", "x"]          # grupo + equipamento, sem repetir 'sul'
    assert devs["B"].tags == ["rede", "sul", "regiao-norte"] and devs["C"].tags == ["rede"]
    assert main(["tag-rename", "regiao-sul", "sul", "--inventory", str(inv)]) == 3   # nada mais para trocar
    assert "nada alterado" in capsys.readouterr().out


def test_tag_rename_exact_and_invalid(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    inv.write_text(TAGGED, encoding="utf-8")
    assert main(["tag-rename", "REGIAO.SUL", "sul", "--exact", "--inventory", str(inv), "--no-backup"]) == 0
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["B"].tags == ["rede", "sul", "regiao-norte"] and "regiao-sul" in devs["A"].tags   # só a grafia exata
    assert main(["tag-rename", "x", "com espaço", "--inventory", str(inv)]) == 3
    assert "inválida" in capsys.readouterr().err


def test_report_shows_tags_and_search_mentions_tag(tmp_path):
    main(["bgp", "--demo", "-q", "-o", str(tmp_path)])
    html = next(tmp_path.glob("bgp_health_*.html")).read_text(encoding="utf-8")
    assert '<span class="tag" title="marcação (filtre com -t transito)">transito</span>' in html
    assert ", tag...\"" in html
    from pathlib import Path as P
    for t in (P(__file__).resolve().parent.parent / "noc_toolkit" / "templates").glob("*_health.html"):
        assert 'class="tag"' in t.read_text(encoding="utf-8"), t.name


def test_tag_remove(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    inv.write_text(TAGGED, encoding="utf-8")
    assert main(["tag-remove", "regiao-sul", "--inventory", str(inv), "--dry-run"]) == 0
    assert "3 ponto(s) do inventário mudariam" in capsys.readouterr().out and inv.read_text() == TAGGED
    assert main(["tag-remove", "regiao-sul", "--inventory", str(inv), "--no-backup"]) == 0
    assert "sem 'regiao-sul'" in capsys.readouterr().out
    text = inv.read_text()
    assert "# comentário" in text and "Regiao_Sul" not in text and "REGIAO.SUL" not in text
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["A"].tags == ["rede", "borda", "x"] and devs["B"].tags == ["rede", "regiao-norte"]
    assert main(["tag-remove", "x", "--inventory", str(inv), "--no-backup"]) == 0      # lista vazia sai do arquivo
    assert "(sem tags)" in capsys.readouterr().out
    import yaml
    a = next(d for d in yaml.safe_load(inv.read_text())["devices"] if d["name"] == "A")
    assert "tags" not in a
    assert main(["tag-remove", "nao-existe", "--inventory", str(inv)]) == 3


JOINED = """# inventário manual
defaults:
  tags: rede, padrao        # texto em vez de lista
groups:
  acesso:
    tags:
      - acesso
      - regiao sul
devices:
  - name: A   # comentário
    host: 10.0.0.1
    platform: huawei_s
    group: acesso
    tags: [su-pr-parana+senha-nova]
  - name: B
    host: 10.0.0.2
    platform: huawei_s
    tags: [ok, Regiao_Sul;ok]
  - name: C
    host: 10.0.0.3
    platform: huawei_s
    tags: [certa]
"""


def test_tag_fix_preview_write_and_idempotent(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    inv.write_text(JOINED, encoding="utf-8")
    assert main(["tag-fix", "--inventory", str(inv), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "4 ponto(s) do inventário seriam corrigidos" in out and inv.read_text() == JOINED
    assert "[su-pr-parana+senha-nova]  →  [su-pr-parana, senha-nova]" in out
    assert main(["tag-fix", "--inventory", str(inv)]) == 0
    assert "Backup:" in capsys.readouterr().out and list(tmp_path.glob("devices.yaml.bak-*"))
    text = inv.read_text()
    assert "# comentário" in text and "# texto em vez de lista" in text and "      - regiao" in text
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["A"].tags == ["rede", "padrao", "acesso", "regiao", "sul", "su-pr-parana", "senha-nova"]
    assert devs["B"].tags == ["rede", "padrao", "ok", "Regiao_Sul"]          # sem duplicar 'ok'
    assert devs["C"].tags == ["rede", "padrao", "certa"]
    assert main(["tag-fix", "--inventory", str(inv)]) == 0
    assert "nada alterado" in capsys.readouterr().out


def test_tag_fix_normalize(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(JOINED, encoding="utf-8")
    assert main(["tag-fix", "--inventory", str(inv), "--normalize", "--no-backup"]) == 0
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["B"].tags == ["rede", "padrao", "ok", "regiao-sul"]
    assert not list(tmp_path.glob("devices.yaml.bak-*"))


# ---- CSV (planilha) ---------------------------------------------------------------------------------------------

def test_example_csv_parses_like_txt():
    csv_r = parse_txt((ROOT / "inventory" / "devices.example.csv").read_text(encoding="utf-8"))
    txt_r = parse_txt((ROOT / "inventory" / "devices.example.txt").read_text(encoding="utf-8"))
    assert not csv_r.errors and csv_r.delimiter == ";" and csv_r.header
    assert [e.name for e in csv_r.entries] == [e.name for e in txt_r.entries]
    a = {e.name: e for e in csv_r.entries}
    assert a["BORDA-HW-01"].tags == ["senha-legada", "regiao-sul"] and a["BORDA-HW-01"].credential == "legado"
    assert a["BORDA-JN-01"].port == 2222 and a["OLT-NORTE-01"].port == 22 and a["PE-XR-01"].site == "Filial Sul"


def test_csv_quotes_comma_and_excel_encoding(tmp_path, capsys):
    r = parse_txt('Nome,Endereço IP,Plataforma,Grupo,Site,Porta,Tags\n'
                  'SW-01,10.0.0.1,huawei_s,acesso,"Filial, Norte",22,"regiao-sul,senha-nova"\n')
    assert not r.errors, r.errors
    e = r.entries[0]
    assert e.site == "Filial, Norte" and e.tags == ["regiao-sul", "senha-nova"] and e.host == "10.0.0.1"

    src = tmp_path / "planilha.csv"                       # "CSV (separado por vírgulas)" do Excel pt-BR
    src.write_bytes("nome;ip;plataforma;grupo;site\nSW-02;10.0.0.2;huawei_s;acesso;São José\n".encode("cp1252"))
    inv = tmp_path / "devices.yaml"
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"]) == 0
    assert "lido como Windows-1252 (Excel)" in capsys.readouterr().out
    assert load_inventory(inv)[0].site == "São José"

    src.write_bytes("﻿nome;ip;plataforma\nSW-03;10.0.0.3;huawei_s\n".encode("utf-8"))   # UTF-8 com BOM
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup"]) == 0
    assert "lido como" not in capsys.readouterr().out


def test_without_port_column_tags_are_read():
    """Arquivo sem a coluna porta (nome ip plataforma grupo site tags): antes dava 'porta inválida'."""
    from noc_toolkit.core.inventory_import import parse_txt
    txt = ("SW-RS-01 10.1.1.1 huawei_s acesso POA su-rs-capital+su-rs-litoral\n"
           "SW-RS-02;10.1.1.2;huawei_s;acesso;POA;su-rs-capital+su-rs-litoral;legado\n")
    r = parse_txt(txt.replace(";", " "))
    assert not r.errors and len(r.entries) == 2
    assert all(e.port == 22 and e.tags == ["su-rs-capital", "su-rs-litoral"] for e in r.entries)
    assert r.entries[1].credential == "legado"
    assert len(r.warnings) == 1 and "2 linha(s) sem a coluna porta" in r.warnings[0]
    # com porta numérica nada muda; com cabeçalho explícito o erro continua, com a dica
    r = parse_txt("SW-1;10.1.1.1;huawei_s;acesso;POA;2222;a+b;legado\n")
    assert r.entries[0].port == 2222 and r.entries[0].tags == ["a", "b"] and not r.warnings
    r = parse_txt("nome;ip;plataforma;porta\nSW-1;10.1.1.1;huawei_s;abc\n")
    assert "parece tag" in r.errors[0]


def test_import_creates_new_tags(tmp_path):
    from noc_toolkit.core.inventory_import import apply_entries, parse_txt
    from ruamel.yaml import YAML
    y = YAML()
    data = y.load("devices:\n  - {name: A, host: 10.0.0.1, platform: huawei, tags: [antiga]}\n")
    rep = apply_entries(data, parse_txt("B 10.0.0.2 huawei_s acesso POA su-rs-capital+su-rs-litoral\n").entries)
    assert rep.added == ["B"]
    b = [d for d in data["devices"] if d["name"] == "B"][0]
    assert list(b["tags"]) == ["su-rs-capital", "su-rs-litoral"]


def _xlsx(rows) -> bytes:
    import io
    from openpyxl import Workbook
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_import_and_mapping(tmp_path):
    from noc_toolkit.core.inventory_import import (ImportFileError, decode_upload, new_tags, read_source,
                                                   suggest_columns)
    data = _xlsx([["IP", "Nome", "Modelo", "Etiquetas"], ["10.0.0.1", "SW-A", "huawei_s", "su-rs-capital+nova"],
                  ["10.0.0.2", "SW-B", "huawei_s", None], [None, None, None, None]])
    text = decode_upload(data, "lista.xlsx")
    assert text.splitlines()[0] == "IP;Nome;Modelo;Etiquetas" and len(text.splitlines()) == 3
    sug = suggest_columns(text)
    assert sug["ncols"] == 4 and sug["samples"][1] == ["SW-A", "SW-B"]
    # cabeçalho não reconhecido (Modelo/Etiquetas): mapeamento explícito
    r = parse_txt(text, columns=["host", "name", "platform", "tags"], skip_header=True)
    assert not r.errors and [e.name for e in r.entries] == ["SW-A", "SW-B"] and r.entries[0].tags == ["su-rs-capital", "nova"]
    with pytest.raises(ImportFileError, match="nome"):
        parse_txt(text, columns=["host", "host", "platform", "tags"])
    # porta numérica vinda como 22.0
    t2 = decode_upload(_xlsx([["X", "10.0.0.3", "huawei", "g", "s", 2222.0]]), "a.xlsx")
    assert parse_txt(t2).entries[0].port == 2222
    p = tmp_path / "l.xlsx"
    p.write_bytes(data)
    assert read_source(p)[1] == "planilha .xlsx"
    with pytest.raises(ImportFileError, match="xlsx válida"):
        decode_upload(b"PK\x03\x04lixo", "x.xlsx")
    with pytest.raises(ImportFileError, match=".xls antiga"):
        decode_upload(b"\xd0\xcf\x11\xe0", "x.xls")
    assert decode_upload(b"PK-SW-01 10.0.0.1 huawei\n", "a.txt").startswith("PK-SW-01")   # não confunde com zip
    nt = new_tags(r.entries, {"su-rs-capital", "regiao-sul"})
    assert [t["tag"] for t in nt] == ["nova"]
    nt = new_tags(parse_txt("A 1.1.1.1 huawei g s 22 regiaosul\n").entries, {"regiao-sul"})
    assert nt == [{"tag": "regiaosul", "count": 1, "similar": "regiao-sul"}]


def test_cli_columns_and_xlsx(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    src = tmp_path / "l.xlsx"
    src.write_bytes(_xlsx([["Nome", "IP", "Modelo", "Etiquetas"], ["SW-A", "10.0.0.1", "huawei_s", "x+y"]]))
    rc = main(["inventory-import", str(src), "--inventory", str(inv), "--columns", "nome,ip,plataforma,tags", "--no-hostkeys"])
    out = capsys.readouterr().out
    assert rc == 0 and "Tags novas (serão criadas): x (1), y (1)" in out
    assert "SW-A" in inv.read_text()
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--columns", "nome,abc"]) == 3


def test_cli_map_tag(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    inv.write_text("devices:\n  - {name: A, host: 10.0.0.1, platform: huawei, tags: [regiao-sul]}\n")
    src = tmp_path / "l.txt"
    src.write_text("B 10.0.0.2 huawei_s g s 22 regiaosul\n")
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--dry-run", "--no-hostkeys"]) == 0
    assert "--map-tag regiaosul=regiao-sul" in capsys.readouterr().out
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--map-tag", "regiaosul=nao-existe"]) == 3
    assert main(["inventory-import", str(src), "--inventory", str(inv), "--no-backup", "--no-hostkeys",
                 "--map-tag", "regiaosul=regiao-sul"]) == 0
    out = capsys.readouterr().out
    assert "tag trocada: regiaosul → regiao-sul em 1" in out and "Tags novas" not in out
    assert "regiaosul" not in inv.read_text()
