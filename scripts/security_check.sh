#!/usr/bin/env bash
# Checagem de segurança (a mesma do CI): bandit no código e pip-audit nas dependências travadas da release.
#   pip install bandit pip-audit && bash scripts/security_check.sh
# Falha (código 1) com achado de severidade/confiança média ou mais no bandit, ou vulnerabilidade conhecida numa
# dependência do requirements.lock que não esteja entre as exceções abaixo.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== bandit (média ou mais) =="
# cada exceção no código tem o motivo no próprio comentário "# nosec BXXX"
bandit -q -r noc_toolkit -ll -ii

echo "== pip-audit (requirements.lock) =="
# Exceções aceitas (revise a cada release):
# - PYSEC-2026-2858 / GHSA-r374-rxx8-8654 / CVE-2026-44405 (paramiko <5, CVSS 3.4 baixo): o rsakey.py aceita
#   assinatura RSA com SHA-1. É justamente o suporte legado que equipamentos antigos (Huawei S, Cisco antigos) exigem
#   e o motivo de o toolkit travar o paramiko em 4.x. Mitigação: ssh.legacy_algorithms: false no settings.yaml e
#   legacy_ssh: true só nos equipamentos que precisam (Equipamentos → SSH com SHA-1 mostra quais).
pip-audit -r requirements.lock --progress-spinner off \
  --ignore-vuln PYSEC-2026-2858 --ignore-vuln GHSA-r374-rxx8-8654
echo "OK: sem achados novos"
