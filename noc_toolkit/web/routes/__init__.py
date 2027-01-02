"""Telas do painel, um módulo por assunto. Cada um tem ``register(app, srv)``, que cria as rotas.

São funções, e não Blueprints do Flask, para o nome de cada rota continuar o mesmo: ele é usado nos modelos das telas e em
``web.rate_limit.endpoints`` do settings.yaml.
"""
from . import (access, account, ai, audit, backup, credentials, devices, executive, firewall,
               helpers, home, host_keys, jump_hosts, layout, marks, reports, runs, schedules,
               ssh_checks, system, users)

# a ordem importa: helpers e access registram o que as outras usam já no registro
SECTIONS = (helpers, access, layout, account, home, reports, marks, executive, devices,
            jump_hosts, credentials, ssh_checks, system, host_keys, firewall, runs, schedules, ai,
            users, audit, backup)
