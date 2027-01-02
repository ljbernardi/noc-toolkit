#!/usr/bin/env bash
# Gera os anexos da release em dist/:
#   noc_toolkit-X.Y.Z-py3-none-any.whl   pacote para `pip install`
#   noc-toolkit-X.Y.Z-arquivos.tar.gz    exemplos de configuração/inventário, painel web e documentação
#   requirements.lock                    versões exatas das dependências (também dentro do arquivos.tar.gz)
#   requirements*.hashes.lock            as mesmas, com o SHA-256 de cada arquivo (desde a 1.10.0; também no tar.gz)
#   SHA256SUMS                           conferência do .whl e do arquivos.tar.gz
#   SHA256SUMS.locks                     conferência dos .lock
# e confere o .whl instalando-o num ambiente limpo, com as dependências conferidas por hash, e rodando as demos.
# A atestação (origem) é gerada depois, no release.yml (actions/attest), sobre todos os arquivos de dist/.
set -euo pipefail
SCRIPTS=$(cd "$(dirname "$0")" && pwd)
# NOC_ROOT: checkout a empacotar (padrão: este repositório). Permite empacotar o código de uma tag antiga
# com a versão atual destes scripts.
cd "${NOC_ROOT:-$SCRIPTS/..}"
export NOC_ROOT="$PWD"
VERSION=$(python "$SCRIPTS/release_notes.py" --check)
rm -rf dist build ./*.egg-info
python -m pip install -q build==1.3.0      # versão fixa: roda com o código da release
python -m build --wheel --outdir dist .
WHEEL=$(ls dist/noc_toolkit-"$VERSION"-*.whl)
# lock das dependências: obrigatório a partir da 0.31.0; tags antigas (NOC_ROOT) saem sem ele
LOCK=()
if [ -f requirements.lock ]; then
  LOCK=(requirements.lock)
  for f in requirements.hashes.lock requirements-keyring.hashes.lock; do [ -f "$f" ] && LOCK+=("$f"); done
  cp "${LOCK[@]}" dist/
else
  echo "aviso: requirements.lock ausente — release sem versões travadas (gere com scripts/lock_deps.sh)" >&2
fi

# arquivos de apoio (o .whl só leva o código): mesma estrutura de pastas do repositório
EXTRA="noc-toolkit-$VERSION"
git archive --format=tar.gz --prefix="$EXTRA/" -o "dist/$EXTRA-arquivos.tar.gz" HEAD \
  .env.example README.md CHANGELOG.md "${LOCK[@]}" config/settings.example.yaml config/schedule.example.yaml \
  inventory/devices.example.yaml inventory/devices.example.txt inventory/devices.example.csv \
  web/index.php $(git ls-files 'web/panel_*.php') web/config.example.php web/nginx.conf.example web/nginx-web.conf.example web/nginx-web-https.conf.example web/nginx-web-dual.conf.example web/noc-toolkit-web.service.example docs scripts/update.sh scripts/check_panel.sh scripts/install_panel.sh scripts/install_web.sh scripts/add_known_hosts.sh scripts/install_server_ban.sh scripts/nft_sync.py scripts/check_layout.py web/fail2ban web/noc-toolkit-nft-sync.service.example web/noc-toolkit-nft-sync.timer.example web/noc-toolkit-geo-update.service.example web/noc-toolkit-geo-update.timer.example \
  $(git ls-files --error-unmatch scripts/install_deps.sh >/dev/null 2>&1 && echo scripts/install_deps.sh) \
  $(git ls-files LICENSE NOTICE)

# teste do pacote: ambiente limpo, fora do repositório
VENV=$(mktemp -d)
python -m venv "$VENV"
if [ -f requirements.hashes.lock ] && [ -f scripts/install_deps.sh ]; then
  bash scripts/install_deps.sh --pip "$VENV/bin/pip" --lock-dir "$PWD" "$WHEEL"     # como o update.sh instala
else
  "$VENV/bin/pip" install -q ${LOCK:+-c "$PWD/requirements.lock"} "$WHEEL"
fi
"$VENV/bin/pip" check
GOT=$(cd "$VENV" && "$VENV/bin/noc-toolkit" --version | awk '{print $2}')
[ "$GOT" = "$VERSION" ] || { echo "versão instalada $GOT != $VERSION" >&2; exit 1; }
OUT=$(mktemp -d)
for m in bgp ospf-mpls system environment gpon bng cgnat; do
  (cd "$VENV" && "$VENV/bin/noc-toolkit" "$m" --demo -q -o "$OUT" >/dev/null) || [ $? -le 2 ]   # 1 = alertas, 2 = críticos (esperado na demo); 3 = erro
done
(cd "$VENV" && "$VENV/bin/noc-toolkit" executive-report --demo -o "$OUT" >/dev/null)
ls "$OUT"/*.html | wc -l | xargs -I{} echo "demos ok: {} relatórios"
rm -rf "$VENV" "$OUT"

# SHA256SUMS só com o que o update.sh baixa: o das versões 0.31 a 1.27 para se faltar algum arquivo da lista
(cd dist && sha256sum ./*.whl ./*.tar.gz > SHA256SUMS)
if [ ${#LOCK[@]} -gt 0 ]; then (cd dist && sha256sum "${LOCK[@]/#/./}" > SHA256SUMS.locks); fi
ls -l dist
