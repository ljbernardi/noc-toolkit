#!/usr/bin/env bash
# Gera os anexos da release em dist/:
#   noc_toolkit-X.Y.Z-py3-none-any.whl   pacote para `pip install`
#   noc-toolkit-X.Y.Z-arquivos.tar.gz    exemplos de configuração/inventário, painel web e documentação
#   SHA256SUMS                           conferência de integridade
# e confere o .whl instalando-o num ambiente limpo e rodando as demos.
set -euo pipefail
SCRIPTS=$(cd "$(dirname "$0")" && pwd)
# NOC_ROOT: checkout a empacotar (padrão: este repositório). Permite empacotar o código de uma tag antiga
# com a versão atual destes scripts.
cd "${NOC_ROOT:-$SCRIPTS/..}"
export NOC_ROOT="$PWD"
VERSION=$(python "$SCRIPTS/release_notes.py" --check)
rm -rf dist build ./*.egg-info
python -m pip install -q build
python -m build --wheel --outdir dist .
WHEEL=$(ls dist/noc_toolkit-"$VERSION"-*.whl)

# arquivos de apoio (o .whl só leva o código): mesma estrutura de pastas do repositório
EXTRA="noc-toolkit-$VERSION"
git archive --format=tar.gz --prefix="$EXTRA/" -o "dist/$EXTRA-arquivos.tar.gz" HEAD \
  .env.example README.md CHANGELOG.md config/settings.example.yaml \
  inventory/devices.example.yaml inventory/devices.example.txt \
  web/index.php web/config.example.php web/nginx.conf.example docs scripts/update.sh scripts/check_panel.sh

# teste do pacote: ambiente limpo, fora do repositório
VENV=$(mktemp -d)
python -m venv "$VENV"
"$VENV/bin/pip" install -q "$WHEEL"
GOT=$(cd "$VENV" && "$VENV/bin/noc-toolkit" --version | awk '{print $2}')
[ "$GOT" = "$VERSION" ] || { echo "versão instalada $GOT != $VERSION" >&2; exit 1; }
OUT=$(mktemp -d)
for m in bgp ospf-mpls system environment gpon bng cgnat; do
  (cd "$VENV" && "$VENV/bin/noc-toolkit" "$m" --demo -q -o "$OUT" >/dev/null) || [ $? -le 2 ]   # 1 = alertas, 2 = críticos (esperado na demo); 3 = erro
done
(cd "$VENV" && "$VENV/bin/noc-toolkit" executive-report --demo -o "$OUT" >/dev/null)
ls "$OUT"/*.html | wc -l | xargs -I{} echo "demos ok: {} relatórios"
rm -rf "$VENV" "$OUT"

(cd dist && sha256sum ./*.whl ./*.tar.gz > SHA256SUMS)
ls -l dist
