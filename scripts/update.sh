#!/usr/bin/env bash
# Atualiza (ou instala) o NOC Automation Toolkit a partir das releases do GitHub, com um comando só.
#
#   scripts/update.sh                 # instala a release mais recente
#   scripts/update.sh v0.15.1         # instala uma versão específica (também serve para voltar de versão)
#   scripts/update.sh --check         # só mostra a versão instalada e a mais recente
#
# Opções:
#   --dir DIR      pasta da instalação (padrão: a pasta acima deste script, ou /opt/noc-toolkit)
#   --venv DIR     ambiente Python (padrão: DIR/.venv)
#   --repo O/R     repositório (padrão: ljbernardi/noc-toolkit)
#   --force        reinstala mesmo se a versão já estiver instalada
#   -y, --yes      não pede confirmação
#
# O que faz:
#   1. descobre a versão (release mais recente ou a pedida) e compara com a instalada;
#   2. baixa o .whl, o arquivos.tar.gz e o SHA256SUMS (gh autenticado, ou GH_TOKEN/GITHUB_TOKEN com curl);
#   3. confere o SHA256SUMS — se não bater, para sem mudar nada;
#   4. instala o .whl no ambiente Python e atualiza painel web, exemplos e documentação
#      (arquivo diferente do novo ganha cópia .bak-<versão anterior>);
#   5. confere a versão instalada e roda `noc-toolkit check-config` (se houver config/settings.yaml);
#   6. com nginx/PHP-FPM no servidor, roda scripts/check_panel.sh (PHP, Chromium, permissões, nginx).
# Nunca toca em config/settings.yaml, inventory/devices.yaml, .env, web/config.php, state/ nem reports/.
# Os downloads ficam em DIR/.releases/<versão>/ (últimas 3), o que permite voltar de versão sem internet.
set -euo pipefail

REPO="ljbernardi/noc-toolkit"
SELF_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DIR=""
VENV=""
WANT=""
FORCE=false
YES=false
CHECK=false
KEEP=3

msg() { printf '%s\n' "$*"; }
die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=${2:?--dir precisa de uma pasta}; shift 2 ;;
    --venv) VENV=${2:?--venv precisa de uma pasta}; shift 2 ;;
    --repo) REPO=${2:?--repo precisa de dono/repositório}; shift 2 ;;
    --force) FORCE=true; shift ;;
    -y|--yes) YES=true; shift ;;
    --check) CHECK=true; shift ;;
    -h|--help) sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    v[0-9]*|[0-9]*) WANT="v${1#v}"; shift ;;
    *) die "opção desconhecida: $1 (veja --help)" ;;
  esac
done

# pasta da instalação: --dir, ou a pasta acima de scripts/ (quando o script veio no arquivos.tar.gz), ou /opt
if [ -z "$DIR" ]; then
  if [ -f "$SELF_DIR/../config/settings.example.yaml" ]; then DIR=$(cd "$SELF_DIR/.." && pwd); else DIR=/opt/noc-toolkit; fi
fi
VENV=${VENV:-$DIR/.venv}

if [ -d "$DIR/.git" ]; then
  die "$DIR é um clone do repositório (git). Nele, atualize com: cd $DIR && git pull && pip install -e .
Para passar a usar as releases, instale em outra pasta: scripts/update.sh --dir /opt/noc-toolkit-rel"
fi

for c in python3 sha256sum tar; do command -v "$c" >/dev/null || die "comando '$c' não encontrado"; done
python3 - <<'PY' || die "é preciso Python 3.10 ou mais novo"
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
PY

# ------------------------------------------------------------------ acesso ao GitHub
TOKEN=${GH_TOKEN:-${GITHUB_TOKEN:-}}
if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
  MODE=gh
elif [ -n "$TOKEN" ] && command -v curl >/dev/null; then
  MODE=curl
else
  die "sem acesso ao GitHub: autentique o gh (gh auth login) ou exporte GH_TOKEN com permissão de leitura no repositório"
fi

api() {   # api <caminho> → JSON
  if [ "$MODE" = gh ]; then gh api "$1"
  else curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" "https://api.github.com/$1"; fi
}

json() {  # json <expr python sobre d> < JSON
  python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"
}

# ------------------------------------------------------------------ versões
if [ -z "$WANT" ]; then
  WANT=$(api "repos/$REPO/releases/latest" | json 'd["tag_name"]') || die "não consegui consultar a release mais recente de $REPO"
fi
VERSION=${WANT#v}
CURRENT=""
[ -x "$VENV/bin/noc-toolkit" ] && CURRENT=$("$VENV/bin/noc-toolkit" --version 2>/dev/null | awk '{print $2}') || true

msg "Instalação:  $DIR (ambiente $VENV)"
msg "Instalada:   ${CURRENT:-nenhuma}"
msg "Alvo:        $VERSION"
if $CHECK; then
  [ "$CURRENT" = "$VERSION" ] && msg "Já está na versão $VERSION." || msg "Há atualização: ${CURRENT:-nenhuma} → $VERSION"
  exit 0
fi
if [ "$CURRENT" = "$VERSION" ] && ! $FORCE; then
  msg "Já está na versão $VERSION. Nada a fazer (use --force para reinstalar)."
  exit 0
fi
if ! $YES && [ -t 0 ]; then
  read -r -p "Atualizar ${CURRENT:-(nova instalação)} → $VERSION? [s/N] " ans
  case "$ans" in s|S|sim|SIM|y|Y) ;; *) msg "Cancelado."; exit 0 ;; esac
fi

mkdir -p "$DIR"
exec 9>"$DIR/.update.lock"
command -v flock >/dev/null && { flock -n 9 || die "outra atualização em andamento ($DIR/.update.lock)"; }

# ------------------------------------------------------------------ download (ou cache)
WHL="noc_toolkit-$VERSION-py3-none-any.whl"
TGZ="noc-toolkit-$VERSION-arquivos.tar.gz"
CACHE="$DIR/.releases/v$VERSION"
mkdir -p "$CACHE"
if [ -f "$CACHE/$WHL" ] && [ -f "$CACHE/$TGZ" ] && [ -f "$CACHE/SHA256SUMS" ]; then
  msg "Usando os arquivos já baixados em $CACHE"
else
  msg "Baixando v$VERSION de $REPO..."
  if [ "$MODE" = gh ]; then
    gh release download "v$VERSION" -R "$REPO" -D "$CACHE" --clobber -p "$WHL" -p "$TGZ" -p SHA256SUMS \
      || { rm -rf "$CACHE"; die "não consegui baixar a release v$VERSION (ela existe e tem os anexos?)"; }
  else
    api "repos/$REPO/releases/tags/v$VERSION" \
      | json '"\n".join(a["name"] + "\t" + a["url"] for a in d["assets"])' > "$CACHE/.assets" \
      || { rm -rf "$CACHE"; die "release v$VERSION não encontrada"; }
    for f in "$WHL" "$TGZ" SHA256SUMS; do
      url=$(awk -F'\t' -v n="$f" '$1==n {print $2}' "$CACHE/.assets")
      [ -n "$url" ] || { rm -rf "$CACHE"; die "a release v$VERSION não tem o anexo $f"; }
      curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/octet-stream" -o "$CACHE/$f" "$url" \
        || { rm -rf "$CACHE"; die "falha ao baixar $f"; }
    done
    rm -f "$CACHE/.assets"
  fi
fi

msg "Conferindo SHA256SUMS..."
(cd "$CACHE" && sha256sum -c --quiet SHA256SUMS) || { rm -rf "$CACHE"; die "SHA256SUMS não confere — arquivos apagados, nada foi alterado"; }

# ------------------------------------------------------------------ instalação
PREV=${CURRENT:-nenhuma}
[ -d "$VENV" ] || { msg "Criando o ambiente Python em $VENV"; python3 -m venv "$VENV"; }
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
tar xzf "$CACHE/$TGZ" -C "$STAGE" --strip-components=1
msg "Instalando o pacote..."
"$VENV/bin/pip" install -q --upgrade --force-reinstall --no-deps "$CACHE/$WHL"
if [ -f "$STAGE/requirements.lock" ]; then
  # versões exatas testadas na release: uma biblioteca nova (ex.: paramiko 5) não entra de surpresa
  msg "Dependências nas versões travadas da release (requirements.lock)"
  "$VENV/bin/pip" install -q -c "$STAGE/requirements.lock" "$CACHE/$WHL"
else
  "$VENV/bin/pip" install -q "$CACHE/$WHL"        # releases antigas, sem lock: dependências novas, se houver
fi

# painel, exemplos e documentação: o tar só traz arquivos do projeto, nunca configuração do usuário
changed=0
while IFS= read -r -d '' f; do
  rel=${f#"$STAGE"/}
  dest="$DIR/$rel"
  mkdir -p "$(dirname "$dest")"
  if [ -f "$dest" ] && cmp -s "$f" "$dest"; then continue; fi
  if [ -f "$dest" ]; then cp -p "$dest" "$dest.bak-$PREV"; fi
  # troca atômica: um script em execução (este, inclusive) continua lendo o arquivo antigo
  cp -p "$f" "$dest.new.$$" && mv -f "$dest.new.$$" "$dest"
  changed=$((changed + 1))
done < <(find "$STAGE" -type f -print0)
chmod +x "$DIR"/scripts/*.sh 2>/dev/null || true
msg "Arquivos de apoio atualizados: $changed"

# ------------------------------------------------------------------ conferência
GOT=$(cd "$DIR" && "$VENV/bin/noc-toolkit" --version | awk '{print $2}')
[ "$GOT" = "$VERSION" ] || die "a versão instalada ($GOT) não é a esperada ($VERSION)"
if [ -f "$DIR/config/settings.yaml" ]; then
  msg "Conferindo a configuração (check-config)..."
  (cd "$DIR" && "$VENV/bin/noc-toolkit" check-config) || msg "ATENÇÃO: check-config apontou problemas — compare com config/settings.example.yaml"
else
  msg "Sem config/settings.yaml: copie config/settings.example.yaml e ajuste antes do primeiro uso."
fi

# painel web: só se houver nginx/PHP-FPM no servidor (não altera nada; só aponta o que falta)
if [ -x "$DIR/scripts/check_panel.sh" ] && { [ -d /etc/nginx ] || ls -d /etc/php/*/fpm >/dev/null 2>&1; }; then
  msg "Conferindo o painel web (check_panel.sh)..."
  "$DIR/scripts/check_panel.sh" --dir "$DIR" || msg "ATENÇÃO: o painel web tem pendências — veja acima"
fi

# cache: mantém as últimas $KEEP versões
ls -1dt "$DIR"/.releases/v* 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -rf

msg ""
msg "Pronto: $PREV → $VERSION"
[ "$PREV" != nenhuma ] && msg "Para voltar: $DIR/scripts/update.sh v$PREV"
msg "Novidades: https://github.com/$REPO/releases/tag/v$VERSION"
