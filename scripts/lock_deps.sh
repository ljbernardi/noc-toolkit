#!/usr/bin/env bash
# Gera os locks das dependências do noc-toolkit, válidos para todo Python suportado (>= 3.10; marcadores
# "; python_full_version < ..." onde a versão muda):
#   requirements.hashes.lock           dependências do toolkit, com o SHA-256 de cada arquivo publicado no PyPI
#   requirements-keyring.hashes.lock   as mesmas + o extra [keyring], com hashes
#   requirements.lock                  as mesmas versões sem hashes (restrição -c, como até a 1.9.x; o update.sh
#                                      das versões antigas usa este arquivo para instalar a release nova)
# Os locks vão na release (anexos e arquivos.tar.gz). A instalação (scripts/install_deps.sh, usado pelo update.sh,
# pelo build da release, pelo install_web.sh e pelo CI) exige os hashes: um pacote trocado no caminho ou no índice é
# recusado, e uma biblioteca nova (ex.: paramiko 5, que removeu os algoritmos SHA-1) só entra quando o lock for
# regerado, testado e publicado numa release.
#
#   scripts/lock_deps.sh            # regera com as versões mais novas que o pyproject.toml permite (depois: pytest)
#   scripts/lock_deps.sh --keep     # mesmas versões do requirements.lock atual, só refaz os hashes
#   scripts/lock_deps.sh --check    # instala com os locks num venv limpo e confere (pip check)
set -euo pipefail
cd "$(dirname "$0")/.."
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
python3 -m venv "$TMP/venv"
PIP="$TMP/venv/bin/pip"
"$PIP" install -q --upgrade pip

if [ "${1:-}" = "--check" ]; then
  bash scripts/install_deps.sh --pip "$PIP" -e .
  python3 -m venv "$TMP/venv2"
  "$TMP/venv2/bin/pip" install -q --upgrade pip
  bash scripts/install_deps.sh --pip "$TMP/venv2/bin/pip" --keyring -e .
  echo "requirements.hashes.lock e requirements-keyring.hashes.lock OK com $("$TMP/venv/bin/python" -V)"
  exit 0
fi

UV=$(command -v uv || true)
if [ -z "$UV" ]; then "$PIP" install -q uv; UV="$TMP/venv/bin/uv"; fi
CONS=()
if [ "${1:-}" = "--keep" ]; then
  [ -f requirements.lock ] || { echo "ERRO: --keep sem requirements.lock" >&2; exit 1; }
  grep -E '^[A-Za-z0-9]' requirements.lock | sed 's/ *\\$//' > "$TMP/keep.txt"
  CONS=(-c "$TMP/keep.txt")
fi
compile() {  # $1 = saída, $2 = complemento do comentário, demais = opções do uv
  local out=$1 note=$2; shift 2
  "$UV" pip compile pyproject.toml --universal --python-version 3.10 --generate-hashes \
    --no-header --no-annotate -q "$@" -o "$TMP/lock"
  {
    echo "# Versões exatas e hashes (SHA-256) das dependências do noc-toolkit$note (todas as plataformas, Python >= 3.10)."
    echo "# Gerado por scripts/lock_deps.sh em $(date +%F) — não editar à mão."
    echo "# Uso: bash scripts/install_deps.sh -e .     (ou o .whl da release no lugar de -e .)"
    cat "$TMP/lock"
  } > "$out"
}
compile requirements.hashes.lock "" ${CONS[@]+"${CONS[@]}"}
grep -E '^[A-Za-z0-9]' requirements.hashes.lock | sed 's/ *\\$//' > "$TMP/base.txt"
compile requirements-keyring.hashes.lock " com o extra [keyring]" --extra keyring -c "$TMP/base.txt" \
  ${CONS[@]+"${CONS[@]}"}
{
  echo "# Versões exatas das dependências do noc-toolkit (todas as plataformas, Python >= 3.10)."
  echo "# Gerado por scripts/lock_deps.sh em $(date +%F) — não editar à mão. Com hashes: requirements*.hashes.lock."
  echo "# Uso: pip install -c requirements.lock -e .     (conferindo os hashes: bash scripts/install_deps.sh -e .)"
  grep -E '^[A-Za-z0-9]' requirements-keyring.hashes.lock | sed 's/ *\\$//'
} > requirements.lock
for f in requirements.hashes.lock requirements-keyring.hashes.lock requirements.lock; do
  echo "$f: $(grep -cE '^[A-Za-z0-9]' "$f") pacotes"
done
