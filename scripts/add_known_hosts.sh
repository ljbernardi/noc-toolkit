#!/usr/bin/env bash
# Adiciona ao known_hosts do SSH as host keys dos equipamentos listados num arquivo (padrão: inventory/to_ssh.txt).
#
#   scripts/add_known_hosts.sh -i                      # gera a lista do inventory/devices.yaml (só os que faltam)
#   scripts/add_known_hosts.sh -i -t regiao-sul        # idem, só os marcados com regiao-sul (repita -t, -c)
#   scripts/add_known_hosts.sh                         # inventory/to_ssh.txt → ~/.ssh/known_hosts
#   scripts/add_known_hosts.sh -r inventory/fingerprints.txt   # só grava chaves que batem com a referência
#   scripts/add_known_hosts.sh -j 30 -T 3              # 30 equipamentos em paralelo, 3 s de timeout
#   scripts/add_known_hosts.sh -n                      # só mostra o que faria
#
# Opções: -f lista  -k known_hosts  -j paralelos (10)  -T timeout em s (5)  -r referência  -i  -a  -n  -L  -h
#   -i  antes de tudo, grava em -f (padrão inventory/to_ssh.txt) os equipamentos do inventário sem host key
#       (noc-toolkit check-config --write-missing; respeita NOC_TOOLKIT_SETTINGS/NOC_TOOLKIT_INVENTORY)
#   -t TAG / -c PERFIL  com -i: só os equipamentos com a tag / o perfil de credencial (repetível; mesmo -t/-c
#       dos módulos: mesma opção repetida = OU, -t com -c = E)
#   -r  arquivo de fingerprints de referência (exportadas dos equipamentos); só grava a chave que bate.
#       Diferente da referência = NÃO grava e avisa (possível troca de equipamento ou ataque).
#   -a  com -r: grava também os equipamentos sem referência (para conferir a olho, como sem o -r)
#   -L  não tenta o modo SHA-1
#
# Lista (uma linha por equipamento; "#" comenta; separador espaço, tab, ";" "," ou "|"):
#   10.255.0.1  |  10.255.0.11:2222  |  10.255.0.11 2222  |  [2001:db8::1]:2222
#   BORDA-HW-01 10.255.0.1 huawei_ne borda Matriz 22    (formato do inventory-import, porta na 6ª coluna)
#
# Referência (-r): o IP (ou [ip]:porta) e uma ou mais fingerprints/chaves, em qualquer ordem na linha:
#   10.255.0.1   SHA256:+ipQ7jeP2JjFvcQY9XZH6i61Pzzs+FrDF4H3g2WpVi0
#   10.255.0.11  MD5:3f:a2:...:9c      (ou só os 16 pares hex, com ou sem ":")
#   10.255.0.31  e4:1b:...:07          (32 pares = SHA-256 em hex)
#   10.30.0.1    ssh-rsa AAAAB3NzaC1yc2E...   (a chave pública no formato OpenSSH)
#
# Para cada equipamento: pula o que já está no known_hosts; tenta o ssh-keyscan; se não responder, conecta pelo ssh
# com os algoritmos SHA-1 habilitados só para essa conexão (equipamentos antigos) — grava a host key e para na
# autenticação, sem tentar senha nem chave. Não altera nada nos equipamentos.
set -uo pipefail

FILE="inventory/to_ssh.txt"
KH="$HOME/.ssh/known_hosts"
TIMEOUT=5
JOBS=10
REF=""
ACCEPT_NOREF=false
DRY=false
LEGACY=true
SSH_USER="${NOC_KEYSCAN_USER:-noc-keyscan}"
FROM_INV=false
INV_FILTERS=()
ROOT=$(cd "$(dirname "$0")/.." && pwd)

usage() { sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while getopts "f:k:T:j:r:t:c:ianLh" o; do
  case "$o" in
    f) FILE=$OPTARG ;;
    k) KH=$OPTARG ;;
    T) TIMEOUT=$OPTARG ;;
    j) JOBS=$OPTARG ;;
    r) REF=$OPTARG ;;
    a) ACCEPT_NOREF=true ;;
    i) FROM_INV=true ;;
    t) INV_FILTERS+=(-t "$OPTARG") ;;
    c) INV_FILTERS+=(-c "$OPTARG") ;;
    n) DRY=true ;;
    L) LEGACY=false ;;
    h) usage 0 ;;
    *) usage 2 ;;
  esac
done

die() { echo "ERRO: $*" >&2; exit 2; }
[ ${#INV_FILTERS[@]} -eq 0 ] || $FROM_INV || die "-t e -c filtram o inventário: use junto com -i"

if $FROM_INV; then
  # o noc-toolkit da instalação (venv ao lado do script) ou o do PATH
  NOC="$ROOT/.venv/bin/noc-toolkit"
  [ -x "$NOC" ] || NOC=$(command -v noc-toolkit) || die "-i precisa do noc-toolkit (ative o venv ou instale)"
  out=$("$NOC" check-config "${INV_FILTERS[@]}" --write-missing "$FILE" 2>&1)
  grep -q "sem host key gravados em" <<<"$out" || die "check-config não gerou a lista: $(tail -3 <<<"$out")"
  echo "Lista gerada do inventário: $(grep -o '[0-9]* equipamentos sem host key gravados em.*' <<<"$out" | sed 's/ — rode.*//')"
  if ! grep -qv '^#' "$FILE"; then
    echo "Nada a fazer: todos os equipamentos do inventário${INV_FILTERS[*]:+ (filtros: ${INV_FILTERS[*]})} já têm host key."
    exit 0
  fi
fi
[ -f "$FILE" ] || die "arquivo não encontrado: $FILE (gere do inventário com -i)"
command -v ssh-keyscan >/dev/null || die "ssh-keyscan não encontrado (pacote openssh-client)"
command -v ssh-keygen >/dev/null || die "ssh-keygen não encontrado (pacote openssh-client)"
[[ "$TIMEOUT" =~ ^[0-9]+$ ]] || die "-T precisa ser um número de segundos"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || die "-j precisa ser um número maior que zero"
[ -z "$REF" ] || [ -f "$REF" ] || die "referência não encontrada: $REF"
[ -z "$REF" ] || command -v python3 >/dev/null || die "-r precisa do python3"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

if ! $DRY; then
  mkdir -p "$(dirname "$KH")" && chmod 700 "$(dirname "$KH")" 2>/dev/null
  [ -f "$KH" ] || { touch "$KH" && chmod 600 "$KH"; } || die "não consegui criar $KH"
fi

# algoritmos SHA-1 que este OpenSSH ainda conhece (os removidos dariam erro de opção inválida)
LEGACY_ARGS=()
if $LEGACY && command -v ssh >/dev/null; then
  kex=$(ssh -Q kex 2>/dev/null | grep -E '^diffie-hellman-group(1|14|-exchange)-sha1$' | paste -sd, -)
  hk=$(ssh -Q key 2>/dev/null | grep -Ex 'ssh-rsa|ssh-dss' | paste -sd, -)
  [ -n "$kex" ] && LEGACY_ARGS+=(-o "KexAlgorithms=+$kex")
  [ -n "$hk" ] && LEGACY_ARGS+=(-o "HostKeyAlgorithms=+$hk")
else
  LEGACY=false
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

# referência → linhas "host alg hex" (alg = md5 ou sha256; host = ip ou [ip]:porta)
parse_ref() {
  python3 - "$1" <<'PY'
import base64, binascii, hashlib, re, sys
HEX = re.compile(r"^(?:[0-9a-f]{2}:){15}[0-9a-f]{2}$|^(?:[0-9a-f]{2}:){31}[0-9a-f]{2}$|^[0-9a-f]{32}$|^[0-9a-f]{64}$")
bad = 0
for raw in open(sys.argv[1], encoding="utf-8", errors="replace"):
    toks = [t.strip('"') for t in re.split(r"[\s;,|]+", raw.split("#", 1)[0].strip()) if t]
    if not toks:
        continue
    host, fps, i = None, [], 0
    while i < len(toks):
        t, low = toks[i], toks[i].lower()
        try:
            if low.startswith("sha256:"):
                b = t[7:].rstrip("=")
                fps.append(("sha256", base64.b64decode(b + "=" * (-len(b) % 4)).hex()))
            elif low.startswith("md5:"):
                fps.append(("md5", low[4:].replace(":", "")))
            elif (low.startswith(("ssh-", "ecdsa-", "sk-")) and i + 1 < len(toks)
                  and re.fullmatch(r"[A-Za-z0-9+/]{40,}={0,2}", toks[i + 1])):
                fps.append(("sha256", hashlib.sha256(base64.b64decode(toks[i + 1])).hexdigest()))
                i += 1
            elif host is not None and HEX.match(low):
                h = low.replace(":", "")
                fps.append(("md5" if len(h) == 32 else "sha256", h))
            elif host is None and (re.fullmatch(r"\[.+\]:\d+", t) or re.fullmatch(r"[0-9.]+(:\d+)?", t)
                                   or (":" in t and re.fullmatch(r"[0-9a-fA-F:]+", t))):
                m = re.fullmatch(r"([0-9.]+):(\d+)", t)
                host = (f"[{m[1]}]:{m[2]}" if m[2] != "22" else m[1]) if m else re.sub(r"^\[(.+)\]:22$", r"\1", t)
        except (ValueError, binascii.Error):
            bad += 1
        i += 1
    if host and fps:
        for alg, h in fps:
            print(host, alg, h)
    else:
        bad += 1
if bad:
    print(f"aviso: {bad} item(ns) da referência sem IP ou fingerprint reconhecível foram ignorados", file=sys.stderr)
PY
}

key_name() { if [ "$2" = 22 ]; then echo "$1"; else echo "[$1]:$2"; fi; }
# "md5hex sha256hex" do blob de uma linha do known_hosts
key_hashes() {
  local blob; blob=$(awk '{print $3}' <<<"$1")
  printf '%s %s\n' "$(base64 -d <<<"$blob" 2>/dev/null | md5sum | cut -d' ' -f1)" \
                   "$(base64 -d <<<"$blob" 2>/dev/null | sha256sum | cut -d' ' -f1)"
}
fp_line() { ssh-keygen -lf <(echo "$1") 2>/dev/null | awk '{print $2 "  " $NF}'; }

# coleta de um equipamento (roda em paralelo): só escreve em $W/<i>.*, nunca no known_hosts
W="$TMP/w"; mkdir -p "$W"
scan_one() {
  local i=$1 host=$2 port=$3 name; name=$(key_name "$host" "$port")
  if [ -s "$KH" ] && ssh-keygen -F "$name" -f "$KH" >/dev/null 2>&1; then echo known > "$W/$i.st"; return; fi
  if $DRY; then echo dry > "$W/$i.st"; return; fi
  ssh-keyscan -T "$TIMEOUT" -p "$port" -t rsa,ecdsa,ed25519 "$host" 2>/dev/null | grep -v '^#' > "$W/$i.keys"
  if [ -s "$W/$i.keys" ]; then echo ok > "$W/$i.st"; return; fi
  if $LEGACY; then
    # grava a host key ao negociar (accept-new) num arquivo temporário e para na autenticação
    ssh -n -p "$port" "${LEGACY_ARGS[@]}" \
        -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$W/$i.kh" -o GlobalKnownHostsFile=/dev/null \
        -o HashKnownHosts=no -o BatchMode=yes -o ConnectTimeout="$TIMEOUT" -o PubkeyAuthentication=no \
        -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o GSSAPIAuthentication=no \
        -o IdentitiesOnly=yes -o IdentityAgent=none -o LogLevel=ERROR "$SSH_USER@$host" exit \
        </dev/null >/dev/null 2>"$W/$i.err"
    if [ -s "$W/$i.kh" ]; then grep -v '^#' "$W/$i.kh" > "$W/$i.keys"; echo legacy > "$W/$i.st"; return; fi
  fi
  echo fail > "$W/$i.st"
}

parse "$FILE" > "$TMP/hosts"
total=$(wc -l < "$TMP/hosts")
[ "$total" -gt 0 ] || die "nenhum equipamento em $FILE"
: > "$TMP/ref"
if [ -n "$REF" ]; then parse_ref "$REF" > "$TMP/ref" || die "falha ao ler a referência $REF"; fi
nref=$(cut -d' ' -f1 "$TMP/ref" | sort -u | wc -l)

echo "Arquivo: $FILE ($total equipamentos, $JOBS em paralelo, timeout ${TIMEOUT}s) → $KH$($DRY && echo ' [simulação]')"
[ -n "$REF" ] && echo "Referência: $REF ($nref equipamentos)$($ACCEPT_NOREF && echo ' — sem referência também grava (-a)')"

i=0; started=$SECONDS
while read -r host port; do
  i=$((i + 1))
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
  scan_one "$i" "$host" "$port" &
done < "$TMP/hosts"
wait

added=(); legacy=(); known=(); failed=(); mismatch=(); noref=()
i=0
while read -r host port; do
  i=$((i + 1))
  name=$(key_name "$host" "$port")
  tag=$(printf '[%3d/%d] %-28s' "$i" "$total" "$name")
  st=$(cat "$W/$i.st" 2>/dev/null || echo fail)
  case "$st" in
    known) echo "$tag já conhecido"; known+=("$name"); continue ;;
    dry)   echo "$tag seria adicionado"; added+=("$name"); continue ;;
    fail)  why=$(grep -m1 -v '^$' "$W/$i.err" 2>/dev/null | cut -c1-100)
           echo "$tag FALHOU${why:+ — $why}"; failed+=("$name"); continue ;;
  esac
  note=""; [ "$st" = legacy ] && note=" (só aceita SSH com SHA-1 — planeje atualizar o SSH)"

  refs=$(awk -v a="$name" -v b="$host" '$1 == a || $1 == b {print $2 " " $3}' "$TMP/ref")
  keep=(); report=()
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    read -r md5 sha <<<"$(key_hashes "$line")"
    fp=$(fp_line "$line")
    if [ -z "$refs" ]; then keep+=("$line"); report+=("        $fp"); continue; fi
    if grep -qx -e "md5 $md5" -e "sha256 $sha" <<<"$refs"; then
      keep+=("$line"); report+=("        $fp  ✓ confere com a referência")
    else
      report+=("        $fp  ✗ não está na referência (não gravada)")
    fi
  done < "$W/$i.keys"

  if [ -n "$REF" ] && [ -z "$refs" ] && ! $ACCEPT_NOREF; then
    echo "$tag SEM REFERÊNCIA — não gravado (confira e use -a, ou inclua na referência)$note"
    printf '%s\n' "${report[@]}"; noref+=("$name"); continue
  fi
  if [ ${#keep[@]} -eq 0 ]; then
    echo "$tag ATENÇÃO: FINGERPRINT DIFERENTE DA REFERÊNCIA — não gravado (troca de equipamento/chave ou ataque?)$note"
    printf '%s\n' "${report[@]}"; mismatch+=("$name"); continue
  fi
  printf '%s\n' "${keep[@]}" >> "$KH"
  if [ -n "$refs" ]; then echo "$tag adicionado e conferido$note"
  elif [ -n "$REF" ]; then echo "$tag adicionado sem referência (-a) — confira a fingerprint$note"
  else echo "$tag adicionado$note"; fi
  printf '%s\n' "${report[@]}"
  if [ "$st" = legacy ]; then legacy+=("$name"); else added+=("$name"); fi
done < "$TMP/hosts"

echo
if $DRY; then
  echo "Resumo (simulação): ${#added[@]} seriam adicionados, ${#known[@]} já conhecidos"
  exit 0
fi
extra=""
[ -n "$REF" ] && extra=", ${#mismatch[@]} diferentes da referência, ${#noref[@]} sem referência"
echo "Resumo em $((SECONDS - started))s: ${#added[@]} adicionados, ${#legacy[@]} só com SHA-1, ${#known[@]} já conhecidos, ${#failed[@]} falhas$extra"
[ ${#legacy[@]} -gt 0 ] && echo "  Só SHA-1 (atualizar o SSH): ${legacy[*]}"
[ ${#failed[@]} -gt 0 ] && echo "  Falhas (sem resposta SSH no tempo de ${TIMEOUT}s ou porta errada): ${failed[*]}"
[ ${#mismatch[@]} -gt 0 ] && echo "  ATENÇÃO — fingerprint diferente da referência (não gravados): ${mismatch[*]}"
[ ${#noref[@]} -gt 0 ] && echo "  Sem referência (não gravados): ${noref[*]}"
[ -z "$REF" ] && echo "Confira as fingerprints acima com as dos equipamentos (ou use -r com uma lista de referência)."
echo "Depois: noc-toolkit check-config"
[ ${#mismatch[@]} -gt 0 ] && exit 3
[ ${#failed[@]} -eq 0 ] && [ ${#noref[@]} -eq 0 ]
