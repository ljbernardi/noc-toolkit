"""Interface de linha de comando do NOC Automation Toolkit."""
from __future__ import annotations

import argparse
import contextlib
import functools
import getpass
import logging
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any

from . import __version__
from .core import i18n
from .core.connection import SSHSession
from .core.i18n import gettext as _
from .core.credentials import Credential, check_env_file_permissions, keyring_set, resolve_credential
from .core import filelock
from .core.history import HistoryStore
from .core.inventory import PLATFORMS, SERIES_ALIASES, filter_devices, load_inventory
from .core.logging_setup import setup_logging
from .core.models import Severity
from .core.report import claim_run, render_html, report_path, write_html, write_json
from .core.runner import run_module
from .core.settings import ConfigError, load_settings, resolve_path
from .modules import REGISTRY
from .modules.base import BaseModule

log = logging.getLogger("noc_toolkit")

EXIT_OK, EXIT_WARNING, EXIT_CRITICAL, EXIT_ERROR = 0, 1, 2, 3


# --------------------------------------------------------------------------- demo
class DemoTimeoutException(Exception):
    pass


def _demo_session_factory(outputs: dict[str, dict[str, str]], unreachable: set[str]):
    class ReplaySession:
        def __init__(self, device, credential, ssh_cfg):
            self.device = device

        def __enter__(self):
            if self.device.name in unreachable:
                raise DemoTimeoutException("timed out (simulado)")
            return self

        def __exit__(self, *exc):
            return None

        def ssh_info(self) -> dict[str, str]:
            return _demo_ssh_info(self.device)

        def run(self, command: str) -> str:
            from .core import savedconfig
            from .core.connection import assert_read_only, split_partition
            assert_read_only(split_partition(command)[1], self.device.platform)   # "[partition P] show ..." (A10)
            if command == savedconfig.COMMAND and command not in outputs[self.device.name]:
                return savedconfig.demo_output(self.device)
            from .core import mgmtplane
            if command not in outputs[self.device.name] and command in mgmtplane.commands(self.device):
                return mgmtplane.demo_output(self.device, command)
            return outputs[self.device.name][command]

    return ReplaySession


def _demo_ssh_info(device) -> dict[str, str]:
    """Algoritmos SSH simulados na demo: ~1 em 4 equipamentos ainda negocia SHA-1 (estável entre execuções)."""
    import zlib

    if zlib.crc32(device.name.encode()) % 4 == 0:
        return {"kex": "diffie-hellman-group14-sha1", "host_key": "ssh-rsa", "cipher": "aes128-ctr",
                "mac": "hmac-sha1", "server": "SSH-2.0-Comware-7.1.064"}
    return {"kex": "curve25519-sha256", "host_key": "ssh-ed25519", "cipher": "aes256-ctr",
            "mac": "hmac-sha2-256", "server": "SSH-2.0-OpenSSH_8.0"}


# --------------------------------------------------------------------------- helpers
def _load_env(cwd: Path) -> None:
    env_file = cwd / ".env"
    if env_file.exists():
        warn = check_env_file_permissions(env_file)
        if warn:
            print(_("AVISO: {warn}", warn=warn), file=sys.stderr)
        from dotenv import load_dotenv
        try:
            load_dotenv(env_file, override=False)
        except OSError as exc:      # ex.: painel web (www-data) gerando o executivo, que não usa as senhas
            print(_("AVISO: não consegui ler {env_file} ({strerror}); seguindo sem ele", env_file=env_file, strerror=exc.strerror), file=sys.stderr)


def _paths(args) -> tuple[Path, Path]:
    settings = resolve_path(args.settings, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
    inventory = resolve_path(args.inventory, "NOC_TOOLKIT_INVENTORY", "inventory/devices.yaml")
    return settings, inventory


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


def _supported(module, devices, quiet: bool = False):
    ok = [d for d in devices if module.supports(d)]
    skipped = [d for d in devices if not module.supports(d)]
    if skipped and not quiet:
        names = ", ".join(f"{d.name} ({d.platform})" for d in skipped)
        print(_("Ignorados — não atendidos por '{module}' (plataforma, série ou função): {names}", module=module.name, names=names), file=sys.stderr)
    return ok


def _filter_text(args) -> str:
    """Filtros informados, para mensagens: "-t regiao-sul -c legado"."""
    parts = []
    for flag, attr in (("-d", "device"), ("-s", "site"), ("-r", "role"), ("-t", "tag"), ("-p", "platform"),
                       ("-c", "credential")):
        for v in getattr(args, attr, None) or []:
            parts.append(f"{flag} {v}")
    return " ".join(parts)


TAG_LIST_MAX = 40


def _tag_key(tag: str) -> str:
    """Grafias que provavelmente são a mesma tag: Regiao_Sul, regiao-sul, regiao.sul."""
    from .core.inventory import normalize_tag
    return normalize_tag(tag)


def _check_tags(devices) -> None:
    """Quantos equipamentos por tag e grafias parecidas (erro de digitação na marcação)."""
    counts: dict[str, int] = {}
    for d in devices:
        for t in d.tags:
            counts[t] = counts.get(t, 0) + 1
    untagged = sum(1 for d in devices if not d.tags)
    if not counts:
        print(_("[INFO] tags: nenhum equipamento marcado"))
        return
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    shown = ", ".join(f"{t}: {n}" for t, n in items[:TAG_LIST_MAX])
    more = _(", ... e mais {n}", n=len(items) - TAG_LIST_MAX) if len(items) > TAG_LIST_MAX else ""
    print(_("[OK]  tags ({n}): {shown}{more}", n=len(counts), shown=shown, more=more) + (_(" · sem tag: {untagged}", untagged=untagged) if untagged else ""))
    groups: dict[str, list[str]] = {}
    for t in counts:
        groups.setdefault(_tag_key(t), []).append(t)
    for spellings in groups.values():
        if len(spellings) > 1:
            desc = " × ".join(f"{t} ({counts[t]})" for t in sorted(spellings, key=lambda t: -counts[t]))
            print(_("[AVISO] tags parecidas (erro de digitação?): {desc} — o filtro -t trata como tags diferentes; corrija com: noc-toolkit tag-rename {t} {t2}", desc=desc, t=min(spellings, key=lambda t: counts[t]), t2=max(spellings, key=lambda t: counts[t])))
    _check_bad_tags(devices)


TAG_OK = r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}"


def _check_bad_tags(devices) -> None:
    """Tags com '+', ',', ';', '|' ou espaço no devices.yaml: quase sempre várias tags escritas como uma só
    (ex.: tags: [a+b] ou tags: a, b) — o -t não encontra nenhuma delas."""
    import re

    where: dict[str, list[str]] = {}
    for d in devices:
        for t in d.tags:
            if not re.fullmatch(TAG_OK, t):
                where.setdefault(t, []).append(d.name)
    for tag, names in sorted(where.items()):
        sample = ", ".join(names[:5]) + (_(" e mais {n}", n=len(names) - 5) if len(names) > 5 else "")
        parts = [x for x in re.split(r"[\s,;|+]+", tag) if x]
        if len(parts) > 1:
            print(_("[AVISO] tag \"{tag}\" junta {n} tags numa só ({n2} equipamento(s): {sample}) — o -t {parts} não encontra esses equipamentos. No devices.yaml separe com vírgula dentro dos colchetes: tags: [{parts2}] — ou corrija tudo de uma vez: noc-toolkit tag-fix --dry-run", tag=tag, n=len(parts), n2=len(names), sample=sample, parts=parts[0], parts2=', '.join(parts)))
        else:
            print(_("[AVISO] tag \"{tag}\" com caractere inválido ({n} equipamento(s): {sample}) — use letras, números, '-', '_', '.' ou ':'", tag=tag, n=len(names), sample=sample))


def cmd_tag_fix(args) -> int:
    from .core.inventory_import import fix_tags
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize), dry_run=True)
    if not changes:
        print(_("Nenhuma tag juntada{v} em {inventory_path} — nada alterado.", v=_(' ou fora da grafia padrão') if args.normalize else '', inventory_path=inventory_path))
        return EXIT_OK
    for c in changes:
        print(f"  ~ {c.where:<30} [{', '.join(c.before)}]  →  [{', '.join(c.after)}]")
    total = _("{n} ponto(s) do inventário", n=len(changes))
    if args.dry_run:
        print(_("Prévia: {total} seriam corrigidos (nada foi gravado). Grave sem o --dry-run.", total=total))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(_("Corrigido: {inventory_path} — {total}.", inventory_path=inventory_path, total=total))
    if backup:
        print(_("Backup:    {backup}", backup=backup))
    return EXIT_OK


def _backup_reencrypt(args, settings: dict, state_dir: Path, benv: dict, enc_password, audit_fn) -> int:
    """backup re-encrypt: .enc antigos (scrypt mais fraco) regravados com os parâmetros atuais."""
    import tempfile

    from .core import backup as bk
    from .core import backup_remote as brem
    from .core.backup_crypt import CURRENT_PARAMS, CryptError, outdated, params_of, reencrypt_file
    cur = "N=2^%d r=%d p=%d" % CURRENT_PARAMS
    bdir = bk.backup_dir(state_dir)
    if args.files:
        local = [Path(f) if ("/" in f or Path(f).is_file()) else bdir / f for f in args.files]
    else:
        local = sorted(bdir.glob("*.enc")) if bdir.is_dir() else []
    todo, skipped, bad = [], [], []
    for p in local:
        try:
            (todo if args.force or outdated(p) else skipped).append(p)
        except (OSError, CryptError) as exc:
            bad.append(f"{p.name}: {exc}")
    rcfg = brem.config(settings)
    remote_todo: list[str] = []
    if args.remote:
        if not rcfg.get("enabled"):
            print(_("ERRO: --remote sem servidor externo ligado (backup.remote.enabled)"), file=sys.stderr)
            return EXIT_ERROR
        try:
            names = [b["name"] for b in brem.list_remote(rcfg, benv, settings.get("ssh") or {})
                     if b["name"].endswith(".enc") and (not args.files or b["name"] in args.files)]
        except brem.RemoteError as exc:
            print(_("ERRO: não consegui listar o servidor externo: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        remote_todo = names           # parâmetros só aparecem depois de baixar: --dry-run lista todos
    print(_("Parâmetros atuais do scrypt: {cur}", cur=cur))
    for p in todo:
        try:
            print(_("  regravar {p} (hoje N=2^%d r=%d p=%d)", p=p.name) % params_of(p))
        except (OSError, CryptError):
            print(_("  regravar {p}", p=p.name))
    for p in skipped:
        print(_("  já atual {p}", p=p.name))
    for n in remote_todo:
        print(_("  servidor externo: {n} (baixa e confere)", n=n))
    for b in bad:
        print(_("  ERRO {b}", b=b), file=sys.stderr)
    if args.dry_run or not (todo or remote_todo):
        if not (todo or remote_todo):
            print(_("Nada para regravar."))
        return EXIT_ERROR if bad else EXIT_OK
    pw = enc_password()
    if not pw:
        from .core.backup_crypt import PASSWORD_ENV
        print(_("ERRO: informe a senha (variável {password_env} ou terminal)", password_env=PASSWORD_ENV), file=sys.stderr)
        return EXIT_ERROR
    done = 0
    for p in todo:
        try:
            old = params_of(p)
            reencrypt_file(p, pw)
            done += 1
            print(f"OK {p.name}")
            audit_fn("backup-recifrado", p.name, de="N=2^%d r=%d p=%d" % old, para=cur)
        except (OSError, CryptError) as exc:
            bad.append(f"{p.name}: {exc}")
            print(_("ERRO {p}: {exc} (original intacto)", p=p.name, exc=exc), file=sys.stderr)
    for n in remote_todo:
        with tempfile.TemporaryDirectory(dir=bdir if bdir.is_dir() else None, prefix=".recifrar-") as td:
            try:
                got = brem.fetch(rcfg, benv, n, Path(td), settings.get("ssh") or {})
                if not args.force and not outdated(got):
                    print(_("já atual (servidor externo) {n}", n=n))
                    continue
                old = params_of(got)
                reencrypt_file(got, pw)
                brem.send(got, dict(rcfg, keep=0, encrypt=False), benv, settings.get("ssh") or {})
                done += 1
                print(_("OK (servidor externo) {n}", n=n))
                audit_fn("backup-recifrado", n, origem=brem.describe(rcfg), de="N=2^%d r=%d p=%d" % old, para=cur)
            except (OSError, CryptError, brem.RemoteError) as exc:
                bad.append(f"{n}: {exc}")
                print(_("ERRO (servidor externo) {n}: {exc} (o arquivo de lá não foi trocado)", n=n, exc=exc), file=sys.stderr)
    print(_("Regravados: {done}; com erro: {n}", done=done, n=len(bad)))
    return EXIT_ERROR if bad else EXIT_OK


def cmd_backup(args) -> int:
    """backup / restore: dados da aplicação, com registro na auditoria."""
    import getpass

    from . import __version__
    from .core import audit
    from .core import backup as bk
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    g = settings["general"]
    root = Path.cwd()

    def rel(v):
        q = Path(str(v)).expanduser()
        return q if q.is_absolute() else root / q
    state_dir, log_dir, reports = rel(g.get("state_dir", "state")), rel(g.get("log_dir", "logs")), \
        rel(g.get("output_dir", "reports"))
    who = getpass.getuser()
    from .core.hostkeys import target_file
    kh = target_file(settings["ssh"])
    from .core.backup_crypt import PASSWORD_ENV as ENC_ENV
    # o backup não carrega o .env inteiro (não precisa das senhas dos equipamentos): só as variáveis NOC_BACKUP_*
    # (servidor externo, S3, criptografia), que o cron precisa para enviar, testar e decifrar
    benv = dict(os.environ)
    try:
        from dotenv import dotenv_values
        envf = root / ".env"
        if envf.is_file():
            benv.update({k: v for k, v in dotenv_values(envf).items() if k.startswith("NOC_BACKUP_") and v
                         and k not in os.environ})
    except (ImportError, OSError):
        pass

    def enc_password() -> str | None:
        pw = benv.get(ENC_ENV)
        if not pw and sys.stdin.isatty():
            pw = getpass.getpass(_("Senha de criptografia do backup: "))
        return pw or None

    if args.command == "backup" and getattr(args, "verify", None) is not None:
        from datetime import datetime

        from .core import backup_verify
        name = "" if args.verify == "__ultimo__" else args.verify
        res = backup_verify.run(state_dir, settings, benv, who, origin="cron", name=name,
                                source="local" if args.local else "",
                                audit=lambda a, t, **kw: audit.write(log_dir, who, "cron", a, t, **kw))
        stamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        if res["ok"]:
            sm = res["summary"]
            print(_("[{stamp}] teste de restauração OK: {file} ({source}", stamp=stamp, file=res['file'], source=_(res['source']))
                  + (_(", decifrado") if res.get("decrypted") else "") + _("): {files} arquivo(s) conferidos, backup de {created}", files=sm['files'], created=sm.get('created')) + (_("; alarme encerrado") if res["alarm_change"] == "encerrado" else ""))
            return EXIT_OK
        print(_(_("[{stamp}] teste de restauração FALHOU ({source}{v}): {error}"), stamp=stamp, source=_(res["source"]), v=': ' + res["file"] if res.get("file") else '', error=res.get("error")) + (_("; alarme aberto no painel") if res["alarm_change"] == "aberto" else ""),
              file=sys.stderr)
        return EXIT_ERROR
    if args.command == "backup" and getattr(args, "action", None) == "re-encrypt":
        return _backup_reencrypt(args, settings, state_dir, benv, enc_password,
                                 lambda a, t, **kw: audit.write(log_dir, who, "cli", a, t, **kw))
    if args.command == "backup" and getattr(args, "decrypt", ""):
        from .core.backup_crypt import CryptError, decrypt_file, is_encrypted, plain_name
        src = Path(args.decrypt)
        if not src.is_file() or not is_encrypted(src):
            print(_("ERRO: {src} não existe ou não é um backup cifrado pelo noc-toolkit", src=src), file=sys.stderr)
            return EXIT_ERROR
        dest = src.with_name(plain_name(src.name))
        if dest == src or dest.exists():
            dest = src.with_name(plain_name(src.name).removesuffix(".tar.gz") + "_decifrado.tar.gz")
        pw = enc_password()
        if not pw:
            print(_("ERRO: informe a senha (variável {enc_env} ou terminal)", enc_env=ENC_ENV), file=sys.stderr)
            return EXIT_ERROR
        try:
            decrypt_file(src, dest, pw)
        except CryptError as exc:
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        print(_("Decifrado: {dest} — restaure com: noc-toolkit restore {dest}", dest=dest))
        return EXIT_OK
    if args.command == "backup" and getattr(args, "send", ""):
        from .core import backup_remote
        src = Path(args.send)
        if not src.is_file():
            src = bk.backup_dir(state_dir) / args.send
        if not src.is_file():
            print(_("ERRO: backup {send} não encontrado", send=args.send), file=sys.stderr)
            return EXIT_ERROR
        rcfg = backup_remote.config(settings)
        try:
            res = backup_remote.send(src, rcfg, benv, settings.get("ssh") or {})
        except backup_remote.RemoteError as exc:
            audit.write(log_dir, who, "cli", "backup-envio-externo-falhou", src.name, erro=str(exc)[:300])
            print(_("ERRO: envio para {rcfg}: {exc}", rcfg=backup_remote.describe(rcfg), exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-enviado-externo", src.name, destino=res.location,
                    apagados=len(res.pruned))
        print(_("Enviado: {location}", location=res.location) + (_("; apagados no destino: {pruned}", pruned=', '.join(res.pruned)) if res.pruned else "")
              + (f" ({res.prune_note})" if res.prune_note else ""))
        return EXIT_OK
    if args.command == "backup" and getattr(args, "auto", False):
        from .core import backup_auto
        from datetime import datetime
        st = backup_auto.run(root, state_dir, log_dir, reports, settings, benv, who,
                             version=__version__, known_hosts=kh, origin="cron",
                             audit=lambda a, t, **kw: audit.write(log_dir, who, "cron", a, t, **kw))
        stamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        if st.get("file"):
            print(_("[{stamp}] backup automático: {file} ({size:.1f} MB)", stamp=stamp, file=st['file'], size=st['size'] / 1048576)
                  + (_("; apagados (retenção): {pruned_local}", pruned_local=', '.join(st['pruned_local'])) if st["pruned_local"] else ""))
        r = st.get("remote")
        if r:
            print(_("[{stamp}] envio para {target}: ", stamp=stamp, target=r['target']) + (_("OK {location}", location=r.get('location')) if r["ok"] else
                                                               _("ERRO {error}", error=r.get('error'))))
        if st.get("error"):
            print(_("[{stamp}] ERRO: {error}", stamp=stamp, error=st['error']), file=sys.stderr)
        return EXIT_OK if st.get("ok") else EXIT_ERROR
    if args.command == "backup":
        try:
            dest = bk.create(root, state_dir, log_dir, reports, who, with_reports=args.with_reports, known_hosts=kh,
                             label=args.label, version=__version__,
                             encrypt_password=bk.local_password(settings, benv))
        except (OSError, bk.BackupError) as exc:
            audit.write(log_dir, who, "cli", "backup-falhou", "", erro=str(exc)[:200])
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-gerado", dest.name, tamanho=dest.stat().st_size,
                    relatorios=args.with_reports, cifrado=dest.name.endswith(".enc"))
        print(_("Backup: {resolve} ({st_size:.1f} MB) — contém senhas, guarde com cuidado", resolve=dest.resolve(), st_size=dest.stat().st_size / 1048576))
        return EXIT_OK
    src = orig = Path(args.file)
    pw_used: str | None = None
    try:
        from .core.backup_crypt import is_encrypted
        if is_encrypted(src):
            pw_used = enc_password()
            src = bk.decrypt_for_restore(src, state_dir, pw_used)
        man = bk.inspect(src)
    except bk.BackupError as exc:
        if src != orig:
            src.unlink(missing_ok=True)
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    try:
        return _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used)
    finally:
        if src != orig:                    # cópia decifrada temporária: não fica em claro no disco
            src.unlink(missing_ok=True)


def _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used) -> int:
    from . import __version__
    from .core import audit
    print(_("Backup de {created} por {user} (v{version}): {n} arquivo(s)", created=man.get('created'), user=man.get('user'), version=man.get('version'), n=len(man['files'])))
    if args.check:
        print(_("OK: arquivo conferido (manifesto e caminhos)."))
        return EXIT_OK
    if not args.yes:
        if not sys.stdin.isatty() or input(_("Restaurar sobre a instalação atual? Digite RESTAURAR: ")).strip() != "RESTAURAR":
            print(_("Cancelado."))
            return EXIT_ERROR
    try:
        try:
            pre_pw = bk.local_password(settings, benv)
        except bk.BackupError:
            pre_pw = pw_used
            if not pre_pw:
                print(_("AVISO: backup.encrypt_local ligado e sem a senha de criptografia: a cópia do estado anterior fica em claro."), file=sys.stderr)
        pre = bk.create(root, state_dir, log_dir, reports, who, with_reports=bool(man.get("with_reports")),
                        known_hosts=kh, label="antes-da-restauracao", version=__version__,
                        encrypt_password=pre_pw)
        audit.write(log_dir, who, "cli", "backup-gerado", pre.name, motivo="automático antes da restauração")
        res = bk.restore(src, root, state_dir, reports, known_hosts=kh, php_config=args.with_php_config)
    except (OSError, bk.BackupError) as exc:
        audit.write(log_dir, who, "cli", "backup-restauracao-falhou", src.name, erro=str(exc)[:300])
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    audit.write(log_dir, who, "cli", "backup-restaurado", src.name, arquivos=len(res["restored"]),
                chave_sessao_trocada=res.get("session_key_rotated", False),
                gerado_em=man.get("created"), gerado_por=man.get("user"), copia_anterior=pre.name)
    print(_("Restaurado: {n} arquivo(s). Cópia do estado anterior: {pre}", n=len(res['restored']), pre=pre))
    if bk.PHP_CONFIG in res.get("skipped", []):
        print(_("{php_config} do backup não foi restaurado (código PHP): o atual ficou. Para trazê-lo, confira o arquivo e use --with-php-config.", php_config=bk.PHP_CONFIG))
    if res.get("known_hosts_added"):
        print(_("known_hosts: {known_hosts_added} host key(s) do backup acrescentada(s) em {kh} (as já conhecidas não foram trocadas)", known_hosts_added=res['known_hosts_added'], kh=kh))
    print(_("O log de auditoria não foi alterado. A chave das sessões do painel foi trocada (a do backup nunca é restaurada). Reinicie o painel: sudo systemctl restart noc-toolkit-web"))
    if not args.no_hostkeys:
        _auto_hostkeys(args, None, _("restauração"))
    return EXIT_OK


def cmd_ssh_sha1(args) -> int:
    """ssh-sha1 — verificação sem login de quem ainda precisa de SSH com SHA-1."""
    import getpass

    from .core import audit
    from .core import sshlegacy
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    log_dir = Path(str(settings["general"].get("log_dir", "logs"))).expanduser()
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    if not devices:
        print(_("Nenhum equipamento selecionado."))
        return EXIT_OK
    print(_("Verificando {n} equipamento(s) (só a troca de chaves SSH, sem login)...", n=len(devices)))
    res = sshlegacy.scan(devices, settings, workers=args.workers, timeout=args.timeout)
    glob = bool((settings.get("ssh") or {}).get("legacy_algorithms", True))
    by = {d.name: d for d in devices}
    missing = []
    for name in res["sha1"]:
        dev = by[name].vars.get("legacy_ssh")
        exc = _("legacy_ssh: true") if dev else (_("SEM EXCEÇÃO") if not glob or dev is False else _("sem exceção (vale o global)"))
        if not dev:
            missing.append(name)
        print(f"  SHA-1  {name} ({by[name].host}): {'; '.join(res['results'][name]['legacy'])} [{exc}]")
    for name in res["erro"]:
        print(_("  ERRO   {v} ({host}): {error}", v=name, host=by[name].host, error=res['results'][name]['error']))
    print(_("Resumo: {n} precisam de SHA-1, {n2} com algoritmos atuais, {n3} sem resposta.", n=len(res['sha1']), n2=len(res['atual']), n3=len(res['erro'])))
    audit.write(log_dir, getpass.getuser(), "cli", "ssh-sha1-verificacao", f"{len(devices)} equipamento(s)",
                sha1=len(res["sha1"]), sem_excecao=len(missing), erro=len(res["erro"]))
    if missing:
        print(_("Sem a exceção legacy_ssh: {missing}. Antes de ssh.legacy_algorithms: false, libere neles (painel: Equipamentos → SSH com SHA-1).", missing=', '.join(missing)))
        return EXIT_CRITICAL
    return EXIT_OK


def cmd_hostkeys(args) -> int:
    """hostkeys scan|list|accept — known_hosts dos equipamentos, com alerta de troca."""
    import getpass

    from .core import audit
    from .core import hostkeys as hk
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    g, ssh = settings["general"], settings["ssh"]
    state_dir = Path(str(g.get("state_dir", "state"))).expanduser()
    log_dir = Path(str(g.get("log_dir", "logs"))).expanduser()
    who = getpass.getuser()
    if args.action == "list":
        rows = hk.alerts(state_dir)
        if not rows:
            print(_("Nenhuma troca de host key pendente."))
            return EXIT_OK
        for r in rows:
            print(_("{device} ({key}) — visto em {t} ({source})", device=r['device'], key=r['key'], t=r['seen'].replace('T', ' '), source=r.get('source', '')))
            for o in r.get("old") or []:
                print(_("    gravada: {type} {sha256}", type=o['type'], sha256=o['sha256']))
            print(_("    NOVA:    {type} {sha256}  {md5}", type=r['new']['type'], sha256=r['new']['sha256'], md5=r['new']['md5']))
        print(_("Confira a fingerprint nova no próprio equipamento (display/show ssh server key...) e troque com: noc-toolkit hostkeys accept -d NOME"))
        return EXIT_CRITICAL
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    if args.action == "accept":
        if not args.device or len(devices) != 1:
            print(_("ERRO: accept precisa de um equipamento: -d NOME"), file=sys.stderr)
            return EXIT_ERROR
        d = devices[0]
        cur = {r["device"]: r for r in hk.alerts(state_dir)}.get(d.name)
        if not cur:
            print(_("{d}: não há troca de host key pendente.", d=d.name))
            return EXIT_OK
        fp = cur["new"]["sha256"]
        if args.fingerprint:
            if args.fingerprint.strip() not in (fp, cur["new"]["md5"]):
                print(_("ERRO: a fingerprint informada não é a do alerta ({fp})", fp=fp), file=sys.stderr)
                return EXIT_ERROR
        else:
            print(_("{d}: trocar a host key gravada pela NOVA {type} {fp} ({md5})?", d=d.name, type=cur['new']['type'], fp=fp, md5=cur['new']['md5']))
            if not sys.stdin.isatty() or input(_("Confira no equipamento e digite TROCAR: ")).strip() != "TROCAR":
                print(_("Cancelado."))
                return EXIT_ERROR
        try:
            res = hk.replace(d, ssh, state_dir, cur["new"]["b64"], timeout=args.timeout, settings=settings)
        except hk.HostKeyError as exc:
            audit.write(log_dir, who, "cli", "hostkey-troca-recusada", d.name, motivo=str(exc)[:200])
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "hostkey-trocada", d.name, host=res["name"], nova=res["new"]["sha256"],
                    antiga=",".join(o["sha256"] for o in res["old"]))
        print(_("{d}: host key trocada ({removed} entrada(s) antiga(s) removida(s); cópia known_hosts.bak-*) → {file}", d=d.name, removed=res['removed'], file=res['file']))
        return EXIT_OK
    if not devices:
        print(_("Nenhum equipamento selecionado."))
        return EXIT_OK
    print(_("Conferindo a host key de {n} equipamento(s) (sem login)...", n=len(devices)))
    res = hk.verify(devices, ssh, state_dir, add=not args.no_add, workers=args.workers, timeout=args.timeout,
                    source="hostkeys scan", settings=settings)
    count: dict[str, int] = {}
    for r in res:
        count[r["status"]] = count.get(r["status"], 0) + 1
        via = (f"  (via jump host {r['via']}: " + {"confere": _("o jump host conhece a mesma chave"),
                                                   "desconhecida": _("o jump host não conhecia")}.get(r.get("jump", ""), "")
               + ")") if r.get("via") else ""
        if r["status"] == "added":
            print(_("  + {device:<24} gravada   {type} {sha256}{via}", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256'], via=via))
        elif r["status"] == "new":
            print(_("  ? {device:<24} sem host key gravada: {type} {sha256}", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256']))
        elif r["status"] == "changed":
            print(_("  ! {device:<24} HOST KEY TROCADA — nova {type} {sha256} (gravada: {old})", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256'], old=', '.join(o['sha256'] for o in r['old'])))
        elif r["status"] == "fail":
            print(_("  x {device:<24} sem resposta: {error}", device=r['device'], error=r['error']))
    added = [r["device"] for r in res if r["status"] == "added"]
    changed = [r for r in res if r["status"] == "changed"]
    if added:
        audit.write(log_dir, who, "cli", "hostkeys-gravadas", ",".join(added)[:500], total=len(added))
    for r in changed:
        if r.get("fresh"):
            audit.write(log_dir, who, "cli", "hostkey-alerta", r["device"], nova=r["new"]["sha256"])
    print(_("Resumo: {ok} conferem, {added} gravadas, {new} sem gravar, {n} TROCADAS, {fail} sem resposta.", ok=count.get('ok', 0), added=count.get('added', 0), new=count.get('new', 0), n=len(changed), fail=count.get('fail', 0)))
    if changed:
        print(_("Troque só depois de conferir no equipamento: painel > Host keys, ou noc-toolkit hostkeys accept -d NOME"))
        return EXIT_CRITICAL
    return EXIT_WARNING if count.get("fail") else EXIT_OK


def _web_store(args):
    from .web.auth import UserStore
    settings_path, _unused = _paths(args)
    st = Path(load_settings(settings_path)["general"].get("state_dir", "state")).expanduser()
    return UserStore((st if st.is_absolute() else Path.cwd() / st) / "web_users.json")


def cmd_web_firewall(args) -> int:
    """web-firewall: bloqueios de IP e lista branca do painel (o mesmo estado da tela)."""
    import getpass
    from datetime import datetime as _dt

    from .core import audit
    from .web.firewall import (MANUAL_CHOICES, Firewall, FirewallError, human, note_label, nft_script,
                               parse_policy, policy_text, stage_label)
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    g = settings["general"]
    pol, warns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in warns:
        print(_("AVISO: {w}", w=w), file=sys.stderr)
    st = Path(str(g.get("state_dir", "state"))).expanduser()
    st = st if st.is_absolute() else Path.cwd() / st
    log_dir = Path(str(g.get("log_dir", "logs"))).expanduser()
    log_dir = log_dir if log_dir.is_absolute() else Path.cwd() / log_dir
    fw = Firewall(st / "web_firewall.json", pol, ban_log=log_dir / "web-firewall.log")
    who = getpass.getuser()
    if args.action == "geo-update":
        from .web.geo import SOURCE_V4, SOURCE_V6, GeoError
        from .web.geo import update as geo_update
        files = {}
        for spec in args.from_file:
            cc, _unused, fn = spec.partition("=")
            try:
                files[cc.strip().upper()] = Path(fn).expanduser().read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                print(_("ERRO: --from-file {spec}: {exc}", spec=spec, exc=exc), file=sys.stderr)
                return EXIT_ERROR
        from .web.geo import LOOKUP_SOURCE, record_run, run_origin, update_lookup
        ccs = pol["geo"]["countries"] or list(files)
        rc = EXIT_OK
        notes: list[str] = []
        if ccs:
            try:
                res = geo_update(st / "geoip", ccs, pol["geo"]["source_v4"] or SOURCE_V4,
                                 pol["geo"]["source_v6"] or SOURCE_V6, files=files)
                audit.write(log_dir, who, "cli", "firewall-paises-atualizado", ",".join(res["countries"]),
                            ipv4=res["total_v4"], ipv6=res["total_v6"])
                for cc, d in res["per_country"].items():
                    print(_("  {cc}: {v4} redes IPv4, {v6} IPv6 ({source})", cc=cc, v4=d['v4'], v6=d['v6'], source=d['source']))
                notes.append(_("redes de {countries}: {total_v4} IPv4, {total_v6} IPv6", countries=', '.join(res['countries']), total_v4=res['total_v4'], total_v6=res['total_v6']))
                print(_("Redes permitidas gravadas em {json}", json=st / 'geoip' / 'allow.json')
                      + ("" if pol["geo"]["countries"] else
                         _(" — ligue com web.firewall.geo.allow_countries no settings.yaml")))
            except GeoError as exc:
                audit.write(log_dir, who, "cli", "firewall-paises-falhou", ",".join(ccs), erro=str(exc)[:200])
                print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
                notes.append(_("ERRO nas redes: {exc}", exc=exc))
                rc = EXIT_ERROR
        else:
            print(_("Bloqueio por país desligado (web.firewall.geo.allow_countries vazio): redes não baixadas."))
        if pol["geo"]["lookup"] or args.lookup_file:
            try:
                data = Path(args.lookup_file).expanduser().read_bytes() if args.lookup_file else None
                m = update_lookup(st / "geoip", pol["geo"]["lookup_source"] or LOOKUP_SOURCE, data=data,
                                  force=args.force)
                if m is None:
                    print(_("Base de países (país de cada IP) já é deste mês."))
                    notes.append(_("base de países já era deste mês"))
                else:
                    audit.write(log_dir, who, "cli", "firewall-base-paises", m["source"], ipv4=m["v4"], ipv6=m["v6"])
                    print(_("Base de países atualizada: {v4} faixas IPv4 e {v6} IPv6 ({source})", v4=m['v4'], v6=m['v6'], source=m['source']))
                    notes.append(_("base de países: {v4} faixas IPv4, {v6} IPv6", v4=m['v4'], v6=m['v6']))
            except (GeoError, OSError) as exc:
                print(_("ERRO: base de países: {exc}", exc=exc), file=sys.stderr)
                notes.append(_("ERRO na base de países: {exc}", exc=exc))
                rc = EXIT_ERROR
        try:
            record_run(st / "geoip", run_origin(), rc == EXIT_OK, notes or [_("nada a atualizar")])
        except OSError as exc:
            print(_("AVISO: não gravei o histórico ({exc})", exc=exc), file=sys.stderr)
        return rc
    if args.action == "nft-sync":
        bans = fw.server_bans()
        fw.sync_geo(pol)
        geo_nets = None
        if fw.load().get("geo", {}).get("server"):
            import json as _json

            from .web.firewall import geo_sets
            try:
                gdata = _json.loads((st / "geoip" / "allow.json").read_text(encoding="utf-8"))
                geo_nets = geo_sets(gdata, fw.load()["allow"].keys()) if gdata.get("v4") or gdata.get("v6") else None
            except (OSError, ValueError):
                print(_("AVISO: bloqueio por país sem a lista de redes — rode geo-update"), file=sys.stderr)
        script = nft_script(bans, pol["server"]["ports"], geo=geo_nets)
        if args.print_only:
            print(script, end="")
            return EXIT_OK
        if pol["server"]["method"] != "nftables":
            print(_("web.firewall.server_ban.method não é 'nftables': nada a aplicar (use --print para ver)"))
            return EXIT_OK
        import shutil as _sh
        import subprocess as _sp
        nft = _sh.which("nft") or "/usr/sbin/nft"
        r = _sp.run([nft, "-f", "-"], input=script, text=True, capture_output=True, check=False)
        if r.returncode != 0:
            print(_("ERRO: nft: {stdout} (rode como root)", stdout=r.stderr.strip() or r.stdout.strip()), file=sys.stderr)
            return EXIT_ERROR
        print(_("nftables: tabela inet noc_toolkit com {n} endereço(s) bloqueado(s)", n=len(bans)))
        return EXIT_OK
    if args.action != "list" and not args.address:
        print(_("ERRO: {action} precisa do IP ou rede", action=args.action), file=sys.stderr)
        return EXIT_ERROR
    try:
        if args.action == "unblock":
            if not fw.unblock(args.address):
                print(_("{address}: não estava bloqueado (veja web-firewall list)", address=args.address))
                return EXIT_OK
            audit.write(log_dir, who, "cli", "firewall-desbloqueio", args.address)
            print(_("{address} desbloqueado.", address=args.address))
        elif args.action == "block":
            k = fw.block(args.address, MANUAL_CHOICES[args.duration], who, args.note)
            audit.write(log_dir, who, "cli", "firewall-bloqueio-manual", k, duracao=args.duration, nota=args.note)
            print(_("{k} bloqueado ({duration}).", k=k, duration=_('sem prazo') if args.duration == 'perm' else args.duration))
        elif args.action == "allow":
            k = fw.allow(args.address, who, args.note)
            audit.write(log_dir, who, "cli", "firewall-lista-branca-add", k, nota=args.note)
            print(_("{k} na lista branca.", k=k))
        elif args.action == "disallow":
            if fw.disallow(args.address):
                audit.write(log_dir, who, "cli", "firewall-lista-branca-remove", args.address)
                print(_("{address} saiu da lista branca.", address=args.address))
            else:
                print(_("{address} não está na lista branca.", address=args.address))
        else:
            s = fw.summary()
            print(_("Política: {pol}; zera após {reset_after} sem falhas", pol=policy_text(pol), reset_after=human(pol['reset_after'])))
            sm = pol["server"]
            print(_("Bloqueio no servidor: ") + (_("desligado") if sm["method"] == "none" else
                  _(_("{method} a partir de {min_block} — {n} endereço(s) agora"), method=sm["method"], min_block=human(sm["min_block"]), n=len(s["server"]))))
            from .web.firewall import server_status
            from .web.geo import GeoAllow
            gmeta = GeoAllow(st / "geoip").loaded()
            fw.sync_geo(pol)
            if sm["method"] != "none":
                print(_("  situação: {text_}", text_=server_status(fw, pol, gmeta)['text']))
            gc = pol["geo"]["countries"]
            print(_("Bloqueio por país: ") + (_("desligado") if not gc else
                  _("só {gc} — ", gc=', '.join(gc)) + (_("{total_v4} redes IPv4 e {total_v6} IPv6", total_v4=gmeta['total_v4'], total_v6=gmeta['total_v6'])
                                              if gmeta else _(_("SEM a lista de redes (ninguém bloqueado): rode geo-update")))))
            if gc or pol["geo"]["lookup"]:
                from .web.geo import runs_status
                rs = runs_status(st / "geoip")
                la = rs["last_auto"]
                print(_("Atualização automática dos países: {text_}", text_=rs['text'])
                      + (_(" (última: {m}, {falhou})", m=i18n.fmt_dt(_dt.fromtimestamp(la['ts'])), falhou='ok' if la['ok'] else _('FALHOU')) if la else ""))
            print(_("Falhas de login nas últimas 24 h: {fails_24h} de {ips_24h} IP(s)", fails_24h=s['fails_24h'], ips_24h=s['ips_24h']))
            print(_("Bloqueios ativos ({n}):", n=len(s['blocks'])))
            for b in s["blocks"]:
                until = i18n.fmt_dt(_dt.fromtimestamp(b["until"])) if b["until"] else _("sem prazo")
                kind = _("automático ({stage})", stage=stage_label(pol, b['stage'])) if b["kind"] == "auto" else _("manual")
                kind += _(" +servidor") if b.get("server") else ""
                left = _(", falta {left}", left=human(b['left'])) if b.get("left") else ""
                print(_("  {key:<20} {kind:<22} até {until}{left}", key=b['key'], kind=kind, until=until, left=left))
            print(_("Lista branca ({n}):", n=len(s['allow'])))
            for a in s["allow"]:
                print(f"  {a['key']:<20} {note_label(a.get('note'))}")
    except FirewallError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def cmd_web(args) -> int:
    """web: sobe o painel (waitress) — o diretório atual é a instalação."""
    try:
        from waitress import serve

        from .web.app import create_app
    except ImportError as exc:
        print(_("ERRO: dependência do painel ausente ({exc}) — bash scripts/install_deps.sh -e .", exc=exc.name),
              file=sys.stderr)
        return EXIT_ERROR
    settings_path, inventory_path = _paths(args)
    gargs = []
    if args.settings:
        gargs += ["--settings", str(Path(args.settings).resolve())]
    if args.inventory:
        gargs += ["--inventory", str(Path(args.inventory).resolve())]
    app = create_app(Path.cwd(), settings_path, inventory_path, Path(args.schedule_file).resolve(), gargs)
    store = app.extensions["noc"]["users"]
    if not store.list():
        print(_("AVISO: nenhum usuário — crie o primeiro: noc-toolkit web-user add admin --role admin"), file=sys.stderr)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(_("AVISO: escutando em {host}: prefira 127.0.0.1 atrás do nginx (HTTPS e restrição de acesso)", host=args.host),
              file=sys.stderr)
    print(_("Painel web em http://{host}:{port}/ (Ctrl+C para parar)", host=args.host, port=args.port))
    threads = args.threads
    if threads is None:
        try:
            threads = int((load_settings(settings_path).get("web") or {}).get("threads") or 8)
        except Exception:  # noqa: BLE001
            threads = 8
    threads = max(2, min(64, threads))
    print(_("Threads do painel: {threads}", threads=threads))
    app.config["NOC_THREADS"] = threads
    # o waitress 3 apaga os X-Forwarded-* por padrão: sem isto o painel não sabe que o acesso ao nginx foi por HTTPS.
    # Quem decide se o cabeçalho é confiável é o web/clientip.py (só do loopback ou de web.trusted_proxies).
    serve(app, host=args.host, port=args.port, threads=threads, ident="noc-toolkit",
          clear_untrusted_proxy_headers=False)
    return EXIT_OK


def cmd_web_user(args) -> int:
    """web-user: usuários do painel."""
    import getpass

    from .web.auth import ROLES, UserError
    store = _web_store(args)

    def ask() -> str:
        if args.password_stdin:
            return sys.stdin.readline().rstrip("\n")
        pw = getpass.getpass(_("Senha (mínimo 10 caracteres): "))
        if pw != getpass.getpass(_("Confirme: ")):
            raise UserError(_("a confirmação não confere"))
        return pw

    try:
        if args.action == "rotate-key":
            from .core import audit
            from .core.backup import SESSION_KEY, rotate_session_key
            had = rotate_session_key(store.path.parent)
            log_dir = Path(load_settings(_paths(args)[0])["general"].get("log_dir", "logs")).expanduser()
            audit.write(log_dir if log_dir.is_absolute() else Path.cwd() / log_dir, getpass.getuser(), "cli",
                        "chave-sessao-trocada", SESSION_KEY, havia=had)
            print((_("Chave das sessões apagada") if had else _("Não havia chave de sessão")) + _(" ({session_key}). Reinicie o painel (sudo systemctl restart noc-toolkit-web): ele gera outra e todos entram de novo.", session_key=store.path.parent / SESSION_KEY))
            return EXIT_OK
        if args.action == "list":
            rows = store.list()
            if not rows:
                print(_("Nenhum usuário. Crie o primeiro: noc-toolkit web-user add admin --role admin"))
            for u in rows:
                mfa = _("2FA ativo") if u["totp_enabled"] else _("2FA pendente") if u.get("mfa_required") else _("sem 2FA")
                print(_("{u:<20} {role:<13} {mfa:<13} último acesso: {t}", u=u['name'], role=ROLES[u['role']], mfa=mfa, t=(u.get('last_login') or '—').replace('T', ' ')))
            return EXIT_OK
        if not args.name:
            raise UserError(_("informe o nome do usuário"))
        if args.action == "add":
            store.add(args.name, ask(), args.role or "leitura")
            print(_("Usuário {args} criado ({leitura}).", args=args.name.lower(), leitura=ROLES[args.role or 'leitura']))
        elif args.action == "passwd":
            store.set_password(args.name, ask())
            print(_("Senha de {args} alterada (sessões abertas encerradas).", args=args.name))
        elif args.action == "role":
            if not args.role:
                raise UserError(_("informe --role admin ou --role leitura"))
            store.set_role(args.name, args.role)
            print(_("Perfil de {args}: {role}.", args=args.name, role=ROLES[args.role]))
        elif args.action in ("2fa-on", "2fa-off"):
            store.set_mfa_required(args.name, args.action == "2fa-on")
            print(_("2FA de {args} ", args=args.name) + (_("ativado: no próximo acesso ele cadastra o aplicativo autenticador.")
                                             if args.action == "2fa-on" else _("desativado: entra só com a senha."))
                  + _(" Sessões abertas encerradas."))
        elif args.action == "reset-2fa":
            store.totp_reset(args.name)
            print(_("2FA de {args} desligado: no próximo login ele cadastra o aplicativo de novo.", args=args.name))
        elif args.action == "del":
            store.delete(args.name)
            print(_("Usuário {args} apagado.", args=args.name))
    except UserError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def cmd_identity(args) -> int:
    """identity: mostra ou grava provedor, setor e logotipo no settings.yaml."""
    from .core.settings import LOGO_MAX_BYTES, identity, identity_mutator, install_dir, logo_check, logo_path
    from .core.yamledit import edit_inventory

    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    cur = identity(settings)
    g = settings.get("general") or {}
    want: dict[str, str | None] = {}
    if args.interactive:
        if not sys.stdin.isatty():
            print(_("ERRO: --interactive precisa de terminal; use -o e -d"), file=sys.stderr)
            return EXIT_ERROR
        org = input(_("Provedor/empresa [{v}]: ", v=g.get('organization') or '')).strip()
        dept = input(_("Setor [{department}]: ", department=cur['department'])).strip()
        if org:
            want["organization"] = org
        if dept:
            want["department"] = dept
    for key in ("organization", "department"):
        v = getattr(args, key)
        if v is not None:
            if not v.strip() or len(v) > 120 or any(c in v for c in "\r\n"):
                print(_("ERRO: {key} vazio, com quebra de linha ou maior que 120 caracteres", key=key), file=sys.stderr)
                return EXIT_ERROR
            want[key] = v.strip()
    if args.logo:
        p = Path(args.logo).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full) if full.is_file() else _("general.logo: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["logo"] = args.logo
    if args.no_logo:
        want["logo"] = None
    if args.logo_dark:
        p = Path(args.logo_dark).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "logo_dark") if full.is_file() else _("general.logo_dark: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["logo_dark"] = args.logo_dark
    if args.no_logo_dark:
        want["logo_dark"] = None
    if args.favicon:
        p = Path(args.favicon).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "favicon") if full.is_file() else _("general.favicon: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["favicon"] = args.favicon
    if args.no_favicon:
        want["favicon"] = None
    if args.color:
        from .core.settings import brand_color_check
        c, why = brand_color_check(args.color)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["brand_color"] = c
    if args.no_color:
        want["brand_color"] = None
    if args.theme:
        want["color_theme"] = None if args.theme == "padrao" else args.theme
        want["brand_color"] = None

    if not want:
        lp = logo_path(settings)
        print(_("Provedor:   {organization}", organization=cur['organization'] or _('(não preenchido — general.organization)')))
        print(_("Setor:      {department}", department=cur['department']))
        print(_("Cabeçalho:  {header}", header=cur['header']))
        if lp is None:
            print(_("Logotipo:   (nenhum — general.logo)"))
        else:
            why = logo_check(lp) if lp.is_file() else _("{lp} não existe", lp=lp)
            print(_("Logotipo:   {lp}", lp=lp) + (_("  [AVISO] {why}", why=why) if why else ""))
        dp = logo_path(settings, "logo_dark")
        if dp is None:
            print(_("Logo escuro: (o mesmo logotipo — general.logo_dark)"))
        else:
            why = logo_check(dp, "logo_dark") if dp.is_file() else _("{dp} não existe", dp=dp)
            print(_("Logo escuro: {dp}", dp=dp) + (_("  [AVISO] {why}", why=why) if why else ""))
        fp = logo_path(settings, "favicon")
        if fp is None:
            print(_("Favicon:    (o logotipo — general.favicon)"))
        else:
            why = logo_check(fp, "favicon") if fp.is_file() else _("{fp} não existe", fp=fp)
            print(_("Favicon:    {fp}", fp=fp) + (_("  [AVISO] {why}", why=why) if why else ""))
        from .core.settings import brand_colors
        bc, bwhy = brand_colors(settings)
        print((_("Cor:        {color} (tema escuro: {color_dark})", color=bc['color'], color_dark=bc['color_dark']) if bc else
               _("Cor:        (padrão — general.brand_color)")) + (_("  [AVISO] {bwhy}", bwhy=bwhy) if bwhy else ""))
        from .core.settings import COLOR_THEMES, color_theme
        th, twhy = color_theme(settings)
        print(_("Tema:       {th} — {label} ({hint})", th=th, label=_(COLOR_THEMES[th]['label']), hint=_(COLOR_THEMES[th]['hint']))
              + (_("  [AVISO] {why}", why=twhy) if twhy else ""))
        print(_("Arquivo:    {source}", source=settings['_source']))
        return EXIT_OK
    if not settings_path.is_file():
        print(_("ERRO: {settings_path} não existe — copie o exemplo: cp config/settings.example.yaml {settings_path}", settings_path=settings_path), file=sys.stderr)
        return EXIT_ERROR

    mutate = identity_mutator(want)

    changes, _unused, _unused = edit_inventory(settings_path, mutate, dry_run=True)
    if not changes:
        print(_("Nada a alterar."))
        return EXIT_OK
    for k, old, new in changes:
        print(_("  ~ general.{k:<13} {vazio}  →  {removido}", k=k, vazio=old if old not in (None, '') else '(vazio)', removido=new if new is not None else '(removido)'))
    if args.dry_run:
        print(_("(--dry-run: nada gravado)"))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(settings_path, mutate, backup=not args.no_backup)
    load_settings(settings_path)          # valida o resultado
    print(_("Gravado:   {settings_path}", settings_path=settings_path))
    if backup:
        print(_("Backup:    {backup}", backup=backup))
    print(_("Cabeçalho: {header} — vale para os próximos relatórios e para o painel (logotipo até {logo_max_bytes} KB).", header=identity(load_settings(settings_path))['header'], logo_max_bytes=LOGO_MAX_BYTES // 1024))
    return EXIT_OK


def cmd_tag_rename(args) -> int:
    """tag-rename ANTIGA NOVA e tag-remove TAG (NOVA = None)."""
    import re

    from .core.inventory_import import rename_tag
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    old, new = (args.tag, None) if args.command == "tag-remove" else (args.old, args.new)
    if new is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}", new):
        print(_("ERRO: tag nova '{new}' inválida (letras, números, '-', '_', '.', ':')", new=new), file=sys.stderr)
        return EXIT_ERROR
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact), dry_run=True)
    if not changes:
        print(_("Nenhuma tag '{old}'{parecida} em {inventory_path} — nada alterado.", old=old, parecida='' if args.exact else ' (nem grafia parecida)', inventory_path=inventory_path))
        return EXIT_ERROR
    for c in changes:
        print(f"  ~ {c.where:<28} {', '.join(c.before)}  →  " + (", ".join(c.after) or _("(sem tags)")))
    total = _("{n} ponto(s) do inventário", n=len(changes))
    if args.dry_run:
        print(_("Prévia: {total} mudariam (nada foi gravado).", total=total))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(_("Atualizado: {inventory_path} — {total} ", inventory_path=inventory_path, total=total) + (_("com '{new}'.", new=new) if new else _("sem '{old}'.", old=old)))
    if backup:
        print(_("Backup:     {backup}", backup=backup))
    return EXIT_OK


def cmd_schedule(args) -> int:
    import shutil
    from datetime import datetime

    from .core.schedule import ScheduleError, crontab, load_schedule

    settings_path, inventory_path = _paths(args)
    sched_path = resolve_path(args.file, "NOC_TOOLKIT_SCHEDULE", "config/schedule.yaml")
    try:
        jobs = load_schedule(sched_path, REGISTRY)
    except ScheduleError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    if args.action == "list":
        devices = load_inventory(inventory_path)
        for j in jobs:
            n = len(filter_devices(devices, j.filters.get("device"), j.filters.get("site"), j.filters.get("role"),
                                   j.filters.get("tags"), j.filters.get("platform"), j.filters.get("credential")))
            print(_("{j:<22} {desativada}  {modules:<28} {filter_text} ({n} equipamento(s))", j=j.name, desativada=_('ativa ') if j.enabled else _('DESATIVADA'), modules=', '.join(j.modules), filter_text=j.filter_text, n=n))
            for expr in j.cron:
                print(_("{v:<22}   quando: {expr}", v='', expr=expr))
        print(_("\n{n} tarefa(s) — {sched_path}", n=len(jobs), sched_path=sched_path))
        return EXIT_OK
    globals_ = ["--settings", str(settings_path), "--inventory", str(inventory_path)]
    if args.action == "crontab":
        exe = shutil.which("noc-toolkit") or str(Path(sys.executable).with_name("noc-toolkit"))
        st = Path(str(load_settings(settings_path)["general"].get("state_dir", "state"))).expanduser()
        sys.stdout.write(crontab(jobs, Path.cwd(), exe, sched_path.resolve(), args.log,
                                 ["--settings", str(settings_path.resolve()),
                                  "--inventory", str(inventory_path.resolve())],
                                 lock_dir=(st if st.is_absolute() else Path.cwd() / st) / "locks"))
        return EXIT_OK
    # run
    by_name = {j.name.lower(): j for j in jobs}
    if args.all:
        selected = [j for j in jobs if j.enabled]
    else:
        missing = [n for n in args.jobs if n.lower() not in by_name]
        if not args.jobs or missing:
            print(_(_("ERRO: informe as tarefas (ou --all)")) + (_(_("; não existem: {missing}"), missing=', '.join(missing)) if missing else "")
                  + _(". Tarefas: {names}", names=', '.join(j.name for j in jobs)), file=sys.stderr)
            return EXIT_ERROR
        selected = [by_name[n.lower()] for n in args.jobs]
    worst = EXIT_OK
    from .core import schedlog
    try:
        settings = load_settings(settings_path)
    except ConfigError:
        settings = {}
    slog = None if args.dry_run else schedlog.for_settings(settings)
    out_dir = Path((settings.get("general") or {}).get("output_dir", "reports")).expanduser()
    from .core import jobslots
    lim = jobslots.limits(settings) if not args.dry_run else jobslots.Limits(0)
    state_dir = Path(str((settings.get("general") or {}).get("state_dir", "state"))).expanduser()
    for j in selected:
        started = datetime.now()
        rid = None
        if slog:
            try:
                rid = slog.start(j.name, list(j.modules), j.filter_text)
            except OSError as exc:
                log.warning("registro das agendas (state/schedule_runs.jsonl): %s", exc)

        def waiting(busy, _j=j):
            names = ", ".join(_("{job} (desde {since})", job=b.get('job', '?'), since=str(b.get('since', ''))[11:16]) for b in busy)
            print(_("\n... {j}: as {max_parallel} vaga(s) de execução simultânea estão ocupadas ({o}); aguardando até {queue_minutes:g} min na fila", j=_j.name, max_parallel=lim.max_parallel, o=names or _('outra execução'), queue_minutes=lim.queue_minutes), flush=True)
        try:
            with jobslots.slot(state_dir, lim, j.name, on_wait=waiting) as vaga:
                if vaga:
                    print(_("\n{j}: vaga {vaga} de {max_parallel} (general.schedule_max_parallel)", j=j.name, vaga=vaga, max_parallel=lim.max_parallel),
                          flush=True)
                worst = _run_job(j, globals_, args, out_dir, slog, rid, started, worst)
        except jobslots.NoSlot as exc:
            print(_("\n{j}: PULADA — {exc}. Ajuste general.schedule_max_parallel / schedule_queue_minutes ou os horários das agendas.", j=j.name, exc=exc), file=sys.stderr, flush=True)
            worst = max(worst, EXIT_ERROR)
            if slog and rid:
                with contextlib.suppress(OSError):
                    slog.skipped(rid, j.name, _("sem vaga: {exc}", exc=exc), started)
    print(_("\nAgendamento: {n} tarefa(s) concluída(s), pior código de saída {worst}", n=len(selected), worst=worst))
    return worst


def _run_job(j, globals_, args, out_dir, slog, rid, started, worst):
    """Roda os módulos de uma tarefa (já com a vaga ocupada) e grava o fim no log das agendas."""
    from datetime import datetime
    results = []
    for mod in j.modules:
        argv = globals_ + j.argv(mod) + (["--dry-run"] if args.dry_run else [])
        print(f"\n=== {j.name} · {mod} · {j.filter_text} — {i18n.fmt_dt(datetime.now(), 'datetime_s')}", flush=True)
        print("    noc-toolkit " + " ".join(argv), flush=True)
        t0 = datetime.now()
        rc = main(argv)
        worst = max(worst, rc)
        rep = ""
        with contextlib.suppress(OSError):
            cands = [p for p in out_dir.glob(f"{mod}_health_*.html")
                     if p.stat().st_mtime >= t0.timestamp() - 1]
            rep = max(cands, key=lambda p: p.stat().st_mtime).name if cands else ""
        results.append({"module": mod, "rc": rc, "report": rep,
                        "seconds": round((datetime.now() - t0).total_seconds(), 1)})
    if slog and rid:
        try:
            slog.end(rid, j.name, results, started)
        except OSError as exc:
            log.warning("registro das agendas (state/schedule_runs.jsonl): %s", exc)
    return worst


def cmd_list_devices(args) -> int:
    _unused, inventory_path = _paths(args)
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    rows = [(d.name, d.host if d.port == 22 else f"{d.host}:{d.port}", d.platform_label, d.site or "-",
             d.role or "-", ",".join(d.tags) or "-", d.credential) for d in devices]
    head = ("nome", "ip", "plataforma", "site", "funcao", "tags", "credencial")
    if args.format == "csv":
        import csv
        w = csv.writer(sys.stdout, delimiter=";", lineterminator="\n")
        from .core.utils import csv_row
        w.writerow(head)
        w.writerows(csv_row(r) for r in rows)
        return EXIT_OK
    if rows:
        width = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]
        width[5] = min(width[5], 60)
        # o CSV mantém os nomes do inventory-import; a tabela mostra os títulos no idioma
        shown = (_("nome"), "ip", _("plataforma"), "site", _("funcao"), "tags", _("credencial"))
        width = [max(w, len(t)) for w, t in zip(width, shown)]
        for r in [shown, *rows]:
            print("  ".join(str(v).ljust(width[i]) for i, v in enumerate(r)).rstrip())
    flt = _filter_text(args)
    print(_("\n{n} equipamento(s)", n=len(rows)) + (_(" com os filtros {flt}", flt=flt) if flt else "") + f" — {inventory_path}")
    return EXIT_OK if rows or not flt else EXIT_ERROR


# --------------------------------------------------------------------------- comandos
def cmd_list_modules() -> int:
    for name, m in REGISTRY.items():
        print(f"{name:<12} {m.title} — {_(m.description)}")
    return EXIT_OK


KNOWN_HOSTS_LIST_MAX = 30     # check-config lista até isso; o resto vira "e mais N"


def _check_known_hosts(devices, ssh: dict, filters: str = "") -> None:
    """Equipamentos do inventário sem host key conhecida: falhariam com "Host key desconhecida" na coleta."""
    from .core.sshinfo import host_lookup_key, missing_host_keys

    missing, used = missing_host_keys(devices, ssh)
    if not missing:
        print(_("[OK]  known_hosts: os {n} equipamentos do inventário têm host key conhecida", n=len(devices)))
        return
    files = ", ".join(str(f) for f in used) or _("nenhum arquivo encontrado")
    print(_("[AVISO] {n} de {n2} equipamentos sem host key no known_hosts ({files}) — a coleta neles falha com 'Host key desconhecida':", n=len(missing), n2=len(devices), files=files))
    for d in missing[:KNOWN_HOSTS_LIST_MAX]:
        via = (_("  (via jump host {jump_host}: aceita na coleta se o jump host já conhecer a chave)", jump_host=d.jump_host)
               if getattr(d, "jump_host", "") else "")
        print(f"        {d.name:<24} {host_lookup_key(d)}{via}")
    if len(missing) > KNOWN_HOSTS_LIST_MAX:
        print(_("        ... e mais {n}", n=len(missing) - KNOWN_HOSTS_LIST_MAX))
    print(_("        Adicione (confira as fingerprints): scripts/add_known_hosts.sh -i")
          + (f" {filters}" if filters else "") + _("   (gera a lista do inventário e adiciona)"))
    print(_("        (usa ssh-keyscan e, nos equipamentos que só aceitam SHA-1, o ssh com esses algoritmos)"))


def cmd_check_config(args) -> int:
    settings_path, inventory_path = _paths(args)
    ok = True
    settings = load_settings(settings_path)
    print(f"[OK]  settings: {settings['_source']}")
    from .core.settings import identity
    ident = identity(settings)
    print(_("[OK]  identificação: {header}", header=ident['header']) + ("" if ident["organization"] else
          _(" (sem general.organization: noc-toolkit identity -i)")))
    from .core.settings import logo_check, logo_path
    lp = logo_path(settings)
    if lp is not None:
        why = logo_check(lp) if lp.is_file() else _("general.logo: {lp} não existe", lp=lp)
        print(_("[AVISO] {why} — os relatórios saem sem logotipo", why=why) if why else _("[OK]  logotipo: {lp}", lp=lp))
    from .core.settings import brand_colors as _bc, color_theme as _ct
    _c, _cw = _bc(settings)
    _th, _thw = _ct(settings)
    if _thw:
        print(_("[AVISO] {thw} — usando o tema padrão", thw=_thw))
    elif _th != "padrao":
        print(_("[OK]  tema de cores: {th}", th=_th))
    if _cw:
        print(_("[AVISO] {w}", w=_cw) if _c else _("[AVISO] {cw} — usando a cor padrão", cw=_cw))
    elif _c:
        print(_("[OK]  cor da empresa: {color}", color=_c['color']))
    from .web.firewall import parse_policy, policy_text
    fpol, fwarns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in fwarns:
        print(_("[AVISO] {w}", w=w))
    if not fwarns:
        sb = fpol["server"]["method"]
        print(_("[OK]  firewall do painel: {fpol}", fpol=policy_text(fpol)) + ("" if sb == "none" else _("; servidor: {sb}", sb=sb)))
    fp = logo_path(settings, "favicon")
    if fp is not None:
        why = logo_check(fp, "favicon") if fp.is_file() else _("general.favicon: {fp} não existe", fp=fp)
        print(_("[AVISO] {why} — a aba usa o logotipo", why=why) if why else f"[OK]  favicon: {fp}")
    import paramiko
    if int(paramiko.__version__.split(".")[0]) >= 5:
        print(_("[AVISO] paramiko {paramiko}: sem os algoritmos SSH com SHA-1 que equipamentos antigos exigem (erro 'no acceptable kex algorithm') — rode 'pip install -e .' para voltar ao 4.x", paramiko=paramiko.__version__))
    else:
        print(_("[OK]  paramiko {paramiko} (aceita algoritmos SSH antigos com SHA-1)", paramiko=paramiko.__version__))
    devices = load_inventory(inventory_path)
    by_platform: dict[str, int] = {}
    for d in devices:
        by_platform[d.platform] = by_platform.get(d.platform, 0) + 1
    print(_("[OK]  inventário: {inventory_path} — {n} equipamentos ({by_platform})", inventory_path=inventory_path, n=len(devices), by_platform=', '.join(f'{k}: {v}' for k, v in sorted(by_platform.items()))))
    _check_tags(devices)
    per_profile = {p: sum(1 for d in devices if d.credential == p) for p in {d.credential for d in devices}}
    for profile in sorted(per_profile):
        cfg = settings["credentials"].get(profile)
        if cfg is None:
            import difflib
            near = difflib.get_close_matches(profile, list(settings["credentials"]), n=1, cutoff=0.6)
            print(_("[ERRO] perfil '{profile}' usado no inventário ({profile2} equipamento(s)) não existe em settings.yaml", profile=profile, profile2=per_profile[profile]) + (_(" — seria '{name}'?", name=near[0]) if near else ""))
            ok = False
            continue
        user_ok = bool(os.environ.get(cfg.get("username_env", "")) or cfg.get("username"))
        pass_ok = bool(os.environ.get(cfg.get("password_env", "")) or cfg.get("key_file"))
        status = "OK " if user_ok and pass_ok else _("AVISO")
        en = ""
        if cfg.get("enable_password_env"):
            en_ok = bool(os.environ.get(str(cfg["enable_password_env"])))
            en = (_(", senha de enable definida") if en_ok else
                  _(", senha de enable em branco ({enable_password_env} não definida)", enable_password_env=cfg['enable_password_env']))
            status = status if en_ok else _("AVISO")
        elif str(cfg.get("enable_password", "")).lower() == "login":
            en = _(", senha de enable = a do login")
        else:
            en = _(", senha de enable em branco")
        print(_("[{status}] perfil '{profile}' ({profile2} equipamento(s)): usuário {ausente}, senha/chave {usado}{en}", status=status, profile=profile, profile2=per_profile[profile], ausente=_('definido') if user_ok else _('ausente'), usado=_('definida') if pass_ok else _('ausente (keyring ou prompt será usado)'), en=en))
    for profile in sorted(set(settings["credentials"]) - set(per_profile)):
        print(_("[INFO] perfil '{profile}' definido em settings.yaml e não usado no inventário", profile=profile))
    from .core import jumphost as _jh
    _jprobs = _jh.problems(settings, devices)
    for pr in _jprobs:
        print(_("[ERRO] {pr}", pr=pr))
    ok = ok and not _jprobs
    for jn, js in sorted(_jh.specs(settings).items()):
        n = sum(1 for d in devices if d.jump_host == jn)
        print(_("[OK]  jump host '{jn}': {host}:{port}, perfil {credential}, {n} equipamento(s)", jn=jn, host=js.host, port=js.port, credential=js.credential, n=n)
              + (_(", caminho {path}", path=_jh.chain_text(jn, settings)) if js.via else "")
              + ("" if js.learn_host_keys else _(", sem aprender chaves pelo jump host")))
    sel = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
    flt = _filter_text(args)
    if flt:
        print(_("[OK]  filtros {flt}: {n} de {n2} equipamentos na verificação de host keys", flt=flt, n=len(sel), n2=len(devices)))
        if not sel:
            print(_("[AVISO] nenhum equipamento com esses filtros"))
    ssh = settings["ssh"]
    if ssh.get("strict_host_key_checking", True):
        kh = Path(ssh.get("known_hosts_file", "~/.ssh/known_hosts")).expanduser()
        print(_("[{aviso}] verificação de host key ativa — known_hosts: {kh}{existe}", aviso='OK ' if kh.exists() else _('AVISO'), kh=kh, existe='' if kh.exists() else _(' (não existe)')))
        if sel:
            # o script aceita -t e -c (os outros filtros ficam só aqui)
            script_flt = " ".join([f"-t {t}" for t in args.tag or []] + [f"-c {c}" for c in args.credential or []])
            _check_known_hosts(sel, ssh, script_flt)
    else:
        print(_("[AVISO] strict_host_key_checking desativado: vulnerável a MITM"))
    if getattr(args, "write_missing", None):
        from .core.sshinfo import missing_host_keys, write_missing_list

        missing, _unused = missing_host_keys(sel, ssh)
        path = write_missing_list(missing, Path(args.write_missing), inventory_path,
                                  filters=flt)
        print(_("[OK]  {n} equipamentos sem host key gravados em {path}", n=len(missing), path=path)
              + (_(" — rode scripts/add_known_hosts.sh") if missing else ""))
    return EXIT_OK if ok else EXIT_ERROR


def cmd_keyring_set(args) -> int:
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    cfg = settings["credentials"].get(args.profile)
    if cfg is None:
        raise ConfigError(_("Perfil '{profile}' não existe em settings.yaml", profile=args.profile))
    username = os.environ.get(cfg.get("username_env", ""), "") or cfg.get("username") or input(_("Usuário: ")).strip()
    p1 = getpass.getpass(_("Senha para {username} [{profile}]: ", username=username, profile=args.profile))
    p2 = getpass.getpass(_("Confirme a senha: "))
    if not p1 or p1 != p2:
        print(_("Senhas vazias ou diferentes."), file=sys.stderr)
        return EXIT_ERROR
    keyring_set(args.profile, username, p1)
    print(_("Senha gravada no keyring (serviço 'noc-toolkit', conta '{profile}:{username}').", profile=args.profile, username=username))
    return EXIT_OK


def cmd_run_module(args) -> int:
    module = args.module
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    general = settings["general"]
    workers = args.workers or int(general.get("workers", 10))
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    module.configure(args, settings)
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform,
                                 "credential": args.credential}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role,
                                 args.tag, args.platform, args.credential)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {}

    devices = _supported(module, devices, args.quiet)
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    if args.dry_run:
        print(_("{n} alvo(s) para '{title}':", n=len(devices), title=module.title))
        for d in devices:
            from .core import savedconfig
            cmds = "; ".join(module.commands_for(d, settings)
                             + ([savedconfig.COMMAND] if savedconfig.applies(d, settings) else []))
            addr = d.host if d.port == 22 else f"{d.host}:{d.port}"
            print(f"  {d.name:<24} {addr:<22} {d.platform_label:<14} cred={d.credential:<10} {cmds}")
        if type(module).followup_commands is not BaseModule.followup_commands:
            print(_("  (+ 2ª rodada durante a coleta: comandos por porta/PON descobertas nas saídas acima)"))
        return EXIT_OK

    if not args.demo:
        for profile in sorted({d.credential for d in devices}):
            credentials[profile] = resolve_credential(profile, settings)
            log.info("Credencial '%s' carregada via %s", profile, credentials[profile].source)

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    with claim_run(output_dir, run) as html_target:
        keep_history = not args.demo and not args.no_history
        history_path = Path(general.get("state_dir", "state")).expanduser() / "history.json"
        # do carregamento ao save(): outra coleta pode terminar ao mesmo tempo e gravar o mesmo history.json
        with filelock.locked(history_path) if keep_history else contextlib.nullcontext():
            store = HistoryStore(history_path, group=general.get("state_group"), archive_days=int(general.get("events_archive_days") or 0)) if keep_history else None
            state = (store.module_state(module.name) if store else
                     module.demo_state(run.started_at) if args.demo else None)
            module.post_run(run, settings, state)

            from .core import marks as _marks
            try:
                mk = _marks.store_for(settings).apply(run, html_target.name)
            except OSError as exc:
                log.warning("Tratativas não aplicadas (state/tratativas.json): %s", exc)
            else:
                if not args.quiet and any(mk.values()):
                    print(_("Tratativas: {ignored} ignorado(s), {severity} com criticidade alterada, {validated} resolvido(s) validado(s), {not_validated} não validado(s)", ignored=mk['ignored'], severity=mk['severity'], validated=mk['validated'], not_validated=mk['not_validated']),
                          file=sys.stderr)

            if store:
                n = store.apply(module, run)
                store.record_run(module, run, module.summarize(run))
                store.record_metrics(module, run)
                store.save()
                if n and not args.quiet:
                    print(_("Histórico: {n} mudança(s) desde a última verificação", n=n), file=sys.stderr)

        from .core import descsuggest, savedconfig
        desc_path = descsuggest.write(module, run, settings, html_target)
        html = render_html(module, run, settings, include_raw=args.include_raw,
                           extra={"desc_file": desc_path.name if desc_path else None})
        html_path = write_html(html, html_target)
    _precache_totals(html_path, settings)
    print(_("\nRelatório: {resolve}", resolve=html_path.resolve()))
    if desc_path:
        print(_("Comandos de descrição sugeridos: {resolve}", resolve=desc_path.resolve()))
    if module.name in savedconfig.REPORT_MODULES:
        unsaved = savedconfig.write_unsaved_report(run, settings, output_dir, source=html_path.name)
        if unsaved:
            print(_("Config não salva: {resolve}", resolve=unsaved.resolve()))
    if args.json:
        json_path = write_json(run, report_path(output_dir, run, "json"), include_raw=args.include_raw)
        print(_("JSON:      {resolve}", resolve=json_path.resolve()))
    pdf_failed = False
    if getattr(args, "pdf", False) or getattr(args, "pdf_only_problems", False) or getattr(args, "pdf_title", None):
        from .core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if getattr(args, "pdf_title", None) else None
            pdf = html_to_pdf(html, html_path.with_suffix(".pdf"), settings, title=title,
                              only_problems=bool(getattr(args, "pdf_only_problems", False)))
            print(_("PDF:       {resolve}", resolve=pdf.resolve()))
        except PdfError as exc:
            print(_("ERRO no PDF: {exc}", exc=exc), file=sys.stderr)
            pdf_failed = True

    print(_("Resumo: {summary}", summary=module.summary_line(module.summarize(run))))
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())

    sev = run.severity
    if pdf_failed and sev < Severity.WARNING:
        return EXIT_ERROR
    return EXIT_CRITICAL if sev == Severity.CRITICAL else EXIT_WARNING if sev == Severity.WARNING else EXIT_OK


def cmd_bgp_discover(args) -> int:
    from .core.settings import module_settings
    from .modules.bgp.discovery import discover, render_snippet, update_inventory

    module = REGISTRY["bgp"]
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    cfg = module_settings(settings, "bgp", module.default_settings)
    days = args.days if args.days is not None else int(cfg.get("discover_disable_after_days", 30))
    workers = args.workers or int(settings["general"].get("workers", 10))
    has_filter = any([args.device, args.site, args.role, args.tag, args.platform, args.credential])
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform,
                                 "credential": args.credential}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        if not has_filter and not args.all:
            print(_("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário."), file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    results = {}
    failed = []
    for r in run.results:
        if r.error:
            failed.append(f"{r.device.name}: {r.error}")
            continue
        found = discover(r.data.get("peers", []), days)
        results[r.device.name] = found
        en = sum(1 for d in found if d.status == "enabled")
        print(_("\n{device}: {n} peers ({en} enabled, {n2} disabled; disabled = sem conexão há mais de {days} dias)", device=r.device.name, n=len(found), en=en, n2=len(found) - en, days=days))
        for d in found:
            vrf = "" if d.vrf == "default" else f" vrf {d.vrf}"
            afi = ",".join(d.afis) or "AF?"
            print(_("  {status:<8} {address:<28} AS{remote_as:<8} {afi:<20}{vrf:<18} {reason}", status=d.status, address=d.address, remote_as=d.remote_as, afi=afi, vrf=vrf, reason=d.reason))

    for f in failed:
        print(_("\nFALHA {f} — equipamento não atualizado", f=f), file=sys.stderr)
    if not results:
        return EXIT_ERROR

    if args.demo:
        print(_("\n--- YAML gerado (demo, nada foi gravado) ---"))
        for name, found in results.items():
            print(render_snippet(name, found))
        return EXIT_OK

    reports, backup, _unused = update_inventory(inventory_path, results, backup=not args.no_backup,
                                          dry_run=args.dry_run)
    for rep in reports:
        print(_("\n[{device}] adicionados: {n} · atualizados: {n2} · mudança de status: {n3}", device=rep.device, n=len(rep.added), n2=len(rep.updated), n3=len(rep.status_changed)))
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(_("   = {line} (pin_status: mantido)", line=line))
        for line in rep.not_found:
            print(_("   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)", line=line))
    if args.dry_run:
        print(_("\n--dry-run: nenhuma alteração gravada."))
    else:
        print(_("\nInventário atualizado: {inventory_path}", inventory_path=inventory_path) + (_(" (backup: {backup})", backup=backup.name) if backup else ""))
    return EXIT_WARNING if failed else EXIT_OK


def cmd_ospf_mpls_discover(args) -> int:
    from .core.settings import module_settings
    from .core.yamledit import MergeReport, dump_snippet, edit_inventory
    from .modules.ospf_mpls.discovery import SECTIONS, apply_to_device, discover

    module = REGISTRY["ospf-mpls"]
    module.configure(args, {})
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    cfg = module_settings(settings, module.name, module.default_settings)
    days = args.days if args.days is not None else int(cfg.get("discover_disable_after_days", 30))
    workers = args.workers or int(settings["general"].get("workers", 10))
    has_filter = any([args.device, args.site, args.role, args.tag, args.platform, args.credential])

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        if not has_filter and not args.all:
            print(_("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário."), file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    run = run_module(module, devices, credentials, settings, factory, workers, {}, demo=args.demo, quiet=args.quiet)
    found_by_dev: dict[str, dict] = {}
    failed = []
    for r in run.results:
        if r.error:
            failed.append(f"{r.device.name}: {r.error}")
            continue
        found = discover(r.data, days)
        found_by_dev[r.device.name] = found
        print(f"\n{r.device.name} ({r.device.platform_label}):")
        for section, _unused, _unused, label in SECTIONS:
            items = found.get(section, [])
            if items:
                dis = sum(1 for e in items if e.get("status") == "disabled")
                print(_("  {label:<7} {n:>3} item(ns){v}", label=label.strip(), n=len(items), v=f' ({dis} disabled)' if dis else ''))
    for f in failed:
        print(_("\nFALHA {f} — equipamento não atualizado", f=f), file=sys.stderr)
    if not found_by_dev:
        return EXIT_ERROR

    if args.demo:
        from ruamel.yaml.comments import CommentedMap

        nodes = []
        for name, found in found_by_dev.items():
            node = CommentedMap(name=name)
            apply_to_device(node, found, MergeReport(name))
            nodes.append(node)
        print(_("\n--- YAML gerado (demo, nada foi gravado) ---"))
        print(dump_snippet(nodes))
        return EXIT_OK

    def mutate(data):
        devs = {str(d.get("name")): d for d in data.get("devices") or []}
        reports = []
        for name, found in found_by_dev.items():
            if name not in devs:
                raise KeyError(_("Equipamento '{v}' não existe em {inventory_path}", v=name, inventory_path=inventory_path))
            rep = MergeReport(name)
            apply_to_device(devs[name], found, rep)
            reports.append(rep)
        return reports

    reports, backup, _unused = edit_inventory(inventory_path, mutate, backup=not args.no_backup, dry_run=args.dry_run)
    for rep in reports:
        print(_("\n[{device}] adicionados: {n} · atualizados: {n2} · mudança de status: {n3}", device=rep.device, n=len(rep.added), n2=len(rep.updated), n3=len(rep.status_changed)))
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(_("   = {line} (pin_status: mantido)", line=line))
        for line in rep.not_found:
            print(_("   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)", line=line))
    if args.dry_run:
        print(_("\n--dry-run: nenhuma alteração gravada."))
    else:
        print(_("\nInventário atualizado: {inventory_path}", inventory_path=inventory_path) + (_(" (backup: {backup})", backup=backup.name) if backup else ""))
    return EXIT_WARNING if failed else EXIT_OK


def cmd_executive_report(args) -> int:
    import dataclasses
    import json
    from datetime import date, datetime, timedelta

    from .core.executive import build, demo_events, load_events, render

    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    general = settings["general"]
    events_path = Path(general.get("state_dir", "state")).expanduser() / "events.jsonl"
    try:
        until = date.fromisoformat(args.until) if args.until else date.today()
        since = date.fromisoformat(args.since) if args.since else until - timedelta(days=max(1, args.days) - 1)
    except ValueError:
        print(_("Datas devem estar no formato AAAA-MM-DD."), file=sys.stderr)
        return EXIT_ERROR
    if since > until:
        print(_("--since posterior a --until."), file=sys.stderr)
        return EXIT_ERROR
    # período pedido e o anterior, de mesmo tamanho, para comparar (um dia de folga: coletas simultâneas gravam fora de ordem)
    need = since - timedelta(days=(until - since).days + 2)
    events = demo_events(until) if args.demo else load_events(events_path, need)
    from .core.settings import module_settings
    scfg = module_settings(settings, "system", REGISTRY["system"].default_settings)
    peak_limit = scfg.get("cpu_peak_threshold")
    peak_limit = float(scfg["cpu_critical"] if peak_limit in (None, "") else peak_limit)
    ex = build(events, since, until, args.module, cpu_peak_limit=peak_limit)
    html = render(ex, settings, events_path, bool(events), args.demo)
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    from .core.report import claim

    def target(when: datetime) -> Path:
        return output_dir / f"executivo_quedas_{since:%Y%m%d}-{until:%Y%m%d}_{when:%Y%m%d_%H%M%S}{'_DEMO' if args.demo else ''}.html"
    with claim(target, datetime.now()) as when:
        html_path = write_html(html, target(when))
    name = html_path.stem
    print(_("Relatório: {resolve}", resolve=html_path.resolve()))
    if args.json:
        from .core.report import _secure_write
        payload = dataclasses.asdict(ex)
        _secure_write(output_dir / f"{name}.json", json.dumps(payload, default=str, ensure_ascii=False, indent=2))
        print(_("JSON:      {resolve}", resolve=(output_dir / f'{name}.json').resolve()))
    if args.pdf or args.pdf_title:
        from .core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if args.pdf_title else None
            pdf = html_to_pdf(html, output_dir / f"{name}.pdf", settings, title=title)
            print(_("PDF:       {resolve}", resolve=pdf.resolve()))
        except PdfError as exc:
            print(_("ERRO no PDF: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
    prev = "" if ex.previous_total is None else _(" (período anterior: {previous_total})", previous_total=ex.previous_total)
    print(_("Resumo: {total_quedas} quedas{prev} · {objetos_afetados} objetos · {equipamentos_afetados} equipamentos · {n} reincidentes · {execucoes} verificações", total_quedas=ex.total_quedas, prev=prev, objetos_afetados=ex.objetos_afetados, equipamentos_afetados=ex.equipamentos_afetados, n=len(ex.recurrent), execucoes=ex.execucoes))
    if not events:
        print(_("Aviso: nenhum evento em {events_path}. Rode as verificações (sem --no-history) para alimentar o relatório, ou use --demo.", events_path=events_path), file=sys.stderr)
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())
    return EXIT_OK


def _precache_totals(html_path: Path, settings: dict[str, Any]) -> None:
    """Lê o relatório recém-gerado para o cache dos Totais do servidor (o painel não precisa ler depois)."""
    try:
        from .web import totals as _tot
        sd = Path(str(settings["general"].get("state_dir", "state"))).expanduser()
        _tot.configure(sd / "cache" / "relatorios")
        _tot.parse_report(html_path, html_path.stat().st_mtime)
        group = settings["general"].get("state_group") or ""
        if group:                                   # painel com outro usuário: lê pelo grupo
            import grp
            import shutil
            cache = _tot._disk_path(html_path)
            if cache is not None and cache.exists():
                shutil.chown(cache, group=grp.getgrnam(group).gr_name)
                cache.chmod(0o640)
    except Exception:  # noqa: BLE001 — cache é opcional: o painel lê o HTML se faltar
        pass


def cmd_reports_archive(args) -> int:
    from .core.archive import archive
    from .core.cleanup import size_label

    settings_path, _unused = _paths(args)
    general = load_settings(settings_path)["general"]
    days = args.days if args.days is not None else int(general.get("archive_after_days") or 90)
    if days < 1:
        print(_("ERRO: --days deve ser ≥ 1"), file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    res = archive(folder, days, dry_run=args.dry_run)
    for month, m in sorted(res.months.items()):
        if args.dry_run:
            print(_("  {month}: {files} arquivo(s) seriam arquivado(s), {reports} relatório(s) no resumo, {bytes}", month=month, files=m['files'], reports=m['reports'], bytes=size_label(m['bytes'])))
        else:
            print(_("  {month}: {files} arquivo(s) arquivado(s), {reports} relatório(s) no resumo, {bytes}", month=month, files=m['files'], reports=m['reports'], bytes=size_label(m['bytes'])))
    verb = _("seriam arquivados") if args.dry_run else _("arquivados")
    print(_("{folder}: {files} arquivo(s) {verb} em {n} mês(es) — relatórios com mais de {days} dia(s) → {arquivo}", folder=folder, files=res.files, verb=verb, n=len(res.months), days=days, arquivo=folder / 'arquivo'))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK


def cmd_cleanup(args) -> int:
    from .core.cleanup import cleanup, size_label

    settings_path, _unused = _paths(args)
    general = load_settings(settings_path)["general"]
    keep = args.keep_days if args.keep_days is not None else int(general.get("keep_days") or 90)
    demo = args.demo_days if args.demo_days is not None else general.get("keep_demo_days")
    if keep < 1 or (demo is not None and int(demo) < 0):
        print(_("ERRO: --keep-days deve ser ≥ 1 e --demo-days ≥ 0"), file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    arch_days = int(general.get("archive_after_days") or 0)
    if arch_days and not args.no_archive:
        # antes de apagar: o que já passou do prazo do arquivo vai para o arquivo mensal (Totais mantêm o histórico)
        from .core.archive import archive
        ar = archive(folder, min(arch_days, keep), dry_run=args.dry_run)
        if ar.files:
            if args.dry_run:
                print(_("{folder}: {files} arquivo(s) seriam arquivado(s) em {arquivo} antes da limpeza ({n} mês(es))", folder=folder, files=ar.files, arquivo=folder / 'arquivo', n=len(ar.months)))
            else:
                print(_("{folder}: {files} arquivo(s) arquivado(s) em {arquivo} antes da limpeza ({n} mês(es))", folder=folder, files=ar.files, arquivo=folder / 'arquivo', n=len(ar.months)))
        for e in ar.errors:
            print(_("  ERRO no arquivo mensal: {e}", e=e), file=sys.stderr)
    res = cleanup(folder, keep, None if demo is None else int(demo), dry_run=args.dry_run)
    verb = _("seriam apagados") if args.dry_run else _("apagados")
    for p in [] if args.quiet else res.removed:
        print("  " + (_("(simulação) ") if args.dry_run else "") + p.name)
    print(_("{folder}: {n} arquivo(s) {verb} ({freed}), {kept} mantido(s) — últimos {keep} dia(s){s}", folder=folder, n=len(res.removed), verb=verb, freed=size_label(res.freed), kept=res.kept, keep=keep, s='' if demo is None else _(', demonstrações {demo} dia(s)', demo=demo)))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK


def cmd_inventory_import(args) -> int:
    from .core.inventory_import import apply_entries, ensure_inventory, parse_txt
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    src = Path(args.file).expanduser()
    if not src.is_file():
        print(_("ERRO: arquivo não encontrado: {src}", src=src), file=sys.stderr)
        return EXIT_ERROR
    if not 1 <= args.default_port <= 65535:
        print(_("ERRO: --default-port deve estar entre 1 e 65535"), file=sys.stderr)
        return EXIT_ERROR
    delim = {"auto": None, "tab": "\t", "space": " "}.get(args.delimiter, args.delimiter)
    from .core.inventory_import import COLUMN_LABELS, ImportFileError, read_source
    cols = None
    if args.columns:
        by_label = {v: k for k, v in COLUMN_LABELS.items() if k}
        by_label.update({k: k for k in COLUMN_LABELS if k})
        by_label.update({"-": "", "ignorar": "", "": ""})
        try:
            cols = [by_label[c.strip().lower()] for c in args.columns.split(",")]
        except KeyError as exc:
            print(_("ERRO: --columns: coluna desconhecida {exc} — use {k} ou '-'", exc=exc, k=', '.join(v for k, v in COLUMN_LABELS.items() if k)), file=sys.stderr)
            return EXIT_ERROR
    try:
        text, encoding = read_source(src)
        if encoding != "UTF-8":
            print(_("{src}: lido como {encoding}", src=src, encoding=encoding) + (_(" (não é UTF-8)") if "xlsx" not in encoding else ""))
        _st = load_settings(_paths(args)[0])
        jumps = sorted((_st.get("jump_hosts") or {}).keys())
        from .core.jumphost import chain_errors
        res = parse_txt(text, args.default_port, delim, normalize_tags=not args.no_normalize_tags, columns=cols,
                        jump_hosts=jumps, default_jump=args.jump_host or "", jump_problems=chain_errors(_st))
    except ImportFileError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    shown = {";": _("ponto e vírgula"), ",": _("vírgula"), "|": _("barra vertical"), "\t": _("tabulação"), " ": _("espaços")}
    print(_("{src}: {n} equipamento(s) válido(s) · separador: {delimiter}{v}", src=src, n=len(res.entries), delimiter=shown.get(res.delimiter, res.delimiter), v=_(' · com cabeçalho') if res.header else ''))
    for w in res.warnings:
        print(_("  aviso: {w}", w=w))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    if res.errors and not args.skip_invalid:
        print(_("{n} linha(s) com erro: nada foi gravado (corrija ou use --skip-invalid).", n=len(res.errors)), file=sys.stderr)
        return EXIT_ERROR
    if not res.entries:
        print(_("Nenhum equipamento para importar."), file=sys.stderr)
        return EXIT_ERROR
    from .core.inventory_import import inventory_tags, new_tags
    try:
        import yaml as _yaml
        existing = inventory_tags(_yaml.safe_load(inventory_path.read_text(encoding="utf-8")) or {}) \
            if inventory_path.exists() else set()
    except (OSError, _yaml.YAMLError):
        existing = set()
    if args.map_tag:
        from .core.inventory_import import apply_tag_map, parse_tag_map
        try:
            tmap = parse_tag_map(args.map_tag)
        except ImportFileError as exc:
            print(_("ERRO: --map-tag: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        missing = [b for b in tmap.values() if b not in existing]
        if missing:
            print(_("ERRO: --map-tag: a tag de destino não existe no inventário: {missing}", missing=', '.join(missing)), file=sys.stderr)
            return EXIT_ERROR
        used = apply_tag_map(res.entries, tmap)
        for a, b in tmap.items():
            print(_("  tag trocada: {a} → {b} em {a2} equipamento(s) (só nesta importação)", a=a, b=b, a2=used.get(a, 0)))
    nt = new_tags(res.entries, existing)
    if nt:
        print(_("Tags novas (serão criadas): ") + ", ".join(
            f"{t['tag']} ({t['count']})" + (_(" ≈ já existe {similar}", similar=t['similar']) if t["similar"] else "") for t in nt))
        sims = [t for t in nt if t["similar"]]
        if sims:
            print(_("  Parecidas com tags existentes? Para usar a existente: ")
                  + " ".join(f"--map-tag {t['tag']}={t['similar']}" for t in sims))

    created = False
    if not inventory_path.exists():
        if args.dry_run:
            from io import StringIO

            from .core.inventory_import import NEW_INVENTORY
            from .core.yamledit import yaml_rt
            y = yaml_rt()
            data = y.load(NEW_INVENTORY)
            rep = apply_entries(data, res.entries, args.only_new, args.replace_tags)
            buf = StringIO()
            y.dump(data, buf)
            text_out = buf.getvalue()
            backup = None
        else:
            created = ensure_inventory(inventory_path)
    if inventory_path.exists():
        rep, backup, text_out = edit_inventory(inventory_path, lambda d: apply_entries(d, res.entries, args.only_new, args.replace_tags),
                                               backup=not args.no_backup and not created, dry_run=args.dry_run)
    for name in rep.added:
        e = next(x for x in res.entries if x.name == name)
        addr = f"{e.host}:{e.port}"
        print(_("  + {v:<24} {addr:<22} {platform:<18} grupo={v2} site={v3}", v=name, addr=addr, platform=e.platform, v2=e.group or '—', v3=e.site or '—')
              + (f" tags={','.join(e.tags)}" if e.tags else "") + (f" credencial={e.credential}" if e.credential else "")
              + (f" jump_host={e.jump_host}" if e.jump_host else ""))
    for name, changes in rep.updated:
        print(f"  ~ {name:<24} " + "; ".join(changes))
    if rep.unchanged:
        print(_("  = {n} sem alteração", n=len(rep.unchanged)))
    if rep.skipped:
        print(_("  · {n} já cadastrado(s), mantido(s) (--only-new): {skipped}", n=len(rep.skipped), skipped=', '.join(rep.skipped)))
    if rep.not_found:
        print(_("  ! {n} não cadastrado(s) — linha só com o nome serve para marcar quem já existe; inclua ip e plataforma para cadastrar: {not_found}", n=len(rep.not_found), not_found=', '.join(rep.not_found)), file=sys.stderr)
    for g in rep.groups_created:
        print(_("  grupo novo '{g}' criado em groups (role: {g}, tags: [{g}]) — ajuste se necessário", g=g))
    summary = (_("{n} adicionado(s), {n2} atualizado(s), {n3} sem alteração", n=len(rep.added), n2=len(rep.updated), n3=len(rep.unchanged))
               + (_(", {n} não cadastrado(s)", n=len(rep.not_found)) if rep.not_found else "")
               + (_(", {n} linha(s) ignorada(s) por erro", n=len(res.errors)) if res.errors else ""))
    if args.dry_run:
        print(_("\n--- devices.yaml (prévia, nada foi gravado) ---"))
        print(text_out)
        print(_("Prévia: {summary}", summary=summary))
        return EXIT_OK
    load_inventory(inventory_path)   # valida o resultado com o mesmo carregador usado nas verificações
    print(_("Criado: {path} — {summary}", path=inventory_path, summary=summary) if created
          else _("Atualizado: {path} — {summary}", path=inventory_path, summary=summary))
    if backup:
        print(_("Backup:     {backup}", backup=backup))
    names = [*rep.added, *[n for n, _unused in rep.updated]]
    if names and not args.no_hostkeys:
        _auto_hostkeys(args, names, _("importação"))
    return EXIT_OK


def _auto_hostkeys(args, names: list[str] | None, reason: str) -> None:
    """Depois de importar/restaurar: grava as host keys que faltam e alerta as trocadas (ssh.auto_hostkeys)."""
    import argparse as _ap
    settings_path, _unused = _paths(args)
    if not load_settings(settings_path)["ssh"].get("auto_hostkeys", True):
        return
    print(_("\nHost keys SSH ({reason}) — desligue com ssh.auto_hostkeys: false ou --no-hostkeys:", reason=reason))
    ns = _ap.Namespace(**{**vars(args), "action": "scan", "device": names, "site": None, "role": None, "tag": None,
                          "platform": None, "credential": None, "no_add": False, "workers": 10, "timeout": 8,
                          "fingerprint": None})
    try:
        cmd_hostkeys(ns)
    except Exception as exc:  # noqa: BLE001 — a importação/restauração já foi feita; só avisa
        print(_("AVISO: verificação de host keys não concluída: {exc} — rode 'noc-toolkit hostkeys scan'", exc=exc),
              file=sys.stderr)


def _early_language(argv: list[str]) -> None:
    """Idioma das mensagens e da ajuda antes de montar o parser: --lang, senão general.language do settings.yaml
    (o de --settings, de $NOC_TOOLKIT_SETTINGS ou o padrão). Qualquer erro aqui fica para a validação normal."""
    lang = ""
    settings_arg = None
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv):
            lang = argv[i + 1]
        elif a.startswith("--lang="):
            lang = a.split("=", 1)[1]
        elif a == "--settings" and i + 1 < len(argv):
            settings_arg = argv[i + 1]
        elif a.startswith("--settings="):
            settings_arg = a.split("=", 1)[1]
    if not lang:
        try:
            path = resolve_path(settings_arg, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
            if path.is_file():
                from .core.utils import yaml_load
                data = yaml_load(path.read_text(encoding="utf-8")) or {}
                lang = str((data.get("general") or {}).get("language") or "") if isinstance(data, dict) else ""
        except Exception:  # noqa: BLE001 — settings inválido: o comando mostra o erro depois
            lang = ""
    if lang:
        i18n.set_default(lang)


def main(argv: list[str] | None = None) -> int:
    _early_language(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    # Python < 3.12: "schedule run --file X TAREFA" não junta a TAREFA depois da opção aos posicionais (o cron e o
    # painel usam essa ordem) — junta aqui; qualquer outra sobra continua sendo erro, como no parse_args.
    if extra and args.command == "schedule" and not any(x.startswith("-") for x in extra):
        args.jobs = list(args.jobs or []) + extra
    elif extra and args.command == "backup" and getattr(args, "action", None) == "re-encrypt" \
            and not any(x.startswith("-") for x in extra):
        args.files = list(args.files or []) + extra            # "backup re-encrypt --force ARQUIVO" no 3.10/3.11
    elif extra:
        parser.error("unrecognized arguments: " + " ".join(extra))
    if args.command not in ("web", "web-user", "web-firewall", "backup", "restore", "hostkeys"):   # não precisam das senhas
        _load_env(Path.cwd())
    if args.lang and not i18n.normalize(args.lang):
        parser.error(_("--lang: idioma desconhecido '{lang_}' (disponíveis: {available})", lang_=args.lang, available=', '.join(i18n.available())))
    try:
        settings_path, _unused = _paths(args)
        pre = load_settings(settings_path) if args.command not in ("list-modules",) else None
        if pre:
            i18n.configure(pre)
        if args.lang:
            i18n.set_default(args.lang)
        if pre:
            setup_logging(Path(pre["general"]["log_dir"]).expanduser(), pre["general"]["log_level"],
                          args.verbose)
            from .core import audit as _audit
            _audit.configure(pre)
        if args.command == "list-modules":
            return cmd_list_modules()
        if args.command == "check-config":
            return cmd_check_config(args)
        if args.command == "list-devices":
            return cmd_list_devices(args)
        if args.command == "schedule":
            return cmd_schedule(args)
        if args.command == "tag-fix":
            return cmd_tag_fix(args)
        if args.command == "identity":
            return cmd_identity(args)
        if args.command == "web":
            return cmd_web(args)
        if args.command in ("backup", "restore"):
            return cmd_backup(args)
        if args.command == "hostkeys":
            return cmd_hostkeys(args)
        if args.command == "ssh-sha1":
            return cmd_ssh_sha1(args)
        if args.command == "web-user":
            return cmd_web_user(args)
        if args.command == "web-firewall":
            return cmd_web_firewall(args)
        if args.command in ("tag-rename", "tag-remove"):
            return cmd_tag_rename(args)
        if args.command == "keyring-set":
            return cmd_keyring_set(args)
        if args.command == "bgp-discover":
            return cmd_bgp_discover(args)
        if args.command == "ospf-mpls-discover":
            return cmd_ospf_mpls_discover(args)
        if args.command == "executive-report":
            return cmd_executive_report(args)
        if args.command == "cleanup":
            return cmd_cleanup(args)
        if args.command == "reports-archive":
            return cmd_reports_archive(args)
        if args.command == "inventory-import":
            return cmd_inventory_import(args)
        return cmd_run_module(args)
    except ConfigError as exc:
        print(_("ERRO de configuração: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    except KeyError as exc:
        print(_("ERRO: {args}", args=exc.args[0]), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(_("\nInterrompido pelo usuário."), file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:  # saída encadeada com head/less e fechada antes do fim
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
