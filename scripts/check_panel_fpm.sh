#!/usr/bin/env bash
# Teste do painel PHP de ponta a ponta, como num servidor: instala com o install_panel.sh, sobe o nginx e o PHP-FPM
# e faz os pedidos por HTTP. Os testes do pytest usam o PHP de linha de comando, que não passa pelo site do nginx,
# pelo socket do PHP-FPM nem pelas permissões do www-data.
#
#   scripts/check_panel_fpm.sh [--dir PASTA]      # CI (job panel-fpm); fora dele, só com --force
#
# Só para máquina descartável: cria a instalação em --dir (padrão /opt/sistemas/noc-toolkit, que não pode existir), o
# site do nginx e reinicia os dois serviços. Precisa de root, nginx, php-fpm, acl, curl, git e python3-venv; com o
# Chromium/Chrome (o install_panel.sh instala no Debian), gera também um PDF de verdade; --require-pdf reprova se não der.
# Saída: uma linha por conferência (ok / FALHOU). Código 0 se tudo passou, 1 se algo falhou.
set -uo pipefail

DIR=/opt/sistemas/noc-toolkit
FORCE=0
NEED_PDF=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=${2%/}; shift 2 ;;
    --force) FORCE=1; shift ;;
    --require-pdf) NEED_PDF=1; shift ;;
    -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
die() { echo "ERRO: $*" >&2; exit 2; }
[ -n "${CI:-}" ] || [ "$FORCE" -eq 1 ] || die "mexe no nginx e no PHP-FPM desta máquina: use só em máquina descartável, com --force"
[ "$(id -u)" -eq 0 ] || die "precisa de root"
[ ! -e "$DIR" ] || die "$DIR já existe"
for c in nginx curl git setfacl runuser python3; do command -v "$c" >/dev/null 2>&1 || die "falta o comando $c"; done
VER=$(ls -1d /etc/php/*/fpm 2>/dev/null | awk -F/ '{print $(NF-1)}' | sort -V | tail -1)
[ -n "$VER" ] || die "falta o php-fpm"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fails=0
ok()   { printf '  ok      %s\n' "$*"; }
fail() { printf '  FALHOU  %s\n' "$*"; fails=$((fails + 1)); }
step() { printf '\n== %s\n' "$*"; }

# sem systemd (contêiner): o systemctl que o install_panel.sh chama vira "service"
if [ ! -d /run/systemd/system ]; then
  mkdir "$TMP/bin"
  printf '#!/bin/sh\nexec service "$2" "$1"\n' > "$TMP/bin/systemctl"
  chmod +x "$TMP/bin/systemctl"
  export PATH="$TMP/bin:$PATH"
fi

step "Instalação em $DIR (PHP-FPM $VER)"
mkdir -p "$DIR"
git -C "$ROOT" archive HEAD | tar x -C "$DIR" || die "não consegui copiar o repositório"
python3 -m venv "$DIR/.venv" && bash "$DIR/scripts/install_deps.sh" --pip "$DIR/.venv/bin/pip" "$DIR" >/dev/null \
  || die "não consegui instalar o toolkit"
cp "$DIR/config/settings.example.yaml" "$DIR/config/settings.yaml"
cp "$DIR/inventory/devices.example.yaml" "$DIR/inventory/devices.yaml"
# histórico só do root, como o toolkit grava sem general.state_group: o install_panel.sh tem de abrir para o grupo do PHP
mkdir -p "$DIR/state"
python3 - > "$DIR/state/events.jsonl" <<'PY'
import datetime, json
ts = (datetime.datetime.now() - datetime.timedelta(hours=2)).isoformat(timespec="seconds")
base = {"ts": ts, "module": "bgp", "category": "Peer BGP", "subject": "192.0.2.1", "count": 1, "detail": "AS64500"}
print(json.dumps({**base, "device": "EQUIP-DO-HISTORICO", "type": "caiu"}))
print(json.dumps({**base, "device": "*", "type": "execucao", "devices": 1, "critical": 1, "warning": 0, "unreachable": 0}))
PY
chmod 700 "$DIR/state"; chmod 600 "$DIR/state/events.jsonl"
# os botões vêm desligados no exemplo; ligados aqui para testar
sed -E "s/'(pdf|exec)_generate' => false/'\1_generate' => true/" "$DIR/web/config.example.php" > "$DIR/web/config.php"
# pasta acima da instalação fechada para os outros: o install_panel.sh tem de liberar a passagem do PHP-FPM
chmod 750 "$(dirname "$DIR")"
(cd "$DIR" && .venv/bin/noc-toolkit bgp --demo -q >/dev/null; .venv/bin/noc-toolkit system --demo -q --json >/dev/null) || true
# máquina sem IPv6: o site default do nginx não abre o [::]:80
[ -e /proc/net/if_inet6 ] || sed -i '/listen \[::\]/d' /etc/nginx/sites-available/default
systemctl restart "php$VER-fpm" && systemctl restart nginx || die "não consegui subir o php$VER-fpm e o nginx"

step "install_panel.sh"
"$DIR/scripts/install_panel.sh" --dir "$DIR" -n painel.teste --org "Provedor CI" --dept NOC -y > "$TMP/install.txt" 2>&1
rc=$?
cat "$TMP/install.txt"
step "Conferências"
[ "$rc" -eq 0 ] && ok "install_panel.sh e check_panel.sh sem erro" || fail "install_panel.sh terminou com código $rc"
"$DIR/scripts/install_panel.sh" --dir "$DIR" -n painel.teste -y > "$TMP/again.txt" 2>&1
grep -q "já aponta para $DIR/web (não alterado" "$TMP/again.txt" && ok "install_panel.sh de novo não recria o site" \
  || fail "install_panel.sh rodado de novo mexeu no site do nginx"
: > /var/log/nginx/error.log
systemctl reload nginx

# get NOME CÓDIGO CAMINHO [opções do curl]: corpo em $TMP/body, cabeçalhos em $TMP/head
get() {
  local name=$1 want=$2 path=$3 code
  shift 3
  code=$(curl --noproxy '*' -s --path-as-is --max-time 120 -H "Host: painel.teste" -o "$TMP/body" -D "$TMP/head" -w '%{http_code}' \
    "$@" "http://127.0.0.1$path") || code="sem resposta"
  if [ "$code" = "$want" ]; then ok "$name ($code)"; return 0; fi
  fail "$name: veio $code, esperado $want — $(head -c 300 "$TMP/body" | tr '\n' ' ')"
  return 1
}
body() { grep -qF -- "$2" "$TMP/body" && ok "$1" || fail "$1: não achei \"$2\" na resposta"; }
head_has() { grep -qiE -- "$2" "$TMP/head" && ok "$1" || fail "$1: $(tr -d '\r' < "$TMP/head" | tr '\n' '|')"; }

V=$(sed -n "s/^const VERSION = '\(.*\)';/\1/p" "$DIR/web/index.php")
HTML=$(cd "$DIR/reports" && ls bgp_health_*_DEMO.html | head -1)
JSON=$(cd "$DIR/reports" && ls system_health_*_DEMO.json | head -1)
get "página inicial" 200 /
body "página completa" "</html>"
body "versão no rodapé" "NOC Automation Toolkit v$V"
body "identificação lida do settings.yaml" "Provedor CI"
body "relatório na lista" "?view=$HTML"
body "botão do executivo ligado" 'id="execdlg"'
head_has "política de conteúdo (CSP)" "^content-security-policy: default-src 'none'"
grep -qiE '^(x-powered-by|server: nginx/)' "$TMP/head" && fail "cabeçalho mostra a versão do PHP ou do nginx" || ok "sem versão do PHP e do nginx nos cabeçalhos"
get "modo TV" 200 "/?tv=1" && body "modo TV na página" 'class="tv"'
get "fonte da interface" 200 "/?font=open-runde-400" && { cmp -s "$TMP/body" "$DIR/noc_toolkit/fonts/open-runde-400.woff2" && ok "fonte inteira" || fail "fonte diferente do arquivo"; }
get "relatório" 200 "/?view=$HTML" && { cmp -s "$TMP/body" "$DIR/reports/$HTML" && ok "relatório inteiro" || fail "relatório diferente do arquivo"; }
head_has "relatório só roda os scripts dos modelos" "^content-security-policy:.*script-src 'sha256-"
get "JSON do relatório" 200 "/?json=$JSON"

# o que não pode sair pelo nginx
for p in /index.php /config.php /config.example.php /nginx.conf.example /reports/ "/reports/$HTML" /index.php/x /panel_nao.php \
         $(cd "$DIR/web" && ls panel_*.php | sed 's#^#/#'); do
  get "negado: $p" 404 "$p"
done
get "negado: /.env" 403 /.env
get "negado: sair da pasta pela URL" 400 "/../config/settings.yaml"
get "negado: sair da pasta pelo ?view=" 404 "/?view=../config/settings.yaml"
get "negado: rede fora do allow" 403 / --interface 127.0.0.2

# botões (POST)
get "executivo sem o botão" 405 "/?execgen=1" -d days=7
get "executivo por outro site" 403 "/?execgen=1" -d days=7 -H "X-NOC-Exec: 1" -H "Origin: http://outro.exemplo"
if get "gerar relatório executivo" 200 "/?execgen=1" -d days=7 -H "X-NOC-Exec: 1" -H "Origin: http://painel.teste"; then
  body "executivo completo" "</html>"
  body "executivo lê o histórico" "EQUIP-DO-HISTORICO"
  rep=$(tr -d '\r' < "$TMP/head" | sed -n 's/^x-noc-report: *//Ip')
  if [ -n "$rep" ] && [ -f "$DIR/reports/$rep" ]; then get "executivo gravado e na lista" 200 / && body "executivo na lista" "?view=$rep"
  else fail "o executivo não foi gravado na pasta de relatórios (o www-data não grava?)"; fi
fi
get "PDF sem o botão" 405 "/?pdfgen=$HTML" -d name=x
if grep -q 'id="pdfdlg"' <(curl --noproxy '*' -s -H "Host: painel.teste" http://127.0.0.1/); then
  get "gerar PDF com o navegador" 200 "/?pdfgen=$HTML" -d "name=Chamado 1" -H "X-NOC-Pdf: 1" \
    && { [ "$(head -c 5 "$TMP/body")" = "%PDF-" ] && ok "PDF válido ($(stat -c %s "$TMP/body") bytes)" || fail "a resposta não é um PDF"; }
  left=$(find /tmp -maxdepth 2 -path "*/noc-toolkit-*" \( -name 'pdf-*' -o -name 'exec-*' \) 2>/dev/null)
  [ -z "$left" ] && ok "temporários apagados" || fail "sobraram temporários: $left"
elif [ "$NEED_PDF" -eq 1 ]; then
  fail "sem o botão Gerar PDF: o painel não achou o navegador"
else
  get "gerar PDF desligado" 503 "/?pdfgen=$HTML" -d "name=x" -H "X-NOC-Pdf: 1"
fi

# aviso ou erro do PHP em qualquer pedido acima
if grep -a "PHP message" /var/log/nginx/error.log; then fail "o PHP registrou avisos (acima)"; else ok "nenhum aviso do PHP no log"; fi

# parte do painel sem leitura: o painel diz qual, e o check_panel.sh reprova
chmod 600 "$DIR/web/panel_pdf.php"
get "parte ilegível" 500 / && body "diz qual parte falta" "web/panel_pdf.php"
"$DIR/scripts/check_panel.sh" --dir "$DIR" > "$TMP/check.txt" 2>&1 && fail "check_panel.sh não viu a parte ilegível" \
  || { grep -q "ERRO.*não lê $DIR/web/panel_pdf.php" "$TMP/check.txt" && ok "check_panel.sh aponta a parte ilegível" || fail "check_panel.sh reprovou por outro motivo"; }
chmod 644 "$DIR/web/panel_pdf.php"
get "painel volta" 200 /

printf '\n'
if [ "$fails" -eq 0 ]; then echo "Painel PHP com nginx e PHP-FPM $VER: tudo certo"; exit 0; fi
echo "Painel PHP com nginx e PHP-FPM $VER: $fails falha(s)"
tail -20 /var/log/nginx/error.log
exit 1
