#!/usr/bin/env python3
"""Acrescenta ao noc_toolkit/web/report_script_hashes.txt os hashes dos <script> dos modelos atuais.

Rode depois de mudar um <script> num modelo de relatório (noc_toolkit/templates): o hash novo autoriza os relatórios
gerados com o modelo novo, e os antigos continuam na lista (relatórios de versões anteriores seguem funcionando)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noc_toolkit.web.report_csp import HISTORY, template_hashes  # noqa: E402

old = {x.strip() for x in HISTORY.read_text(encoding="utf-8").split() if x.strip()} if HISTORY.exists() else set()
new = template_hashes() - old
HISTORY.write_text("\n".join(sorted(old | new)) + "\n", encoding="utf-8")
print(f"{len(new)} hash(es) novo(s); total {len(old | new)} em {HISTORY}")
