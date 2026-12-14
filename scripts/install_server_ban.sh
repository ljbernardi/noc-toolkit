#!/usr/bin/env bash
# Liga o bloqueio "de servidor" do firewall do painel: IPs que chegam ao bloqueio longo (padrão 1 dia) também são
# barrados no firewall do sistema, antes do nginx.
#
#   sudo scripts/install_server_ban.sh nftables          # timer que sincroniza a tabela "inet noc_toolkit"
#   sudo scripts/install_server_ban.sh fail2ban          # jail que lê logs/web-firewall.log
#   sudo scripts/install_server_ban.sh geo               # timer semanal: redes dos países e país de cada IP
#   sudo scripts/install_server_ban.sh remove            # desliga tudo (tabela, jail e timer dos países)
#   sudo scripts/install_server_ban.sh --dry-run nftables
#
# Depois, no config/settings.yaml, o mesmo método (vale sem reiniciar):
#   web:
#     firewall:
#       server_ban: {method: nftables}       # ou fail2ban
# nftables: /usr/local/sbin/noc-toolkit-nft-sync (cópia root:root do scripts/nft_sync.py — o root nunca executa
# código da pasta da instalação, que pertence ao usuário do serviço) + noc-toolkit-nft-sync.service/.timer (1 min).
# fail2ban: /etc/fail2ban/filter.d/noc-toolkit.conf + /etc/fail2ban/jail.d/noc-toolkit.local (bantime = min_block).
# geo: noc-toolkit-geo-update.service/.timer (segunda 4h, como o usuário do painel): web-firewall geo-update.
# Opções: --dir PASTA, --user USUARIO (dono do log), --ports 80,443, --bantime 1d, --dry-run, -h.
set -uo pipefail

DIR=""
SVC_USER=""
PORTS="80,443"
BANTIME="1d"
DRY=0
METHOD=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR=$2; shift 2 ;;
    --user) SVC_USER=$2; shift 2 ;;
    --ports) PORTS=$2; shift 2 ;;
    --bantime) BANTIME=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    nftables|fail2ban|geo|remove) METHOD=$1; shift ;;
    *) echo "opção desconhecida: $1 (use nftables, fail2ban ou remove)" >&2; exit 2 ;;
  esac
done
[ -n "$METHOD" ] || { echo "Diga o método: nftables, fail2ban, geo ou remove (-h para ajuda)" >&2; exit 2; }
[ -n "$DIR" ] || DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DIR=${DIR%/}
[[ "$PORTS" =~ ^[0-9]+(,[0-9]+)*$ ]] || { echo "--ports inválido: $PORTS" >&2; exit 2; }
[[ "$BANTIME" =~ ^[0-9]+[smhdw]?$ ]] || { echo "--bantime inválido: $BANTIME (ex.: 1d)" >&2; exit 2; }
if [ "$DRY" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
  echo "Rode como root: sudo $0 $METHOD   (ou --dry-run para só ver)" >&2
  exit 2
fi
[ -f "$DIR/scripts/nft_sync.py" ] || { echo "ERRO: $DIR não parece a instalação do noc-toolkit — use --dir" >&2; exit 2; }
[ -n "$SVC_USER" ] || SVC_USER=$(stat -c %U "$DIR")
SYSTEMD_DIR=${SYSTEMD_DIR:-/etc/systemd/system}
SBIN=${SBIN:-/usr/local/sbin}
F2B_DIR=${F2B_DIR:-/etc/fail2ban}
STATE="$DIR/state/web_firewall.json"
BANLOG="$DIR/logs/web-firewall.log"

step() { printf '\n== %s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
run() { printf '  + %s\n' "$*"; [ "$DRY" -eq 1 ] || "$@"; }
write() {   # write DESTINO MODO  (conteúdo pela entrada padrão)
  printf '  + gravar %s (%s)\n' "$1" "$2"
  if [ "$DRY" -eq 1 ]; then cat >/dev/null; else install -d "$(dirname "$1")"; cat > "$1"; chmod "$2" "$1"; chown root:root "$1" 2>/dev/null || true; fi
}
has_systemctl() { command -v systemctl >/dev/null 2>&1; }

echo "Bloqueio no servidor ($METHOD) — instalação: $DIR$([ "$DRY" -eq 1 ] && echo ' · SIMULAÇÃO (--dry-run)')"

if [ "$METHOD" = "nftables" ] || [ "$METHOD" = "remove" ]; then
  step "nftables"
  if [ "$METHOD" = "remove" ]; then
    if has_systemctl; then run systemctl disable --now noc-toolkit-nft-sync.timer; fi
    [ -x "$SBIN/noc-toolkit-nft-sync" ] && run "$SBIN/noc-toolkit-nft-sync" --remove
    run rm -f "$SYSTEMD_DIR/noc-toolkit-nft-sync.service" "$SYSTEMD_DIR/noc-toolkit-nft-sync.timer" "$SBIN/noc-toolkit-nft-sync"
  else
    command -v nft >/dev/null 2>&1 || info "AVISO: nft não encontrado (apt install nftables)"
    write "$SBIN/noc-toolkit-nft-sync" 755 < "$DIR/scripts/nft_sync.py"
    sed -e "s#^ExecStart=.*#ExecStart=$SBIN/noc-toolkit-nft-sync --state $STATE --ports $PORTS#" \
      "$DIR/web/noc-toolkit-nft-sync.service.example" | write "$SYSTEMD_DIR/noc-toolkit-nft-sync.service" 644
    write "$SYSTEMD_DIR/noc-toolkit-nft-sync.timer" 644 < "$DIR/web/noc-toolkit-nft-sync.timer.example"
    if has_systemctl; then
      run systemctl daemon-reload
      run systemctl enable --now noc-toolkit-nft-sync.timer
      run systemctl start noc-toolkit-nft-sync.service
    else
      info "systemctl não encontrado — rode $SBIN/noc-toolkit-nft-sync --state $STATE a cada minuto (cron do root)"
    fi
    info "conferir: sudo nft list table inet noc_toolkit"
  fi
fi

if [ "$METHOD" = "fail2ban" ] || [ "$METHOD" = "remove" ]; then
  step "fail2ban"
  if [ "$METHOD" = "remove" ]; then
    run rm -f "$F2B_DIR/jail.d/noc-toolkit.local" "$F2B_DIR/filter.d/noc-toolkit.conf"
    command -v fail2ban-client >/dev/null 2>&1 && run fail2ban-client reload
  else
    command -v fail2ban-client >/dev/null 2>&1 || info "AVISO: fail2ban não encontrado (apt install fail2ban)"
    if [ ! -f "$BANLOG" ]; then
      printf '  + criar %s (dono %s, 640)\n' "$BANLOG" "$SVC_USER"
      [ "$DRY" -eq 1 ] || { install -d -o "$SVC_USER" -m 750 "$DIR/logs"; install -o "$SVC_USER" -m 640 /dev/null "$BANLOG"; }
    fi
    write "$F2B_DIR/filter.d/noc-toolkit.conf" 644 < "$DIR/web/fail2ban/noc-toolkit-filter.conf"
    sed -e "s#^logpath .*#logpath   = $BANLOG#" -e "s#^bantime .*#bantime   = $BANTIME#" \
        -e "s#^port .*#port      = $PORTS#" "$DIR/web/fail2ban/noc-toolkit-jail.conf" \
      | write "$F2B_DIR/jail.d/noc-toolkit.local" 644
    command -v fail2ban-client >/dev/null 2>&1 && run fail2ban-client reload
    info "conferir: sudo fail2ban-client status noc-toolkit"
  fi
fi

if [ "$METHOD" = "geo" ] || [ "$METHOD" = "remove" ]; then
  step "Timer semanal dos países"
  if [ "$METHOD" = "remove" ]; then
    if has_systemctl; then run systemctl disable --now noc-toolkit-geo-update.timer; fi
    run rm -f "$SYSTEMD_DIR/noc-toolkit-geo-update.service" "$SYSTEMD_DIR/noc-toolkit-geo-update.timer"
  else
    if [ "$SVC_USER" = "root" ] && [ "$DRY" -eq 0 ]; then
      echo "ERRO: a instalação pertence ao root — o timer roda como o usuário do painel; use --user" >&2
      exit 2
    fi
    SVC_GROUP=$(id -gn "$SVC_USER" 2>/dev/null || echo "$SVC_USER")
    sed -e "s#^User=.*#User=$SVC_USER#" -e "s#^Group=.*#Group=$SVC_GROUP#" \
        -e "s#^WorkingDirectory=.*#WorkingDirectory=$DIR#" \
        -e "s#^ExecStart=.*#ExecStart=$DIR/.venv/bin/noc-toolkit web-firewall geo-update#" \
        "$DIR/web/noc-toolkit-geo-update.service.example" | write "$SYSTEMD_DIR/noc-toolkit-geo-update.service" 644
    write "$SYSTEMD_DIR/noc-toolkit-geo-update.timer" 644 < "$DIR/web/noc-toolkit-geo-update.timer.example"
    if has_systemctl; then
      run systemctl daemon-reload
      run systemctl enable --now noc-toolkit-geo-update.timer
      run systemctl start noc-toolkit-geo-update.service
    else
      info "systemctl não encontrado — cron do $SVC_USER: 0 4 * * 1 cd $DIR && .venv/bin/noc-toolkit web-firewall geo-update"
    fi
    info "conferir: systemctl list-timers noc-toolkit-geo-update.timer; journalctl -u noc-toolkit-geo-update"
  fi
fi

# ------------------------------------------------------------------ configuração: confere o que já está valendo
# Lê o config/settings.yaml pelo próprio toolkit, como o usuário do serviço (o root não executa código da instalação).
current() {
  [ "$DRY" -eq 0 ] && [ -x "$DIR/.venv/bin/noc-toolkit" ] || return 1
  local cmd=(env -C "$DIR" "$DIR/.venv/bin/noc-toolkit" web-firewall list)
  if [ "$SVC_USER" != "root" ] && command -v runuser >/dev/null 2>&1; then
    runuser -u "$SVC_USER" -- "${cmd[@]}" 2>&1
  else
    "${cmd[@]}" 2>&1
  fi
}
snippet() {   # trecho para colar no config/settings.yaml — na COLUNA 0, sem espaço antes de "web:"
  printf '\n----- cole no config/settings.yaml (coluna 0; se já existir "web:", ponha só o "firewall:" dentro dele) -----\n'
  printf '%s\n' "$@"
  printf -- '-----\n'
}

if [ "$METHOD" != "remove" ]; then
  step "Configuração (config/settings.yaml, vale sem reiniciar)"
  out=$(current) || out=""
  [ -n "$out" ] && printf '%s\n' "$out" | grep -E '^(AVISO|Bloqueio no servidor|Bloqueio por país|Atualização automática)' | sed 's/^/  /'
  if [ "$METHOD" = "geo" ]; then
    if printf '%s' "$out" | grep -q '^Bloqueio por país: só '; then
      info "OK: bloqueio por país já configurado. O país de cada IP aparece de qualquer forma."
    else
      info "Bloqueio por país desligado (opcional — o país de cada IP aparece mesmo assim). Para ligar:"
      snippet "web:" "  firewall:" "    geo:" "      allow_countries: [BR]"
    fi
  elif printf '%s' "$out" | grep -q "^Bloqueio no servidor: $METHOD"; then
    info "OK: o config/settings.yaml já está com server_ban.method: $METHOD — nada a fazer."
  else
    [ -n "$out" ] && info "O config/settings.yaml ainda NÃO está com server_ban.method: $METHOD (veja acima)."
    snippet "web:" "  firewall:" "    server_ban:" "      method: $METHOD" "      min_block: $BANTIME"
    info "conferir depois: cd $DIR && .venv/bin/noc-toolkit web-firewall list"
  fi
else
  step "Falta"
  info "no config/settings.yaml: web.firewall.server_ban.method: none"
fi
