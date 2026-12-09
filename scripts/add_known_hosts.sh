#!/usr/bin/env bash
# Adiciona ao known_hosts do SSH as host keys dos equipamentos listados num arquivo (padrão: inventory/to_ssh.txt).
#
#   scripts/add_known_hosts.sh                         # inventory/to_ssh.txt → ~/.ssh/known_hosts
#   scripts/add_known_hosts.sh -f inventory/outros.txt -k ~/.ssh/known_hosts_noc
#   scripts/add_known_hosts.sh -n                      # só mostra o que faria
#
# Formato do arquivo (uma linha por equipamento; "#" comenta; separador espaço, tab, ";" "," ou "|"):
#   10.255.0.1                 IP ou nome, porta 22
#   10.255.0.11:2222           porta diferente  (IPv6: [2001:db8::1]:2222)
#   10.255.0.11 2222           idem, porta na 2ª coluna
#   BORDA-HW-01 10.255.0.1 huawei_ne borda Matriz 22    mesmo formato do inventory-import (porta na 6ª coluna)
#
# Para cada equipamento:
#   1. já está no known_hosts (inclusive com hash)? → pula;
#   2. ssh-keyscan (algoritmos atuais);
#   3. se não respondeu: tenta pelo ssh com os algoritmos SHA-1 habilitados só para essa conexão
#      (equipamentos antigos — o ssh-keyscan novo não fala com eles). Não faz login: sem senha e sem chave,
#      a conexão termina na autenticação, depois de gravar a host key.
# Mostra a fingerprint de cada chave gravada: confira com a do equipamento (Huawei `display ssh server-info`,
# Juniper `show system ssh host-key`, Cisco `show ip ssh`). Não altera nada nos equipamentos.
set -uo pipefail

FILE="inventory/to_ssh.txt"
KH="$HOME/.ssh/known_hosts"
TIMEOUT=5
DRY=false
LEGACY=true
SSH_USER="${NOC_KEYSCAN_USER:-noc-keyscan}"

usage() { sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while getopts "f:k:T:nLh" o; do
  case "$o" in
    f) FILE=$OPTARG ;;
    k) KH=$OPTARG ;;
    T) TIMEOUT=$OPTARG ;;
    n) DRY=true ;;
    L) LEGACY=false ;;          # não tenta o modo SHA-1
    h) usage 0 ;;
    *) usage 2 ;;
  esac
done

die() { echo "ERRO: $*" >&2; exit 2; }
[ -f "$FILE" ] || die "arquivo não encontrado: $FILE"
command -v ssh-keyscan >/dev/null || die "ssh-keyscan não encontrado (pacote openssh-client)"
command -v ssh-keygen >/dev/null || die "ssh-keygen não encontrado (pacote openssh-client)"
[[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die "-T precisa ser um número de segundos"

if ! $DRY; then
  mkdir -p "$(dirname "$KH")" && chmod 700 "$(dirname "$KH")" 2>/dev/null
  [ -f "$KH" ] || { touch "$KH" && chmod 600 "$KH"; } || die "não consegui criar $KH"
fi

# algoritmos SHA-1 que este OpenSSH ainda conhece (os removidos dariam erro de opção inválida)
legacy_opts() {
  local kex hk
  kex=$(ssh -Q kex 2>/dev/null | grep -E '^diffie-hellman-group(1|14|-exchange)-sha1$' | paste -sd, -)
  hk=$(ssh -Q key 2>/dev/null | grep -Ex 'ssh-rsa|ssh-dss' | paste -sd, -)
  LEGACY_ARGS=()
  [ -n "$kex" ] && LEGACY_ARGS+=(-o "KexAlgorithms=+$kex")
  [ -n "$hk" ] && LEGACY_ARGS+=(-o "HostKeyAlgorithms=+$hk")
}
if $LEGACY; then
  if command -v ssh >/dev/null; then legacy_opts; else LEGACY=false; fi
fi

# "host porta" por linha, a partir dos formatos aceitos
parse() {
  awk '
    { sub(/\r$/, ""); sub(/#.*/, "") }
    NF == 0 { next }
    {
      line = $0; gsub(/[;,|\t]/, " ", line); n = split(line, f, / +/)
      k = 0; for (i = 1; i <= n; i++) if (f[i] != "") t[++k] = f[i]
      host = ""; port = 22
      if (k == 1) {
        host = t[1]
        if (host ~ /^\[.*\]:[0-9]+$/) { port = host; sub(/^.*\]:/, "", port); sub(/^\[/, "", host); sub(/\]:[0-9]+$/, "", host) }
        else if (host ~ /^[^:]+:[0-9]+$/) { port = host; sub(/^.*:/, "", port); sub(/:[0-9]+$/, "", host) }
      } else if (k == 2 && t[2] ~ /^[0-9]+$/) {
        host = t[1]; port = t[2]
      } else {
        host = t[2]                                    # nome ip plataforma grupo site porta
        for (i = 1; i <= k; i++) if (t[i] ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/ || t[i] ~ /^[0-9a-fA-F]*:[0-9a-fA-F:]+$/) { host = t[i]; break }
        if (k >= 6 && t[6] ~ /^[0-9]+$/) port = t[6]
      }
      gsub(/^"|"$/, "", host)
      if (host != "" && !seen[host " " port]++) print host, port
      delete t
    }' "$1"
}

key_name() { if [ "$2" = 22 ]; then echo "$1"; else echo "[$1]:$2"; fi; }
fingerprints() { ssh-keygen -lf "$1" 2>/dev/null | awk '{print "        " $2 "  " $NF}'; }

added=(); legacy=(); known=(); failed=()
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

total=$(parse "$FILE" | wc -l)
[ "$total" -gt 0 ] || die "nenhum equipamento em $FILE"
echo "Arquivo: $FILE ($total equipamentos) → known_hosts: $KH$($DRY && echo ' [simulação]')"

i=0
while read -r host port; do
  i=$((i + 1))
  name=$(key_name "$host" "$port")
  tag=$(printf '[%3d/%d] %-28s' "$i" "$total" "$name")
  if [ -s "$KH" ] && ssh-keygen -F "$name" -f "$KH" >/dev/null 2>&1; then
    echo "$tag já conhecido"; known+=("$name"); continue
  fi
  if $DRY; then echo "$tag seria adicionado"; added+=("$name"); continue; fi

  out="$TMP/keys"; rm -f "$TMP/err"
  ssh-keyscan -T "$TIMEOUT" -p "$port" -t rsa,ecdsa,ed25519 "$host" 2>/dev/null | grep -v '^#' > "$out"
  if [ -s "$out" ]; then
    cat "$out" >> "$KH"
    echo "$tag adicionado"; fingerprints "$out"; added+=("$name"); continue
  fi

  if $LEGACY; then
    # grava a host key ao negociar (accept-new) e para na autenticação: sem senha, sem chave, sem agente
    ssh -n -p "$port" "${LEGACY_ARGS[@]}" \
        -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KH" -o GlobalKnownHostsFile=/dev/null \
        -o BatchMode=yes -o ConnectTimeout="$TIMEOUT" -o PubkeyAuthentication=no -o PasswordAuthentication=no \
        -o KbdInteractiveAuthentication=no -o GSSAPIAuthentication=no -o IdentitiesOnly=yes -o IdentityAgent=none \
        -o LogLevel=ERROR "$SSH_USER@$host" exit </dev/null >/dev/null 2>"$TMP/err"
    if ssh-keygen -F "$name" -f "$KH" >/dev/null 2>&1; then
      ssh-keygen -F "$name" -f "$KH" 2>/dev/null | grep -v '^#' > "$out"
      echo "$tag adicionado (só aceita SSH com SHA-1 — planeje atualizar o SSH)"; fingerprints "$out"
      legacy+=("$name"); continue
    fi
  fi
  why=$(grep -m1 -v '^$' "$TMP/err" 2>/dev/null | cut -c1-100)
  echo "$tag FALHOU${why:+ — $why}"; failed+=("$name")
done < <(parse "$FILE")

echo
if $DRY; then
  echo "Resumo (simulação): ${#added[@]} seriam adicionados, ${#known[@]} já conhecidos"
else
  echo "Resumo: ${#added[@]} adicionados, ${#legacy[@]} só com SHA-1, ${#known[@]} já conhecidos, ${#failed[@]} falhas"
fi
[ ${#legacy[@]} -gt 0 ] && echo "  Só SHA-1 (atualizar o SSH): ${legacy[*]}"
[ ${#failed[@]} -gt 0 ] && echo "  Falhas (sem resposta SSH no tempo de ${TIMEOUT}s ou porta errada): ${failed[*]}"
$DRY || echo "Confira as fingerprints acima com as dos equipamentos. Depois: noc-toolkit check-config"
[ ${#failed[@]} -eq 0 ]
