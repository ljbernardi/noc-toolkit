#!/usr/bin/env bash
# Confere o que o painel web (web/index.php) precisa no servidor. Só lê — não altera nada.
#
#   scripts/check_panel.sh                 # pasta da instalação = a pasta acima deste script
#   scripts/check_panel.sh --dir /opt/noc-toolkit --user www-data
#
# Confere:
#   1. PHP-FPM instalado e se `proc_open` está bloqueado (disable_functions) — sem ele não há "Gerar PDF";
#      `open_basedir` (pode esconder o Chromium e a pasta de relatórios);
#   2. Chromium/Chrome para o "Gerar PDF" e, rodando como root, se ele abre como o usuário do PHP-FPM;
#   3. pasta de relatórios (web/config.php → reports_dir): existe, o usuário do PHP-FPM lê, setgid no grupo,
#      relatórios com outro grupo;
#   4. web/config.php e o site do nginx (fastcgi_pass apontando para um socket do PHP-FPM que existe).
# Saída: uma linha por item (OK / AVISO / ERRO). Código 0 sem erros, 1 com erro.
# Caminhos alternativos (testes): PHP_ETC (padrão /etc/php), NGINX_SITES (padrão /etc/nginx/sites-enabled).
set -uo pipefail

DIR=""
WEBUSER=www-data
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=$2; shift 2 ;;
    --user) WEBUSER=$2; shift 2 ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
[ -n "$DIR" ] || DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PHP_ETC=${PHP_ETC:-/etc/php}
NGINX_SITES=${NGINX_SITES:-/etc/nginx/sites-enabled}

errors=0
ok()   { printf '  OK     %s\n' "$*"; }
warn() { printf '  AVISO  %s\n' "$*"; }
err()  { printf '  ERRO   %s\n' "$*"; errors=$((errors + 1)); }
is_root() { [ "$(id -u)" -eq 0 ]; }
as_web() {  # roda como o usuário do PHP-FPM (só como root); sem root, roda como o usuário atual
  if is_root && id "$WEBUSER" >/dev/null 2>&1; then runuser -u "$WEBUSER" -- "$@"; else "$@"; fi
}

if is_root && id "$WEBUSER" >/dev/null 2>&1; then AS="$WEBUSER"; else AS="$(id -un) (rode como root para conferir como $WEBUSER)"; fi
echo "Painel web — $DIR (permissões conferidas como: $AS)"

# ------------------------------------------------------------------ 1. PHP-FPM
inis=$(ls -1 "$PHP_ETC"/*/fpm/php.ini 2>/dev/null || true)
if [ -z "$inis" ]; then
  err "PHP-FPM não encontrado em $PHP_ETC/*/fpm — instale: sudo apt install nginx php-fpm"
else
  for ini in $inis; do
    ver=$(basename "$(dirname "$(dirname "$ini")")")
    pools=$(ls -1 "$(dirname "$ini")"/pool.d/*.conf 2>/dev/null || true)
    df=$(grep -hE '^\s*disable_functions\s*=' "$ini" 2>/dev/null | tail -1 | cut -d= -f2-)
    pdf=$(grep -hE '^\s*php_(admin_)?value\[disable_functions\]' $pools 2>/dev/null | tail -1 | cut -d= -f2-)
    if printf '%s,%s' "$df" "$pdf" | tr -d ' ' | tr ',' '\n' | grep -qx 'proc_open'; then
      err "PHP $ver: proc_open está em disable_functions — o botão \"Gerar PDF\" não aparece (remova de $ini ou do pool)"
    else
      ok "PHP $ver: proc_open liberado"
    fi
    ob=$(grep -hE '^\s*open_basedir\s*=' "$ini" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d ' "')
    obp=$(grep -hE '^\s*php_(admin_)?value\[open_basedir\]' $pools 2>/dev/null | tail -1 | cut -d= -f2- | tr -d ' "')
    [ -n "$obp" ] && ob=$obp
    if [ -n "$ob" ]; then
      warn "PHP $ver: open_basedir=$ob — precisa incluir a pasta de relatórios, /tmp e o Chromium"
    fi
  done
fi

# ------------------------------------------------------------------ 2. Chromium
cfg_get() {  # valor de web/config.php (ou vazio)
  [ -f "$DIR/web/config.php" ] && command -v php >/dev/null 2>&1 || return 0
  php -r '$c = @include $argv[1]; if (is_array($c) && isset($c[$argv[2]])) echo is_bool($c[$argv[2]]) ? ($c[$argv[2]] ? "1" : "0") : $c[$argv[2]];' \
    "$DIR/web/config.php" "$1" 2>/dev/null || true
}
browser=$(cfg_get pdf_browser)
gen=$(cfg_get pdf_generate)
if [ -z "$browser" ]; then
  for c in /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome /usr/bin/google-chrome-stable /snap/bin/chromium; do
    [ -x "$c" ] && { browser=$c; break; }
  done
fi
if [ "$gen" = "0" ]; then
  ok "\"Gerar PDF\" desligado em web/config.php (pdf_generate => false)"
elif [ -z "$browser" ] || [ ! -x "$browser" ]; then
  warn "Chromium não encontrado — sem \"Gerar PDF\" no painel e sem --pdf (instale: sudo apt install chromium)"
else
  case "$browser" in /snap/*) warn "$browser é snap: o confinamento costuma impedir o acesso ao /tmp do PHP-FPM; prefira o pacote .deb";; esac
  if is_root && id "$WEBUSER" >/dev/null 2>&1; then
    tmp=$(mktemp -d); chown "$WEBUSER" "$tmp"
    if as_web env HOME="$tmp" timeout 60 "$browser" --headless=new --disable-gpu --no-first-run \
         --user-data-dir="$tmp/p" --print-to-pdf="$tmp/t.pdf" about:blank >"$tmp/log" 2>&1 && [ -s "$tmp/t.pdf" ]; then
      ok "Chromium ($browser) gera PDF como $WEBUSER"
    else
      err "Chromium ($browser) não gerou PDF como $WEBUSER: $(tail -1 "$tmp/log" 2>/dev/null)"
    fi
    rm -rf "$tmp"
  else
    ok "Chromium encontrado: $browser (rode como root para testar como $WEBUSER)"
  fi
fi

# ------------------------------------------------------------------ 3. pasta de relatórios
rdir=$(cfg_get reports_dir)
[ -n "$rdir" ] || rdir="$DIR/reports"
if [ ! -d "$rdir" ]; then
  err "pasta de relatórios não existe: $rdir (ajuste reports_dir em web/config.php)"
else
  if as_web test -r "$rdir" -a -x "$rdir"; then ok "${AS%% *} lê a pasta $rdir"
  else err "$WEBUSER não lê $rdir — sudo chgrp -R $WEBUSER $rdir && sudo chmod 2750 $rdir"; fi
  [ -g "$rdir" ] && ok "setgid em $rdir (relatórios novos herdam o grupo)" \
    || warn "sem setgid em $rdir — relatórios novos podem ficar ilegíveis para o painel: sudo chmod g+s $rdir"
  grp=$(stat -c %G "$rdir" 2>/dev/null)
  if id "$WEBUSER" >/dev/null 2>&1; then
    other=$(find "$rdir" -maxdepth 1 -type f \( -name '*.html' -o -name '*.pdf' -o -name '*.json' \) ! -group "$grp" 2>/dev/null | wc -l)
    [ "$other" -eq 0 ] || warn "$other relatório(s) com grupo diferente de $grp: sudo chgrp $grp $rdir/*"
    unread=0
    for f in $(find "$rdir" -maxdepth 1 -type f -name '*.html' 2>/dev/null | head -50); do
      as_web test -r "$f" || unread=$((unread + 1))
    done
    [ "$unread" -eq 0 ] || err "$unread relatório(s) HTML que $WEBUSER não lê (permissão 640 e grupo $grp)"
  fi
fi

# ------------------------------------------------------------------ 4. config e nginx
[ -f "$DIR/web/config.php" ] && ok "web/config.php presente" \
  || warn "sem web/config.php — usando os padrões (cp web/config.example.php web/config.php)"
site=$(grep -lsF "$DIR/web" "$NGINX_SITES"/* 2>/dev/null | head -1)
if [ -z "$site" ]; then
  warn "nenhum site do nginx em $NGINX_SITES aponta para $DIR/web (veja web/nginx.conf.example)"
else
  sock=$(grep -oE 'fastcgi_pass\s+unix:[^;]+' "$site" | head -1 | sed 's/.*unix://')
  if [ -n "$sock" ] && [ ! -S "$sock" ]; then
    err "nginx ($site) usa $sock, que não existe — ajuste fastcgi_pass (ls /run/php/)"
  else
    ok "nginx: $site${sock:+ → $sock}"
  fi
fi

[ "$errors" -eq 0 ] && echo "Painel: nenhum erro." || echo "Painel: $errors erro(s) — veja acima."
[ "$errors" -eq 0 ]
