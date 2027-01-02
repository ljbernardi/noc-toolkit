#!/usr/bin/env python3
"""Notas de release de uma versão, para o fluxo .github/workflows/release.yml.

Uso:
  python scripts/release_notes.py              # versão atual (pyproject.toml)
  python scripts/release_notes.py 0.15.1       # versão específica
  python scripts/release_notes.py --check      # só confere se a versão está igual nos 3 arquivos

Ordem: .github/release-notes/vX.Y.Z.md (texto escrito à mão, ex.: release que junta várias versões)
ou a seção "## [X.Y.Z]" do CHANGELOG.md. Sai com erro se a versão não estiver no CHANGELOG — assim
uma versão nunca é publicada sem notas.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# NOC_ROOT permite rodar este script sobre outro checkout (ex.: o código de uma tag antiga)
ROOT = Path(os.environ.get("NOC_ROOT") or Path(__file__).resolve().parent.parent).resolve()


def versions() -> dict[str, str]:
    """Versão declarada em cada arquivo que a carrega."""
    found = {}
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    found["pyproject.toml"] = m[1] if m else ""
    m = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "noc_toolkit/__init__.py").read_text(encoding="utf-8"))
    found["noc_toolkit/__init__.py"] = m[1] if m else ""
    m = re.search(r"const VERSION\s*=\s*'([^']+)'", (ROOT / "web/index.php").read_text(encoding="utf-8"))
    found["web/index.php"] = m[1] if m else ""
    return found


def changelog_section(version: str) -> str | None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    if not m:
        return None
    body = re.sub(r"\n-{3,}\s*$", "", m[1].strip()).strip()
    return body or None


REPO = "ljbernardi/noc-toolkit"


def install_section(version: str) -> str:
    """Como instalar a versão pelos anexos da release (sem clonar o repositório)."""
    whl = f"noc_toolkit-{version}-py3-none-any.whl"
    tgz = f"noc-toolkit-{version}-arquivos.tar.gz"
    return f"""### Instalar ou atualizar

Anexos: `{whl}` (o pacote), `{tgz}` (exemplos de configuração e inventário, painel web, documentação e
`scripts/update.sh`), `requirements.lock` (versões exatas das dependências, testadas nesta release),
`requirements.hashes.lock` e `requirements-keyring.hashes.lock` (as mesmas versões com o SHA-256 de cada arquivo:
o `update.sh` instala conferindo), `SHA256SUMS` (do `.whl` e do `.tar.gz`) e `SHA256SUMS.locks`. Todos os anexos têm **atestação de origem** (Sigstore): foram
gerados pelo workflow `release.yml` deste repositório, neste commit. Conferir à mão:
`gh attestation verify {whl} -R {REPO}`.

**Quem já tem o `scripts/update.sh`** (instalação feita pelas releases):

```bash
/opt/noc-toolkit/scripts/update.sh            # baixa a mais recente, confere SHA256SUMS e atestação e atualiza
/opt/noc-toolkit/scripts/update.sh v{version}   # esta versão específica (também para voltar de versão)
```

**Primeira instalação pelas releases** (repositório privado: `gh` autenticado ou `GH_TOKEN`):

```bash
cd /tmp && gh release download v{version} -R {REPO} --clobber && sha256sum -c SHA256SUMS \\
  && gh attestation verify {whl} -R {REPO} && gh attestation verify {tgz} -R {REPO}
sudo mkdir -p /opt/noc-toolkit && sudo chown "$USER" /opt/noc-toolkit
tar xzf /tmp/{tgz} -C /opt/noc-toolkit --strip-components=1
/opt/noc-toolkit/scripts/update.sh -y v{version}
```

O `update.sh` nunca altera `config/settings.yaml`, `inventory/devices.yaml`, `.env`, `web/config.php`, `state/` nem
`reports/`. Arquivo do projeto que você tenha alterado ganha cópia `.bak-<versão anterior>` antes de ser trocado.

Quem usa o repositório clonado: `cd /opt/noc-toolkit && git pull && bash scripts/install_deps.sh -e .`
"""


def notes(version: str) -> str:
    manual = ROOT / ".github" / "release-notes" / f"v{version}.md"
    if manual.exists():
        return manual.read_text(encoding="utf-8").strip() + "\n\n" + install_section(version)
    body = changelog_section(version)
    if body is None:
        raise SystemExit(f"CHANGELOG.md não tem a seção [{version}] — escreva as notas antes de publicar.")
    return (f"## NOC Automation Toolkit v{version}\n\n{body}\n\n" + install_section(version) +
            "\nHistórico completo no [CHANGELOG.md](CHANGELOG.md).\n")


def main(argv: list[str]) -> int:
    vs = versions()
    if len(set(vs.values())) != 1 or not all(vs.values()):
        print("Versões diferentes entre os arquivos: " + ", ".join(f"{k}={v or '?'}" for k, v in vs.items()),
              file=sys.stderr)
        return 1
    if argv and argv[0] == "--check":
        print(next(iter(vs.values())))
        return 0
    version = argv[0].lstrip("v") if argv else next(iter(vs.values()))
    sys.stdout.write(notes(version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
