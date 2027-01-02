"""Opções e ajuda de todos os comandos."""
from __future__ import annotations

import argparse

from .. import __version__
from ..core.i18n import gettext as _
from ..core.inventory import PLATFORMS, SERIES_ALIASES
from ..modules import REGISTRY


def _add_filters(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group(_("seleção de equipamentos (filtros podem ser repetidos)"))
    g.add_argument("-d", "--device", action="append", help=_("nome do equipamento"))
    g.add_argument("-s", "--site", action="append", help="site/POP")
    g.add_argument("-r", "--role", action="append", help=_("função (core, borda, pe...)"))
    g.add_argument("-t", "--tag", action="append",
                   help=_("tag/marcação do equipamento (ex.: senha-legada, regiao-sul); a coluna tags do inventory-import"))
    g.add_argument("-c", "--credential", action="append", metavar=_("PERFIL"),
                   help=_("perfil de credencial (os equipamentos que usam aquela senha)"))
    g.add_argument("-p", "--platform", action="append", choices=list(PLATFORMS) + list(SERIES_ALIASES),
                   help=_("plataforma ou plataforma+série (ex.: huawei_s, juniper_qfx)"))


def _global_options(in_subcommand: bool) -> argparse.ArgumentParser:
    """Opções aceitas antes OU depois do comando.

    Nos subcomandos o padrão é SUPPRESS: se a opção não for informada ali, o valor dado
    antes do comando (ou o padrão do parser principal) é preservado.
    """
    p = argparse.ArgumentParser(add_help=False)
    g = p.add_argument_group(_("opções globais (antes ou depois do comando)"))
    unset = argparse.SUPPRESS
    g.add_argument("--settings", default=unset if in_subcommand else None,
                   help=_("settings.yaml (padrão: config/settings.yaml)"))
    g.add_argument("--inventory", default=unset if in_subcommand else None,
                   help=_("inventário (padrão: inventory/devices.yaml)"))
    g.add_argument("-v", "--verbose", action="store_true", default=unset if in_subcommand else False,
                   help=_("logs detalhados no console"))
    g.add_argument("--lang", metavar=_("IDIOMA"), default=unset if in_subcommand else None,
                   help=_("idioma dos relatórios e mensagens desta execução (pt_BR, en); padrão: general.language"))
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="noc-toolkit", description="NOC Automation Toolkit",
                                     parents=[_global_options(False)])
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    common = [_global_options(True)]

    for name, module in REGISTRY.items():
        p = sub.add_parser(name, help=_(module.description), description=f"{module.title}: {_(module.description)}",
                           parents=common)
        _add_filters(p)
        p.add_argument("-w", "--workers", type=int, help=_("conexões simultâneas"))
        p.add_argument("-o", "--output-dir", help=_("diretório dos relatórios"))
        p.add_argument("--json", action="store_true", help=_("também exporta JSON (base p/ histórico)"))
        p.add_argument("--include-raw", action="store_true", help=_("inclui saídas brutas no relatório"))
        p.add_argument("--pdf", action="store_true",
                       help=_("também gera o PDF (A4 paisagem, tema claro) pelo Chromium/Chrome headless"))
        p.add_argument("--pdf-only-problems", action="store_true",
                       help=_("PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (implica --pdf)"))
        p.add_argument("--pdf-title", metavar=_("TEXTO"),
                       help=_("título no topo do PDF, ex.: \"Chamado 12345 - Operadora X\" (até 50 caracteres; implica --pdf)"))
        p.add_argument("--open", action="store_true", help=_("abre o relatório no navegador"))
        p.add_argument("--dry-run", action="store_true", help=_("lista os alvos sem conectar"))
        p.add_argument("--demo", action="store_true", help=_("gera relatório com dados de exemplo (sem SSH)"))
        p.add_argument("-q", "--quiet", action="store_true", help=_("sem progresso no terminal"))
        p.add_argument("--no-history", action="store_true",
                       help=_("não compara nem grava o histórico entre execuções"))
        module.add_arguments(p)
        p.set_defaults(module=module)

    dp = sub.add_parser("bgp-discover", help=_("descobre peers BGP e grava em expected_peers do inventário"),
                        description=_("Coleta peers IPv4/IPv6/VPNv4/VPNv6 e atualiza bgp.expected_peers no devices.yaml (enabled/disabled conforme tempo sem conexão)."),
                        parents=common)
    _add_filters(dp)
    dp.add_argument("--all", action="store_true", help=_("permite rodar em todo o inventário sem filtros"))
    dp.add_argument("--days", type=int, help=_("dias sem conexão para marcar disabled (padrão 30)"))
    dp.add_argument("--dry-run", action="store_true", help=_("mostra o que mudaria, sem gravar"))
    dp.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))
    dp.add_argument("--demo", action="store_true", help=_("usa dados de exemplo e só exibe o YAML gerado"))
    dp.add_argument("-w", "--workers", type=int, help=_("conexões simultâneas"))
    dp.add_argument("-q", "--quiet", action="store_true", help=_("sem progresso no terminal"))

    op = sub.add_parser("ospf-mpls-discover", parents=common,
                        help=_("descobre IGP, LDP, TE, SR, SR-TE, L2VPN e EVPN e grava as listas esperadas"),
                        description=_("Coleta o estado atual (módulo ospf-mpls) e grava ospf/ospfv3/isis.expected_neighbors, ldp.expected_peers, te.expected_lsps, sr.expected_prefixes, srte.expected_policies, l2vpn.expected_services e evpn.expected_instances no devices.yaml."))
    _add_filters(op)
    op.add_argument("--all", action="store_true", help=_("permite rodar em todo o inventário sem filtros"))
    op.add_argument("-F", "--feature", action="append", choices=REGISTRY["ospf-mpls"].FEATURES_LIST,
                    help=_("descobre só estas features (repetível)"))
    op.add_argument("--days", type=int, help=_("dias fora do ar para marcar disabled (padrão 30)"))
    op.add_argument("--dry-run", action="store_true", help=_("mostra o que mudaria, sem gravar"))
    op.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))
    op.add_argument("--demo", action="store_true", help=_("usa dados de exemplo e só exibe o YAML gerado"))
    op.add_argument("-w", "--workers", type=int, help=_("conexões simultâneas"))
    op.add_argument("-q", "--quiet", action="store_true", help=_("sem progresso no terminal"))

    ex = sub.add_parser("executive-report", parents=common,
                        help=_("relatório executivo de quedas (a partir do histórico das verificações)"),
                        description=_("Consolida os eventos gravados pelo histórico (state/events.jsonl) em um relatório executivo: quedas por dia, por tipo de objeto e por equipamento, reincidentes e comparação com o período anterior."))
    ex.add_argument("--days", type=int, default=7, help=_("período em dias até hoje (padrão 7)"))
    ex.add_argument("--since", help=_("início do período (AAAA-MM-DD); substitui --days"))
    ex.add_argument("--until", help=_("fim do período (AAAA-MM-DD; padrão: hoje)"))
    ex.add_argument("-m", "--module", action="append", choices=list(REGISTRY), help=_("só eventos destes módulos"))
    ex.add_argument("-o", "--output-dir", help=_("diretório do relatório"))
    ex.add_argument("--json", action="store_true", help=_("também exporta os dados agregados em JSON"))
    ex.add_argument("--pdf", action="store_true",
                    help=_("também gera o PDF (tema claro, A4 paisagem) pelo Chromium/Chrome headless"))
    ex.add_argument("--pdf-title", metavar=_("TEXTO"), help=_("título no topo do PDF (até 50 caracteres; implica --pdf)"))
    ex.add_argument("--open", action="store_true", help=_("abre o relatório no navegador"))
    ex.add_argument("--demo", action="store_true", help=_("usa eventos fictícios de exemplo"))

    cl = sub.add_parser("cleanup", parents=common,
                        help=_("apaga relatórios (HTML, PDF, JSON) antigos da pasta de relatórios"),
                        description=_("Apaga da pasta de relatórios os arquivos gerados pelo toolkit (HTML, PDF e JSON) com mais de N dias. Outros arquivos da pasta não são tocados."))
    cl.add_argument("--keep-days", type=int, help=_("mantém os últimos N dias (padrão: general.keep_days ou 90)"))
    cl.add_argument("--demo-days", type=int, help=_("prazo para relatórios de demonstração (padrão: igual a --keep-days)"))
    cl.add_argument("-o", "--output-dir", help=_("pasta dos relatórios (padrão: general.output_dir)"))
    cl.add_argument("--dry-run", action="store_true", help=_("só lista o que seria apagado"))
    cl.add_argument("--no-archive", action="store_true",
                    help=_("apaga sem passar pelo arquivo mensal (general.archive_after_days)"))
    cl.add_argument("-q", "--quiet", action="store_true", help=_("só o resumo (sem a lista de arquivos)"))

    ra = sub.add_parser("reports-archive", parents=common,
                        help=_("arquiva relatórios antigos em um .tar.gz + resumo por mês (reports/arquivo)"),
                        description=_("Move os relatórios (HTML, PDF, JSON, sugestões) com mais de N dias para reports/arquivo/AAAA-MM.tar.gz e grava AAAA-MM.resumo.json com as ocorrências de cada relatório — os Totais do servidor continuam contando esse histórico. O painel faz isso sozinho uma vez por dia (general.archive_after_days)."))
    ra.add_argument("--days", type=int, help=_("arquiva os com mais de N dias (padrão: general.archive_after_days ou 90)"))
    ra.add_argument("-o", "--output-dir", help=_("pasta dos relatórios (padrão: general.output_dir)"))
    ra.add_argument("--dry-run", action="store_true", help=_("só mostra o que seria arquivado"))

    ii = sub.add_parser("inventory-import", parents=common,
                        help=_("gera/atualiza o devices.yaml a partir de um TXT (nome, ip, plataforma, grupo, site, porta, tags, credencial, jump_host)"),
                        description=_("Lê um arquivo TXT com uma linha por equipamento (nome ip plataforma grupo site porta tags credencial) e cria ou atualiza o inventário. A porta SSH é gravada em cada equipamento e usada na conexão. As tags marcam equipamentos para rodar só neles (-t TAG); nos já cadastrados elas são somadas às existentes. Linha só com o nome (ip e plataforma vazios) marca um equipamento já cadastrado."))
    ii.add_argument("file", metavar=_("ARQUIVO"), help=_("arquivo TXT/CSV ou planilha .xlsx (1ª aba)"))
    ii.add_argument("--map-tag", action="append", default=[], metavar=_("VELHA=NOVA"),
                    help=_("troca uma tag do arquivo por outra já existente, só nesta importação (repita para várias); ex.: --map-tag regiaosul=regiao-sul"))
    ii.add_argument("--columns", metavar=_("LISTA"),
                    help=_("o que é cada coluna, em ordem, separado por vírgula (nome,ip,plataforma,grupo,site,porta,funcao,tags,credencial,jump_host; '-' = ignorar). Ex.: --columns ip,nome,plataforma,-,tags"))
    ii.add_argument("--jump-host", metavar=_("NOME"),
                    help=_("jump host (de jump_hosts no settings.yaml) para as linhas sem a coluna jump_host preenchida; 'direto' = sem jump host"))
    ii.add_argument("--dry-run", action="store_true", help=_("mostra o resultado sem gravar"))
    ii.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))
    ii.add_argument("--only-new", action="store_true", help=_("só adiciona; não altera equipamentos já cadastrados"))
    ii.add_argument("--replace-tags", action="store_true",
                    help=_("nos já cadastrados, substitui as tags pelas do TXT (padrão: soma às existentes)"))
    ii.add_argument("--no-normalize-tags", action="store_true",
                    help=_("grava as tags como estão no TXT (padrão: minúsculas, '_'/'.'/espaço viram '-')"))

    tr = sub.add_parser("tag-rename", parents=common,
                        help=_("troca uma tag por outra em todo o inventário (corrige grafias parecidas)"),
                        description=_("Troca a tag ANTIGA por NOVA em defaults, groups e devices do devices.yaml, mantendo comentários e o resto do arquivo (com backup). Por padrão pega todas as grafias parecidas de ANTIGA (Regiao_Sul, REGIAO-SUL, regiao.sul)."))
    tr.add_argument("old", metavar=_("ANTIGA"), help=_("tag a trocar"))
    tr.add_argument("new", metavar=_("NOVA"), help=_("tag nova"))
    tr.add_argument("--exact", action="store_true",
                    help=_("só a grafia exata de ANTIGA (sem diferenciar maiúsculas), não as parecidas"))
    tr.add_argument("--dry-run", action="store_true", help=_("mostra o que mudaria, sem gravar"))
    tr.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))

    idn = sub.add_parser("identity", parents=common,
                         help=_("provedor, setor e logotipo do topo dos relatórios e do painel (settings.yaml)"),
                         description=_("Mostra ou grava general.organization, general.department e general.logo no config/settings.yaml, mantendo comentários, dono, grupo e ACL do arquivo (com backup). Sem opções, só mostra."))
    idn.add_argument("-o", "--organization", metavar=_("NOME"), help=_("nome do provedor/empresa"))
    idn.add_argument("-d", "--department", metavar=_("SETOR"), help=_("setor que roda o toolkit"))
    idn.add_argument("--logo", metavar=_("ARQUIVO"),
                     help=_("PNG/JPG/SVG/WEBP/GIF até 256 KB; relativo à instalação (ex.: config/logo.png)"))
    idn.add_argument("--no-logo", action="store_true", help=_("remove o logotipo"))
    idn.add_argument("--logo-dark", metavar=_("ARQUIVO"),
                     help=_("logotipo para o modo escuro (versão clara, mesmo formato e limite do --logo)"))
    idn.add_argument("--no-logo-dark", action="store_true", help=_("remove o logotipo do modo escuro"))
    idn.add_argument("--favicon", metavar=_("ARQUIVO"),
                     help=_("ícone da aba (PNG/ICO/SVG/JPG/WEBP/GIF até 64 KB); sem ele, usa o logotipo"))
    idn.add_argument("--no-favicon", action="store_true", help=_("remove o ícone próprio (volta a usar o logotipo)"))
    idn.add_argument("--theme", choices=["padrao", "rosa", "roxo", "azul"],
                     help=_("tema de cores do painel e dos relatórios (claro e escuro): padrao, rosa, roxo ou azul"))
    idn.add_argument("--color", metavar="#RRGGBB",
                     help=_("cor da empresa em botões, links e destaques do painel e dos relatórios (ex.: #e4007c)"))
    idn.add_argument("--no-color", action="store_true", help=_("volta à cor padrão (azul)"))
    idn.add_argument("-i", "--interactive", action="store_true",
                     help=_("pergunta provedor e setor (Enter mantém o valor atual)"))
    idn.add_argument("--dry-run", action="store_true", help=_("mostra o que mudaria, sem gravar"))
    idn.add_argument("--no-backup", action="store_true", help=_("não cria settings.yaml.bak-<data>"))

    wb = sub.add_parser("web", parents=common,
                        help=_("painel web com login (relatórios, inventário, credenciais, coletas, agendas)"),
                        description=_("Sobe o painel web com login e dois perfis (leitura e acesso total). Rode como o dono do toolkit (systemd), em 127.0.0.1, atrás do nginx — veja web/noc-toolkit-web.service.example e web/nginx-web.conf.example. Crie o primeiro usuário com: noc-toolkit web-user add admin --role admin."))
    wb.add_argument("--host", default="127.0.0.1", help=_("endereço de escuta (padrão 127.0.0.1)"))
    wb.add_argument("--port", type=int, default=8088, help=_("porta (padrão 8088)"))
    wb.add_argument("--threads", type=int, default=None,
                    help=_("threads do servidor (padrão: web.threads do settings.yaml, 8)"))
    wb.add_argument("--schedule-file", metavar=_("ARQ"), default="config/schedule.yaml",
                    help=_("arquivo de agendas editado pelo painel (padrão config/schedule.yaml)"))
    wf = sub.add_parser("web-firewall", parents=common, help=_("firewall do painel: bloqueios de IP e lista branca"),
                        description=_("Mesmo estado do menu Configurações → Firewall da aplicação (state/web_firewall.json). Use para se desbloquear quando o painel recusar o seu IP."))
    wf.add_argument("action", nargs="?",
                    choices=["list", "unblock", "block", "allow", "disallow", "nft-sync", "geo-update"],
                    default="list",
                    help=_("list (padrão), unblock IP, block IP|REDE, allow IP|REDE, disallow IP|REDE, nft-sync (root: aplica no nftables os bloqueios de servidor), geo-update (baixa as redes dos países de web.firewall.geo.allow_countries)"))
    wf.add_argument("address", nargs="?", metavar=_("IP_OU_REDE"), help=_("IP ou rede (CIDR)"))
    wf.add_argument("--duration", choices=["10m", "1h", "1d", "7d", "30d", "perm"], default="1h",
                    help=_("block: por quanto tempo (padrão 1h; perm = sem prazo)"))
    wf.add_argument("--note", default="", help=_("motivo (block/allow)"))
    wf.add_argument("--from-file", action="append", default=[], metavar=_("PAÍS=ARQUIVO"),
                    help=_("geo-update: redes do país lidas de um arquivo (uma por linha), sem baixar; ex.: BR=br.txt"))
    wf.add_argument("--lookup-file", metavar=_("ARQUIVO"),
                    help=_("geo-update: base de países (CSV início,fim,país; .csv.gz do DB-IP lite) local, sem baixar"))
    wf.add_argument("--force", action="store_true", help=_("geo-update: baixa a base de países mesmo se já é deste mês"))
    wf.add_argument("--print", dest="print_only", action="store_true",
                    help=_("nft-sync: só mostra as regras do nftables, sem aplicar"))

    wu = sub.add_parser("web-user", parents=common,
                        help=_("usuários do painel web: add, passwd, role, 2fa-on, 2fa-off, reset-2fa, del, list"),
                        description=_("Gerencia os usuários do painel web (state/web_users.json, hash scrypt). Perfis: admin (acesso total) e leitura."))
    wu.add_argument("action", choices=["add", "passwd", "role", "2fa-on", "2fa-off", "reset-2fa", "del", "list",
                                       "rotate-key"],
                    help=_("ação (2fa-on: o usuário cadastra o aplicativo autenticador no próximo acesso; 2fa-off: volta a só senha; reset-2fa: refaz o cadastro de quem perdeu o celular; rotate-key: troca a chave das sessões — todos entram de novo depois de reiniciar o painel)"))
    wu.add_argument("name", nargs="?", help=_("nome do usuário"))
    wu.add_argument("--role", choices=["admin", "leitura"], help=_("perfil (add: padrão leitura; role: obrigatório)"))
    wu.add_argument("--password-stdin", action="store_true",
                    help=_("lê a senha da entrada padrão (para scripts) em vez de perguntar"))

    hk = sub.add_parser("hostkeys", parents=common, help=_("confere as host keys SSH e alerta as trocadas"),
                        description=_("scan: busca a host key de cada equipamento (só a troca de chaves SSH, sem login) — grava no known_hosts a de quem ainda não tem e ALERTA quem apresenta chave diferente da gravada (nunca troca sozinho). list: alertas pendentes. accept: troca a chave de um equipamento em alerta, conferindo de novo antes."))
    hk.add_argument("action", nargs="?", choices=["scan", "list", "accept"], default="scan",
                    help=_("scan (padrão), list ou accept"))
    _add_filters(hk)
    hk.add_argument("--no-add", action="store_true", help=_("scan: só confere, não grava as chaves novas"))
    hk.add_argument("--workers", type=int, default=10, help=_("equipamentos em paralelo (padrão 10)"))
    hk.add_argument("--timeout", type=float, default=8, help=_("segundos por equipamento (padrão 8)"))
    hk.add_argument("--fingerprint", metavar="SHA256:...",
                    help=_("accept: fingerprint nova esperada (sem ela, mostra e pede confirmação)"))

    sh = sub.add_parser("ssh-sha1", parents=common, help=_("verifica quais equipamentos ainda precisam de SSH com SHA-1"),
                        description=_("Só a troca de chaves SSH (sem login e sem comandos): tenta cada equipamento sem nenhum algoritmo SHA-1 e, se ele recusar, de novo com eles. Grava o resultado em state/ssh_algos.json (painel: Equipamentos → SSH com SHA-1). Saída 2 se algum equipamento que precisa de SHA-1 está sem a exceção legacy_ssh."))
    _add_filters(sh)
    sh.add_argument("--workers", type=int, default=10, help=_("equipamentos em paralelo (padrão 10)"))
    sh.add_argument("--timeout", type=float, default=8, help=_("segundos por equipamento (padrão 8)"))

    bk = sub.add_parser("backup", parents=common, help=_("backup completo dos dados da aplicação (tar.gz)"),
                        description=_("Gera em state/backups um tar.gz com config/, inventory/, .env, state/ (histórico, usuários do painel), web/config.php e uma cópia do log de auditoria. Contém senhas: permissão 600. Registrado na auditoria."))
    bk.add_argument("action", nargs="?", choices=["re-encrypt"], default=None,
                    help=_("re-encrypt: regrava os backups cifrados (.tar.gz.enc) com os parâmetros atuais do scrypt (os de state/backups; com --remote, também os do servidor externo)"))
    bk.add_argument("files", nargs="*", metavar=_("ARQUIVO"),
                    help=_("com re-encrypt: só estes arquivos (nome em state/backups ou caminho)"))
    bk.add_argument("--remote", action="store_true",
                    help=_("com re-encrypt: também os .enc do servidor externo (baixa, regrava e envia de volta)"))
    bk.add_argument("--force", action="store_true",
                    help=_("com re-encrypt: regrava mesmo os que já estão com os parâmetros atuais (sal e nonce novos)"))
    bk.add_argument("--dry-run", action="store_true", help=_("com re-encrypt: só lista o que seria regravado"))
    bk.add_argument("--with-reports", action="store_true", help=_("inclui a pasta de relatórios"))
    bk.add_argument("--label", default="", help=_("identificação no nome do arquivo (ex.: antes-da-migracao)"))
    bk.add_argument("--auto", action="store_true",
                    help=_("backup automático (o que o cron roda): usa backup.auto do settings.yaml (relatórios, retenção local) e envia para o servidor externo de backup.remote, se ligado"))
    bk.add_argument("--verify", nargs="?", const="__ultimo__", default=None, metavar=_("NOME"),
                    help=_("teste de restauração sem restaurar (o que o cron roda): baixa o backup mais recente do servidor externo (ou NOME), decifra, confere manifesto e SHA-256 e apaga a cópia; falha abre o alarme do painel"))
    bk.add_argument("--local", action="store_true",
                    help=_("com --verify: testa um backup de state/backups em vez do servidor externo"))
    bk.add_argument("--decrypt", metavar=_("ARQUIVO"), default="",
                    help=_("decifra um backup .tar.gz.enc (do servidor externo) para .tar.gz ao lado dele, com a senha de NOC_BACKUP_ENCRYPTION_PASSWORD (ou pergunta, no terminal)"))
    bk.add_argument("--send", metavar=_("ARQUIVO"), default="",
                    help=_("só envia um backup já existente (nome em state/backups ou caminho) para o servidor externo configurado em backup.remote"))
    rs = sub.add_parser("restore", parents=common, help=_("restaura um backup gerado pelo backup/painel"),
                        description=_("Confere o backup (manifesto e SHA-256), gera antes um backup do estado atual e restaura config, inventário, .env, histórico e usuários. Nunca altera o log de auditoria. Registrado na auditoria."))
    rs.add_argument("file", help=_("arquivo noc-toolkit-backup_*.tar.gz"))
    rs.add_argument("-y", "--yes", action="store_true", help=_("não pergunta a confirmação"))
    rs.add_argument("--check", action="store_true", help=_("só confere o arquivo, sem restaurar"))
    rs.add_argument("--with-php-config", action="store_true",
                    help=_("restaura também web/config.php (código PHP do painel PHP; padrão: mantém o atual)"))
    rs.add_argument("--no-hostkeys", action="store_true",
                    help=_("não confere as host keys SSH depois (padrão: grava as que faltam e alerta as trocadas)"))

    sc = sub.add_parser("schedule", parents=common,
                        help=_("agendamento por marcação (config/schedule.yaml): list, run, crontab"),
                        description=_("Tarefas agendadas por marcação: cada tarefa do schedule.yaml define filtros (tags, credential, site...), módulos e horário. 'list' mostra as tarefas, 'run TAREFA...' roda agora, 'crontab' gera as linhas do cron."))
    sc.add_argument("action", choices=["list", "run", "crontab"], help="list, run ou crontab")
    sc.add_argument("jobs", nargs="*", metavar=_("TAREFA"), help=_("tarefas para o run (ou use --all)"))
    sc.add_argument("--file", metavar=_("ARQ"),
                    help=_("arquivo de agendamento (padrão: $NOC_TOOLKIT_SCHEDULE ou config/schedule.yaml)"))
    sc.add_argument("--all", action="store_true", help=_("run: todas as tarefas ativas"))
    sc.add_argument("--dry-run", action="store_true",
                    help=_("run: mostra os comandos de cada tarefa e os equipamentos, sem conectar"))
    sc.add_argument("--log", default="logs/schedule.log", metavar=_("ARQ"),
                    help=_("crontab: arquivo de log das execuções (padrão: logs/schedule.log)"))

    tf = sub.add_parser("tag-fix", parents=common,
                        help=_("separa tags juntadas no devices.yaml ([a+b], \"a, b\", [a b] → [a, b])"),
                        description=_("Corrige no devices.yaml as tags escritas como uma só — tags: [a+b], tags: a, b ou tags: [a b] — separando-as numa lista (tags: [a, b]), em defaults, groups e devices. Mantém comentários e o resto do arquivo; cria backup."))
    tf.add_argument("--normalize", action="store_true",
                    help=_("também grava na grafia padrão (minúsculas; '_', '.' e espaço viram '-')"))
    tf.add_argument("--dry-run", action="store_true", help=_("mostra o antes → depois, sem gravar"))
    tf.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))

    tm = sub.add_parser("tag-remove", parents=common,
                        help=_("tira uma tag de todo o inventário"),
                        description=_("Remove a TAG de defaults, groups e devices do devices.yaml, mantendo comentários e o resto do arquivo (com backup). Por padrão pega todas as grafias parecidas."))
    tm.add_argument("tag", metavar="TAG", help=_("tag a remover"))
    tm.add_argument("--exact", action="store_true", help=_("só a grafia exata de TAG, não as parecidas"))
    tm.add_argument("--dry-run", action="store_true", help=_("mostra o que mudaria, sem gravar"))
    tm.add_argument("--no-backup", action="store_true", help=_("não cria devices.yaml.bak-<data>"))
    ii.add_argument("--skip-invalid", action="store_true",
                    help=_("importa as linhas válidas mesmo havendo linhas com erro"))
    ii.add_argument("--default-port", type=int, default=22, help=_("porta SSH quando a coluna estiver vazia (padrão 22)"))
    ii.add_argument("--no-hostkeys", action="store_true",
                    help=_("não busca as host keys SSH dos importados (padrão: busca e grava as novas, alerta as trocadas)"))
    ii.add_argument("--delimiter", choices=["auto", ";", ",", "|", "tab", "space"], default="auto",
                    help=_("separador das colunas (padrão: detecta)"))

    sub.add_parser("list-modules", help=_("lista módulos disponíveis"), parents=common)
    ld = sub.add_parser("list-devices", parents=common,
                        help=_("lista os equipamentos do inventário com tags e credencial (aceita os filtros)"),
                        description=_("Mostra nome, IP:porta, plataforma, site, função, tags e perfil de credencial de cada equipamento, já com as tags de defaults e do grupo somadas. Sem conectar. Use os filtros (-t, -c, -s...) para conferir os alvos de uma marcação."))
    _add_filters(ld)
    ld.add_argument("--format", choices=["table", "csv"], default="table",
                    help=_("table (padrão) ou csv (separador ;, para planilha)"))
    cc = sub.add_parser("check-config", help=_("valida settings, inventário e credenciais sem conectar"),
                        parents=common)
    _add_filters(cc)
    cc.add_argument("--write-missing", nargs="?", const="inventory/to_ssh.txt", metavar=_("ARQ"),
                    help=_("grava os equipamentos sem host key no known_hosts em ARQ (padrão: inventory/to_ssh.txt), no formato do scripts/add_known_hosts.sh; com filtros (-t, -c, -s...), só os selecionados"))
    kr = sub.add_parser("keyring-set", help=_("grava a senha de um perfil no keyring do sistema"), parents=common)
    kr.add_argument("profile", help=_("nome do perfil em credentials (ex.: default)"))
    return parser
