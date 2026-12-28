#!/usr/bin/env bash
# Prepara o painel web (web/index.php) no servidor: aplica o que o scripts/check_panel.sh aponta.
#
#   sudo scripts/install_panel.sh                       # instalação = a pasta acima deste script
#   sudo scripts/install_panel.sh -n noc.exemplo.local  # server_name do site do nginx
#   sudo scripts/install_panel.sh --dry-run             # só mostra o que faria
#
# Passos (cada um é pulado quando já está certo):
#   1. pacotes nginx, php-fpm e acl (pergunta antes de instalar);
#   2. pasta de relatórios (reports_dir do web/config.php ou <instalação>/reports): cria, grupo do PHP-FPM,
#      2750 (setgid); acesso de passagem (x) para o PHP-FPM nas pastas acima da instalação;
#   3. web/config.php a partir do exemplo (os caminhos já são os da instalação) e a identificação: com
#      general.organization vazio, pergunta o provedor e o setor (ou use --org/--dept) e grava no settings.yaml
#      pelo "noc-toolkit identity" (como o dono da instalação, com backup); libera a leitura do logotipo;
#   4. botão "Gerar relatório executivo": pasta state/ no grupo do PHP-FPM com setgid (2750) e events.jsonl 640
#      — combina com general.state_group no settings.yaml, sem ACL —, leitura do config/settings.yaml (ACL ou
#      grupo) e gravação na pasta de relatórios para o usuário do PHP-FPM;
#   5. site do nginx a partir do web/nginx.conf.example (pasta da instalação, socket do PHP-FPM instalado e
#      server_name), ativa, "nginx -t" e reload; não sobrescreve um site existente sem --force;
#   6. navegador do "Gerar PDF": com só o Chromium snap (ou nenhum), pergunta e instala o Google Chrome .deb
#      (Ubuntu) ou o pacote chromium (Debian);
#   7. roda o scripts/check_panel.sh.
# Opções: --dir PASTA, --user www-data, -n/--server-name NOME, --org "Provedor", --dept "Setor", -y/--yes (sim
# para as perguntas), --chrome (instala o navegador sem perguntar), --force (sobrescreve o site do nginx), --dry-run.
# Não mexe nos equipamentos; no config/settings.yaml, só a identificação (provedor/setor). Precisa de root (exceto
# --dry-run).
set -uo pipefail

DIR=""
WEBUSER=www-data
SERVER_NAME=""
ORG=""
DEPT=""
YES=0
CHROME=0
FORCE=0
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=$2; shift 2 ;;
    --user) WEBUSER=$2; shift 2 ;;
    -n|--server-name) SERVER_NAME=$2; shift 2 ;;
    --org) ORG=$2; shift 2 ;;
    --dept) DEPT=$2; shift 2 ;;
    -y|--yes) YES=1; shift ;;
    --chrome) CHROME=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
[ -n "$DIR" ] || DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DIR=${DIR%/}
PHP_ETC=${PHP_ETC:-/etc/php}
NGINX_AVAIL=${NGINX_AVAIL:-/etc/nginx/sites-available}
NGINX_SITES=${NGINX_SITES:-/etc/nginx/sites-enabled}
SITE_NAME=${SITE_NAME:-noc-toolkit}
PHP_RUN=${PHP_RUN:-/run/php}

if [ "$DRY" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
  echo "Rode como root: sudo $0 $*   (ou --dry-run para só ver o que seria feito)" >&2
  exit 2
fi
if [ ! -f "$DIR/web/index.php" ]; then
  echo "ERRO: $DIR/web/index.php não existe — indique a instalação com --dir" >&2
  exit 2
fi

step() { printf '\n== %s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
run() {  # executa (ou só mostra, no --dry-run)
  printf '  + %s\n' "$*"
  [ "$DRY" -eq 1 ] || "$@"
}
ask() {  # pergunta s/N; -y responde sim; sem terminal, não
  [ "$YES" -eq 1 ] && return 0
  if [ ! -t 0 ]; then info "(sem terminal para perguntar: pulei — use -y)"; return 1; fi
  local r
  read -r -p "  $* [s/N] " r
  case "$r" in s|S|sim|Sim|y|Y) return 0 ;; *) return 1 ;; esac
}
user_ok() { id "$WEBUSER" >/dev/null 2>&1; }
as_web_test() { user_ok && [ "$(id -u)" -eq 0 ] && runuser -u "$WEBUSER" -- test "$@"; }
cfg_get() {
  [ -f "$DIR/web/config.php" ] && command -v php >/dev/null 2>&1 || return 0
  php -n -d display_errors=stderr -r '$c = @include $argv[1]; if (is_array($c) && isset($c[$argv[2]]) && is_string($c[$argv[2]])) echo $c[$argv[2]];' \
    "$DIR/web/config.php" "$1" 2>/dev/null || true
}
fpm_versions() { ls -1d "$PHP_ETC"/*/fpm 2>/dev/null | awk -F/ '{print $(NF-1)}' | sort -V; }
is_snap() {  # snap de verdade ou script que só chama o snap (/usr/bin/chromium-browser do Ubuntu)
  case "$1" in /snap/*) return 0 ;; esac
  case "$(readlink -f "$1" 2>/dev/null)" in /snap/*|*/bin/snap) return 0 ;; esac
  # sem pipes: com "set -o pipefail", "head | grep -q" pode falhar por SIGPIPE quando o grep sai antes
  [ "$(stat -c %s "$1" 2>/dev/null || echo 999999)" -lt 65536 ] || return 1
  local body
  body=$(head -c 4096 "$1" 2>/dev/null) || return 1
  [[ $body == '#!'* && $body == */snap/* ]]
}

echo "Painel web — instalação: $DIR · usuário do PHP-FPM: $WEBUSER$([ "$DRY" -eq 1 ] && echo ' · SIMULAÇÃO (--dry-run)')"

# ------------------------------------------------------------------ 1. pacotes
step "1. Pacotes (nginx, php-fpm, acl)"
pkgs=""
command -v nginx >/dev/null 2>&1 || [ -d /etc/nginx ] || pkgs="$pkgs nginx"
[ -n "$(fpm_versions)" ] || pkgs="$pkgs php-fpm"
command -v setfacl >/dev/null 2>&1 || pkgs="$pkgs acl"
if [ -z "$pkgs" ]; then
  info "OK: já instalados"
elif ! command -v apt-get >/dev/null 2>&1; then
  info "faltam:$pkgs — instale pelo gerenciador de pacotes da distribuição e rode de novo"
elif ask "Instalar$pkgs (apt-get install)?"; then
  run apt-get update -q
  run apt-get install -y $pkgs
else
  info "pulado — instale depois: sudo apt install$pkgs"
fi

# ------------------------------------------------------------------ 2. pasta de relatórios
step "2. Pasta de relatórios"
rdir=$(cfg_get reports_dir)
if [ -n "$rdir" ] && [ ! -d "$rdir" ]; then
  info "reports_dir do web/config.php ($rdir) não existe — usando $DIR/reports (corrija ou remova a linha reports_dir)"
  rdir=""
fi
[ -n "$rdir" ] || rdir="$DIR/reports"
[ -d "$rdir" ] || run mkdir -p "$rdir"
if user_ok; then
  [ "$(stat -c %G "$rdir" 2>/dev/null)" = "$WEBUSER" ] && [ -g "$rdir" ] \
    && info "OK: $rdir com grupo $WEBUSER e 2750" \
    || { run chgrp -R "$WEBUSER" "$rdir"; run chmod 2750 "$rdir"; }
  run chmod 755 "$DIR" "$DIR/web"
  # o PHP-FPM precisa atravessar as pastas acima da instalação (ex.: /opt/sistemas)
  p=$(dirname "$DIR")
  while [ "$p" != "/" ] && [ -n "$p" ]; do
    if [ "$(id -u)" -eq 0 ] && ! as_web_test -x "$p"; then
      if command -v setfacl >/dev/null 2>&1; then run setfacl -m "u:$WEBUSER:x" "$p"
      else run chmod o+x "$p"; fi
    fi
    p=$(dirname "$p")
  done
else
  info "usuário $WEBUSER não existe (PHP-FPM instalado?) — permissões puladas; indique outro com --user"
fi
info "no config/settings.yaml, use a mesma pasta: general.output_dir: $rdir"

# ------------------------------------------------------------------ 3. web/config.php
step "3. web/config.php e identificação (provedor · setor)"
if [ -f "$DIR/web/config.php" ]; then
  info "OK: já existe (não alterado)"
else
  run cp "$DIR/web/config.example.php" "$DIR/web/config.php"
  info "os caminhos e o título (provedor · setor do settings.yaml) já são os da instalação"
fi
gen_get() {  # valor simples de general.<chave> no settings.yaml (sem aspas e comentário)
  awk -v k="$1" '/^general:/{g=1;next} /^[^ \t#]/{g=0} g && $0 ~ "^[ \t]+"k"[ \t]*:" {sub(/^[^:]*:[ \t]*/,""); print; exit}' \
    "$DIR/config/settings.yaml" 2>/dev/null | sed 's/[[:space:]]#.*$//; s/^["'"'"']//; s/["'"'"'][[:space:]]*$//; s/[[:space:]]*$//'
}
tk="$DIR/.venv/bin/noc-toolkit"
owner=$(stat -c %U "$DIR")
if [ ! -f "$DIR/config/settings.yaml" ]; then
  info "sem config/settings.yaml — copie o exemplo e rode de novo para gravar o provedor e o setor"
elif [ ! -x "$tk" ]; then
  info "noc-toolkit não encontrado em $tk — depois: noc-toolkit identity -o \"Provedor\" -d \"Setor\""
elif [ -n "$ORG$DEPT" ]; then
  idargs=()
  [ -n "$ORG" ] && idargs+=(-o "$ORG")
  [ -n "$DEPT" ] && idargs+=(-d "$DEPT")
  run runuser -u "$owner" -- env -C "$DIR" "$tk" identity "${idargs[@]}"
elif [ -z "$(gen_get organization)" ]; then
  if [ "$YES" -eq 0 ] && [ -t 0 ]; then
    info "general.organization está vazio: informe o provedor e o setor (topo dos relatórios e do painel; Enter mantém)"
    run runuser -u "$owner" -- env -C "$DIR" "$tk" identity -i
  else
    info "general.organization está vazio — depois: noc-toolkit identity -o \"Provedor\" -d \"Setor\" (ou --org/--dept aqui)"
  fi
else
  info "OK: identificação: $(gen_get organization) · $(gen_get department)"
fi
logo=$(gen_get logo)
if [ -n "$logo" ] && user_ok; then
  case "$logo" in /*) lf=$logo ;; *) lf="$DIR/$logo" ;; esac
  if [ ! -f "$lf" ]; then
    info "general.logo: $lf não existe"
  elif [ "$(id -u)" -eq 0 ] && as_web_test -r "$lf"; then
    info "OK: $WEBUSER lê o logotipo $lf"
  elif command -v setfacl >/dev/null 2>&1; then
    run setfacl -m "u:$WEBUSER:x" "$(dirname "$lf")"
    run setfacl -m "u:$WEBUSER:r" "$lf"
  else
    run chmod o+r "$lf"
  fi
fi

# ------------------------------------------------------------------ 4. botão do executivo
step "4. Botão \"Gerar relatório executivo\" (leitura do histórico e do settings.yaml)"
if ! user_ok; then
  info "pulado: usuário $WEBUSER não existe"
else
  # histórico pelo grupo (sem ACL): state/ com o grupo do PHP-FPM e setgid; arquivos novos herdam o grupo
  sdir="$DIR/state"
  owner=$(stat -c %U "$DIR")
  if [ ! -d "$sdir" ]; then
    run install -d -o "$owner" -g "$WEBUSER" -m 2750 "$sdir"
  elif [ "$(stat -c %G "$sdir")" != "$WEBUSER" ] || [ ! -g "$sdir" ]; then
    run chgrp "$WEBUSER" "$sdir"
    run chmod 2750 "$sdir"
  else
    info "OK: $sdir no grupo $WEBUSER com setgid"
  fi
  if [ -e "$sdir/events.jsonl" ]; then
    command -v setfacl >/dev/null 2>&1 && getfacl -cp "$sdir/events.jsonl" 2>/dev/null | grep -q '^user:.' \
      && run setfacl -b "$sdir/events.jsonl"      # ACL antiga: o grupo:: dela anularia o chmod
    run chgrp "$WEBUSER" "$sdir/events.jsonl"
    run chmod 640 "$sdir/events.jsonl"
  fi
  sg=$(grep -E '^\s*state_group\s*:' "$DIR/config/settings.yaml" 2>/dev/null | head -1 | sed 's/.*:\s*//; s/\s*#.*//; s/["'"'"']//g')
  if [ "$sg" = "$WEBUSER" ]; then
    info "OK: general.state_group: $WEBUSER no config/settings.yaml"
  else
    info "no config/settings.yaml, em general:, ponha  state_group: $WEBUSER  (o events.jsonl sai com 640 e esse grupo)"
  fi
  # settings.yaml: ACL; sem setfacl, pelo grupo
  f="$DIR/config/settings.yaml"
  if [ -e "$f" ]; then
    if command -v setfacl >/dev/null 2>&1; then
      run setfacl -m "u:$WEBUSER:x" "$(dirname "$f")"
      run setfacl -m "u:$WEBUSER:r" "$f"
    else
      run chgrp "$WEBUSER" "$f"
      run chmod 640 "$f"
    fi
  fi
  if command -v setfacl >/dev/null 2>&1; then
    run setfacl -m "u:$WEBUSER:rwx" "$rdir"     # o executivo gerado pelo botão entra na lista
  else
    info "sem setfacl: o executivo do botão só é exibido, não entra na lista (opcional: sudo apt install acl)"
  fi
fi

# ------------------------------------------------------------------ 5. nginx
step "5. Site do nginx"
site=$(grep -lsF "$DIR/web" "$NGINX_SITES"/* 2>/dev/null | head -1)
ver=$(fpm_versions | tail -1)
if [ -n "$site" ] && [ "$FORCE" -eq 0 ]; then
  info "OK: $site já aponta para $DIR/web (não alterado; --force recria)"
elif [ ! -d "$NGINX_AVAIL" ]; then
  info "pulado: $NGINX_AVAIL não existe (nginx instalado?)"
else
  target="$NGINX_AVAIL/$SITE_NAME"
  if [ -e "$target" ] && [ "$FORCE" -eq 0 ] && ! grep -qF "$DIR/web" "$target"; then
    info "pulado: $target já existe e é de outro site — use --force para sobrescrever"
  else
    [ -n "$SERVER_NAME" ] || SERVER_NAME=$(hostname -f 2>/dev/null || hostname)
    sedx=(-e "s#root /opt/noc-toolkit/web;#root $DIR/web;#" -e "s#server_name noc-relatorios.local;#server_name $SERVER_NAME;#")
    # php-fpm.sock (Debian/Ubuntu) aponta para a versão em uso e sobrevive à troca de versão; sem ele, o da instalada
    sock=php-fpm.sock
    [ -S "$PHP_RUN/$sock" ] || [ -z "$ver" ] || sock="php$ver-fpm.sock"
    sedx+=(-e "s#unix:/run/php/php[0-9.]*-fpm.sock#unix:$PHP_RUN/$sock#")
    printf '  + sed (root %s/web, server_name %s, %s) web/nginx.conf.example > %s\n' "$DIR" "$SERVER_NAME" "$sock" "$target"
    [ "$DRY" -eq 1 ] || sed "${sedx[@]}" "$DIR/web/nginx.conf.example" > "$target"
    [ -e "$NGINX_SITES/$SITE_NAME" ] || run ln -s "$target" "$NGINX_SITES/$SITE_NAME"
    if [ -e "$NGINX_SITES/default" ]; then
      info "o site 'default' do nginx responde a quem acessa pelo IP; o painel responde por $SERVER_NAME"
      if ask "Desativar o site 'default' (remove só o link em $NGINX_SITES; o arquivo fica em $NGINX_AVAIL)?"; then
        run rm -f "$NGINX_SITES/default"
      fi
    fi
    if [ "$DRY" -eq 1 ]; then
      info "+ nginx -t && systemctl reload nginx"
    elif command -v nginx >/dev/null 2>&1 && nginx -t >/dev/null 2>&1; then
      run systemctl reload nginx
      info "painel em http://$SERVER_NAME/ — restrinja o acesso (allow/deny ou auth_basic) no $target"
    else
      info "ERRO: nginx -t falhou — o site foi desativado; veja: sudo nginx -t"
      rm -f "$NGINX_SITES/$SITE_NAME"
    fi
  fi
fi

# ------------------------------------------------------------------ 6. navegador do "Gerar PDF"
step "6. Navegador do \"Gerar PDF\""
deb="" snapb=""
for c in /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome /usr/bin/google-chrome-stable /snap/bin/chromium; do
  [ -x "$c" ] || continue
  if is_snap "$c"; then [ -n "$snapb" ] || snapb=$c; else deb=$c; break; fi
done
if [ -n "$deb" ]; then
  info "OK: $deb (pacote .deb)"
else
  [ -n "$snapb" ] && info "só o Chromium snap ($snapb): ele não roda como $WEBUSER (\"cannot track application process\")" \
    || info "nenhum Chromium/Chrome instalado"
  . /etc/os-release 2>/dev/null || true
  if [ "${ID:-}" = "ubuntu" ] || [ -n "$snapb" ]; then
    arch=$(dpkg --print-architecture 2>/dev/null || echo "?")
    if [ "$arch" != "amd64" ]; then
      info "o Google Chrome .deb só existe para amd64 (este é $arch) — sem \"Gerar PDF\" por enquanto"
    elif [ "$CHROME" -eq 1 ] || ask "Baixar e instalar o Google Chrome .deb (dl.google.com)?"; then
      tmp=$(mktemp -d)
      url=https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
      if command -v wget >/dev/null 2>&1; then run wget -q -O "$tmp/chrome.deb" "$url"; else run curl -fsSL -o "$tmp/chrome.deb" "$url"; fi
      run apt-get install -y "$tmp/chrome.deb"
      rm -rf "$tmp"
    else
      info "pulado — depois: sudo $0 --chrome"
    fi
  elif [ "$CHROME" -eq 1 ] || ask "Instalar o chromium (apt-get install chromium)?"; then
    run apt-get install -y chromium
  else
    info "pulado — depois: sudo apt install chromium"
  fi
fi

# ------------------------------------------------------------------ 7. conferência
step "7. Conferência (check_panel.sh)"
if [ "$DRY" -eq 1 ]; then
  info "+ $DIR/scripts/check_panel.sh --dir $DIR --user $WEBUSER"
else
  "$DIR/scripts/check_panel.sh" --dir "$DIR" --user "$WEBUSER"
fi
