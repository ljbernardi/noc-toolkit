# NOC Automation Toolkit

Verificações de rede via SSH (somente leitura) para Huawei, Juniper, Cisco, Datacom e Extreme, com relatório HTML.

| Módulo | Comando | O que verifica | Plataformas |
|---|---|---|---|
| BGP Health Check | `noc-toolkit bgp` / `bgp-discover` | Sessões BGP IPv4/IPv6/VPNv4/VPNv6 | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS) |
| IGP & MPLS Health Check | `noc-toolkit ospf-mpls` | OSPF, OSPFv3, IS-IS, LDP (sessões e adjacências), RSVP-TE, SR-MPLS, VPLS, VPWS | Huawei, Juniper, Cisco, **Datacom DmOS**, **Extreme EXOS** |

**Linhas suportadas:** Huawei **NE** (roteadores) e **linha S** (switches); Juniper **MX** (roteadores), **QFX** e **EX** (switches). Cisco IOS/IOS-XE/IOS-XR/NX-OS, Datacom DmOS e Extreme EXOS / Switch Engine.

**Quedas e flaps:** além do estado atual, o toolkit compara cada execução com a anterior e aponta o que caiu e voltou, o que sumiu e os contadores de queda que aumentaram (ver seção 6).

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).

Detalhes de arquitetura e segurança: [docs/ARQUITETURA.md](docs/ARQUITETURA.md).
Referência completa de comandos, opções e exemplos: [docs/COMANDOS.md](docs/COMANDOS.md).

---

## 1. Requisitos

- Python **3.10+**
- Acesso SSH aos equipamentos a partir da máquina que executa o toolkit
- Usuário somente leitura nos equipamentos (seção 5)

## 2. Instalação

### Linux (Fedora/RHEL/Debian/Ubuntu)

```bash
# Fedora: sudo dnf install python3 python3-pip git
# Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip git
cd noc-toolkit
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[keyring,dev]"     # keyring e dev (pytest) são opcionais
noc-toolkit --version
```

### Windows (PowerShell)

```powershell
cd noc-toolkit
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[keyring,dev]"
```

### Validar a instalação sem acessar a rede

```bash
pytest -q                        # testes dos parsers e regras
noc-toolkit bgp --demo --open        # relatório BGP com dados fictícios
noc-toolkit ospf-mpls --demo --open  # relatório OSPF/MPLS com dados fictícios
```

## 3. Configuração

```bash
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
cp .env.example .env && chmod 600 .env
```

- **settings.yaml**: limiares, timeouts, perfis de credencial, comandos por plataforma.
- **devices.yaml**: equipamentos, grupos, sites, tags e regras BGP por equipamento (`expected_peers`, `ignore_peers`, `min_prefixes`/`max_prefixes`).

Plataformas aceitas: `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom` (DmOS), `extreme_exos` (EXOS / Switch Engine).
Para Huawei e Juniper, informe a **série** (linha do equipamento), que define as features verificadas por padrão:

```yaml
  - {name: CORE-HW-01, host: 10.255.0.1, platform: huawei_ne}     # NetEngine (NE40E, NE8000...)
  - {name: SW-HW-01,   host: 10.255.0.71, platform: huawei_s}     # linha S / CloudEngine S
  - {name: CORE-JN-01, host: 10.255.0.2, platform: juniper_mx}
  - {name: LEAF-01,    host: 10.255.0.81, platform: juniper_qfx}   # também: juniper_ex
  - {name: X, host: 10.0.0.1, platform: huawei, series: s}        # forma equivalente
```
Cada módulo ignora, com aviso, os equipamentos de plataformas que não suporta.

### Credenciais (do mais ao menos recomendado)

1. **Chave SSH** dedicada. No perfil: `key_file: ~/.ssh/id_ed25519_noc`.
2. **Keyring do sistema**, que guarda a senha cifrada no cofre do sistema operacional:
   ```bash
   noc-toolkit keyring-set default
   ```
3. **Arquivo `.env`** com `chmod 600`. O toolkit avisa se a permissão estiver aberta.
4. **Prompt interativo**: sem nada configurado, a senha é pedida ao executar (não aparece na tela).

Senhas **não** são aceitas em `settings.yaml` nem no inventário. O toolkit recusa o arquivo.

### Host keys (proteção contra MITM)

A verificação de host key vem ligada. Antes do primeiro uso, adicione as chaves dos equipamentos ao `known_hosts`:

```bash
ssh noc-ro@10.255.0.1          # aceite após conferir a fingerprint com a fornecida pelo equipamento
# ou, em lote (confira as fingerprints depois):
ssh-keyscan -H 10.255.0.1 10.255.0.11 >> ~/.ssh/known_hosts
```

Para checar a fingerprint no equipamento: Huawei `display ssh server-info` ou `display rsa local-key-pair public`; Juniper `show system ssh host-key`; Cisco `show ip ssh`. Só desative `strict_host_key_checking` em laboratório.

### Conferir a configuração

```bash
noc-toolkit check-config
```

## 4. Uso

```bash
noc-toolkit bgp                              # todos os equipamentos do inventário
noc-toolkit bgp --site Matriz --open         # filtra por site e abre no navegador
noc-toolkit bgp --role borda --tag transito  # filtros combinados
noc-toolkit bgp -d BORDA-HW-01 --include-raw # um equipamento, com saídas brutas no HTML
noc-toolkit bgp --platform juniper --json    # também exporta JSON (histórico/relatório executivo)
noc-toolkit bgp --dry-run                    # mostra alvos e comandos sem conectar
noc-toolkit bgp -w 20                        # 20 conexões simultâneas
noc-toolkit -v bgp                           # logs detalhados no console
noc-toolkit ospf-mpls -r core --open         # OSPF + LDP do núcleo (seção 6)
```

Os relatórios ficam em `reports/bgp_health_AAAAMMDD_HHMMSS.html`. Os logs ficam em `logs/noc-toolkit.log`, com rotação e senhas mascaradas.

**Códigos de saída:** `0` OK · `1` alerta · `2` crítico · `3` erro de execução. Servem para agendamento futuro (cron/systemd).

### Comandos executados por padrão

| Plataforma | Comandos |
|---|---|
| Huawei | `display bgp peer` · `display bgp ipv6 peer` · `display bgp vpnv4 all peer` · `display bgp vpnv6 all peer` |
| Juniper | `show bgp summary \| display xml` |
| Cisco IOS / IOS-XE | `show bgp all summary` |
| Cisco IOS-XR | `show bgp all all summary` |
| Cisco NX-OS | `show bgp all summary vrf all` |

Os comandos podem ser trocados em `settings.yaml` (`modules.bgp.commands`) ou por equipamento (`bgp.commands`). Apenas `show`/`display` são aceitos.

### Regras de avaliação

| Situação | Severidade |
|---|---|
| Sessão fora de Established (Idle, Active, Connect...) | CRÍTICO |
| Sessão derrubada por maximum-prefix (`PfxCt`) | CRÍTICO |
| Peer listado em `expected_peers` não existe no equipamento | CRÍTICO |
| Equipamento inalcançável, falha de autenticação ou host key desconhecida | CRÍTICO |
| Uptime menor que `flap_threshold_minutes` | ALERTA |
| Established sem prefixos, ou fora de `min_prefixes`/`max_prefixes` | ALERTA |
| OutQ maior que `max_out_queue` | ALERTA |
| AS remoto diferente do `remote_as` do inventário | ALERTA |
| Shutdown administrativo, AF/comando não suportado | INFO |
| Peer com `status: disabled` no inventário | não alarma (aparece como DESABILITADO) |

## 5. Descoberta automática de peers (`bgp-discover`)

Conecta no equipamento, coleta **todos** os peers IPv4, IPv6, VPNv4 e VPNv6 (inclusive os de VPN-instance/VRF) e grava em `bgp.expected_peers` do `devices.yaml`:

- `status: disabled`: peer sem conexão (fora de Established) há **mais de 30 dias**. O health check deixa de alarmar.
- `status: enabled`: todos os outros, inclusive os down há menos tempo. Continuam alarmando.

```bash
noc-toolkit bgp-discover -d BORDA-HW-01 --dry-run   # mostra o que mudaria, sem gravar
noc-toolkit bgp-discover -d BORDA-HW-01             # grava (cria devices.yaml.bak-<data>)
noc-toolkit bgp-discover --role borda --days 45     # vários equipamentos, outro limite
noc-toolkit bgp-discover --all                      # inventário inteiro (exige --all de propósito)
noc-toolkit bgp-discover --demo                     # exemplo sem acessar a rede
```

Exemplo do que é gravado:

```yaml
    bgp:
      expected_peers:
        - address: 10.255.0.2
          remote_as: 65000
          afi: [ipv4, vpnv4, vpnv6]
          status: enabled
          discovery: Established (2026-12-06)
        - address: 2001:db8:cafe::2
          vrf: CLIENTE-CORP
          remote_as: 64512
          afi: [ipv6]
          status: disabled
          discovery: Idle há 45d 20h20m (2026-12-06)
```

Comportamento ao gravar:

| Situação | O que acontece |
|---|---|
| Peer novo | Adicionado ao final de `expected_peers` |
| Peer já existente (mesmo endereço + VRF) | Atualiza `remote_as`, `afi`, `status` e `discovery`; mantém `description`, `min_prefixes`, `max_prefixes` e demais campos manuais |
| `pin_status: true` na entrada | O status nunca é alterado pela descoberta (útil para exceções manuais) |
| Peer no inventário que sumiu do equipamento | Mantido e listado na saída com `?`. O health check alarma como "peer esperado não encontrado"; remova à mão se foi desativado |
| Equipamento inalcançável | Não é alterado |
| Arquivo | Comentários e formatação preservados, backup automático, gravação atômica, permissão original mantida |

Limites de cada plataforma:
- **Tempo down desconhecido** (ex.: Cisco `never`): o peer fica `enabled`, pois não dá para provar os 30 dias. A causa aparece em `discovery`.
- **Juniper:** um peer down não informa a família nem a VRF no `show bgp summary`. Ele é gravado sem `afi`; complete à mão se precisar.

O limite de dias padrão fica em `settings.yaml`: `modules.bgp.discover_disable_after_days`.

## 6. IGP & MPLS Health Check (`ospf-mpls`)

Um comando, 8 features: **OSPF, OSPFv3, IS-IS, LDP** (sessões e adjacências), **RSVP-TE, SR-MPLS, VPLS e VPWS**. Cada plataforma e série tem um conjunto padrão; `-F` restringe a execução.

```bash
noc-toolkit ospf-mpls                                # tudo, features padrão por plataforma/série
noc-toolkit ospf-mpls -r core --open                 # núcleo
noc-toolkit ospf-mpls -F ospf -F isis -F ldp         # só IGP + LDP
noc-toolkit ospf-mpls -r pe -F vpls -F vpws          # só L2VPN nos PEs
noc-toolkit ospf-mpls -p huawei_s                    # switches Huawei linha S
noc-toolkit ospf-mpls --demo --open                  # exemplo: NE, S, MX, QFX, XE, XR, Datacom, Extreme
```

| Feature | Principais alertas |
|---|---|
| OSPF / OSPFv3 / IS-IS | Adjacência travada (Init, ExStart, Exchange, Loading, Down), com dica de causa; vizinho esperado ausente; possível flap |
| LDP | Sessão fora de Operational; **IGP Full sem sessão LDP**; **enlace com adjacência IGP sem adjacência LDP** (risco de blackhole de label) |
| RSVP-TE | LSP de cabeceira down; **LSP no caminho de proteção** (primário indisponível) |
| SR-MPLS | Prefix-SID esperado ausente da tabela de rótulos |
| VPLS / VPWS | Serviço ou PW down; **PW com queda recente**; **PW instável** (muitas transições para Up) |
| Todas | **Histórico:** caiu e voltou, desapareceu ou novas quedas desde a última verificação |

Comandos por fabricante, matriz de features, regras completas e configuração: [docs/COMANDOS.md](docs/COMANDOS.md#6-ospf-mpls--igp--mpls-health-check).

**Grau de validação por fabricante:**
- **Huawei (NE/S), Juniper (MX/QFX/EX) e Cisco:** formatos conhecidos desses sistemas, cobertos por amostras e testes.
- **Extreme EXOS:** formatos da documentação oficial da Extreme. RSVP-TE e IS-IS ainda precisam ser validados.
- **Datacom DmOS:** driver SSH próprio (o Netmiko não tem driver para DmOS) e comandos com `| nomore`. OSPF e LDP seguem comandos confirmados. Os comandos `show` de VPLS/VPWS não têm documentação pública, então são uma suposição a validar. OSPFv3, IS-IS e RSVP-TE vêm desligados até a validação.
- **Proteção contra falso OK:** se uma saída tiver dados e o parser não reconhecer nada, o equipamento recebe ALERTA "saída não reconhecida". **Valide com `--include-raw` no primeiro uso.**
- **Relógio dos equipamentos:** o uptime de PWs no Huawei e no Junos é calculado a partir de datas, então os equipamentos precisam de NTP.

### Histórico entre execuções (quedas e flaps)

`bgp` e `ospf-mpls` gravam o estado e o uptime de cada objeto em `state/history.json` e comparam com a execução seguinte. Assim, uma sessão ou PW que caiu e voltou **entre** duas verificações manuais aparece como ALERTA, junto com objetos que sumiram e contadores de queda que aumentaram. Use `--no-history` para um teste pontual que não deve afetar o histórico.

## 7. Usuário somente leitura nos equipamentos (recomendado)

**Juniper**
```
set system login user noc-ro class read-only authentication ssh-ed25519 "ssh-ed25519 AAAA..."
```

**Huawei VRP**
```
aaa
 local-user noc-ro password irreversible-cipher <senha>
 local-user noc-ro privilege level 1
 local-user noc-ro service-type ssh
ssh user noc-ro authentication-type password
ssh user noc-ro service-type stelnet
```
Os comandos `display bgp` costumam funcionar no nível 1. Se algum for negado, ajuste o nível com `command-privilege` conforme a versão do VRP.

**Cisco**: IOS/XE com usuário `privilege 1` (ou parser view restrita a `show bgp`, `show ip ospf` e `show mpls ldp`); NX-OS com role `network-operator`; IOS-XR com usergroup somente leitura (ex.: `read-only-tg`).

**Extreme EXOS**
```
create account user noc-ro
```
Contas `user`, diferente de `admin`, executam apenas `show`. A senha é pedida pelo próprio equipamento.

**Datacom DmOS**: crie um usuário local num grupo sem permissão de configuração. Nas versões que conhecemos, o grupo é `audit`; confirme na documentação da versão em uso:
```
config
aaa user noc-ro password <senha> group audit
commit
```

## 8. Solução de problemas

| Sintoma | Causa provável |
|---|---|
| `Host key desconhecida` | Equipamento fora do known_hosts (seção 3) |
| `Timeout` | ACL/firewall, rota ou SSH desabilitado; teste com `ssh -v` |
| `Falha de autenticação` | Credencial errada ou perfil `credential` incorreto no inventário |
| Equipamento antigo não negocia SSH | Ajuste `ssh.disabled_algorithms` ou atualize o SSH do equipamento |
| VPNv4 muito grande dá timeout | Aumente `ssh.read_timeout` |
| `'...' não retornou dados` (INFO) | AF não configurada no equipamento; remova o comando da lista |
| Juniper "sem rpc-reply" | Comando sem `\| display xml` |
| Datacom trava em `--More--` / timeout | Versão do DmOS sem `\| nomore`: ajuste os comandos em `modules.ospf-mpls.commands.datacom` |
| `ospf-mpls` sem vizinhos num Datacom | Layout de saída diferente: rode com `--include-raw` e compare com `noc_toolkit/modules/ospf_mpls/samples/` |
| Coluna LDP "NÃO" num enlace sem MPLS de propósito | Adicione o router-id em `ldp.sync_exclude` ou a interface em `ldp.sync_exclude_interfaces` |
| ALERTA "saída não reconhecida" | Layout diferente do esperado: rode com `--include-raw`, ajuste o comando em `commands` ou envie a amostra para ajustar o parser |
| Uptime de PW negativo, ausente ou estranho (Huawei/Junos) | Relógio do equipamento fora de sincronia: configure NTP |
| Muitos INFO "comando não retornou dados" | Feature não usada naquele equipamento: desligue com `features:` no inventário ou em `settings.yaml` |
| Histórico acusando quedas após troca de equipamento | Apague `state/history.json` (ou só a entrada do equipamento) |

## 9. Estrutura

```
noc-toolkit/
├── config/settings.example.yaml
├── inventory/devices.example.yaml
├── CHANGELOG.md
├── docs/ARQUITETURA.md · docs/COMANDOS.md
├── noc_toolkit/
│   ├── cli.py
│   ├── core/          settings, inventory, credentials, connection, drivers, runner, report, history, models
│   ├── modules/
│   │   ├── base.py    contrato dos módulos
│   │   ├── bgp/       module, parsers, evaluator, discovery, samples/
│   │   └── ospf_mpls/ module, parsers (IGP/LDP), te_sr, l2vpn, evaluator, samples/
│   └── templates/     base.html, bgp_health.html, ospf_mpls_health.html
├── scripts/check_docs.py   confere se docs/COMANDOS.md cobre toda a CLI
└── tests/
```
