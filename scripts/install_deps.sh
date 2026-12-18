#!/usr/bin/env bash
# Instala o noc-toolkit com as dependências conferidas por hash (SHA-256 do PyPI gravado no requirements.hashes.lock).
#
#   scripts/install_deps.sh [--pip PIP] [--keyring] [--lock-dir DIR] ALVO
#
#   ALVO: o .whl da release, ou "-e ." / "." num clone do repositório.
#   --pip PIP      pip do ambiente (padrão: .venv/bin/pip, se existir; senão pip)
#   --keyring      usa requirements-keyring.hashes.lock (com o extra [keyring]); automático se o keyring já
#                  estiver instalado no ambiente
#   --lock-dir DIR pasta dos .lock (padrão: a pasta acima deste script)
#
# Etapas: 1) dependências exatamente como no lock, com --require-hashes (arquivo trocado ou versão diferente = erro,
# nada é instalado); 2) o próprio toolkit com --no-deps (o .whl já foi conferido pelo SHA256SUMS e pela atestação da
# release); 3) pip check. O pip não aceita hash em arquivo de restrição (-c) junto de "-e .", por isso as etapas.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PIP=""
KEYRING=auto
LOCK_DIR="$HERE/.."
TARGET=()
die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
while [ $# -gt 0 ]; do
  case "$1" in
    --pip) PIP=${2:?--pip precisa do caminho}; shift 2 ;;
    --keyring) KEYRING=yes; shift ;;
    --lock-dir) LOCK_DIR=${2:?--lock-dir precisa de uma pasta}; shift 2 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -e) TARGET=(-e "${2:?-e precisa de uma pasta}"); shift 2 ;;
    *) TARGET=("$1"); shift ;;
  esac
done
[ ${#TARGET[@]} -gt 0 ] || die "informe o .whl ou -e . (veja --help)"
if [ -z "$PIP" ]; then
  if [ -x .venv/bin/pip ]; then PIP=.venv/bin/pip; else PIP=$(command -v pip || command -v pip3) || die "pip não encontrado"; fi
fi
PY=$(dirname "$PIP")/python
[ -x "$PY" ] || PY=python3
if [ "$KEYRING" = auto ]; then
  if "$PY" -c "import keyring" 2>/dev/null; then KEYRING=yes; else KEYRING=no; fi
fi
LOCK="$LOCK_DIR/requirements.hashes.lock"
[ "$KEYRING" = yes ] && LOCK="$LOCK_DIR/requirements-keyring.hashes.lock"
[ -f "$LOCK" ] || die "$LOCK não encontrado"
grep -q -- "--hash=sha256:" "$LOCK" || die "$LOCK sem hashes (gere com scripts/lock_deps.sh)"

echo "Dependências conferidas por hash: $(basename "$LOCK")"
"$PIP" install -q --require-hashes --no-deps -r "$LOCK"
echo "noc-toolkit: ${TARGET[*]}"
# a instalação editável (-e .) faz o setuptools imprimir um aviso genérico ("Editable installation... folders in your
# working directory") a cada vez: deu certo, a saída é omitida; deu errado, aparece inteira
OUT=$(mktemp)
trap 'rm -f "$OUT"' EXIT
if ! "$PIP" install -q --no-deps --upgrade "${TARGET[@]}" >"$OUT" 2>&1; then
  cat "$OUT" >&2
  die "não consegui instalar ${TARGET[*]}"
fi
# só o aviso conhecido sai; qualquer outra mensagem (outro aviso, por exemplo) continua aparecendo
NOISE='BuildBackendWarning|editable_wheel\.py|Editable installation|\*{10,}|Please be careful with folders'
NOISE+='|name as your package as they may take precedence|^[[:space:]]*!![[:space:]]*$|with strategy, WheelFile'
NOISE+='|^[[:space:]]*$'
grep -Ev "$NOISE" "$OUT" >&2 || true
"$PIP" check
