# Arquitetura — NOC Automation Toolkit

## Premissas

| Definição | Decisão |
|---|---|
| Acesso | SSH (Netmiko/Paramiko), **somente leitura**: só são executados comandos `show`/`display` (e `dir`), com pipes de filtro |
| Fabricantes | Huawei VRP (NE e linha S), Juniper Junos (MX, QFX, EX), Cisco IOS / IOS-XE / IOS-XR / NX-OS, Datacom DmOS, Extreme EXOS |
| Saída | HTML autocontido (um arquivo, sem dependências externas), JSON opcional |
| Execução | Manual, via CLI (`noc-toolkit <módulo>`), com códigos de saída prontos para agendamento futuro |

## Camadas

```
┌──────────────────────────────────────────────────────────────────────────┐
│ CLI  (noc_toolkit/cli.py)                                                │
│  bgp | bgp-discover | ospf-mpls | ospf-mpls-discover | system            │
│  executive-report | list-modules | check-config | keyring-set            │
└───────────────┬──────────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────────┐   ┌─────────────────────────────────────┐
│ MÓDULOS (noc_toolkit/modules)    │   │ CORE (noc_toolkit/core)             │
│  base.py      contrato           │   │  settings.py     YAML + padrões     │
│  bgp/                            │◄─►│  inventory.py    equipamentos       │
│    parsers · evaluator           │   │  credentials.py  env/keyring/tty    │
│    discovery  peers → YAML       │   │  connection.py   SSH read-only      │
│  ospf_mpls/   IGP & MPLS         │   │  drivers.py      SSH Datacom        │
│    parsers    OSPF/v3 IS-IS LDP  │   │  runner.py       paralelismo        │
│    te_sr      RSVP-TE, SR-MPLS   │   │  report.py       HTML/JSON          │
│    srte_evpn  SR-TE, EVPN        │   │  history.py      quedas + eventos   │
│    l2vpn      VPLS, VPWS         │   │  executive.py    relatório de quedas│
│    evaluator  regras + sync      │   │  yamledit.py     merge no inventário│
│    discovery  objetos → YAML     │   │  models.py       Device/Finding     │
│  system/      CPU, mem, disco,   │   │  logging_setup   logs mascarados    │
│               logs, alarmes      │   └─────────────────────────────────────┘
│  */samples/   saídas demo        │
└───────────────┬──────────────────┘
                │
┌───────────────▼──────────────────┐   ┌─────────────────────────────────────┐
│ TEMPLATES (Jinja2)               │   │ ESTADO (state/)                     │
│  base · bgp_health ·             │   │  history.json   último estado       │
│  ospf_mpls_health ·              │   │  events.jsonl   log de eventos ───► │
│  system_health · executive       │   │                 executive-report    │
└──────────────────────────────────┘   └─────────────────────────────────────┘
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
| `add_arguments(parser)` / `configure(args, settings)` | Opções de CLI próprias do módulo (ex.: `-F` do `ospf-mpls`) |
| `history_objects(result)` | Objetos acompanhados pelo histórico entre execuções |
| `history_category(label)` | Categoria do objeto no log de eventos (ex.: `BGP`, `VPWS`); padrão: 1ª palavra do rótulo |
| `report_context(settings)` | Variáveis extras para o template (ex.: limites do `system`) |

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
| Execução acidental de configuração | Allowlist por regex: apenas `show`/`display` e `dir`, sem `;` nem quebras de linha, com no máximo dois pipes de uma lista fechada (`include`, `match`, `exclude`, `except`, `last N`, `no-more`/`nomore`, `display xml/json`). `save`, `redirect`, `tee`, `append` e qualquer outro pipe são bloqueados |
| MITM no SSH | `strict_host_key_checking: true` (RejectPolicy + known_hosts) por padrão |
| XML malicioso (Junos) | Parsing via `defusedxml` |
| HTML injetado via description/hostname | Jinja2 com autoescape + Content-Security-Policy no relatório |
| Relatório lido por outros usuários | Arquivos criados com permissão `640` |
| Privilégio excessivo | Recomenda-se usuário dedicado somente leitura nos equipamentos (ver README) |

## Descoberta (`bgp-discover`)

Reaproveita a coleta e os parsers do módulo BGP. Depois agrupa as linhas por **endereço + VRF**, juntando as AFs (ipv4/ipv6/vpnv4/vpnv6), e aplica a regra de status. O merge no YAML usa `ruamel.yaml` em modo round-trip, que preserva comentários, ordem e campos manuais. A gravação é atômica, com backup. O avaliador do health check lê `status`, `vrf`, `afi` e `remote_as` dessas entradas.

## Descoberta (`ospf-mpls-discover`)

Reaproveita a coleta do `ospf-mpls` e converte cada objeto em entrada de `expected_*` (`discovery.py`, tabela `SECTIONS`: seção, lista e campo-chave). O merge fica em `core/yamledit.py`, comum aos dois discovers: preenche só campos ausentes, atualiza `status`/`discovery` (exceto com `pin_status: true`) e reporta itens do inventário que não foram encontrados. O avaliador aceita entradas como texto ou dicionário e ignora a ausência de itens `disabled`.

## Plataformas sem driver Netmiko

`core/drivers.py` traz drivers próprios para plataformas que o Netmiko não cobre (hoje: Datacom DmOS). `SSHSession` instancia o driver diretamente; todo o resto (allowlist read-only, host key, credenciais) continua igual.

## Parsers tolerantes a formato

O `ospf-mpls` detecta o formato pela própria saída: XML do Junos, blocos Huawei, blocos "Neighbor X, interface address" (Cisco e EXOS) ou tabela genérica. Assim um mesmo parser cobre várias plataformas. Uma saída OSPF fora do previsto vira "nenhum vizinho OSPF encontrado" (ALERTA), não um falso OK; por isso, valide plataformas novas com `--include-raw`.

## Séries de equipamento

`Device.series` diferencia linhas de produto do mesmo sistema operacional: Huawei `ne`/`s` e Juniper `mx`/`qfx`/`ex`. A CLI e os comandos são os mesmos; a série define as **features padrão** (ex.: linha S sem SR-MPLS, QFX sem VPLS, EX só IGP). A série vem do alias de plataforma (`huawei_s`, `juniper_qfx`...) ou do campo `series:` e também pode ser usada nos filtros (`-p huawei_s`).

## Features do `ospf-mpls`

Cada feature (`ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `srte`, `vpls`, `vpws`, `evpn`) mapeia para um ou mais comandos por plataforma, cada um com um **tipo de saída**. Ordem de resolução: `features` do equipamento no inventário → `modules.ospf-mpls.features.<plataforma>_<série>` → `...features.<plataforma>` → padrão interno. `-F` restringe a execução.

## Histórico entre execuções

`core/history.py` guarda por módulo e equipamento: data da coleta e, para cada objeto, se estava ativo, o uptime e o contador de flaps. Na execução seguinte:

- **caiu e voltou:** uptime atual menor que o intervalo desde a última coleta;
- **novas quedas:** contador de flaps maior;
- **desapareceu:** objeto ativo que sumiu;
- **recuperado:** objeto inativo que voltou.

Equipamentos com falha de coleta mantêm o histórico anterior. O arquivo é gravado com permissão 600 e de forma atômica.

## Log de eventos e relatório executivo

A cada execução, `HistoryStore` anexa a `state/events.jsonl` (600) uma linha JSON por mudança (`caiu`, `caiu_e_voltou`, `novas_quedas`, `desapareceu`, `recuperado`, `inacessivel`, `acessivel`) e uma linha `execucao` com os totais. Cada evento traz módulo, equipamento, categoria, objeto e quantidade. `core/executive.py` filtra por período e módulo, agrega (por dia, categoria, tipo, equipamento, reincidência, período anterior) e renderiza `executive.html`: gráfico SVG próprio, sem bibliotecas externas, com tooltip e tabela de dados para acessibilidade.

## Módulo `system`

Classifica cada comando pelo texto (`cpu`, `memory`, `disk`, `logs`, `alarms`), então comandos personalizados funcionam sem mudar código. Os parsers produzem três tipos genéricos: `Resource` (componente + % de uso), `LogEntry` (data, severidade 0–7, mnemônico) e `Alarm`. A severidade vem do formato do fabricante (`%%01MOD/3/...`, `%FAC-3-...`, `[error]`) ou, no Junos, de palavras-chave. A janela de logs é calculada no `evaluate`, com os limites do `settings.yaml` sobrescritos pelos do equipamento.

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
| 4 | **ospf-mpls** ✅ | OSPF, OSPFv3, IS-IS, LDP, RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS, EVPN (5 fabricantes) + `ospf-mpls-discover` |
| 5 | **system** ✅ | CPU, memória, disco, logs (severidade, hardware, reinício) e alarmes ativos |
| 6 | gpon | ONUs offline por PON, sinal ruim |
| 7 | **executive-report** ✅ | Quedas por período, categoria, equipamento e reincidência (`state/events.jsonl`) |
| 8 | environment | Fontes, ventiladores e temperatura por sensor (`display device`, `show chassis environment`) |

O log `state/events.jsonl` é a base do relatório executivo; a exportação `--json` de cada execução guarda o detalhe completo.
