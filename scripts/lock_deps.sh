#!/usr/bin/env bash
# Gera requirements.lock: as versões exatas de todas as dependências (diretas e indiretas) do noc-toolkit,
# válidas para todo Python suportado (>= 3.10; marcadores "; python_full_version < ..." onde a versão muda).
# O lock vai na release (anexo e arquivos.tar.gz) e é usado como restrição (`pip install -c requirements.lock`)
# pelo update.sh, pelo build da release e pelo CI — assim uma biblioteca nova (ex.: paramiko 5, que removeu
# os algoritmos SHA-1) só entra quando o lock for regerado, testado e publicado numa release.
#
#   scripts/lock_deps.sh            # regera requirements.lock (depois: pytest e uma release)
#   scripts/lock_deps.sh --check    # instala com o lock num venv limpo e confere (pip check)
set -euo pipefail
cd "$(dirname "$0")/.."
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
python3 -m venv "$TMP/venv"
PIP="$TMP/venv/bin/pip"
"$PIP" install -q --upgrade pip

if [ "${1:-}" = "--check" ]; then
  "$PIP" install -q -c requirements.lock ".[keyring]"
  "$PIP" check
  echo "requirements.lock OK com $("$TMP/venv/bin/python" -V)"
  exit 0
fi

UV=$(command -v uv || true)
if [ -z "$UV" ]; then "$PIP" install -q uv; UV="$TMP/venv/bin/uv"; fi
"$UV" pip compile pyproject.toml --extra keyring --universal --python-version 3.10 \
  --no-header --no-annotate -q -o "$TMP/lock"
{
  echo "# Versões exatas das dependências do noc-toolkit (todas as plataformas, Python >= 3.10)."
  echo "# Gerado por scripts/lock_deps.sh em $(date +%F) — não editar à mão."
  echo "# Uso: pip install -c requirements.lock -e .     (ou o .whl da release no lugar de -e .)"
  cat "$TMP/lock"
} > requirements.lock
echo "requirements.lock: $(grep -vc '^#' requirements.lock) linhas"
