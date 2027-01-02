#!/usr/bin/env bash
# Confere o que o painel web (web/index.php) precisa no servidor. Só lê — não altera nada.
#
#   scripts/check_panel.sh                 # pasta da instalação = a pasta acima deste script
#   scripts/check_panel.sh --dir /opt/noc-toolkit --user www-data
#
# Confere:
#   1. PHP-FPM instalado e se `proc_open` está bloqueado (disable_functions) — sem ele não há "Gerar PDF";
#      `open_basedir` (pode esconder o Chromium e a pasta de relatórios); arquivos do painel (web/index.php e
#      web/panel_*.php) presentes e legíveis para o usuário do PHP-FPM;
#   2. Chromium/Chrome para o "Gerar PDF" (o .deb antes do snap — inclusive o chromium-browser do Ubuntu, que só
#      chama o snap) e, rodando como root, se ele abre como o usuário do PHP-FPM;
#   3. pasta de relatórios (web/config.php → reports_dir; padrão <instalação>/reports): existe, o usuário do
#      PHP-FPM lê, setgid no grupo, relatórios com outro grupo;
#   4. web/config.php e o site do nginx (fastcgi_pass apontando para o socket da versão do PHP-FPM instalada;
#      sem site, mostra o comando que gera um a partir do web/nginx.conf.example);
#   5. botão "Gerar relatório executivo": noc-toolkit encontrado, leitura do histórico e do settings.yaml pelo
#      usuário do PHP-FPM e, rodando como root, uma geração real como ele (executive-report --days 1, num
#      temporário apagado em seguida; só lê o histórico, não acessa a rede).
# Saída: uma linha por item (OK / AVISO / ERRO). Código 0 sem erros, 1 com erro.
# Caminhos alternativos (testes): PHP_ETC (padrão /etc/php), PHP_RUN (padrão /run/php),
# NGINX_SITES (padrão /etc/nginx/sites-enabled).
set -uo pipefail

DIR=""
WEBUSER=www-data
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=$2; shift 2 ;;
    --user) WEBUSER=$2; shift 2 ;;
    -h|--help) sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
[ -n "$DIR" ] || DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PHP_ETC=${PHP_ETC:-/etc/php}
NGINX_SITES=${NGINX_SITES:-/etc/nginx/sites-enabled}
PHP_RUN=${PHP_RUN:-/run/php}

errors=0
fpm_vers=""
ok()   { printf '  OK     %s\n' "$*"; }
warn() { printf '  AVISO  %s\n' "$*"; }
err()  { printf '  ERRO   %s\n' "$*"; errors=$((errors + 1)); }
is_root() { [ "$(id -u)" -eq 0 ]; }
as_web() {  # roda como o usuário do PHP-FPM (só como root); sem root, roda como o usuário atual
  if is_root && id "$WEBUSER" >/dev/null 2>&1; then runuser -u "$WEBUSER" -- "$@"; else "$@"; fi
}

diag() { printf '         %s\n' "$@"; }
diagnose() {  # por que o usuário do PHP-FPM não lê $1: pasta que bloqueia, ACL (entrada/máscara), sistema de arquivos
  local f=$1 d blk="" dirs=() acl mask ent fs
  is_root && id "$WEBUSER" >/dev/null 2>&1 || return 0
  diag "diagnóstico de $f:"
  if command -v namei >/dev/null 2>&1; then
    namei -l "$f" 2>/dev/null | tail -n +2 | while IFS= read -r l; do diag "  $l"; done
  fi
  d=$(dirname "$f")
  while :; do dirs=("$d" "${dirs[@]}"); [ "$d" = "/" ] && break; d=$(dirname "$d"); done
  for d in "${dirs[@]}"; do
    as_web test -x "$d" || { blk=$d; break; }
  done
  if [ -n "$blk" ]; then
    diag "→ a pasta $blk não deixa o $WEBUSER passar: sudo setfacl -m u:$WEBUSER:x $blk  (ou: sudo chmod o+x $blk)"
    return 0
  fi
  fs=$(findmnt -no FSTYPE,OPTIONS -T "$f" 2>/dev/null)
  if printf '%s' "$fs" | grep -qw noacl; then
    diag "→ o sistema de arquivos não aceita ACL ($fs): use o grupo (abaixo)"
  elif command -v getfacl >/dev/null 2>&1; then
    acl=$(getfacl -p "$f" 2>/dev/null)
    printf '%s\n' "$acl" | grep -vE '^(#|$)' | while IFS= read -r l; do diag "  $l"; done
    ent=$(printf '%s\n' "$acl" | grep -E "^user:$WEBUSER:" | head -1 | cut -d: -f3 | cut -c1-3)
    mask=$(printf '%s\n' "$acl" | grep -E '^mask::' | head -1 | cut -d: -f3 | cut -c1-3)
    if [ -z "$ent" ]; then
      diag "→ a ACL não tem entrada para o $WEBUSER (setfacl não aplicado, ou o arquivo foi recriado depois)"
    elif [ "${ent:0:1}" != "r" ]; then
      diag "→ a entrada do $WEBUSER na ACL não tem leitura: sudo setfacl -m u:$WEBUSER:r $f"
    elif [ -n "$mask" ] && [ "${mask:0:1}" != "r" ]; then
      diag "→ a máscara da ACL está zerada (mask::$mask — um chmod depois do setfacl): sudo setfacl -m m::r $f"
    fi
  else
    diag "→ sem getfacl para ver a ACL (sudo apt install acl)"
  fi
  diag "→ sem ACL, pelo grupo: sudo chgrp $WEBUSER $f && sudo chmod 640 $f$( [ "$(basename "$f")" = events.jsonl ] \
    && printf ' — e general.state_group: %s no settings.yaml (mantém 640 e o grupo)' "$WEBUSER")"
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
    fpm_vers="$fpm_vers $ver"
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

# arquivos do painel: o index.php e as partes que ele carrega (lista PANEL_PARTS)
if [ -f "$DIR/web/index.php" ]; then
  parts=$(sed -n "s/^const PANEL_PARTS = \[\(.*\)\];.*/\1/p" "$DIR/web/index.php" | tr -d "',")
  bad=""
  for f in index.php $(printf 'panel_%s.php ' $parts); do
    if [ ! -f "$DIR/web/$f" ]; then bad=1; err "falta $DIR/web/$f — o painel não abre; copie a pasta web/ inteira da mesma versão (ou rode o update.sh de novo)"
    elif ! as_web test -r "$DIR/web/$f"; then bad=1; err "$WEBUSER não lê $DIR/web/$f — sudo chmod 644 $DIR/web/*.php"; diagnose "$DIR/web/$f"; fi
  done
  [ -n "$bad" ] || ok "arquivos do painel (web/index.php e web/panel_*.php) completos e legíveis"
fi

# ------------------------------------------------------------------ 2. Chromium
cfg_get() {  # valor de web/config.php (ou vazio)
  [ -f "$DIR/web/config.php" ] && command -v php >/dev/null 2>&1 || return 0
  # -n: sem php.ini (nenhum aviso de extensão/JIT/opcache sai na saída e vira parte do valor lido)
  php -n -d display_errors=stderr -r '$c = @include $argv[1]; if (is_array($c) && isset($c[$argv[2]])) echo is_bool($c[$argv[2]]) ? ($c[$argv[2]] ? "1" : "0") : $c[$argv[2]];' \
    "$DIR/web/config.php" "$1" 2>/dev/null || true
}
is_snap() {  # snap de verdade ou script que só chama o snap (/usr/bin/chromium-browser do Ubuntu)
  case "$1" in /snap/*) return 0 ;; esac
  case "$(readlink -f "$1" 2>/dev/null)" in /snap/*|*/bin/snap) return 0 ;; esac
  # sem pipes: com "set -o pipefail", "head | grep -q" pode falhar por SIGPIPE quando o grep sai antes
  [ "$(stat -c %s "$1" 2>/dev/null || echo 999999)" -lt 65536 ] || return 1
  local body
  body=$(head -c 4096 "$1" 2>/dev/null) || return 1
  [[ $body == '#!'* && $body == */snap/* ]]
}
CHROME_DEB="cd /tmp && wget https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb && sudo apt install ./google-chrome-stable_current_amd64.deb; depois, no web/config.php: 'pdf_browser' => '/usr/bin/google-chrome-stable', (e general.pdf_browser no config/settings.yaml)"
browser=$(cfg_get pdf_browser)
gen=$(cfg_get pdf_generate)
if [ -z "$browser" ]; then
  snapb=""
  for c in /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome /usr/bin/google-chrome-stable /snap/bin/chromium; do
    [ -x "$c" ] || continue
    if is_snap "$c"; then [ -n "$snapb" ] || snapb=$c; else browser=$c; break; fi
  done
  [ -n "$browser" ] || browser=$snapb
fi
if [ "$gen" = "0" ]; then
  ok "\"Gerar PDF\" desligado em web/config.php (pdf_generate => false)"
elif [ -z "$browser" ] || [ ! -x "$browser" ]; then
  warn "Chromium não encontrado — sem \"Gerar PDF\" no painel e sem --pdf (instale: sudo apt install chromium)"
else
  snap=0
  if is_snap "$browser"; then
    snap=1
    warn "$browser é o Chromium snap: o confinamento não deixa ele rodar como $WEBUSER. Instale o Chrome .deb: $CHROME_DEB"
  fi
  if is_root && id "$WEBUSER" >/dev/null 2>&1; then
    tmp=$(mktemp -d); chown "$WEBUSER" "$tmp"
    if as_web env HOME="$tmp" timeout 60 "$browser" --headless=new --disable-gpu --no-first-run \
         --user-data-dir="$tmp/p" --print-to-pdf="$tmp/t.pdf" about:blank >"$tmp/log" 2>&1 && [ -s "$tmp/t.pdf" ]; then
      ok "Chromium ($browser) gera PDF como $WEBUSER"
    else
      err "Chromium ($browser) não gerou PDF como $WEBUSER: $(tail -1 "$tmp/log" 2>/dev/null)"
      [ "$snap" -eq 1 ] && printf '         %s\n' "solução: instale o Chrome .deb (veja o AVISO acima) e indique o caminho no pdf_browser"
    fi
    rm -rf "$tmp"
  else
    ok "Chromium encontrado: $browser (rode como root para testar como $WEBUSER)"
  fi
fi

# ------------------------------------------------------------------ 3. pasta de relatórios
rdir=$(cfg_get reports_dir)
if [ -n "$rdir" ] && [ ! -d "$rdir" ] && [ -d "$DIR/reports" ]; then
  warn "reports_dir do web/config.php ($rdir) não existe — o painel usa $DIR/reports; corrija ou remova a linha reports_dir"
  rdir="$DIR/reports"
fi
[ -n "$rdir" ] || rdir="$DIR/reports"
if [ ! -d "$rdir" ]; then
  err "pasta de relatórios não existe: $rdir — crie (mkdir -p $rdir) e use a mesma em general.output_dir do config/settings.yaml, ou ajuste reports_dir em web/config.php"
else
  if as_web test -r "$rdir" -a -x "$rdir"; then ok "${AS%% *} lê a pasta $rdir"
  else err "$WEBUSER não lê $rdir — sudo chgrp -R $WEBUSER $rdir && sudo chmod 2750 $rdir"; diagnose "$rdir/."; fi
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
last_ver=$(printf '%s\n' $fpm_vers | sort -V | tail -1)
# php-fpm.sock (Debian/Ubuntu) aponta para a versão em uso e sobrevive à troca de versão; sem ele, o da instalada
good_sock=php-fpm.sock
[ -S "$PHP_RUN/$good_sock" ] || [ -z "$last_ver" ] || good_sock="php$last_ver-fpm.sock"
if [ -z "$site" ]; then
  warn "nenhum site do nginx em $NGINX_SITES aponta para $DIR/web — para criar a partir do modelo:"
  printf '         %s\n' "sudo sed -e 's#/opt/noc-toolkit/web#$DIR/web#' -e 's#unix:/run/php/php[0-9.]*-fpm.sock#unix:$PHP_RUN/$good_sock#' $DIR/web/nginx.conf.example | sudo tee /etc/nginx/sites-available/noc-toolkit >/dev/null" \
    "sudo ln -s /etc/nginx/sites-available/noc-toolkit /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx" \
    "(ajuste o server_name no arquivo)"
else
  sock=$(grep -oE 'fastcgi_pass\s+unix:[^;]+' "$site" | head -1 | sed 's/.*unix://')
  sver=$(printf '%s' "$sock" | grep -oE 'php[0-9]+\.[0-9]+' | head -1 | sed 's/php//')
  if [ -n "$sver" ] && [ -n "$fpm_vers" ] && ! printf '%s\n' $fpm_vers | grep -qx "$sver"; then
    err "nginx ($site) usa o PHP $sver ($sock), mas o PHP-FPM instalado é$fpm_vers — troque para: fastcgi_pass unix:$PHP_RUN/$good_sock;"
  elif [ -n "$sock" ] && [ ! -S "$sock" ]; then
    fix="ajuste fastcgi_pass (ls $PHP_RUN/)"      # ex.: versão antiga removida, com /etc/php/<versão> ainda no disco
    [ -S "$PHP_RUN/$good_sock" ] && fix="troque para: fastcgi_pass unix:$PHP_RUN/$good_sock;"
    err "nginx ($site) usa $sock, que não existe — $fix"
  else
    real=$(readlink -f "$sock" 2>/dev/null || true)
    ok "nginx: $site${sock:+ → $sock}$([ -n "$real" ] && [ "$real" != "$sock" ] && printf ' (%s)' "$(basename "$real")")"
  fi
fi

# ------------------------------------------------------------------ 5. "Gerar relatório executivo"
egen=$(cfg_get exec_generate)
tdir=$(cfg_get toolkit_dir)
if [ -z "$tdir" ]; then  # padrão do painel: a instalação (se tem o .venv), senão a pasta acima da de relatórios
  if [ -x "$DIR/.venv/bin/noc-toolkit" ]; then tdir=$DIR; else tdir=$(dirname "$rdir"); fi
fi
tbin=$(cfg_get toolkit_bin)
[ -n "$tbin" ] || tbin="$tdir/.venv/bin/noc-toolkit"
acl_hint() { command -v setfacl >/dev/null 2>&1 && echo "" || echo "sudo apt install acl && "; }
if [ "$egen" = "0" ]; then
  ok "\"Gerar relatório executivo\" desligado em web/config.php (exec_generate => false)"
elif [ ! -x "$tbin" ]; then
  warn "noc-toolkit não encontrado em $tbin — o botão \"Gerar relatório executivo\" não aparece (ajuste toolkit_dir/toolkit_bin em web/config.php)"
else
  missing=0
  for f in "$tdir/state/events.jsonl" "$tdir/config/settings.yaml"; do
    [ -e "$f" ] || continue
    if as_web test -r "$f"; then
      ok "${AS%% *} lê $f"
    else
      err "$WEBUSER não lê $f — sem ele o botão do executivo falha (diagnóstico abaixo; ou sudo scripts/install_panel.sh)"
      diagnose "$f"
      missing=1
    fi
  done
  [ -e "$tdir/state/events.jsonl" ] || warn "$tdir/state/events.jsonl ainda não existe (rode um módulo); o executivo sai vazio"
  if as_web test -w "$rdir"; then
    ok "${AS%% *} grava em $rdir: o executivo gerado pelo botão entra na lista"
  else
    warn "$WEBUSER não grava em $rdir: o executivo do botão só é exibido, não entra na lista (opcional: $(acl_hint)sudo setfacl -m u:$WEBUSER:rwx $rdir)"
  fi
  if [ "$missing" -eq 0 ] && is_root && id "$WEBUSER" >/dev/null 2>&1; then
    tmp=$(mktemp -d); chown "$WEBUSER" "$tmp"
    if as_web env -C "$tdir" HOME="$tmp" PATH=/usr/bin:/bin LANG=C.UTF-8 timeout 120 "$tbin" executive-report --days 1 \
         -o "$tmp" >"$tmp/log" 2>&1 && ls "$tmp"/executivo_quedas_*.html >/dev/null 2>&1; then
      ok "relatório executivo gerado como $WEBUSER (o botão do painel funciona)"
      # avisos dessa execução: os esperados (o www-data não lê o .env nem grava o log) viram OK
      while read -r l; do
        case "$l" in
          *"não consegui ler"*".env"*) ok "$WEBUSER não lê o .env — esperado: as senhas ficam só com o dono e o executivo não usa credencial" ;;
          *"sem log em arquivo"*) ok "$WEBUSER não grava o log em arquivo — esperado: o executivo do botão registra só no console (opcional: sudo setfacl -m u:$WEBUSER:rwx $tdir/logs)" ;;
          *) warn "executivo como $WEBUSER: ${l#AVISO: }" ;;
        esac
      done < <(grep -h '^AVISO' "$tmp/log" 2>/dev/null | sort -u)
    else
      err "o executivo não foi gerado como $WEBUSER: $(grep -v '^\s*$' "$tmp/log" 2>/dev/null | tail -1)"
    fi
    rm -rf "$tmp"
  elif [ "$missing" -eq 0 ]; then
    ok "noc-toolkit encontrado: $tbin (rode como root para testar a geração como $WEBUSER)"
  fi
fi

[ "$errors" -eq 0 ] && echo "Painel: nenhum erro." || echo "Painel: $errors erro(s) — veja acima."
[ "$errors" -eq 0 ]
