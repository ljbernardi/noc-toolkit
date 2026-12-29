#!/usr/bin/env bash
# Instala o painel web com login (noc-toolkit web) num comando: serviço systemd, site do nginx e primeiro admin.
#
#   sudo scripts/install_web.sh -n 172.16.1.11              # server_name do site (IP ou nome)
#   sudo scripts/install_web.sh -n noc.exemplo --port 8090  # outra porta interna
#   sudo scripts/install_web.sh --dry-run -n 172.16.1.11    # só mostra o que faria
#
# Passos (cada um é pulado quando já está certo):
#   1. dependências do painel no .venv (Flask, waitress, segno) — instala como o dono, perguntando antes;
#   2. /etc/systemd/system/noc-toolkit-web.service gerado do web/noc-toolkit-web.service.example com o usuário
#      dono da instalação (nunca root), o grupo dele, a pasta e a porta; daemon-reload, enable --now (ou restart);
#   3. primeiro administrador (pergunta a senha) quando ainda não há usuários;
#   4. site do nginx gerado do web/nginx-web.conf.example (server_name e porta), ativado; pergunta antes de
#      desativar o painel PHP antigo e o site "default"; "nginx -t" e reload (desfaz se falhar);
#   5. log de auditoria só-acréscimo: logs/web-audit.log com "chattr +a" (nem o dono do arquivo consegue apagar
#      ou reescrever; só o root, tirando o atributo);
#   6. confere se o painel responde e mostra o endereço.
# 2FA (aplicativo autenticador) vem desativado: o painel recomenda ativar; o admin liga por usuário em Usuários.
# Opções: --dir PASTA, --user USUARIO (dono do serviço; padrão: dono da pasta), -n/--server-name NOME,
# --port 8088, --admin NOME (padrão admin), -y/--yes, --force (recria serviço e site), --dry-run,
# --tls-cert ARQUIVO --tls-key ARQUIVO (site com HTTPS: 80 redireciona para 443; recomendado),
# --allow-http (com --tls-cert/--tls-key: atende HTTP e HTTPS, sem redirecionar e sem HSTS).
set -uo pipefail

DIR=""
SVC_USER=""
SERVER_NAME=""
PORT=8088
TLS_CERT=""
TLS_KEY=""
ALLOW_HTTP=0
ADMIN=admin
YES=0
FORCE=0
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=$2; shift 2 ;;
    --user) SVC_USER=$2; shift 2 ;;
    -n|--server-name) SERVER_NAME=$2; shift 2 ;;
    --port) PORT=$2; shift 2 ;;
    --admin) ADMIN=$2; shift 2 ;;
    --tls-cert) TLS_CERT=$2; shift 2 ;;
    --tls-key) TLS_KEY=$2; shift 2 ;;
    --allow-http) ALLOW_HTTP=1; shift ;;
    -y|--yes) YES=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
[ -n "$DIR" ] || DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DIR=${DIR%/}
SYSTEMD_DIR=${SYSTEMD_DIR:-/etc/systemd/system}
NGINX_AVAIL=${NGINX_AVAIL:-/etc/nginx/sites-available}
NGINX_SITES=${NGINX_SITES:-/etc/nginx/sites-enabled}
UNIT=noc-toolkit-web.service
SITE=noc-toolkit-web

case "$PORT" in ''|*[!0-9]*) echo "--port inválida: $PORT" >&2; exit 2 ;; esac
if [ -n "$TLS_CERT$TLS_KEY" ]; then
  if [ -z "$TLS_CERT" ] || [ -z "$TLS_KEY" ]; then echo "use --tls-cert e --tls-key juntos" >&2; exit 2; fi
  for f in "$TLS_CERT" "$TLS_KEY"; do
    case "$f" in /*) ;; *) echo "caminho do certificado/chave precisa ser absoluto: $f" >&2; exit 2 ;; esac
    case "$f" in *[!A-Za-z0-9_./-]*) echo "caminho com caractere não aceito: $f" >&2; exit 2 ;; esac
    [ "$DRY" -eq 1 ] || [ -f "$f" ] || { echo "não encontrado: $f" >&2; exit 2; }
  done
fi
if [ "$ALLOW_HTTP" -eq 1 ] && [ -z "$TLS_CERT" ]; then
  echo "--allow-http vale junto com --tls-cert e --tls-key (sem certificado o site já é só HTTP)" >&2; exit 2
fi
if ! [[ "$ADMIN" =~ ^[a-z0-9][a-z0-9_.-]{1,31}$ ]]; then echo "--admin inválido: $ADMIN" >&2; exit 2; fi
if [ "$DRY" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
  echo "Rode como root: sudo $0 $*   (ou --dry-run para só ver o que seria feito)" >&2
  exit 2
fi
if [ ! -f "$DIR/web/noc-toolkit-web.service.example" ] || [ ! -f "$DIR/web/nginx-web.conf.example" ]; then
  echo "ERRO: $DIR não parece a instalação do noc-toolkit (faltam os exemplos em web/) — use --dir" >&2
  exit 2
fi
[ -n "$SVC_USER" ] || SVC_USER=$(stat -c %U "$DIR")
if [ "$SVC_USER" = "root" ] && [ "$DRY" -eq 0 ]; then
  echo "ERRO: a instalação pertence ao root — o painel não roda como root. Indique o usuário com --user" >&2
  exit 2
fi
SVC_GROUP=$(id -gn "$SVC_USER" 2>/dev/null || echo "$SVC_USER")
TK="$DIR/.venv/bin/noc-toolkit"
PY="$DIR/.venv/bin/python"

step() { printf '\n== %s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
run() { printf '  + %s\n' "$*"; [ "$DRY" -eq 1 ] || "$@"; }
ask() {
  [ "$YES" -eq 1 ] && return 0
  if [ ! -t 0 ]; then info "(sem terminal para perguntar: pulei — use -y)"; return 1; fi
  local r
  read -r -p "  $* [s/N] " r
  case "$r" in s|S|sim|Sim|y|Y) return 0 ;; *) return 1 ;; esac
}
as_owner() { if [ "$(id -u)" -eq 0 ]; then runuser -u "$SVC_USER" -- env -C "$DIR" "$@"; else env -C "$DIR" "$@"; fi; }

echo "Painel web com login — instalação: $DIR · serviço como: $SVC_USER:$SVC_GROUP · porta interna: $PORT$([ "$DRY" -eq 1 ] && echo ' · SIMULAÇÃO (--dry-run)')"

# ------------------------------------------------------------------ 1. dependências
step "1. Dependências do painel (.venv)"
if [ ! -x "$TK" ]; then
  info "ERRO: $TK não existe — instale o toolkit no .venv primeiro (README, seção 2)"
  exit 1
elif as_owner "$PY" -c "import flask, waitress, segno" 2>/dev/null; then
  info "OK: Flask, waitress e segno instalados"
elif ask "Instalar as dependências do painel no .venv (conferidas por hash: scripts/install_deps.sh) como $SVC_USER?"; then
  run as_owner bash "$DIR/scripts/install_deps.sh" --pip "$DIR/.venv/bin/pip" --lock-dir "$DIR" -e "$DIR"
else
  info "pulado — depois: cd $DIR && bash scripts/install_deps.sh -e ."
fi

# ------------------------------------------------------------------ 2. serviço systemd
step "2. Serviço systemd ($UNIT)"
unit_text() {
  sed -e "s#^User=.*#User=$SVC_USER#" -e "s#^Group=.*#Group=$SVC_GROUP#" \
      -e "s#^WorkingDirectory=.*#WorkingDirectory=$DIR#" \
      -e "s#^ExecStart=.*#ExecStart=$TK web --host 127.0.0.1 --port $PORT#" \
      "$DIR/web/noc-toolkit-web.service.example"
}
target="$SYSTEMD_DIR/$UNIT"
changed=0
if [ -f "$target" ] && [ "$(unit_text)" = "$(cat "$target")" ]; then
  info "OK: $target já está assim"
elif [ -f "$target" ] && [ "$FORCE" -eq 0 ]; then
  info "pulado: $target já existe com outro conteúdo (veja: systemctl cat noc-toolkit-web) — use --force para recriar"
else
  printf '  + gerar %s (User=%s, WorkingDirectory=%s, porta %s)\n' "$target" "$SVC_USER" "$DIR" "$PORT"
  [ "$DRY" -eq 1 ] || { unit_text > "$target"; chmod 644 "$target"; }
  changed=1
fi
if command -v systemctl >/dev/null 2>&1; then
  [ "$changed" -eq 1 ] && run systemctl daemon-reload
  if systemctl is-active --quiet "$UNIT" 2>/dev/null; then
    run systemctl restart "$UNIT"           # pega o código novo depois de um git pull
  else
    run systemctl enable --now "$UNIT"
  fi
else
  info "systemctl não encontrado — inicie com: $TK web --port $PORT (na pasta $DIR, como $SVC_USER)"
fi

# ------------------------------------------------------------------ 3. primeiro administrador
step "3. Primeiro administrador"
if as_owner "$TK" web-user list 2>/dev/null | grep -q "Nenhum usuário"; then
  if [ "$DRY" -eq 1 ]; then
    info "+ $TK web-user add $ADMIN --role admin   (pergunta a senha)"
  elif [ -t 0 ]; then
    info "crie a senha do usuário $ADMIN (mínimo 10 caracteres, sem conter o nome):"
    as_owner "$TK" web-user add "$ADMIN" --role admin || info "não criado — depois: $TK web-user add $ADMIN --role admin"
  else
    info "sem terminal para pedir a senha — depois, como $SVC_USER: $TK web-user add $ADMIN --role admin"
  fi
else
  info "OK: já há usuários — $(as_owner "$TK" web-user list 2>/dev/null | wc -l) cadastrado(s)"
fi

# ------------------------------------------------------------------ 4. nginx
step "4. Site do nginx ($SITE)"
[ -n "$SERVER_NAME" ] || SERVER_NAME=$(hostname -I 2>/dev/null | awk '{print $1}')
[ -n "$SERVER_NAME" ] || SERVER_NAME=$(hostname -f 2>/dev/null || hostname)
site_text() {
  if [ -n "$TLS_CERT" ]; then
    local model=nginx-web-https.conf.example
    [ "$ALLOW_HTTP" -eq 0 ] || model=nginx-web-dual.conf.example
    sed -e "s#server_name noc-painel.local;#server_name $SERVER_NAME;#g" \
        -e "s#ssl_certificate     /etc/ssl/certs/noc-toolkit.crt;#ssl_certificate     $TLS_CERT;#" \
        -e "s#ssl_certificate_key /etc/ssl/private/noc-toolkit.key;#ssl_certificate_key $TLS_KEY;#" \
        -e "s#proxy_pass http://127.0.0.1:[0-9]*;#proxy_pass http://127.0.0.1:$PORT;#" "$DIR/web/$model"
  else
    sed -e "s#server_name noc-painel.local;#server_name $SERVER_NAME;#" \
        -e "s#proxy_pass http://127.0.0.1:[0-9]*;#proxy_pass http://127.0.0.1:$PORT;#" "$DIR/web/nginx-web.conf.example"
  fi
}
starget="$NGINX_AVAIL/$SITE"
[ -n "$TLS_CERT" ] || info "AVISO: site sem HTTPS — senha, código 2FA e cookie da sessão vão em texto claro na rede. Recomendado: --tls-cert ARQ --tls-key ARQ (veja web/nginx-web-https.conf.example)"
[ "$ALLOW_HTTP" -eq 0 ] || info "AVISO: --allow-http — quem entrar por http:// envia senha, código 2FA e cookie em texto claro na rede"
if [ ! -d "$NGINX_AVAIL" ]; then
  info "pulado: $NGINX_AVAIL não existe — instale o nginx (sudo apt install nginx) e rode de novo"
else
  if [ -f "$starget" ] && [ "$(site_text)" = "$(cat "$starget")" ]; then
    info "OK: $starget já está assim"
  elif [ -f "$starget" ] && [ "$FORCE" -eq 0 ]; then
    info "pulado: $starget já existe com outro conteúdo — use --force para recriar"
  else
    printf '  + gerar %s (server_name %s → 127.0.0.1:%s)\n' "$starget" "$SERVER_NAME" "$PORT"
    [ "$DRY" -eq 1 ] || site_text > "$starget"
  fi
  [ -e "$NGINX_SITES/$SITE" ] || run ln -s "$starget" "$NGINX_SITES/$SITE"
  # painel PHP antigo (root <instalação>/web) e o site default também escutam na porta 80
  for s in "$NGINX_SITES"/*; do
    if [ -L "$s" ] && [ ! -e "$s" ]; then       # link quebrado: o nginx inteiro não sobe
      info "link quebrado: $s → $(readlink "$s") (o arquivo não existe; o nginx não sobe com ele)"
      ask "Remover o link quebrado?" && run rm -f "$s"
      continue
    fi
    [ -e "$s" ] || continue
    [ "$(basename "$s")" = "$SITE" ] && continue
    if grep -qsE "^\s*root\s+$DIR/web\s*;" "$s"; then
      info "o painel PHP antigo ($s) também responde na porta 80"
      ask "Desativar o painel PHP antigo (remove só o link em $NGINX_SITES)?" && run rm -f "$s"
    elif [ "$(basename "$s")" = "default" ]; then
      info "o site 'default' do nginx responde a quem acessa por um nome/IP diferente de $SERVER_NAME"
      ask "Desativar o site 'default' (remove só o link)?" && run rm -f "$s"
    fi
  done
  if [ "$DRY" -eq 1 ]; then
    info "+ nginx -t && systemctl reload-or-restart nginx"
  elif nginx_out=$(nginx -t 2>&1); then
    run systemctl reload-or-restart nginx       # inicia se estiver parado
  else
    printf '%s\n' "$nginx_out" | sed 's/^/  /'
    info "ERRO: nginx -t falhou — o site $SITE foi desativado; veja: sudo nginx -t"
    rm -f "$NGINX_SITES/$SITE"
  fi
fi

# ------------------------------------------------------------------ 5. log de auditoria só-acréscimo
step "5. Log de auditoria (só acréscimo)"
alog="$DIR/logs/web-audit.log"
if [ ! -f "$alog" ]; then
  [ -d "$DIR/logs" ] || run install -d -o "$SVC_USER" -g "$SVC_GROUP" -m 750 "$DIR/logs"
  run install -o "$SVC_USER" -g "$SVC_GROUP" -m 600 /dev/null "$alog"
fi
if ! command -v chattr >/dev/null 2>&1; then
  info "chattr não encontrado (pacote e2fsprogs) — sem a proteção extra do arquivo"
elif lsattr -d "$alog" 2>/dev/null | awk '{print $1}' | grep -q a; then
  info "OK: $alog já é só-acréscimo (chattr +a)"
else
  printf '  + chattr +a %s\n' "$alog"
  if [ "$DRY" -eq 0 ] && ! chattr +a "$alog" 2>/dev/null; then
    info "AVISO: o sistema de arquivos não aceita 'chattr +a' — o painel continua sem apagar o log, mas sem a proteção do sistema"
  fi
fi

# ------------------------------------------------------------------ 6. conferência
step "6. Conferência"
if [ "$DRY" -eq 1 ]; then
  info "+ aguardar http://127.0.0.1:$PORT/health"
else
  okh=0
  for _ in $(seq 1 "${HEALTH_TRIES:-15}"); do
    if "$PY" -c "import sys,urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/health', timeout=2)" 2>/dev/null; then
      okh=1; break
    fi
    sleep 1
  done
  if [ "$okh" -eq 1 ]; then
    info "OK: o painel responde em 127.0.0.1:$PORT"
    scheme=http; [ -z "$TLS_CERT" ] || scheme=https
    also=""; [ "$ALLOW_HTTP" -eq 0 ] || also=" (ou http://${SERVER_NAME%% *}/)"
    info "acesse: $scheme://${SERVER_NAME%% *}/$also  — recomendado: ative o 2FA em Minha conta (aplicativo autenticador)"
    info "recomendado: restrinja o acesso (allow/deny ou HTTPS) em $starget"
  else
    info "AVISO: o painel não respondeu em 127.0.0.1:$PORT — veja: journalctl -u $UNIT -n 50"
  fi
fi
