# Referência de comandos — NOC Automation Toolkit v0.5.0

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
7. [`check-config` — validar configuração](#7-check-config--validar-configuração)
8. [`keyring-set` — gravar senha no cofre](#8-keyring-set--gravar-senha-no-cofre)
9. [`list-modules` — listar módulos](#9-list-modules--listar-módulos)
10. [Variáveis de ambiente](#10-variáveis-de-ambiente)
11. [Códigos de saída](#11-códigos-de-saída)
12. [Arquivos gerados](#12-arquivos-gerados)
13. [Receitas do dia a dia](#13-receitas-do-dia-a-dia)
14. [Manutenção desta documentação](#14-manutenção-desta-documentação)

---

## 1. Estrutura geral

```
noc-toolkit [opções globais] <comando> [opções do comando] [filtros]
```

| Comando | O que faz | Conecta nos equipamentos? | Altera arquivos? |
|---|---|---|---|
| `bgp` | Verifica a saúde das sessões BGP e gera relatório HTML | Sim (só leitura) | Relatórios e histórico (`state/`) |
| `bgp-discover` | Descobre os peers BGP e grava em `expected_peers` no inventário | Sim (só leitura) | **Sim**: `devices.yaml` |
| `ospf-mpls` | Verifica OSPF/OSPFv3/IS-IS, LDP (sessões e adjacências), RSVP-TE, SR-MPLS, VPLS e VPWS | Sim (só leitura) | Relatórios e histórico (`state/`) |
| `check-config` | Valida settings, inventário, credenciais e known_hosts | Não | Não |
| `keyring-set` | Grava a senha de um perfil no keyring do sistema | Não | Não (grava no cofre do SO) |
| `list-modules` | Lista os módulos de verificação disponíveis | Não | Não |

As opções globais podem vir **antes ou depois** do comando. As três formas abaixo são equivalentes:

```bash
noc-toolkit -v --inventory inventory/lab.yaml bgp -r borda
noc-toolkit bgp -r borda -v --inventory inventory/lab.yaml
noc-toolkit -v bgp -r borda --inventory inventory/lab.yaml
```

Se a mesma opção aparecer nos dois lugares, **vale a que vem depois do comando**.

---

## 2. Opções globais

Aceitas em qualquer comando, antes ou depois dele (exceto `--version`, que vem antes).

| Opção | Descrição | Padrão |
|---|---|---|
| `--settings ARQUIVO` | Arquivo de configurações | `config/settings.yaml` (ou `$NOC_TOOLKIT_SETTINGS`) |
| `--inventory ARQUIVO` | Arquivo de inventário | `inventory/devices.yaml` (ou `$NOC_TOOLKIT_INVENTORY`) |
| `-v`, `--verbose` | Mostra logs detalhados no console (o arquivo de log sempre é gravado) | desligado |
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

Valem para `bgp`, `bgp-discover` e `ospf-mpls`.

| Opção | Campo do inventário | Regra |
|---|---|---|
| `-d`, `--device NOME` | `name` | nome exato (sem diferenciar maiúsculas) |
| `-s`, `--site SITE` | `site` | valor exato (sem diferenciar maiúsculas) |
| `-r`, `--role FUNÇÃO` | `role` | valor exato (sem diferenciar maiúsculas) |
| `-t`, `--tag TAG` | `tags` | o equipamento tem **pelo menos uma** das tags informadas |
| `-p`, `--platform PLAT` | `platform` (+ `series`) | `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom`, `extreme_exos` ou plataforma+série: `huawei_ne`, `huawei_s`, `juniper_mx`, `juniper_qfx`, `juniper_ex` |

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
-p huawei                            # só Huawei
-p cisco_xe -p cisco_xr              # IOS-XE e IOS-XR
-p datacom -p extreme_exos           # Datacom DmOS e Extreme EXOS
-p huawei_s                          # só switches Huawei linha S
-p juniper_mx -p juniper_qfx         # roteadores MX e switches QFX
-p huawei                            # todos os Huawei (NE, S e sem série)
-r borda -p juniper                  # bordas Juniper
-t transito -s Matriz -p huawei      # trânsito, na Matriz, Huawei
```

> Para conferir a seleção antes de executar: `noc-toolkit bgp <filtros> --dry-run`.
>
> Equipamentos de plataforma que o módulo não suporta são **ignorados com aviso** (ex.: `datacom` e `extreme_exos` no `bgp`).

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

### Relatório HTML

- Status geral, cards de indicadores e tabela de ocorrências (crítico → alerta)
- Detalhe por equipamento: peer, descrição, AS, AF, VRF, estado, uptime, prefixos recebidos/aceitos, OutQ, flaps e observações
- Busca livre (peer, AS, descrição, VRF, equipamento), opção "somente sessões com problema" e botões expandir/recolher
- Tema claro/escuro automático e versão para impressão (Ctrl+P → PDF)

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

Um único comando verifica 8 **features**:

| Feature | O que verifica |
|---|---|
| `ospf` | Adjacências OSPFv2: estado, uptime, interface, área, papel (DR/BDR) |
| `ospfv3` | Adjacências OSPFv3 |
| `isis` | Adjacências IS-IS: estado, nível, interface, tempo desde a última mudança |
| `ldp` | **Sessões** LDP e **adjacências** LDP por interface, com sincronismo IGP↔LDP |
| `rsvp` | LSPs/túneis RSVP-TE de cabeceira: estado e uso de caminho de proteção |
| `sr` | SR-MPLS: prefix-SIDs presentes na tabela de rótulos |
| `vpls` | Serviços VPLS (VSI/VFI/bridge-domain/instância) e seus PWs |
| `vpws` | PWs ponto a ponto (l2vc, l2circuit, xconnect, l2transport) |

Em todas elas o toolkit procura **quedas e flaps**: objeto fora do ar, uptime menor que o limiar, contador de transições (quando o equipamento informa) e o [histórico entre execuções](#histórico-entre-execuções).

```
noc-toolkit ospf-mpls [filtros] [-F FEATURE ...] [-w N] [-o DIR] [--json] [--include-raw] [--open]
                      [--dry-run] [--demo] [--no-history] [-q]
```

| Opção | Descrição | Padrão |
|---|---|---|
| *filtros* | Ver [seção 3](#3-filtros-de-seleção-de-equipamentos) | todo o inventário |
| `-F`, `--feature FEATURE` | Verifica **só** estas features (repetível): `ospf`, `ospfv3`, `isis`, `ldp`, `rsvp`, `sr`, `vpls`, `vpws` | as da plataforma/série |
| `-w`, `--workers N` | Conexões SSH simultâneas | `general.workers` (10) |
| `-o`, `--output-dir DIR` | Pasta dos relatórios | `general.output_dir` (`reports`) |
| `--json` | Também exporta JSON | desligado |
| `--include-raw` | Inclui as saídas brutas no relatório | desligado |
| `--open` | Abre o relatório no navegador | desligado |
| `--dry-run` | Lista alvos e comandos sem conectar | desligado |
| `--demo` | Dados fictícios: 8 equipamentos (Huawei NE e S, Juniper MX e QFX, Cisco XE e XR, Datacom, Extreme) | desligado |
| `--no-history` | Não compara nem grava o histórico | histórico ligado |
| `-q`, `--quiet` | Sem progresso no terminal | desligado |

### Features por plataforma e série (padrão)

| Plataforma / série | ospf | ospfv3 | isis | ldp | rsvp | sr | vpls | vpws |
|---|---|---|---|---|---|---|---|---|
| `huawei_ne` (NetEngine) / `huawei` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `huawei_s` (linha S / CloudEngine S) | ✅ | ✅ | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `juniper_mx` / `juniper` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `juniper_qfx` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — | ✅ |
| `juniper_ex` | ✅ | ✅ | ✅ | — | — | — | — | — |
| `cisco_xe` / `cisco_xr` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `cisco_ios` | ✅ | ✅ | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `cisco_nxos` | ✅ | ✅ | ✅ | ✅ | — | — | — | — |
| `extreme_exos` | ✅ | ✅ | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `datacom` | ✅ | — | — | ✅ | — | — | ✅ ⚠ | ✅ ⚠ |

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

Huawei NE e linha S usam os mesmos comandos (VRP). Juniper MX, QFX e EX também (Junos). A série só muda as features padrão.

**Trocar comandos** (tipos: `ospf`, `ospfv3`, `isis`, `ldp`, `ldp_adj`, `te`, `sr`, `vpls`, `vpws`):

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
noc-toolkit ospf-mpls -F rsvp -F sr                  # só engenharia de tráfego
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

O sincronismo só é avaliado quando o equipamento tem LDP (ao menos uma sessão, ou `ldp.required: true`). Exceções vão em `ldp.sync_exclude` (router-ids) e `ldp.sync_exclude_interfaces`. A checagem por interface usa a adjacência LDP de cada enlace: `display mpls ldp adjacency` (Huawei), `show ldp neighbor` (Junos) ou as fontes de descoberta do `show mpls ldp neighbor` (Cisco e Datacom). Os nomes de interface são normalizados entre comandos (ex.: `GE0/3/1` = `GigabitEthernet0/3/1`, `Te0/0/0/0` = `TenGigE0/0/0/0`).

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
    l2vpn:
      expected_services: [VPLS-CLIENTE-A]
      ignore_services: [VPLS-LAB]
```

### Configuração no `settings.yaml`

```yaml
modules:
  ospf-mpls:
    flap_threshold_minutes: 60
    two_way_is_ok: true
    check_ldp_ospf_sync: true         # OSPF Full sem sessão LDP (router-id)
    check_ldp_interface_sync: true    # IGP sem adjacência LDP no enlace
    l2vpn_max_flaps: 5
    srgb: [16000, 23999]
    features: {}                      # ver "Mudar as features"
    commands: {}                      # ver "Trocar comandos"
```

### Relatório HTML

- **Cards:** equipamentos OK, inalcançáveis, adjacências IGP, sessões LDP, IGP sem LDP, LSPs TE, prefix-SIDs, PWs, críticos e alertas.
- **Por equipamento:** features verificadas e uma seção para cada uma: adjacências IGP (com colunas **Sessão LDP** e **Adj. LDP**), sessões LDP com interfaces, LSPs RSVP-TE, prefix-SIDs SR e L2VPN (serviços e PWs, com uptime e flaps).
- A série aparece ao lado da plataforma (ex.: `huawei NE`, `juniper QFX`).

### Histórico entre execuções

Vale para `bgp` e `ospf-mpls`. Como a execução é manual, uma sessão que cai e volta entre duas verificações passaria despercebida. Por isso, a cada execução o toolkit grava o estado e o uptime de cada objeto (peer BGP, adjacência IGP, sessão LDP, LSP, serviço e PW) em `state/history.json` (permissão 600). Na execução seguinte, compara:

| Situação desde a última verificação | Severidade |
|---|---|
| Estava ativo e o uptime atual é menor que o intervalo: **caiu e voltou** | ALERTA |
| Contador de transições/flaps aumentou: **N novas quedas** | ALERTA |
| Estava ativo e **desapareceu** da saída | ALERTA |
| Estava inativo e agora está ativo: **recuperado** | INFO |

- **Equipamento inalcançável:** mantém o histórico anterior.
- **Desligar:** `--no-history` desliga para aquela execução, e `--demo` nunca usa histórico.
- **Pasta:** `general.state_dir` (padrão `state`).

---

## 7. `check-config` — validar configuração

Valida tudo **sem conectar** nos equipamentos.

```bash
noc-toolkit check-config
noc-toolkit check-config --inventory inventory/lab.yaml
noc-toolkit check-config --settings config/outro.yaml --inventory inventory/outro.yaml
```

Verifica:

| Item | Resultado |
|---|---|
| `settings.yaml` | Formato válido e sem senhas em texto plano |
| Inventário | Campos obrigatórios, plataformas válidas, nomes únicos, grupos existentes, sem senhas |
| Perfis de credencial | Existem e têm usuário e senha/chave definidos (sem mostrar valores) |
| Host keys | Verificação ligada e `known_hosts` existente |
| `.env` | Aviso se estiver legível por outros usuários |

---

## 8. `keyring-set` — gravar senha no cofre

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

## 9. `list-modules` — listar módulos

```bash
noc-toolkit list-modules
```

Mostra nome, título e descrição de cada módulo disponível. Hoje: `bgp` e `ospf-mpls` (IGP & MPLS).

---

## 10. Variáveis de ambiente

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

## 11. Códigos de saída

| Código | `bgp` | `bgp-discover` | `check-config` / outros |
|---|---|---|---|
| `0` | Tudo OK (ou só INFO) / `--dry-run` (vale também para `ospf-mpls`) | Gravado com sucesso / `--dry-run` / `--demo` | OK |
| `1` | Há ALERTAS | Gravado, mas algum equipamento falhou | — |
| `2` | Há ocorrências CRÍTICAS | — | — |
| `3` | Erro de configuração/execução, nenhum alvo | Nenhum equipamento atualizado, sem filtro/`--all`, erro de configuração | Erro |

```bash
noc-toolkit bgp -r borda -q
case $? in 0) echo OK;; 1) echo ALERTA;; 2) echo CRÍTICO;; *) echo ERRO;; esac
```

---

## 12. Arquivos gerados

| Arquivo | Gerado por | Permissão |
|---|---|---|
| `reports/bgp_health_AAAAMMDD_HHMMSS.html` | `bgp` | 640 |
| `reports/bgp_health_AAAAMMDD_HHMMSS.json` | `bgp --json` | 640 |
| `reports/bgp_health_..._DEMO.html` | `bgp --demo` | 640 |
| `reports/ospf-mpls_health_AAAAMMDD_HHMMSS.html` / `.json` | `ospf-mpls` / `ospf-mpls --json` | 640 |
| `state/history.json` | `bgp` e `ospf-mpls` (sem `--no-history`) | 600 |
| `inventory/devices.yaml` (atualizado) | `bgp-discover` | mantém a original |
| `inventory/devices.yaml.bak-AAAAMMDD_HHMMSS` | `bgp-discover` (sem `--no-backup`) | mantém a original |
| `logs/noc-toolkit.log` (rotação 5 × 5 MB, senhas mascaradas) | todos | — |

---

## 13. Receitas do dia a dia

```bash
# Primeira configuração
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
noc-toolkit keyring-set default
noc-toolkit check-config

# Popular o inventário com os peers reais (uma vez, depois periodicamente)
noc-toolkit bgp-discover -r borda --dry-run
noc-toolkit bgp-discover -r borda

# Verificação matinal das bordas
noc-toolkit bgp -r borda --open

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

# Depois de uma janela de manutenção em um PE
noc-toolkit bgp -d PE-CSC-01 --open

# Equipamento dando erro: investigar
noc-toolkit bgp -d BORDA-HW-01 -v
tail -50 logs/noc-toolkit.log
```

---

## 14. Manutenção desta documentação

O script `scripts/check_docs.py` lê a CLI real e confere se este arquivo menciona:

- cada comando, com uma seção própria;
- cada opção, em todas as formas (`-w` e `--workers`);
- cada valor de opções com escolhas fixas (ex.: plataformas);
- cada argumento posicional.

```bash
python scripts/check_docs.py                    # verifica docs/COMANDOS.md
python scripts/check_docs.py --doc outro.md     # verifica outro arquivo
```

Saída `0` = documentação completa; `1` = lista os itens faltando. A mesma verificação roda no `pytest` (`tests/test_docs.py`). Assim, um módulo ou opção novo sem documentação faz os testes falharem.
