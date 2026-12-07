# Arquitetura — NOC Automation Toolkit

## Premissas

| Definição | Decisão |
|---|---|
| Acesso | SSH (Netmiko/Paramiko), **somente leitura**: só são executados comandos `show`/`display` |
| Fabricantes | Huawei VRP, Juniper Junos, Cisco IOS / IOS-XE / IOS-XR / NX-OS, Datacom DmOS, Extreme EXOS |
| Saída | HTML autocontido (um arquivo, sem dependências externas), JSON opcional |
| Execução | Manual, via CLI (`noc-toolkit <módulo>`), com códigos de saída prontos para agendamento futuro |

## Camadas

```
┌───────────────────────────────────────────────────────────────────────┐
│ CLI  (noc_toolkit/cli.py)                                             │
│  noc-toolkit bgp | bgp-discover | list-modules | check-config | ...   │
└───────────────┬───────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────┐     ┌──────────────────────────────────┐
│ MÓDULOS (noc_toolkit/modules)│     │ CORE (noc_toolkit/core)          │
│  base.py  → contrato         │     │  settings.py    YAML + padrões   │
│  bgp/                        │◄───►│  inventory.py   equipamentos     │
│    module.py   comandos      │     │  credentials.py env/keyring/tty  │
│    parsers.py  Huawei/JN/CSC │     │  connection.py  SSH read-only    │
│  drivers.py     SSH Datacom      │
│    evaluator.py regras       │
│    discovery.py peers→YAML   │
│  ospf_mpls/                  │
│    parsers  OSPF + LDP       │
│    evaluator  regras + sync  │     │  runner.py      paralelismo      │
│    samples/    saídas demo   │     │  report.py      HTML/JSON        │
│  (futuros: interfaces, ldp,  │     │  models.py      Device/Finding   │
│   optics, env, gpon...)      │     │  logging_setup  logs mascarados  │
└──────────────────────────────┘     └──────────────────────────────────┘
                │
┌───────────────▼──────────────┐
│ TEMPLATES (Jinja2)           │
│  base.html  (visual comum)   │
│  bgp_health.html             │
└──────────────────────────────┘
```

## Fluxo de execução

1. **CLI** lê `.env` (avisa se não estiver com `chmod 600`), `settings.yaml` e o inventário.
2. **Filtros** (`--site`, `--role`, `--tag`, `--platform`, `--device`) selecionam os alvos.
3. **Credenciais** são resolvidas uma vez por perfil, antes de abrir as threads (o prompt não se mistura com o progresso).
4. **Runner** abre N sessões SSH em paralelo (`workers`). Cada equipamento:
   `commands_for()` → `session.run()` (bloqueio read-only) → `parse()` → `evaluate()`.
   Falha em um equipamento vira uma ocorrência CRÍTICA e nunca interrompe os demais.
5. **Report** renderiza o HTML com autoescape (a saída de equipamento nunca é interpretada como HTML) e grava com permissão `640`.
6. **Código de saída**: `0` OK · `1` alerta · `2` crítico · `3` erro de execução/configuração.

## Contrato de um módulo (`modules/base.py`)

| Método | Responsabilidade |
|---|---|
| `commands_for(device, settings)` | Lista de comandos por plataforma (sobrescrevível em settings ou no inventário) |
| `parse(device, outputs)` | Saída bruta → dados estruturados |
| `evaluate(device, data, settings)` | Regras → lista de `Finding(severity, device, subject, message)` |
| `summarize(run)` | Indicadores dos cards do relatório |
| `demo()` | Equipamentos e saídas fictícias para `--demo` e testes |
| `platforms` | Plataformas suportadas; as demais são ignoradas com aviso |
| `summary_line(summary)` | Linha de resumo impressa no terminal |

### Como adicionar um módulo novo

1. Crie `noc_toolkit/modules/<nome>/module.py` herdando `BaseModule`.
2. Coloque parsers e regras em arquivos separados, com amostras reais em `samples/`.
3. Crie `noc_toolkit/templates/<nome>_health.html` estendendo `base.html`.
4. Registre o módulo em `noc_toolkit/modules/__init__.py`.
5. Escreva testes em `tests/` usando as amostras. Ele aparece automaticamente na CLI.

## Segurança

| Risco | Controle |
|---|---|
| Senha em arquivo versionado | Settings e inventário **recusam** as chaves `password/secret/passphrase`; `.gitignore` exclui `.env`, settings e inventário reais |
| Vazamento em log | `SecretRedactor` mascara toda senha carregada; `session_log` do Netmiko desativado |
| Execução acidental de configuração | Allowlist por regex: apenas `show`/`display`, sem `;`, quebras de linha ou pipes além de `display xml/json` e `no-more` |
| MITM no SSH | `strict_host_key_checking: true` (RejectPolicy + known_hosts) por padrão |
| XML malicioso (Junos) | Parsing via `defusedxml` |
| HTML injetado via description/hostname | Jinja2 com autoescape + Content-Security-Policy no relatório |
| Relatório lido por outros usuários | Arquivos criados com permissão `640` |
| Privilégio excessivo | Recomenda-se usuário dedicado somente leitura nos equipamentos (ver README) |

## Descoberta (`bgp-discover`)

Reaproveita a coleta e os parsers do módulo BGP. Depois agrupa as linhas por **endereço + VRF**, juntando as AFs (ipv4/ipv6/vpnv4/vpnv6), e aplica a regra de status. O merge no YAML usa `ruamel.yaml` em modo round-trip, que preserva comentários, ordem e campos manuais. A gravação é atômica, com backup. O avaliador do health check lê `status`, `vrf`, `afi` e `remote_as` dessas entradas.

## Plataformas sem driver Netmiko

`core/drivers.py` traz drivers próprios para plataformas que o Netmiko não cobre (hoje: Datacom DmOS). `SSHSession` instancia o driver diretamente; todo o resto (allowlist read-only, host key, credenciais) continua igual.

## Parsers tolerantes a formato

O `ospf-mpls` detecta o formato pela própria saída: XML do Junos, blocos Huawei, blocos "Neighbor X, interface address" (Cisco e EXOS) ou tabela genérica. Assim um mesmo parser cobre várias plataformas. Uma saída OSPF fora do previsto vira "nenhum vizinho OSPF encontrado" (ALERTA), não um falso OK; por isso, valide plataformas novas com `--include-raw`.

## Severidades

| Nível | Uso no módulo BGP |
|---|---|
| CRÍTICO | Sessão fora de Established, maximum-prefix atingido, peer esperado ausente, equipamento inalcançável |
| ALERTA | Possível flap (uptime < limiar), 0 prefixos, prefixos fora de min/max, OutQ alta |
| INFO | Sessão em shutdown administrativo, comando/AF não suportado |
| OK | Sessão saudável |

## Roadmap sugerido

| # | Módulo | Verificações principais |
|---|---|---|
| 1 | **bgp** ✅ | Sessões, flaps, prefixos, peers esperados + descoberta automática (`bgp-discover`) |
| 2 | interfaces | Up/down inesperado, erros/CRC, descards, utilização |
| 3 | optics | DDM: potência RX/TX, temperatura fora de faixa |
| 4 | **ospf-mpls** ✅ | Adjacências OSPF, sessões LDP, sincronismo OSPF↔LDP (5 fabricantes) |
| 5 | environment | CPU, memória, fontes, ventiladores, temperatura |
| 6 | gpon | ONUs offline por PON, sinal ruim |
| 7 | executive | Consolida os JSONs em relatório executivo com tendência |

A exportação `--json` de cada execução já é a base de dados para o histórico e o relatório executivo.
