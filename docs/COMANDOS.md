# Referência de comandos — NOC Automation Toolkit v0.3.0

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
6. [`check-config` — validar configuração](#6-check-config--validar-configuração)
7. [`keyring-set` — gravar senha no cofre](#7-keyring-set--gravar-senha-no-cofre)
8. [`list-modules` — listar módulos](#8-list-modules--listar-módulos)
9. [Variáveis de ambiente](#9-variáveis-de-ambiente)
10. [Códigos de saída](#10-códigos-de-saída)
11. [Arquivos gerados](#11-arquivos-gerados)
12. [Receitas do dia a dia](#12-receitas-do-dia-a-dia)
13. [Manutenção desta documentação](#13-manutenção-desta-documentação)

---

## 1. Estrutura geral

```
noc-toolkit [opções globais] <comando> [opções do comando] [filtros]
```

| Comando | O que faz | Conecta nos equipamentos? | Altera arquivos? |
|---|---|---|---|
| `bgp` | Verifica a saúde das sessões BGP e gera relatório HTML | Sim (só leitura) | Só gera relatórios |
| `bgp-discover` | Descobre os peers BGP e grava em `expected_peers` no inventário | Sim (só leitura) | **Sim**: `devices.yaml` |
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

Valem para `bgp` e `bgp-discover`.

| Opção | Campo do inventário | Regra |
|---|---|---|
| `-d`, `--device NOME` | `name` | nome exato (sem diferenciar maiúsculas) |
| `-s`, `--site SITE` | `site` | valor exato (sem diferenciar maiúsculas) |
| `-r`, `--role FUNÇÃO` | `role` | valor exato (sem diferenciar maiúsculas) |
| `-t`, `--tag TAG` | `tags` | o equipamento tem **pelo menos uma** das tags informadas |
| `-p`, `--platform PLAT` | `platform` | `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos` |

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
-r borda -p juniper                  # bordas Juniper
-t transito -s Matriz -p huawei      # trânsito, na Matriz, Huawei
```

> Para conferir a seleção antes de executar: `noc-toolkit bgp <filtros> --dry-run`.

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

Comandos executados nos equipamentos:

| Plataforma | Comandos |
|---|---|
| `huawei` | `display bgp peer` · `display bgp ipv6 peer` · `display bgp vpnv4 all peer` · `display bgp vpnv6 all peer` |
| `juniper` | `show bgp summary \| display xml` |
| `cisco_ios` / `cisco_xe` | `show bgp all summary` |
| `cisco_xr` | `show bgp all all summary` |
| `cisco_nxos` | `show bgp all summary vrf all` |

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

## 6. `check-config` — validar configuração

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

## 7. `keyring-set` — gravar senha no cofre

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

## 8. `list-modules` — listar módulos

```bash
noc-toolkit list-modules
```

Mostra nome, título e descrição de cada módulo disponível. Hoje: `bgp`.

---

## 9. Variáveis de ambiente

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

## 10. Códigos de saída

| Código | `bgp` | `bgp-discover` | `check-config` / outros |
|---|---|---|---|
| `0` | Tudo OK (ou só INFO) / `--dry-run` | Gravado com sucesso / `--dry-run` / `--demo` | OK |
| `1` | Há ALERTAS | Gravado, mas algum equipamento falhou | — |
| `2` | Há ocorrências CRÍTICAS | — | — |
| `3` | Erro de configuração/execução, nenhum alvo | Nenhum equipamento atualizado, sem filtro/`--all`, erro de configuração | Erro |

```bash
noc-toolkit bgp -r borda -q
case $? in 0) echo OK;; 1) echo ALERTA;; 2) echo CRÍTICO;; *) echo ERRO;; esac
```

---

## 11. Arquivos gerados

| Arquivo | Gerado por | Permissão |
|---|---|---|
| `reports/bgp_health_AAAAMMDD_HHMMSS.html` | `bgp` | 640 |
| `reports/bgp_health_AAAAMMDD_HHMMSS.json` | `bgp --json` | 640 |
| `reports/bgp_health_..._DEMO.html` | `bgp --demo` | 640 |
| `inventory/devices.yaml` (atualizado) | `bgp-discover` | mantém a original |
| `inventory/devices.yaml.bak-AAAAMMDD_HHMMSS` | `bgp-discover` (sem `--no-backup`) | mantém a original |
| `logs/noc-toolkit.log` (rotação 5 × 5 MB, senhas mascaradas) | todos | — |

---

## 12. Receitas do dia a dia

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

## 13. Manutenção desta documentação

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
