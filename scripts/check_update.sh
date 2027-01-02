#!/usr/bin/env bash
# Roda o update.sh de verdade contra os anexos de uma release ainda não publicada, numa pasta temporária.
#   bash scripts/check_update.sh dist
# Um gh de mentira entrega só os arquivos que o update.sh pede, como o de verdade: se o SHA256SUMS listar algo que ele não
# baixa, ou faltar arquivo no pacote, a release não sai. A atestação fica de fora (ainda não existe neste ponto).
set -euo pipefail
DIST=$(cd "${1:?informe a pasta dos anexos (dist)}" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
WHL=$(ls "$DIST"/noc_toolkit-*-py3-none-any.whl)
VERSION=${WHL##*/noc_toolkit-}; VERSION=${VERSION%-py3-none-any.whl}
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin"
cat > "$TMP/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 ${2:-}" in
  "auth status") exit 0 ;;
  "release download")
    dest=.; shift 2
    while [ $# -gt 0 ]; do
      case "$1" in
        -D) dest=$2; shift 2 ;;
        -p) cp "$DIST/$2" "$dest/"; shift 2 ;;
        -R) shift 2 ;;
        *) shift ;;
      esac
    done ;;
  *) echo "gh de teste: $*" >&2; exit 1 ;;
esac
GH
chmod +x "$TMP/bin/gh"
DIST="$DIST" PATH="$TMP/bin:$PATH" bash "$HERE/update.sh" "v$VERSION" --dir "$TMP/inst" -y --skip-attestation
GOT=$("$TMP/inst/.venv/bin/noc-toolkit" --version | awk '{print $2}')
[ "$GOT" = "$VERSION" ] || { echo "ERRO: o update.sh instalou $GOT, e não $VERSION" >&2; exit 1; }
[ -f "$TMP/inst/scripts/update.sh" ] && [ -f "$TMP/inst/web/index.php" ] || { echo "ERRO: faltam os arquivos de apoio" >&2; exit 1; }
# o painel PHP é index.php + as partes da lista PANEL_PARTS: falta uma, e o painel não abre
for p in $(sed -n "s/^const PANEL_PARTS = \[\(.*\)\];.*/\1/p" "$TMP/inst/web/index.php" | tr -d "',"); do
  [ -f "$TMP/inst/web/panel_$p.php" ] || { echo "ERRO: falta web/panel_$p.php no pacote" >&2; exit 1; }
done
if command -v php >/dev/null 2>&1; then
  mkdir -p "$TMP/inst/reports"
  php "$TMP/inst/web/index.php" | grep -q '</html>' || { echo "ERRO: o painel PHP instalado não abre" >&2; exit 1; }
fi
echo "update.sh OK com os anexos da v$VERSION"
