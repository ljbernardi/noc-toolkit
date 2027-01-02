# Arquitetura — NOC Automation Toolkit

## Premissas

| Definição | Decisão |
|---|---|
| Acesso | SSH (Netmiko/Paramiko), **somente leitura**: só são executados comandos `show`/`display` (e `dir`), com pipes de filtro, mais o `compare configuration` nos Huawei VRP |
| Fabricantes | Huawei VRP (NE e linha S) e SmartAX (OLT), Juniper Junos (MX, QFX, EX), Cisco IOS / IOS-XE / IOS-XR / NX-OS, Datacom DmOS, Extreme EXOS; OLTs ZTE ZXA10, Nokia ISAM e FiberHome AN5516/AN6000 |
| Saída | HTML autocontido (um arquivo, sem dependências externas), JSON opcional |
| Execução | Manual, via CLI (`noc-toolkit <módulo>`), com códigos de saída prontos para agendamento futuro |

## Camadas

```
┌──────────────────────────────────────────────────────────────────────────┐
│ CLI  (noc_toolkit/cli.py e noc_toolkit/commands/)                        │
│  bgp | bgp-discover | ospf-mpls | ospf-mpls-discover | system | environ. │
│  gpon | bng | cgnat                                                      │
│  executive-report | list-modules | check-config | keyring-set            │
└───────────────┬──────────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────────┐   ┌─────────────────────────────────────┐
│ MÓDULOS (noc_toolkit/modules)    │   │ CORE (noc_toolkit/core)             │
│  base.py      contrato           │   │  settings.py     YAML + padrões     │
│  bgp/                            │◄─►│  inventory.py    equipamentos       │
│    parsers · evaluator           │   │  credentials.py  env/keyring/tty    │
│    discovery  peers → YAML       │   │  connection.py   SSH read-only      │
│  ospf_mpls/   IGP & MPLS         │   │  drivers.py      SSH Datacom, FH    │
│    parsers    OSPF/v3 IS-IS LDP  │   │  runner.py       paralelismo        │
│    te_sr      RSVP-TE, SR-MPLS   │   │  report.py       HTML/JSON          │
│    srte_evpn  SR-TE, EVPN        │   │  history.py      quedas + eventos   │
│    l2vpn      VPLS, VPWS         │   │  executive.py    relatório de quedas│
│    evaluator  regras + sync      │   │  yamledit.py     merge no inventário│
│    discovery  objetos → YAML     │   │  models.py       Device/Finding     │
│  system/      CPU, mem, disco,   │   │  logging_setup   logs mascarados    │
│               logs, alarmes      │   └─────────────────────────────────────┘
│  environment/ fontes, fans, temp,│
│               ópticos, erros/CRC │
│  gpon/        ONUs e PONs (OLTs) │
│  bng/         assinantes, pools, │
│               RADIUS, CGNAT      │
│  cgnat/       CGNAT dedicado:    │
│               A10 SRX Hillstone  │
│               F5                 │
│  */samples/   saídas demo        │
└───────────────┬──────────────────┘
                │
┌───────────────▼──────────────────┐   ┌─────────────────────────────────────┐
│ TEMPLATES (Jinja2)               │   │ ESTADO (state/)                     │
│  base · bgp_health ·             │   │  history.json   último estado       │
│  ospf_mpls_health ·              │   │  events.jsonl   log de eventos ───► │
│  system_health · environment ·   │
│  executive                       │   │                 executive-report    │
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

## Linha de comando (`cli.py`, `commands/`)

`cli.py` tem só o `main`: define o idioma, lê as opções, carrega o `.env` e o log e chama o comando. Cada comando fica em `commands/`, no arquivo do assunto, e as opções e a ajuda de todos ficam em `commands/parser.py`. `commands/common.py` tem os códigos de saída, os caminhos, os filtros e a sessão simulada do `--demo`.

Comando novo: a função `cmd_...` no arquivo do assunto, as opções em `parser.py`, a chamada no `main` e a documentação em `docs/COMANDOS.md` e `docs/COMANDOS.en.md`. `tests/test_cli_commands.py` reprova comando que está na ajuda e não no `main`.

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
| `post_run(run, settings, state)` | Depois da coleta, compara com dados guardados da execução anterior (`state` persistido em `history.json`; `None` com `--no-history`). Usado pelo `environment` para o delta de CRC/erros |
| `demo_state(now)` | "Execução anterior" fictícia para o `--demo` |
| `followup_commands(device, outputs, settings)` | 2ª rodada de comandos montada a partir das saídas da 1ª (o `gpon` descobre as PONs e consulta o sinal por porta) |
| `supports(device)` | Se o módulo atende o equipamento; por padrão, a OLT Huawei (CLI SmartAX) só é atendida pelo `gpon` |
| `metrics(result)` | Valores numéricos por equipamento gravados como eventos `metrica` (tendência no relatório executivo) |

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
| Execução acidental de configuração | Allowlist por regex, fonte única em `core/connection.py`: apenas `show`/`display` e `dir`, mais as exceções de `READ_ONLY_EXCEPTIONS` (hoje só `compare configuration`, só em Huawei VRP), sem `;` nem quebras de linha, com no máximo dois pipes de uma lista fechada (`include`, `match`, `exclude`, `except`, `last N`, `no-more`/`nomore`, `display xml/json/set`). `save`, `redirect`, `tee`, `append` e qualquer outro pipe são bloqueados |
| Comando auxiliar fora da allowlist | Preparação da sessão (paginação, `enable`, partição do A10) só com o que está em `SESSION_COMMANDS`, por plataforma: os drivers próprios conferem antes de enviar, e `tests/test_command_policy.py` confere o que os do Netmiko mandam |
| Alteração perdida em arquivo compartilhado | `core/filelock.py`: trava `flock` entre processos (`.<arquivo>.lock`) cobrindo ler, alterar e gravar |
| Chave de API do chat com IA exposta | Cifrada (Fernet) em `state/web_ai.json`, com a chave em `state/web_ai.key`, fora dos backups; não volta para a tela, o log nem a auditoria; redirecionamento do fornecedor é recusado |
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

`core/drivers.py` traz drivers próprios para plataformas que o Netmiko não cobre ou em que o driver dele não basta (hoje: Datacom DmOS, FiberHome, A10, Juniper e F5). O do F5 responde a paginação na leitura, em vez de desligá-la com `modify cli preference`. O de Juniper reconhece na hora o comando recusado pelo Junos. `SSHSession` instancia o driver diretamente; todo o resto (allowlist read-only, host key, credenciais) continua igual.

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

Equipamentos com falha de coleta mantêm o histórico anterior. O arquivo é gravado com permissão 600 e de forma atômica, sob trava entre processos do carregamento à gravação: duas coletas que terminam juntas não perdem o histórico uma da outra.

## Arquivos compartilhados

Painel, coletas, agendas e CLI são processos separados que alteram os mesmos arquivos. Quem lê, altera e grava usa `with filelock.locked(caminho):` em volta das três etapas. Usam essa trava: usuários do painel, inventário, `settings.yaml`, `schedule.yaml`, `history.json`, `bng_cache.json`, `known_hosts`, log das agendas, auditoria (a linha leva o hash da anterior) e crontab. Sessões, bloqueios de login, firewall, tratativas e `.env` têm trava equivalente no próprio módulo. A gravação de inventário, settings e agendas passa por `core/atomicwrite.py`, que troca o arquivo de uma vez e mantém dono, permissão e ACL. Os arquivos `.*.lock` ficam vazios, não vão no backup e podem ficar onde estão.

Coletas do painel (`web/jobs.py`): cada uma ocupa uma de `MAX_RUNNING` vagas (`state/web_jobs/.vaga-N.lock`) desde antes de começar. Se o início falhar no meio, o processo é encerrado, os arquivos da tarefa são apagados e a vaga é liberada.

## Log de eventos e relatório executivo

A cada execução, `HistoryStore` anexa a `state/events.jsonl` (600) uma linha JSON por mudança (`caiu`, `caiu_e_voltou`, `novas_quedas`, `desapareceu`, `recuperado`, `inacessivel`, `acessivel`) e uma linha `execucao` com os totais. Cada evento traz módulo, equipamento, categoria, objeto e quantidade. `core/executive.py` filtra por período e módulo, agrega (por dia, categoria, tipo, equipamento, reincidência, período anterior) e renderiza `executive.html`: gráfico SVG próprio, sem bibliotecas externas, com tooltip e tabela de dados para acessibilidade.

## Módulo `system`

Classifica cada comando pelo texto (`cpu`, `memory`, `disk`, `logs`, `alarms`), então comandos personalizados funcionam sem mudar código. Os parsers produzem três tipos genéricos: `Resource` (componente + % de uso), `LogEntry` (data, severidade 0–7, mnemônico) e `Alarm`. A severidade vem do formato do fabricante (`%%01MOD/3/...`, `%FAC-3-...`, `[error]`) ou, no Junos, de palavras-chave. A janela de logs é calculada no `evaluate`, com os limites do `settings.yaml` sobrescritos pelos do equipamento.

## Módulo `environment`

Três famílias de parser, escolhidas pelo texto do comando (`kinds_of`):

- **Componentes** (`Component`: fonte, ventilador ou sensor, com estado normalizado `ok/warning/fail/absent` e limiares): XML do Junos, tabelas com cabeçalho (posição das colunas numéricas lida do próprio cabeçalho), blocos "chave: valor" (EXOS) e linhas "X is OK" (Cisco).
- **Ópticos** (`Optic`: Rx/Tx/temperatura/tensão/corrente e os limiares alto/baixo de alarme e aviso do próprio módulo): XML do Junos (inclusive por lane), tabela com flags do IOS/XE, tabela de diagnóstico do NX-OS e um parser "chave : valor" comum a Huawei, EXOS e Datacom.
- **Contadores** (`IfCounters`): blocos de `show interfaces`/`display interface`, XML do Junos, tabelas do EXOS e "chave : valor" (Datacom).

Os contadores são cumulativos, então a avaliação de CRC e taxa de erros acontece no `post_run`: o módulo lê do `history.json` (`_state.environment.counters`) os valores e o horário da execução anterior, calcula os deltas e grava a nova base. Contador menor que o anterior indica *clear* ou reboot e reinicia a base.

## Módulo `gpon`

- **Plataformas novas:** `zte` (Netmiko `zte_zxros`), `nokia` (`nokia_isam`) e `fiberhome` (driver próprio em `core/drivers.py`: entra em `enable` e desliga a paginação). A OLT Huawei é a série `olt` da plataforma `huawei`; `SERIES_DEVICE_TYPE` troca o driver para `huawei_smartax`.
- **Perfis de comando** (`PROFILES`) por fabricante/série, com tipos `status`/`signal` (globais), `status_port`/`signal_port` (por PON, com `{port}`, `{slot}`, `{pon}`, `{frame}`) e `discovery`. O runner executa a 1ª rodada, chama `followup_commands()` e executa a 2ª; o `parse` identifica a PON de cada saída casando o comando com o modelo.
- **Parsers** específicos para Huawei, ZTE e Nokia; para FiberHome e Datacom, um parser de tabela que lê o cabeçalho (títulos compostos como "Oper State", colunas `OST`/`Why`) e associa cada valor à coluna pela posição. Tudo vira `Onu` (estado normalizado: online, offline, LOS, dying-gasp, desativada; Rx/Tx da ONU, Rx na OLT) e é agregado em `Pon`.
- As regras são por PON, para separar o problema de um cliente (alerta com a pior ONU) do problema da rede (PON fora, rajada de LOS, sinal ruim generalizado).

## Módulo `bng`

Perfis de comando por fabricante (`huawei`, `juniper`) e, quando o equipamento tem `bng.cgnat: true`, um perfil de CGNAT (`huawei_cgnat`, `juniper_cgnat_spc3`, `juniper_cgnat_msmpc`); `bng.subscribers: false` deixa só o CGNAT (caixa dedicada). Os parsers procuram rótulos estáveis em vez de posições: total de assinantes e por tipo/estado, tabelas de pool com colunas Total/Used/Usage (ou blocos "chave : valor"), servidores RADIUS (IP + estado), licenças ("x/y" ou colunas used/installed), contagem de sessões por placa e CPU das placas `vms-`/`ms-`. A queda de assinantes e de sessões NAT é calculada no `post_run`, contra o total da execução anterior guardado em `history.json`.

## Módulo `cgnat`

CGNAT dedicado: A10 (ACOS), Juniper SRX (série `srx`), Hillstone (StoneOS) e F5 (tmsh). `PROFILES` tem os comandos por plataforma e tipo de dado (pools, contadores, sessões, HA). Os parsers normalizam tudo em quatro objetos: `CgnPool` (com `nat` = dinâmico ou fixo e `mode` = PAT, PBA, determinístico ou estático), `Counter` (falha, limite ou reserva; `gauge` para valores instantâneos), `Sessions` e `HaGroup`. O tipo de NAT vem da fonte (A10 `fixed-nat`), do conteúdo do pool (SRX `Deterministic`/`Port block size`, Hillstone modo da regra) ou da configuração (F5 `mode`). Os contadores são acumulados no equipamento: o `post_run` guarda a leitura em `history.json` e alarma pelo aumento, com mensagem diferente para NAT fixo (assinante estourando o bloco) e dinâmico (pool sem porta). Também detecta failover pela mudança de estado ou do failover count. O uso de portas dos pools dinâmicos vai como métrica `pools` para o executivo.

## Tendência no relatório executivo

O `system` implementa `metrics()` (maior uso de CPU, memória e disco do equipamento). O `HistoryStore` grava uma linha `metrica` por equipamento a cada execução, e o `executive.py` agrega por dia (maior valor do dia por equipamento → máximo e média da rede), calcula a variação e a inclinação (regressão linear) por equipamento e estima os dias até o limite de 90%.

O `environment` (Rx de cada óptico com luz, com o alarme baixo do módulo) e o `gpon` (mediana do Rx das ONUs por PON) gravam o campo `optics` na mesma linha `metrica`. `build_rx_trends()` pega o pior Rx do dia de cada enlace, calcula variação, tendência em dB/dia, margem até o limite e dias até o alarme, e classifica em no alarme / atenção / degradando / estável.

## Painel web (`web/index.php`, `web/panel_*.php`)

O `index.php` lê a configuração e decide o que responder. O resto está em `panel_*.php`, na mesma pasta: `text` (idiomas, datas e rótulos), `settings` (pastas, `settings.yaml` e logotipo), `reports` (leitura da pasta de relatórios), `pdf`, `executive`, `page` (a página), `style` e `script`. Arquivo novo entra na lista `PANEL_PARTS` do `index.php`, que o `check_panel.sh` confere no servidor. Os arquivos não ficam numa subpasta porque o `update.sh` já instalado criaria a pasta com a umask do root, e o PHP-FPM poderia não conseguir ler. Cada parte recusa ser aberta direto (404).

Os testes do `pytest` rodam o painel no PHP de linha de comando. O `scripts/check_panel_fpm.sh` (job `panel-fpm` do CI, no Debian 12 e 13) cobre o resto: instala com o `install_panel.sh`, sobe o nginx e o PHP-FPM e confere por HTTP as páginas, o que o nginx deve negar, o executivo e o PDF gerados como `www-data` e o log sem avisos do PHP. Mudou o `nginx.conf.example`, o `install_panel.sh` ou o painel? Rode numa máquina descartável (`--force`).

PHP sem dependências e somente leitura. Lista os `.html` de `reports_dir` (mais recentes primeiro, até `max_files`), tira o módulo e a data de geração do nome do arquivo (`<módulo>_health_AAAAMMDD_HHMMSS[_DEMO].html`, `executivo_quedas_<início>-<fim>_<data>.html`) e lê só os primeiros 96 KB de cada relatório para achar o status (`<div class="banner …">`) e o resumo. Os relatórios são entregues pelo próprio script (`?view=` / `?json=`): o nome passa por uma expressão regular, o `realpath` precisa estar dentro da pasta, e a resposta usa a mesma Content-Security-Policy dos relatórios. O nginx expõe apenas o `index.php`.

## Painel com login (`web/app.py`, `web/routes/`)

`create_app` (`web/app.py`) monta os serviços (usuários, sessões, firewall, coletas) e chama o `register(app, srv)` de cada tela, na ordem de `SECTIONS` em `web/routes/__init__.py`. Há um arquivo por assunto: `devices.py`, `credentials.py`, `backup.py` e assim por diante. `helpers.py` tem o que quase todas usam (configuração e inventário em cache, edição de YAML, auditoria, permissões), `access.py` tem a entrada de cada pedido (sessão, CSRF, bloqueio) e `layout.py` tem o que aparece em toda tela.

- **Algo que outra tela também usa** vai para o `srv` (`web/shared.py`): `@srv.share` numa função ou `srv.nome = valor`. Quem usa lê `srv.nome` na hora do pedido. `tests/test_web_routes.py` reprova nome lido que ninguém publica.
- **Constantes e funções que não dependem da instalação** ficam em `web/common.py`. O script das telas fica em `web/app_js.py`.
- **Tela nova:** crie a rota no arquivo do assunto. Para um assunto novo, crie o módulo e inclua em `SECTIONS`.
- **Não são Blueprints do Flask** porque eles mudariam o nome das rotas (`hosts` viraria `devices.hosts`). Esses nomes estão nos modelos das telas e no `web.rate_limit.endpoints` do `settings.yaml` de quem usa.

Os testes seguem a mesma divisão: `tests/test_web_<assunto>.py`. A instalação falsa (fixture `inst`), o login e o envio de formulários estão em `tests/webfake.py`.

## Chat com IA (`web/aistore.py`, `web/aiclient.py`, `web/aireports.py`, `web/aisaved.py`, `web/aijobs.py`, `web/aifiles.py`, `web/chat_js.py`, `web/chat_table_js.py`)

`aistore` guarda as chaves e decide, a cada pedido e pelo perfil atual, qual integração o usuário usa: leitura só recebe a padrão do sistema. `aiclient` fala com os quatro fornecedores pela biblioteca padrão (sem dependência nova), escolhe o modelo e devolve a resposta aos poucos. O painel repassa como uma linha JSON por evento, e o navegador monta o texto sem HTML. A conversa vive no `sessionStorage` da aba e é reenviada a cada pergunta. `aireports` monta os dados dos relatórios quando o cadastro da IA autoriza: parte da matriz da tela Rede já filtrada pelas permissões de quem pergunta, segue os equipamentos e assuntos citados e tem tamanho limitado. O histórico de quedas vem do `events.jsonl`, lido do fim para o começo e resumido por `core/executive.py`; exige também acesso ao módulo `executivo`. `aisaved` lê relatórios antigos citados pelo nome, pela data ou como "anterior": o nome digitado só é procurado na lista de relatórios que a pessoa pode ver e nunca vira caminho; os meses arquivados entram pelo resumo de ocorrências. O texto vai na instrução de sistema, marcado como dado. Não há chamada de ferramentas, porque nem todo modelo da NVIDIA aceita. `aijobs` gera a resposta numa thread própria e a guarda em memória por sessão, para a tela seguinte continuar a mesma resposta; sem nenhuma tela acompanhando por 1 minuto, para de gerar. `aifiles` confere o tipo do anexo pelo conteúdo e o guarda em memória por sessão. A imagem "no padrão de outra" é desenhada no navegador (`chat_table_js`): a IA devolve só o estilo, num bloco `quadro` em JSON, e os dados vêm da tabela da resposta. O modelo guardado (`look` em `aistore`, do sistema ou do usuário) é só esse estilo, validado campo a campo; a imagem anexada não é guardada. O logotipo é o do topo do painel, já embutido na página, e não passa pela IA. O chat ocupa no máximo metade das threads do painel e duas por usuário.

Modelo de Claude, Gemini e ChatGPT: a versão mais nova da linha em `MID_LINE`, vista na lista de modelos da chave, com `MID` de reserva. Se um fornecedor mudar o nome da linha intermediária, ajuste esses dois. NVIDIA: `/v1/models` lista modelos que não respondem, por isso cada candidato é testado com um pedido curto, começando pelo último que funcionou.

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
| 2 | **ospf-mpls** ✅ | OSPF, OSPFv3, IS-IS, LDP, RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS, EVPN (5 fabricantes) + `ospf-mpls-discover` |
| 3 | **system** ✅ | CPU, memória, disco, logs (severidade, hardware, reinício) e alarmes ativos |
| 4 | **environment** ✅ | Fontes, ventiladores, temperatura por sensor, ópticos (DDM) e erros/CRC entre execuções (5 fabricantes) |
| 5 | **executive-report** ✅ | Quedas por período, categoria, equipamento e reincidência; tendência de CPU e disco; evolução do Rx por enlace; assinantes por BNG e capacidade dos pools de IP |
| 6 | interfaces | Up/down inesperado, flaps de enlace, utilização e descartes |
| 7 | **gpon** ✅ | ONUs offline e sinal ruim por PON (Huawei, ZTE, Nokia, FiberHome, Datacom) |
| 8 | **bng** ✅ | Assinantes, pools de IP, RADIUS, licenças e CGNAT (Huawei e Juniper MX) |
| 9 | gpon-discover | Cadastro das PONs e limites por PON a partir da OLT |
| 10 | **cgnat** ✅ | CGNAT dedicado (A10, Juniper SRX, Hillstone, F5): NAT dinâmico e fixo, portas, falhas, pool reserva, sessões e HA |

O log `state/events.jsonl` é a base do relatório executivo; a exportação `--json` de cada execução guarda o detalhe completo.
