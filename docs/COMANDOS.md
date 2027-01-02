# Referência de comandos — NOC Automation Toolkit v0.11.0

> English: [COMANDOS.en.md](COMANDOS.en.md)

Todos os comandos rodam a partir da pasta do projeto, com o ambiente virtual ativo:

```bash
cd noc-toolkit
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
```

`python -m noc_toolkit` é equivalente a `noc-toolkit`. Ajuda de qualquer comando: `noc-toolkit <comando> --help`.

## Índice

1. [Estrutura geral](#1-estrutura-geral)
2. [Opções globais](#2-opções-globais)
3. [Filtros de seleção de equipamentos](#3-filtros-de-seleção-de-equipamentos)
4. [`bgp` — BGP Health Check](#4-bgp--bgp-health-check)
5. [`bgp-discover` — descoberta de peers](#5-bgp-discover--descoberta-de-peers)
6. [`ospf-mpls` — IGP & MPLS Health Check](#6-ospf-mpls--igp--mpls-health-check)
7. [`ospf-mpls-discover` — descoberta de IGP, MPLS e serviços](#7-ospf-mpls-discover--descoberta-de-igp-mpls-e-serviços)
8. [`system` — System Health Check](#8-system--system-health-check)
9. [`environment` — Environment Health Check](#9-environment--environment-health-check)
10. [`gpon` — GPON Health Check](#10-gpon--gpon-health-check)
11. [`bng` — BNG Health Check (com e sem CGNAT)](#11-bng--bng-health-check-com-e-sem-cgnat)
12. [`cgnat` — CGNAT Health Check (A10, Juniper SRX, Hillstone, F5)](#12-cgnat--cgnat-health-check-a10-juniper-srx-hillstone-f5)
13. [`executive-report` — relatório executivo de quedas](#13-executive-report--relatório-executivo-de-quedas)
14. [`inventory-import` — gerar o inventário a partir de um TXT](#14-inventory-import--gerar-o-inventário-a-partir-de-um-txt) (inclui `tag-rename`)
15. [`cleanup` — apagar relatórios antigos](#15-cleanup--apagar-relatórios-antigos)
16. [`check-config` — validar configuração](#16-check-config--validar-configuração) (inclui `identity`)
17. [`keyring-set` — gravar senha no cofre](#17-keyring-set--gravar-senha-no-cofre)
18. [`list-modules` e `list-devices` — listar módulos e equipamentos](#18-list-modules-e-list-devices--listar-módulos-e-equipamentos)
19. [`web` e `web-user` — painel web com login](#19-web-e-web-user--painel-web-com-login)
20. [Variáveis de ambiente](#20-variáveis-de-ambiente)
21. [Códigos de saída](#21-códigos-de-saída)
22. [Arquivos gerados](#22-arquivos-gerados)
23. [Receitas do dia a dia](#23-receitas-do-dia-a-dia) (inclui `schedule` — agendamento por marcação)
24. [Manutenção desta documentação](#24-manutenção-desta-documentação)

---

## 1. Estrutura geral

```
noc-toolkit [opções globais] <comando> [opções do comando] [filtros]
```

"Só leitura" é garantido no código: antes de enviar, cada comando precisa ser `show`/`display`/`dir` ou
`compare configuration`, com no máximo dois pipes de filtro (`include`, `exclude`, `section`, `no-more`, `display
xml/json/set`...). Comando com `;` ou qualquer caractere de controle (`\r`, quebra de linha, tab, Ctrl-C) é bloqueado
e não chega ao equipamento. O `compare configuration` é a única exceção e só vale em Huawei VRP. Os comandos que preparam
a sessão (desligar a paginação, `enable`, partição do A10) também saem de uma lista fechada por plataforma.

| Comando | O que faz | Conecta nos equipamentos? | Altera arquivos? |
|---|---|---|---|
| `bgp` | Verifica a saúde das sessões BGP e gera relatório HTML | Sim (só leitura) | Relatórios e histórico (`state/`) |
| `bgp-discover` | Descobre os peers BGP e grava em `expected_peers` no inventário | Sim (só leitura) | **Sim**: `devices.yaml` |
| `ospf-mpls` | Verifica OSPF/OSPFv3/IS-IS, LDP (sessões e adjacências), RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS e EVPN | Sim (só leitura) | Relatórios e histórico (`state/`) |
| `inventory-import` | Gera ou atualiza o inventário a partir de um TXT (nome, IP, plataforma, grupo, site, porta SSH) | Não | **Sim**: `devices.yaml` |
| `ospf-mpls-discover` | Descobre vizinhos IGP, peers LDP, LSPs, SIDs, policies SR-TE e serviços L2VPN/EVPN e grava como esperados no inventário | Sim (só leitura) | **Sim**: `devices.yaml` |
| `system` | Verifica CPU, memória, disco, logs e alarmes ativos dos equipamentos | Sim (só leitura) | Relatórios e `state/events.jsonl` (inclui métricas para a tendência) |
| `environment` | Verifica fontes, ventiladores, temperatura por sensor, módulos ópticos e erros/CRC de interfaces | Sim (só leitura) | Relatórios e `state/` (contadores por interface, Rx por óptico) |
| `gpon` | Verifica ONUs offline e sinal ruim por PON nas OLTs (Huawei, ZTE, Nokia, FiberHome, Datacom) | Sim (só leitura) | Relatórios e `state/` (PONs, Rx mediano por PON) |
| `bng` | Verifica BNGs Huawei e Juniper MX: assinantes, pools de IP, RADIUS, licenças e CGNAT (opcional) | Sim (só leitura) | Relatórios e `state/` (assinantes e sessões NAT por execução) |
| `executive-report` | Relatório executivo de quedas por período, a partir do log de eventos | Não | Só o relatório |
| `check-config` | Valida settings, inventário, credenciais, tags e known_hosts | Não | Não (só o `--write-missing`) |
| `identity` | Mostra ou grava provedor, setor e logotipo do topo dos relatórios e do painel | Não | **Sim**: `settings.yaml` (com backup), só com `-o`/`-d`/`--logo` |
| `keyring-set` | Grava a senha de um perfil no keyring do sistema | Não | Não (grava no cofre do SO) |
| `list-modules` | Lista os módulos de verificação disponíveis | Não | Não |
| `list-devices` | Lista os equipamentos do inventário com tags e credencial (aceita os filtros) | Não | Não |
| `tag-rename` | Troca uma tag por outra em todo o inventário (corrige grafias parecidas) | Não | **Sim**: `devices.yaml` (com backup) |
| `tag-remove` | Tira uma tag de todo o inventário | Não | **Sim**: `devices.yaml` (com backup) |
| `tag-fix` | Separa tags juntadas no `devices.yaml` (`[a+b]`, `a, b`, `[a b]` → `[a, b]`) | Não | **Sim**: `devices.yaml` (com backup) |
| `web` | Painel web com login (leitura e acesso total): relatórios, inventário, credenciais, tags, identificação, coletas e agendas | Só pelas coletas que disparar | **Sim** (admin): inventário, `settings.yaml`, `.env`, `schedule.yaml` e crontab — com backup e auditoria |
| `web-user` | Usuários do painel web: `add`, `passwd`, `role`, `2fa-on`, `2fa-off`, `reset-2fa`, `del`, `list` | Não | `state/web_users.json` (600) |
| `schedule` | Agendamento por marcação (`config/schedule.yaml`): `list`, `run`, `crontab` | `run`: sim (só leitura) | Relatórios, como os módulos |

As opções globais podem vir **antes ou depois** do comando. As três formas abaixo são equivalentes:

```bash
noc-toolkit -v --inventory inventory/lab.yaml bgp -r borda
noc-toolkit bgp -r borda -v --inventory inventory/lab.yaml
noc-toolkit -v bgp -r borda --inventory inventory/lab.yaml
```

Se a mesma opção aparecer nos dois lugares, **vale a que vem depois do comando**.

### Configuração salva nos Huawei (todos os módulos)

Em todo módulo que roda num Huawei VRP (NE, linha S, CloudEngine), a coleta termina com `compare configuration`,
que compara a configuração em execução com o arquivo de inicialização — só leitura, não salva nada. OLTs SmartAX
ficam de fora (não têm o comando).

| Resultado | No relatório |
|---|---|
| Igual ao arquivo de inicialização | OK — seção "Configuração salva" com o total verificado |
| **Diferente** (ou sem arquivo de inicialização) | **CRÍTICO** "Configuração não salva: running ≠ startup", com o número de trechos diferentes, na tabela de ocorrências e na seção "Configuração salva" — um reboot perde as alterações |
| Comando negado/não reconhecido | INFO "Não foi possível verificar" (ex.: usuário sem nível para o comando) |

A cada execução do `system`, se houver Huawei com a configuração não salva, também é gerado um HTML só com eles:
`config-nao-salva_health_AAAAMMDD_HHMMSS.html` (na mesma pasta dos relatórios; aparece no painel como
"Configuração não salva (Huawei)" e entra no `cleanup`). Sem nenhum equipamento nessa situação, o arquivo não é gerado.

Desligue com `general.check_saved_config: false` no `settings.yaml`. O `--dry-run` mostra o comando nos Huawei. A saída
bruta (que traz linhas da configuração) não é anexada ao relatório nem ao `--include-raw`; só o resultado.

---

## 2. Opções globais

Aceitas em qualquer comando, antes ou depois dele (exceto `--version`, que vem antes).

| Opção | Descrição | Padrão |
|---|---|---|
| `--settings ARQUIVO` | Arquivo de configurações | `config/settings.yaml` (ou `$NOC_TOOLKIT_SETTINGS`) |
| `--inventory ARQUIVO` | Arquivo de inventário | `inventory/devices.yaml` (ou `$NOC_TOOLKIT_INVENTORY`) |
| `-v`, `--verbose` | Mostra logs detalhados no console, inclusive o diálogo SSH com cada equipamento (o que foi enviado e lido, métodos de autenticação; senhas mascaradas). Use com `-d NOME` para diagnosticar um equipamento (o arquivo de log sempre é gravado) | desligado |
| `--lang IDIOMA` | Idioma dos relatórios (HTML, PDF, JSON de resumo), da saída da linha de comando e das mensagens desta execução: `pt_BR` ou `en`. Nas agendas, o campo `lang:` da tarefa faz o mesmo | `general.language` |
| `--version` | Mostra a versão e sai | — |
| `-h`, `--help` | Ajuda | — |

Exemplos:

```bash
noc-toolkit --version
noc-toolkit bgp -d BORDA-HW-01 -v                          # depurar um equipamento
noc-toolkit bgp --inventory inventory/lab.yaml             # outro inventário (ex.: laboratório)
noc-toolkit bgp --settings config/settings-noturno.yaml    # outro conjunto de limiares
noc-toolkit check-config --inventory inventory/lab.yaml    # validar o inventário de laboratório
```

---

## 3. Filtros de seleção de equipamentos

Valem para todos os comandos que acessam equipamentos (`bgp`, `bgp-discover`, `ospf-mpls`, `ospf-mpls-discover`, `system`, `environment` e `gpon`).

| Opção | Campo do inventário | Regra |
|---|---|---|
| `-d`, `--device NOME` | `name` | nome exato (sem diferenciar maiúsculas) |
| `-s`, `--site SITE` | `site` | valor exato (sem diferenciar maiúsculas) |
| `-r`, `--role FUNÇÃO` | `role` | valor exato (sem diferenciar maiúsculas) |
| `-t`, `--tag TAG` | `tags` (do equipamento, do grupo e de `defaults`, somadas) | o equipamento tem **pelo menos uma** das tags informadas |
| `-c`, `--credential PERFIL` | `credential` | perfil de credencial exato — os equipamentos que usam aquela senha |
| `-p`, `--platform PLAT` | `platform` (+ `series`) | `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom`, `extreme_exos`, `zte`, `nokia`, `fiberhome` ou plataforma+série: `huawei_ne`, `huawei_s`, `huawei_olt`, `huawei_ma5800`, `juniper_mx`, `juniper_qfx`, `juniper_ex`, `zte_c300`, `zte_c600`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom_olt` |

Como se combinam:

- **O mesmo filtro repetido** funciona como **OU**: `-d A -d B` pega A **ou** B.
- **Filtros diferentes** se somam como **E**: `-r borda -s Matriz` pega bordas **da** Matriz.
- **Sem filtro:** `bgp` roda em todo o inventário. `bgp-discover` exige `--all` para isso.

```bash
-d BORDA-HW-01                       # um equipamento
-d BORDA-HW-01 -d BORDA-JN-01        # dois equipamentos
-s Matriz                            # todos do site Matriz
-s Matriz -s "Filial Norte"          # dois sites (use aspas se tiver espaço)
-r borda                             # todos com role: borda
-r borda -r pe                       # bordas e PEs
-t transito                          # todos com a tag transito
-t transito -t ix                    # tag transito OU ix
-t regiao-sul                        # marcação importada pelo inventory-import (coluna tags)
-c legado                            # só os que usam o perfil de credencial "legado"
-t regiao-sul -c legado              # da região sul E com a senha legada
-p huawei                            # só Huawei
-p cisco_xe -p cisco_xr              # IOS-XE e IOS-XR
-p datacom -p extreme_exos           # Datacom DmOS e Extreme EXOS
-p huawei_s                          # só switches Huawei linha S
-p juniper_mx -p juniper_qfx         # roteadores MX e switches QFX
-p huawei_olt -p zte -p nokia        # OLTs Huawei, ZTE e Nokia
-p huawei                            # todos os Huawei (NE, S e sem série)
-r borda -p juniper                  # bordas Juniper
-t transito -s Matriz -p huawei      # trânsito, na Matriz, Huawei
```

> Para conferir a seleção antes de executar: `noc-toolkit bgp <filtros> --dry-run`.
>
> Equipamentos de plataforma que o módulo não suporta são **ignorados com aviso** (ex.: `datacom` e `extreme_exos` no `bgp`; OLTs `zte`, `nokia`, `fiberhome` e `huawei_olt` em todos os módulos exceto o `gpon`).

---

## 4. `bgp` — BGP Health Check

Conecta via SSH (somente `show`/`display`), coleta as sessões BGP, aplica as regras e gera um relatório HTML.

```
noc-toolkit bgp [filtros] [-w N] [-o DIR] [--json] [--include-raw] [--open] [--dry-run] [--demo] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON (base para histórico e relatório executivo) | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui no HTML (e no JSON) as saídas brutas de cada comando, em seções recolhíveis | desligado |
| `--open` | Abre o relatório no navegador ao terminar | desligado |
| `--dry-run` | Lista equipamentos, credencial e comandos que seriam usados, **sem conectar** | desligado |
| `--demo` | Usa dados fictícios embutidos (5 equipamentos, 1 inalcançável); não usa SSH nem inventário | desligado |
| `-q`, `--quiet` | Não mostra o progresso por equipamento | desligado |
| `--no-history` | Não compara nem grava o histórico entre execuções (ver [Histórico](#histórico-entre-execuções)) | histórico ligado |

Comandos executados nos equipamentos:

| Plataforma | Comandos |
|---|---|
| `huawei` | `display bgp peer` · `display bgp ipv6 peer` · `display bgp vpnv4 all peer` · `display bgp vpnv6 all peer` |
| `juniper` | `show bgp summary \| display xml` |
| `cisco_ios` / `cisco_xe` | `show bgp all summary` |
| `cisco_xr` | `show bgp all all summary` |
| `cisco_nxos` | `show bgp all summary vrf all` |

> `datacom` e `extreme_exos` não são suportados pelo `bgp` (ignorados com aviso).

> Para trocar os comandos: `modules.bgp.commands.<plataforma>` no `settings.yaml`, ou `bgp.commands` em um equipamento do inventário.

### Variações

```bash
# Execução geral
noc-toolkit bgp                                   # inventário inteiro
noc-toolkit bgp --open                            # e abre no navegador
noc-toolkit bgp -q --open                         # sem progresso, só o resultado

# Por seleção
noc-toolkit bgp -d BORDA-HW-01                    # um equipamento
noc-toolkit bgp -r borda                          # todas as bordas
noc-toolkit bgp -t transito -t ix                 # quem tem sessões de trânsito ou IX
noc-toolkit bgp -s Matriz -p huawei               # Huawei da Matriz

# Saídas
noc-toolkit bgp --json                            # HTML + JSON
noc-toolkit bgp -o /srv/relatorios/bgp            # outra pasta
noc-toolkit bgp -d PE-CSC-01 --include-raw        # anexa as saídas brutas (análise de incidente)
noc-toolkit bgp --json --include-raw              # JSON com saídas brutas (evidência)

# Desempenho
noc-toolkit bgp -w 30                             # mais conexões em paralelo (inventário grande)
noc-toolkit bgp -w 1 -d BORDA-JN-01               # sequencial (equipamento sensível/CPU alta)

# Sem acessar a rede
noc-toolkit bgp --dry-run                         # alvos e comandos
noc-toolkit bgp -r borda --dry-run                # confere um filtro
noc-toolkit bgp --demo --open                     # relatório de exemplo
noc-toolkit bgp --demo -p juniper                 # demo filtrado

# Histórico
noc-toolkit bgp --no-history -d BORDA-HW-01       # teste pontual sem afetar o histórico

# Diagnóstico
noc-toolkit bgp -d BORDA-HW-01 -v                 # logs detalhados no console
```

### Regras de avaliação

| Situação | Severidade |
|---|---|
| Sessão fora de Established (Idle, Active, Connect, OpenSent...) | CRÍTICO |
| Sessão derrubada por maximum-prefix (`PfxCt`) | CRÍTICO |
| Peer de `expected_peers` (status enabled) ausente no equipamento | CRÍTICO |
| Equipamento inalcançável, falha de autenticação, host key desconhecida | CRÍTICO |
| Uptime menor que `flap_threshold_minutes` (possível flap) | ALERTA |
| Established com 0 prefixos (sem `min_prefixes` definido) | ALERTA |
| Prefixos fora de `min_prefixes` / `max_prefixes` | ALERTA |
| OutQ maior que `max_out_queue` | ALERTA |
| AS remoto diferente de `remote_as` do inventário | ALERTA |
| Shutdown administrativo; comando/AF não suportado | INFO |
| Peer em `ignore_peers` | não avaliado (IGNORADO) |
| Peer com `status: disabled` | não alarma (DESABILITADO) |
| Peer sem descrição (configuração nem `expected_peers`), IPv4 e IPv6 — Huawei, Juniper, Cisco IOS/XE | INFO, uma por equipamento com a lista (`check_descriptions`) |

Com peers sem descrição, grava `bgp_health_<data>.descricoes.txt` ao lado do relatório: por equipamento, `bgp <AS>` (Huawei, com `ipv4-family`/`ipv6-family vpn-instance` nas VRFs), `router bgp <AS>` (Cisco IOS/XE, com `address-family ... vrf`) ou `set protocols bgp group <GRUPO> ...` (Juniper), um `peer/neighbor <IP> description <DESCRICAO>` por peer e o salvamento. Rascunho: o toolkit não aplica nada. `description_commands: false` desliga.

### Relatório HTML

- Status geral, cards de indicadores e tabela de ocorrências (crítico → alerta)
- Detalhe por equipamento: peer, descrição, AS, AF, VRF, estado, uptime, prefixos recebidos/aceitos, OutQ, flaps e observações
- Busca livre (peer, AS, descrição, VRF, equipamento), opção "somente sessões com problema" e botões expandir/recolher
- Tema claro/escuro automático e versão para impressão (Ctrl+P → PDF)
- **Algoritmos SSH negociados** (todos os módulos): troca de chaves, host key, cifra, MAC e versão do SSH de cada equipamento. Os que ainda dependem de **SHA-1** (`*-sha1`, `ssh-rsa`, `ssh-dss`, `hmac-sha1`) aparecem primeiro, com o selo **SHA-1** — são os que param de conectar quando o cliente SSH for atualizado. Também vai no JSON (`ssh` e `ssh_legacy` de cada equipamento)

---

## 5. `bgp-discover` — descoberta de peers

Coleta os peers IPv4, IPv6, VPNv4 e VPNv6 (inclusive de VPN-instance/VRF) e grava em `bgp.expected_peers` do `devices.yaml`.

```
noc-toolkit bgp-discover [filtros | --all] [--days N] [--dry-run] [--no-backup] [--demo] [-w N] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos). **Obrigatório** (ou `--all`) | — |
| `--all` | Autoriza rodar no inventário inteiro sem filtros | desligado |
| `--days N` | Dias sem conexão para marcar `disabled` | `modules.bgp.discover_disable_after_days` (30) |
| `--dry-run` | Coleta e mostra o que mudaria, **sem gravar** | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-AAAAMMDD_HHMMSS` | backup ligado |
| `--demo` | Usa dados fictícios e só imprime o YAML gerado (nunca grava) | desligado |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-q`, `--quiet` | Não mostra o progresso por equipamento | desligado |

### Regra de status

| Situação do peer | `status` |
|---|---|
| Established em qualquer AF | `enabled` |
| Down há **menos ou exatamente** N dias | `enabled` |
| Down há **mais** de N dias | `disabled` |
| Down com tempo desconhecido (ex.: Cisco `never`) | `enabled` (não dá para provar os N dias) |
| Entrada com `pin_status: true` | status atual **mantido** |

### Formato gravado

```yaml
    bgp:
      expected_peers:
        - address: 10.255.0.2            # IPv6 é gravado normalizado (minúsculo, comprimido)
          remote_as: 65000
          description: RR-01             # quando o equipamento informa (Juniper)
          afi: [ipv4, vpnv4, vpnv6]      # famílias em que o peer existe
          status: enabled
          discovery: Established (2026-12-06)
        - address: 2001:db8:cafe::2
          vrf: CLIENTE-CORP              # só aparece para peers de VPN-instance/VRF
          remote_as: 64512
          afi: [ipv6]
          status: disabled
          discovery: Idle há 45d 20h20m (2026-12-06)
```

### O que acontece em cada caso

| Caso | Resultado | Símbolo na saída |
|---|---|---|
| Peer novo | Adicionado ao final da lista | `+` |
| Peer existente (mesmo endereço + VRF) | Atualiza `remote_as`, `afi`, `status`, `discovery`; mantém os campos manuais | — |
| Status mudou | Atualizado | `~` |
| `pin_status: true` | Status não é alterado | `=` |
| No inventário mas não encontrado no equipamento | Mantido (remova à mão se foi desativado) | `?` |
| Equipamento inalcançável | Não é alterado | `FALHA` |

### Variações

```bash
# Pré-visualização (recomendado antes da primeira gravação)
noc-toolkit bgp-discover -d BORDA-HW-01 --dry-run
noc-toolkit bgp-discover -r borda --dry-run

# Gravar
noc-toolkit bgp-discover -d BORDA-HW-01                 # um equipamento
noc-toolkit bgp-discover -d BORDA-HW-01 -d BORDA-JN-01  # dois equipamentos
noc-toolkit bgp-discover -r borda                       # por função
noc-toolkit bgp-discover -t borda                       # por tag
noc-toolkit bgp-discover -s Matriz -p huawei            # Huawei da Matriz
noc-toolkit bgp-discover --all                          # inventário inteiro

# Limite de dias
noc-toolkit bgp-discover -r borda --days 45             # disabled só após 45 dias
noc-toolkit bgp-discover -r pe --days 7                 # mais agressivo para PEs

# Backup / exemplo
noc-toolkit bgp-discover -d BORDA-HW-01 --no-backup     # sem backup (use com git)
noc-toolkit bgp-discover --demo                         # YAML de exemplo, nada é gravado
noc-toolkit bgp-discover --demo -d BORDA-JN-01          # demo de um equipamento

# Outro inventário
noc-toolkit bgp-discover --all --inventory inventory/lab.yaml
```

Para desfazer uma gravação, restaure o backup:

```bash
ls inventory/devices.yaml.bak-*
cp inventory/devices.yaml.bak-20261206_214330 inventory/devices.yaml
```

### Limites

- **Juniper:** um peer down não informa a família nem a VRF no `show bgp summary`. Ele é gravado sem `afi` e como tabela global.
- **Huawei e Cisco:** o resumo não traz a descrição do peer; preencha `description` à mão. Ela é preservada nas próximas execuções.

---

## 6. `ospf-mpls` — IGP & MPLS Health Check

Um único comando verifica 10 **features**:

| Feature | O que verifica |
|---|---|
| `ospf` | Adjacências OSPFv2: estado, uptime, interface, área, papel (DR/BDR) |
| `ospfv3` | Adjacências OSPFv3 |
| `isis` | Adjacências IS-IS: estado, nível, interface, tempo desde a última mudança |
| `ldp` | **Sessões** LDP e **adjacências** LDP por interface, com sincronismo IGP↔LDP |
| `rsvp` | LSPs/túneis RSVP-TE de cabeceira: estado e uso de caminho de proteção |
| `sr` | SR-MPLS: prefix-SIDs presentes na tabela de rótulos |
| `srte` | SR-TE: policies (cor + endpoint) e o candidate path ativo |
| `vpls` | Serviços VPLS (VSI/VFI/bridge-domain/instância) e seus PWs |
| `vpws` | PWs ponto a ponto (l2vc, l2circuit, xconnect, l2transport) |
| `evpn` | EVPN: sessões BGP da família L2VPN-EVPN e instâncias EVPN (interfaces e ESI) |

Em todas elas o toolkit procura **quedas e flaps**: objeto fora do ar, uptime menor que o limiar, contador de transições (quando o equipamento informa) e o [histórico entre execuções](#histórico-entre-execuções).

```
noc-toolkit ospf-mpls [filtros] [-F FEATURE ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                      [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário |
| `-F`, `--feature FEATURE` | Verifica **só** estas features (repetível): `ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `srte`, `vpls`, `vpws`, `evpn` | as da plataforma/série |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 8 equipamentos (Huawei NE e S, Juniper MX e QFX, Cisco XE e XR, Datacom, Extreme) | desligado |
| `--no-history` | Não compara nem grava o histórico | histórico ligado |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Features por plataforma e série (padrão)

| Plataforma / série | ospf | ospfv3 | isis | ldp | rsvp | sr | srte | vpls | vpws | evpn |
|---|---|---|---|---|---|---|---|---|---|---|
| `huawei_ne` (NetEngine) / `huawei` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `huawei_s` (linha S / CloudEngine S) | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `juniper_mx` / `juniper` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `juniper_qfx` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ |
| `juniper_ex` | ✅ | ✅ | ✅ | — | — | — | — | — | — | — |
| `cisco_xe` / `cisco_xr` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `cisco_ios` | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `cisco_nxos` | ✅ | ✅ | ✅ | ✅ | — | — | — | — | — | — |
| `extreme_exos` | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ | ✅ | — |
| `datacom` | ✅ | — | — | ✅ | — | — | — | ✅ ⚠ | ✅ ⚠ | — |

⚠ = comando/formato ainda não validado em equipamento real. — = desligada por padrão: o recurso não existe na linha ou o comando não foi confirmado. Pode ser ligada (abaixo).

Uma feature não configurada no equipamento (ex.: sem IS-IS) aparece como INFO "comando não retornou dados" e não gera alarme.

**Mudar as features**, do mais específico ao mais geral:

```yaml
# inventário, por equipamento
  - name: SW-HW-S-01
    platform: huawei_s
    features: [ospf, ldp, vpls]

# settings.yaml, por plataforma ou plataforma_série
modules:
  ospf-mpls:
    features:
      huawei_s: [ospf, ldp, vpls, vpws]
      datacom: [ospf, ospfv3, ldp, vpls, vpws]
```

Na linha de comando, `-F` **restringe** as features da execução (ex.: `-F vpls -F vpws`).

### Comandos executados

| Plataforma | ospf | ospfv3 | isis | ldp (sessões / adjacências) |
|---|---|---|---|---|
| `huawei` | `display ospf peer` | `display ospfv3 peer` | `display isis peer` | `display mpls ldp session` / `display mpls ldp adjacency` |
| `juniper` | `show ospf neighbor extensive \| display xml` | `show ospf3 neighbor extensive \| display xml` | `show isis adjacency extensive \| display xml` | `show ldp session extensive \| display xml` / `show ldp neighbor \| display xml` |
| `cisco_ios` / `cisco_xe` | `show ip ospf neighbor detail` | `show ipv6 ospf neighbor detail` | `show clns neighbors detail` | `show mpls ldp neighbor` (adjacências pelas fontes de descoberta) |
| `cisco_xr` | `show ospf neighbor detail` | `show ospfv3 neighbor detail` | `show isis adjacency` | `show mpls ldp neighbor` |
| `cisco_nxos` | `show ip ospf neighbors detail` | `show ospfv3 neighbors detail` | `show isis adjacency` | `show mpls ldp neighbor` |
| `datacom` | `show ip ospf neighbor \| nomore` | `show ipv6 ospf neighbor \| nomore` ⚠ | `show isis neighbors \| nomore` ⚠ | `show mpls ldp neighbor \| nomore` |
| `extreme_exos` | `show ospf neighbor detail` | `show ospfv3 neighbor detail` | `show isis adjacency` ⚠ | `show mpls ldp peer` (sem adjacência por interface) |

| Plataforma | rsvp | sr | vpls | vpws |
|---|---|---|---|---|
| `huawei` | `display mpls te tunnel-interface` | `display segment-routing prefix mpls forwarding` | `display vsi verbose` | `display mpls l2vc` |
| `juniper` | `show mpls lsp ingress \| display xml` | `show route table inet.3` (rotas L-ISIS/L-OSPF) | `show vpls connections \| display xml` | `show l2circuit connections \| display xml` |
| `cisco_ios` / `cisco_xe` | `show mpls traffic-eng tunnels brief` | `show mpls forwarding-table` (rótulos no SRGB) | `show l2vpn vfi` | `show mpls l2transport vc detail` |
| `cisco_xr` | `show mpls traffic-eng tunnels brief` | `show isis segment-routing label table` | `show l2vpn bridge-domain` | `show l2vpn xconnect` |
| `cisco_nxos` | `show mpls traffic-eng tunnels brief` | — | — | — |
| `datacom` | `show mpls traffic-eng tunnels \| nomore` ⚠ | — | `show mpls l2vpn vpls-group \| nomore` ⚠ | `show mpls l2vpn vpws-group \| nomore` ⚠ |
| `extreme_exos` | `show mpls rsvp-te lsp` ⚠ | — | `show l2vpn vpls` | `show l2vpn vpws` |

| Plataforma | srte | evpn |
|---|---|---|
| `huawei` | `display sr-te policy` | `display bgp evpn peer` |
| `juniper` | `show spring-traffic-engineering lsp` | `show evpn instance extensive` |
| `cisco_ios` / `cisco_xe` | `show segment-routing traffic-eng policy all` | `show bgp l2vpn evpn summary` |
| `cisco_xr` | `show segment-routing traffic-eng policy` | `show bgp l2vpn evpn summary` |

No Junos o EVPN é verificado pelas **instâncias** (estado e interfaces); nos demais, pelas **sessões BGP EVPN**.

Huawei NE e linha S usam os mesmos comandos (VRP). Juniper MX, QFX e EX também (Junos). A série só muda as features padrão.

**Trocar comandos** (tipos: `ospf`, `ospfv3`, `isis`, `ldp`, `ldp_adj`, `te`, `sr`, `srte`, `vpls`, `vpws`, `evpn`):

```yaml
# settings.yaml, por plataforma
modules:
  ospf-mpls:
    commands:
      datacom:
        vpws: ["show mpls l2vpn vpws-group brief | nomore"]

# inventário, por equipamento
  - name: AGG-DM-01
    commands:
      vpls: ["show mpls l2vpn vpls-group detail | nomore"]
```

**Proteção contra falso OK:** se uma saída tiver dados (endereços IP) e o parser não reconhecer nada, o equipamento recebe um ALERTA "saída não reconhecida". Um layout inesperado nunca passa como "tudo certo".

### Variações

```bash
noc-toolkit ospf-mpls                                # inventário inteiro, features padrão
noc-toolkit ospf-mpls -r core --open                 # núcleo
noc-toolkit ospf-mpls -F ospf -F isis -F ldp         # só IGP e LDP
noc-toolkit ospf-mpls -F vpls -F vpws -r pe          # só L2VPN nos PEs
noc-toolkit ospf-mpls -F rsvp -F sr -F srte          # só engenharia de tráfego (RSVP-TE, SR, SR-TE)
noc-toolkit ospf-mpls -F evpn -p juniper_qfx         # EVPN nos QFX
noc-toolkit ospf-mpls -p huawei_s                    # switches Huawei linha S
noc-toolkit ospf-mpls -p juniper_qfx -F isis         # IS-IS dos QFX
noc-toolkit ospf-mpls -p datacom --include-raw       # Datacom com saídas brutas (validação)
noc-toolkit ospf-mpls -d CORE-HW-01 --json           # um equipamento, com JSON
noc-toolkit ospf-mpls --no-history -d PE-XR-01       # teste pontual sem afetar o histórico
noc-toolkit ospf-mpls --dry-run -p huawei_ne         # alvos e comandos, sem conectar
noc-toolkit ospf-mpls --demo --open                  # exemplo com 8 equipamentos
```

### Regras de avaliação

**IGP (OSPF, OSPFv3, IS-IS)**

| Situação | Severidade |
|---|---|
| OSPF em Init/ExStart/Exchange/Loading/Down/Attempt; IS-IS em Init/Initializing/Down (com dica de causa) | CRÍTICO |
| Vizinho de `expected_neighbors` ausente; menos adjacências que `min_neighbors` | CRÍTICO |
| Adjacência mais nova que `flap_threshold_minutes` (possível flap/queda) | ALERTA |
| Vizinho em interface diferente da `interface` esperada | ALERTA |
| Nenhum vizinho OSPF (com a feature `ospf` ativa) | ALERTA |
| 2-Way (normal entre DROthers); vira CRÍTICO com `two_way_is_ok: false` | INFO |

**LDP**

| Situação | Severidade |
|---|---|
| Sessão fora de Operational; peer de `ldp.expected_peers` ausente; `ldp.required` sem sessão | CRÍTICO |
| Sessão mais nova que `flap_threshold_minutes` | ALERTA |
| **OSPF Full sem sessão LDP com o mesmo router-id** | ALERTA |
| **Adjacência IGP (OSPF ou IS-IS) num enlace sem adjacência LDP** | ALERTA |

O sincronismo só é avaliado quando o equipamento tem LDP (ao menos uma sessão, ou `ldp.required: true`). Exceções vão em `ldp.sync_exclude` (router-ids) e `ldp.sync_exclude_interfaces`. A checagem por interface usa a adjacência LDP de cada enlace: `display mpls ldp adjacency` (Huawei), `show ldp neighbor` (Junos) ou as fontes de descoberta do `show mpls ldp neighbor` (Cisco e Datacom). Os nomes de interface são normalizados entre comandos (ex.: `GE0/3/1` = `GigabitEthernet0/3/1`, `Te0/0/0/0` = `TenGigE0/0/0/0`). No Huawei com o formato sem interface (`SN SourceAddr PeerID VrfID AdjAge RcvdHello Type`), o cruzamento é pelo **endereço do vizinho no enlace** (SourceAddr = endereço do vizinho OSPF); só adjacências locais (Type L) contam, e as marcadas com `*` (sendo removidas) não.

**RSVP-TE**

| Situação | Severidade |
|---|---|
| LSP/túnel de cabeceira down; LSP de `te.expected_lsps` ausente | CRÍTICO |
| LSP up no caminho de proteção (secundário/hot-standby): primário indisponível | ALERTA |
| LSP mais nova que `flap_threshold_minutes` (quando o equipamento informa) | ALERTA |
| Desativada administrativamente | INFO |

**SR-MPLS**

| Situação | Severidade |
|---|---|
| Prefixo de `sr.expected_prefixes` sem SID na tabela; `sr.required` sem nenhum SID | CRÍTICO |
| Menos prefixos com SID que `sr.min_prefixes` | ALERTA |

Nos Cisco IOS-XE, os prefixos SR são identificados pelo rótulo local dentro do SRGB (`modules.ospf-mpls.srgb`, padrão `[16000, 23999]`); ajuste o SRGB se o seu for outro.

**SR-TE**

| Situação | Severidade |
|---|---|
| Policy down; policy de `srte.expected_policies` ausente | CRÍTICO |
| Policy up num candidate path de **preferência menor** que a do melhor caminho configurado (caminho principal indisponível) | ALERTA |
| Policy mais nova que `flap_threshold_minutes` (quando o equipamento informa) | ALERTA |
| Desativada administrativamente | INFO |

**EVPN**

| Situação | Severidade |
|---|---|
| Sessão BGP EVPN fora de Established; instância EVPN down; item de `evpn.expected_instances` ausente | CRÍTICO |
| Instância **degradada** (parte das interfaces down) | ALERTA |
| Sessão mais nova que `flap_threshold_minutes` | ALERTA |

**VPLS / VPWS**

| Situação | Severidade |
|---|---|
| Serviço (VSI/VFI/bridge-domain) down; PW down; serviço de `l2vpn.expected_services` ausente | CRÍTICO |
| PW mais novo que `flap_threshold_minutes` (queda recente) | ALERTA |
| PW com `l2vpn_max_flaps` (padrão 5) ou mais transições para Up (Junos) | ALERTA |
| PW em standby (redundância) ou desativado administrativamente | INFO |

O uptime dos PWs vem de "last up time" (Huawei), "last-change" (Junos) e "last status change" (Cisco IOS/XE). Nas duas primeiras o valor é uma data, então **o relógio dos equipamentos precisa estar sincronizado (NTP)**.

### Configuração no inventário

```yaml
  - name: CORE-HW-01
    host: 10.255.0.1
    platform: huawei_ne
    features: [ospf, ospfv3, ldp, rsvp, sr, vpls, vpws]   # opcional
    ospf:
      min_neighbors: 3
      expected_neighbors:
        - {router_id: 10.255.0.2, description: CORE-JN-01, interface: Eth-Trunk1}
      ignore_neighbors: [10.255.0.200]
    ospfv3:
      expected_neighbors: [10.255.0.2]
    isis:
      expected_neighbors:
        - {system_id: CORE-JN-01, interface: et-0/0/48.0}   # system-id ou hostname
    ldp:
      required: true
      expected_peers: [{lsr_id: 10.255.0.2, description: CORE-JN-01}]
      sync_exclude: [10.255.0.90]
      sync_exclude_interfaces: [GE0/3/9]
    te:
      expected_lsps: [Tunnel1]
      ignore_lsps: [Tunnel99]
    sr:
      expected_prefixes: [10.255.0.2, 10.255.0.31]       # /32 implícito
      min_prefixes: 10
    srte:
      expected_policies:
        - {name: POL-PEXR-GOLD, color: 100, endpoint: 10.255.0.31}
      ignore_policies: [POL-LAB]
    l2vpn:
      expected_services: [VPLS-CLIENTE-A]
      ignore_services: [VPLS-LAB]
    evpn:
      expected_instances: [EVPN-DC-100, 10.255.0.2]   # instância (Junos) ou peer BGP EVPN
      ignore_instances: [EVPN-LAB]
```

Cada item de `expected_*` pode ser um texto simples ou um dicionário. Com `status: disabled`, o item continua documentado, mas sua ausência não gera alarme (é o que o [`ospf-mpls-discover`](#7-ospf-mpls-discover--descoberta-de-igp-mpls-e-serviços) grava para objetos fora do ar há muito tempo).

### Configuração no `settings.yaml`

```yaml
modules:
  ospf-mpls:
    flap_threshold_minutes: 60
    two_way_is_ok: true
    check_ldp_ospf_sync: true         # OSPF Full sem sessão LDP (router-id)
    check_ldp_interface_sync: true    # IGP sem adjacência LDP no enlace
    l2vpn_max_flaps: 5
    discover_disable_after_days: 30   # ospf-mpls-discover: dias fora do ar para disabled
    srgb: [16000, 23999]
    features: {}                      # ver "Mudar as features"
    commands: {}                      # ver "Trocar comandos"
```

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, adjacências IGP, sessões LDP, IGP sem LDP, LSPs TE, prefix-SIDs, SR-TE policies, PWs, EVPN, críticos e alertas.
- **Por equipamento:** features verificadas e uma seção para cada uma: adjacências IGP (com colunas **Sessão LDP** e **Adj. LDP**), sessões LDP com interfaces, LSPs RSVP-TE, prefix-SIDs SR, SR-TE policies, L2VPN (serviços e PWs, com uptime e flaps) e EVPN.
- A série aparece ao lado da plataforma (ex.: `huawei NE`, `juniper QFX`).

### Histórico entre execuções

Vale para `bgp` e `ospf-mpls`. Como a execução é manual, uma sessão que cai e volta entre duas verificações passaria despercebida. Por isso, a cada execução o toolkit grava o estado e o uptime de cada objeto (peer BGP, adjacência IGP, sessão LDP, LSP, SR-TE policy, serviço, PW e EVPN) em `state/history.json` (permissão 600). Na execução seguinte, compara:

| Situação desde a última verificação | Severidade |
|---|---|
| Estava ativo e o uptime atual é menor que o intervalo: **caiu e voltou** | ALERTA |
| Perfil de credencial do equipamento diferente do da execução anterior (vale para todos os módulos) | INFO + evento "credencial" |
| Contador de transições/flaps aumentou: **N novas quedas** | ALERTA |
| Estava ativo e **desapareceu** da saída | ALERTA |
| Estava inativo e agora está ativo: **recuperado** | INFO |

- **Equipamento inalcançável:** mantém o histórico anterior.
- **Desligar:** `--no-history` desliga para aquela execução, e `--demo` nunca usa histórico.
- **Pasta:** `general.state_dir` (padrão `state`).
- **Log de eventos:** cada queda, retorno, recuperação, equipamento inacessível e cada execução (com totais) é anexada a `state/events.jsonl` (permissão 600, uma linha JSON por evento; com `general.state_group: www-data`, permissão 640 e esse grupo, para o botão do executivo no painel ler sem ACL — o grupo vem da pasta `state/` com setgid ou do `chgrp` do próprio toolkit, se o usuário for membro do grupo; sem permissão para trocar, o log mostra o `sudo chgrp ... && sudo chmod 2750 ...` que resolve). É a base do [`executive-report`](#13-executive-report--relatório-executivo-de-quedas). O módulo `system` grava o registro da execução e os equipamentos inacessíveis. Desde a 1.28.0, os eventos com mais de `general.events_archive_days` dias (padrão 800; 0 = nunca) vão para `state/events_arquivo/AAAA-MM.jsonl.gz`. Nada é apagado: o executivo lê o arquivo do mês quando o período pedido chega lá.

---

## 7. `ospf-mpls-discover` — descoberta de IGP, MPLS e serviços

Mesma ideia do `bgp-discover`: coleta o que existe hoje no equipamento e grava no inventário como **esperado**. Depois disso, o `ospf-mpls` acusa qualquer item que **sumir**, mesmo que nunca tenha sido cadastrado à mão.

```
noc-toolkit ospf-mpls-discover [filtros | --all] [-F FEATURE ...] [--days N] [--dry-run] [--no-backup]
                               [--demo] [-w N] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos). **Obrigatório** um filtro ou `--all` | — |
| `--all` | Permite rodar em todo o inventário sem filtro | desligado |
| `-F`, `--feature FEATURE` | Descobre só estas features (repetível): `ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `srte`, `vpls`, `vpws`, `evpn` | as da plataforma/série |
| `--days N` | Dias fora do ar para gravar `status: disabled` | `discover_disable_after_days` (30) |
| `--dry-run` | Mostra o que mudaria, sem gravar | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-<data>` | backup ligado |
| `--demo` | Usa dados de exemplo e só exibe o YAML gerado | desligado |
| `-w`, `--workers N` | Conexões simultâneas | `general.workers` (10) |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### O que é gravado

| Feature | Seção / lista | Chave | Campos extras |
|---|---|---|---|
| `ospf` / `ospfv3` | `ospf.expected_neighbors` / `ospfv3.expected_neighbors` | `router_id` | `interface`, `description` |
| `isis` | `isis.expected_neighbors` | `system_id` | `interface` |
| `ldp` | `ldp.expected_peers` | `lsr_id` | `description` |
| `rsvp` | `te.expected_lsps` | `name` | `destination` |
| `sr` | `sr.expected_prefixes` | `prefix` | `label` |
| `srte` | `srte.expected_policies` | `name` | `color`, `endpoint` |
| `vpls` / `vpws` | `l2vpn.expected_services` | `name` | `type`, `peers` |
| `evpn` | `evpn.expected_instances` | `name` | `kind` (`instance` ou `bgp`) |

Todo item recebe `status` e `discovery` (estado + data da coleta):

```yaml
    srte:
      expected_policies:
        - name: POL-PEXR-GOLD
          color: 100
          endpoint: 10.255.0.31
          status: enabled
          discovery: Up (2026-12-06)
```

### Regras de mesclagem

- **Status:** `enabled`, exceto quando o equipamento informa há quanto tempo o objeto está fora do ar e isso passa de `--days`; aí vira `disabled`. Itens `disabled` não geram alarme de ausência.
- **Campos manuais** (`description`, `interface`, `min_prefixes`...) nunca são sobrescritos; só campos vazios são preenchidos.
- **`pin_status: true`** num item impede que o discover mude o `status` dele.
- Item que está no inventário e **não foi encontrado** no equipamento é mantido e listado com `?` no resumo.
- Comentários e a ordem do YAML são preservados; a gravação é atômica e, por padrão, com backup.
- Equipamento inalcançável não é alterado.

### Variações

```bash
noc-toolkit ospf-mpls-discover -r core --dry-run          # pré-visualização no núcleo
noc-toolkit ospf-mpls-discover -r core                    # grava
noc-toolkit ospf-mpls-discover -r pe -F vpls -F vpws      # só serviços L2VPN dos PEs
noc-toolkit ospf-mpls-discover -d PE-XR-01 -F srte -F evpn
noc-toolkit ospf-mpls-discover -p juniper_qfx --days 15
noc-toolkit ospf-mpls-discover --all --no-backup -q       # inventário inteiro, sem backup
noc-toolkit ospf-mpls-discover --demo -d CORE-HW-01       # exemplo, só exibe o YAML
```

---

## 8. `system` — System Health Check

Verifica a saúde do próprio equipamento: **CPU**, **memória**, **disco/flash**, **logs** recentes e **alarmes ativos**. Plataformas: Huawei (NE e linha S), Juniper (MX, QFX, EX), Cisco IOS, IOS-XE, IOS-XR, NX-OS e Datacom. Equipamentos `extreme_exos` são ignorados com aviso.

```
noc-toolkit system [filtros] [-C CHECK ...] [--hours H] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                   [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário |
| `-C`, `--check CHECK` | Verifica só estes itens (repetível): `cpu`, `memory`, `disk`, `logs`, `alarms` | todos |
| `--hours H` | Janela de análise dos logs, em horas | `log_window_hours` (24) |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 8 equipamentos (Huawei NE e S, Juniper MX, Cisco XR, XE e NX-OS, Datacom, 1 inalcançável) | desligado |
| `--no-history` | Não grava a execução em `state/events.jsonl` | gravação ligada |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Comandos executados

| Plataforma | CPU | Memória | Disco | Logs | Alarmes |
|---|---|---|---|---|---|
| `huawei` | `display cpu-usage` | `display memory-usage` | `dir` | `display logbuffer` | `display alarm active` |
| `juniper` | `show chassis routing-engine \| display xml` | (mesmo comando) | `show system storage \| display xml` | `show log messages \| last 300 \| no-more` | `show system alarms` e `show chassis alarms` |
| `cisco_ios` | `show processes cpu \| include CPU utilization` | `show processes memory \| include Processor` | `show file systems` | `show logging` | — |
| `cisco_xe` | `show processes cpu \| include CPU utilization` | `show processes memory \| include Processor` | `show file systems` | `show logging` | `show facility-alarm status` |
| `cisco_xr` | `show processes cpu \| include CPU utilization` | `show memory summary` | `show filesystem` | `show logging last 300` | `show alarms brief system active` |
| `cisco_nxos` | `show system resources` | (mesmo comando) | `dir bootflash:` | `show logging last 300` | — |
| `datacom` | `show system cpu` ⚠ | `show system memory` ⚠ | — | `show log \| nomore` ⚠ | — |

No Huawei, `display alarm active` é lido nos dois formatos: severidade por extenso numa linha (`Major`, `Minor`...) e o de colunas fixas com **Level numérico** (legenda `1:Critical 2:Major 3:Minor 4:Warning`) e data/hora e descrição quebradas em várias linhas — a descrição é remontada pela coluna e a data/hora vai entre colchetes no fim.

⚠ = formato ainda não validado em equipamento real (o parser é genérico). No Datacom, disco não é verificado: listar arquivos não é um comando `show`. Um comando que não existir na versão do equipamento vira INFO "comando não suportado"; uma saída com dados que nada reconheceu vira ALERTA "saída não reconhecida". Se o comando de logs estourar `ssh.read_timeout`, a coleta o interrompe (Ctrl-C ou, se o prompt não voltar, uma sessão nova), registra um ALERTA e segue com os demais itens.

**Permissão negada (todos os módulos):** com o login aceito, um comando que o equipamento nega por falta de permissão (`Error: ... permission`, `% ... authorization failed`) vira ALERTA "Sem permissão" com a resposta do equipamento, e a linha de progresso mostra quantos foram. Se todos forem negados, o equipamento sai como CRIT "Login aceito, mas sem permissão". `Unrecognized command` continua como comando não suportado, porque pode ser só a versão.

O bloqueio de comandos foi ampliado só o necessário: além de `show`/`display`, aceita `dir [caminho]` e até dois pipes de filtro (`| include`, `| match`, `| exclude`, `| except`, `| section`, `| last N`, `| no-more`, `| nomore`, `| display xml/json/set`). Pipes que gravam ou desviam saída (`save`, `redirect`, `tee`, `append`) continuam bloqueados.

### Plano de gerência (Telnet, HTTP/HTTPS, ACL de SSH e SNMP)

A cada execução do `system`, nos Huawei VRP (não OLT), Cisco IOS/IOS-XE e Juniper, o toolkit lê a configuração de
gerência com comandos só de leitura e avalia:

| Item | Resultado | Código (ajuste por equipamento) |
|---|---|---|
| Telnet habilitado (Huawei `telnet server enable`; Cisco `transport input telnet/all` na `line vty`; Juniper `system services telnet`) | **CRÍTICO** | `mgmt.telnet` |
| HTTP habilitado (Huawei `http server enable`; Cisco `ip http server`; Juniper `web-management http`) | **CRÍTICO** | `mgmt.http` |
| HTTPS habilitado (Huawei `http secure-server enable`; Cisco `ip http secure-server`; Juniper `web-management https`) | **CRÍTICO** | `mgmt.https` |
| Cisco `line vty` sem `transport input` (o padrão de IOS antigos aceita telnet) | ALERTA | `mgmt.telnet` |
| SSH/VTY sem ACL de origem (Huawei `acl N inbound` em todas as `user-interface vty` ou `ssh server acl`; Cisco `access-class N in` em todas as `line vty`; Juniper filtro de entrada na `lo0`) | ALERTA | `mgmt.ssh_acl` |
| SNMP sem ACL (Huawei `snmp-agent acl` ou `acl` em cada comunidade/grupo; Cisco ACL em cada `snmp-server community`/`group`; Juniper `clients` em cada comunidade ou filtro na `lo0`) | ALERTA | `mgmt.snmp_acl` |

| Plataforma | Comandos |
|---|---|
| `huawei` | `display current-configuration configuration user-interface`; `display current-configuration \| include ssh`, `... \| include telnet`, `... \| include http`, `... \| include snmp-agent` |
| `cisco_ios`, `cisco_xe` | `show running-config \| section line vty`, `show running-config \| include ip http`, `show running-config \| include snmp-server` |
| `juniper` | `show configuration system services \| display set`, `show configuration interfaces lo0 \| display set`, `show configuration snmp \| display set` |

As saídas ficam **fora** do `raw_outputs` (a configuração de SNMP tem as comunidades): não vão para o relatório, o
JSON nem o `--include-raw` — só o resultado (sim/não) e a linha de configuração sem segredos. O relatório ganha a
seção **"Plano de gerência"** com uma linha por equipamento. Comando não suportado vira INFO "não verificado".
`modules.system.check_management: false` desliga (ou `system: {check_management: false}` no equipamento). Para
aceitar o `| section` do IOS, o bloqueio de comandos passou a permitir esse filtro (só leitura).

**Ajustar a criticidade de um item num equipamento:** no painel web (Equipamentos → Gestão de equipamentos → editar → "Criticidade por item")
ou no `devices.yaml`, por código do catálogo ou pelo **assunto exato** da ocorrência:

```yaml
devices:
  - name: SW-01
    severity_overrides:
      mgmt.https: warning        # HTTPS liberado de propósito neste equipamento: vira ALERTA
      mgmt.snmp_acl: ok          # ok = sai da contagem (a ocorrência mostra o ajuste)
      "GE0/0/1": critical        # assunto exato de uma ocorrência (interface, peer, CPU...)
```

Níveis: `critical`, `warning`, `info`, `ok`. Vale para todos os módulos; a mensagem mostra "criticidade ajustada no
inventário: CRÍTICO → ALERTA". Códigos com nome: `mgmt.*` acima, `config.nao_salva`, `if.sem_descricao`,
`bgp.sem_descricao`.

**Trocar comandos** (tipos: `cpu`, `memory`, `disk`, `logs`, `alarms`):

```yaml
modules:
  system:
    commands:
      datacom:
        logs: ["show log last 300 | nomore"]
        alarms: ["show alarm"]
```

O tipo de cada comando personalizado é deduzido do texto (`alarm` → alarmes, `log` → logs, `dir`/`file system`/`storage` → disco, `cpu`, `memory`).

### Regras de avaliação

| Situação | Severidade |
|---|---|
| CPU ≥ `cpu_critical` (90%), memória ≥ `memory_critical` (90%), disco ≥ `disk_critical` (90%) | CRÍTICO |
| CPU ≥ `cpu_warning` (70%), memória ≥ `memory_warning` (80%), disco ≥ `disk_warning` (80%) | ALERTA |
| **Pico de CPU (Huawei "Max")** ≥ `cpu_peak_threshold` (padrão: `cpu_critical`, 90%) nas últimas `cpu_peak_critical_hours` (4h) | CRÍTICO |
| Pico de CPU nas últimas `cpu_peak_warning_hours` (24h) | ALERTA |
| Pico de CPU há mais de 24h, ou sem horário informado pelo equipamento | INFO |
| Evento de log com severidade 0–2 (emerg, alert, crit) na janela | CRÍTICO |
| `log_error_threshold` (20) ou mais eventos de severidade 3 (err) na janela | ALERTA |
| Evento de hardware no log (FAN, POWER, PSU, PEM, TEMP, OVERHEAT, VOLTAGE) | ALERTA |
| Reinício/recarga registrado no log (`SYS-5-RESTART`, cold/warm start...) | ALERTA |
| Alarme ativo Critical ou Major | CRÍTICO |
| Alarme ativo Minor ou Warning | ALERTA |
| Comando não suportado nesta versão | INFO |

**CPU nos Huawei:** a barra e os limites `cpu_warning`/`cpu_critical` usam o **uso atual** (`CPU Usage` no VRP5 e na
linha S, `System CPU Using Percentage` no VRP8/NE40E). O **pico** (`Max`) é avaliado à parte, pela idade: a hora do
pico (`Max CPU Usage Stat. Time`) é comparada com a hora da medição informada pelo próprio equipamento, então
diferença de fuso ou de relógio entre o servidor e o equipamento não altera o resultado. O relatório mostra o pico
abaixo da barra (`CPU · pico 98% há 2h10`) e o horário na ocorrência. Com o uso atual acima de `cpu_warning`, a
ocorrência e a coluna "Detalhe" trazem os **5 maiores consumidores do momento** (tabela `ServiceName / UseRate` do VRP8
ou `TaskName` do VRP5; tarefas ociosas como `VIDL` ficam de fora).

**Severidade dos logs:** Huawei (`%%01MOD/3/MNEMONIC`), Cisco (`%FAC-3-MNEMONIC`) e Datacom (`[error]`, `[warning]`...) informam a severidade na própria linha. O syslog do Junos não informa: o toolkit a deduz por palavras-chave (marcada com `*` no relatório) — *panic*, *crash*, *core dump* e falha de fonte/ventilador como crítico; *down*, *error*, *fail*, *timeout* como erro; *flap*, *threshold* como aviso.

**Janela:** só entram eventos das últimas `--hours` horas, pelo relógio do servidor. Se o relógio do equipamento estiver adiantado, a referência passa a ser o último evento do log. Logs sem ano (Junos, Cisco) assumem o ano corrente, com tratamento da virada de ano. **Mantenha NTP nos equipamentos.**

**Disco no Junos:** só os pontos de montagem úteis (`/`, `/var`, `/config`, `/tmp`, `/var/log`, com ou sem `/.mount`). Os pacotes somente leitura (sempre 100%) ficam de fora; ajuste com `junos_mounts` (lista de regex).

### Configuração

```yaml
# settings.yaml
modules:
  system:
    checks: [cpu, memory, disk, logs, alarms]
    cpu_warning: 70
    cpu_critical: 90
    cpu_peak_threshold:              # pico de CPU (Huawei "Max") avaliado a partir daqui (vazio = cpu_critical)
    cpu_peak_critical_hours: 4       # pico há até 4h = CRÍTICO
    cpu_peak_warning_hours: 24       # pico há até 24h = ALERTA; mais antigo = INFO
    memory_warning: 80
    memory_critical: 90
    disk_warning: 80
    disk_critical: 90
    log_window_hours: 24
    log_max_lines: 300
    log_error_threshold: 20
    log_reference: now              # now | latest (último evento do log como "agora")
    log_ignore:                     # regex; eventos descartados
      - "SSH_USER_LOGIN|SEC_LOGIN-5-LOGIN_SUCCESS"
    alarm_ignore:                   # texto ou regex
      - "Rescue configuration is not set"
      - "Autorecovery information needs to be saved"
    alarm_new_hours: 24             # alarme com menos de N horas aparece como NOVO
    junos_mounts: []
    commands: {}

# inventário, por equipamento (sobrescreve o settings)
  - name: AGG-HW-S-01
    platform: huawei_s
    system:
      cpu_warning: 60
      log_ignore: ["ARP_RATE_LIMIT"]
      expected_alarms:              # alarmes aceitos SÓ neste equipamento (aparecem como ESPERADO, sem alerta)
        - "IPU in the chassis is not full"
      alarm_ignore: ["optical module was not authorized"]   # somado à lista global (não a substitui)
```

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, maior uso de CPU, memória e disco (com equipamento e componente), alarmes ativos, eventos críticos no log, críticos e alertas.
- **Uso de recursos:** uma linha por equipamento com barras de CPU, memória e disco (maior valor), alarmes e contagem de eventos crit/err/warn na janela.
- **Por equipamento:** recursos por componente (RE, nó, partição), alarmes ativos (os ignorados aparecem como IGNORADO e os esperados do equipamento como ESPERADO), resumo dos logs por mnemônico e a lista dos eventos da janela.
- **Idade do alarme:** quando a saída traz data/hora (Huawei, nos dois formatos), a coluna **Desde** mostra o início e "há N dia(s)"; com menos de `alarm_new_hours` (24 h) aparece **novo**. A ocorrência diz "NOVO (menos de 24 h)" ou "ativo há N dia(s), desde DD/MM/AAAA".
- **Alarme esperado por equipamento:** `system.expected_alarms` no inventário (texto ou regex) — o alarme continua listado como ESPERADO, mas não gera alerta nem conta nos cards; o `alarm_ignore` do equipamento agora soma com o global.
- **Saída não reconhecida:** em "Saída bruta dos comandos não reconhecidos", cada comando tem **⬇ baixar amostra** — um `.txt` com o módulo, o equipamento (plataforma/linha), o comando, a data da coleta e a saída, pronto para enviar (funciona no relatório aberto do disco também; não aparece na impressão). Vale para System, Environment, GPON, BNG e CGNAT.

### Variações

```bash
noc-toolkit system                                   # inventário inteiro
noc-toolkit system -r core --open                    # núcleo
noc-toolkit system -C cpu -C memory -C disk          # só recursos (rápido)
noc-toolkit system -C logs --hours 4 -d PE-XR-01     # logs das últimas 4 horas
noc-toolkit system -C alarms -t borda                # só alarmes nas bordas
noc-toolkit system -p datacom --include-raw          # Datacom com saídas brutas (validação)
noc-toolkit system --dry-run -p juniper_mx           # alvos e comandos, sem conectar
noc-toolkit system --demo --open                     # exemplo
```

---

## 9. `environment` — Environment Health Check

Verifica o hardware e a camada física: **fontes**, **ventiladores**, **temperatura por sensor**, **módulos ópticos** (GBIC/SFP/SFP+/QSFP: Rx, Tx, temperatura, tensão e corrente) e **erros/CRC das interfaces**. Plataformas: Huawei (NE e linha S), Juniper (MX, QFX, EX), Cisco IOS, IOS-XE, IOS-XR, NX-OS, Datacom e Extreme EXOS.

```
noc-toolkit environment [filtros] [-C CHECK ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                        [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário |
| `-C`, `--check CHECK` | Verifica só estes itens (repetível): `power`, `fans`, `temperature`, `optics`, `errors` | todos |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 9 equipamentos (Huawei NE e S, Juniper MX, Cisco XR, XE e NX-OS, Datacom, Extreme, 1 inalcançável), com contadores "anteriores" simulados 4 horas antes | desligado |
| `--no-history` | Não compara com a execução anterior (erros/CRC viram só "acumulado") nem grava o histórico | gravação ligada |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Comandos executados

| Plataforma | Fontes / ventiladores / temperatura | Ópticos | Erros e CRC |
|---|---|---|---|
| `huawei_ne` / `huawei` | `display power`, `display fan`, `display temperature` | `display interface transceiver verbose` ⚠ | `display interface` |
| `huawei_s` | `display power`, `display fan`, `display temperature all` | `display transceiver verbose` | `display interface` |
| `juniper` (MX/QFX/EX) | `show chassis environment \| display xml` | `show interfaces diagnostics optics \| display xml` | `show interfaces statistics detail \| display xml` |
| `cisco_ios` / `cisco_xe` | `show environment all` | `show interfaces transceiver` | `show interfaces` |
| `cisco_xr` | `show environment power`, `show environment fan`, `show environment temperatures` | — (ver abaixo) | `show interfaces` |
| `cisco_nxos` | `show environment` | `show interface transceiver details` | `show interface` |
| `datacom` | `show environment \| nomore` ⚠ | `show interface transceivers \| nomore` ⚠ | `show interface statistics \| nomore` ⚠ |
| `extreme_exos` | `show power`, `show fans`, `show temperature` | `show ports transceiver information detail` | `show ports rxerrors no-refresh`, `show ports statistics no-refresh` |

⚠ = comando/formato ainda não validado em equipamento real; os parsers de tabela e de "chave : valor" são genéricos. **No IOS-XR** os ópticos são lidos por porta (`show controllers optics R/S/I/P`), sem comando único para todas; configure as portas desejadas em `modules.environment.commands.cisco_xr.optics`. **No NE40E**, se `display interface transceiver verbose` não existir na versão, use `display optical-module brief` (sem temperatura).

`display interface` / `show interfaces` geram saídas grandes em equipamentos com muitas interfaces; ajuste `ssh.read_timeout` se necessário.

**Trocar comandos** (tipos: `power`, `fans`, `temperature`, `optics`, `errors`; chave `huawei_s` vale para a linha S):

```yaml
modules:
  environment:
    commands:
      cisco_xr:
        optics: ["show controllers optics 0/0/0/0", "show controllers optics 0/0/0/1"]
      huawei:
        optics: ["display optical-module brief"]
```

### Regras de avaliação

**Fontes e ventiladores**

| Situação | Severidade |
|---|---|
| Falha (Failed, Faulty, Abnormal, Shutdown, rotação 0 rpm...) | CRÍTICO |
| Ausente (Absent, Empty, Not present) | `absent_severity` (ALERTA) |
| Estado de aviso (Minor, Warning, Degraded) | ALERTA |

**Temperatura por sensor:** usa os limiares do próprio equipamento quando a saída os informa (Huawei Minor/Major/Fatal ou Upper, NX-OS Minor/Major, IOS-XR Minor/Crit Hi, IOS-XE Minor/Critical, EXOS Max). Sem limiar informado (ex.: Junos), usa `temp_warning` (70 °C) e `temp_critical` (85 °C). Sensor em estado de falha é CRÍTICO.

**Módulos ópticos**

| Situação | Severidade |
|---|---|
| Rx, Tx ou temperatura além do **alarme** alto/baixo do próprio módulo (ou indicação `++`/`--`/`LOW ALARM` do equipamento) | CRÍTICO |
| Além do **aviso** alto/baixo do módulo (ou `+`/`-`) | ALERTA |
| Rx a menos de `rx_margin_db` (2 dB) do alarme baixo, sem outro alerta | ALERTA |
| Sem luz (Rx ≤ −30 dBm ou −Inf) | `no_light_severity` (ALERTA); INFO se a interface está desativada |
| Módulo sem limiares (ex.: Datacom): Rx ≤ `rx_low_warning` (−20) / `rx_low_critical` (−25); temperatura ≥ `optic_temp_warning` (70) / `optic_temp_critical` (80) | ALERTA / CRÍTICO |

Em módulos multi-lane (QSFP/100G) vale a **pior lane**.

**Erros e CRC** — os contadores são cumulativos, então o toolkit guarda os valores de cada interface física em `state/history.json` e compara com a execução seguinte:

| Situação | Severidade |
|---|---|
| CRCs novos desde a execução anterior ≥ `crc_critical` (1000) | CRÍTICO |
| CRCs novos ≥ `crc_warning` (1) | ALERTA |
| Taxa de erros no intervalo (erros ÷ pacotes) ≥ `error_rate_critical` (1e-3), com ao menos `min_errors` (10) erros | CRÍTICO |
| Taxa ≥ `error_rate_warning` (1e-5) | ALERTA |
| Primeira execução (ou `--no-history`): erros/CRC acumulados desde o último *clear counters* | INFO |
| Contador menor que o anterior (clear ou reboot) | INFO, nova base |
| Interface **up** sem descrição (físicas e agregados; fora loopback, Vlanif, gerência, subinterfaces — `description_exclude`) | ALERTA, uma por equipamento com a lista (`check_descriptions`) |

Com interfaces sem descrição, grava `environment_health_<data>.descricoes.txt` ao lado do relatório com os comandos de cada fabricante (`interface X` + `description <DESCRICAO>` no Huawei/Cisco/Datacom, `set interfaces X description` no Juniper, `configure ports X description-string` no Extreme) e o salvamento. Rascunho: o toolkit não aplica nada. `description_commands: false` desliga.

Interfaces lógicas e agregadas (Eth-Trunk, Port-channel, Bundle-Ether, ae, Vlanif, Loopback, subinterfaces...) ficam de fora: os erros aparecem nas portas físicas membro. Ajuste com `interface_exclude` (regex) e `ignore_interfaces`.

**Histórico:** fontes, ventiladores e ópticos entram no histórico entre execuções; fonte que falhou, ventilador que parou ou óptico que perdeu luz viram eventos de queda (categorias **Fonte**, **Ventilador** e **Óptico**) no [`executive-report`](#13-executive-report--relatório-executivo-de-quedas).

### Configuração

```yaml
# settings.yaml
modules:
  environment:
    checks: [power, fans, temperature, optics, errors]
    absent_severity: warning        # fonte/ventilador ausente: warning | critical | info
    ignore_components: []           # regex, ex.: ["PWR2"] (slot vazio de propósito)
    temp_warning: 70                # °C, sensores sem limiar informado
    temp_critical: 85
    optic_temp_warning: 70          # °C, módulo óptico sem limiar próprio
    optic_temp_critical: 80
    rx_low_warning: -20.0           # dBm, módulo óptico sem limiar próprio
    rx_low_critical: -25.0
    rx_margin_db: 2.0               # Rx perto do alarme baixo = ALERTA (0 desliga)
    no_light_severity: warning      # warning | critical | info
    ignore_interfaces: []           # regex (ópticos e contadores)
    crc_warning: 1                  # CRCs novos desde a última execução
    crc_critical: 1000
    error_rate_warning: 1.0e-5
    error_rate_critical: 1.0e-3
    min_errors: 10
    check_descriptions: true         # interfaces ativas sem descrição = ALERTA
    description_commands: true       # grava <relatório>.descricoes.txt com os comandos sugeridos
    # description_exclude: "^(LoopBack|Vlanif|MEth)|\\.\\d+$"   # regex: interfaces que não precisam de descrição
    # interface_exclude: "<regex>"  # padrão: interfaces lógicas/agregadas
    commands: {}

# inventário, por equipamento (sobrescreve o settings)
  - name: AGG-HW-S-01
    platform: huawei_s
    environment:
      ignore_components: ["PWR2"]          # uma fonte só, por projeto
      ignore_interfaces: ["GigabitEthernet0/0/2[0-4]"]   # portas de cliente sem fibra
      no_light_severity: info
```

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, fontes, ventiladores e sensores com problema (com a maior temperatura), ópticos fora da faixa (e quantos sem luz), interfaces com erros/CRC, críticos e alertas.
- **Ópticos fora da faixa ou com pouca margem** e **Interfaces com erros e CRC**: visão consolidada de todos os equipamentos, com a posição do Rx dentro da faixa do módulo, Δ CRC, Δ erros, taxa e intervalo.
- **Por equipamento:** fontes e ventiladores, temperatura por sensor (barra até o limiar crítico), todos os ópticos e todas as interfaces físicas.

### Variações

```bash
noc-toolkit environment                                  # inventário inteiro
noc-toolkit environment -r core --open                   # núcleo
noc-toolkit environment -C power -C fans -C temperature  # só hardware (rápido)
noc-toolkit environment -C optics -t borda               # só sinal óptico nas bordas
noc-toolkit environment -C errors -d PE-XR-01            # erros/CRC desde a última execução
noc-toolkit environment -p extreme_exos --include-raw    # EXOS com saídas brutas
noc-toolkit environment --dry-run -p huawei_s            # alvos e comandos, sem conectar
noc-toolkit environment --demo --open                    # exemplo
```

---

## 10. `gpon` — GPON Health Check

Verifica as OLTs GPON: **ONUs offline por PON** (com a causa: LOS, dying-gasp, offline), **PONs inteiras fora**, **falta de energia em região** e **sinal óptico ruim** das ONUs, separando o problema de um cliente do problema do feeder/splitter/porta da OLT.

Fabricantes: **Huawei** SmartAX (MA5600T, MA5800, EA5800), **ZTE** ZXA10 (C300/C320 e C600/C650), **Nokia** ISAM (7360 FX, 7342), **FiberHome** (AN5516 com firmware RP1000 ou superior e AN6000) e **Datacom** DmOS (DM4610/DM4612/DM4615).

```
noc-toolkit gpon [filtros] [-C status|signal ...] [--port PON ...] [-w N] [-o DIR] [--json] [--include-raw]
                 [--open] [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário (só as OLTs) |
| `-C`, `--check CHECK` | Verifica só `status` (ONUs offline) ou `signal` (sinal óptico); repetível | os dois |
| `--port PON` | Consulta só estas PONs (repetível; aceita faixa: `0/1/0-7`) | descobertas na coleta |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e os comandos da 1ª rodada, sem conectar | desligado |
| `--demo` | Dados fictícios: 7 OLTs (Huawei, ZTE C300 e C600, Nokia, FiberHome, Datacom, 1 inalcançável) | desligado |
| `--no-history` | Não compara nem grava o histórico (PON que caiu entre execuções) | gravação ligada |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Plataformas no inventário

| Equipamento | `platform` | Driver SSH |
|---|---|---|
| Huawei MA5600T / MA5800 / EA5800 | `huawei_olt` (ou `huawei` + `series: olt`) | Netmiko `huawei_smartax` |
| ZTE C300 / C320 | `zte_c300` (ou `zte`) | Netmiko `zte_zxros` |
| ZTE C600 / C650 / C620 | `zte_c600` | Netmiko `zte_zxros` |
| Nokia ISAM 7360 / 7342 | `nokia` | Netmiko `nokia_isam` |
| FiberHome AN5516 (RP1000+) | `fiberhome_an5000` (ou `fiberhome`) | próprio: entra em `enable` com a senha do login e envia `terminal length 0` |
| FiberHome AN6000 | `fiberhome_an6000` | próprio (idem) |
| Datacom DM4610 / DM4612 / DM4615 | `datacom_olt` (obrigatório: `datacom` sem série é switch/roteador) | próprio (DmOS) |

A OLT Huawei (`huawei_olt`) só é usada pelo `gpon`; os demais módulos a ignoram, pois a CLI SmartAX é diferente da VRP dos roteadores.

### Coleta em duas rodadas

1. **Rodada 1:** um comando global com todas as ONUs e o estado de cada uma.
2. **Rodada 2:** o toolkit lê as PONs que apareceram e consulta o sinal **por PON** (até `max_ports`, padrão 64). Com `ports:` no inventário ou `--port`, consulta só essas e não precisa da descoberta.

| Perfil | Rodada 1 (estado) | Rodada 2 (por PON: sinal) |
|---|---|---|
| Huawei | `display ont info 0 all` | `display ont info summary {port}` (estado, última queda e causa, Rx/Tx da ONU, distância) |
| ZTE C300 | `show gpon onu state` | `show pon power onu-rx gpon-olt_{port}`, `show pon power olt-rx gpon-olt_{port}` |
| ZTE C600 | `show gpon onu state` | `show pon power onu-rx gpon_olt-{port}`, `show pon power olt-rx gpon_olt-{port}` |
| Nokia | `show equipment ont status pon` (estado, Rx na OLT) | — (global: `show equipment ont optics`) |
| FiberHome AN5000 ⚠ | `show authorization slot all link all` (colunas `OST` e `Why`) | `show onu optical-info slot {slot} link {pon}` |
| FiberHome AN6000 ⚠ | `show onu state` | `show onu optical-info slot {slot} pon {pon}` |
| Datacom ⚠ | `show interface gpon brief \| nomore` (só descoberta) | `show interface gpon {port} onu \| nomore`, `show interface gpon {port} onu optical-info \| nomore` |

⚠ = comandos e formatos **ainda não validados em equipamento real**. O parser desses perfis é genérico: lê qualquer tabela com cabeçalho que tenha a coluna da ONU e de estado e/ou Rx (`ONU`/`ID`, `State`/`OST`/`Status`, `Rx`, `OLT Rx`, `Serial`, `Name`, `Why`/`Cause`). Rode com `--include-raw` no primeiro uso e ajuste os comandos se necessário. Na Huawei, `display ont info 0 all` cobre o frame 0; para outros frames, troque o comando.

Variáveis dos comandos por PON: `{port}` (porta completa), `{slot}` e `{pon}` (os dois últimos números), `{frame}` (o primeiro, em portas de três números).

**Trocar comandos** (tipos: `status`, `signal`, `status_port`, `signal_port`, `discovery`; perfis: `huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom`):

```yaml
modules:
  gpon:
    commands:
      fiberhome_an5000:                # exemplo: use os comandos "show" da sua versão
        status: ["show authorization slot all link all"]
        signal_port: ["show onu optical-info slot {slot} link {pon}"]
      huawei_olt:
        status: ["display ont info 0 all", "display ont info 1 all"]   # dois frames
```

### Regras de avaliação

**Por PON (estado)**

| Situação | Severidade |
|---|---|
| PON com 2+ ONUs ativas e **nenhuma online** | CRÍTICO — rompimento de fibra, splitter ou porta da OLT |
| `los_burst` (4) ou mais ONUs em **LOS**, ou metade da PON em LOS | CRÍTICO — rompimento/atenuação no feeder ou splitter |
| `dying_gasp_burst` (4) ou mais ONUs com **dying-gasp** | ALERTA — provável falta de energia na região |
| % de ONUs fora ≥ `pon_offline_pct_critical` (50%) / `pon_offline_pct_warning` (20%), com pelo menos `pon_min_onus` (4) ONUs ativas | CRÍTICO / ALERTA |

ONUs desativadas administrativamente não contam como fora.

**Sinal (só ONUs online)**

| Situação | Severidade |
|---|---|
| Rx na ONU ≤ `onu_rx_critical` (−28 dBm) / ≤ `onu_rx_warning` (−26 dBm) | marca a ONU como crítica / alerta |
| Rx na ONU ≥ `onu_rx_high` (−8 dBm) | alerta: saturação (ONU sem atenuação suficiente) |
| Rx na OLT ≤ `olt_rx_critical` (−30) / ≤ `olt_rx_warning` (−28) | crítica / alerta |
| `pon_bad_signal_pct` (30%) ou mais das ONUs da PON com sinal ruim | **CRÍTICO na PON** — sinal ruim generalizado: feeder, splitter ou módulo da porta da OLT |
| Algumas ONUs com sinal ruim | **ALERTA na PON**, com a pior ONU (problema de drop/cliente) |

As ocorrências são por PON, para não gerar milhares de linhas; a lista de ONUs com problema fica no detalhe de cada OLT (até `report_onu_limit`).

**Histórico:** cada PON entra no histórico entre execuções; PON que ficou sem ONU online vira queda (categoria **PON**) no [`executive-report`](#13-executive-report--relatório-executivo-de-quedas). A **mediana do Rx das ONUs** de cada PON também é gravada a cada execução, para a evolução do sinal no relatório executivo.

### Configuração

```yaml
# settings.yaml
modules:
  gpon:
    checks: [status, signal]
    ports: []                    # PONs fixas (vazio = descobre); aceita faixa "0/1/0-15"
    max_ports: 64
    onu_rx_warning: -26.0        # dBm (classe B+: sensibilidade da ONU ≈ −27/−28)
    onu_rx_critical: -28.0
    onu_rx_high: -8.0
    olt_rx_warning: -28.0
    olt_rx_critical: -30.0
    pon_min_onus: 4
    pon_offline_pct_warning: 20
    pon_offline_pct_critical: 50
    los_burst: 4
    dying_gasp_burst: 4
    pon_bad_signal_pct: 30
    ignore_onus: []              # regex sobre "porta:id", serial ou nome
    ignore_ports: []             # regex sobre a PON, ex.: ["^0/1/15$"] (PON de teste)
    report_onu_limit: 300
    commands: {}

# inventário
  - name: OLT-CENTRO-01
    host: 10.30.0.1
    platform: huawei_olt
    role: olt
    gpon:
      ports: ["0/1/0-15", "0/2/0-15"]
      onu_rx_warning: -25.0      # rede com orçamento óptico mais apertado
```

### Relatório HTML

- **Cards:** OLTs OK, inalcançáveis, PONs sem ONU online, PONs com problema, ONUs online, em LOS, com dying-gasp e com sinal ruim.
- **PONs:** todas as PONs de todas as OLTs, com barra de distribuição (online, dying-gasp, offline, LOS, desativada), % fora, mediana e pior Rx.
- **Por OLT:** ONUs fora do ar ou com sinal ruim: serial, nome, Rx/Tx da ONU, Rx na OLT, distância e última queda/causa, com busca por cliente.

### Variações

```bash
noc-toolkit gpon                                   # todas as OLTs
noc-toolkit gpon -r olt -s Matriz --open           # OLTs da Matriz
noc-toolkit gpon -C status                         # só ONUs offline (rápido, só a 1ª rodada)
noc-toolkit gpon -C signal -d OLT-CENTRO-01        # só sinal de uma OLT
noc-toolkit gpon -d OLT-CENTRO-01 --port 0/1/3     # uma PON
noc-toolkit gpon -p zte_c600 --port 1/1/1-4        # faixa de PONs nas C600
noc-toolkit gpon -p fiberhome --include-raw        # FiberHome com saídas brutas (validação)
noc-toolkit gpon --demo --open                     # exemplo
```

---

## 11. `bng` — BNG Health Check (com e sem CGNAT)

Verifica concentradores de assinantes **Huawei** (ME60, NE40E, NE8000 com BRAS — `huawei_ne`) e **Juniper MX** (subscriber management — `juniper_mx`): **assinantes online** (PPPoE, IPoE/DHCP, L2TP) e quedas bruscas, **pools de IP**, **servidores RADIUS**, **licenças** e, quando habilitado, **CGNAT**: pools NAT (endereços e portas), sessões NAT e placas de serviço.

```
noc-toolkit bng [filtros] [-C CHECK ...] [--cgnat] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) (ex.: `-r bng`) | todos os Huawei NE e Juniper MX marcados como BNG/CGNAT |
| `-C`, `--check CHECK` | Verifica só estes itens (repetível): `subscribers`, `pools`, `radius`, `license`, `cgnat` | todos |
| `--cgnat` | Verifica CGNAT também nos equipamentos sem `bng.cgnat: true` | só onde o inventário habilita |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 6 equipamentos (Huawei com e sem CGNAT, Juniper com CGNAT SPC3 e sem, CGNAT dedicado MS-MPC, 1 inalcançável) | desligado |
| `--no-history` | Não compara com a execução anterior (queda de assinantes/sessões) nem grava o histórico | gravação ligada |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Com e sem CGNAT (inventário)

O módulo só atende equipamentos `huawei`/`huawei_ne` e `juniper`/`juniper_mx` **marcados como BNG/CGNAT**: com a seção `bng:` no inventário, ou com função (`role`) ou tag `bng`, `bras`, `cgnat`, `nat` ou `cgn`. Roteadores de núcleo e borda são ignorados com aviso, sem receber comandos de BNG. O CGNAT é ligado **por equipamento**:

```yaml
  - name: BNG-CENTRO-01          # BNG Huawei sem CGNAT
    host: 10.20.0.2
    platform: huawei_ne
    role: bng

  - name: BNG-CENTRO-02          # BNG Huawei com CGNAT na própria caixa (placa CGN/VSU)
    host: 10.20.0.1
    platform: huawei_ne
    role: bng
    bng:
      cgnat: true

  - name: BNG-MX-01              # MX com assinantes e CGNAT em MX-SPC3 (interfaces vms-)
    host: 10.20.0.11
    platform: juniper_mx
    role: bng
    bng:
      cgnat: true
      cgnat_card: spc3           # ou msmpc (MS-MPC, interfaces ms-)

  - name: CGNAT-MX-01            # CGNAT dedicado: sem assinantes
    host: 10.20.0.21
    platform: juniper_mx
    role: cgnat
    bng:
      subscribers: false
      cgnat: true
      cgnat_card: msmpc
```

### Comandos executados

| Item | Huawei (ME60 / NE40E / NE8000) | Juniper MX |
|---|---|---|
| Assinantes | `display access-user online-total-number` | `show subscribers summary` (por estado e por tipo) |
| Pools de IP | `display ip pool` (formato em blocos do NE40 validado) | `show network-access address-assignment address-pools` ⚠ |
| Domínio / cadeia de pools | `display current-configuration configuration aaa \| exclude cipher` (domínios com `ip-pool` ou `ip-pool-group`, validado em NE40) + `display current-configuration \| include ip.pool` (membros de cada `ip pool-group`, validado em NE40) | `show configuration access address-assignment \| display set \| match link` (validado em MX204) |
| RADIUS | `display radius-server configuration` — nos dois formatos (template: `Primary-authentication-server ... [state: up]`; grupo: `Server-group-name` / `Authentication-server: IP:x Port:y ... [UP]`). Quando o equipamento para em **"Are you sure to display next [Y/N]"**, a coleta responde **y** e junta todas as páginas (qualquer outra pergunta [Y/N] recebe **n**); o histórico "Status changing" não conta como estado atual | `show network-access aaa radius-servers` |
| Licenças | `display license resource usage` | `show system license usage` |
| IPv6 — pool → prefixo | `display ipv6 pool NOME` (2ª rodada; sem leitura, liga pelo nome) ⚠ | — |
| IPv6 — rota do PD (opcional) | `display bgp ipv6 routing-table PREFIXO TAMANHO` (`ipv6_route_check: true`) ⚠ | — |
| Uso por domínio AAA | `display ip-pool pool-usage` e `display ipv6-pool pool-usage` (validados em NE40) | — |
| Online por domínio | `display access-user` (resumo validado em NE40; `domain_users: false` desliga) | — |
| IPv6 — assinantes | pilha IPv4 / IPv6 / Dual-stack na saída de `display access-user online-total-number` ⚠ | `show dhcpv6 server binding summary` (vínculos DHCPv6 *bound*) ⚠ |
| IPv6 — pools (NA / PD) | `display ipv6 pool` e `display ipv6 prefix` (listas, formato do NE40 validado) + `display ipv6 prefix NOME` por prefixo, numa 2ª rodada, para o uso ⚠ | linhas `inet6` de `show network-access address-assignment address-pools` ⚠ |
| CGNAT — pools NAT | `display nat address-group usage` ⚠ | SPC3: `show services nat source pool all` · MS-MPC: `show services nat pool detail` |
| CGNAT — sessões | `display nat session table size` ⚠ | `show services sessions count` |
| CGNAT — placas | `display nat instance` ⚠ | `show services service-sets summary` (CPU e memória por `vms-`/`ms-`) |

⚠ = comando/formato **ainda não validado em equipamento real**; os parsers procuram rótulos estáveis (Total, Used, Usage, "x/y", percentuais, IP + estado) em vez de posições fixas. Rode com `--include-raw` no primeiro uso. Um comando que não existir na versão vira INFO; saída com dados que nada reconheceu vira ALERTA "saída não reconhecida".

**Trocar comandos** (tipos: `subscribers`, `pools`, `radius`, `license`, `ipv6`, `nat_pools`, `sessions`, `cards`; perfis: `huawei`, `juniper`, `huawei_cgnat`, `juniper_cgnat_spc3`, `juniper_cgnat_msmpc`):

```yaml
modules:
  bng:
    commands:
      huawei:
        radius: ["display radius-server configuration template radius-rede"]
      huawei_cgnat:
        nat_pools: ["display nat address-group"]
```

### Regras de avaliação

**Assinantes**

| Situação | Severidade |
|---|---|
| Queda desde a execução anterior ≥ `drop_pct_critical` (30%) / `drop_pct_warning` (15%), com pelo menos `drop_min_subscribers` (200) antes | CRÍTICO / ALERTA — desconexão em massa |
| Menos assinantes que `min_subscribers` (se configurado) | CRÍTICO |
| Junos: sessões fora de ACTIVE (INIT, CONFIGURED, TERMINATING) ≥ `stuck_pct_warning` (5%) | ALERTA — RADIUS lento, pool cheio ou sessões presas |

**Pools, RADIUS e licença**

| Situação | Severidade |
|---|---|
| Pool de IP esgotado (100% ou nenhum livre) | CRÍTICO — novos assinantes não recebem IP |
| Pool de IP ≥ `pool_critical` (90%) / `pool_warning` (80%) | CRÍTICO / ALERTA |
| Todos os servidores RADIUS de um grupo/perfil down | CRÍTICO — novas autenticações falham |
| Parte dos servidores RADIUS down | ALERTA — grupo sem redundância |
| Licença (usuários BAS, `scale-subscriber`, sessões CGN...) ≥ `license_critical` (90%) / `license_warning` (80%) | CRÍTICO / ALERTA |

**Uso por domínio** (Huawei; o próprio equipamento soma os pools de cada domínio)

| Situação | Severidade |
|---|---|
| IPv4, IPv6 ND/RA ou IPv6 PD do domínio esgotado, ≥ `pool_critical`/`ipv6_pool_critical` (90%) ou ≥ `pool_warning`/`ipv6_pool_warning` (80%) | CRÍTICO / ALERTA |

| Pool, grupo, prefixo IPv6 ou domínio que casa com `captive_pools` (padrão `suspens`, `debito`, `bloque`) | sem alarme de capacidade (INFO acima de `pool_warning`); marcado "(cativo)". Os assinantes nesses domínios (ou endereços em uso nesses pools) aparecem como **suspensos/débito** |
| Servidor RADIUS down num template que nenhum domínio usa (`radius-server` no AAA) | INFO |
| Assinante online em domínio de `unexpected_domains` (padrão `default0`, `default1`) | ALERTA — usuário fora do domínio certo (delimitador, login no CPE, AAA) |
| `ip-pool-group` usado por domínio que não existe ou está vazio | ALERTA — assinantes do domínio ficam sem IPv4 |

Se uma versão do VRP listar usuário a usuário no `display access-user` (mais de 400 linhas sem o bloco por domínio), a saída é ignorada com INFO: desligue `domain_users`. O `display current-configuration | include ip.pool` varre a configuração inteira (~30 s num NE40): os membros dos grupos ficam em `state/bng_cache.json` e o comando só roda de novo depois de `pool_group_cache_hours` (padrão 6). Pools de um `ip-pool-group` são usados em sequência (o BNG esgota um antes de passar ao próximo): pool cheio com folga no grupo é INFO; quem alarma é o grupo. Domínios com os mesmos pools (mesmos números) aparecem numa linha só. Para não alarmar duas vezes, o domínio só alarma o que o grupo de pools (IPv4) ou o prefixo IPv6 ainda não cobre. O relatório mostra também os assinantes online por domínio (`display access-user`).

**IPv6** (rodam junto com `subscribers`/`pools`; `ipv6: false` desliga)

| Situação | Severidade |
|---|---|
| Queda dos assinantes com IPv6 ≥ `ipv6_drop_pct_critical` (50%) / `ipv6_drop_pct_warning` (20%), com pelo menos `ipv6_drop_min` (100) antes | CRÍTICO / ALERTA — "só o IPv6 caiu" quando o total ficou estável (DHCPv6/PD, RA ou rota IPv6; os clientes seguem em IPv4). Se os só-IPv4 subiram junto, a mensagem diz que os dual-stack estão reconectando sem IPv6 |
| IPv6 zerou com assinantes online | CRÍTICO |
| IPv6 caiu junto com a queda geral | INFO — o alarme de **Assinantes** já cobre |
| Assinantes **só com IPv6** (Huawei "IPv6 users", sem IPv4) acima de `ipv6_only_max` (0; -1 desliga) | ALERTA — falha na entrega do IPv4 (pool IPv4/CGNAT, RADIUS ou perfil do domínio) |
| IPv4 + IPv6 + Dual-stack diferente do total | INFO — rótulo de pilha não reconhecido |
| Parcela com IPv6 abaixo de `ipv6_min_share` (padrão 0 = não verifica) | ALERTA |
| Prefixo PD global fora da tabela BGP IPv6 do BNG (com `ipv6_route_check: true`) | ALERTA — o assinante recebe o prefixo, mas a volta do tráfego pode não chegar |
| Pool/prefixo IPv6 (NA ou PD) esgotado, ≥ `ipv6_pool_critical` (90%) / `ipv6_pool_warning` (80%) | CRÍTICO / ALERTA — novos clientes ficam sem prefixo IPv6 |

Huawei: as listas `display ipv6 pool`/`display ipv6 prefix` não trazem uso; o toolkit consulta `display ipv6 prefix NOME` para cada prefixo listado (até `ipv6_max_prefixes`, 32; `ipv6_prefix_detail: false` desliga; `ignore_pools` vale aqui). A capacidade é o total informado, ou livres + em uso (formato do NE40 validado), ou — só em PD — 2^(delegação − prefixo) (um /40 entregando /56 = 65.536). Huawei: "com IPv6" = IPv6 + Dual-stack. Juniper: o `show subscribers summary` não separa pilha, então conta os vínculos DHCPv6 (IPoE dual-stack e PD via PPPoE).

**CGNAT**

| Situação | Severidade |
|---|---|
| Pool NAT com endereços públicos ≥ `nat_pool_critical` (90%) / `nat_pool_warning` (80%) | CRÍTICO / ALERTA |
| Portas do pool NAT ≥ `nat_ports_critical` (90%) / `nat_ports_warning` (80%) | CRÍTICO / ALERTA — risco de falha de tradução |
| Placa/instância de serviço fora de operação | CRÍTICO |
| CPU da placa de serviço ≥ `card_cpu_critical` (90%) / `card_cpu_warning` (80%) | CRÍTICO / ALERTA |
| Queda de sessões NAT ≥ `nat_sessions_drop_pct` (40%) desde a execução anterior | CRÍTICO |
| Zero sessões NAT com assinantes online | CRÍTICO — CGNAT não está traduzindo |

**Histórico:** servidores RADIUS e placas de serviço CGNAT entram no histórico entre execuções (RADIUS que caiu, placa que sumiu viram eventos no [`executive-report`](#13-executive-report--relatório-executivo-de-quedas), categorias **RADIUS** e **CGNAT**). O total de assinantes e de sessões NAT de cada execução fica em `state/history.json` para a regra de queda, e também é gravado como métrica em `state/events.jsonl`.

### Configuração

```yaml
# settings.yaml
modules:
  bng:
    checks: [subscribers, pools, radius, license, cgnat]
    subscribers: true              # padrão; false no equipamento = só CGNAT
    cgnat: false                   # padrão; true no equipamento (bng.cgnat) liga o CGNAT
    cgnat_card: spc3               # Juniper: spc3 | msmpc
    drop_pct_warning: 15
    drop_pct_critical: 30
    drop_min_subscribers: 200
    min_subscribers: 0
    stuck_pct_warning: 5
    ipv6: true                     # comandos e regras de IPv6
    ipv6_drop_pct_warning: 20
    ipv6_drop_pct_critical: 50
    ipv6_drop_min: 100
    ipv6_min_share: 0              # % mínima de assinantes com IPv6 (0 = não verifica)
    ipv6_only_max: 0               # assinantes só com IPv6 acima disso = ALERTA (-1 desliga)
    domain_users: true             # Huawei: online por domínio (display access-user)
    pool_group_cache_hours: 6      # Huawei: reusa os membros dos ip-pool-group por N horas (0 = sempre lê)
    captive_pools: [suspens, debito, bloque]   # regex: pools/domínios de suspensão (sem alarme)
    unexpected_domains: [default0, default1]   # assinante online aqui = ALERTA
    ipv6_pool_warning: 80
    ipv6_pool_critical: 90
    ipv6_prefix_detail: true       # Huawei: consulta o uso de cada prefixo (display ipv6 prefix NOME)
    ipv6_max_prefixes: 32
    ipv6_pool_detail: true         # Huawei: display ipv6 pool NOME (prefixo de cada pool)
    ipv6_route_check: false        # Huawei: PD público precisa estar na BGP IPv6 do BNG
    ipv6_route_cmd: "display bgp ipv6 routing-table {address} {length}"
    pool_warning: 80
    pool_critical: 90
    license_warning: 80
    license_critical: 90
    nat_pool_warning: 80
    nat_pool_critical: 90
    nat_ports_warning: 80
    nat_ports_critical: 90
    card_cpu_warning: 80
    card_cpu_critical: 90
    nat_sessions_drop_pct: 40
    ignore_pools: []               # regex (pools de IP ou NAT)
    pool_group_auto: true          # agrupa pools pelo nome sem sufixo numérico (pool-x-01 + pool-x-02 → pool-x)
    pool_group_domain: true        # lê da configuração: Huawei domínio → pools; Juniper pools encadeados (link)
    pool_groups: {}                # grupos explícitos: {nome: [regex, ...]} — prioridade sobre o automático
    commands: {}
```

**Pools do mesmo domínio.** O assinante só fica sem IP quando *todos* os pools do domínio se esgotam. Por isso os pools
são avaliados também em grupo (capacidade, uso e livres somados):

- Grupo acima do limite → alerta/crítico do grupo.
- Pool individual crítico ou esgotado, mas grupo com folga → **alerta** no pool (não crítico), com a sugestão de
  conferir a ordem de uso dos pools no domínio.
- Grupo sem folga → o pool individual continua crítico.

Como os grupos são formados, em ordem de prioridade:

1. **Configurados** (`pool_groups`) — sempre valem.
2. **Pela configuração do equipamento** (desligue com `pool_group_domain: false`):
   - **Huawei — domínio:** lê a configuração AAA (`domain X` → `ip-pool Y`) e junta os pools de cada domínio. Domínios
     que usam exatamente os mesmos pools viram um grupo só (ex.: `pppoe-rede, pppoe-empresas`). Domínio com um pool só
     não vira grupo. O `| exclude cipher` tira da saída as linhas com senha de `local-user`.
   - **Juniper — pools encadeados (`link`):** `pool A link B` e `pool B link C` formam a cadeia `A → B → C`, que vira
     um grupo com o nome do primeiro pool (as linhas podem vir fora de ordem e com saltos). Numa cadeia, encher os
     pools em sequência é o funcionamento normal: **quem alarma é a cadeia** (uso somado), e os pools cheios aparecem
     só como INFO. No relatório, os pools da cadeia ficam recolhidos numa linha expansível. Sem `link`, nada muda.
   - Essas saídas de configuração nunca são anexadas ao relatório.
3. **Pelo nome** (`pool_group_auto`) — pools com o mesmo nome e sufixo numérico diferente. Fica desligado em
   equipamento com cadeias `link`: lá é o link que define os grupos.

Quando nem a configuração nem os nomes resolvem, declare os grupos no arquivo
`config/settings.yaml` (em `modules: bng:`) ou no equipamento, em `bng:`:

```yaml
bng:
  pool_groups:
    pppoe-cgnat: ["^pool-cgnat-pppoe-"]
    ipoe: ["^ipoe-", "^dhcp-pub$"]
```

**Endereços desabilitados.** No Huawei, `Disable` (endereços bloqueados no pool) é descontado da capacidade: o uso e os
livres refletem só o que pode ser entregue. O `Ratio` do equipamento usa o total bruto, por isso pode diferir.

**Saída não reconhecida.** Quando um comando devolve algo que o leitor não entende, o relatório já anexa a saída bruta
desse comando (até 150 linhas) no próprio equipamento — não precisa rodar de novo com `--include-raw`. Vale também para
os módulos `gpon`, `environment` e `system`.

Todas as chaves também podem ir no equipamento (`bng:` no inventário), por exemplo `min_subscribers: 5000` num BNG grande ou `pool_warning: 70` num pool apertado.

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, assinantes online (com a variação desde a execução anterior), assinantes com IPv6 (% do total), pools IPv6 com problema, assinantes por tipo (PPPoE, IPoE, DHCP, L2TP), pools com problema, servidores RADIUS down, sessões NAT e pools NAT com problema.
- **Visão por equipamento:** função (BNG, CGNAT ou os dois), assinantes e variação, assinantes com IPv6, pior pool de IP, RADIUS up/total, maior uso de licença, sessões NAT e pior pool NAT.
- **Por equipamento:** assinantes por tipo, estado e pilha (IPv4 / IPv6 / Dual-stack), pools IPv6 (NA / PD), grupos de pools (mesmo domínio), pools de IP (grupo, total, desabilitados, em uso, livres), servidores RADIUS por grupo, licenças, pools NAT (endereços e portas), placas de serviço (sessões, CPU, memória).

### Variações

```bash
noc-toolkit bng -r bng                          # todos os BNGs
noc-toolkit bng -r bng -r cgnat --open          # BNGs e CGNATs dedicados
noc-toolkit bng -d BNG-MX-01 -C subscribers     # só assinantes (rápido)
noc-toolkit bng -r bng -C radius                # só RADIUS
noc-toolkit bng -r bng -C ipv6                  # só IPv6 (assinantes e pools)
noc-toolkit bng -r bng --cgnat -C cgnat         # só CGNAT, inclusive onde o inventário não habilita
noc-toolkit bng -p huawei_ne --include-raw      # Huawei com saídas brutas (validação)
noc-toolkit bng --demo --open                   # exemplo
```

---

## 12. `cgnat` — CGNAT Health Check (A10, Juniper SRX, Hillstone, F5)

Verifica **equipamentos de CGNAT dedicados**: **A10 Thunder CGN** (ACOS), **Juniper SRX**, **Hillstone** (StoneOS) e **F5 BIG-IP** com CGNAT. Cobre **NAT dinâmico** (PAT/NAPT e PBA — bloco de portas alocado sob demanda) e **NAT fixo** (determinístico / Fixed-NAT / estático — cada assinante tem um bloco de portas pré-calculado): uso de portas e IPs dos pools, falhas de tradução, assinantes no limite de portas, uso do pool reserva, sessões e alta disponibilidade.

CGNAT em placa de roteador (Huawei CGN/VSU, Juniper MX com MS-MPC/SPC3) continua no módulo [`bng`](#11-bng--bng-health-check-com-e-sem-cgnat).

```
noc-toolkit cgnat [filtros] [-C CHECK ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                  [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) (ex.: `-r cgnat`, `-p a10`) | todos os A10, Hillstone, F5 e Juniper SRX |
| `-C`, `--check CHECK` | Verifica só estes itens (repetível): `pools`, `counters`, `sessions`, `ha` | todos |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, equipamentos expandidos) pelo Chromium/Chrome headless — veja o [`executive-report`](#13-executive-report--relatório-executivo-de-quedas) | desligado |
| `--pdf-only-problems` | PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (resumo e ocorrências completos; implica `--pdf`) — para anexar a chamados | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 6 equipamentos (2 A10 — um com Fixed-NAT e outro sem par de HA —, SRX em cluster com pool PBA e DetNAT, Hillstone, F5 com pools PBA e determinístico, 1 inalcançável) | desligado |
| `--no-history` | Não compara com a execução anterior (aumento dos contadores, failover) nem grava o histórico | gravação ligada |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Plataformas no inventário

| Equipamento | `platform` | Driver Netmiko |
|---|---|---|
| A10 Thunder CGN (ACOS) | `a10` (aliases `acos`, `thunder`) | `a10` |
| Juniper SRX | `juniper_srx` ou `juniper` + `series: srx` (alias `srx`) | `juniper_junos` |
| Hillstone SG / X-Series (StoneOS) | `hillstone` (alias `stoneos`) | `hillstone_stoneos` |
| F5 BIG-IP com CGNAT | `f5` (aliases `bigip`, `big-ip`) | `f5_tmsh` |

O SRX também passa a receber os módulos que já atendem Juniper (`bgp`, `ospf-mpls`, `system`, `environment`). A10, Hillstone e F5 só recebem o `cgnat`. No F5, o usuário pode cair direto no `tmsh` ou no bash (o toolkit entra com `tmsh -q`). A paginação é respondida durante a leitura: nenhuma preferência (`modify cli preference`) é alterada na conta.

**A10:** depois do login, o driver próprio (`A10AcosSSH`) entra no modo privilegiado com `enable` e responde a senha **em branco** (padrão do ACOS), necessário para os comandos `show`. Se o equipamento exigir senha de enable, informe-a no perfil de credencial com `enable_password_env: NOC_A10_ENABLE_PASSWORD` (variável no `.env`) ou `enable_password: login` (a mesma do login); sem isso — ou com a variável ausente/vazia — o enable é enviado **em branco**. Com autorização de comandos por TACACS, o A10 pode recusar o primeiro pedido ("% Command authorization failed"): o driver espera até 40 s e tenta o `enable` até 3 vezes; um `show` recusado dessa forma é repetido uma vez. Se o TACACS recusar sempre, o relatório avisa "comando não autorizado (TACACS)": libere `enable` e os `show` para o usuário do toolkit. O A10 aceita a senha só por *keyboard-interactive* e **descarta o primeiro pedido de autenticação de cada conexão** (leva ~15 s e recusa, qualquer método). Por isso, nos A10, o toolkit faz como o `ssh` do terminal: manda primeiro o pedido `none` (só pergunta os métodos aceitos), depois keyboard-interactive, e espera até 30 s pela autenticação. Nas outras plataformas, keyboard-interactive só entra se a senha for recusada. `ssh.keyboard_interactive: first` aplica a ordem do A10 a todos; `false` desliga.

### NAT dinâmico × NAT fixo

| | NAT dinâmico (PAT, PBA) | NAT fixo (determinístico, Fixed-NAT, estático) |
|---|---|---|
| Como funciona | portas ou blocos alocados sob demanda, do pool comum | cada assinante tem um bloco calculado pelo IP interno |
| O que esgota | o **pool** (portas ou blocos livres) | o **bloco do assinante** |
| Alarme principal | uso de portas/blocos do pool e falhas de porta indisponível | aumento de "porta indisponível" / "quota excedida" e uso do pool reserva |
| O que fazer | mais IPs no pool, bloco menor, timeout menor | mais portas por assinante (`ports-per-user` / `block-size`), pool reserva |

Como o módulo descobre o tipo de cada pool:

- **A10:** pools de `show cgnv6 nat pool statistics` e contadores de `show cgnv6 lsn statistics` são dinâmicos; os de `show cgnv6 fixed-nat statistics` são NAT fixo. Sem Fixed-NAT configurado, esse comando falha e o relatório só registra uma nota.
- **SRX:** pool com `Deterministic`/`Determ host range` é NAT fixo; com `Port block size` é PBA; sem bloco é PAT. As falhas de cada regra vão para o pool da ação da regra.
- **Hillstone:** o modo da regra SNAT (`static`/porta fixa = fixo; `dynamicport` = PAT).
- **F5:** o `mode` do pool em `show running-config ltm lsn-pool one-line` (`deterministic` = fixo; `pba` ou `napt` = dinâmico). Os membros dão o total de IPs, e com o `block-size` o módulo calcula a capacidade de blocos do PBA.

### Comandos executados

| Dado | A10 | Juniper SRX | Hillstone | F5 (tmsh) |
|---|---|---|---|---|
| Pools | `show cgnv6 nat pool statistics` ⚠ | `show security nat source pool all` ⚠ | `show snat resource` ⚠ | `show ltm lsn-pool raw` + `show running-config ltm lsn-pool one-line` ⚠ |
| Contadores | `show cgnv6 lsn statistics`, `show cgnv6 fixed-nat statistics` ⚠ | `show security nat source rule all` ⚠ | — | `show ltm lsn-pool failure-cause` ⚠ |
| Sessões | `show session brief` ⚠ | `show security flow session summary` ⚠ | `show session generic` ⚠ | — (traduções ativas por pool) |
| Alta disponibilidade | `show vrrp-a` ⚠ | `show chassis cluster status` ⚠ | `show ha group 0` ⚠ | `show sys failover` ⚠ |
| Configuração do NAT fixo | `show running-config \| include fixed-nat` (check `config`) ⚠ | — | — | — |
| Partições L3V | `show partition` (validado: TH3350 sem partições) + `active-partition NOME` e os comandos acima em cada partição ⚠ | — | — | — |

**Partições do A10 (L3V):** depois dos comandos no `shared`, o toolkit lista as partições (`show partition`) e, na mesma sessão SSH, entra em cada uma com `active-partition NOME` e repete as verificações (pools, contadores, sessões e HA). O `active-partition` só troca o contexto da CLI — não altera configuração; é o único comando fora de `show` aceito, e só para A10 e com nome de partição válido. No relatório, os itens das partições aparecem com o prefixo `PARTIÇÃO/` (ex.: `cgn-corp/pool-corp`, `HA cgn-res/vrid 0`), há a tabela **Partições (L3V)** por equipamento, e os contadores entram no histórico por partição. Partição sem acesso (inexistente ou sem permissão para o usuário) vira ALERTA "Partição NOME" e a coleta segue nas outras. O usuário do toolkit precisa de permissão para `active-partition` (no TACACS, libere o comando; com usuário local, perfil com acesso às partições).

⚠ Comandos tirados da documentação dos fabricantes. Os formatos de saída **ainda não foram validados em equipamento real**. Quando uma saída não é reconhecida, o relatório anexa a saída bruta: mande-a para ajustar o leitor. Para trocar um comando, use `modules.cgnat.commands` (ex.: `{a10: {sessions: ["show session"]}}`).

### Regras de avaliação

| Item | Regra | Severidade |
|---|---|---|
| Pool de NAT dinâmico | uso de portas/blocos ≥ `pool_ports_warning` / `pool_ports_critical` (80/90%) | alerta / crítico |
| Pool de NAT dinâmico sem dado de portas | uso de IPs ≥ `pool_ips_warning` / `pool_ips_critical` (90/100%) | alerta / crítico |
| Pool de NAT fixo | sem alarme de uso — avaliado pelos contadores | info |
| **A10 — falha de porta TCP ou UDP** (`port_fail_protocols`) | % dos pedidos de porta que falharam (indisponível ÷ alocadas + indisponível) no período desde a execução anterior — na 1ª leitura, o acumulado — **acima de** `port_fail_pct_critical` (15%), fixo ou dinâmico. Nesses protocolos, o aumento absoluto de "NAT Port Unavailable" deixa de alarmar | crítico |
| Falhas de tradução / porta indisponível (dinâmico; no A10, só os protocolos fora de `port_fail_protocols`) | aumento ≥ `failures_warning` (1) / `failures_critical` (1000) desde a execução anterior | alerta / crítico |
| Porta indisponível / quota excedida (NAT fixo) | mesmo limite de falhas — **assinante estourando o bloco fixo** | alerta / crítico |
| Assinantes no limite de portas (quota, dinâmico) | aumento ≥ `limit_warning` / `limit_critical` (100/5000) | alerta / crítico |
| Assinantes no limite agora (F5 "Active Clients Reached Limit") | valor atual ≥ `limit_warning` / `limit_critical` | alerta / crítico |
| Pool reserva (F5 backup members, SRX burst) | aumento ≥ `reserve_warning` (1) — blocos fixos insuficientes | alerta |
| Sessões | uso ≥ `sessions_warning` / `sessions_critical` (80/90%); falhas ao criar sessão aumentaram | alerta / crítico |
| HA | este equipamento ou o par fora de ativo/standby (lost, disabled, offline...) | crítico |
| HA | par não aparece (A10, SRX, Hillstone) ou falha de monitoramento (SRX) | alerta |
| HA | mudou de estado ou aumentou o failover count desde a execução anterior | alerta |

Os contadores são **acumulados** no equipamento. Por isso o módulo guarda a leitura de cada execução em `state/history.json` e alarma pelo **aumento** desde a anterior. Na primeira execução, o relatório mostra "1ª leitura". Se o contador diminuir (zerado ou equipamento reiniciado), conta a partir do zero. No F5, as causas de `failure-cause` (ex.: "No free port blocks available", "LSN pick took too long") entram na mensagem.

### Configuração

```yaml
modules:
  cgnat:
    checks: [pools, counters, sessions, ha, config]
    pool_ports_warning: 80
    pool_ports_critical: 90
    pool_ips_warning: 90
    pool_ips_critical: 100
    sessions_warning: 80
    sessions_critical: 90
    failures_warning: 1            # aumento de falhas desde a execução anterior
    failures_critical: 1000
    limit_warning: 100             # assinantes no limite de portas (quota)
    limit_critical: 5000
    reserve_warning: 1             # traduções no pool reserva (NAT fixo)
    ports_per_ip: 64512            # A10: portas por IP público (1024-65535)
    ignore_pools: []               # regex
    commands: {}                   # {a10: {pools: [...]}, juniper: {...}, hillstone: {...}, f5: {...}}
    port_fail_pct_critical: 15     # A10: % de falha de porta acima disso = CRÍTICO
    port_fail_protocols: [TCP, UDP]
    partitions: true               # A10: verifica também dentro das partições L3V
    partition_include: []          # regex: só estas partições (vazio = todas)
    partition_exclude: []          # regex: partições ignoradas
    max_partitions: 32
```

As mesmas chaves podem ir no equipamento, em `cgnat:`, no arquivo `inventory/devices.yaml`.

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, pools de NAT dinâmico com problema (e o maior uso), pools de NAT fixo, falhas de porta no NAT dinâmico e assinantes estourando o bloco no NAT fixo (desde a execução anterior), traduções no pool reserva, sessões e grupos de HA com problema.
- **Visão por equipamento:** tipos de NAT, pior pool dinâmico, falhas no período, uso de sessões e estado da HA.
- **Alocação de portas e sessões (A10):** por tipo de NAT e recurso (TCP, UDP, ICMP e **Sessões** — sessões novas recusadas pela cota do assinante: "Sessions User Quota Exceeded" ÷ (sessões criadas + recusadas)), portas alocadas e "porta indisponível" acumuladas e no período desde a execução anterior, e a **% dos pedidos de porta que falharam** (indisponível ÷ alocadas + indisponível; validado no TH3350). A % do período também entra na mensagem dos alarmes de "NAT Port Unavailable" e vai para o histórico (métrica `port_fail`) e para o executivo (seção "CGNAT — falhas de alocação de porta": atenção ≥ 5%, crítico ≥ 15%, subindo ≥ 3 pontos no período).
- **NAT fixo — configuração (A10):** cada regra `cgnv6 fixed-nat` com faixa inside, IPs inside, faixa NAT, IPs NAT, assinantes por IP NAT e **portas por assinante** (`ports-per-user` configurado ou, sem ele, ⌊`ports_per_ip` × IPs NAT ÷ IPs inside⌋), com o total de IPs NAT configurados × em uso e os assinantes ativos ("Active Subscribers Added − Removed").
- **NAT fixo — simulação de portas por assinante (A10):** para as portas atuais e ×2, ×4, ×8 (em cada regra, até `ports_per_ip`), quantos IPs NAT seriam necessários para toda a faixa inside e para os assinantes ativos agora, e quantos a mais do que os configurados. Não prevê a % de falhas — depende de quantas portas cada assinante usa; depois de uma mudança, a tendência da % no executivo mostra o efeito.
- **Por equipamento:** alta disponibilidade (estado local, par, failovers), partições L3V do A10 (pior pool, sessões e HA de cada partição), sessões, pools (tipo de NAT, modo, IPs, portas ou blocos, uso, assinantes, detalhe) e contadores (tipo, NAT, pool, acumulado, variação e explicação).

**Histórico e executivo:** os grupos de HA entram no histórico entre execuções (HA que caiu vira evento no `executive-report`). O uso de portas dos pools de NAT dinâmico é gravado como métrica e aparece na seção "Capacidade dos pools de IP" do executivo (tipo "CGNAT portas"), com a previsão de esgotamento.

### Variações

```bash
noc-toolkit cgnat                                # todos os CGNATs dedicados
noc-toolkit cgnat -p a10 --open                  # só A10
noc-toolkit cgnat -p juniper_srx -C ha           # só a HA dos SRX
noc-toolkit cgnat -r cgnat -C counters           # só falhas e limites (rápido)
noc-toolkit cgnat -p f5 --include-raw            # F5 com saídas brutas (validação)
noc-toolkit cgnat --demo --open                  # exemplo
```

---

## 13. `executive-report` — relatório executivo de quedas

Consolida o log de eventos (`state/events.jsonl`, gravado pelo `bgp`, `ospf-mpls`, `system`, `environment`, `gpon` e `bng`) num relatório para gestão: quantas quedas houve no período, quando, em quê, em quais equipamentos e quais objetos reincidem, além da **tendência de CPU e disco**, da **evolução do Rx por enlace**, dos **assinantes online por BNG** e da **capacidade dos pools de IP**. Não acessa a rede.

```
noc-toolkit executive-report [--days N | --since AAAA-MM-DD] [--until AAAA-MM-DD] [-m MÓDULO ...]
                             [-o DIR] [--json] [--pdf] [--pdf-title TEXTO] [--open] [--demo]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--days N` | Período em dias até hoje (inclusive) | 7 |
| `--since AAAA-MM-DD` | Início do período; substitui `--days` | — |
| `--until AAAA-MM-DD` | Fim do período | hoje |
| `-m`, `--module MÓDULO` | Só eventos destes módulos (repetível): `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`, `bng` | todos |
| `-o`, `--output-dir DIR` | Pasta do relatório | `general.output_dir` (`reports`) |
| `--json` | Também exporta os dados agregados em JSON | desligado |
| `--pdf` | Também gera o PDF (A4 paisagem, tema claro, pronto para anexar em e-mail) pelo Chromium/Chrome headless — `sudo apt install chromium`, ou indique o executável em `general.pdf_browser` | desligado |
| `--pdf-title` | Título no topo do PDF, ex.: `"Chamado 12345 - Operadora X"` — até 50 caracteres, sem `< > : " / \ \| ? *` (implica `--pdf`) | — |
| `--open` | Abre o relatório no navegador | desligado |
| `--demo` | Usa 14 dias de eventos fictícios | desligado |

### O que conta como queda

| Evento | Origem |
|---|---|
| **caiu** | Objeto estava ativo e agora está fora do ar |
| **caiu e voltou** | Uptime menor que o intervalo desde a última verificação |
| **novas quedas** | Contador de flaps aumentou (conta o incremento) |
| **desapareceu** | Objeto ativo sumiu da saída |
| **inacessível** | Equipamento não respondeu (SSH) |

*Recuperado*, *acessível* e as execuções aparecem na lista de eventos, mas não somam quedas.

### Conteúdo do relatório

- **Indicadores:** total de quedas com variação sobre o período anterior de mesmo tamanho, objetos afetados, equipamentos afetados, objetos reincidentes e verificações executadas.
- **Quedas por dia:** gráfico de barras (passe o mouse para ver o valor; "Ver dados" mostra a tabela).
- **Por categoria** (BGP, OSPF, IS-IS, LDP, TE, SR-TE, VPLS, VPWS, EVPN...), **por tipo de evento** e **top 10 equipamentos**.
- **Reincidentes:** objetos com 2 ou mais quedas no período (até 15).
- **Tendência de recursos (módulo `system`):** gráficos diários de CPU e disco com o **máximo** (equipamento mais carregado do dia) e a **média** da rede, linha do limite crítico, e uma tabela por equipamento com valor atual, máximo, variação no período, mini-gráfico de evolução e, para disco, a **previsão de quando chega a 90%** (regressão linear dos valores diários). Aparece quando há execuções do `system` no período.
- **Picos de CPU (≥ limite):** por equipamento, quantas ocorrências de CPU a partir de `cpu_peak_threshold` (padrão: `cpu_critical`, 90%) houve no período, a maior, o horário mais frequente e as últimas ocorrências com dia da semana, data e hora; mais um gráfico por hora do dia e a contagem por dia da semana. Duas fontes: o **pico** registrado pelo equipamento (Huawei `Max`, na hora do relógio dele, contado uma vez mesmo aparecendo em várias execuções) e as **medições** do toolkit com uso alto (hora da execução; a menos de 15 min de um pico do mesmo equipamento conta como o mesmo evento). Equipamento com 3+ ocorrências e metade ou mais na mesma hora é marcado como **padrão**. O "Max" do Huawei guarda só o maior valor desde o último reset: picos menores que ele, no meio do período, só entram se coincidirem com uma execução do `system`. O pico é gravado no histórico a partir da v0.46.0.
  - **Picos × quedas:** cada ocorrência recebe a etiqueta `↯` das quedas do mesmo equipamento (BGP, OSPF, IS-IS, LDP, TE, VPWS...) no mesmo horário. "Caiu e voltou" tem a hora estimada pelo uptime (`at`) e cruza a até **15 min** do pico (etiqueta cheia); "caiu" e "nova queda" só sabem que ocorreram entre a verificação anterior e a atual (`window_from` → `ts`) e cruzam quando essa janela tem até **2h** (etiqueta tracejada). A hora do pico vem do relógio do equipamento e a da queda do servidor: mantenha o NTP em dia. A coluna "Ocorrências" mostra quantos picos tiveram queda junto. Quedas gravadas antes da v0.47.0 não têm a janela e não cruzam.
- **Peers BGP que caem sempre no mesmo horário:** por peer (equipamento + sessão), o horário do dia com mais quedas a até ±45 min; aparece com 3+ quedas nesse horário e pelo menos metade das quedas do peer. Mostra o horário típico (mediana), quantas quedas no horário e no total, os dias da semana, as ocorrências e se houve **pico de CPU** no equipamento a até 15 min — sem pico, a causa tende a estar do outro lado. A hora da queda vem do "Up/Down" da sessão: "caiu e voltou" pela volta, e a partir da v0.48.0 também "caiu" (sessão ainda caída: Up/Down = tempo desde a queda); sem ela, usa o meio da janela entre verificações de até 2h ("aprox.").
- **Padronização — peers BGP e interfaces sem descrição (módulos `bgp` e `environment`):** total atual de peers BGP sem descrição e de interfaces ativas sem descrição, com a variação no período (**caindo**, **subindo**, **estável**), quantos equipamentos zeraram, a tabela **semana a semana** (valor no fim de cada semana e Δ para a anterior; semana incompleta marcada como parcial) e até 15 equipamentos com mais pendências (início, atual, Δ e mini-gráfico). Cada equipamento conta pela última medição até o dia — quem não rodou num dia mantém o valor anterior —, então uma execução filtrada por tag não parece queda. A contagem é gravada no histórico (`values.nodesc`) a partir da v0.51.0, só quando a descrição foi de fato verificada.
- **Quem consome CPU quando ela está alta:** por equipamento, quantas medições com CPU acima de `cpu_warning` trouxeram os maiores consumidores (gravados no histórico como `cpu_top` a partir da v0.47.0), o serviço que mais vezes ficou em 1º lugar e os 5 mais frequentes com o uso médio.
- **Evolução do Rx por enlace (módulos `environment` e `gpon`):** pior Rx do dia de cada óptico com luz e mediana do Rx das ONUs de cada PON. Para cada enlace: Rx no início e agora, variação (dB), tendência (dB/dia, regressão linear), margem até o limite e **em quantos dias chega ao limite** no ritmo atual. Situações: **no alarme** (já passou do limite), **atenção** (chega em até 30 dias ou margem < 2 dB), **degradando** (caiu 1 dB ou mais no período, ou piora de 0,1 dB/dia) e **estável**. Um gráfico mostra os 5 enlaces mais críticos. O limite é o alarme baixo do próprio módulo óptico ou, para PONs, o `onu_rx_warning`. É o que pega fibra/conector degradando **antes** de cair.
- **Assinantes online por BNG (módulo `bng`):** pico diário de assinantes de cada BNG, com pico atual, variação no período (absoluta e %), **licença de assinantes** (Huawei "BAS user"/`LME0BASUSR`, Junos `scale-subscriber`), uso da licença, **em quantos dias chega ao limite** (tendência do pico diário) e **maior queda entre duas verificações seguidas** (com horário). Situações, por prioridade: **no limite** (o pico alcançou a licença — novos assinantes recusados), **queda** (o pico caiu 10% ou mais no período), **instável** (caiu 30% ou mais entre duas verificações, mesmo que tenha voltado — RADIUS, uplink ou reinício derrubando sessões), **licença** (80% ou mais da licença, ou chega ao limite em até 60 dias — prazo pensado para a compra), **crescendo** (subiu 5% ou mais) e **estável**. Coluna **Com IPv6**: parcela dos assinantes com IPv6 na última leitura e variação no período em pontos percentuais (queda de 5 p.p. ou mais em destaque — DHCPv6/PD ou RA). Precisa que o `bng` rode com o check `license` (padrão). Fica logo acima da capacidade dos pools, para ver se o crescimento cabe nos endereços.
- **Capacidade dos pools de IP (módulo `bng`):** maior uso do dia de cada grupo de pools (mesmo domínio, somados) e de cada pool fora de grupo, descontando endereços desabilitados. Para cada um: uso no início e agora, variação (pontos percentuais), tendência (pontos/dia, regressão linear), livres e **em quantos dias esgota** no ritmo atual. Situações: **esgotado**, **crítico** (≥ 90%), **atenção** (≥ 80% ou esgota em até 30 dias), **crescendo** (subiu 5 pontos ou mais no período, ou 0,5 ponto/dia) e **estável**. Um gráfico mostra os 5 que mais preocupam.
- **Últimas verificações** e a **lista de eventos** (até 300, com filtro).

O relatório só é tão completo quanto a frequência das verificações: rode `bgp`, `ospf-mpls`, `system`, `environment` e `gpon` regularmente (ex.: no início de cada turno) para que as quedas entre execuções sejam capturadas.

### Variações

```bash
noc-toolkit executive-report --open                       # últimos 7 dias
noc-toolkit executive-report --days 30 --json             # mês, com JSON
noc-toolkit executive-report --days 7 --pdf               # semana, com PDF para e-mail
noc-toolkit executive-report --since 2026-11-01 --until 2026-11-30
noc-toolkit executive-report -m bgp --days 7              # só BGP
noc-toolkit executive-report -m ospf-mpls -m bgp -o /srv/relatorios
noc-toolkit executive-report --demo --open                # exemplo
```

Arquivo gerado: `reports/executivo_quedas_<início>-<fim>_<data-hora>.html` (e `.json` com `--json`, `.pdf` com `--pdf`). O PDF sai sempre no tema claro, em A4 paisagem, sem as tabelas "Ver dados" (os gráficos já mostram os valores); se nenhum Chromium/Chrome for encontrado, o HTML é gerado e o comando termina com erro explicando como instalar.

---

## 14. `inventory-import` — gerar o inventário a partir de um TXT

Cria ou atualiza o `devices.yaml` a partir de um arquivo texto (TXT/CSV) ou de uma **planilha Excel `.xlsx`** (1ª aba) com uma linha por equipamento: **nome, IP, plataforma, grupo, site, porta SSH, tags, credencial e jump host**. A porta fica gravada em cada equipamento (`port:`) e é a usada na conexão SSH por todos os módulos. As **tags** são marcações para rodar as verificações só naqueles equipamentos (`-t TAG`) — por exemplo os de uma senha específica ou de uma região.

```
noc-toolkit inventory-import ARQUIVO [--dry-run] [--no-backup] [--only-new] [--replace-tags] [--no-normalize-tags] [--skip-invalid]
                                     [--default-port N] [--delimiter auto|;|,|||tab|space] [--columns LISTA] [--jump-host NOME]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `ARQUIVO` | Arquivo TXT de entrada | — |
| `--dry-run` | Mostra o que mudaria e o YAML resultante, sem gravar | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-<data>` | backup ligado |
| `--only-new` | Só adiciona; equipamentos já cadastrados não são alterados (linhas só de marcação continuam valendo) | desligado |
| `--replace-tags` | Nos já cadastrados, substitui as tags pelas do arquivo | desligado (as tags do arquivo são **somadas** às existentes) |
| `--no-normalize-tags` | Grava as tags exatamente como estão no arquivo | desligado (grafia padrão: minúsculas, `_`, `.` e espaço viram `-` — `Regiao_Sul` → `regiao-sul`, com aviso) |
| `--skip-invalid` | Importa as linhas válidas mesmo se houver linhas com erro | desligado (qualquer erro cancela a gravação) |
| `--map-tag VELHA=NOVA` | Troca uma tag do arquivo por uma já existente no inventário, só nesta importação (repita para várias) | — |
| `--columns LISTA` | O que é cada coluna, em ordem, separado por vírgula: `nome`, `ip`, `plataforma`, `grupo`, `site`, `porta`, `funcao`, `tags`, `credencial`, `jump_host` ou `-` (ignorar). Uma 1ª linha com títulos que batem com os campos é pulada. Ex.: `--columns ip,nome,plataforma,-,tags` | cabeçalho ou ordem padrão |
| `--jump-host NOME` | Jump host (de `jump_hosts` no `settings.yaml`) gravado nas linhas que vierem sem a coluna `jump_host` preenchida — inclusive nas que só atualizam um já cadastrado; `direto` = sem jump host. Nome inexistente = erro, nada é gravado | — (vale o do grupo/padrão) |
| `--default-port N` | Porta SSH das linhas sem porta | 22 |
| `--delimiter SEP` | Separador das colunas | detecta: `;`, tabulação, `\|`, `,` ou espaços |
| `--no-hostkeys` | Não busca as host keys SSH dos importados depois de gravar (veja `hostkeys`) | busca, se `ssh.auto_hostkeys` |

O inventário de destino é o da opção global `--inventory` (padrão `inventory/devices.yaml`); se ele não existir, é criado (permissão 640).

### Formato do arquivo

```text
# nome          ip             plataforma        grupo    site             porta   tags                      credencial
BORDA-HW-01     10.255.0.1     huawei_ne         borda    Matriz           22      senha-legada+regiao-sul   legado
BORDA-JN-01     10.255.0.11    juniper_mx        borda    Matriz           2222
PE-XR-01        10.255.0.31    cisco_xr          pe       "Filial Sul"     22
SW-ACESSO-07    10.40.0.7      huawei_s          acesso   -                22022
OLT-NORTE-01    10.30.0.2      zte_c300          olt      "Filial Norte"
```

- **Ordem padrão das colunas:** nome, ip, plataforma, grupo, site, porta, tags, credencial (as duas últimas opcionais).
- **Tags:** uma ou mais marcações na mesma coluna, separadas por `+`, `,` ou espaço (com espaço, entre aspas): `senha-legada+regiao-sul`. Letras, números, `-`, `_`, `.` e `:`. Gravadas na **grafia padrão** (minúsculas; `_`, `.` e espaço viram `-`), para não surgirem variações como `Regiao_Sul` × `regiao-sul`; uma tag já existente em outra grafia não é duplicada. Filtro sem diferenciar maiúsculas.
- **Credencial:** nome do perfil em `credentials` do `settings.yaml` (o `check-config` avisa se não existir).
- **Cabeçalho opcional:** se a 1ª linha tiver os títulos, a ordem vem dele (ex.: `IP;Nome;Porta;Plataforma;Site;Grupo`). Títulos aceitos: `nome`/`name`/`hostname`, `ip`/`host`/`endereco`, `plataforma`/`platform`, `grupo`/`group`, `site`/`pop`, `porta`/`port`/`porta_ssh`, `tags`/`marcacao`, `credencial`/`credential` e `funcao`/`role`.
- **Separadores:** `;`, tabulação, `|`, `,` ou espaços. Com espaços, valores com espaço vão entre aspas (`"Filial Norte"`). Exportar uma planilha como CSV com `;` funciona direto.
- **Vazios:** grupo, site, porta, tags e credencial podem ficar vazios ou com `-`.
- **Sem a coluna porta:** sem cabeçalho, uma linha `nome ip plataforma grupo site tags [credencial]` também é aceita —
  o 6º valor que não é número e tem letras vira tags, a porta fica a padrão (22) e a prévia avisa quais linhas.
- **Tags novas** são criadas na hora (não há cadastro prévio de tags); depois aparecem no seletor de tags do painel.
  A saída (e a prévia do painel) lista as tags novas com quantos equipamentos e avisa com **≈** quando uma é parecida
  com uma que já existe (`regiaosul` ≈ `regiao-sul`) — corrija no arquivo antes de gravar.
- **Trocar tag nova por uma existente:** na prévia do painel, cada tag nova parecida com uma existente tem o botão
  **Usar <existente> no lugar de <nova>** — pede confirmação, vale só para esta importação (o arquivo não muda), pode
  ser desfeito antes de importar e fica na Auditoria. Na CLI: `--map-tag regiaosul=regiao-sul` (a tag de destino
  precisa existir no inventário; a saída sugere o comando para as parecidas).
- **Planilha `.xlsx`:** lida direto (1ª aba; fórmulas pelo valor calculado; até 5 MB). `.xls` antigo não: salve como
  `.xlsx` ou CSV.
- **No painel** (Equipamentos → Gestão de equipamentos → Importar), a prévia mostra cada coluna com 3 valores de exemplo e uma lista para
  escolher o que ela é (ou "ignorar") — útil para planilhas com títulos próprios ("Modelo", "Etiquetas") ou outra
  ordem. Marque se a 1ª linha é cabeçalho e clique em **Aplicar**.

### Marcar equipamentos já cadastrados (à mão ou por importação anterior)

Para só marcar quem já está no inventário, basta o nome e a marcação — IP e plataforma vazios. Nada mais do
equipamento é alterado (comentários e campos manuais ficam como estão):

```text
nome;tags;credencial
BORDA-HW-01;senha-legada;legado
SW-ACESSO-07;regiao-sul;
```

ou no formato posicional, com `-` nas colunas que não mudam: `SW-ACESSO-07 - - - - - regiao-sul`.
As tags são **somadas** às que o equipamento já tem (`--replace-tags` substitui). Nome que não está no inventário é
listado como "não cadastrado" e ignorado — para cadastrar, informe IP e plataforma.
- Linhas em branco e iniciadas por `#` são ignoradas; UTF-8 com ou sem BOM. Arquivo que não é UTF-8 é lido como Windows-1252 — o "CSV (separado por vírgulas)" do Excel em português — com aviso, e os acentos são preservados.
- **CSV de planilha:** com separador `;`, `,`, `|` ou tabulação, as aspas são respeitadas: `"Filial, Norte"` e `"regiao-sul,senha-nova"` ficam numa célula só (com `,` de separador, várias tags vão entre aspas ou com `+`).
- **Plataformas:** as mesmas do inventário (ver `-p` na [seção 3](#3-filtros-de-seleção-de-equipamentos)), inclusive com série: `huawei_ne`, `huawei_s`, `huawei_olt`, `juniper_mx`, `zte_c600`, `datacom_olt`...

Modelos: `inventory/devices.example.txt` (texto) e `inventory/devices.example.csv` (planilha: `nome;ip;plataforma;grupo;site;porta;tags;credencial`). Cópias em `inventory/*.txt` e `inventory/*.csv` ficam fora do git.

### Validação

| Verificação | Resultado |
|---|---|
| Nome ausente; IP ou plataforma ausente (só um dos dois); nome com espaço ou caractere inválido; nome repetido no arquivo | erro na linha |
| Tag ou perfil de credencial com caractere inválido; linha só com o nome, sem nada para marcar | erro na linha |
| IP inválido (IPv4/IPv6) ou hostname inválido | erro na linha |
| Plataforma ou série desconhecida | erro na linha |
| Porta fora de 1–65535 ou não numérica | erro na linha |
| Mesmo IP:porta em dois nomes | aviso |
| Colunas a mais | aviso (ignoradas) |

Com qualquer erro, **nada é gravado** e o comando sai com código 3, a menos que se use `--skip-invalid`. O arquivo gravado ainda é validado pelo mesmo carregador usado nas verificações.

### Como mescla com o inventário existente

- **Equipamento novo** (nome não existe): adicionado ao fim de `devices`, com `name`, `host`, `platform`, `port`, `group` e `site` (e `role`/`tags`/`credential` se vierem no arquivo).
- **Equipamento existente** (mesmo nome, sem diferenciar maiúsculas): atualiza só os campos do TXT que mudaram (`host`, `platform`, `port`, `group`, `site`...); campos manuais (`credential`, `bgp`, `ospf`, `gpon`, `system`...) e comentários são mantidos. Campo novo entra no lugar lógico (ex.: `port` logo após `platform`).
- **Grupo que não existe** em `groups`: é criado com `role` e `tags` iguais ao nome do grupo (ajuste depois, se quiser).
- Equipamentos do inventário que **não estão** no TXT não são removidos.
- Rodar de novo com o mesmo arquivo não muda nada (idempotente). Gravação atômica, com backup.

Resultado no terminal: `+` adicionado, `~` atualizado (com o antes → depois), `=` sem alteração.

### Porta SSH

A porta vem de `port:` no equipamento; sem ela, do grupo ou de `defaults.port` (22). Todos os módulos e os comandos `*-discover` conectam nessa porta. No `--dry-run` dos módulos, equipamentos fora da 22 aparecem como `IP:porta`. Porta fora de 1–65535 no inventário é recusada ao carregar.

### Variações

```bash
noc-toolkit inventory-import inventory/equipamentos.txt --dry-run      # prévia
noc-toolkit inventory-import inventory/equipamentos.txt                # grava (com backup)
noc-toolkit inventory-import planilha.csv --delimiter ";"              # CSV exportado do Excel
noc-toolkit inventory-import olts.txt --default-port 2222              # porta padrão diferente
noc-toolkit inventory-import novos.txt --only-new                      # não mexe nos existentes
noc-toolkit inventory-import lista.txt --skip-invalid                  # ignora linhas com erro
noc-toolkit inventory-import marcar.txt                                # só marca os já cadastrados (nome;tags)
noc-toolkit inventory-import marcar.txt --replace-tags                 # substitui as tags em vez de somar
noc-toolkit system -t regiao-sul                                       # depois: roda só nos marcados
noc-toolkit --inventory /opt/noc/inventory/devices.yaml inventory-import lista.txt
```

### `tag-rename` — trocar ou corrigir uma tag em todo o inventário

```
noc-toolkit tag-rename ANTIGA NOVA [--exact] [--dry-run] [--no-backup]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `ANTIGA` (`old`) | Tag a trocar. Pega **todas as grafias parecidas** (`Regiao_Sul`, `REGIAO.SUL`, `regiao-sul`) | — |
| `NOVA` (`new`) | Tag que fica no lugar (letras, números, `-`, `_`, `.`, `:`) | — |
| `--exact` | Só a grafia exata de `ANTIGA` (sem diferenciar maiúsculas) | desligado |
| `--dry-run` | Mostra o antes → depois de cada ponto, sem gravar | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-<data>` | backup ligado |

Troca em `defaults`, em cada grupo de `groups` e em cada equipamento, sem duplicar (se o equipamento já tinha a
`NOVA`, fica uma só). Comentários, ordem e estilo das listas são mantidos. Se nada casar, não grava e sai com código 3.
O `check-config` já sugere o comando quando acha tags parecidas.

```bash
noc-toolkit tag-rename Regiao_Sul regiao-sul --dry-run    # prévia
noc-toolkit tag-rename Regiao_Sul regiao-sul              # unifica as grafias
noc-toolkit tag-rename regiao-sul sul                     # renomeia a marcação
```

### `tag-fix` — separar tags juntadas no `devices.yaml`

```
noc-toolkit tag-fix [--normalize] [--dry-run] [--no-backup]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--normalize` | Também grava na grafia padrão (minúsculas; `_`, `.` e espaço viram `-`) | desligado |
| `--dry-run` | Mostra o antes → depois de cada ponto, sem gravar | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-<data>` | backup ligado |

Corrige as tags que o `check-config` aponta como juntadas, em `defaults`, `groups` e equipamentos:
`tags: [a+b]`, `tags: a, b` (texto sem colchetes) e `tags: [a b]` viram `tags: [a, b]`. Separa em `+`, `,`, `;`, `|`
e espaço; não duplica; mantém comentários, a ordem e o estilo das listas. Sem nada para corrigir, não grava.
Atenção ao espaço: `[regiao sul]` vira `[regiao, sul]` — se era uma tag só, depois rode
`noc-toolkit tag-remove sul --exact` e `noc-toolkit tag-rename regiao regiao-sul --exact`, ou corrija antes no arquivo.

```bash
noc-toolkit tag-fix --dry-run      # prévia
noc-toolkit tag-fix                # grava (com backup)
noc-toolkit check-config           # confere: sem avisos de tag juntada
```

### `tag-remove` — tirar uma tag de todo o inventário

```
noc-toolkit tag-remove TAG [--exact] [--dry-run] [--no-backup]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `TAG` (`tag`) | Tag a remover — com todas as grafias parecidas | — |
| `--exact` | Só a grafia exata | desligado |
| `--dry-run` | Mostra o antes → depois, sem gravar | desligado |
| `--no-backup` | Não cria `devices.yaml.bak-<data>` | backup ligado |

Remove de `defaults`, `groups` e equipamentos; a lista que fica vazia sai do arquivo. Comentários mantidos. Se a tag
não existir, não grava e sai com código 3.

```bash
noc-toolkit tag-remove senha-legada --dry-run    # prévia
noc-toolkit tag-remove senha-legada              # depois da troca de senha, desmarca todos
```

---

## 15. `cleanup` — apagar relatórios antigos

Apaga da pasta de relatórios os arquivos gerados pelo toolkit — HTML, PDF e JSON — com mais de N dias. A data vem do nome do arquivo (`<módulo>_health_AAAAMMDD_HHMMSS…`, `executivo_quedas_…`); qualquer outro arquivo da pasta é ignorado. Não acessa a rede nem o histórico (`state/`).

```
noc-toolkit cleanup [--keep-days N] [--demo-days N] [-o DIR] [--dry-run] [--no-archive] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--keep-days` | Mantém os relatórios dos últimos N dias (mínimo 1) | `general.keep_days` ou 90 |
| `--demo-days` | Prazo para relatórios de demonstração (`_DEMO`) | `general.keep_demo_days` ou igual a `--keep-days` |
| `-o`, `--output-dir` | Pasta dos relatórios | `general.output_dir` |
| `--dry-run` | Só lista o que seria apagado | desligado |
| `--no-archive` | Apaga sem passar pelo arquivo mensal. Sem ela, com `general.archive_after_days` > 0, os relatórios além do prazo vão antes para `reports/arquivo/` (veja `reports-archive`) e só o que não é do toolkit fica para a limpeza | desligado |
| `-q`, `--quiet` | Só a linha de resumo, sem a lista de arquivos | desligado |

```bash
noc-toolkit cleanup --dry-run                     # o que sairia com o padrão (90 dias)
noc-toolkit cleanup --keep-days 60 --demo-days 3  # 60 dias; demonstrações só 3
```

Para rodar todo dia, no crontab do usuário do toolkit: `30 3 * * * /opt/noc-toolkit/.venv/bin/noc-toolkit cleanup -q`. Código de saída 3 se algum arquivo não puder ser apagado (permissão).

### `reports-archive` — arquivo mensal dos relatórios antigos

Move os relatórios do toolkit (HTML, PDF, JSON e as sugestões `.descricoes.txt`) com **mais de N dias** para `reports/arquivo/`, um conjunto por mês:

- `AAAA-MM.tar.gz` — os arquivos originais do mês, compactados (nada se perde; baixe em **Relatórios → Arquivo mensal**, só quem vê todos os módulos);
- `AAAA-MM.resumo.json` — as ocorrências (crítico/alerta) de cada relatório de módulo do mês. Os **Totais do servidor** continuam contando esse histórico (problemas, evolução, primeira/última vez) sem reabrir os HTML; na lista de problemas, o que só aparece em relatório arquivado mostra "arquivado AAAA-MM" no lugar do link.

Os originais só são apagados depois que o `.tar.gz` e o resumo foram gravados e conferidos; rodar de novo acrescenta ao mês (não duplica). O **painel faz isso sozinho uma vez por dia** (5 min depois de subir e a cada 24 h) com o prazo `general.archive_after_days` (padrão **90**; `0` desliga), e o `cleanup` arquiva antes de apagar. Auditoria do painel: `relatorios-arquivados`, `baixar-arquivo-mensal`.

```
noc-toolkit reports-archive [--days N] [-o DIR] [--dry-run]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--days` | Arquiva os relatórios com mais de N dias (mínimo 1) | `general.archive_after_days` ou 90 |
| `-o`, `--output-dir` | Pasta dos relatórios | `general.output_dir` |
| `--dry-run` | Só mostra o que seria arquivado (por mês) | desligado |

```bash
noc-toolkit reports-archive --dry-run      # o que iria para o arquivo com o prazo padrão (90 dias)
noc-toolkit reports-archive --days 120
```

**Cache dos Totais na coleta:** cada módulo, ao gravar o relatório, já grava a leitura dele no cache dos Totais (`state/cache/relatorios/`) — o painel não precisa ler os relatórios novos depois. Com `general.state_group`, o arquivo do cache fica com esse grupo (640), como o histórico.

### `hostkeys` — host keys SSH: gravar as novas e alertar as trocadas

Busca a host key de cada equipamento **só pela troca de chaves SSH** (sem login, sem comandos) e confere com o
known_hosts (`~/.ssh/known_hosts` e `ssh.known_hosts_file`, com hash ou `[ip]:porta`):

| Situação | O que faz |
|---|---|
| Sem chave gravada | Grava em `ssh.known_hosts_file` (exceto com `--no-add`) |
| Chave igual à gravada | Nada (e limpa um alerta antigo, se houver) |
| **Chave diferente** (ou o equipamento não oferece mais o tipo gravado) | **Não troca.** Registra o alerta em `state/hostkeys.json`: aparece no painel (faixa vermelha em todas as páginas e menu Equipamentos → **Host Keys**) e no `hostkeys list`. Código de saída 2 |
| Sem resposta | Nada; código de saída 1 |

```bash
noc-toolkit hostkeys                         # = scan: todos os equipamentos do inventário
noc-toolkit hostkeys scan -t regiao-sul      # aceita os filtros (-d, -t, -s, -r, -c, -p)
noc-toolkit hostkeys scan --no-add           # só confere, não grava as novas
noc-toolkit hostkeys list                    # trocas pendentes, com a fingerprint gravada e a nova (SHA256 e MD5)
noc-toolkit hostkeys accept -d BORDA-HW-01   # mostra a nova e pede "TROCAR"
noc-toolkit hostkeys accept -d BORDA-HW-01 --fingerprint SHA256:abc...   # sem pergunta (confere a fingerprint)
```

| Opção | Descrição | Padrão |
|---|---|---|
| `scan` / `list` / `accept` | Ação | `scan` |
| `--no-add` | `scan`: não grava as chaves de quem ainda não tem | grava |
| `--workers N` | Equipamentos em paralelo | 10 |
| `--timeout S` | Segundos por equipamento | 8 |
| `--fingerprint FP` | `accept`: fingerprint nova esperada (SHA256:... ou MD5:...) — tem que ser a do alerta | pede confirmação |

**Automático.** Com `ssh.auto_hostkeys: true` (padrão), roda sozinho depois de **importar equipamentos** (painel ou
`inventory-import`, só os importados) e de **restaurar backup** (painel ou `restore`, todos). No painel, roda como
tarefa em **Coletas**. A coleta que encontra chave trocada (`BadHostKeyException`) também gera o alerta e o relatório
mostra "HOST KEY TROCADA".

**Trocar a chave** (só acesso total): painel → **Host keys** → **Trocar no known_hosts** (pede a senha), ou
`hostkeys accept`. Antes de trocar, o toolkit busca a chave de novo e **só troca se for exatamente a do alerta** (se o
equipamento mostrar uma terceira chave, nada muda e o alerta é atualizado). Remove as linhas antigas do host em todos
os known_hosts que consegue escrever (com cópia `known_hosts.bak-<data>`) e grava a nova. Tudo vai para a
**Auditoria** (`hostkey-alerta`, `hostkey-trocada`, `hostkey-troca-recusada`, `hostkeys-gravadas`).

Gravar a chave do primeiro contato confia na rede naquele momento (TOFU). Para conferir contra fingerprints exportadas
dos equipamentos, use `scripts/add_known_hosts.sh -r` (README, "Host keys").

## 16. `check-config` — validar configuração

Valida tudo **sem conectar** nos equipamentos.

```bash
noc-toolkit check-config
noc-toolkit check-config --inventory inventory/lab.yaml
noc-toolkit check-config --settings config/outro.yaml --inventory inventory/outro.yaml
noc-toolkit check-config --write-missing                  # grava inventory/to_ssh.txt com os que faltam no known_hosts
noc-toolkit check-config -t regiao-sul --write-missing    # só os marcados com regiao-sul
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--write-missing [ARQ]` | Grava em `ARQ` os equipamentos do inventário sem host key no `known_hosts` (`ip` ou `[ip]:porta` por linha, nome em comentário), pronto para o `scripts/add_known_hosts.sh` — que faz isso sozinho com `-i` | `inventory/to_ssh.txt` |
| filtros (`-d`, `-s`, `-r`, `-t`, `-p`, `-c`) | Restringem a lista de host keys e o `--write-missing` aos equipamentos selecionados; as demais verificações continuam valendo para o inventário inteiro | todos |

Verifica:

| Item | Resultado |
|---|---|
| `settings.yaml` | Formato válido e sem senhas em texto plano |
| Inventário | Campos obrigatórios, plataformas válidas, nomes únicos, grupos existentes, sem senhas |
| Perfis de credencial | Existem e têm usuário e senha/chave definidos (sem mostrar valores), com quantos equipamentos usam cada um; perfil inexistente sugere o nome parecido ("seria 'legado'?"); perfil definido e não usado aparece como INFO |
| Tags | Quantos equipamentos por tag (e sem tag) e **aviso de grafias parecidas** — `regiao-sul` × `Regiao_Sul` — que o `-t` trataria como tags diferentes. **Aviso de tags juntadas** no `devices.yaml` (`tags: [a+b]`, `tags: a, b`, `tags: [a b]`): mostra os equipamentos, a forma correta (`tags: [a, b]`) e sugere o `tag-fix`, que corrige todas de uma vez; caractere inválido (ex.: `/`) também é avisado |
| Host keys | Verificação ligada, `known_hosts` existente e **lista dos equipamentos do inventário sem host key** (no `~/.ssh/known_hosts` ou no `ssh.known_hosts_file`; entende entradas com hash e `[ip]:porta`) — esses falhariam com "Host key desconhecida" |
| Jump hosts | Cada um em `jump_hosts` com host, porta e perfil de credencial existentes, e quantos equipamentos usam (com o caminho, se encadeado); equipamento com `jump_host` que não existe, `via` inexistente, em laço ou com mais de 5 saltos = ERRO |
| paramiko | Versão instalada; aviso se for 5 ou mais nova (sem os algoritmos SHA-1) |
| `.env` | Aviso se estiver legível por outros usuários |
| Identificação | Provedor · setor do topo dos relatórios (sem `general.organization`, sugere o `identity -i`) e o logotipo (`general.logo`: existe, tipo e tamanho) |

### `ssh-sha1` — quem ainda precisa de SSH com SHA-1

Conecta em cada equipamento só até a troca de chaves SSH (sem login e sem comandos, como o `hostkeys scan`). Primeiro
tenta **sem nenhum algoritmo SHA-1** (kex `*-sha1`, host key `ssh-rsa`/`ssh-dss`, MAC `hmac-sha1`); se o equipamento
recusar, tenta de novo com eles e registra o que ele negocia. O resultado vai para `state/ssh_algos.json`, a mesma lista
do painel (Equipamentos → SSH com SHA-1, botão **Verificar todos os equipamentos agora**). Equipamento sem resposta
mantém o que a última coleta registrou.

```bash
noc-toolkit ssh-sha1                      # todos os equipamentos do inventário
noc-toolkit ssh-sha1 -p huawei_s          # aceita os filtros (-d, -t, -s, -r, -c, -p)
noc-toolkit ssh-sha1 --workers 20 --timeout 5
```

| Opção | O que faz | Padrão |
|---|---|---|
| `--workers N` | Equipamentos em paralelo | 10 |
| `--timeout S` | Segundos por equipamento | 8 |

Código de saída 2 quando algum equipamento que precisa de SHA-1 está sem a exceção `legacy_ssh` (ou seja, deixaria de
conectar com `ssh.legacy_algorithms: false`); 0 caso contrário. Registrado na auditoria (`ssh-sha1-verificacao`).

Roteiro para desligar o SHA-1: `noc-toolkit ssh-sha1`; no painel, marcar os listados e **Liberar SHA-1 nos marcados**;
`noc-toolkit ssh-sha1` de novo (saída 0); **Desligar o SHA-1 nos demais**.

### `identity` — provedor, setor, logotipo e favicon

Mostra ou grava `general.organization` (provedor), `general.department` (setor), `general.logo` e
`general.favicon` no `config/settings.yaml`. O texto "Provedor · Setor" e o logotipo vão no topo de todos os relatórios, nos PDFs gerados a
partir deles e no painel web. Grava de forma atômica (mantém comentários, dono, grupo e a ACL que o painel usa
para ler) e cria `settings.yaml.bak-<data>`. Alterar o setor remove o `report_header` antigo.

```bash
noc-toolkit identity                                          # mostra
noc-toolkit identity -i                                       # pergunta provedor e setor (Enter mantém)
noc-toolkit identity -o "Nome do Provedor" -d "NOC — Núcleo de Operações"
noc-toolkit identity --logo config/logo.png                   # logotipo (relativo à instalação)
noc-toolkit identity --favicon config/favicon.ico             # ícone da aba diferente do logotipo
noc-toolkit identity --no-logo --dry-run                      # prévia, sem gravar
```

| Opção | Descrição | Padrão |
|---|---|---|
| `-o`, `--organization NOME` | Nome do provedor/empresa (até 120 caracteres) | — |
| `-d`, `--department SETOR` | Setor que roda o toolkit | `CGR — Centro de Gerência de Rede` |
| `--logo ARQUIVO` | PNG, JPG, SVG, WEBP ou GIF de até 256 KB, embutido em cada relatório (o HTML continua um arquivo só); caminho relativo à instalação (a pasta acima de `config/`) | sem logotipo |
| `--no-logo` | Remove o logotipo | — |
| `--logo-dark ARQUIVO` | Logotipo para o modo escuro (`general.logo_dark`): uma versão clara do logotipo, legível em fundo escuro; mesmo formato e limite do `--logo`. Painel e relatórios trocam sozinhos conforme o tema; o PDF usa o normal | o mesmo logotipo |
| `--no-logo-dark` | Remove o logotipo do modo escuro | — |
| `--favicon ARQUIVO` | Ícone da aba do navegador (relatórios, painel web e painel PHP): PNG, ICO, SVG, JPG, WEBP ou GIF de até 64 KB, de preferência quadrado (32×32 a 256×256) | o logotipo |
| `--no-favicon` | Remove o ícone próprio (a aba volta a usar o logotipo) | — |
| `--theme NOME` | Tema de cores do painel e dos relatórios (`general.color_theme`), cada um com versão clara e escura: `padrao` (azul), `rosa` (tons de rosa/magenta), `roxo` (tons de roxo), `azul` (azul-marinho). Troca fundo, cartões, bordas, textos e destaques; substitui a cor avulsa (`--color`). No painel: Configurações → Identificação da Empresa | `padrao` |
| `--color #RRGGBB` | Cor avulsa da empresa (`general.brand_color`, legado — o tema prevalece) em botões, links e destaques do painel e dos relatórios; no tema escuro vai uma versão mais clara. Cores claras demais são recusadas (contraste mínimo 4,5:1 com o texto branco dos botões, WCAG 2.2 AA); a mensagem sugere o tom mais próximo que passa. Cor gravada antes da 1.16.1 com contraste entre 3:1 e 4,5:1 continua valendo, escurecida até o mínimo, e o `check-config` avisa | azul padrão |
| `--no-color` | Volta à cor padrão | — |
| `-i`, `--interactive` | Pergunta provedor e setor no terminal | — |
| `--dry-run` | Mostra o que mudaria, sem gravar | — |
| `--no-backup` | Não cria o `settings.yaml.bak-<data>` | com backup |

No painel web, Configurações → **Identificação da Empresa** reúne nome, setor, logotipo (e o do **modo escuro**), favicon e o **tema de cores** da empresa (Padrão, Rosa, Roxo ou Azul, com prévia do claro e do escuro; clicar num tema já mostra o painel com ele, e Gravar mantém). Abaixo dos temas, **ver um relatório com este tema** abre o relatório mais recente já com o tema marcado (sem gravar nada). **Tema do modo TV:** um tema próprio para a tela de parede (📺 modo TV), ou "Igual ao da empresa" (`general.tv_color_theme`); vale para qualquer usuário logado na TV. Em **Minha conta → Tema de cores**, cada usuário pode escolher outro tema só para si (vale no painel e nos relatórios abertos pelo painel; arquivos e PDFs seguem o da empresa) ou voltar ao **Tema da empresa**; envia o logotipo e o favicon (gravados como `config/logo.<ext>` e
`config/favicon.<ext>`). No painel PHP, `'favicon'` no `web/config.php` tem prioridade sobre `general.favicon`.

Para o painel mostrar o logotipo, o `www-data` precisa ler o arquivo (o `scripts/install_panel.sh` libera; deixe o
logotipo em `config/`). O `scripts/install_panel.sh` pergunta o provedor e o setor quando `general.organization` está
vazio (ou recebe `--org`/`--dept`).

---

## 17. `keyring-set` — gravar senha no cofre

```
noc-toolkit keyring-set profile
```

| Argumento | Descrição |
|---|---|
| `profile` | Nome do perfil em `credentials` do `settings.yaml` (ex.: `default`, `juniper`) |

Guarda a senha de um perfil de `credentials` no keyring do sistema (GNOME Keyring/KWallet, Windows Credential Manager, macOS Keychain). Requer `pip install -e ".[keyring]"`.

```bash
noc-toolkit keyring-set default      # perfil padrão
noc-toolkit keyring-set juniper      # perfil usado pelos Juniper
```

- **Usuário:** vem de `username_env` / `username` do perfil. Se não houver, é perguntado.
- **Senha:** digitada duas vezes, sem aparecer na tela.
- **Onde fica:** serviço `noc-toolkit`, conta `<perfil>:<usuário>`.
- **Prioridade:** a senha do keyring é usada quando a variável de ambiente do perfil está vazia.

---

## 18. `list-modules` e `list-devices` — listar módulos e equipamentos

```bash
noc-toolkit list-modules
```

Mostra nome, título e descrição de cada módulo disponível: `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`,
`bng` e `cgnat`.

```
noc-toolkit list-devices [filtros] [--format table|csv]
```

Nos relatórios HTML, as tags aparecem ao lado do nome de cada equipamento (`#regiao-sul`) e a caixa de busca do
relatório também filtra por elas.

Lista os equipamentos do inventário — nome, IP (`:porta` se não for 22), plataforma, site, função, **tags** (já
somadas as de `defaults` e do grupo) e **perfil de credencial** — sem conectar. Aceita os mesmos filtros dos módulos
([seção 3](#3-filtros-de-seleção-de-equipamentos)): serve para conferir quem recebeu uma marcação antes de rodar.

| Opção | Descrição | Padrão |
|---|---|---|
| filtros (`-d`, `-s`, `-r`, `-t`, `-p`, `-c`) | Só os equipamentos selecionados | todos |
| `--format table` | Tabela alinhada, com o total no fim | padrão |
| `--format csv` | CSV com `;` (abre direto na planilha) | — |

```bash
noc-toolkit list-devices                                   # todos
noc-toolkit list-devices -t regiao-sul                     # quem tem a marcação regiao-sul
noc-toolkit list-devices -c legado                         # quem usa a senha do perfil "legado"
noc-toolkit list-devices --format csv > inventario.csv     # para planilha
```

Com filtro e nenhum equipamento encontrado, sai com código 3.

---

## 19. `web` e `web-user` — painel web com login

Painel web com **login** e dois perfis:

| Perfil | Pode |
|---|---|
| **Leitura** (`leitura`) | Ver relatórios (HTML, PDF, JSON, comandos sugeridos), inventário, tags, agendas e coletas (as telas de configuração, Credenciais, Jump hosts, Host keys, Sistema, Desempenho e Identificação, são só de acesso total); **gerar PDF** de um relatório e **gerar o relatório executivo** (não acessam a rede nem alteram configuração) |
| **Acesso total** (`admin`) | Tudo da leitura e mais: cadastrar/editar/apagar equipamentos (um a um, em lote ou importando TXT/CSV), tags (renomear, remover, corrigir juntadas), perfis de credencial e senhas, provedor/setor/logotipo, **executar coletas**, criar/editar agendas e **instalar no crontab**, gerir usuários e ver a auditoria |

```bash
noc-toolkit web-user add admin --role admin          # primeiro administrador (pede a senha)
noc-toolkit web-user add operador                    # perfil leitura (padrão)
noc-toolkit web-user list
noc-toolkit web-user passwd operador                 # redefine (encerra as sessões abertas dele)
noc-toolkit web-user role operador --role admin
noc-toolkit web-user reset-2fa operador             # perdeu o celular: cadastra o autenticador de novo
noc-toolkit web-user del operador
noc-toolkit web-user rotate-key                     # troca a chave das sessões (todos entram de novo após reiniciar)
echo 'senha-longa-aqui' | noc-toolkit web-user add bot --password-stdin
noc-toolkit web --host 127.0.0.1 --port 8088         # normalmente pelo systemd (abaixo)
```

**Idiomas (desde a 1.12.0):** o painel está em português (Brasil) e inglês. Ordem de escolha: a preferência do
usuário (**Minha conta → Idioma**), o idioma escolhido nos links da tela de login (fica na sessão), o idioma do navegador
(`Accept-Language`) e, por fim, `general.language` no `config/settings.yaml` (`pt_BR`, padrão, ou `en`). O manual do
painel abre no idioma do usuário (`noc_toolkit/web/MANUAL.en.md`). Desde a 1.13.0, relatórios, PDFs, o executivo e as
mensagens das ocorrências saem no `general.language`; `--lang` (opção global) ou o campo `lang:` de uma agenda trocam o
idioma de uma execução. As datas seguem o idioma (pt_BR 31/12/2026 23:59; en 2026-12-31 23:59). A identidade de cada
problema (tratativas) é calculada sobre o texto em português, então trocar o idioma não perde marcações. Desde a 1.17.0, o
painel com login traduz na hora de exibir o que foi gravado noutro idioma: as descrições dos problemas (Relatórios, Totais,
tratativas, CSV e PDF de problemas) e o relatório aberto no painel saem no idioma do usuário. O arquivo não muda: o
relatório baixado, o PDF dele e o painel PHP seguem o idioma em que ele foi gerado; nomes e logs dos equipamentos
aparecem como estão. Desde a 1.14.0, a
linha de comando (ajuda e mensagens), esta referência ([COMANDOS.en.md](COMANDOS.en.md)), a ajuda das opções em Configurações →
Sistema e o painel PHP também seguem o idioma. Traduções ficam em
`noc_toolkit/i18n/<código>.json`; para conferir ou acrescentar um idioma, veja a seção 24 ou o README, "Traduções".

**Menus do painel:** **Rede**; **Relatórios**; **Coletas**; **Tratativas**; **Equipamentos** (Gestão de equipamentos, Relatório
executivo, Tags, Host Keys, Falhas de autenticação); **Configurações** (Agendamentos, Credenciais, Jump hosts, Identificação da Empresa e, com acesso
total, Usuários, Grupos, Backup, Firewall da aplicação e Auditoria). Os menus abrem ao passar o mouse ou com Tab/toque. Ao lado de Configurações fica o **Manual** (`/manual`), o manual de operação para qualquer usuário logado; o texto fica em `noc_toolkit/web/MANUAL.md` (`MANUAL.en.md` em inglês). Cada tela tem um **?** ao lado do título que abre a seção do manual sobre ela; o manual tem busca (só as seções com todas as palavras, com destaque) e **Exportar PDF** (`/manual.pdf`, A4 retrato, gerado pelo mesmo Chromium dos relatórios).

**Telas:** o painel e os relatórios se ajustam do celular ao 4K. Até 900 px de largura (celular, tablet em pé), os
menus viram o botão **☰**, que abre a lista completa (com usuário, tema, modo TV e Sair); tabelas largas rolam de lado
dentro do próprio quadro. Em Full HD, QHD e 4K o conteúdo fica mais largo e tudo é ampliado proporcionalmente (o PDF
não muda).

**Conferência de layout (CI).** A cada PR e versão, a CI roda `scripts/check_layout.py`: monta uma instalação de
demonstração, entra no painel e percorre todas as páginas alcançáveis pelos links (página nova entra sozinha), os
relatórios de todos os módulos, o executivo, o login e a prévia da importação, em **360 px** e **4K** — no celular,
também com o menu ☰ e a lista de tags abertos. Se alguma página rolar para o lado ou um elemento passar da borda, a
CI falha e as capturas ficam nos artefatos do job. Para rodar na sua máquina:

```bash
pip install playwright && python -m playwright install chromium
python scripts/check_layout.py --sizes 360x740,1280x720,1920x1080,3840x2160 --shots /tmp/layout
```

Os campos de tag de **Gestão de equipamentos** (filtro, ação em lote e cadastro/edição), **Coletas** e **Agendamentos** têm o
botão **Tags (N)**: lista as tags já usadas no inventário (dos equipamentos e dos grupos) com caixas de seleção —
marcar ou desmarcar põe ou tira a tag do campo, que continua aceitando digitação (vírgula entre as tags). Ao lado de
cada tag, **quantos equipamentos a usam** (incluindo os que herdam do grupo; 0 = só declarada no grupo, sem
equipamento). Tags que diferem só por hífen, sublinhado ou espaço (`regiao-sul` × `regiaosul`) ficam destacadas com
**≈** — junte-as em **Tags** (renomear). No filtro, nas coletas e nas agendas, várias tags valem para os equipamentos
com **qualquer uma** delas; na ação em lote, todas as marcadas são adicionadas ou removidas.

| Opção (`web`) | Descrição | Padrão |
|---|---|---|
| `--host` | Endereço de escuta; fora de `127.0.0.1` mostra aviso (use o nginx na frente) | `127.0.0.1` |
| `--port` | Porta | `8088` |
| `--threads` | Threads do servidor (waitress); sem a opção vale `web.threads` do `settings.yaml` (Configurações → Desempenho) | `8` |
| `--schedule-file ARQ` | Agendas editadas pelo painel | `config/schedule.yaml` |

| Opção (`web-user`) | Descrição | Padrão |
|---|---|---|
| `action` | `add`, `passwd`, `role`, `reset-2fa`, `del` ou `list` | — |
| `name` | Usuário (2 a 32 caracteres: minúsculas, números, `.`, `-`, `_`) | — |
| `--role` | `admin` (acesso total) ou `leitura` | `leitura` no `add` |
| `--password-stdin` | Lê a senha da entrada padrão (scripts) em vez de perguntar | pergunta |

**Instalação** (como serviço do dono do toolkit, atrás do nginx) — num comando:

```bash
cd /opt/noc-toolkit && git pull && pip install -c requirements.lock -e .
sudo scripts/install_web.sh --dry-run -n 172.16.1.11     # mostra o que faria
sudo scripts/install_web.sh -n 172.16.1.11               # aplica
```

O `scripts/install_web.sh` gera o `/etc/systemd/system/noc-toolkit-web.service` com o **dono da instalação** (nunca
root), o grupo dele, a pasta e a porta (`--port`, padrão 8088), faz `enable --now` (ou `restart` se já roda), cria o
primeiro administrador (`--admin`, padrão `admin`; pergunta a senha) quando ainda não há usuários, gera e ativa o site
do nginx (`server_name` = `-n`; padrão o IP do servidor), pergunta antes de desativar o painel PHP antigo e o site
`default`, roda `nginx -t` (desfaz se falhar) e confere se o painel responde. Pula o que já está certo; serviço ou site
existentes com outro conteúdo só são recriados com `--force`. `-y` responde sim às perguntas.

Ou passo a passo:

```bash
cd /opt/noc-toolkit && git pull && pip install -c requirements.lock -e .
noc-toolkit web-user add admin --role admin
sudo cp web/noc-toolkit-web.service.example /etc/systemd/system/noc-toolkit-web.service
sudo nano /etc/systemd/system/noc-toolkit-web.service     # User/Group = dono da instalação; caminhos
sudo systemctl daemon-reload && sudo systemctl enable --now noc-toolkit-web
sudo cp web/nginx-web.conf.example /etc/nginx/sites-available/noc-toolkit-web   # server_name, allow/deny
sudo ln -s /etc/nginx/sites-available/noc-toolkit-web /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx
```

**Segurança:**

- **Filtros e buscas minimizados:** em todas as telas (Relatórios, Totais do servidor, Gestão de equipamentos, Agendamentos → execuções, Auditoria) os filtros ficam num quadro recolhido **"Filtros e busca"**, igual a "Problemas da última leitura": clique para abrir; com filtro ativo ele já abre e o título resume o que está filtrado. Os botões de ação (ex.: **+ Novo**, **Importar**) continuam visíveis fora do quadro.
- **Auditoria → Logs de execução** (só acesso total): segunda aba da Auditoria com os logs da ferramenta — `logs/noc-toolkit.log` e as rotações `.1`…`.5` (coletas, conexões, timeouts, falhas de login, tracebacks de CLI, agendas e coletas do painel) e, numa sub-aba, `logs/schedule.log` (saída do cron das agendas). Mais recentes primeiro, paginado, com destaque do termo buscado. Filtros: **palavras-chave** (todas precisam aparecer, inclusive nas linhas do traceback), **tags** (registros que citam o nome ou IP de algum equipamento da tag), **equipamentos**, **IP** (vários separados por espaço/vírgula; casa o IP exato, `192.0.2.6` não pega `192.0.2.61`) e **nível mínimo** (WARNING/ERROR…). Lê no máximo os últimos ~8 MB de cada fonte. **Idioma (desde a 1.15.0):** o arquivo é gravado sempre em português; com o painel em outro idioma, cada mensagem do toolkit aparece traduzida (passe o mouse para ver o texto gravado) e as palavras-chave valem para os dois textos. As mensagens de bibliotecas (paramiko, netmiko) e o traceback aparecem como estão; TXT e `.zip` saem com o texto gravado, e o CSV (desde a 1.16.0) traz os títulos e as datas no idioma de quem exporta e, em outro idioma, a coluna *Mensagem traduzida* ao lado da gravada. Endereço direto: `/auditoria?aba=logs`. **Baixar e exportar:** **⬇ Arquivos completos (.zip)** entrega um `.zip` com todos os arquivos da fonte (atual e rotações, como estão no disco); **Exportar filtrado: TXT · CSV** (ou *Exportar tudo*, sem filtro) lê os arquivos inteiros, sem o limite de 8 MB da tela, aplica os mesmos filtros e baixa os registros do mais antigo para o mais novo (TXT no formato original, traceback incluído; CSV com `;` e BOM, abre direto no Excel). Na aba *Alterações no painel*: **⬇ Baixar log completo** (o `web-audit.log` original, JSON por linha, com o encadeamento SHA-256 para conferir fora do painel) e **Exportar busca/tudo (CSV)**. Cada download fica na auditoria (`logs-baixar`, `logs-exportar`, `auditoria-baixar`, `auditoria-exportar`), com o filtro usado. As senhas já saem mascaradas no log.
- **Verificação em duas etapas (TOTP) — por usuário, desativada por padrão:** em **Configurações → Usuários**, a coluna 2FA mostra *ativo*, *pendente* (ativado, falta o usuário cadastrar o aplicativo) ou *desativado*, com o botão **Ativar 2FA** / **Desativar 2FA** de cada usuário (ou `noc-toolkit web-user 2fa-on|2fa-off NOME`). Ativar: no próximo acesso o usuário é levado ao cadastro do aplicativo e não usa o painel antes de concluir — e não consegue desligar sozinho. Desativar: volta a entrar só com a senha e o cadastro do aplicativo é apagado. Os dois encerram as sessões abertas dele. Qualquer usuário também pode ativar por conta própria em **Minha conta**. Enquanto a conta estiver sem 2FA, o topo do painel mostra o aviso **"Verificação em duas etapas desativada na sua conta — recomendamos ativar"** (para acesso total, também quantos usuários estão sem), no mesmo formato do aviso de versão nova; desligar com `web.mfa_notice: false`. Para exigir de todo acesso total, `web.require_2fa_admin: true` (aí o botão Desativar não aparece para eles). **Por grupo:** em **Configurações → Grupos**, marque **Exigir 2FA dos membros** (ex.: grupo "suporte-avancado") — vale para todos os membros, de qualquer perfil: quem ainda não tem o aplicativo cadastrado é levado ao cadastro no próximo acesso, ninguém do grupo desliga o próprio 2FA e o administrador também não desliga individualmente enquanto a pessoa estiver no grupo (tire do grupo ou desmarque a exigência). O grupo mostra *2FA obrigatório* e quem ainda está pendente; em Usuários, a coluna 2FA diz "obrigatório (grupo X)". Auditoria: `grupo-salvar` com `exige_2fa`. No cadastro, o painel mostra o QR code para o **Google Authenticator, Authy**, Microsoft Authenticator ou FreeOTP (ou a chave para digitar) e, ao confirmar o primeiro código, **8 códigos de recuperação** de uso único, mostrados uma vez. Depois, cada login pede senha e o código de 6 dígitos (aceita o código anterior/seguinte — 30 s de folga no relógio — e nunca o mesmo código duas vezes). Perdeu o celular: um administrador usa **Redefinir 2FA** em Usuários, ou no servidor `noc-toolkit web-user reset-2fa NOME`; o usuário cadastra de novo no próximo login. 5 códigos errados no mesmo usuário travam o código por 15 min (e contam no firewall da aplicação, por IP); a etapa do código expira em 5 min.
- **Senhas dos usuários:** hash scrypt em `state/web_users.json` (600); mínimo de 10 caracteres, sem conter o nome do usuário. 5 erros seguidos no mesmo usuário travam o login dele por 15 min; por IP vale o **firewall da aplicação** (abaixo). Desde a 1.28.0, criar usuário, trocar perfil ou senha e desativar ou redefinir o 2FA pedem a senha de quem está alterando.
- **Envio de backup pelo nginx** (desde a 1.28.0): os modelos em `web/nginx-web*.conf.example` consultam o painel (`auth_request /backup/permitido`) antes de receber um arquivo grande em `/backup`. Só quem entrou com acesso total consegue enviar. Site criado por versão anterior: compare com o modelo ou gere de novo com `scripts/install_web.sh --force` e as mesmas opções (refaça o `allow`/`deny`).
- **Firewall da aplicação** (Configurações → **Firewall da aplicação**, só acesso total): bloqueio progressivo por IP
  para senha ou código 2FA errados — padrão **5 falhas → 10 min**, **mais 5 → 1 hora**, **mais 5 → 1 dia** (e 1 dia
  a cada 5 falhas depois). Um dia sem falhas depois do último bloqueio, ou um login certo, zera a contagem. Tudo
  ajustável em `web.firewall` do `config/settings.yaml` (`fails`, `stages`, `reset_after`), valendo sem reiniciar; a
  tela e o `check-config` avisam valor inválido (e usam o padrão). IP
  bloqueado recebe uma página "Acesso bloqueado" (403) em todo o painel, sem menus. Na tela: falhas das últimas 24 h
  por IP (usuários tentados), bloqueios ativos com **Desbloquear**, **bloqueio manual** de IP ou rede (10 min a 30
  dias ou sem prazo; recusa redes maiores que /16 ou /48 e a que inclui o seu IP) e **lista branca** (IPs e redes
  nunca bloqueados; as falhas continuam na Auditoria). A tela inicial do administrador avisa as falhas das últimas
  24 h e os bloqueios. Estado em `state/web_firewall.json` (600); tudo auditado (`firewall-*`). O IP vem do
  `X-Forwarded-For` do nginx (`web.behind_proxy: true`): mantenha o painel escutando só em 127.0.0.1. O IP vem do `X-Forwarded-For` (ou, na falta, do `X-Real-IP`) e só é aceito quando a conexão vem do próprio nginx (loopback) ou de `web.trusted_proxies` — um cliente direto não forja o IP. Se o nginx não repassar nenhum dos dois, quem tem acesso total vê um aviso no topo do painel com as linhas para pôr no `location` (`proxy_set_header X-Forwarded-For $remote_addr;` e `proxy_set_header X-Real-IP $remote_addr;`), e as falhas de login vindas de 127.0.0.1 não bloqueiam (travaria todos). Acesso direto na porta do painel (túnel SSH) não gera o aviso.
- **Rotação da chave de sessão** (desde a 1.11): a chave que assina os cookies (`state/web_secret.key`) é trocada sozinha a cada `web.session_key_rotation_days` dias (padrão 30; 0 desliga). A anterior vai para `state/web_secret.prev.key` e continua aceita só para conferir cookies até `web.session_hours` depois da troca: ninguém é deslogado, e um cookie assinado com uma chave vazada deixa de valer no máximo uma rotação + `session_hours` depois. Vários processos do painel: a troca usa trava de arquivo e cada um relê a chave (conferência a cada 5 min). Auditoria `chave-sessao-rotacionada`. A restauração de backup apaga as duas (todos entram de novo).
- **Limite de pedidos por endpoint** (desde a 1.11, `web.rate_limit`): cada função do painel tem um limite por usuário logado (sem login, por IP), em janela deslizante. Padrão `120/min`; os pesados e os de login têm limites próprios: `login` e `2fa` (POST) 10/min por IP, disparar coleta 6/min, PDF (relatório, problemas, manual) 6/min, Totais e problemas em CSV 10/min, tratativas (API JSON) 60/min para marcar/remover e 120/min para ler, testes de jump host/credencial/backup 10/min, ações de backup 6–10/min. Ajuste em `web.rate_limit.endpoints` pelo nome do endpoint (com `:POST`/`:GET` para um método só), `off` desliga um, `enabled: false` desliga tudo; formato `N/s`, `N/min`, `N/h` (ou `N/30s`). Mudanças valem sem reiniciar. Passou do limite: 429 com `Retry-After` (JSON para as chamadas JSON) e uma linha `limite-requisicoes` na auditoria por janela. A contagem fica na memória de cada processo.
- **Sessão:** cookie `HttpOnly`, `SameSite=Strict`, assinado com `state/web_secret.key` (600, gerado na primeira vez e trocado conforme a rotação acima); expira em `web.session_hours` (8 h). Trocar a senha ou o perfil de um usuário encerra as sessões dele. **Cada sessão é registrada no servidor**
  (`state/web_sessions.json`, 600: início, último acesso, IP e navegador resumido; nunca senha ou token): o cookie só
  vale se o registro existir, então **Sair** invalida a sessão na hora (um cookie copiado deixa de funcionar) e
  **Minha conta → Sessões abertas** lista as sessões e tem **Encerrar as outras sessões** (auditoria
  `sessoes-encerradas`). Ao atualizar para a 1.4.0 todos entram de novo uma vez. **HTTPS:** `web.cookie_secure: auto`
  (padrão) marca o cookie como `Secure` quando o acesso chega por HTTPS e o painel manda `Strict-Transport-Security`
  (`web.hsts`); sem HTTPS, administradores veem um aviso (`web.http_notice`). Site do nginx com HTTPS:
  `scripts/install_web.sh --tls-cert ARQ --tls-key ARQ` ou `web/nginx-web-https.conf.example`. Para atender HTTP e HTTPS ao
  mesmo tempo, acrescente `--allow-http` (`web/nginx-web-dual.conf.example`): o painel identifica cada acesso, e o HSTS
  não é enviado.
- **Endurecimento (1.5.0):**
  - **Relatórios abertos pelo painel** usam CSP sem `'unsafe-inline'`: só rodam os `<script>` dos modelos do toolkit,
    autorizados pelo SHA-256 (`noc_toolkit/web/report_script_hashes.txt` guarda os de versões anteriores, para os
    relatórios antigos continuarem funcionando). Um script injetado num relatório não roda. Ao mudar um `<script>`
    de modelo: `python3 scripts/report_script_hashes.py`.
  - **Login**: 5 erros travam o par usuário + IP por 15 min; o usuário inteiro só trava com 50 erros somados de
    vários IPs (antes, 5 erros de qualquer IP travavam o administrador legítimo).
  - Pedido com corpo `chunked` sem `Content-Length` fora da restauração de backup: recusado (411).
  - Favicon SVG servido com `Content-Security-Policy: sandbox` (nada de script, mesmo aberto direto).
  - **PDF como root é recusado** (o Chromium só abre como root sem sandbox): rode o painel/CLI com o usuário da
    instalação, ou `general.pdf_allow_root: true` por sua conta.
  - `.env` gravado com lock e de forma atômica (arquivo novo + rename, mesmo dono e 600).
  - Usuários do painel, inventário, settings, agendas, histórico, `known_hosts`, auditoria e crontab também são alterados
    sob lock entre processos: painel, coletas, cron e CLI ao mesmo tempo não apagam a alteração um do outro. Os arquivos
    `.<nome>.lock` ao lado deles são vazios e não vão no backup.
  - Inventário, settings e agendas são trocados de uma vez, com o mesmo dono, permissão e ACL: quem lê durante a gravação vê
    o arquivo antigo ou o novo, inteiro. Se não der para manter os acessos (ex.: arquivo de outro dono), a gravação é
    feita no próprio arquivo.
  - Locks das agendas, do backup automático e do teste de restauração em `state/locks/` (antes em `/tmp`, onde
    outro usuário do servidor podia segurar o lock); o painel PHP usa uma pasta temporária própria (0700).
  - **Algoritmos SSH com SHA-1** (kex `diffie-hellman-group1/14-sha1`, `group-exchange-sha1`, host key/assinatura
    `ssh-rsa`/`ssh-dss`, MAC `hmac-sha1`): `ssh.legacy_algorithms: true` (padrão, compatível) deixa o paramiko usá-los
    quando o equipamento não oferece nada melhor; `false` desliga em todos, e `legacy_ssh: true` no equipamento ou
    grupo do inventário libera só onde precisa. A busca de host keys usa a mesma regra.
    **Equipamentos → SSH com SHA-1** (admin, desde a 1.6.0) mostra quem ainda negociou SHA-1 na última coleta (cada
    coleta grava os algoritmos em `state/ssh_algos.json`, inclusive quem recusou a conexão por falta deles), com
    **Liberar SHA-1 nos marcados** (`legacy_ssh: true` no inventário) e **Desligar o SHA-1 nos demais**
    (`ssh.legacy_algorithms: false`, só depois que todos da lista têm a exceção, ou confirmando).
  - **Unit do systemd** (`web/noc-toolkit-web.service.example`): `PrivateTmp`, `ProtectKernel*`,
    `ProtectControlGroups`, `ProtectClock`, `ProtectHostname`, `RestrictRealtime`, `RestrictSUIDSGID`,
    `LockPersonality`, `SystemCallArchitectures=native`, sem capabilities e só sockets UNIX/IP/netlink.
    `NoNewPrivileges` fica de fora (o `crontab` é setgid). Em instalação já feita: `sudo scripts/install_web.sh
    --force ...` recria a unit; depois gere um PDF, instale as agendas e rode uma coleta para conferir.
  - **Painel sem login (modo A, PHP):** o `web/nginx.conf.example` vem com `allow` das redes privadas e `deny all`
    ativos, e "Gerar PDF" e "Gerar relatório executivo" vêm desligados (`pdf_generate`/`exec_generate` no
    `web/config.php`, ou `NOC_PDF_GENERATE=1`/`NOC_EXEC_GENERATE=1`), porque abrem processos no servidor para
    qualquer visitante.
- **Formulários:** token CSRF em todo POST; Content-Security-Policy sem recursos externos; `X-Frame-Options: DENY`.
- **Senhas dos equipamentos:** gravadas só no `.env` (600), entre aspas, nunca exibidas nem registradas; o painel não carrega o `.env` — cada coleta o lê ao começar, então senha nova vale na próxima coleta.
- **Arquivos YAML** (`devices.yaml`, `settings.yaml`, `schedule.yaml`): cada alteração é validada numa cópia antes de gravar (erro = nada muda), mantém comentários, dono e ACL, e cria `*.bak-<data>`.
- **Coletas:** `noc-toolkit <módulo>` com os filtros escolhidos (valores validados, sem shell), no máximo 2 ao mesmo tempo, log em `state/web_jobs/` (as últimas 200). Só leitura nos equipamentos, como na linha de comando.
- **Crontab:** as agendas viram um bloco marcado (`# >>> noc-toolkit (painel web) ...`) no crontab do usuário do serviço; o resto do crontab não é alterado. "Instalar no cron" regrava só esse bloco.
- **Rede (tela inicial):** matriz de equipamento por protocolo (BGP, IGP, LDP, TE/SR, L2VPN, Sistema e Ambiente; GPON, BNG e CGNAT em tabelas próprias), montada com a última leitura de cada equipamento. Uma coleta com filtro (`-d`, `--tag`) atualiza só os equipamentos dela; os outros ficam com a leitura anterior, até a última coleta sem filtro do módulo. Clicar na célula abre ao lado os problemas, com **Tratar**, **Desfazer**, **Abrir relatório** e **Coletar só este equipamento** (`/?eq=NOME&col=bgp`). Abaixo: última execução de cada módulo (com peers BGP e interfaces ativas sem descrição), relatórios por dia (14 dias, com "Ver dados") e coletas recentes.
- **Grupos por módulo** (Configurações → **Grupos**, só acesso total): cada grupo libera módulos — `bgp`, `ospf-mpls`, `system` (inclui a configuração não salva), `environment`, `gpon`, `bng`, `cgnat` e o relatório executivo — com **ver** (relatórios, PDF e coletas do módulo) ou **executar** (também roda coletas do módulo; no executivo, gera). Os membros são marcados em **Usuários** (perfil leitura). Usuário em vários grupos recebe a soma; leitura **sem grupo** continua vendo tudo e gerando o executivo; acesso total ignora os grupos. Relatórios, Rede, modo TV, PDF, Coletas e a tela da execução respeitam as permissões (acesso negado = 403). Inventário, credenciais, tags, identificação, agendas e usuários continuam só com acesso total. Desde a 1.28.0, um grupo que seja o único de algum usuário de leitura não pode ser apagado: sem grupo, ele passaria a ver tudo.
- **Jump hosts / gateway SSH** (Configurações → **Jump hosts**, só acesso total para alterar): equipamentos que não são alcançados direto deste servidor passam por um servidor SSH intermediário (bastião), como o `ssh -J`. Cadastro: nome, host, porta, perfil de **Credenciais** (senha no `.env`, nunca no YAML), descrição e **"Aceitar a chave do equipamento que o jump host já conhece"**; grava em `jump_hosts:` do `config/settings.yaml` (veja o `settings.example.yaml`). **Testar** conecta, mostra a fingerprint do jump host e, se ela ainda não está no known_hosts, o botão **Confiar nesta chave** (grava só se a chave for exatamente a mostrada no teste). Não dá para apagar nem renomear um jump host em uso. No **cadastro/edição do equipamento** há o campo **Jump host** — *(do grupo/padrão)*, **direto** (anula o do grupo/padrão) ou um dos cadastrados; em **Gestão de equipamentos**, a ação em lote **Vincular jump host** aplica um da lista (ou direto/remover) nos equipamentos marcados, e a lista mostra a coluna Jump host. No inventário: `jump_host: <nome>` (em `devices`, `groups` ou `defaults`). **Host keys pelo jump host:** a autenticação e a verificação da chave do equipamento continuam ponta a ponta, deste servidor (o jump host só encaminha, `direct-tcpip` — precisa de `AllowTcpForwarding yes`). Chave já no known_hosts deste servidor = segue normal. Sem chave aqui e com o aprendizado ligado: o toolkit pergunta ao jump host (`ssh-keygen -F`, no `~/.ssh/known_hosts` dele e no `/etc/ssh/ssh_known_hosts`); se ele já conhece o equipamento **com a mesma chave** que o equipamento apresentou, a chave é gravada no known_hosts daqui (comentário "aprendida pelo jump host X") e a coleta segue. Chave diferente ou desconhecida nos dois lados = recusada ("Host key desconhecida"). **Recomendação de segurança:
desligue o aprendizado** (desmarque a opção no cadastro, ou `learn_host_keys: false` em cada jump host do
`settings.yaml`). Ligado, a confiança passa para o jump host: se ele for comprometido, apresenta uma chave falsa do
equipamento e confirma essa mesma chave no `ssh-keygen -F`, e ela fica gravada no known_hosts daqui para sempre, o que
anula a verificação ponta a ponta. Desligado, as chaves dos equipamentos entram pelo `hostkeys scan` (ou Host keys no
painel), conferidas por você. O padrão continua ligado por compatibilidade; é escolha do administrador.
**Requisitos do aprendizado no jump host:** o `ssh-keygen` (pacote `openssh-client`, que todo bastião Linux com OpenSSH
já tem) e permissão de executar comando pelo usuário do perfil (sem `ForceCommand` que bloqueie). Sem o `ssh-keygen`,
ou sem exec (bastião que só encaminha), o toolkit usa o **fallback pelo paramiko** (desde a 1.11): lê por SFTP o
`~/.ssh/known_hosts` do usuário e o `/etc/ssh/ssh_known_hosts` (só leitura, até 4 MB cada) e procura o equipamento
com o paramiko, que entende os nomes com hash (`HashKnownHosts yes`) e as entradas `[host]:porta`; linhas
`@revoked` e `@cert-authority` são ignoradas (na dúvida, não aprende). Sem exec e sem SFTP, não aprende: grave as chaves
pelo `hostkeys scan`. O **Testar** do jump host mostra qual caminho vale: "ssh-keygen disponível", "lê o known_hosts
dele por SFTP (fallback)" ou o alerta de que não dá para aprender. Uma sessão SSH por jump host é reaproveitada por todos os equipamentos da coleta. O `check-config` valida os jump hosts (host, porta, perfil) e aponta equipamento com jump host inexistente; na lista de sem host key, indica os que serão aceitos pelo jump host. Auditoria: `jump-host-novo`, `jump-host-editado`, `jump-host-apagado`, `jump-host-teste`, `jump-host-confiar` e a ação em lote.
- **Jump hosts encadeados (até 5, desde a 1.8.0):** no cadastro, **Alcançado por** escolhe o jump host anterior
  (`via: <nome>` no `jump_hosts` do `config/settings.yaml`). O equipamento continua apontando só para o último
  (`jump_host: pop-norte`) e o caminho sai da cadeia, como `ssh -J bastiao-sul,pop-norte`. Cada salto é um canal
  `direct-tcpip` aberto no anterior, com login (perfil de credencial de cada salto) e host key conferidos deste
  servidor; o equipamento só recebe conexão do último. A lista mostra o **Caminho** (`a → b → c`, nº de saltos) e quem
  passa por cada um. **Testar** e **Confiar nesta chave** chegam ao jump host pelo caminho dele: confie nas chaves do
  primeiro ao último. Recusados ao gravar (e apontados pelo `check-config`): `via` inexistente, para ele mesmo, em
  laço ou mais de 5 saltos. Não dá para apagar um jump host pelo qual outro passa; renomear leva o `via` junto. As
  sessões de todos os saltos são reaproveitadas na coleta e fechadas no fim.
  **Testar caminho** (nos jump hosts encadeados, desde a 1.9.0) testa a cadeia inteira de uma vez, do primeiro salto
  até ele: em cada um, se foi alcançado (direto ou pelo anterior), se a host key confere com o known_hosts e se o
  login com o perfil dele passou. Para no primeiro que falhar e mostra o salto, a etapa (rede, host key ou login) e
  o motivo; os seguintes aparecem como "não testado". Não grava chave nem roda comando. Auditoria
  `jump-host-teste-caminho`.
  ```yaml
  jump_hosts:
    bastiao-sul: {host: 10.20.0.5, credential: jump}
    pop-norte:   {host: 172.16.9.10, credential: jump, via: bastiao-sul}
  ```
- **Jump host na importação:** coluna `jump_host` (9ª na ordem padrão, ou pelo cabeçalho `jump_host`/`jump`/`bastiao`/`gateway`/`proxy`) com o nome cadastrado ou `direto`; na tela de importação, a lista **"Jump host das linhas sem a coluna jump_host"** (no envio e na prévia) aplica um jump host a todas as linhas que vierem sem — a prévia mostra quantos ficam em cada jump host. Nome que não existe = linha com erro. Jump host com caminho inválido (via inexistente, laço ou mais de 5 saltos) = aviso na prévia e na CLI, com as linhas afetadas; elas são importadas, mas não conectam até o caminho ser corrigido. Na CLI: `--jump-host NOME`. As host keys dos importados são buscadas **pelo jump host** de cada um.
- **Perfil `default`:** existe mesmo sem estar no `config/settings.yaml` (padrão interno: `username_env: NOC_SSH_USER`, `password_env: NOC_SSH_PASSWORD`). Ao editar pelo painel, ele é criado no arquivo com esses valores; ao trocar para usuário fixo, o painel grava `username_env: null` para o padrão não voltar a valer. Ele não pode ser apagado.
- **Novo perfil de credencial** (Configurações → Credenciais → Novo perfil): nome, usuário SSH e **como entra** — **Senha** (com confirmação, gravada no `.env`), **Chave SSH** (gera a ed25519 na hora; copie a pública mostrada no perfil para o `authorized_keys`) ou **Definir depois**. Tudo pela tela: o perfil já vale para coletas, cron e jump hosts. Cada perfil mostra **pronto** ou **incompleto** com o motivo (sem usuário, sem senha, chave inexistente, senha da chave faltando, `.env` que o serviço não consegue ler); jump host com perfil incompleto também é sinalizado, e o **Testar** explica o que falta em vez de tentar o login.
- **Testar login** (Configurações → Credenciais, em cada perfil; só acesso total): digite/escolha um equipamento do inventário e clique **Testar login** — o painel abre uma sessão SSH de verdade com **aquele perfil** (mesmo que o equipamento use outro), pelo jump host dele quando houver, e mostra o resultado: login aceito (senha ou chave, tempo, prompt, algoritmos SSH) ou o motivo da falha (autenticação, host key desconhecida — com o caminho para buscar —, timeout, enable...). Serve para validar um perfil antes de aplicá-lo em massa (Gestão de equipamentos → **Trocar credencial**). Só abre e fecha a sessão (como a coleta, sem comandos de configuração); o inventário não muda. Auditoria: `credencial-teste` (equipamento e resultado, nunca a senha).
- **Login por chave SSH** (Configurações → Credenciais → *senha / chave / usuário / apagar* → **Chave SSH**): **Gerar chave ed25519** cria `state/ssh_keys/<perfil>_ed25519` (600; `.pub` ao lado), grava `key_file` no perfil e mostra a **chave pública** e a fingerprint para colar no `~/.ssh/authorized_keys` do usuário no jump host (ou equipamento) — a privada nunca aparece. **Usar chave do servidor**: caminho absoluto de uma chave já existente (recusa arquivo legível por outros usuários — `chmod 600` — ou que não seja chave; senha da chave opcional, gravada no `.env` como `NOC_<PERFIL>_KEY_PASSPHRASE`). **Tirar a chave do perfil** volta para a senha (a chave gerada pelo painel é apagada; um arquivo informado é mantido). Com chave e senha no mesmo perfil, a chave é tentada primeiro e a senha só depois, se o equipamento mantiver a conexão. **Atenção:** vincule chave só a perfis cujo usuário entra por chave em todos os equipamentos que usam o perfil; equipamentos que desconectam ao recusar a chave (alguns Huawei S, por exemplo) nunca recebem a senha, e o login falha com "chave ... recusada e conexão encerrada pelo equipamento; senha não tentada". Para quem entra por senha, use um perfil separado, sem chave. A mensagem de falha de login diz o que foi tentado de fato: cada método (chave e o tipo dela, senha por `password` ou keyboard-interactive), o resultado, se o equipamento encerrou a conexão e se a senha ficou sem ser tentada. A tela de Jump hosts mostra se cada um entra por senha ou chave, e o **Testar** confere o login com o `.env` atual (sem carregar as senhas no processo do painel). Auditoria: `credencial-chave-gerada`, `credencial-chave-definida`, `credencial-chave-removida`. As chaves geradas vão nos backups (como o `.env`).
- **Host keys × jump host:** `hostkeys scan` (e a busca automática ao importar/restaurar) e a troca de chave em alerta passam pelo jump host de cada equipamento. Chave nova que o jump host já conhece igual = gravada como "aprendida pelo jump host X"; que ele não conhece = gravada como no acesso direto (primeiro contato), marcada "sem confirmação do jump host"; que ele conhece **diferente** = não gravada (aparece como sem resposta, com o motivo). Em **Host keys**, a seção **Via jump host** lista esses equipamentos, o jump host, a situação da chave e a origem (lida dos comentários do known_hosts); as trocas pendentes e os sem chave mostram "via X". Nos **relatórios**, cada equipamento acessado por jump host mostra **via X** ao lado do IP (passe o mouse: situação da host key naquela coleta — conhecida, aprendida, ...).
- **Criticidade por item** (Gestão de equipamentos → editar): ajusta a criticidade de um item só naquele equipamento (`severity_overrides`, veja o `system`); a lista mostra quantos ajustes o equipamento tem.
- **Configurações → Sistema (settings.yaml)** (todos veem; só acesso total grava): as opções do `config/settings.yaml` numa tela, uma seção por vez — **Geral**, **SSH**, **Painel web** e cada **módulo** (bgp, ospf-mpls, system, environment, gpon, bng, cgnat). Os campos vêm do `config/settings.example.yaml` (com o comentário de cada opção como ajuda, traduzida desde a 1.14.0) e dos padrões do código, então opção nova documentada aparece sozinha. Cada campo mostra o valor do arquivo; vazio mostra o **padrão** (ou o exemplo) em cinza. Tipos: sim/não, número, opções (ex.: `keyboard_interactive`: true/first/false), texto e **listas (um item por linha**; regex conferida). **Em branco = vale o padrão:** a chave sai do arquivo e a linha fica **comentada** (`# chave: valor antigo  # vazio no painel: vale o padrão — comentário original`), sem perder o que estava lá; seção que fica só com linhas comentadas vale inteira pelo padrão. Antes de gravar, o arquivo novo é conferido (inválido não grava) e fica a cópia `settings.yaml.bak-AAAAMMDD_HHMMSS`; os comentários das linhas são mantidos. Opções marcadas **reiniciar** (threads, pastas, proxy) só valem depois de `sudo systemctl restart noc-toolkit-web`. Ficam nas telas próprias: Identificação (nome, logo, cores), Credenciais, Jump hosts, Firewall da aplicação; comandos/features por plataforma e mapas (`pool_groups`) continuam no arquivo. Auditoria: `configuracoes-sistema` (seção, o que mudou e o que voltou ao padrão).
- **Sistema — conferir antes de gravar:** **Revisar e gravar** mostra a tabela do que muda na seção (opção, valor hoje no arquivo → como vai ficar; "padrão (X)" para o que fica em branco, com aviso de que a linha será comentada e de quais pedem reiniciar). Só grava em **Confirmar e gravar**; Cancelar mantém o arquivo.
- **Sistema — versões anteriores:** no fim da tela, as últimas 30 cópias `settings.yaml.bak-…` com a data, **quem fez a gravação que substituiu aquela versão** (usuário, IP) e de onde (ex.: "Sistema → SSH", Credenciais, Jump hosts). **ver diferenças** mostra o que muda da versão para o arquivo atual (− só na versão, + só no atual); **Restaurar** confere a cópia (inválida não volta), guarda o atual como nova versão (a restauração tem volta) e regrava o arquivo no lugar (mantém dono/ACL). Quem gravou cada versão fica em `state/settings_backups.json`. Auditoria `configuracoes-restaurar`.
- **Equipamentos → Falhas de autenticação:** lista dos equipamentos em que o **login SSH foi recusado** (usuário, senha ou chave), **um por equipamento** — falhas repetidas somam na contagem (quantas vezes, primeira e última, módulo, perfil usado, jump host e a mensagem). A coleta que falha no login grava ou atualiza o equipamento; a primeira coleta (de qualquer módulo) ou teste em que o login **passa** tira ele da lista — inclusive quando o erro é depois do login (enable, prompt, comando sem permissão). A mensagem de login recusado termina em "sem acesso: login recusado, nenhum comando executado"; comando negado com o login aceito aparece como "Sem permissão" no relatório da coleta, não aqui. Falha de rede e host key não entram. Ao lado de cada um, **Testar autenticação** abre uma sessão SSH com o perfil atual do equipamento (pelo jump host dele; só login): passou, sai da lista; falhou, mostra o motivo e guarda o teste (quando, quem). **Testar todos** testa a lista inteira em segundo plano, um de cada vez: a tela mostra o andamento e, no fim, quantos passaram e quantos continuam falhando. Equipamento apagado do inventário some da tela (e sai do arquivo no próximo **Testar**; abrir a tela não grava nada). O menu mostra a contagem. Arquivo: `state/auth_failures.json` (660; com `general.state_group`, nesse grupo). Testar exige acesso total; auditoria `falha-autenticacao-teste`. O perfil leitura vê a lista sem o perfil de credencial e o jump host, como em Gestão de equipamentos (coluna, busca e formulário do equipamento).
- **Confirmação de senha com limite** (desde a 1.9.3): trocar a própria senha, desligar o 2FA, baixar, apagar e restaurar backup, gerar a senha de criptografia e aceitar host key trocada pedem a sua senha (e o código, no 2FA) com o mesmo limite do login: 5 erros por usuário + IP em 15 minutos (50 somando todos os IPs). No 5º erro a sessão é encerrada e, até o fim do bloqueio, a confirmação é recusada (429) sem testar a senha. Auditoria: `reautenticacao-falhou`, `reautenticacao-bloqueada`.
- **Limites só de um equipamento** (Gestão de equipamentos → editar → **Limites dos módulos só deste equipamento**): os limites dos módulos **system, environment, gpon, bng e cgnat** (CPU, memória, disco, temperatura, Rx, pools, sessões...) só para aquele equipamento, por cima do global. Cada campo mostra o valor global (do settings.yaml ou o padrão); em branco = segue o global. Grava no `devices.yaml` (`system: {cpu_warning: 85}` no equipamento), com backup; o botão no equipamento mostra quantos limites próprios ele tem. Listas como `alarm_ignore` são **somadas** às globais (como já era). Auditoria `equipamento-limites`.
- **Configurações → Desempenho** (só acesso total para alterar): quantas tarefas rodam ao mesmo tempo, gravado no `config/settings.yaml`. **Coletas — conexões SSH simultâneas** (`general.workers`, 1 a 200; a espera é de rede, pode passar do número de núcleos; vale na próxima coleta). **Painel — threads** (`web.threads`, 2 a 64; vale ao reiniciar o serviço — a tela mostra com quantas está rodando). **Totais do servidor — processos de leitura** (`web.totals_workers`, 0 a 64; **0 = automático: núcleos − 1**). A tela mostra os núcleos do servidor, quantos relatórios ainda não foram lidos, a última leitura (quantos, em quantos segundos, com quantos processos) e os botões **Ler os pendentes agora** e **Limpar o cache e ler tudo de novo**. Auditoria: `desempenho`, `totais-cache-limpo`.
- **Totais do servidor — leitura rápida e em paralelo:** cada relatório é lido ~15× mais rápido que antes (o leitor antigo voltava a varrer o arquivo inteiro a cada linha que não era da tabela de Ocorrências) e os ainda não lidos são processados em **vários processos** ao mesmo tempo (`web.totals_workers` — processos, não threads: o Python só usa mais de um núcleo nesse tipo de trabalho com processos). Com mais de 40 relatórios não lidos (primeira abertura no servidor ou depois de limpar o cache) a leitura roda **em segundo plano**: a aba Totais mostra "Calculando os totais… X de Y" com barra de progresso e atualiza sozinha, e o restante do painel continua respondendo; o CSV fica disponível ao terminar.
- **Rede — Última leitura × Totais do servidor:** duas abas no topo da tela Rede. **Última leitura** é a matriz (última leitura de cada equipamento). **Totais do servidor** (`/?view=totais`) soma os problemas (crítico e alerta) de **todos** os relatórios da pasta `reports/` — sem o executivo e, se houver coletas reais, sem as demonstrações — contando **cada problema uma vez só**: mesmo módulo, equipamento, objeto e descrição, com os números à parte ("CPU 87%" e "CPU 95%" no mesmo equipamento são o mesmo problema). Para cada um mostra a pior severidade vista, quantas vezes apareceu, primeira e última vez e o link para o relatório mais recente; **aberto** = apareceu no relatório mais recente daquele módulo que verificou o equipamento, **resolvido** = o equipamento foi verificado depois sem o problema. Cards (problemas diferentes, críticos, alertas, abertos, equipamentos), totais **por módulo** e **equipamentos com mais problemas** (clique filtra o equipamento). **Filtro por tag:** lista todas as tags já criadas (com a quantidade de equipamentos) para marcar; com **duas ou mais** marcadas aparece **OU** (equipamentos com qualquer uma) ou **E** (só os que têm todas). O filtro fica na URL (`/?view=totais&t=core&t=pe&op=and`), dá para salvar nos favoritos. **Período:** Tudo ou últimos 7, 15, 30, 45, 60 ou 90 dias (só entram os relatórios do período). **Situação:** Todos, **só abertos** ou **só resolvidos** (os cards e tabelas passam a contar só a situação escolhida). **⬇ CSV** baixa a lista de problemas com os filtros atuais (`;`, UTF-8 com BOM — abre direto no Excel; texto que começaria com `=`, `+`, `-`, `@`, tab ou CR ganha um apóstrofo na frente, para nunca virar fórmula; registrado na auditoria como `exportar-totais`). **Evolução — problemas abertos por dia:** gráfico de linha com os abertos e os críticos abertos em cada dia do período (até 90 dias; aberto no dia = estava no último relatório do módulo que verificou o equipamento até o fim daquele dia), com a comparação do primeiro para o último dia (▼ melhorando / ▲ piorando) e **Ver dados**. No gráfico, **Total** / **Por módulo** (uma linha por módulo, os 7 de maior volume). Quando a tendência é de alta, **De onde veio a alta** lista os 5 equipamentos e os 5 tipos de problema que mais cresceram entre o primeiro e o último dia. **Problemas mais repetidos (abertos)**: o mesmo tipo (módulo + descrição sem números) em vários equipamentos — candidatos a corrigir em lote, ignorar ou rebaixar. O resultado dos totais fica em memória enquanto os relatórios, as tags e os filtros não mudam (as próximas aberturas são imediatas). A leitura de cada relatório fica em **cache em disco** (`state/cache/relatorios/`, um JSON por relatório, refeito quando o HTML muda; os de relatórios apagados são limpos de hora em hora) — depois de reiniciar o serviço, os totais não precisam reler todos os HTML. Respeita as permissões por grupo (só entram relatórios que o usuário pode ver).
- **Tratativa dos problemas (menu Tratativas):** com o relatório de um módulo aberto **pelo painel**, cada ocorrência ganha o botão **Tratar ▾** (acesso total, ou grupo com **executar** no módulo; leitura só vê). As opções valem para o **mesmo problema no mesmo equipamento** (módulo + equipamento + objeto + descrição, números à parte) e passam a valer na **próxima execução** do módulo:
  - **Resolvido** — a próxima execução confere. Se o problema sumiu (equipamento verificado), a tratativa vira **validado**. Se continua, ele volta no relatório com o aviso "solução não validada" e a tratativa muda para **Solução não validada, verifique o relatório XYZ.** (link para o relatório). Equipamento inalcançável não valida: fica aguardando.
  - **Ignorar** — o problema sai das ocorrências, da contagem e do status; aparece no fim do relatório em **Problemas Suprimidos/Ignorados** (com quem ignorou e o comentário) até a marcação ser removida.
  - **Alterar criticidade** — só naquele equipamento: Crítico, Alerta ou Info. O relatório mostra a nova criticidade com **▲** (aumentou) ou **▼** (reduziu); passando o mouse aparece "Criticidade aumentada/reduzida de X para Y por usuário em data". Rebaixado para Info continua listado nas ocorrências (com a seta), mas não conta como alerta.
  - **Comentários prontos** na janela (clique preenche): `web.marks_comments` no `settings.yaml` (lista; `[]` desliga). **Desfazer** no aviso de confirmação (8 s): volta a marcação anterior ou remove a nova. Na tela **Tratativas**, cada linha tem **Histórico** expansível.
  - Na janela do **Tratar ▾**: **Enter** salva e **Esc** cancela; o **histórico** daquele problema (marcações anteriores, quem, quando, comentário e resultado da validação) aparece na própria janela; ao salvar ou remover, um aviso curto confirma no canto da tela.
  - A tela **Tratativas** lista as ativas e as não validadas (ou todo o histórico), com o relatório onde foi marcada, a observação e **Remover**. Tudo vai para a auditoria (`tratativa`, `tratativa-removida`). Fica em `state/tratativas.json` (660, grupo de `general.state_group`) e entra no backup do `state/`. O arquivo HTML do relatório não muda: o botão só aparece aberto pelo painel; aberto do disco ou em PDF, o relatório continua estático (setas, avisos e a seção de suprimidos já vêm gravados). As tabelas de detalhe de cada equipamento continuam mostrando a medição original.
- **Paginação:** Totais (problemas), Relatórios, Tratativas, Execuções das agendas, Auditoria e Equipamentos mostram **20** itens por página, com **Por página: 20 · 50 · Todos** (a escolha fica guardada na sessão) e o contador "Mostrando 1–20 de N". Os filtros continuam valendo ao trocar de página.
- **Desempenho:** o painel só relê `settings.yaml` e o inventário quando os arquivos mudam, e lê YAML com o carregador em C (libyaml) quando disponível.
- **Aviso de versão nova:** para quem tem acesso total, uma faixa no topo do painel avisa quando há uma release mais nova que a instalada (com os comandos de atualização). A verificação lê as tags do repositório com `git ls-remote` na pasta da instalação (só leitura, usa as mesmas credenciais do `git pull`), em segundo plano e no máximo a cada 6 h; sem acesso ao repositório, não mostra nada. Desligar: `web.update_check: false`.
- **Execuções das agendas (Configurações → Agendamentos):** cada execução de agenda — pelo cron, pelo botão "rodar agora" ou no terminal — fica registrada em `state/schedule_runs.jsonl` com início, origem (agendamento/cron, painel — usuário, terminal), duração, resultado (OK, alerta, crítico, erro) de cada módulo e o link do relatório gerado. A tabela **Execuções das agendas** filtra por agenda e resultado; a lista de agendas mostra a **última execução** de cada uma. **Interrompida** = começou e não terminou em 6 h. Quem tem acesso total vê também a saída do cron (`logs/schedule.log`, últimas 1.500 linhas). **Agenda que não rodou:** se uma agenda ativa passou do horário previsto (com 20 min de tolerância) sem nenhuma execução registrada, quem tem acesso total vê um aviso na tela **Rede** e em Agendamentos, com o horário previsto, a última execução e o motivo provável (cron não instalado, desatualizado ou ilegível; com o cron certo, veja a saída do cron). Só conta horários depois que o registro começou (`state/schedule_runs.jsonl.since`), para não acusar o passado. **Duração das execuções:** gráfico dos últimos 30 dias com uma linha por agenda (até 8; média, máximo e última de cada), pontos com contorno vermelho nas que terminaram em erro/crítico; o filtro "Agenda" mostra uma só.
- **Tema e modo TV:** no menu, entre o tipo de acesso e **Sair**: o botão de tema alterna **Automático → Claro → Escuro** e fica salvo para cada usuário (vale em qualquer computador); **Modo TV** abre a tela Rede para tela de parede — escuro, fonte maior, relógio, só o essencial (a matriz e a última execução de cada módulo) e recarga automática a cada `web.tv_refresh` segundos (padrão 120; `?refresh=60` e `?theme=light` na URL). A sessão se renova a cada recarga, então a TV não sai do painel.
- **Relatórios — filtros de seleção múltipla:** o texto livre procura também nas tags dos equipamentos do relatório e nos filtros da execução; `#tag` busca a tag exata. **Tags**, **Equipamentos** e **Módulos** são listas com checkbox (com busca quando a lista é grande e **limpar**): marque quantos quiser. Com **duas ou mais tags** aparece a escolha **OU** (equipamentos com qualquer uma) ou **E** (só os que têm todas); vários equipamentos ou vários módulos são sempre **OU**. O filtro fica na URL (`/relatorios?t=core&t=pe&op=and&h=CORE-HW-01&modulo=system&modulo=environment`); `?tag=x` continua valendo. As tags aparecem em cada linha (clique filtra). **Problemas da última leitura** (acima da lista, aberto quando há filtro): críticos e alertas do relatório mais recente de cada módulo do filtro, só dos equipamentos do filtro. O mesmo problema do mesmo equipamento (mesmo objeto e descrição, números à parte) que aparece em mais de um módulo — ex.: equipamento inalcançável no System e no Environment — fica listado só no **primeiro módulo** da ordem de prioridade (padrão: BGP, IGP & MPLS, System, Environment, GPON, BNG, CGNAT; configurável em `web.module_priority`), com "também em: …"; nos outros entra uma linha **REPETIDO** com o link para o primeiro. **Período:** Tudo, últimas 24 h, 7 dias, 30 dias ou **datas escolhidas** (de/até), combinável com as listas — vale para a lista e para os problemas. **Exportar para chamado:** na seção de problemas, **⬇ CSV** (`;`, UTF-8 com BOM — só os problemas únicos, com a coluna "também em"; células que começariam com `=`, `+`, `-` ou `@` ganham um apóstrofo, para o Excel não executar fórmula vinda do texto do equipamento) ou **⬇ PDF** com título opcional (ex.: "Chamado 12345"), logotipo, filtro aplicado, quem gerou e as tabelas por módulo (precisa do Chromium, como os outros PDFs); registrado na auditoria (`exportar-problemas`). **Filtros salvos:** com um filtro aplicado, **Salvar este filtro** com um nome (ex.: "Core Sul"); os filtros salvos aparecem no topo da tela, só para o seu usuário (até 30; mesmo nome substitui; ✕ apaga).
- **PDF e executivo:** em **Relatórios**, cada relatório tem **Gerar PDF** (ou **Regerar PDF**), com título opcional no topo (até 50 caracteres), opção "só equipamentos com problema" e abertura do PDF **em nova aba** — mesmo Chromium/Chrome do `--pdf`. Equipamentos → **Relatório executivo** gera o relatório executivo (últimos 24 h/7/15/30/60/90 dias ou intervalo de datas, módulos, PDF com título, JSON) e lista os já gerados; a opção continua também em **Coletas**. A tela da execução mostra botões para abrir o relatório, o PDF e o JSON gerados.
- **Auditoria:** cada login, falha de login e alteração vai para `logs/web-audit.log` (usuário, IP, ação, alvo — nunca senhas), visível em **Auditoria** para quem tem acesso total. Desde a 1.16.0 a coluna *Ação* mostra um rótulo legível no idioma de quem vê ("Backup gerado", "Login falhou"; o mouse mostra a chave gravada, como `backup-gerado`), a busca acha pelo rótulo ou pela chave e o CSV exportado traz os títulos no idioma, a chave e o rótulo. O arquivo continua com a chave (o encadeamento SHA-256 e a assinatura dependem do texto gravado). Os CSV de problemas (Totais e Relatórios) também saem com títulos, situação e severidade no idioma de quem exporta, e as notas que o próprio painel grava no firewall ("liberado a partir das falhas") e o motivo do bloqueio no servidor aparecem traduzidos.

Configuração opcional no `settings.yaml`:

```yaml
web:
  session_hours: 8        # duração da sessão
  cookie_secure: auto     # auto: Secure quando o acesso chega por HTTPS (X-Forwarded-Proto do nginx); true/false fixa
  hsts: true              # Strict-Transport-Security nas respostas por HTTPS
  http_notice: true       # aviso para administradores quando o painel é acessado sem HTTPS
  behind_proxy: true      # IP do cliente pelo X-Forwarded-For (ou X-Real-IP) do nginx
  trusted_proxies: []     # além do loopback, proxies cujos cabeçalhos valem (ex.: [10.9.0.5/32])
  proxy_hops: 1           # proxies na frente do painel (2 = balanceador + nginx, com $proxy_add_x_forwarded_for)
  require_2fa_admin: false # true = todo acesso total exige o aplicativo autenticador (padrão: 2FA por usuário)
  mfa_notice: true        # aviso no topo para quem está sem 2FA
  tv_refresh: 120         # modo TV: recarrega a cada N segundos (30 a 3600)
  update_check: true      # aviso de versão nova para quem tem acesso total (git ls-remote a cada 6 h)
  module_priority: [system, environment, bgp]   # Relatórios → problemas: onde fica o repetido (os outros módulos vêm depois, na ordem padrão)
  marks_comments:         # comentários prontos da janela "Tratar" (lista; [] desliga)
    - Manutenção programada
    - Falso positivo
    - Equipamento em desativação
    - Chamado aberto com a operadora
    - Corrigido em campo
    - Aguardando janela de manutenção
```

O painel PHP (`web/index.php`, README seção 2.3 — Modo A) continua disponível como visualizador sem login; com o painel
web, ele pode ser desativado. Desde a 1.14.0 ele também segue o `general.language`, ou `'language'` no `web/config.php` (env `NOC_LANG`).


**Bloqueio também no servidor (nftables ou fail2ban).** Com `web.firewall.server_ban.method`, bloqueios a partir de
`min_block` (padrão 1 dia; manuais a partir dele ou sem prazo também, `manual: true`) são barrados no firewall do
sistema, antes do nginx — o IP nem chega ao painel. O painel roda sem root, então quem aplica é um componente do
root, instalado uma vez:

```bash
sudo scripts/install_server_ban.sh nftables      # ou: fail2ban · remove para desligar · --dry-run para ver
```

e, no `config/settings.yaml`:

```yaml
web:
  firewall:
    server_ban: {method: nftables, min_block: 1d}
```

| Método | Como funciona | Desbloquear no painel |
|---|---|---|
| `nftables` | Timer de 1 min roda `/usr/local/sbin/noc-toolkit-nft-sync` (cópia root:root do `scripts/nft_sync.py`, só biblioteca padrão — o root nunca executa código da pasta da instalação). Ele lê `state/web_firewall.json` e recria de uma vez a tabela `inet noc_toolkit`: conjuntos `ban4`/`ban6` com o prazo de cada bloqueio e `drop` nas portas `ports`. Aceita redes. Conferir: `sudo nft list table inet noc_toolkit` | sai na próxima sincronização (até 1 min) |
| `fail2ban` | O painel escreve `… noc-toolkit BAN <ip>` em `logs/web-firewall.log`; o jail `noc-toolkit` (`maxretry = 1`, `bantime` = `--bantime` do instalador, ação `nftables-multiport`) bloqueia. Só IPs (redes: use nftables). Conferir: `sudo fail2ban-client status noc-toolkit` | o fail2ban não lê desbloqueios: o painel mostra o comando `sudo fail2ban-client set noc-toolkit unbanip IP` |

**Situação da sincronização** (tela do Firewall, quadro "Bloqueio no servidor", e `web-firewall list`): o
sincronizador grava em `/run/noc-toolkit/nft-sync.json` quando rodou, se deu certo e uma assinatura do que aplicou
(bloqueios, país e portas). O painel compara com o que deveria estar lá: **Sincronizado**; **Aguardando
sincronização** (mudou há menos de 1 min, ou portas diferentes entre o settings.yaml e o `--ports` do instalador);
**Sincronização parada** (mais de 3 min sem rodar: confira o timer); **Erro** (com a mensagem do `nft`); **Não
instalado**. No fail2ban o painel não consegue ler o estado (só o root) e mostra o comando para conferir.

**Bloqueio por país** (`web.firewall.geo.allow_countries`, ex.: `[BR]`): só esses países abrem o painel; quem vem
de fora recebe "Acesso bloqueado" (403). Redes privadas, loopback e a **lista branca** sempre passam — use-a para um
técnico fora do país. As redes de cada país vêm das listas agregadas do ipdeny.com (`geo.source_v4`/`source_v6` para
outra fonte https com `{cc}`) e ficam em `state/geoip/allow.json`:

```bash
noc-toolkit web-firewall geo-update                    # baixa as redes dos países do settings.yaml
noc-toolkit web-firewall geo-update --from-file BR=br.txt   # servidor sem internet: uma rede por linha
```

ou o botão **Atualizar redes** na tela. Atualize toda semana — o instalador põe um timer (segunda, 4h, como o
usuário do painel, nunca root):

```bash
sudo scripts/install_server_ban.sh geo      # noc-toolkit-geo-update.timer; "remove" tira
```

A tela do Firewall mostra o quadro **Atualização automática das listas de países**: **Em dia**, **Última falhou**
(com o erro), **Parada** (mais de 8 dias sem o agendamento rodar) ou **Sem agendamento**, a data da última
atualização automática e as 5 últimas atualizações de qualquer origem (agendamento, linha de comando ou botão do
painel, com quem clicou). Histórico em `state/geoip/updates.json`; o `web-firewall list` mostra o mesmo resumo.

**País de cada IP.** A lista de falhas de login, os bloqueios ativos e o aviso da tela inicial mostram o país de cada
IP (verde = país permitido, laranja = fora dele; "rede local" para privadas). Vem da base **DB-IP lite** (CC BY 4.0,
"IP Geolocation by DB-IP"), baixada pelo mesmo `geo-update` (botão ou timer) uma vez por mês para
`state/geoip/countries.bin`; liga mesmo sem bloqueio por país. Desligar: `web.firewall.geo.lookup: false`. Servidor
sem internet: `geo-update --lookup-file dbip-country-lite-AAAA-MM.csv.gz`. Para não trancar todo
mundo fora: **sem a lista, ninguém é bloqueado por país** (a tela avisa), e uma lista baixada pequena demais (menos
de 20 redes) é recusada, mantendo a anterior. Com `server_ban.method: nftables` (e `geo.server: true`, o padrão), o
país vale também no nftables (só nas portas do painel); o fail2ban não faz bloqueio por país.

Lista branca vale também aqui: o que entra nela sai do bloqueio de servidor. Na tela, o bloqueio que também está no
servidor ganha a etiqueta **servidor**. O `logs/web-firewall.log` registra BAN/UNBAN com os dois métodos.

### `web-firewall` — bloqueios de IP e lista branca do painel

O mesmo estado do menu Configurações → Firewall da aplicação. Útil para se desbloquear quando o painel recusar o seu
IP (rode na pasta da instalação, como o usuário do serviço):

```bash
noc-toolkit web-firewall                           # = list: falhas 24 h, bloqueios ativos e lista branca
noc-toolkit web-firewall unblock 203.0.113.9
noc-toolkit web-firewall allow 10.10.0.0/16 --note "rede do NOC"
noc-toolkit web-firewall disallow 10.10.0.0/16
noc-toolkit web-firewall block 198.51.100.0/24 --duration 7d --note scanner
noc-toolkit web-firewall nft-sync --print          # regras que o nftables receberia
noc-toolkit web-firewall geo-update                # redes dos países de web.firewall.geo.allow_countries
```

| Opção | Descrição | Padrão |
|---|---|---|
| `list` / `unblock` / `block` / `allow` / `disallow` / `nft-sync` / `geo-update` | Ação (`list` mostra também a política e o bloqueio no servidor; `nft-sync` aplica no nftables — como root, prefira o timer do instalador) | `list` |
| `IP_OU_REDE` | IP ou rede (CIDR) para as ações | — |
| `--duration` | `block`: `10m`, `1h`, `1d`, `7d`, `30d` ou `perm` (sem prazo) | `1h` |
| `--note TEXTO` | Motivo (`block`/`allow`) | — |
| `--print` | `nft-sync`: só mostra as regras, sem aplicar | — |
| `--from-file PAÍS=ARQUIVO` | `geo-update`: redes do país de um arquivo (uma por linha), sem baixar; repita para vários países | baixa do ipdeny.com |
| `--lookup-file ARQUIVO` | `geo-update`: base de países (CSV `início,fim,país`, o `.csv.gz` do DB-IP lite) local, sem baixar | baixa do db-ip.com |
| `--force` | `geo-update`: baixa a base de países mesmo se a local já é deste mês | — |

Tudo vai para a Auditoria com o usuário do sistema e IP `cli`.

### `backup` e `restore` — backup completo dos dados

Backup completo da aplicação em `.tar.gz`, pelo menu Configurações → **Backup** do painel (acesso total) ou pela linha de comando:

```bash
noc-toolkit backup                                   # state/backups/noc-toolkit-backup_AAAAMMDD_HHMMSS.tar.gz
noc-toolkit backup --with-reports --label antes-da-migracao
noc-toolkit backup --auto                            # o que o cron roda: backup.auto + envio de backup.remote
noc-toolkit backup --send noc-toolkit-backup_20261211_101500.tar.gz   # só envia um existente
noc-toolkit backup --decrypt noc-toolkit-backup_20261211_101500_automatico.tar.gz.enc   # decifra um baixado do destino
noc-toolkit backup --verify                          # teste de restauração do mais recente do destino (sem restaurar)
noc-toolkit backup --verify --local                  # idem com o mais recente de state/backups
noc-toolkit backup re-encrypt --dry-run              # lista os .enc com scrypt antigo (state/backups)
noc-toolkit backup re-encrypt --remote               # regrava os de state/backups e os do servidor externo
noc-toolkit restore ARQUIVO.tar.gz.enc               # restaura cifrado (senha de NOC_BACKUP_ENCRYPTION_PASSWORD ou pergunta)
noc-toolkit restore state/backups/noc-toolkit-backup_20261211_101500.tar.gz --check   # só confere
noc-toolkit restore state/backups/noc-toolkit-backup_20261211_101500.tar.gz           # pede "RESTAURAR"
noc-toolkit restore ARQUIVO.tar.gz -y                # sem pergunta (scripts)
```

| Opção | Descrição | Padrão |
|---|---|---|
| `--with-reports` (`backup`) | Inclui a pasta de relatórios (pode ficar grande) | não |
| `--label TEXTO` (`backup`) | Identificação no nome do arquivo | — |
| `--auto` (`backup`) | Backup automático: gera com o rótulo `automatico` (relatórios conforme `backup.auto.with_reports`), apaga os automáticos além de `backup.auto.keep` e, com `backup.remote.enabled`, envia e aplica a retenção remota. Resultado em `state/backup_auto.json` e na auditoria; código de saída 1 se o backup ou o envio falhar | — |
| `--verify [NOME]` (`backup`) | Teste de restauração sem restaurar (o que o cron roda): baixa o backup mais recente do servidor externo (ou NOME), decifra se for `.enc`, confere manifesto, SHA-256 e tamanho de cada arquivo e a presença de `config/settings.yaml` e `inventory/devices.yaml`, e apaga a cópia. Falha abre o alarme do painel; sucesso encerra o alarme. Código de saída 1 na falha | — |
| `--local` (`backup`) | Com `--verify`: usa `state/backups` em vez do servidor externo (padrão quando `backup.remote` está desligado) | — |
| `--decrypt ARQUIVO` (`backup`) | Decifra um `.tar.gz.enc` para `.tar.gz` ao lado dele (senha de `NOC_BACKUP_ENCRYPTION_PASSWORD` ou pergunta no terminal). O `restore` decifra sozinho | — |
| `--send ARQUIVO` (`backup`) | Só envia um backup existente (nome em `state/backups` ou caminho) para o servidor de `backup.remote` | — |
| `re-encrypt [ARQUIVO...]` (`backup`; os arquivos são o argumento `files`) | Regrava os backups cifrados (`.tar.gz.enc`) com os parâmetros atuais do scrypt (desde a 1.11: N=2^17, r=8, p=1; até a 1.10: N=2^15). Sem ARQUIVO, todos os `.enc` de `state/backups` com parâmetros mais fracos; com ARQUIVO (nome em `state/backups` ou caminho), só eles. Decifra e cifra em fluxo, sem o backup em claro no disco, e só troca o arquivo depois de conferir a tag do original (senha errada ou arquivo alterado: erro, original intacto); mantém a data do arquivo. Senha de `NOC_BACKUP_ENCRYPTION_PASSWORD` (ou pergunta no terminal). Auditoria `backup-recifrado` | — |
| `--remote` (`backup re-encrypt`) | Também os `.enc` do servidor externo: baixa cada um, regrava e envia de volta com o mesmo nome (o de lá só é trocado se tudo der certo) | só `state/backups` |
| `--force` (`backup re-encrypt`) | Regrava mesmo os que já estão com os parâmetros atuais (sal e nonce novos) | só os antigos |
| `--dry-run` (`backup re-encrypt`) | Só lista o que seria regravado (os do servidor externo só são conferidos depois de baixar) | — |
| `--check` (`restore`) | Só confere o arquivo (manifesto, caminhos), sem restaurar | — |
| `-y`, `--yes` (`restore`) | Não pergunta a confirmação | — |
| `--with-php-config` (`restore`) | Restaura também `web/config.php` (código PHP que o painel PHP carrega com `require`). Sem a opção, o atual fica e o do backup é listado como não restaurado | não restaura |
| `--no-hostkeys` (`restore`) | Não confere as host keys SSH de todos os equipamentos depois | confere, se `ssh.auto_hostkeys` |

| Vai no backup | Não vai |
|---|---|
| `config/`, `inventory/`, `.env` (senhas), `state/` (histórico, usuários do painel com 2FA, grupos, alertas de host key), `web/config.php`, cópia do `logs/web-audit.log`, o known_hosts (`ssh/known_hosts`, de `ssh.known_hosts_file`); relatórios só com `--with-reports` | `state/backups/` (outros backups), saídas de coletas do painel (`state/web_jobs/`), **as chaves das sessões do painel (`state/web_secret.key` e `state/web_secret.prev.key`)**, os contadores de bloqueio (`state/web_throttle.json`), o `.venv` e o código |

- O arquivo tem um `MANIFEST.json` com o SHA-256 de cada arquivo. A restauração **confere tudo antes de gravar**
  (recusa caminhos absolutos, `..`, links e qualquer coisa fora das pastas acima) e **gera antes um backup do estado
  atual** (`..._antes-da-restauracao.tar.gz`).
- Arquivos existentes são reescritos no lugar (mantêm dono e ACL); `.env` e `state/` novos ficam com 600.
- **`web/config.php`** é código PHP (o painel PHP faz `require` dele): só é restaurado com `--with-php-config` (CLI) ou
  com a opção **Restaurar também web/config.php** marcada (painel, backup do servidor ou por arquivo). Do servidor
  externo, nunca.
- Os backups **contêm as senhas**: `state/backups` tem permissão 700 e os arquivos 600. No painel, baixar, restaurar e
  apagar pedem a senha do usuário (restaurar pede também digitar `RESTAURAR`).
- Depois de restaurar, reinicie o painel: `sudo systemctl restart noc-toolkit-web`.
- **Chave das sessões:** `state/web_secret.key` assina os cookies de sessão do painel; quem tem a chave consegue se
  passar por qualquer usuário (sem senha nem 2FA). Por isso ela **nunca vai no backup**, a de um backup antigo é
  ignorada na restauração e a restauração **apaga a chave atual**: o painel gera outra ao reiniciar e todos entram de
  novo. Trocar à mão (ex.: depois de um backup antigo ter saído do servidor): `noc-toolkit web-user rotate-key` e
  reiniciar o painel. O painel também corrige a permissão do arquivo para 600 ao subir.
- **Host keys:** entram no known_hosts só as do backup de equipamentos que ainda não estão nele (nenhuma chave já
  gravada é trocada); em seguida roda o `hostkeys scan` em todos (grava as que faltam, alerta as trocadas).

#### Backup automático e servidor externo

No painel, Configurações → **Backup** tem duas abas: **Backup** (gerar agora, backup automático local, servidor
externo e a lista com baixar, enviar e apagar) e **Restauração** (restaurar um backup do servidor ou um arquivo enviado).

- **Backup automático local** (`backup.auto` no `config/settings.yaml`): diário ou semanal, no horário escolhido,
  mantendo os `keep` automáticos mais recentes em `state/backups` (os gerados à mão nunca são apagados pela retenção).
  Gravar instala a linha no crontab do usuário do serviço, num bloco próprio (instalar as agendas não mexe nele):
  `M H * * D cd <instalação> && flock -n /tmp/noc-toolkit-backup-auto.lock noc-toolkit backup --auto >> logs/backup.log 2>&1`.
  **Executar agora** roda o mesmo processo em segundo plano. A tela mostra o resultado da última execução.
- **Servidor externo** (`backup.remote`): cada backup automático também é enviado para o destino. Protocolos:

| Protocolo | Campos | Observações |
|---|---|---|
| `ftp` | servidor, porta (21), usuário, senha, pasta, `tls` (FTPS explícito, recomendado), `passive`, `tls_verify`, `tls_fingerprint`, `ca_file` | cria a pasta se faltar; envia como `.part` e renomeia no fim; FTPS confere o certificado (abaixo) |
| `sftp` | servidor, porta (22), usuário, senha e/ou chave SSH (`key_file`), pasta | confere a host key no known_hosts; cria a pasta; envia como `.part` e renomeia |
| `scp` | como SFTP | a pasta precisa existir; **não apaga** os antigos (retenção remota indisponível) |
| `s3` | bucket, região, prefixo (`path`), `endpoint` (S3 compatível: MinIO, Wasabi...; vazio = AWS), access key e secret key | assinatura AWS SigV4 própria (sem dependência nova); AWS usa `bucket.s3.<região>.amazonaws.com`, endpoint próprio usa caminho `/<bucket>/` |

  Segredos só no `.env`: `NOC_BACKUP_REMOTE_PASSWORD`, `NOC_BACKUP_KEY_PASSPHRASE` (senha da chave SSH, se tiver),
  `NOC_BACKUP_S3_ACCESS_KEY`, `NOC_BACKUP_S3_SECRET_KEY`. Os campos do painel nunca mostram o valor gravado (em branco
  mantém). `keep` no destino apaga só backups automáticos (`*_automatico.tar.gz`); se a retenção remota falhar, o envio
  continua valendo e a falha aparece como observação. **Testar envio** manda e apaga um arquivo pequeno de teste.
  Host key desconhecida no SFTP/SCP: o teste mostra a fingerprint e o botão **Confiar nesta chave** (grava no
  known_hosts só se a chave ainda for a mesma); chave diferente da gravada é sempre recusada.
  **Certificado no FTPS** (TLS 1.2 ou mais novo): por padrão (`tls_verify: true`) o certificado precisa ser assinado
  por uma CA do sistema, ou pela de `ca_file` (PEM, caminho absoluto), e valer para o nome em `host`. Servidor com
  certificado autoassinado: o teste mostra a fingerprint SHA-256 e o botão **Confiar neste certificado**, que grava
  `tls_fingerprint` (só se o certificado ainda for o mesmo); com ela, vale só aquele certificado, conferido no canal de
  controle e em cada canal de dados, e um certificado diferente é recusado. Também dá para colar a fingerprint
  (`openssl x509 -noout -fingerprint -sha256 -in cert.pem`). `tls_verify: false` sem fingerprint aceita qualquer
  certificado (aviso na aba Backup: quem estiver no caminho pega a senha e troca os backups).
- Na lista de backups, **Enviar para o servidor externo** manda um backup existente na hora.
- **Criptografia** (`backup.remote.encrypt: true`): o backup sai do servidor como `.tar.gz.enc`, cifrado com
  AES-256-GCM e chave derivada da senha por scrypt (N=2^15, r=8, p=1); a tag GCM confere o arquivo inteiro (senha
  errada ou arquivo alterado não geram saída). Senha em `NOC_BACKUP_ENCRYPTION_PASSWORD` no `.env`: no painel,
  **Gerar senha forte** (mostrada uma vez, só para quem gerou e por até 2 minutos; nunca vai no cookie nem na URL) ou defina a sua (mínimo 12), as duas pedem a sua senha do painel. **Guarde a
  senha fora do servidor**: sem ela os backups cifrados não podem ser restaurados. Trocar a senha não recifra os
  antigos. Os parâmetros do scrypt ficam no cabeçalho de cada arquivo: desde a 1.11 os novos saem com N=2^17 (128 MiB
  para derivar a chave, o mínimo recomendado pela OWASP); os antigos (N=2^15) continuam abrindo e são regravados com
  `noc-toolkit backup re-encrypt` (veja as opções acima).
- **Backups locais cifrados** (`backup.encrypt_local: true`, ou **Cifrar os backups locais** na aba Backup): todo
  backup gerado em `state/backups` (manual, automático, CLI e a cópia feita antes de uma restauração) sai como
  `.tar.gz.enc` com a mesma senha `NOC_BACKUP_ENCRYPTION_PASSWORD`; o `.tar.gz` em claro é apagado ao terminar a
  cifragem. Sem a senha no `.env` o backup não é gerado (erro), exceto a cópia antes da restauração, que usa a senha
  digitada para decifrar ou sai em claro com aviso. Restaurar e testar decifram numa cópia temporária, apagada ao
  final. O envio externo manda o `.enc` como está (não cifra duas vezes). Desligado (padrão), os backups locais ficam
  em claro como antes.
- **Criptografia automática** (padrão `backup.remote.encrypt: auto`): o envio é cifrado sempre que existir a senha
  `NOC_BACKUP_ENCRYPTION_PASSWORD`; sem ela, a aba Backup mostra o aviso "os backups saem do servidor SEM
  criptografia". `true` exige a senha (sem ela não envia); `false` nunca cifra. A aba também avisa FTP sem TLS.
- **S3 só por HTTPS** (desde a 1.11): endpoint `http://` é recusado (não grava pela aba Backup, e o envio, a lista e o
  download falham com "endpoint S3 por http:// bloqueado"), porque sem TLS quem estiver no caminho lê e troca os
  backups. Só em laboratório (MinIO local, por exemplo): `backup.remote.allow_http: true` (ou **Permitir endpoint
  http://** na aba), com aviso permanente. O S3 também não segue redirecionamentos: a assinatura (`Authorization`)
  iria junto para outro endereço.
- **Restaurar do servidor externo** (aba Restauração): **Listar backups do servidor externo** conecta no destino
  (FTP, SFTP ou S3; SCP não lista) e mostra os backups do toolkit, cifrados ou não. **Baixar e restaurar** pede a sua
  senha e `RESTAURAR`, baixa para `state/backups` (arquivo parcial nunca fica com o nome final), decifra com a senha do
  `.env` (ou a informada, num servidor novo) e restaura como os outros. A restauração por arquivo também aceita
  `.tar.gz.enc`. Só a criptografia prova que o backup foi gerado por quem tem a senha (o SHA-256 do manifesto só
  confere o arquivo com ele mesmo), então, para quem controla o destino ou intercepta a conexão não conseguir trocar
  o backup: arquivo `.enc` com conteúdo sem criptografia é sempre recusado; backup sem criptografia é recusado quando
  a senha de criptografia está configurada (aparece na lista como "sem criptografia: recusado"); sem senha
  configurada, ele só é restaurado marcando **Restaurar mesmo sem criptografia**. `web/config.php` nunca vem do
  servidor externo. Recusas ficam na auditoria (`backup-externo-recusado`). O teste de restauração do servidor externo
  falha (alarme) nos mesmos casos de arquivo trocado ou sem criptografia com a senha configurada.
- **Teste de restauração** (aba Restauração, `backup.verify`): **Testar agora o backup mais recente** (do servidor
  externo, ou local se ele estiver desligado), **Testar** em cada backup das listas local e externa, e o **teste
  periódico** (diário ou semanal, no horário escolhido, linha `noc-toolkit backup --verify` no mesmo bloco do crontab do
  backup automático). Nada é restaurado: a cópia baixada/decifrada fica numa pasta temporária em `state/backups` e é
  apagada no fim. A tela mostra o último resultado e o histórico (últimos 30 em `state/backup_verify.json`).
- **Alarme de backup**: um teste que falha abre um alarme em **vermelho, no topo de todas as telas, para todos os
  administradores**, com a falha e o botão **Reconhecer alarme** (com observação opcional). Reconhecido, ele vira um
  aviso "aguardando um teste de restauração com sucesso" (também para todos os administradores) e continua contando as
  novas falhas, sem voltar ao vermelho. O primeiro teste com sucesso, manual ou periódico, encerra o alarme (fica o
  registro do último alarme na aba). Auditoria: `backup-teste-restauracao` (com o resultado e a mudança no alarme),
  `backup-alarme-reconhecido`, `backup-teste-restauracao-config`.
- **Aviso na tela Rede** (acesso total): o último backup automático falhou (com o motivo, inclusive do envio) ou está
  atrasado (mais de um dia, ou uma semana no semanal, além de 3 h de tolerância, sem rodar).
- Auditoria: `backup-automatico-config`, `backup-externo-config`, `backup-externo-teste`, `backup-externo-confiar`,
  `backup-automatico`, `backup-automatico-falhou`, `backup-enviado-externo`, `backup-envio-externo-falhou`,
  `backup-cifra-senha`, `backup-externo-baixado`, `backup-externo-baixar-falhou`.

**Auditoria só-acréscimo.** Gerar, baixar, enviar, restaurar e apagar backup (e as falhas e senhas incorretas) ficam
em Configurações → **Auditoria**; pela linha de comando, com o usuário do sistema e IP `cli`. O log `logs/web-audit.log` não tem
função de apagar ou editar no painel nem na CLI, e **a restauração nunca o substitui** (a cópia do backup é só para
consulta). Cada linha leva o SHA-256 da anterior (`prev`): o menu Auditoria mostra "Log íntegro" ou a linha onde o
encadeamento quebra, se alguém mexer no arquivo por fora. O `scripts/install_web.sh` aplica `chattr +a` ao arquivo —
nem o dono consegue apagar ou reescrever; só o root, tirando o atributo (`sudo chattr -a`). Em instalação já feita:

```bash
sudo chattr +a /opt/sistemas/noc-toolkit/logs/web-audit.log && lsattr /opt/sistemas/noc-toolkit/logs/web-audit.log
```

O `cleanup` não mexe nesse arquivo; se usar `logrotate` na pasta `logs/`, deixe-o de fora (com `+a` a rotação falha).

**Assinatura HMAC (1.5.0).** Só o encadeamento não impede quem tem o arquivo de reescrever uma linha e refazer a
corrente inteira de forma coerente. Por isso cada linha nova leva também `mac` = HMAC-SHA256 da linha, com a chave
`logs/.web-audit.key` (600, criada na primeira gravação, **nunca vai no backup**). A tela Auditoria mostra quantas
linhas têm a assinatura conferida, as de antes da assinatura, as assinadas com uma chave que não está no servidor
(log trazido de outra máquina) e, se alguma não conferir, a linha. **Cópia fora do servidor:**
`general.audit_syslog: true` manda cada registro também para o syslog (`noc-toolkit-audit`, facility AUTHPRIV);
encaminhe para um servidor de log central (rsyslog/journald) para ter uma cópia que quem mexe nos arquivos do
toolkit não alcança.

---

## 20. Variáveis de ambiente

Podem ficar no arquivo `.env` na pasta do projeto (proteja com `chmod 600 .env`).

| Variável | Uso |
|---|---|
| `NOC_SSH_USER` / `NOC_SSH_PASSWORD` | Credencial do perfil `default` (nomes definidos em `settings.yaml`) |
| `NOC_JUNIPER_USER` / `NOC_JUNIPER_PASSWORD` | Credencial do perfil `juniper` do exemplo |
| `NOC_SSH_KEY_PASSPHRASE` | Senha da chave SSH, se o perfil usar `key_passphrase_env` |
| `NOC_TOOLKIT_SETTINGS` | Caminho padrão do `settings.yaml` |
| `NOC_TOOLKIT_INVENTORY` | Caminho padrão do inventário |

Ordem de busca da senha: **variável de ambiente → keyring → prompt interativo**. O prompt só aparece se houver terminal.

---

## 21. Códigos de saída

| Código | `bgp`, `ospf-mpls`, `system`, `environment`, `gpon`, `bng` | `bgp-discover`, `ospf-mpls-discover` | `check-config`, `executive-report`, `inventory-import` / outros |
|---|---|---|---|
| `0` | Tudo OK (ou só INFO) / `--dry-run` | Gravado com sucesso / `--dry-run` / `--demo` | OK |
| `1` | Há ALERTAS | Gravado, mas algum equipamento falhou | — |
| `2` | Há ocorrências CRÍTICAS | — | — |
| `3` | Erro de configuração/execução, nenhum alvo | Nenhum equipamento atualizado, sem filtro/`--all`, erro de configuração | Erro (ex.: `--since` depois de `--until`) |

```bash
noc-toolkit bgp -r borda -q
case $? in 0) echo OK;; 1) echo ALERTA;; 2) echo CRÍTICO;; *) echo ERRO;; esac
```

---

## 22. Arquivos gerados

| Arquivo | Gerado por | Permissão |
|---|---|---|
| `reports/bgp_health_AAAAMMDD_HHMMSS.html` | `bgp` | 640 |
| `reports/bgp_health_AAAAMMDD_HHMMSS.json` | `bgp --json` | 640 |
| `reports/bgp_health_..._DEMO.html` | `bgp --demo` | 640 |
| `reports/ospf-mpls_health_AAAAMMDD_HHMMSS.html` / `.json` | `ospf-mpls` / `ospf-mpls --json` | 640 |
| `reports/system_health_AAAAMMDD_HHMMSS.html` / `.json` | `system` / `system --json` | 640 |
| `reports/executivo_quedas_<início>-<fim>_<data-hora>.html` / `.json` | `executive-report` | 640 |
| `state/history.json` | `bgp`, `ospf-mpls` e `environment` (sem `--no-history`; inclui os contadores de interface do `environment`) | 600 |
| `reports/environment_health_AAAAMMDD_HHMMSS.html` / `.json` | `environment` / `environment --json` | 640 |
| `reports/gpon_health_AAAAMMDD_HHMMSS.html` / `.json` | `gpon` / `gpon --json` | 640 |
| `reports/bng_health_AAAAMMDD_HHMMSS.html` / `.json` | `bng` / `bng --json` | 640 |
| `state/bng_cache.json` | `bng` em Huawei com `ip-pool-group` (membros dos grupos, relidos a cada `pool_group_cache_hours`) | 600 |
| `state/events.jsonl` | `bgp`, `ospf-mpls`, `system`, `environment`, `gpon` e `bng` (sem `--no-history`) | 600 |
| `state/events_arquivo/AAAA-MM.jsonl.gz` | eventos com mais de `general.events_archive_days` dias | a do `events.jsonl` |
| `inventory/devices.yaml` (criado ou atualizado) | `bgp-discover`, `ospf-mpls-discover`, `inventory-import` | mantém a original (640 se criado) |
| `inventory/devices.yaml.bak-AAAAMMDD_HHMMSS` | `bgp-discover`, `ospf-mpls-discover`, `inventory-import` (sem `--no-backup`) | mantém a original |
| `logs/noc-toolkit.log` (rotação 5 × 5 MB, senhas mascaradas) | todos | — |

---

## 23. Receitas do dia a dia

```bash
# Primeira configuração
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
noc-toolkit keyring-set default
noc-toolkit check-config

# Popular o inventário com os peers reais (uma vez, depois periodicamente)
noc-toolkit bgp-discover -r borda --dry-run
noc-toolkit bgp-discover -r borda

# Popular o inventário com IGP, LDP, LSPs e serviços L2 esperados
noc-toolkit ospf-mpls-discover -r core --dry-run
noc-toolkit ospf-mpls-discover -r core

# Verificação matinal das bordas
noc-toolkit bgp -r borda --open

# Saúde das caixas (CPU, memória, disco, logs, alarmes)
noc-toolkit system -r core -r borda --open

# Hardware e camada física: fontes, ventiladores, temperatura, sinal óptico e CRC
noc-toolkit environment -r core -r borda --open

# OLTs: PONs fora, ONUs em LOS/dying-gasp e sinal ruim
noc-toolkit gpon -r olt --open

# BNGs e CGNAT: assinantes, pools, RADIUS, licenças, sessões NAT
noc-toolkit bng -r bng -r cgnat --open

# Saúde do núcleo MPLS (IGP + LDP + TE + SR)
noc-toolkit ospf-mpls -r core --open

# Clientes L2 (VPLS/VPWS) nos PEs, com quedas desde a última verificação
noc-toolkit ospf-mpls -r pe -F vpls -F vpws --open

# Após manutenção em enlace de agregação Datacom
noc-toolkit ospf-mpls -p datacom -s "Filial Norte" --open

# Verificação completa com histórico
noc-toolkit bgp --json -q --open

# Incidente em um trânsito: evidência com saídas brutas
noc-toolkit bgp -t transito --include-raw --json --open

# Relatório semanal de quedas para a gestão
noc-toolkit executive-report --days 7 --open

# Depois de uma janela de manutenção em um PE
noc-toolkit bgp -d PE-CSC-01 --open

# Equipamento dando erro: investigar
noc-toolkit bgp -d BORDA-HW-01 -v
tail -50 logs/noc-toolkit.log

# Relatórios e saída do terminal em inglês numa execução
noc-toolkit --lang en system -r core --open
```

---

### `schedule` — agendar execuções por marcação

```
noc-toolkit schedule {list|run|crontab} [TAREFA...] [--file ARQ] [--all] [--dry-run] [--log ARQ]
```

| Opção | Descrição | Padrão |
|---|---|---|
| `list` (`action`) | Tarefas do arquivo, com módulos, filtros, horários (em cron) e quantos equipamentos cada uma pega | — |
| `run TAREFA...` (`jobs`) | Roda agora as tarefas informadas: cada módulo da tarefa, em sequência, com os filtros dela | — |
| `crontab` | Gera as linhas do cron (uma por horário), com `flock` para a mesma tarefa não rodar em dobro | — |
| `--file ARQ` | Arquivo de agendamento | `$NOC_TOOLKIT_SCHEDULE` ou `config/schedule.yaml` |
| `--all` | `run`: todas as tarefas ativas | desligado |
| `--dry-run` | `run`: mostra os comandos e os alvos de cada módulo, sem conectar | desligado |
| `--log ARQ` | `crontab`: arquivo onde o cron grava a saída | `logs/schedule.log` |

O `config/schedule.yaml` (modelo em `config/schedule.example.yaml`, fica fora do git) tem uma lista `jobs`:

```yaml
jobs:
  - name: sul-manha
    modules: [system, environment]      # rodados em sequência
    tags: [regiao-sul]                   # filtros: tags, credential, site, role, platform, device
    at: ["06:00", "18:00"]               # horários HH:MM...
    days: [seg-sex]                      # ...nos dias (seg ter qua qui sex sab dom; padrão: todos)
  - name: senha-legada
    modules: [system]
    credential: [legado]
    cron: "40 7 * * 1"                   # ou uma expressão cron (para intervalos: "*/30 * * * *")
    pdf_only_problems: true              # opções: json, pdf, pdf_only_problems, include_raw, workers
    lang: en                             # idioma dos relatórios desta tarefa (padrão: general.language)
```

Filtros com a mesma regra dos módulos (mesmo campo repetido = OU, campos diferentes = E; nenhum = inventário inteiro).
`enabled: false` desativa sem apagar. Valores são validados (sem espaços nem caracteres de shell) e campos
desconhecidos são recusados. O código de saída do `run` é o pior entre os módulos rodados.

```bash
cp config/schedule.example.yaml config/schedule.yaml      # ajuste
noc-toolkit schedule list                                  # confere
noc-toolkit schedule run sul-manha --dry-run               # alvos e comandos, sem conectar
noc-toolkit schedule run sul-manha                         # roda agora
noc-toolkit schedule crontab                               # linhas para o cron
noc-toolkit schedule crontab | crontab -                   # instala (SUBSTITUI o crontab do usuário)

> Segurança do crontab: textos livres (como `description`) entram no crontab só como comentário de uma linha,
> sem caracteres de controle (quebra de linha, `\r`, tabulação vertical...). Antes de gravar, o painel ainda confere
> o bloco inteiro: qualquer linha que não seja comentário ou uma entrada gerada pelo toolkit (`cd <instalação> && ...`)
> faz a gravação ser recusada.
```

**Execuções simultâneas (fila):** `general.schedule_max_parallel` (padrão `0` = sem limite) define quantas agendas
podem rodar ao mesmo tempo; `general.schedule_queue_minutes` (padrão 30) quanto tempo uma agenda espera na fila por uma
vaga. Cada `schedule run` ocupa uma vaga **por tarefa** (todos os módulos dela) — também o "rodar agora" do painel. Sem
vaga, a saída mostra quem está rodando e a tarefa espera; passado o prazo, ela é **pulada**: código de saída de erro,
linha `PULADA` no log do cron e registro **pulada** (com o motivo) no histórico das agendas do painel. As vagas são
travas `flock` em `state/locks/agenda-vaga-N.lock`: se o processo morrer, a vaga libera sozinha. Pelo painel:
**Configurações → Agendamentos → Execuções simultâneas** (mostra também o que está rodando agora); vale na próxima
execução, sem reinstalar o cron. Auditoria `agendas-limite`. Não confundir com `general.workers` (equipamentos ao
mesmo tempo dentro de cada coleta).

**Logins simultâneos por perfil:** `ssh.max_logins_per_credential` (padrão `0` = sem limite) define quantos logins do
mesmo perfil de credencial podem estar em andamento ao mesmo tempo, somando todas as agendas, coletas manuais e testes de
login do painel. Use quando o TACACS/RADIUS recusa a senha certa por excesso de logins. Só o login espera a vaga: depois
dele, a coleta segue com todos os `workers`. O tempo de espera entra no tempo do equipamento na linha de progresso. O
login no próprio jump host não conta. As vagas são travas em `state/locks/login-<perfil>-*.lock`; se não puderem ser
usadas (ex.: permissão), o login segue sem limite e o log avisa.

No `executaTudo.sh`, cada bloco de região pode virar `noc-toolkit schedule run <tarefa>` (ou `--all`). Os horários
seguem o fuso do servidor; rode o `crontab` de dentro da pasta do toolkit e com o usuário que tem acesso ao `.env`.

---

## 24. Manutenção desta documentação

### Traduções (`scripts/i18n_check.py`)

Textos de tela passam por `_("texto em português")` (Python e telas), `_s(...)` (atributos e textos simples nas
telas), `N_("...")` (constantes traduzidas na hora de exibir) e `_t('...')` (scripts do painel). O painel PHP usa
`t('...')` e o bloco de constantes entre `// i18n:begin` e `// i18n:end` no `web/panel_text.php`; a ajuda das opções em
Configurações → Sistema vem dos comentários do `config/settings.example.yaml`. O catálogo de cada
idioma (`noc_toolkit/i18n/<código>.json`) mapeia o texto em português para a tradução, e o `i18n_check.py` recolhe todas essas fontes.

```bash
python3 scripts/i18n_check.py                 # textos marcados e o que falta em cada idioma
python3 scripts/i18n_check.py --missing en    # lista o que falta em inglês (com o arquivo de origem)
python3 scripts/i18n_check.py --template es   # cria es.json com todos os textos vazios
python3 scripts/i18n_check.py --strict        # código 1 se faltar tradução ou houver placeholder diferente (teste)
```

**Mensagens do log de execução.** O `logs/noc-toolkit.log` é gravado em português, sempre no mesmo formato. A chave de
cada mensagem é o modelo da chamada do logger (`log.warning("Falha em %s: %s", host, exc)`); o `i18n_check.py` recolhe
esses modelos e as traduções ficam na seção `"_log"` do catálogo (`{"Falha em %s: %s": "Failure on %s: %s"}`, com os
mesmos `%s`/`%d` na mesma ordem). O painel compara cada linha com os modelos e mostra a tradução
(`noc_toolkit/core/logmsg.py`). Mensagem de log nova: use `%s` com argumentos (não f-string) para o modelo virar chave.

**Texto sem tradução no código (`scripts/i18n_untranslated.py`).** Procura textos em português fora da tradução no código
Python (`_()`/`N_()`/`gettext()`/`msg()`), nos templates (`_()`/`_s()`), no JavaScript do painel (`_t()`) e no painel PHP
(`t()`). Não contam docstrings, chaves de dicionário, comparações, modelos do logger, a
auditoria, expressões regulares, rotas e chaves (`kebab-case`, `snake_case`). Os textos que ficam em português de
propósito (chaves do histórico, rótulos de métricas, cabeçalhos de CSV, comentários gerados em arquivos) estão em
`scripts/i18n_untranslated.txt`. O teste falha com texto novo fora dessa lista: envolva com `_()` ou, se for de
propósito, marque a linha com `# i18n: ok`.

```bash
python3 scripts/i18n_untranslated.py              # textos novos (código 1 se houver)
python3 scripts/i18n_untranslated.py --all        # todos, inclusive as exceções
python3 scripts/i18n_untranslated.py --update     # regrava a lista de exceções (revise o diff)
```

Esta referência existe em dois arquivos, `docs/COMANDOS.md` (português) e `docs/COMANDOS.en.md` (inglês). Mudança
num comando vai nos dois; o `check_docs.py` e os testes conferem cada um contra a CLI.

### Checagem de segurança (`scripts/security_check.sh`)

O CI roda, no job `security` (exigido pelo "CI ok"), a análise estática do código com `bandit` (severidade e
confiança média ou mais) e o `pip-audit` nas versões travadas do `requirements.lock`. Localmente:

```bash
pip install bandit pip-audit && bash scripts/security_check.sh
```

Além do CI de cada mudança, o workflow **Segurança semanal** (`.github/workflows/security.yml`) roda a mesma checagem
toda segunda às 09:17 UTC, para pegar vulnerabilidade publicada depois da release. Falha gera o e-mail padrão do
GitHub Actions; para rodar na hora: Actions → Segurança semanal → Run workflow. O GitHub desliga agendamentos de
repositórios sem commits por 60 dias (reative na mesma tela).

Exceção no código só com comentário `# motivo  # nosec BXXX` na linha. Exceção de dependência fica no script, com a
justificativa: hoje só `PYSEC-2026-2858`/`CVE-2026-44405` (o paramiko 4.x aceita assinatura RSA com SHA-1, CVSS 3.4).
O toolkit trava o paramiko em 4.x de propósito, porque o 5.0 tirou o SHA-1 que equipamentos antigos exigem; a
mitigação é desligar o SHA-1 (`ssh.legacy_algorithms: false`) e liberar só onde precisa (Equipamentos → SSH com SHA-1).

O script `scripts/check_docs.py` lê a CLI real e confere se este arquivo menciona:

- cada comando, com uma seção própria;
- cada opção, em todas as formas (`-w` e `--workers`);
- cada valor de opções com escolhas fixas (ex.: plataformas);
- cada argumento posicional.

```bash
python scripts/check_docs.py                    # verifica docs/COMANDOS.md e docs/COMANDOS.en.md
python scripts/check_docs.py --doc outro.md     # verifica outro arquivo
```

Saída `0` = documentação completa; `1` = lista os itens faltando. A mesma verificação roda no `pytest` (`tests/test_docs.py`). Assim, um módulo ou opção novo sem documentação faz os testes falharem.

**README e manual:** em cada PR, o job `README e manual (aviso)` do CI roda `scripts/check_docs_touched.py` e avisa quando
o toolkit mudou e nem o README nem o manual mudaram, ou quando só um dos idiomas foi alterado. É só aviso, não reprova o
PR. Localmente: `python scripts/check_docs_touched.py` (compara com `origin/main`).

### Publicar uma versão (tag e release automáticas)

1. Atualize a versão nos três arquivos: `pyproject.toml`, `noc_toolkit/__init__.py` e `web/index.php` (`const VERSION`).
2. Escreva a seção `## [X.Y.Z] - AAAA-MM-DD` no `CHANGELOG.md`.
3. Faça o push para o `main`.

Quando o CI passa, o fluxo **Release** (`.github/workflows/release.yml`):

1. gera os anexos com `scripts/build_release.sh`: o pacote `noc_toolkit-X.Y.Z-py3-none-any.whl`, o
   `noc-toolkit-X.Y.Z-arquivos.tar.gz` (exemplos de `config/` e `inventory/`, `web/`, `docs/`, `.env.example`) e
   `SHA256SUMS` (do `.whl` e do `.tar.gz`; o dos `.lock` fica em `SHA256SUMS.locks`); antes de publicar, instala o `.whl`
   num ambiente limpo, roda as demos de todos os módulos e o `update.sh` com esses anexos (`scripts/check_update.sh`);
2. cria a tag `vX.Y.Z` no commit testado e a release, com a seção do CHANGELOG e os comandos de instalação como notas.

Se a release já existe com o `.whl`, não faz nada. Se existe sem o `.whl`, gera a partir do código da tag e anexa. Para notas escritas à mão
(ex.: uma release que junta várias versões), crie `.github/release-notes/vX.Y.Z.md` — ele tem prioridade.

Conferir antes do push:

```bash
python scripts/release_notes.py --check     # versão igual nos 3 arquivos
python scripts/release_notes.py             # notas que irão para a release
./scripts/build_release.sh                  # gera dist/ e testa o pacote (opcional)
```

### Instalar e atualizar pelas releases (`scripts/update.sh`)

Com o `gh` autenticado (ou `GH_TOKEN` com leitura no repositório), um comando atualiza o servidor:

```bash
/opt/noc-toolkit/scripts/update.sh              # release mais recente
/opt/noc-toolkit/scripts/update.sh v0.16.0      # versão específica — também serve para voltar de versão
/opt/noc-toolkit/scripts/update.sh --check      # só compara a instalada com a mais recente
```

| Opção | Efeito |
|---|---|
| `--dir DIR` | pasta da instalação (padrão: a pasta acima do script, ou `/opt/noc-toolkit`) |
| `--venv DIR` | ambiente Python (padrão: `DIR/.venv`) |
| `--repo DONO/REPO` | repositório (padrão: `ljbernardi/noc-toolkit`) |
| `--force` | reinstala mesmo se já estiver na versão |
| `-y`, `--yes` | não pede confirmação (para `cron`) |
| `--require-attestation` | para se não der para verificar a atestação da release (ex.: sem o `gh`) |
| `--skip-attestation` | não verifica a atestação (servidor sem acesso ao `tuf-repo-cdn.sigstore.dev`); só o SHA256SUMS |

O que ele faz: baixa o `.whl`, o `arquivos.tar.gz` e o `SHA256SUMS`; **confere o SHA256SUMS** (se não bater, apaga o
download e para sem mudar nada); desde a 1.10.0, **confere a atestação de origem** com `gh attestation verify ...
--signer-workflow <repo>/.github/workflows/release.yml` (o `.whl` e o `arquivos.tar.gz` foram gerados pelo workflow de
release do repositório; o SHA256SUMS vem da mesma release e sozinho só prova integridade). Sem o `gh` instalado,
avisa e segue; falha na verificação apaga o download e para. Releases anteriores à 1.10.0 não têm atestação. Depois
instala as dependências **conferidas por hash** (`requirements.hashes.lock` da release, via `scripts/install_deps.sh`,
com `--require-hashes`) e o pacote; atualiza painel web, exemplos, documentação e o próprio script
(arquivo seu que estiver diferente ganha cópia `.bak-<versão anterior>`); confere a versão instalada e roda o
`check-config` e, se houver nginx/PHP-FPM no servidor, o `scripts/check_panel.sh` (PHP, Chromium, permissões dos
relatórios e nginx — só aponta pendências). **Nunca altera** `config/settings.yaml`, `inventory/devices.yaml`, `.env`, `web/config.php`, `state/`
nem `reports/`. Os downloads ficam em `.releases/` (últimas 3 versões), então voltar de versão não depende de internet.
Numa pasta que é clone do repositório, o script se recusa a rodar: nela, use `git pull && bash scripts/install_deps.sh -e .`.

Primeira instalação pelas releases:

```bash
cd /tmp && gh release download vX.Y.Z -R ljbernardi/noc-toolkit --clobber && sha256sum -c SHA256SUMS
sudo mkdir -p /opt/noc-toolkit && sudo chown "$USER" /opt/noc-toolkit
tar xzf /tmp/noc-toolkit-X.Y.Z-arquivos.tar.gz -C /opt/noc-toolkit --strip-components=1
/opt/noc-toolkit/scripts/update.sh -y vX.Y.Z
```

A ferramenta procura `config/settings.yaml` e `inventory/devices.yaml` a partir da pasta em que é executada (ou nas
variáveis `NOC_TOOLKIT_SETTINGS` e `NOC_TOOLKIT_INVENTORY`), por isso rode de `/opt/noc-toolkit`.

### Fluxo de alteração com o `main` protegido

O `main` só aceita alterações por **pull request com o CI verde** (verificação "CI ok", que só passa se os testes
passarem em todas as versões do Python **e** o painel e os scripts passarem no PHP/bash do Debian 12 e 13 — job
`panel-debian`, em contêiner, com o `php-cli` do Debian sem extensões extras, como nos servidores — e do PHP 8.5 e 8.6, job `panel-php`). Push direto no `main` é recusado, inclusive para administradores.

```bash
git switch -c minha-alteracao
# ... editar, atualizar versão e CHANGELOG ...
git push -u origin minha-alteracao
gh pr create --fill            # o CI roda no PR
gh pr merge --squash --delete-branch   # libera quando o "CI ok" fica verde
```

Depois do merge, o CI roda de novo no `main` e o fluxo **Release** publica a tag e a release com os anexos.

