# NOC Automation Toolkit

**Português** · [English](README.en.md)

Verificações de rede via SSH (somente leitura) para Huawei, Juniper, Cisco, Datacom e Extreme, e OLTs GPON Huawei, ZTE, Nokia, FiberHome e Datacom, com relatório HTML.

| Módulo | Comando | O que verifica | Plataformas |
|---|---|---|---|
| BGP Health Check | `noc-toolkit bgp` / `bgp-discover` | Sessões BGP IPv4/IPv6/VPNv4/VPNv6 | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS) |
| IGP & MPLS Health Check | `noc-toolkit ospf-mpls` / `ospf-mpls-discover` | OSPF, OSPFv3, IS-IS, LDP (sessões e adjacências), RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS, EVPN | Huawei, Juniper, Cisco, **Datacom DmOS**, **Extreme EXOS** |
| System Health Check | `noc-toolkit system` | CPU, memória, disco/flash, logs recentes e alarmes ativos | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS), Datacom DmOS |
| Environment Health Check | `noc-toolkit environment` | Fontes, ventiladores, temperatura por sensor, sinal dos ópticos (GBIC/SFP), taxa de erros e CRC | Huawei, Juniper, Cisco (IOS, IOS-XE, IOS-XR, NX-OS), Datacom, Extreme |
| GPON Health Check | `noc-toolkit gpon` | ONUs offline (LOS, dying-gasp) e sinal ruim por PON; PON inteira fora; falta de energia em região | OLTs Huawei (MA5600T/MA5800), ZTE (C300/C320/C600), Nokia ISAM, FiberHome (AN5516 RP1000+/AN6000), Datacom |
| BNG Health Check | `noc-toolkit bng` | Assinantes PPPoE/IPoE e quedas em massa, IPv6 (assinantes e pools NA/PD), pools de IP, RADIUS, licenças; CGNAT opcional (pools NAT, portas, sessões, placas de serviço) | Huawei ME60/NE40E/NE8000, Juniper MX (SPC3 e MS-MPC) |
| CGNAT Health Check | `noc-toolkit cgnat` | CGNAT dedicado, NAT dinâmico (PAT/PBA) e fixo (determinístico/Fixed-NAT): uso de portas dos pools, falhas de tradução, assinantes estourando o bloco, pool reserva, sessões e HA; no A10, % de falhas de alocação de porta por protocolo, configuração do NAT fixo (portas por assinante) e partições L3V | A10 Thunder CGN, Juniper SRX, Hillstone, F5 BIG-IP |
| Relatório executivo | `noc-toolkit executive-report` | Quedas por dia, categoria, equipamento e reincidência; tendência de CPU e disco; evolução do Rx por enlace; assinantes por BNG (com % IPv6) e capacidade dos pools de IP e prefixos IPv6 | — (usa o histórico local) |

**Linhas suportadas:** Huawei **NE** (roteadores), **linha S** (switches) e **OLT** SmartAX; Juniper **MX** (roteadores), **QFX** e **EX** (switches). Cisco IOS/IOS-XE/IOS-XR/NX-OS, Datacom DmOS (roteadores/switches e OLTs), Extreme EXOS / Switch Engine, ZTE ZXA10 C300/C320/C600, Nokia ISAM e FiberHome AN5516 (RP1000+)/AN6000.

**Quedas e flaps:** além do estado atual, o toolkit compara cada execução com a anterior e aponta o que caiu e voltou, o que sumiu e os contadores de queda que aumentaram (ver seção 6).

**Idiomas:** o painel web, o manual de operação e este README estão em português (Brasil) e inglês. Cada usuário do painel escolhe o idioma em Minha conta; o padrão do sistema é `general.language` no `config/settings.yaml` (`pt_BR` ou `en`). Os relatórios (HTML, PDF e o executivo), as mensagens das ocorrências gravadas neles, a linha de comando (ajuda e saída), a ajuda das opções em Configurações → Sistema, o painel PHP e a referência de comandos ([docs/COMANDOS.en.md](docs/COMANDOS.en.md) em inglês) seguem o `general.language`; `--lang en` na linha de comando ou `lang: en` numa agenda troca só aquela execução. No painel com login, os relatórios abertos e as descrições dos problemas aparecem no idioma do usuário. No painel PHP, `'language'` no `web/config.php` (env `NOC_LANG`) tem prioridade. Os arquivos de log (`logs/`) continuam em português. As datas seguem o idioma (31/12/2026 em português, 2026-12-31 em inglês). Trocar o idioma não perde tratativas: a identidade de cada problema é calculada sobre o texto em português. Para acrescentar um idioma, veja [Traduções](#traduções).

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).

Detalhes de arquitetura e segurança: [docs/ARQUITETURA.md](docs/ARQUITETURA.md).
Referência completa de comandos, opções e exemplos: [docs/COMANDOS.md](docs/COMANDOS.md) (inglês: [docs/COMANDOS.en.md](docs/COMANDOS.en.md)).
Dúvidas recorrentes da operação: [15. Perguntas frequentes](#15-perguntas-frequentes).

Autor: [Lucas José Bernardi](https://carreira.bernardi.inf.br/). Licença: [Apache-2.0](LICENSE) (avisos de autoria em [NOTICE](NOTICE)).
Projeto de [bernardi.inf.br](https://bernardi.inf.br). O nome do provedor e do setor que usam o toolkit é
configurado em `general.organization` e `general.department` (ver seção 3).

## Sumário

Manual de operação do dia a dia (telas do painel, rotina do turno, problemas comuns): [`noc_toolkit/web/MANUAL.md`](noc_toolkit/web/MANUAL.md), também no painel pelo menu **Manual**.

- [1. Requisitos](#1-requisitos)
- [2. Instalação](#2-instalação)
  - [2.1 Instalar o toolkit (comum aos dois modos)](#21-instalar-o-toolkit-comum-aos-dois-modos)
  - [2.2 Escolha o modo](#22-escolha-o-modo)
  - [2.3 Modo A — sem autenticação (linha de comando + painel de relatórios)](#23-modo-a--sem-autenticação-linha-de-comando--painel-de-relatórios)
  - [2.4 Modo B — com autenticação (painel web com login)](#24-modo-b--com-autenticação-painel-web-com-login)
- [3. Configuração](#3-configuração)
- [4. Uso](#4-uso)
- [5. Descoberta automática de peers (`bgp-discover`)](#5-descoberta-automática-de-peers-bgp-discover)
- [6. IGP & MPLS Health Check (`ospf-mpls`)](#6-igp--mpls-health-check-ospf-mpls)
- [7. System Health Check (`system`)](#7-system-health-check-system)
- [8. Environment Health Check (`environment`)](#8-environment-health-check-environment)
- [9. GPON Health Check (`gpon`)](#9-gpon-health-check-gpon)
- [10. BNG e CGNAT (`bng`, `cgnat`)](#10-bng-e-cgnat-bng-cgnat)
- [11. Relatório executivo de quedas (`executive-report`)](#11-relatório-executivo-de-quedas-executive-report)
- [12. Usuário somente leitura nos equipamentos (recomendado)](#12-usuário-somente-leitura-nos-equipamentos-recomendado)
- [13. Solução de problemas](#13-solução-de-problemas)
- [14. Estrutura](#14-estrutura)
- [15. Perguntas frequentes](#15-perguntas-frequentes)
  - [15.1 Em qual arquivo a credencial de acesso aos equipamentos é cadastrada?](#151-em-qual-arquivo-a-credencial-de-acesso-aos-equipamentos-é-cadastrada)
  - [15.2 Em qual grupo e com qual plataforma as OLTs devem ser cadastradas?](#152-em-qual-grupo-e-com-qual-plataforma-as-olts-devem-ser-cadastradas)
  - [15.3 Qual role usar para cada tipo de equipamento e o que ela muda?](#153-qual-role-usar-para-cada-tipo-de-equipamento-e-o-que-ela-muda)
  - [15.4 Por que o "Gerar PDF" falha no Ubuntu com "cannot track application process"?](#154-por-que-o-gerar-pdf-falha-no-ubuntu-com-cannot-track-application-process)
  - [15.5 Em uma instalação nova, o check_panel.sh aponta erros no Chromium, na pasta de relatórios, no nginx e no noc-toolkit. Como resolver?](#155-em-uma-instalação-nova-o-check_panelsh-aponta-erros-no-chromium-na-pasta-de-relatórios-no-nginx-e-no-noc-toolkit-como-resolver)
  - [15.6 Perdi o celular com o aplicativo autenticador. Como volto a entrar no painel?](#156-perdi-o-celular-com-o-aplicativo-autenticador-como-volto-a-entrar-no-painel)
  - [15.7 Como faço backup completo e restauro a aplicação em outro servidor?](#157-como-faço-backup-completo-e-restauro-a-aplicação-em-outro-servidor)
  - [15.8 Apareceu "Host key SSH trocada". O que fazer?](#158-apareceu-host-key-ssh-trocada-o-que-fazer)
- [Traduções](#traduções)

---

## 1. Requisitos

- Python **3.10+** (o CI testa de 3.10 a 3.14; no 3.14 e no Debian 12/13, com as dependências do lock conferidas por hash, como nos servidores; toda segunda, os locks são instalados do zero em cada versão)
- Acesso SSH aos equipamentos a partir da máquina que executa o toolkit
- Usuário somente leitura nos equipamentos (seção 12)

## 2. Instalação

O toolkit roda de dois jeitos. **Os dois começam igual** (2.1); depois escolha o modo (2.2).

### 2.1 Instalar o toolkit (comum aos dois modos)

> **Instalar sem clonar:** cada [release](https://github.com/ljbernardi/noc-toolkit/releases) traz o pacote `.whl` e o `noc-toolkit-X.Y.Z-arquivos.tar.gz`. Depois da primeira instalação, atualizar é um comando: `/opt/noc-toolkit/scripts/update.sh` (veja `docs/COMANDOS.md`, seção 24).

#### Linux (Fedora/RHEL/Debian/Ubuntu)

```bash
# Fedora: sudo dnf install python3 python3-pip git
# Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip git
cd noc-toolkit
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
bash scripts/install_deps.sh -e .        # versões exatas testadas, cada pacote conferido pelo SHA-256 (--keyring: com keyring)
pip install -c requirements.lock -e ".[dev]"            # opcional: pytest para rodar os testes
noc-toolkit --version
```

#### Windows (PowerShell)

```powershell
cd noc-toolkit
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -c requirements.lock -e ".[keyring,dev]"     # no Windows, sem o install_deps.sh (bash)
```

O `requirements.lock` trava as versões exatas de todas as dependências (as mesmas testadas na release). Assim uma
biblioteca nova — como o paramiko 5, que removeu os algoritmos SSH com SHA-1 — só entra quando o lock for regerado
(`scripts/lock_deps.sh`), testado e publicado. Sem o `-c requirements.lock` o pip pega as versões mais novas que o
`pyproject.toml` permite.

Desde a 1.10.0, `requirements.hashes.lock` e `requirements-keyring.hashes.lock` têm as mesmas versões com o SHA-256 de
cada arquivo publicado no PyPI. O `scripts/install_deps.sh` (usado pelo `update.sh`, pelo `install_web.sh`, pelo build
da release e pelo CI) instala com `--require-hashes`: um pacote trocado no índice ou no caminho é recusado antes de
instalar. Ele detecta o keyring já instalado (ou use `--keyring`). As releases também têm **atestação de origem**
(Sigstore, gerada pelo workflow `release.yml`): o `update.sh` confere com `gh attestation verify` quando o GitHub CLI
está instalado (`--require-attestation` exige; `--skip-attestation` pula, por sua conta, em servidor sem acesso ao
`tuf-repo-cdn.sigstore.dev`).

#### Validar a instalação sem acessar a rede

```bash
pytest -q                        # testes dos parsers e regras
noc-toolkit bgp --demo --open        # relatório BGP com dados fictícios
noc-toolkit ospf-mpls --demo --open  # relatório OSPF/MPLS com dados fictícios
noc-toolkit system --demo --open     # relatório CPU/memória/disco/logs/alarmes com dados fictícios
noc-toolkit environment --demo --open  # fontes, ventiladores, temperatura, ópticos e CRC com dados fictícios
noc-toolkit gpon --demo --open       # OLTs: ONUs offline e sinal por PON com dados fictícios
noc-toolkit bng --demo --open        # BNGs com e sem CGNAT com dados fictícios
noc-toolkit cgnat --demo --open      # CGNAT dedicado (A10, SRX, Hillstone, F5) com dados fictícios
noc-toolkit executive-report --demo --open   # relatório executivo de quedas (14 dias fictícios)
```

### 2.2 Escolha o modo

| | **Modo A — sem autenticação** | **Modo B — com autenticação** |
|---|---|---|
| O que é | Linha de comando + **painel de relatórios** (nginx + PHP, `web/index.php`), só leitura | **Painel web com login** (`noc-toolkit web`, systemd + nginx) |
| Quem usa | Analistas com acesso ao servidor; painel para consulta na rede interna | Equipe toda pelo navegador, com perfis e grupos |
| Acesso ao painel | Sem login: proteja com `allow`/`deny` por rede e/ou `auth_basic` no nginx | Usuário e senha; **2FA por usuário** (aplicativo autenticador) |
| O que dá para fazer no navegador | Ver relatórios, gerar PDF e relatório executivo | Tudo: equipamentos, importação, credenciais, jump hosts, coletas, agendas, configurações, usuários, backup, auditoria |
| Coletas e agendas | Pela linha de comando e crontab | Pelo painel (coleta sob demanda, agendas instaladas no crontab) ou pela linha de comando |
| Instalação | `sudo scripts/install_panel.sh -n <nome>` | `sudo scripts/install_web.sh -n <nome>` |

Dá para usar os dois ao mesmo tempo (o painel PHP como visualizador sem login numa rede restrita), mas o **Modo B é o
recomendado** para operação em equipe.

### 2.3 Modo A — sem autenticação (linha de comando + painel de relatórios)

Depois do 2.1, configure (seção 3) e rode os módulos pela linha de comando (seção 4) — os relatórios HTML ficam em
`reports/`. Para consultá-los pelo navegador, instale o painel de relatórios:

`web/index.php` lista todos os relatórios HTML da pasta `reports/`, com o mesmo visual dos relatórios:

- **Última execução de cada módulo**, com status (OK / ALERTA / CRÍTICO), data, "há quanto tempo" e aviso quando o módulo não roda há mais de 24h.
- **Relatórios por dia** (gráfico dos últimos 14 dias; clique numa barra para filtrar o dia).
- **Lista completa** agrupada por dia, com hora de geração, módulo, resumo, tamanho e links para o HTML, o PDF (quando gerado com `--pdf`) e o JSON; filtros por texto, módulo, status, período (24h / 7 / 30 dias) e opção de ocultar demonstrações.

**Tema claro / escuro:** o botão no canto do cabeçalho alterna entre **Automático** (segue o sistema), **Claro** e **Escuro**. A escolha fica no navegador e vale para o painel e para todos os relatórios abertos por ele (inclusive em outras abas); os relatórios abertos direto do arquivo também têm o botão. Quem ainda não escolheu vê o **tema padrão**: `'theme' => 'dark'` no `web/config.php` (painel e relatórios abertos por ele) e `general.report_theme` no `settings.yaml` (relatórios abertos direto do arquivo). Na impressão, sempre sai no tema claro.

**Gerar PDF pelo painel:** com o Chromium instalado no servidor (`sudo apt install chromium`), cada relatório da lista tem **Gerar PDF**: um pop-up pede o **nome do arquivo** (até 50 caracteres; caracteres inválidos no Windows/Linux — `< > : " / \ | ? *` — são bloqueados enquanto se digita, e nomes reservados como `CON` e `NUL` são recusados) e a opção "só equipamentos em ALERTA/CRÍTICO". O nome também vai como título no topo do PDF (ex.: "Chamado 12345 - Operadora X"). O PDF é gerado num diretório temporário, baixado e apagado — a pasta `reports/` não é alterada. Um PDF por vez; desligue com `'pdf_generate' => false` no `web/config.php`. Não precisa de extensões extras do PHP; se algo falhar, o pop-up mostra o motivo e o detalhe vai para o log do PHP-FPM (`journalctl -u "php*-fpm"`).

**Gerar relatório executivo pelo painel:** o botão **📊 Gerar relatório executivo** (no topo) abre um pop-up com o
período (1, 7, 15, 30 ou 90 dias) e o módulo, roda o `noc-toolkit executive-report` no servidor e abre o resultado
numa aba nova. Ele só lê o histórico (`state/events.jsonl`) e não acessa a rede. Se o PHP puder gravar na pasta de
relatórios, o arquivo entra na lista do painel; senão, é só exibido. O botão aparece quando o painel acha o toolkit
em `<instalação>/.venv/bin/noc-toolkit` — a pasta acima de `web/`; senão, a pasta acima da de relatórios (ou `toolkit_dir`/`toolkit_bin` no `web/config.php`;
`'exec_generate' => false` desliga). O usuário do PHP-FPM (`www-data`) precisa **ler** o histórico e o `settings.yaml`.
Para o histórico, o recomendado é o **grupo**, que funciona em qualquer sistema de arquivos e não se perde: ponha
`state_group: www-data` em `general:` no `config/settings.yaml` (o toolkit grava o `events.jsonl` com permissão 640 e
esse grupo) e, uma vez, deixe a pasta `state/` no grupo com setgid (o `scripts/install_panel.sh` já faz isso):

```bash
sudo chgrp www-data /opt/noc-toolkit/state /opt/noc-toolkit/state/events.jsonl
sudo chmod 2750 /opt/noc-toolkit/state && sudo chmod 640 /opt/noc-toolkit/state/events.jsonl
sudo apt install acl                       # setfacl (o Debian não instala por padrão)
sudo setfacl -m u:www-data:x /opt/noc-toolkit/config
sudo setfacl -m u:www-data:r /opt/noc-toolkit/config/settings.yaml
# para o arquivo aparecer na lista, a pasta de relatórios precisa aceitar gravação do www-data (opcional):
sudo setfacl -m u:www-data:rwx /opt/noc-toolkit/reports
```

Sem essa leitura, o pop-up mostra o comando exato. O `.env` (senhas) não é necessário e não precisa ser liberado.

**Filtro por marcação:** relatórios rodados com `-t` (ou `-c`, `-s`...) mostram os filtros como etiquetas no resumo
(`#regiao-sul`, `senha legado`) e o painel ganha o seletor **"Todas as marcações"**: escolha uma tag para ver só os
relatórios rodados com ela, ou "Sem filtro de marcação" para os do inventário inteiro. A escolha fica no navegador.

**Busca por tag:** a caixa de busca do painel também procura nas **tags dos equipamentos** de cada relatório (e nas
do filtro `-t`): `regiao` acha os relatórios com `regiao-sul`, `regiao-norte`...; `#regiao-sul` traz só os que têm
exatamente essa tag. Vale para relatórios gerados a partir da v0.44.0 (os anteriores não guardam as tags).

**Modo TV / parede:** `http://painel/?tv=1` (ou o link "modo TV" no cabeçalho) mostra só o essencial para uma tela fixa no CGR — cards, última execução de cada módulo e os 10 últimos relatórios (sem demonstrações), em tema escuro, fonte maior, com relógio e **recarga automática** a cada `tv_refresh` segundos (padrão 120; `?refresh=60` muda na URL, mínimo 30). `?tv=1&theme=light` para telas claras.

É somente leitura: os relatórios são entregues pelo próprio `index.php` (`?view=arquivo.html`), com validação do nome do arquivo, então a pasta `reports/` não fica exposta no nginx.

#### Instalação do painel de relatórios (Debian/Ubuntu)

Com o toolkit em `/opt/noc-toolkit`:

```bash
sudo apt install nginx php-fpm
# o PHP-FPM (www-data) precisa ler os relatórios (criados com permissão 640):
sudo chgrp -R www-data /opt/noc-toolkit/reports
sudo chmod 2750 /opt/noc-toolkit/reports        # setgid: relatórios novos herdam o grupo www-data
sudo chmod 755 /opt/noc-toolkit /opt/noc-toolkit/web
cp /opt/noc-toolkit/web/config.example.php /opt/noc-toolkit/web/config.php   # edite title (os caminhos já são os da instalação)
sudo cp /opt/noc-toolkit/web/nginx.conf.example /etc/nginx/sites-available/noc-toolkit
sudo ln -s ../sites-available/noc-toolkit /etc/nginx/sites-enabled/noc-toolkit
# edite server_name (o fastcgi_pass usa /run/php/php-fpm.sock, que acompanha a versão do PHP instalada)
sudo nginx -t && sudo systemctl reload nginx
sudo /opt/noc-toolkit/scripts/check_panel.sh      # confere PHP-FPM, Chromium, permissões e nginx (só lê)
```

Atalho: `sudo scripts/install_panel.sh -n <nome-do-painel>` faz todos os passos acima (pergunta antes de instalar pacotes, baixar o Chrome e desativar o site `default`; `--dry-run` só mostra) e roda o `check_panel.sh` no fim. Veja a pergunta 15.5.

O `scripts/check_panel.sh` aponta, uma linha por item (OK / AVISO / ERRO), o que falta para o painel: `proc_open` bloqueado em `disable_functions` (sem "Gerar PDF"), `open_basedir`, Chromium ausente ou que não abre como `www-data`, pasta de relatórios sem leitura/setgid para o PHP-FPM, `web/config.php`, o site do nginx (sem site, mostra o `sed` que gera um a partir do `nginx.conf.example` com a pasta da instalação e a versão do PHP-FPM instalada) e o `fastcgi_pass` apontando para um socket que não existe ou para outra versão do PHP (mostra a linha certa). No Ubuntu, o `/usr/bin/chromium-browser` só chama o Chromium **snap**, que não roda como `www-data` ("cannot track application process"): o script reconhece e mostra como instalar o Google Chrome `.deb`; o painel e o `--pdf` escolhem sozinhos o navegador `.deb` antes do snap. Para o botão **Gerar relatório executivo**: se o `noc-toolkit` é encontrado, se o `www-data` lê `state/events.jsonl` e `config/settings.yaml` (quando falha, mostra o **diagnóstico**: o `namei -l` do caminho e a pasta que bloqueia a passagem, o `getfacl` do arquivo — entrada do `www-data` ausente ou **máscara zerada** por um `chmod` depois do `setfacl` —, sistema de arquivos montado sem ACL, e o comando que resolve, inclusive pelo grupo com `general.state_group`) e se grava na pasta de relatórios; como root, **gera um executivo de verdade como `www-data`** (`--days 1`, num temporário apagado em seguida) e mostra os avisos dessa execução — os esperados (o `www-data` não lê o `.env` nem grava o log em arquivo) aparecem como `OK`. Rode como root para os testes como `www-data`; o `update.sh` roda ele sozinho no fim. Em instalação por `git clone`, rode depois do `git pull`.

O painel fica em `http://<servidor>/`; os relatórios abrem em `/?view=<arquivo>.html`. Qualquer outro caminho (inclusive `/index.php` e `/config.php`) responde 404. O `index.php` carrega os `panel_*.php` da mesma pasta: para levar o painel a outro servidor, copie a pasta `web/` inteira.

**Versão do PHP:** o painel é testado a cada mudança no PHP 8.2 e 8.4 (Debian 12 e 13), 8.5 e 8.6. O site gerado pelo exemplo usa `/run/php/php-fpm.sock`, link que o pacote do PHP-FPM no Debian/Ubuntu mantém para a versão em uso (a mais nova, se houver mais de uma), então trocar de versão não exige editar o nginx. Site criado antes, preso a uma versão (ex.: `php8.5-fpm.sock`): troque o `fastcgi_pass` por `unix:/run/php/php-fpm.sock;` e rode `sudo nginx -t && sudo systemctl reload nginx`.

**Fedora/RHEL:** `sudo dnf install nginx php-fpm`; o usuário do PHP-FPM é `apache` (ou `nginx`, conforme `/etc/php-fpm.d/www.conf`), o socket é `/run/php-fpm/www.sock` e não existe `snippets/fastcgi-php.conf` (use `include fastcgi_params;`; o `fastcgi_param SCRIPT_FILENAME` do exemplo continua igual). Com SELinux: `sudo chcon -R -t httpd_sys_content_t /opt/noc-toolkit/web /opt/noc-toolkit/reports`.

**Configuração** do painel (`web/config.php` ou variáveis de ambiente do pool PHP-FPM): `reports_dir` / `NOC_REPORTS_DIR` (mesma pasta de `general.output_dir`; padrão: `<instalação>/reports`, a pasta ao lado de `web/` — instalação em outro caminho, como `/opt/sistemas/noc-toolkit`, funciona sem editar; se o `reports_dir` configurado não existir e o padrão existir, o painel usa o padrão e avisa no topo), `title` / `NOC_TITLE`, `timezone` / `NOC_TIMEZONE`, `max_files` / `NOC_MAX_FILES`.

**Segurança:** os relatórios mostram IPs, nomes e topologia da rede. No `nginx.conf.example` há `allow`/`deny` por rede e `auth_basic` comentados: **ative pelo menos um** antes de expor o painel. O `general.output_dir` deve apontar para uma pasta absoluta (ex.: `/opt/noc-toolkit/reports`), para que relatórios gerados de qualquer diretório apareçam no painel.

**Validar sem nginx:** `NOC_REPORTS_DIR=reports php -S 127.0.0.1:8080 -t web` e abra `http://127.0.0.1:8080`.

### 2.4 Modo B — com autenticação (painel web com login)

O painel com login e dois perfis — **leitura** e **acesso total** — faz pelo navegador o que a linha de comando faz:
cadastro de equipamentos (um a um, em lote ou importando TXT/CSV), tags, perfis de credencial e senhas (gravadas só no
`.env`, nunca exibidas), jump hosts, provedor/setor/logotipo, opções do `settings.yaml`, coletas sob demanda com log
ao vivo, agendas instaladas no crontab, gestão de usuários e grupos, backup e auditoria de cada alteração. Roda como
o dono do toolkit (systemd) em `127.0.0.1:8088`, atrás do nginx. A tela inicial, **Rede**, mostra uma matriz de equipamento
por protocolo com a última leitura de cada um, com filtro por equipamento, site ou tag.

Opcional: **chat com IA** (Claude, Gemini, ChatGPT ou NVIDIA) por um botão suspenso em todas as telas. Exige uma chave de API do
fornecedor, cadastrada em **Configurações → Integração com IA** (onde também se autoriza a consulta aos relatórios), e saída HTTPS do servidor para a internet. Ver o manual, seção 16.

**Instalação num comando** — dependências do painel, serviço systemd, site do nginx, log de auditoria só-acréscimo e
primeiro administrador:

```bash
sudo scripts/install_web.sh -n <IP-ou-nome-do-painel> \
     --tls-cert /etc/ssl/certs/noc-toolkit.crt --tls-key /etc/ssl/private/noc-toolkit.key   # recomendado: HTTPS
sudo scripts/install_web.sh -n <IP-ou-nome-do-painel>          # só HTTP (senha e cookie em texto claro na rede)
```

Opções: `--dir PASTA`, `--user USUARIO` (dono do serviço; padrão: dono da pasta, nunca root), `--port 8088`,
`--admin NOME`, `-y`, `--force` (recria serviço e site), `--dry-run`, `--tls-cert ARQ --tls-key ARQ` (site com HTTPS:
a porta 80 só redireciona para a 443; modelo em `web/nginx-web-https.conf.example`, com o comando para gerar um
certificado autoassinado de teste), `--allow-http` (com o certificado: atende HTTP **e** HTTPS, sem redirecionar e sem
HSTS; modelo em `web/nginx-web-dual.conf.example`). Com HTTPS o painel marca o cookie como `Secure` e envia o HSTS sozinho
(`web.cookie_secure: auto`); sem HTTPS, administradores veem um aviso no topo do painel.

**Depois de instalar:**

1. Entre em `http://<IP-ou-nome-do-painel>/` com o administrador criado.
2. **Verificação em duas etapas (2FA):** vem **desativada por padrão**. Enquanto a conta estiver sem 2FA, o topo do
   painel mostra um aviso recomendando ativar. Cada usuário ativa em **Minha conta**; o administrador ativa ou
   desativa o de cada um em **Configurações → Usuários** (botão **Ativar 2FA / Desativar 2FA**) ou com
   `noc-toolkit web-user 2fa-on|2fa-off NOME`. Para exigir de uma equipe inteira, marque **Exigir 2FA dos
   membros** no grupo (Configurações → Grupos); de todo acesso total, `web.require_2fa_admin: true`.
3. Crie os usuários (Configurações → Usuários; perfil leitura ou acesso total, grupos por módulo).
4. Cadastre credenciais, equipamentos e agendas pelo painel; as opções gerais ficam em **Configurações → Sistema**.

**Atualizar:**

```bash
cd /opt/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo systemctl restart noc-toolkit-web
```

Detalhes, perfis e segurança (firewall da aplicação, proxy/IP do cliente, backup): `docs/COMANDOS.md`, seção 19.

## 3. Configuração

```bash
cp config/settings.example.yaml config/settings.yaml
cp inventory/devices.example.yaml inventory/devices.yaml
cp .env.example .env && chmod 600 .env
```

- **settings.yaml**: identificação, limiares, timeouts, perfis de credencial, comandos por plataforma.

**Identificação do provedor e do setor** — no início do `config/settings.yaml`:

```yaml
general:
  organization: "Nome do Provedor"                 # provedor/empresa
  department: "CGR — Centro de Gerência de Rede"   # setor que roda o toolkit
  logo: config/logo.png                            # opcional: PNG/JPG/SVG até 256 KB
  favicon: config/favicon.png                      # opcional: ícone da aba (PNG/ICO/SVG até 64 KB); vazio = o logo
```

Ou pelo comando, que grava no próprio `settings.yaml` (mantém comentários, dono e ACL; com backup):

```bash
noc-toolkit identity -i                                       # pergunta provedor e setor
noc-toolkit identity -o "Nome do Provedor" -d "CGR — Centro de Gerência de Rede"
noc-toolkit identity --logo config/logo.png
noc-toolkit identity --favicon config/favicon.png             # ícone da aba diferente do logotipo
```

O `scripts/install_panel.sh` pergunta o provedor e o setor quando `organization` está vazio (ou recebe `--org` e
`--dept`) e libera a leitura do logotipo para o painel. O logotipo vai **embutido** em cada relatório (o HTML continua
um arquivo só, sem recurso externo) e aparece ao lado do nome no topo dos relatórios, dos PDFs e do painel. O ícone
da aba do navegador é o `favicon`; sem ele, é o próprio logotipo (um logo largo costuma ficar ilegível em 16×16 —
use uma imagem quadrada).

O texto "Provedor · Setor" aparece no topo, no título da aba e no rodapé de **todos os relatórios** (módulos,
executivo, configuração não salva e os PDFs gerados a partir deles), no **painel web** (título e rodapé, lido do
mesmo `settings.yaml`; `title` no `web/config.php` ou `NOC_TITLE` têm prioridade), no cabeçalho dos arquivos de
comandos sugeridos e no `check-config`. Sem `organization`, aparece só o setor. A chave antiga `report_header`
continua valendo como setor quando `department` não está preenchido. Relatórios já gerados mantêm o cabeçalho com
que foram criados.
- **devices.yaml**: equipamentos, grupos, sites, tags e regras BGP por equipamento (`expected_peers`, `ignore_peers`, `min_prefixes`/`max_prefixes`).

Plataformas aceitas: `huawei`, `juniper`, `cisco_ios`, `cisco_xe`, `cisco_xr`, `cisco_nxos`, `datacom` (DmOS), `extreme_exos` (EXOS / Switch Engine) e, para OLTs, `huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000`, `datacom_olt`.
Para Huawei e Juniper, informe a **série** (linha do equipamento), que define as features verificadas por padrão:

```yaml
  - {name: CORE-HW-01, host: 10.255.0.1, platform: huawei_ne}     # NetEngine (NE40E, NE8000...)
  - {name: SW-HW-01,   host: 10.255.0.71, platform: huawei_s}     # linha S / CloudEngine S
  - {name: CORE-JN-01, host: 10.255.0.2, platform: juniper_mx}
  - {name: LEAF-01,    host: 10.255.0.81, platform: juniper_qfx}   # também: juniper_ex
  - {name: X, host: 10.0.0.1, platform: huawei, series: s}        # forma equivalente
```
Cada módulo ignora, com aviso, os equipamentos de plataformas que não suporta.

### Gerar o inventário a partir de uma lista (TXT)

Em vez de escrever o YAML à mão, monte um TXT com **nome, IP, plataforma, grupo, site, porta SSH e, se quiser,
tags e credencial** (modelos em `inventory/devices.example.txt` e, para planilha, `inventory/devices.example.csv`;
separador `;`, tabulação, `,`, `|` ou espaços):

```text
# nome          ip             plataforma   grupo    site             porta   tags                     credencial
BORDA-JN-01     10.255.0.11    juniper_mx   borda    Matriz           2222    senha-legada+regiao-sul  legado
OLT-NORTE-01    10.30.0.2      zte_c300     olt      "Filial Norte"   22      regiao-norte
```

```bash
cp inventory/devices.example.txt inventory/equipamentos.txt      # edite (fica fora do git)
noc-toolkit inventory-import inventory/equipamentos.txt --dry-run   # prévia
noc-toolkit inventory-import inventory/equipamentos.txt             # cria/atualiza o devices.yaml (com backup)
```

A **porta SSH** fica em cada equipamento (`port: 2222`) e é a usada na conexão por todos os módulos (sem `port`, vale `defaults.port`, 22). Equipamentos já cadastrados só têm atualizados os campos do TXT; regras (`bgp`, `gpon`...), credenciais e comentários são mantidos. **Pela planilha (CSV):** abra `inventory/devices.example.csv` no Excel/LibreOffice (colunas `nome;ip;plataforma;grupo;
site;porta;tags;credencial`), preencha, salve como CSV em `inventory/` e importe igual. Aceita `;` (padrão do Excel em
português) ou `,`, aspas para células com o separador dentro (`"Filial, Norte"`) e tanto UTF-8 quanto o
"CSV (separado por vírgulas)" do Excel (Windows-1252, acentos preservados). Cópias em `inventory/*.csv` ficam fora do git.

```bash
cp inventory/devices.example.csv inventory/equipamentos.csv          # edite na planilha
noc-toolkit inventory-import inventory/equipamentos.csv --dry-run
noc-toolkit inventory-import inventory/equipamentos.csv
```

Linhas com erro (IP, plataforma ou porta inválidos, nome repetido) cancelam a gravação, a menos que se use `--skip-invalid`.

**Marcações (tags)** servem para rodar as verificações só em parte dos equipamentos — por exemplo os de uma senha
específica ou de uma região. Para marcar quem **já está cadastrado** (à mão ou por importação anterior), basta o nome
e a marcação; nada mais do equipamento muda e as tags são somadas às que ele já tem (`--replace-tags` substitui).
As tags são gravadas em minúsculas, com `-` no lugar de `_`/`.`/espaço (`Regiao_Sul` → `regiao-sul`), e aparecem ao
lado do nome de cada equipamento nos relatórios HTML, onde a busca também filtra por elas:

```text
nome;tags;credencial
BORDA-HW-01;senha-legada;legado
SW-ACESSO-07;regiao-sul;
```

```bash
noc-toolkit inventory-import inventory/marcar.txt
noc-toolkit system -t regiao-sul             # só os marcados com regiao-sul
noc-toolkit bgp -c legado                    # só os que usam o perfil de credencial "legado"
noc-toolkit list-devices -t regiao-sul       # confere quem tem a marcação (tags e credencial de cada um)
noc-toolkit check-config                     # quantos por tag/perfil; avisa tags parecidas e tags juntadas (tags: [a+b])
noc-toolkit tag-rename Regiao_Sul regiao-sul # unifica grafias parecidas em todo o inventário (com backup)
noc-toolkit tag-remove senha-legada          # tira a marcação de todo o inventário
noc-toolkit tag-fix --dry-run                # separa tags juntadas no devices.yaml ([a+b] → [a, b]); sem --dry-run grava
noc-toolkit schedule list                    # tarefas por marcação do config/schedule.yaml (horário → módulos → tags)
noc-toolkit schedule crontab                 # gera o cron dessas tarefas
scripts/add_known_hosts.sh -i -t regiao-sul  # host keys só dos marcados
```

Detalhes: [docs/COMANDOS.md](docs/COMANDOS.md#14-inventory-import--gerar-o-inventário-a-partir-de-um-txt).

### Credenciais (do mais ao menos recomendado)

1. **Chave SSH** dedicada. No perfil: `key_file: ~/.ssh/id_ed25519_noc`.

   > **Atenção:** vincule chave a um perfil só quando o usuário desse perfil entra **por chave em todos os equipamentos** que usam o perfil. Com chave e senha no mesmo perfil, o toolkit oferece a chave primeiro e só tenta a senha se o equipamento mantiver a conexão aberta depois de recusar a chave. Equipamentos que desconectam nesse momento (alguns Huawei S, por exemplo) nunca recebem a senha e o login falha com "chave ... recusada e conexão encerrada pelo equipamento; senha não tentada". Para quem entra por senha, use um perfil separado, sem chave.

2. **Keyring do sistema**, que guarda a senha cifrada no cofre do sistema operacional:
   ```bash
   noc-toolkit keyring-set default
   ```
3. **Arquivo `.env`** com `chmod 600`. O toolkit avisa se a permissão estiver aberta.
4. **Prompt interativo**: sem nada configurado, a senha é pedida ao executar (não aparece na tela).

Senhas **não** são aceitas em `settings.yaml` nem no inventário. O toolkit recusa o arquivo.

**Atenção:** `username_env` e `password_env` guardam o **nome de uma variável de ambiente**, não o usuário nem a senha. O usuário pode ir direto no perfil; a senha vai no `.env` (ou no keyring):

```yaml
# config/settings.yaml
credentials:
  default:
    username: noc-ro                  # usuário (texto direto) — ou username_env: NOC_SSH_USER
    password_env: NOC_SSH_PASSWORD    # NOME da variável; o valor fica no .env
```
```bash
# .env (na pasta onde o noc-toolkit é executado; chmod 600 .env)
NOC_SSH_PASSWORD=a_senha_aqui
```
Se `username_env`/`password_env` tiverem algo que não seja um nome de variável (letras maiúsculas, números e `_`), o toolkit para com uma mensagem explicando a correção, sem exibir o valor.

### Host keys (proteção contra MITM)

A verificação de host key vem ligada. Antes do primeiro uso, adicione as chaves dos equipamentos ao `known_hosts`.
Pelo painel (Equipamentos → **Host Keys**) ou pelo `noc-toolkit hostkeys`, que também **alerta quando a chave de um equipamento
muda** e deixa o administrador trocar depois de conferir — e roda sozinho ao importar equipamentos ou restaurar backup
(seção `hostkeys` de [docs/COMANDOS.md](docs/COMANDOS.md); FAQ 15.8):

```bash
noc-toolkit hostkeys                       # grava as que faltam, alerta as trocadas (sem login nos equipamentos)
noc-toolkit hostkeys list                  # trocas pendentes
```

Ou pelo script, que confere contra uma lista de fingerprints de referência (`-r`) e trata também os equipamentos
antigos (só SHA-1) pelo `ssh` do sistema:

```bash
scripts/add_known_hosts.sh -i              # pega do inventory/devices.yaml só os que faltam no known_hosts e adiciona
# ou mantenha a lista à mão em inventory/to_ssh.txt (fica fora do git): um equipamento por linha — "10.255.0.1", "10.255.0.11:2222",
# "10.255.0.11 2222" ou o mesmo formato do inventory-import (nome ip plataforma grupo site porta)
scripts/add_known_hosts.sh                 # → ~/.ssh/known_hosts; -n simula, -k outro arquivo, -T timeout (5 s)
scripts/add_known_hosts.sh -j 30 -T 3      # 30 equipamentos em paralelo (padrão 10)
scripts/add_known_hosts.sh -r inventory/fingerprints.txt   # só grava as chaves que batem com a referência
```

Com `-r`, a conferência das fingerprints é automática. A referência (fica fora do git se for `.txt` em `inventory/`)
tem o IP — ou `[ip]:porta` — e a fingerprint exportada do equipamento, em qualquer um destes formatos:

```text
10.255.0.1   SHA256:+ipQ7jeP2JjFvcQY9XZH6i61Pzzs+FrDF4H3g2WpVi0
10.255.0.11  MD5:3f:a2:...:9c          # ou os 16 pares hex, com ou sem ":"
10.255.0.31  e4:1b:...:07              # 32 pares hex = SHA-256
10.30.0.1    ssh-rsa AAAAB3NzaC1yc2E...  # chave pública no formato OpenSSH
```

Só a chave que confere é gravada. Fingerprint **diferente** da referência não é gravada e aparece como
"ATENÇÃO" (troca de equipamento/chave ou ataque) — código de saída 3. Equipamento sem referência também não é gravado,
a não ser com `-a` (aí vale conferir a olho, como sem o `-r`).

Os equipamentos são consultados em paralelo (`-j`, padrão 10): uma lista grande com muitos inacessíveis leva ~um
timeout por lote, não um por equipamento. O relatório sai na ordem do arquivo. Para cada linha ele pula o que já está
no `known_hosts`, tenta o `ssh-keyscan` e, se o equipamento não responder,
conecta pelo `ssh` com os algoritmos SHA-1 habilitados só para essa conexão. Nesse caso grava a host key e para na
autenticação: não tenta senha nem chave, mas o equipamento pode registrar uma tentativa de login sem sucesso do
usuário `noc-keyscan` (troque com `NOC_KEYSCAN_USER`). No fim mostra a fingerprint de cada chave para conferir, os
equipamentos que só aceitam SHA-1 e os que falharam. Também pode ser feito à mão:

```bash
ssh noc-ro@10.255.0.1          # aceite após conferir a fingerprint com a fornecida pelo equipamento
# ou, em lote (confira as fingerprints depois):
ssh-keyscan -H 10.255.0.1 10.255.0.11 >> ~/.ssh/known_hosts
```

Equipamentos antigos que só falam SSH com SHA-1 (`diffie-hellman-group14-sha1`, chave `ssh-rsa`) podem ficar de fora do `ssh-keyscan`, porque o OpenSSH atual não oferece mais esses algoritmos — e o erro some no `2>/dev/null`. Confira com `ssh-keygen -F <ip>`; se não aparecer, adicione habilitando os algoritmos antigos só para isso:

```bash
ssh -o KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1,diffie-hellman-group-exchange-sha1 \
    -o HostKeyAlgorithms=+ssh-rsa -o StrictHostKeyChecking=accept-new noc-ro@10.255.0.1 exit
```

Para checar a fingerprint no equipamento: Huawei `display ssh server-info` ou `display rsa local-key-pair public`; Juniper `show system ssh host-key`; Cisco `show ip ssh`. Só desative `strict_host_key_checking` em laboratório.

### Conferir a configuração

```bash
noc-toolkit check-config
```

Além de settings, inventário e credenciais, lista os equipamentos do inventário **sem host key no `known_hosts`** —
adicione-os antes de rodar (comandos acima). Depois de uma execução, a seção **Algoritmos SSH negociados** de cada
relatório mostra o que cada equipamento negociou e destaca os que ainda dependem de **SHA-1**, para planejar a
atualização do SSH neles.

## 4. Uso

```bash
noc-toolkit bgp                              # todos os equipamentos do inventário
noc-toolkit bgp --site Matriz --open         # filtra por site e abre no navegador
noc-toolkit bgp --role borda --tag transito  # filtros combinados
noc-toolkit system -t regiao-sul -c legado   # só os marcados com regiao-sul que usam a senha "legado"
noc-toolkit bgp -d BORDA-HW-01 --include-raw # um equipamento, com saídas brutas no HTML
noc-toolkit bgp --platform juniper --json    # também exporta JSON (histórico/relatório executivo)
noc-toolkit bng -d BNG-HW-01 --pdf           # também gera o PDF (todos os módulos; precisa do chromium)
noc-toolkit bgp --pdf-only-problems          # PDF só com os equipamentos em ALERTA/CRÍTICO (para chamados)
noc-toolkit bgp --pdf-only-problems --pdf-title "Chamado 12345 - Operadora X"   # título no topo do PDF
noc-toolkit cleanup --keep-days 90           # apaga HTML/PDF/JSON com mais de 90 dias da pasta de relatórios
noc-toolkit bgp --dry-run                    # mostra alvos e comandos sem conectar
noc-toolkit bgp -w 20                        # 20 conexões simultâneas
noc-toolkit -v bgp                           # logs detalhados no console
noc-toolkit ospf-mpls -r core --open         # OSPF + LDP do núcleo (seção 6)
noc-toolkit system -r core --open            # CPU, memória, disco, logs e alarmes (seção 7)
noc-toolkit environment -r core --open       # fontes, ventiladores, temperatura, ópticos e CRC (seção 8)
noc-toolkit gpon -r olt --open               # ONUs offline e sinal ruim por PON (seção 9)
noc-toolkit bng -r bng --open                # BNG: assinantes, pools, RADIUS, CGNAT (seção 10)
noc-toolkit cgnat --open                     # CGNAT dedicado: A10, SRX, Hillstone, F5 (seção 10)
noc-toolkit executive-report --days 7 --open # quedas e tendências da semana para a gestão (seção 11)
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

Em **todos os módulos**, os Huawei VRP (NE, linha S, CloudEngine — não as OLTs) também rodam `compare configuration`
(só leitura): configuração em execução diferente da salva vira ocorrência **CRÍTICA** "Configuração não salva", e a
seção "Configuração salva" do relatório lista esses equipamentos. A cada execução do `system`, se houver algum,
também sai um HTML só com eles (`config-nao-salva_health_<data>.html`, no painel como "Configuração não salva
(Huawei)"); sem nenhum, o arquivo não é gerado. Desligue com `general.check_saved_config: false`.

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
| **Peer sem descrição** (IPv4 e IPv6), nem na configuração nem em `expected_peers` do inventário | INFO (uma ocorrência por equipamento, com a lista) |
| Peer com `status: disabled` no inventário | não alarma (aparece como DESABILITADO) |

A descrição vem da configuração: `display current-configuration configuration bgp | include description` (Huawei) e
`show running-config | include description` (Cisco IOS/XE), só as linhas de descrição; no Juniper já vem no resumo.
IOS-XR e NX-OS não são verificados (aparecem em "Sem verificação de descrição"). O relatório ganha o card **Peers
sem descrição** (IPv4 · IPv6) e a seção com a lista; o painel mostra um card com a contagem do último `bgp`.
Desligue com `modules.bgp.check_descriptions: false`.

**Comandos sugeridos:** quando há pendências, o `bgp` e o `environment` gravam ao lado do relatório o arquivo
`<modulo>_health_<data>.descricoes.txt`, com os comandos para descrever cada peer/interface no formato do fabricante
(Huawei VRP, Cisco IOS/XE/XR/NX-OS, Juniper, Datacom, Extreme) e `<DESCRICAO>` para preencher. É só um rascunho para a
janela de manutenção — o toolkit **não aplica nada**. O relatório e o painel ("Comandos", na lista de relatórios) têm o
link. Desligue com `description_commands: false` no módulo.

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

Um comando, 10 features: **OSPF, OSPFv3, IS-IS, LDP** (sessões e adjacências), **RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS e EVPN**. Cada plataforma e série tem um conjunto padrão; `-F` restringe a execução.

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
| SR-TE | Policy down; **policy em candidate path de menor preferência** (caminho principal indisponível) |
| VPLS / VPWS | Serviço ou PW down; **PW com queda recente**; **PW instável** (muitas transições para Up) |
| EVPN | Sessão BGP EVPN fora de Established; instância EVPN down ou **degradada** (Junos) |
| Todas | **Histórico:** caiu e voltou, desapareceu ou novas quedas desde a última verificação |

Comandos por fabricante, matriz de features, regras completas e configuração: [docs/COMANDOS.md](docs/COMANDOS.md#6-ospf-mpls--igp--mpls-health-check).

**Grau de validação por fabricante:**
- **Huawei (NE/S), Juniper (MX/QFX/EX) e Cisco:** formatos conhecidos desses sistemas, cobertos por amostras e testes.
- **Extreme EXOS:** formatos da documentação oficial da Extreme. RSVP-TE e IS-IS ainda precisam ser validados.
- **Datacom DmOS:** driver SSH próprio (o Netmiko não tem driver para DmOS) e comandos com `| nomore`. OSPF e LDP seguem comandos confirmados. Os comandos `show` de VPLS/VPWS não têm documentação pública, então são uma suposição a validar. OSPFv3, IS-IS e RSVP-TE vêm desligados até a validação.
- **Proteção contra falso OK:** se uma saída tiver dados e o parser não reconhecer nada, o equipamento recebe ALERTA "saída não reconhecida". **Valide com `--include-raw` no primeiro uso.**
- **Relógio dos equipamentos:** o uptime de PWs no Huawei e no Junos é calculado a partir de datas, então os equipamentos precisam de NTP.

### Descoberta automática (`ospf-mpls-discover`)

Sem itens esperados no inventário, o toolkit só enxerga o que está na saída: um vizinho, PW ou LSP que **sumiu** sem nunca ter sido cadastrado passa despercebido. O `ospf-mpls-discover` resolve isso como o `bgp-discover`: grava vizinhos OSPF/OSPFv3/IS-IS, peers LDP, LSPs RSVP-TE, prefix-SIDs, policies SR-TE, serviços VPLS/VPWS e instâncias/peers EVPN como esperados.

```bash
noc-toolkit ospf-mpls-discover -r core --dry-run   # mostra o que mudaria
noc-toolkit ospf-mpls-discover -r core             # grava (com backup)
noc-toolkit ospf-mpls-discover -r pe -F vpls -F vpws --days 15
```

Campos manuais e comentários são preservados; objetos fora do ar há mais de 30 dias (quando o equipamento informa o tempo) entram como `disabled`. Detalhes: [docs/COMANDOS.md](docs/COMANDOS.md#7-ospf-mpls-discover--descoberta-de-igp-mpls-e-serviços).

### Histórico entre execuções (quedas e flaps)

`bgp` e `ospf-mpls` gravam o estado e o uptime de cada objeto em `state/history.json` e comparam com a execução seguinte. Assim, uma sessão ou PW que caiu e voltou **entre** duas verificações manuais aparece como ALERTA, junto com objetos que sumiram e contadores de queda que aumentaram. Use `--no-history` para um teste pontual que não deve afetar o histórico.

Cada mudança também é anexada a `state/events.jsonl`, a base do relatório executivo (seção 11).

## 7. System Health Check (`system`)

CPU, memória, disco/flash, logs recentes e alarmes ativos, numa única execução.

```bash
noc-toolkit system                               # inventário inteiro
noc-toolkit system -C cpu -C memory -C disk      # só recursos
noc-toolkit system -C logs --hours 4 -d PE-XR-01 # logs das últimas 4 horas
noc-toolkit system --demo --open                 # exemplo
```

| Item | Principais alertas (padrão) |
|---|---|
| CPU / memória / disco | Uso atual: alerta em 70% / 80% / 80%; crítico em 90%. Ajustáveis no `settings.yaml` e por equipamento |
| Pico de CPU (Huawei `Max`) | Pico ≥ 90%: **crítico** se ocorreu nas últimas 4h, **alerta** até 24h, **informação** depois disso (relógio do equipamento; `cpu_peak_*` no `settings.yaml`) |
| Consumidores de CPU (Huawei) | Com CPU acima do limite de alerta, a ocorrência e o relatório mostram os 5 maiores consumidores do momento (tabela `ServiceName/UseRate` do VRP8 ou `TaskName` do VRP5, sem as tarefas ociosas) |
| Logs (24h) | Eventos crit/alert/emerg; 20+ erros na janela; eventos de hardware (FAN, POWER, PSU, TEMP...); reinício do equipamento |
| Alarmes ativos | Critical/Major = crítico; Minor/Warning = alerta; lista `alarm_ignore` para ruído conhecido |
| Plano de gerência (Huawei, Cisco IOS/XE, Juniper) | Telnet, HTTP ou HTTPS habilitados = **crítico**; SSH/VTY ou SNMP sem ACL de origem = alerta. Comandos só de leitura; a configuração de SNMP não entra no relatório. Criticidade ajustável por equipamento (`severity_overrides`). Detalhes em `docs/COMANDOS.md` |

- **Junos:** o syslog não traz severidade, então ela é deduzida por palavras-chave (marcada com `*` no relatório). No disco, só `/`, `/var`, `/config` e `/tmp` são avaliados (pacotes read-only sempre aparecem com 100%).
- **Logs que não terminam de chegar:** se o equipamento não responde ao comando de logs dentro do `ssh.read_timeout`, ou o recusa (Juniper sem permissão), os logs viram ALERTA e CPU, memória, disco e alarmes são verificados normalmente.
- **Datacom:** comandos e formatos ainda não validados em equipamento real (parser genérico); disco não é verificado. **Valide com `--include-raw` no primeiro uso.**
- O bloqueio de comandos passou a aceitar `dir` e pipes de filtro (`| include`, `| match`, `| last N`...). Pipes que gravam ou desviam a saída (`save`, `redirect`, `tee`, `append`) continuam bloqueados.

Comandos por fabricante, regras e configuração: [docs/COMANDOS.md](docs/COMANDOS.md#8-system--system-health-check).

## 8. Environment Health Check (`environment`)

Hardware e camada física numa execução: **fontes**, **ventiladores**, **temperatura por sensor**, **módulos ópticos** (Rx, Tx, temperatura, tensão, corrente) e **erros/CRC** das interfaces físicas.

```bash
noc-toolkit environment                                  # inventário inteiro
noc-toolkit environment -C power -C fans -C temperature  # só hardware
noc-toolkit environment -C optics -t borda               # só sinal óptico
noc-toolkit environment -C errors -d PE-XR-01            # erros/CRC desde a última execução
noc-toolkit environment --demo --open                    # exemplo
```

| Item | Principais alertas |
|---|---|
| Fontes / ventiladores | Falha = crítico; ausente = alerta (ajustável); rotação 0 rpm (IOS-XR) = falha |
| Temperatura | Limiares do próprio equipamento (Minor/Major/Fatal, Upper, Crit Hi...); sem limiar informado: 70/85 °C |
| Ópticos (GBIC/SFP/QSFP) | Rx/Tx/temperatura além dos limiares de **alarme** (crítico) ou **aviso** (alerta) do próprio módulo; Rx a menos de 2 dB do alarme baixo; **sem luz**; pior lane em módulos multi-lane |
| Erros e CRC | **CRCs novos** e **taxa de erros** desde a última execução (os contadores são guardados em `state/`); na primeira execução, só o acumulado (INFO) |
| **Interfaces ativas sem descrição** | ALERTA (uma ocorrência por equipamento, com a lista): interface **up** sem descrição, portas físicas e agregados (Eth-Trunk, ae, Port-channel, Bundle-Ether); loopback, Vlanif, gerência e subinterfaces ficam de fora. Usa a mesma saída dos contadores (`display interface`, `show interfaces`); a descrição padrão do VRP (`HUAWEI, ... Interface`) conta como sem descrição. Card no relatório e no painel. `check_descriptions: false` desliga; `description_exclude` (regex) ajusta quem fica de fora |

- **Contadores:** a taxa de erros só é calculada a partir da **segunda** execução; rode com frequência (ex.: a cada turno) para que o intervalo seja curto e o CRC apareça cedo.
- **Interfaces lógicas** (Eth-Trunk, Port-channel, Bundle-Ether, ae, Vlanif, subinterfaces) ficam de fora: os erros aparecem nas portas físicas.
- **A validar em equipamento real:** comandos do Datacom e `display interface transceiver verbose` no NE40E. **No IOS-XR**, configure os ópticos por porta (`show controllers optics R/S/I/P`) em `modules.environment.commands.cisco_xr.optics`.

Comandos por fabricante, regras e configuração: [docs/COMANDOS.md](docs/COMANDOS.md#9-environment--environment-health-check).

## 9. GPON Health Check (`gpon`)

ONUs offline e sinal óptico por PON, separando o problema de um cliente do problema da rede (feeder, splitter, porta da OLT).

```bash
noc-toolkit gpon                                 # todas as OLTs do inventário
noc-toolkit gpon -C status                       # só ONUs offline (rápido)
noc-toolkit gpon -d OLT-CENTRO-01 --port 0/1/3   # uma PON
noc-toolkit gpon --demo --open                   # exemplo
```

| Situação | Severidade |
|---|---|
| PON sem nenhuma ONU online | CRÍTICO — rompimento de fibra, splitter ou porta |
| 4+ ONUs em LOS na mesma PON (ou metade dela) | CRÍTICO — feeder/splitter |
| 4+ ONUs com dying-gasp na mesma PON | ALERTA — falta de energia na região |
| 20% / 50% das ONUs da PON fora | ALERTA / CRÍTICO |
| 30%+ das ONUs da PON com sinal ruim | CRÍTICO — sinal ruim generalizado |
| ONUs isoladas com Rx ≤ −26 / −28 dBm, saturação ≥ −8 dBm ou Rx na OLT ≤ −28 / −30 dBm | ALERTA na PON, com a pior ONU |

- **Inventário:** `platform: huawei_olt`, `zte_c300`, `zte_c600`, `nokia`, `fiberhome_an5000`, `fiberhome_an6000` ou `datacom_olt`.
- **Coleta em duas rodadas:** a lista de ONUs revela as PONs, e o sinal é consultado por PON (até 64; fixe com `gpon.ports` no inventário ou `--port`).
- **Validação:** Huawei, ZTE e Nokia usam formatos conhecidos. **FiberHome e Datacom** usam um parser genérico de tabela e comandos ainda não validados em equipamento real: **rode com `--include-raw` no primeiro uso** e ajuste em `modules.gpon.commands` se preciso.

Comandos, regras e configuração: [docs/COMANDOS.md](docs/COMANDOS.md#10-gpon--gpon-health-check).

## 10. BNG e CGNAT (`bng`, `cgnat`)

### BNG Health Check (`bng`)

Concentradores de assinantes **Huawei** (ME60, NE40E, NE8000 — `huawei_ne`) e **Juniper MX** (`juniper_mx`), **com ou sem CGNAT**.

```bash
noc-toolkit bng -r bng                       # BNGs do inventário
noc-toolkit bng -r bng -C subscribers        # só assinantes (rápido)
noc-toolkit bng -r bng --cgnat -C cgnat      # só CGNAT
noc-toolkit bng --demo --open                # exemplo
```

| Item | Principais alertas |
|---|---|
| Assinantes | **Queda brusca** desde a execução anterior (15% alerta / 30% crítico) = desconexão em massa; mínimo esperado; Junos: sessões presas fora de ACTIVE |
| Pools de IP | Pool esgotado (crítico); uso ≥ 80/90% |
| RADIUS | Todos os servidores do grupo down (crítico); parte down (alerta, sem redundância) |
| Licenças | Usuários BAS / `scale-subscriber` / sessões CGN ≥ 80/90% |
| IPv6 | Queda só dos assinantes com IPv6 (DHCPv6/PD, RA); IPv6 zerado; pools/prefixos NA e PD ≥ 80/90% |
| CGNAT | Endereços e **portas** dos pools NAT ≥ 80/90%; placa de serviço fora ou com CPU alta; queda de sessões NAT; zero sessões com assinantes online |

O módulo só atende equipamentos marcados como BNG/CGNAT (seção `bng:` no inventário, ou função/tag `bng`, `bras`, `cgnat`); roteadores de núcleo e borda ficam de fora. **CGNAT por equipamento**, no inventário: `bng: {cgnat: true}` (na própria caixa), `cgnat_card: spc3` ou `msmpc` (Juniper) e `subscribers: false` para um CGNAT dedicado. Os comandos de CGNAT da Huawei e o de pools de IP do Junos ainda **precisam ser validados em equipamento real**: rode com `--include-raw` no primeiro uso. Detalhes: [docs/COMANDOS.md](docs/COMANDOS.md#11-bng--bng-health-check-com-e-sem-cgnat).

### CGNAT dedicado (`cgnat`)

Equipamentos de CGNAT **A10 Thunder CGN** (`a10`), **Juniper SRX** (`juniper_srx`), **Hillstone** (`hillstone`) e **F5 BIG-IP** (`f5`), com **NAT dinâmico** (PAT/PBA) e **NAT fixo** (determinístico / Fixed-NAT / estático).

```bash
noc-toolkit cgnat                            # todos os CGNATs dedicados
noc-toolkit cgnat -p a10 -C counters         # só falhas e limites dos A10
noc-toolkit cgnat --demo --open              # exemplo
```

| Item | Principais alertas |
|---|---|
| Pools (NAT dinâmico) | Uso de portas ou blocos ≥ 80/90% |
| Falhas (NAT dinâmico) | Aumento de "porta indisponível"/falhas de tradução desde a execução anterior = pool sem porta livre |
| NAT fixo | Aumento de "porta indisponível"/"quota excedida" = **assinante estourando o próprio bloco**; uso do pool reserva (F5 backup members) |
| Quota | Assinantes atingindo o máximo de portas/blocos |
| Sessões | Tabela ≥ 80/90%; falhas ao criar sessão |
| HA | Equipamento ou par fora de ativo/standby, par ausente, failover desde a última execução |

Os contadores são acumulados no equipamento: o alarme é pelo **aumento entre execuções** (a primeira só registra). Os comandos vêm da documentação dos fabricantes e **precisam ser validados em equipamento real**; saída não reconhecida já vem anexada no relatório. CGNAT em placa de roteador (Huawei CGN/VSU, MX SPC3/MS-MPC) continua no `bng`. Detalhes: [docs/COMANDOS.md](docs/COMANDOS.md#12-cgnat--cgnat-health-check-a10-juniper-srx-hillstone-f5).

## 11. Relatório executivo de quedas (`executive-report`)

Lê `state/events.jsonl` e gera um relatório HTML para a gestão: total de quedas no período com variação sobre o período anterior, gráfico de quedas por dia, quedas por categoria (BGP, OSPF, LDP, VPWS, Fonte, Óptico...), top equipamentos, objetos **reincidentes** e lista filtrável de eventos.

Com execuções do `system` no período, mostra também a **tendência de CPU e disco**: máximo e média da rede por dia, ranking por equipamento com variação e mini-gráfico e, para disco, **em quantos dias cada equipamento chega a 90%** no ritmo atual. A seção **Picos de CPU (≥ 90%)** conta,
por equipamento, as ocorrências da semana com dia e hora — o pico registrado pelo próprio equipamento (Huawei `Max`) e
as medições do toolkit acima do limite —, mostra a distribuição por hora do dia e por dia da semana e marca como
**padrão** o equipamento com metade ou mais dos picos na mesma hora (backup, flap de BGP, coleta de SNMP). Cada pico
que coincide com uma **queda de BGP, OSPF, LDP...** do mesmo equipamento ganha a etiqueta `↯ BGP peer ... caiu e voltou
~02:12`, e a tabela **"Quem consome CPU quando ela está alta"** mostra, por equipamento, o serviço que mais aparece
entre os maiores consumidores nas medições com CPU alta. A seção **"Peers BGP que caem sempre no mesmo horário"** lista
as sessões com 3+ quedas e metade ou mais delas no mesmo horário do dia (±45 min), com os dias da semana e se houve
pico de CPU junto — sem pico, a causa tende a estar do outro lado (janela de manutenção, rotina). A hora da queda do
BGP vem do "Up/Down" da sessão (hora real), inclusive para as sessões que estão caídas.

Com execuções do `bgp` e do `environment`, a seção **"Padronização — peers BGP e interfaces sem descrição"** mostra o
total atual de cada um, a variação no período (**caindo** = padronização avançando), a tabela **semana a semana** e os
equipamentos com mais pendências, com mini-gráfico. Cada equipamento conta pela última medição até o dia, então uma
execução filtrada por tag não parece queda. Gravado no histórico a partir da v0.51.0.

Com execuções do `environment` e do `gpon`, mostra a **evolução do Rx por enlace** (cada óptico e a mediana de cada PON): variação no período, tendência em dB/dia, margem até o limite e **em quantos dias chega ao alarme**, para pegar fibra ou conector degradando antes de cair.

Com execuções do `bng` e do `cgnat`, mostra os **assinantes online por BNG** (variação no período, maior queda entre verificações e **em quantos dias chega ao limite da licença**) e a **capacidade dos pools de IP** (grupos do mesmo domínio ou cadeia `link` somados, uso por domínio informado pelo Huawei, prefixos IPv6 PD e ND/RA, e portas dos pools de NAT dinâmico do CGNAT; pools de suspensão/débito ficam de fora): crescimento no período, pontos por dia e **em quantos dias esgota**.

```bash
noc-toolkit executive-report --open                      # últimos 7 dias
noc-toolkit executive-report --days 30 --json            # mês
noc-toolkit executive-report --days 7 --pdf              # semana, com PDF para e-mail (sudo apt install chromium)
noc-toolkit executive-report --since 2026-11-01 --until 2026-11-30 -m bgp
noc-toolkit executive-report --demo --open               # exemplo
```

O relatório depende da frequência das verificações: rode `bgp`, `ospf-mpls`, `system`, `environment` e `gpon` em todo turno para capturar as quedas entre execuções e ter pontos suficientes para as tendências.

## 12. Usuário somente leitura nos equipamentos (recomendado)

**Juniper**
```
set system login class noc-toolkit permissions view
set system login class noc-toolkit allow-commands "show log"
set system login user noc-ro class noc-toolkit authentication ssh-ed25519 "ssh-ed25519 AAAA..."
```
A classe pronta `read-only` só tem a permissão `view`, e o `show log` exige `trace`: com ela, o módulo `system` fica sem os logs (ALERTA "O equipamento recusou o comando"). O `allow-commands` libera só o `show log`, sem dar o resto da permissão `trace`.

**Huawei VRP**
```
aaa
 local-user noc-ro password irreversible-cipher <senha>
 local-user noc-ro privilege level 1
 local-user noc-ro service-type ssh
ssh user noc-ro authentication-type password
ssh user noc-ro service-type stelnet
```
Os comandos `display bgp` costumam funcionar no nível 1. Se algum for negado, ajuste o nível com `command-privilege` conforme a versão do VRP — inclusive o `compare configuration` (verificação de configuração salva), que em algumas versões exige nível maior; negado, aparece como INFO "Não foi possível verificar".

**Cisco**: IOS/XE com usuário `privilege 1` (ou parser view restrita a `show bgp`, `show ip ospf`, `show mpls ldp`, `show processes`, `show logging` `show file systems`, `show environment` e `show interfaces`); NX-OS com role `network-operator`; IOS-XR com usergroup somente leitura (ex.: `read-only-tg`).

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

## 13. Solução de problemas

| Sintoma | Causa provável |
|---|---|
| `Host key desconhecida` | Equipamento fora do known_hosts (seção 3) |
| `Timeout` | ACL/firewall, rota ou SSH desabilitado; teste com `ssh -v` |
| `Falha de autenticação` ... `sem acesso` | O login foi recusado e nenhum comando foi executado: credencial errada, perfil `credential` incorreto no inventário, usuário vazio no prompt, ou recusa do TACACS/RADIUS. Confira com `noc-toolkit check-config` e veja o motivo no servidor TACACS/RADIUS |
| `Falha de autenticação` só em parte dos equipamentos, e um por vez (`-w 1`) eles entram | O TACACS/RADIUS pode estar recusando por excesso de logins: limite com `ssh.max_logins_per_credential` (ex.: 5) ou reduza os `workers` |
| `Login aceito, mas sem permissão` ou ALERTA `Sem permissão` | O login passou e o equipamento negou o comando: libere-o para o usuário do toolkit (autorização no TACACS/RADIUS ou nível de privilégio). `noc-toolkit <módulo> -d NOME --dry-run` lista os comandos |
| "`username_env`/`password_env` deve conter o NOME de uma variável" | O usuário ou a senha foram colocados nesses campos: use `username:` para o usuário e deixe a senha no `.env` (`NOC_SSH_PASSWORD=...`) ou no keyring |
| `Algoritmos SSH incompatíveis` / no `-v`: "Incompatible ssh peer (no acceptable kex algorithm)" | O equipamento só aceita algoritmos com SHA-1 e o ambiente está com o **paramiko 5**, que os removeu. Rode `pip install -c requirements.lock -e .` (o toolkit exige `paramiko<5`); `noc-toolkit check-config` mostra a versão. Se continuar, atualize o SSH do equipamento |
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
| `system`: logs fora da janela ou vazios | Relógio do equipamento fora de sincronia (NTP) ou buffer de log pequeno; aumente o buffer ou a janela com `--hours` |
| `system`: alarme conhecido sempre presente | Adicione o texto em `modules.system.alarm_ignore` (ou `system.alarm_ignore` no equipamento) |
| `system`: Cisco IOS `show logging` lento | Buffer grande; use `modules.system.commands.cisco_ios.logs: ["show logging \| include %"]` |
| `environment`: óptico "sem luz" em porta sem uso | Adicione a porta em `ignore_interfaces` ou use `no_light_severity: info` (settings ou no equipamento) |
| `environment`: fonte ausente de propósito | `ignore_components: ["PWR2"]` no equipamento ou `absent_severity: info` |
| `environment`: CRC só como INFO | Primeira execução (sem base) ou `--no-history`: rode de novo para ver o delta |
| `gpon`: "saída não reconhecida" (FiberHome/Datacom) | Comando ou layout diferente na sua versão: rode com `--include-raw`, ajuste `modules.gpon.commands` e envie a amostra para ajustar o parser |
| `gpon`: Huawei sem sinal (Rx "—") | `display ont info summary` não existe na versão: troque `signal_port` em `modules.gpon.commands.huawei_olt` |
| `gpon` demora em OLT grande | Limite a 2ª rodada com `max_ports` ou fixe as PONs em `gpon.ports`; ou rode `-C status` |
| Painel: "Pasta de relatórios não encontrada" | `reports_dir` em `web/config.php` (ou `NOC_REPORTS_DIR`) errado, ou o PHP-FPM sem permissão de leitura na pasta |
| Painel lista a pasta, mas não os relatórios novos | Relatórios gerados em outra pasta (use `general.output_dir` absoluto) ou sem o grupo do PHP-FPM (`chmod 2750` + `chgrp` na pasta) |
| `nginx -t`: "try_files directive is duplicate" | Exemplo antigo (v0.9.0): remova o `try_files` do `location = /`, pois o `snippets/fastcgi-php.conf` já o define. Use o `web/nginx.conf.example` atual |
| Painel: 502 Bad Gateway | Socket do PHP-FPM errado no `fastcgi_pass` (veja `ls -l /run/php/`; depois de trocar a versão do PHP, use `/run/php/php-fpm.sock`) ou serviço parado (`systemctl status php*-fpm`) |
| `bng`: queda de assinantes logo após manutenção planejada | Esperado: a comparação é com a execução anterior. Rode de novo após o retorno, ou use `--no-history` durante a janela |
| `bng`: CGNAT não aparece | Falta `bng: {cgnat: true}` no equipamento (ou use `--cgnat`); no Juniper, confira `cgnat_card` (`spc3` ou `msmpc`) |
| Falha de autenticação só em alguns equipamentos (ex.: A10), com a mesma senha que funciona no `ssh` | O equipamento só aceita a senha por keyboard-interactive: o toolkit já tenta esse método (`ssh.keyboard_interactive: true`). Se continuar, teste no servidor: `ssh -o PreferredAuthentications=keyboard-interactive usuario@IP` |
| "Login aceito, mas o equipamento não mostrou o prompt esperado" | O login passou e a sessão travou no `enable` ou na paginação. Rode com `-v` em um equipamento (`noc-toolkit <módulo> -d NOME -v`): o terminal mostra o diálogo com o equipamento (senhas mascaradas) |
| `% Command authorization failed` (A10 com TACACS) | O driver já repete o `enable` e o comando. Se persistir, o TACACS não autoriza o usuário: libere `enable` e os `show` de CGNAT para ele |
| `cgnat`: SRX ignorado | O SRX precisa de `platform: juniper_srx` (ou `series: srx`); MX com CGNAT fica no `bng` |
| `cgnat`: contadores sem variação | Primeira execução (só registra) ou `--no-history`; a variação aparece a partir da segunda |
| `executive-report` vazio | Ainda não há `state/events.jsonl`: rode `bgp`/`ospf-mpls` sem `--no-history` |

## 14. Estrutura

```
noc-toolkit/
├── config/settings.example.yaml
├── inventory/devices.example.yaml · devices.example.txt · devices.example.csv (modelos para inventory-import)
├── CHANGELOG.md
├── docs/ARQUITETURA.md · docs/COMANDOS.md · docs/COMANDOS.en.md
├── noc_toolkit/
│   ├── cli.py         lê a linha de comando e chama o comando
│   ├── commands/      um arquivo por assunto: collect, reports, inventory, ssh, config, schedule, backup, web
│   ├── web/           painel com login (telas em web/routes/)
│   ├── core/          settings, inventory, credentials, connection, drivers, runner, report, history,
│   │                  executive (relatório de quedas), yamledit (edição do inventário), models
│   ├── modules/
│   │   ├── base.py    contrato dos módulos
│   │   ├── bgp/       module, parsers, evaluator, discovery, samples/
│   │   ├── ospf_mpls/ module, parsers (IGP/LDP), te_sr, srte_evpn, l2vpn, evaluator, discovery, samples/
│   │   ├── system/    module, parsers (CPU, memória, disco, logs, alarmes), samples/
│   │   ├── environment/ module, parsers (fontes, ventiladores, sensores, ópticos, contadores), samples/
│   │   ├── gpon/      module, parsers (Huawei, ZTE, Nokia, FiberHome, Datacom), samples/
│   │   ├── bng/       module, parsers (assinantes, pools, RADIUS, licença, CGNAT), samples/
│   │   └── cgnat/     module, parsers (A10, SRX, Hillstone, F5; NAT dinâmico e fixo), samples/
│   └── templates/     base, bgp_health, ospf_mpls_health, system_health, environment_health, gpon_health, bng_health, cgnat_health, executive
├── web/                index.php e panel_*.php (painel de relatórios), config.example.php, nginx.conf.example
├── scripts/check_docs.py   confere se docs/COMANDOS.md e docs/COMANDOS.en.md cobrem toda a CLI
└── tests/
```

## 15. Perguntas frequentes

Esta seção reúne dúvidas recorrentes da operação, com a resposta e os comandos para conferir. Cada pergunta
remete às seções do README e ao [docs/COMANDOS.md](docs/COMANDOS.md), onde está o detalhamento completo.

- [15.1 Em qual arquivo a credencial de acesso aos equipamentos é cadastrada?](#151-em-qual-arquivo-a-credencial-de-acesso-aos-equipamentos-é-cadastrada)
- [15.2 Em qual grupo e com qual plataforma as OLTs devem ser cadastradas?](#152-em-qual-grupo-e-com-qual-plataforma-as-olts-devem-ser-cadastradas)
- [15.3 Qual role usar para cada tipo de equipamento e o que ela muda?](#153-qual-role-usar-para-cada-tipo-de-equipamento-e-o-que-ela-muda)
- [15.4 Por que o "Gerar PDF" falha no Ubuntu com "cannot track application process"?](#154-por-que-o-gerar-pdf-falha-no-ubuntu-com-cannot-track-application-process)
- [15.5 Em uma instalação nova, o check_panel.sh aponta erros no Chromium, na pasta de relatórios, no nginx e no noc-toolkit. Como resolver?](#155-em-uma-instalação-nova-o-check_panelsh-aponta-erros-no-chromium-na-pasta-de-relatórios-no-nginx-e-no-noc-toolkit-como-resolver)
- [15.6 Perdi o celular com o aplicativo autenticador. Como volto a entrar no painel?](#156-perdi-o-celular-com-o-aplicativo-autenticador-como-volto-a-entrar-no-painel)
- [15.7 Como faço backup completo e restauro a aplicação em outro servidor?](#157-como-faço-backup-completo-e-restauro-a-aplicação-em-outro-servidor)
- [15.8 Apareceu "Host key SSH trocada". O que fazer?](#158-apareceu-host-key-ssh-trocada-o-que-fazer)

### 15.1 Em qual arquivo a credencial de acesso aos equipamentos é cadastrada?

A credencial é composta por três partes, cada uma em um local distinto. Por segurança, **nenhuma senha é aceita em
arquivo YAML**: o `settings.yaml` e o inventário guardam apenas referências, e o toolkit recusa o arquivo que contiver
uma senha.

| Parte | Onde fica | O que contém |
|---|---|---|
| Perfil de credencial | `config/settings.yaml`, seção `credentials:` | Nome do perfil, usuário e o **nome** da variável que contém a senha |
| Senha | `.env` na pasta do toolkit (`chmod 600`) ou keyring do sistema | O valor da senha (e da senha de enable, quando houver) |
| Vínculo com o equipamento | `inventory/devices.yaml` (campo `credential:`) ou coluna `credencial` do `inventory-import` | Qual perfil cada equipamento utiliza |

**1. Perfil em `config/settings.yaml`.** O nome do perfil é livre e é o mesmo que será informado no inventário. Os
campos `username_env` e `password_env` recebem o **nome de uma variável de ambiente**, nunca o usuário ou a senha:

```yaml
credentials:
  default:                                   # perfil padrão (usado por quem não informa credential)
    username_env: NOC_SSH_USER
    password_env: NOC_SSH_PASSWORD
  senha-nova:                                # perfil adicional
    username: noc-ro                         # usuário em texto, ou username_env: NOC_SENHA_NOVA_USER
    password_env: NOC_SENHA_NOVA_PASSWORD    # nome da variável que contém a senha
    # enable_password_env: NOC_SENHA_NOVA_ENABLE   # somente se o equipamento exigir enable
```

Sem `enable_password_env` (ou `enable_password`), a senha de enable é enviada em branco. Para autenticação por chave
SSH, use `key_file` no lugar de `password_env` (seção 3, "Credenciais").

**2. Senha no `.env`** (na pasta onde o `noc-toolkit` é executado, com permissão restrita):

```bash
NOC_SENHA_NOVA_PASSWORD=a-senha-aqui
```

```bash
chmod 600 .env
```

Como alternativa ao arquivo, a senha pode ser armazenada cifrada no keyring do sistema operacional (requer
`pip install 'noc-toolkit[keyring]'`):

```bash
noc-toolkit keyring-set senha-nova
```

**3. Vínculo no inventário.** Informe o perfil em cada equipamento, ou no grupo para que valha para todos os seus
membros. Equipamentos sem `credential` utilizam o perfil definido em `defaults` (normalmente `default`):

```yaml
# inventory/devices.yaml
  - name: SWTD.SC-SNX-PPS.HW-6720.01
    host: 192.168.200.143
    platform: huawei_s
    credential: senha-nova
```

Para vincular vários equipamentos já cadastrados de uma só vez, utilize o `inventory-import` com um arquivo contendo
apenas o nome e o perfil — os demais campos do equipamento não são alterados:

```text
nome;credencial
SWTD.SC-SNX-PPS.HW-6720.01;senha-nova
SWTD.SC-SNX-PPS.HW.5720.01;senha-nova
```

```bash
noc-toolkit inventory-import inventory/credenciais.txt --dry-run
noc-toolkit inventory-import inventory/credenciais.txt
```

**Conferência.**

```bash
noc-toolkit check-config                 # perfil 'senha-nova' (N equipamento(s)): usuário definido, senha/chave definida
noc-toolkit list-devices -c senha-nova   # equipamentos que utilizam o perfil
```

O `check-config` indica **ERRO** quando o inventário referencia um perfil inexistente no `settings.yaml` (e sugere
o nome parecido) e **INFO** quando um perfil está definido mas não é utilizado por nenhum equipamento. Para executar
as verificações apenas nos equipamentos de um perfil, use o filtro `-c`: `noc-toolkit system -c senha-nova`.

### 15.2 Em qual grupo e com qual plataforma as OLTs devem ser cadastradas?

**Plataforma.** É a informação que define como o toolkit conversa com a OLT. O módulo `gpon` seleciona os
equipamentos **pela plataforma**, e não pelo grupo. Utilize o valor correspondente ao modelo:

| Fabricante / modelo | `platform` | Observação |
|---|---|---|
| Huawei MA5600T, MA5800, EA5800 (SmartAX) | `huawei_olt` | Também aceito: `huawei_ma5800` |
| ZTE ZXA10 C300, C320 | `zte_c300` | Portas no formato `gpon-onu_1/2/1:1` |
| ZTE ZXA10 C600, C650, C620 | `zte_c600` | Portas no formato `gpon_onu-1/1/1:1` |
| Nokia ISAM 7360 FX, 7342 | `nokia` | Também aceito: `isam`, `nokia_isam` |
| FiberHome AN5516 (firmware RP1000 ou superior) | `fiberhome_an5000` | |
| FiberHome AN6000 | `fiberhome_an6000` | |
| Datacom DM4610, DM4612, DM4615 (DmOS) | `datacom_olt` | |

Atenção às plataformas genéricas:

- **`huawei` sem a série** (ou `huawei_ne`/`huawei_s`) faz o toolkit tratar a OLT como roteador/switch VRP: o
  `gpon` não a seleciona e os demais módulos tentam comandos que a CLI SmartAX não possui. Use sempre `huawei_olt`.
- **`datacom` sem a série** identifica roteadores e switches DmOS; a OLT Datacom precisa de `datacom_olt`.
- **`zte` e `fiberhome` sem a série** são aceitos e assumem C300 e AN5000, respectivamente. Informe a série para
  C600/C650 e AN6000, cujos comandos e formatos de porta são diferentes.

**Grupo.** O grupo é livre e não interfere na seleção pelo `gpon`; ele serve para aplicar valores comuns (função,
tags, credencial) a vários equipamentos. Recomenda-se o grupo **`olt`**, com a função (`role`) `olt`, que é o padrão
dos modelos e o que o `inventory-import` cria automaticamente:

```yaml
# inventory/devices.yaml
groups:
  olt:
    role: olt
    tags: [olt]
    # credential: olt     # se as OLTs usarem uma senha própria (ver 15.1)

devices:
  - name: OLT-CENTRO-01
    host: 10.30.0.1
    platform: huawei_olt
    group: olt
    site: Matriz
    gpon:
      ports: ["0/1/0-15"]   # opcional: sem isso, as PONs são descobertas a partir das ONUs
```

Pelo `inventory-import` (TXT ou CSV), basta informar `olt` na coluna de grupo:

```text
nome;ip;plataforma;grupo;site
OLT-CENTRO-01;10.30.0.1;huawei_olt;olt;Matriz
OLT-NORTE-01;10.30.0.2;zte_c600;olt;Filial Norte
```

**Conferência.**

```bash
noc-toolkit list-devices -r olt          # OLTs cadastradas, com a plataforma de cada uma
noc-toolkit gpon --dry-run               # OLTs que o módulo gpon vai consultar e os comandos de cada uma
```

Se uma OLT não aparecer como alvo no `gpon --dry-run`, ela é listada na linha "Ignorados — não atendidos por 'gpon'",
com a plataforma entre parênteses (ex.: `OLT-X (huawei)`). A causa quase sempre é a plataforma: corrija para um dos
valores da tabela acima.

### 15.3 Qual role usar para cada tipo de equipamento e o que ela muda?

A `role` (função, coluna `funcao` no `inventory-import` e no `list-devices`) é um texto livre que classifica o
equipamento. Recomenda-se o padrão abaixo, adotado nos modelos e criado automaticamente pelo `inventory-import` a
partir do grupo:

| Equipamento | `role` | Grupo sugerido |
|---|---|---|
| Roteador de borda / trânsito | `borda` | `borda` |
| Roteador de núcleo / refletor de rotas | `core` | `rr` |
| Roteador PE | `pe` | `pe` |
| BNG / BRAS | `bng` | `bng` |
| CGNAT dedicado | `cgnat` | `cgnat` |
| Switch de agregação | `agregador` | `agg` |
| Switch de acesso | `acesso` | `acesso` |
| OLT | `olt` | `olt` |

**O que a role muda.** Na maioria dos módulos, **nada no que é executado**: quais módulos rodam em cada equipamento e
quais comandos são enviados são definidos pela **plataforma** (`huawei_olt`, `huawei_s`, `juniper_mx`...), não pela
role. A role serve para:

- **filtrar** a execução e as listagens: `noc-toolkit system -r acesso`, `noc-toolkit list-devices -r olt`, e o
  campo `role` das tarefas do `config/schedule.yaml`;
- **identificar** o equipamento no relatório e na coluna `funcao` do `list-devices`.

**Exceção: módulo `bng`.** O `bng` só consulta roteadores Huawei NE ou Juniper MX marcados como BNG/CGNAT, para que
roteadores de núcleo e borda da mesma plataforma não recebam comandos de assinantes e pools. O equipamento é
considerado BNG quando atende a **pelo menos um** dos critérios:

- `role` (ou uma das tags) igual a `bng`, `bras`, `cgnat`, `nat` ou `cgn`;
- seção `bng:` no inventário do equipamento.

Um NE40 de BNG cadastrado com outra role (por exemplo `borda`) e sem nenhuma dessas tags é **ignorado** pelo `bng`.
O CGNAT dedicado (A10, Juniper SRX, Hillstone, F5) é selecionado pela plataforma no módulo `cgnat`; a role `cgnat`
nesses equipamentos é recomendada apenas para filtro e identificação.

**Como definir ou alterar.** Defina a role no grupo para que valha para todos os seus membros:

```yaml
# inventory/devices.yaml
groups:
  acesso:
    role: acesso
    tags: [acesso]
```

ou por equipamento (`role: olt`), ou em lote pelo `inventory-import` com a coluna `funcao`:

```text
nome;ip;plataforma;funcao
BNG.SC-SNX-PPS.HW-NE40.01;172.24.250.254;huawei_ne;bng
```

**Conferência.**

```bash
noc-toolkit list-devices -r bng          # equipamentos com a role bng
noc-toolkit bng --dry-run                # BNGs que o módulo vai consultar; os demais aparecem em "Ignorados"
```

### 15.4 Por que o "Gerar PDF" falha no Ubuntu com "cannot track application process"?

**Sintoma.** O `scripts/check_panel.sh` (ou o pop-up do "Gerar PDF") mostra:

```
ERRO   Chromium (/usr/bin/chromium-browser) não gerou PDF como www-data: internal error, please report:
       running "chromium" failed: cannot track application process
```

**Causa.** No Ubuntu, o pacote `chromium-browser` do `apt` não instala o navegador: o `/usr/bin/chromium-browser` é um
script que apenas chama o Chromium **snap**. O confinamento do snap exige uma sessão de usuário e não funciona para
processos de serviço, como o PHP-FPM (`www-data`) ou o `cron`. Por isso o mesmo comando pode funcionar no terminal e
falhar no painel.

**Solução.** Instalar um navegador em pacote `.deb`. No Ubuntu, use o Google Chrome (amd64):

```bash
cd /tmp
wget https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
sudo apt install ./google-chrome-stable_current_amd64.deb
```

Ou, de uma vez: `sudo scripts/install_panel.sh --chrome`. No Debian, o pacote `chromium` já é `.deb`
(`sudo apt install chromium`).

A partir da v0.52.0, o painel e o `--pdf` escolhem sozinhos o navegador `.deb` antes do snap; não é preciso remover o
`chromium-browser`. A partir da v0.60.0, isso vale também para o `/snap/bin/chromium` (um link para `/usr/bin/snap`) e
para um `pdf_browser` configurado com o snap quando há um `.deb` instalado; com só o snap, o arquivo temporário vai
para `~/snap/chromium/common`, a pasta que o snap enxerga. Para fixar o navegador, informe o caminho em `web/config.php`
(`'pdf_browser' => '/usr/bin/google-chrome-stable',`) e em `config/settings.yaml` (`general.pdf_browser`). Para
conferir: `sudo scripts/check_panel.sh` deve mostrar `OK  Chromium (/usr/bin/google-chrome) gera PDF como www-data`.

### 15.5 Em uma instalação nova, o check_panel.sh aponta erros no Chromium, na pasta de relatórios, no nginx e no noc-toolkit. Como resolver?

**Sintoma.** Em um servidor novo, principalmente com o toolkit instalado fora de `/opt/noc-toolkit` (por exemplo,
`/opt/sistemas/noc-toolkit`), o `check_panel.sh` mostra algo como:

```
ERRO   Chromium (/usr/bin/chromium-browser) não gerou PDF como www-data: ... cannot track application process
ERRO   pasta de relatórios não existe: /opt/noc-toolkit/reports (ajuste reports_dir em web/config.php)
AVISO  nenhum site do nginx em /etc/nginx/sites-enabled aponta para /opt/sistemas/noc-toolkit/web
AVISO  noc-toolkit não encontrado em /opt/noc-toolkit/.venv/bin/noc-toolkit — o botão "Gerar relatório executivo" não aparece
```

**Causas e soluções.**

| Mensagem | Causa | Solução |
|---|---|---|
| Chromium não gerou PDF ... `cannot track application process` | Chromium snap (ver 15.4) | Google Chrome `.deb` (Ubuntu) ou `chromium` (Debian) |
| pasta de relatórios não existe: `/opt/noc-toolkit/reports` | `web/config.php` copiado com o caminho de outra instalação; pasta `reports/` ainda não criada | Criar `<instalação>/reports` e remover a linha `reports_dir` do `web/config.php` (desde a v0.52.0 o padrão é a pasta da instalação); usar a mesma pasta em `general.output_dir` do `config/settings.yaml` |
| nenhum site do nginx aponta para `<instalação>/web` | Site do nginx não criado ou com o `root` de outra instalação | Gerar o site a partir do `web/nginx.conf.example` com o `root` da instalação, o socket do PHP-FPM instalado (`ls /run/php/`) e o `server_name` |
| noc-toolkit não encontrado em `/opt/noc-toolkit/.venv/...` | `toolkit_dir`/`toolkit_bin` apontando para outra instalação | Remover essas linhas do `web/config.php` (desde a v0.52.0 o padrão é a pasta da instalação, se ela tiver o `.venv`) |

**Forma recomendada.** O `scripts/install_panel.sh` aplica todos esses ajustes. Ele é idempotente: o que já está certo
é pulado, e site do nginx existente não é sobrescrito sem `--force`.

```bash
cd /opt/sistemas/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo scripts/install_panel.sh --dry-run -n noc.exemplo.local    # só mostra o que faria
sudo scripts/install_panel.sh -n noc.exemplo.local              # aplica e roda o check_panel.sh no fim
```

Ele instala `nginx`, `php-fpm` e `acl` se faltarem; cria a pasta de relatórios com o grupo do PHP-FPM e setgid (2750)
e libera a passagem pelas pastas acima da instalação; cria o `web/config.php`; aplica as ACLs de leitura do
`state/events.jsonl` e do `config/settings.yaml` para o botão do executivo; gera e ativa o site do nginx (`nginx -t` e
reload); e, com só o Chromium snap, instala o navegador `.deb`. Antes de instalar pacotes, de baixar o Chrome e de
desativar o site `default` do nginx, ele pergunta (`-y` responde sim). Ele não altera o `config/settings.yaml`: ajuste
`general.output_dir` para a pasta de relatórios indicada no passo 2.

Se o `state/events.jsonl` ainda não existir (nenhum módulo rodou), rode o script de novo depois da primeira execução
para aplicar a ACL do histórico.

### 15.6 Perdi o celular com o aplicativo autenticador. Como volto a entrar no painel?

**Contexto.** No painel web com login, quem tem o 2FA ativo entra com a senha e o código de 6 dígitos do aplicativo
autenticador (Google Authenticator, Authy etc.).

**Solução**, da mais simples para a mais drástica:

1. **Código de recuperação:** na tela do código, digite um dos 8 códigos mostrados quando o 2FA foi ativado
   (formato `abcde-fgh23`). Cada um vale uma vez. Depois de entrar, peça a redefinição para cadastrar o celular novo.
2. **Outro administrador:** em **Usuários**, botão **Redefinir 2FA** do seu usuário. No próximo login, o painel mostra
   um QR code novo para cadastrar o aplicativo.
3. **No servidor**, como o dono do toolkit:

   ```bash
   cd /opt/noc-toolkit && .venv/bin/noc-toolkit web-user reset-2fa SEU_USUARIO
   ```

A redefinição encerra as sessões abertas do usuário e fica registrada na auditoria (`logs/web-audit.log`). Trocou de
celular com o antigo em mãos? Basta exportar as contas no próprio aplicativo (Google Authenticator e Authy têm essa
opção) — o painel não precisa ser alterado.

### 15.7 Como faço backup completo e restauro a aplicação em outro servidor?

**Backup.** No painel, Configurações → **Backup** (acesso total) → **Gerar backup agora** → **Baixar** (pede a sua senha). Ou no
servidor: `.venv/bin/noc-toolkit backup`. O `.tar.gz` leva configuração, inventário, `.env` com as senhas, histórico e
usuários do painel (com o 2FA) — guarde-o como guardaria as senhas.

**Restauração em outro servidor:**

1. Instale a mesma versão (ou mais nova) do toolkit e rode `sudo scripts/install_web.sh` (seção 19 de
   [docs/COMANDOS.md](docs/COMANDOS.md)).
2. Entre com o administrador criado na instalação, Configurações → **Backup** → **Restaurar de um arquivo**, envie o `.tar.gz`,
   digite a senha e `RESTAURAR`. Pela CLI: `.venv/bin/noc-toolkit restore ARQUIVO.tar.gz`.
3. `sudo systemctl restart noc-toolkit-web` e entre com os usuários **do backup**.

O log de auditoria do servidor novo **não é substituído**: a restauração só acrescenta o registro dela. O histórico de
auditoria do servidor antigo fica dentro do backup (`logs/web-audit.log`), para consulta.

As host keys SSH também vão no backup: na restauração entram no known_hosts do servidor novo as dos equipamentos que
ele ainda não conhece, e em seguida todos são conferidos (FAQ 15.8).

### 15.8 Apareceu "Host key SSH trocada". O que fazer?

**Contexto.** O equipamento apresentou uma chave SSH diferente da gravada no known_hosts — detectado na verificação
(importação, restauração, botão **Verificar** ou `noc-toolkit hostkeys`) ou numa coleta. O toolkit **não conecta**
nesse equipamento até alguém decidir: pode ser troca do equipamento ou da controladora, reset de fábrica,
atualização de software que regerou a chave — ou alguém no meio do caminho.

**Solução:**

1. Em Equipamentos → **Host Keys**, anote a fingerprint **nova** (SHA256 e MD5).
2. Confira no próprio equipamento, por um caminho confiável (console, outro salto): Huawei
   `display ssh server-info` / `display rsa local-key-pair public`, Cisco `show crypto key mypubkey rsa`, Juniper
   `show system ssh host-keys`. Confirme também se houve mudança programada (RMA, upgrade).
3. Conferiu? **Trocar no known_hosts** (pede a sua senha) ou, no servidor,
   `.venv/bin/noc-toolkit hostkeys accept -d NOME --fingerprint SHA256:...`. O toolkit busca a chave de novo e só
   troca se for a mesma; a troca fica na **Auditoria**.
4. Não confere? **Não troque**: trate como incidente de segurança (rota, ARP/ND, quem responde no IP).

## Traduções

O texto-fonte é o português (Brasil). Cada idioma é um catálogo JSON em `noc_toolkit/i18n/<código>.json`, que mapeia o
texto em português para a tradução; o manual de operação tem um arquivo por idioma (`noc_toolkit/web/MANUAL.<código>.md`).
O catálogo cobre o painel web, os relatórios, a linha de comando, o painel PHP e a ajuda das opções do `settings.yaml`. A
referência de comandos tem a versão em inglês em `docs/COMANDOS.en.md` (um idioma novo pode ganhar `docs/COMANDOS.<código>.md`).
As mensagens do log de execução ficam na seção `"_log"` do catálogo (o arquivo continua em português; o painel mostra traduzido),
e o `scripts/i18n_untranslated.py` aponta texto em português no código fora de `_()` (veja `docs/COMANDOS.md`, seção 24).
Para acrescentar um idioma (ex.: espanhol):

```bash
python3 scripts/i18n_check.py --template es      # cria noc_toolkit/i18n/es.json com todos os textos (valores vazios)
# preencha os valores e "_meta": {"name": "Español"}
cp noc_toolkit/web/MANUAL.en.md noc_toolkit/web/MANUAL.es.md   # traduza (mantenha a numeração "N. Título")
python3 scripts/i18n_check.py                    # resumo: traduzidos, faltando e placeholders diferentes
python3 scripts/i18n_check.py --missing es       # lista o que ainda falta
```

Os formatos de data do idioma ficam em `"_meta": {"formats": {...}}` (chaves `date`, `datetime`, `datetime_s`,
`date_short`, `datetime_short`, `datetime_short_s`, no formato do `strftime`); o que faltar usa o formato brasileiro.

O idioma novo aparece sozinho nos links da tela de login, em Minha conta, nas agendas e no `general.language`. Os placeholders
(`{name}`, `{n}`...) e as tags HTML dentro dos textos precisam ser mantidos. Os testes falham se um catálogo tiver
texto com placeholders diferentes, e o catálogo em inglês precisa estar completo.
