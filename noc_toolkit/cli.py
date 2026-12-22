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

from . import __version__
from .core import i18n
from .core.connection import SSHSession
from .core.i18n import gettext as _
from .core.credentials import Credential, check_env_file_permissions, keyring_set, resolve_credential
from .core.history import HistoryStore
from .core.inventory import PLATFORMS, SERIES_ALIASES, filter_devices, load_inventory
from .core.logging_setup import setup_logging
from .core.models import Severity
from .core.report import render_html, report_path, write_html, write_json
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
            assert_read_only(split_partition(command)[1])        # "[partition P] show ..." (A10)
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
            print(f"AVISO: {warn}", file=sys.stderr)
        from dotenv import load_dotenv
        try:
            load_dotenv(env_file, override=False)
        except OSError as exc:      # ex.: painel web (www-data) gerando o executivo, que não usa as senhas
            print(f"AVISO: não consegui ler {env_file} ({exc.strerror}); seguindo sem ele", file=sys.stderr)


def _paths(args) -> tuple[Path, Path]:
    settings = resolve_path(args.settings, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
    inventory = resolve_path(args.inventory, "NOC_TOOLKIT_INVENTORY", "inventory/devices.yaml")
    return settings, inventory


def _add_filters(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("seleção de equipamentos (filtros podem ser repetidos)")
    g.add_argument("-d", "--device", action="append", help="nome do equipamento")
    g.add_argument("-s", "--site", action="append", help="site/POP")
    g.add_argument("-r", "--role", action="append", help="função (core, borda, pe...)")
    g.add_argument("-t", "--tag", action="append",
                   help="tag/marcação do equipamento (ex.: senha-legada, regiao-sul); a coluna tags do inventory-import")
    g.add_argument("-c", "--credential", action="append", metavar="PERFIL",
                   help="perfil de credencial (os equipamentos que usam aquela senha)")
    g.add_argument("-p", "--platform", action="append", choices=list(PLATFORMS) + list(SERIES_ALIASES),
                   help="plataforma ou plataforma+série (ex.: huawei_s, juniper_qfx)")


def _global_options(in_subcommand: bool) -> argparse.ArgumentParser:
    """Opções aceitas antes OU depois do comando.

    Nos subcomandos o padrão é SUPPRESS: se a opção não for informada ali, o valor dado
    antes do comando (ou o padrão do parser principal) é preservado.
    """
    p = argparse.ArgumentParser(add_help=False)
    g = p.add_argument_group("opções globais (antes ou depois do comando)")
    unset = argparse.SUPPRESS
    g.add_argument("--settings", default=unset if in_subcommand else None,
                   help="settings.yaml (padrão: config/settings.yaml)")
    g.add_argument("--inventory", default=unset if in_subcommand else None,
                   help="inventário (padrão: inventory/devices.yaml)")
    g.add_argument("-v", "--verbose", action="store_true", default=unset if in_subcommand else False,
                   help="logs detalhados no console")
    g.add_argument("--lang", metavar="IDIOMA", default=unset if in_subcommand else None,
                   help="idioma dos relatórios e mensagens desta execução (pt_BR, en); padrão: general.language")
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="noc-toolkit", description="NOC Automation Toolkit",
                                     parents=[_global_options(False)])
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    common = [_global_options(True)]

    for name, module in REGISTRY.items():
        p = sub.add_parser(name, help=module.description, description=f"{module.title}: {module.description}",
                           parents=common)
        _add_filters(p)
        p.add_argument("-w", "--workers", type=int, help="conexões simultâneas")
        p.add_argument("-o", "--output-dir", help="diretório dos relatórios")
        p.add_argument("--json", action="store_true", help="também exporta JSON (base p/ histórico)")
        p.add_argument("--include-raw", action="store_true", help="inclui saídas brutas no relatório")
        p.add_argument("--pdf", action="store_true",
                       help="também gera o PDF (A4 paisagem, tema claro) pelo Chromium/Chrome headless")
        p.add_argument("--pdf-only-problems", action="store_true",
                       help="PDF só com os equipamentos em ALERTA/CRÍTICO no detalhe (implica --pdf)")
        p.add_argument("--pdf-title", metavar="TEXTO",
                       help="título no topo do PDF, ex.: \"Chamado 12345 - Operadora X\" (até 50 caracteres; implica --pdf)")
        p.add_argument("--open", action="store_true", help="abre o relatório no navegador")
        p.add_argument("--dry-run", action="store_true", help="lista os alvos sem conectar")
        p.add_argument("--demo", action="store_true", help="gera relatório com dados de exemplo (sem SSH)")
        p.add_argument("-q", "--quiet", action="store_true", help="sem progresso no terminal")
        p.add_argument("--no-history", action="store_true",
                       help="não compara nem grava o histórico entre execuções")
        module.add_arguments(p)
        p.set_defaults(module=module)

    dp = sub.add_parser("bgp-discover", help="descobre peers BGP e grava em expected_peers do inventário",
                        description="Coleta peers IPv4/IPv6/VPNv4/VPNv6 e atualiza bgp.expected_peers no "
                                    "devices.yaml (enabled/disabled conforme tempo sem conexão).",
                        parents=common)
    _add_filters(dp)
    dp.add_argument("--all", action="store_true", help="permite rodar em todo o inventário sem filtros")
    dp.add_argument("--days", type=int, help="dias sem conexão para marcar disabled (padrão 30)")
    dp.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    dp.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")
    dp.add_argument("--demo", action="store_true", help="usa dados de exemplo e só exibe o YAML gerado")
    dp.add_argument("-w", "--workers", type=int, help="conexões simultâneas")
    dp.add_argument("-q", "--quiet", action="store_true", help="sem progresso no terminal")

    op = sub.add_parser("ospf-mpls-discover", parents=common,
                        help="descobre IGP, LDP, TE, SR, SR-TE, L2VPN e EVPN e grava as listas esperadas",
                        description="Coleta o estado atual (módulo ospf-mpls) e grava ospf/ospfv3/isis.expected_neighbors, "
                                    "ldp.expected_peers, te.expected_lsps, sr.expected_prefixes, srte.expected_policies, "
                                    "l2vpn.expected_services e evpn.expected_instances no devices.yaml.")
    _add_filters(op)
    op.add_argument("--all", action="store_true", help="permite rodar em todo o inventário sem filtros")
    op.add_argument("-F", "--feature", action="append", choices=REGISTRY["ospf-mpls"].FEATURES_LIST,
                    help="descobre só estas features (repetível)")
    op.add_argument("--days", type=int, help="dias fora do ar para marcar disabled (padrão 30)")
    op.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    op.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")
    op.add_argument("--demo", action="store_true", help="usa dados de exemplo e só exibe o YAML gerado")
    op.add_argument("-w", "--workers", type=int, help="conexões simultâneas")
    op.add_argument("-q", "--quiet", action="store_true", help="sem progresso no terminal")

    ex = sub.add_parser("executive-report", parents=common,
                        help="relatório executivo de quedas (a partir do histórico das verificações)",
                        description="Consolida os eventos gravados pelo histórico (state/events.jsonl) em um relatório "
                                    "executivo: quedas por dia, por tipo de objeto e por equipamento, reincidentes e "
                                    "comparação com o período anterior.")
    ex.add_argument("--days", type=int, default=7, help="período em dias até hoje (padrão 7)")
    ex.add_argument("--since", help="início do período (AAAA-MM-DD); substitui --days")
    ex.add_argument("--until", help="fim do período (AAAA-MM-DD; padrão: hoje)")
    ex.add_argument("-m", "--module", action="append", choices=list(REGISTRY), help="só eventos destes módulos")
    ex.add_argument("-o", "--output-dir", help="diretório do relatório")
    ex.add_argument("--json", action="store_true", help="também exporta os dados agregados em JSON")
    ex.add_argument("--pdf", action="store_true",
                    help="também gera o PDF (tema claro, A4 paisagem) pelo Chromium/Chrome headless")
    ex.add_argument("--pdf-title", metavar="TEXTO", help="título no topo do PDF (até 50 caracteres; implica --pdf)")
    ex.add_argument("--open", action="store_true", help="abre o relatório no navegador")
    ex.add_argument("--demo", action="store_true", help="usa eventos fictícios de exemplo")

    cl = sub.add_parser("cleanup", parents=common,
                        help="apaga relatórios (HTML, PDF, JSON) antigos da pasta de relatórios",
                        description="Apaga da pasta de relatórios os arquivos gerados pelo toolkit (HTML, PDF e JSON) "
                                    "com mais de N dias. Outros arquivos da pasta não são tocados.")
    cl.add_argument("--keep-days", type=int, help="mantém os últimos N dias (padrão: general.keep_days ou 90)")
    cl.add_argument("--demo-days", type=int, help="prazo para relatórios de demonstração (padrão: igual a --keep-days)")
    cl.add_argument("-o", "--output-dir", help="pasta dos relatórios (padrão: general.output_dir)")
    cl.add_argument("--dry-run", action="store_true", help="só lista o que seria apagado")
    cl.add_argument("--no-archive", action="store_true",
                    help="apaga sem passar pelo arquivo mensal (general.archive_after_days)")
    cl.add_argument("-q", "--quiet", action="store_true", help="só o resumo (sem a lista de arquivos)")

    ra = sub.add_parser("reports-archive", parents=common,
                        help="arquiva relatórios antigos em um .tar.gz + resumo por mês (reports/arquivo)",
                        description="Move os relatórios (HTML, PDF, JSON, sugestões) com mais de N dias para "
                                    "reports/arquivo/AAAA-MM.tar.gz e grava AAAA-MM.resumo.json com as ocorrências "
                                    "de cada relatório — os Totais do servidor continuam contando esse histórico. "
                                    "O painel faz isso sozinho uma vez por dia (general.archive_after_days).")
    ra.add_argument("--days", type=int, help="arquiva os com mais de N dias (padrão: general.archive_after_days ou 90)")
    ra.add_argument("-o", "--output-dir", help="pasta dos relatórios (padrão: general.output_dir)")
    ra.add_argument("--dry-run", action="store_true", help="só mostra o que seria arquivado")

    ii = sub.add_parser("inventory-import", parents=common,
                        help="gera/atualiza o devices.yaml a partir de um TXT "
                             "(nome, ip, plataforma, grupo, site, porta, tags, credencial, jump_host)",
                        description="Lê um arquivo TXT com uma linha por equipamento (nome ip plataforma grupo site "
                                    "porta tags credencial) e cria ou atualiza o inventário. A porta SSH é gravada "
                                    "em cada equipamento e usada na conexão. As tags marcam equipamentos para "
                                    "rodar só neles (-t TAG); nos já cadastrados elas são somadas às existentes. "
                                    "Linha só com o nome (ip e plataforma vazios) marca um equipamento já cadastrado.")
    ii.add_argument("file", metavar="ARQUIVO", help="arquivo TXT/CSV ou planilha .xlsx (1ª aba)")
    ii.add_argument("--map-tag", action="append", default=[], metavar="VELHA=NOVA",
                    help="troca uma tag do arquivo por outra já existente, só nesta importação (repita para várias); "
                         "ex.: --map-tag regiaosul=regiao-sul")
    ii.add_argument("--columns", metavar="LISTA",
                    help="o que é cada coluna, em ordem, separado por vírgula (nome,ip,plataforma,grupo,site,porta,"
                         "funcao,tags,credencial,jump_host; '-' = ignorar). Ex.: --columns ip,nome,plataforma,-,tags")
    ii.add_argument("--jump-host", metavar="NOME",
                    help="jump host (de jump_hosts no settings.yaml) para as linhas sem a coluna jump_host "
                         "preenchida; 'direto' = sem jump host")
    ii.add_argument("--dry-run", action="store_true", help="mostra o resultado sem gravar")
    ii.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")
    ii.add_argument("--only-new", action="store_true", help="só adiciona; não altera equipamentos já cadastrados")
    ii.add_argument("--replace-tags", action="store_true",
                    help="nos já cadastrados, substitui as tags pelas do TXT (padrão: soma às existentes)")
    ii.add_argument("--no-normalize-tags", action="store_true",
                    help="grava as tags como estão no TXT (padrão: minúsculas, '_'/'.'/espaço viram '-')")

    tr = sub.add_parser("tag-rename", parents=common,
                        help="troca uma tag por outra em todo o inventário (corrige grafias parecidas)",
                        description="Troca a tag ANTIGA por NOVA em defaults, groups e devices do devices.yaml, "
                                    "mantendo comentários e o resto do arquivo (com backup). Por padrão pega todas "
                                    "as grafias parecidas de ANTIGA (Regiao_Sul, REGIAO-SUL, regiao.sul).")
    tr.add_argument("old", metavar="ANTIGA", help="tag a trocar")
    tr.add_argument("new", metavar="NOVA", help="tag nova")
    tr.add_argument("--exact", action="store_true",
                    help="só a grafia exata de ANTIGA (sem diferenciar maiúsculas), não as parecidas")
    tr.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    tr.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")

    idn = sub.add_parser("identity", parents=common,
                         help="provedor, setor e logotipo do topo dos relatórios e do painel (settings.yaml)",
                         description="Mostra ou grava general.organization, general.department e general.logo no "
                                     "config/settings.yaml, mantendo comentários, dono, grupo e ACL do arquivo "
                                     "(com backup). Sem opções, só mostra.")
    idn.add_argument("-o", "--organization", metavar="NOME", help="nome do provedor/empresa")
    idn.add_argument("-d", "--department", metavar="SETOR", help="setor que roda o toolkit")
    idn.add_argument("--logo", metavar="ARQUIVO",
                     help="PNG/JPG/SVG/WEBP/GIF até 256 KB; relativo à instalação (ex.: config/logo.png)")
    idn.add_argument("--no-logo", action="store_true", help="remove o logotipo")
    idn.add_argument("--logo-dark", metavar="ARQUIVO",
                     help="logotipo para o modo escuro (versão clara, mesmo formato e limite do --logo)")
    idn.add_argument("--no-logo-dark", action="store_true", help="remove o logotipo do modo escuro")
    idn.add_argument("--favicon", metavar="ARQUIVO",
                     help="ícone da aba (PNG/ICO/SVG/JPG/WEBP/GIF até 64 KB); sem ele, usa o logotipo")
    idn.add_argument("--no-favicon", action="store_true", help="remove o ícone próprio (volta a usar o logotipo)")
    idn.add_argument("--theme", choices=["padrao", "rosa", "roxo", "azul"],
                     help="tema de cores do painel e dos relatórios (claro e escuro): padrao, rosa, roxo ou azul")
    idn.add_argument("--color", metavar="#RRGGBB",
                     help="cor da empresa em botões, links e destaques do painel e dos relatórios (ex.: #e4007c)")
    idn.add_argument("--no-color", action="store_true", help="volta à cor padrão (azul)")
    idn.add_argument("-i", "--interactive", action="store_true",
                     help="pergunta provedor e setor (Enter mantém o valor atual)")
    idn.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    idn.add_argument("--no-backup", action="store_true", help="não cria settings.yaml.bak-<data>")

    wb = sub.add_parser("web", parents=common,
                        help="painel web com login (relatórios, inventário, credenciais, coletas, agendas)",
                        description="Sobe o painel web com login e dois perfis (leitura e acesso total). Rode como "
                                    "o dono do toolkit (systemd), em 127.0.0.1, atrás do nginx — veja "
                                    "web/noc-toolkit-web.service.example e web/nginx-web.conf.example. "
                                    "Crie o primeiro usuário com: noc-toolkit web-user add admin --role admin.")
    wb.add_argument("--host", default="127.0.0.1", help="endereço de escuta (padrão 127.0.0.1)")
    wb.add_argument("--port", type=int, default=8088, help="porta (padrão 8088)")
    wb.add_argument("--threads", type=int, default=None,
                    help="threads do servidor (padrão: web.threads do settings.yaml, 8)")
    wb.add_argument("--schedule-file", metavar="ARQ", default="config/schedule.yaml",
                    help="arquivo de agendas editado pelo painel (padrão config/schedule.yaml)")
    wf = sub.add_parser("web-firewall", parents=common, help="firewall do painel: bloqueios de IP e lista branca",
                        description="Mesmo estado do menu Configurações → Firewall da aplicação (state/web_firewall.json). "
                                    "Use para se desbloquear quando o painel recusar o seu IP.")
    wf.add_argument("action", nargs="?",
                    choices=["list", "unblock", "block", "allow", "disallow", "nft-sync", "geo-update"],
                    default="list",
                    help="list (padrão), unblock IP, block IP|REDE, allow IP|REDE, disallow IP|REDE, nft-sync (root: "
                         "aplica no nftables os bloqueios de servidor), geo-update (baixa as redes dos países de "
                         "web.firewall.geo.allow_countries)")
    wf.add_argument("address", nargs="?", metavar="IP_OU_REDE", help="IP ou rede (CIDR)")
    wf.add_argument("--duration", choices=["10m", "1h", "1d", "7d", "30d", "perm"], default="1h",
                    help="block: por quanto tempo (padrão 1h; perm = sem prazo)")
    wf.add_argument("--note", default="", help="motivo (block/allow)")
    wf.add_argument("--from-file", action="append", default=[], metavar="PAÍS=ARQUIVO",
                    help="geo-update: redes do país lidas de um arquivo (uma por linha), sem baixar; ex.: BR=br.txt")
    wf.add_argument("--lookup-file", metavar="ARQUIVO",
                    help="geo-update: base de países (CSV início,fim,país; .csv.gz do DB-IP lite) local, sem baixar")
    wf.add_argument("--force", action="store_true", help="geo-update: baixa a base de países mesmo se já é deste mês")
    wf.add_argument("--print", dest="print_only", action="store_true",
                    help="nft-sync: só mostra as regras do nftables, sem aplicar")

    wu = sub.add_parser("web-user", parents=common,
                        help="usuários do painel web: add, passwd, role, 2fa-on, 2fa-off, reset-2fa, del, list",
                        description="Gerencia os usuários do painel web (state/web_users.json, hash scrypt). "
                                    "Perfis: admin (acesso total) e leitura.")
    wu.add_argument("action", choices=["add", "passwd", "role", "2fa-on", "2fa-off", "reset-2fa", "del", "list",
                                       "rotate-key"],
                    help="ação (2fa-on: o usuário cadastra o aplicativo autenticador no próximo acesso; 2fa-off: "
                         "volta a só senha; reset-2fa: refaz o cadastro de quem perdeu o celular; rotate-key: troca "
                         "a chave das sessões — todos entram de novo depois de reiniciar o painel)")
    wu.add_argument("name", nargs="?", help="nome do usuário")
    wu.add_argument("--role", choices=["admin", "leitura"], help="perfil (add: padrão leitura; role: obrigatório)")
    wu.add_argument("--password-stdin", action="store_true",
                    help="lê a senha da entrada padrão (para scripts) em vez de perguntar")

    hk = sub.add_parser("hostkeys", parents=common, help="confere as host keys SSH e alerta as trocadas",
                        description="scan: busca a host key de cada equipamento (só a troca de chaves SSH, sem login) — "
                                    "grava no known_hosts a de quem ainda não tem e ALERTA quem apresenta chave "
                                    "diferente da gravada (nunca troca sozinho). list: alertas pendentes. accept: "
                                    "troca a chave de um equipamento em alerta, conferindo de novo antes.")
    hk.add_argument("action", nargs="?", choices=["scan", "list", "accept"], default="scan",
                    help="scan (padrão), list ou accept")
    _add_filters(hk)
    hk.add_argument("--no-add", action="store_true", help="scan: só confere, não grava as chaves novas")
    hk.add_argument("--workers", type=int, default=10, help="equipamentos em paralelo (padrão 10)")
    hk.add_argument("--timeout", type=float, default=8, help="segundos por equipamento (padrão 8)")
    hk.add_argument("--fingerprint", metavar="SHA256:...",
                    help="accept: fingerprint nova esperada (sem ela, mostra e pede confirmação)")

    sh = sub.add_parser("ssh-sha1", parents=common, help="verifica quais equipamentos ainda precisam de SSH com SHA-1",
                        description="Só a troca de chaves SSH (sem login e sem comandos): tenta cada equipamento sem "
                                    "nenhum algoritmo SHA-1 e, se ele recusar, de novo com eles. Grava o resultado "
                                    "em state/ssh_algos.json (painel: Equipamentos → SSH com SHA-1). Saída 2 se "
                                    "algum equipamento que precisa de SHA-1 está sem a exceção legacy_ssh.")
    _add_filters(sh)
    sh.add_argument("--workers", type=int, default=10, help="equipamentos em paralelo (padrão 10)")
    sh.add_argument("--timeout", type=float, default=8, help="segundos por equipamento (padrão 8)")

    bk = sub.add_parser("backup", parents=common, help="backup completo dos dados da aplicação (tar.gz)",
                        description="Gera em state/backups um tar.gz com config/, inventory/, .env, state/ (histórico, "
                                    "usuários do painel), web/config.php e uma cópia do log de auditoria. Contém "
                                    "senhas: permissão 600. Registrado na auditoria.")
    bk.add_argument("action", nargs="?", choices=["re-encrypt"], default=None,
                    help="re-encrypt: regrava os backups cifrados (.tar.gz.enc) com os parâmetros atuais do scrypt "
                         "(os de state/backups; com --remote, também os do servidor externo)")
    bk.add_argument("files", nargs="*", metavar="ARQUIVO",
                    help="com re-encrypt: só estes arquivos (nome em state/backups ou caminho)")
    bk.add_argument("--remote", action="store_true",
                    help="com re-encrypt: também os .enc do servidor externo (baixa, regrava e envia de volta)")
    bk.add_argument("--force", action="store_true",
                    help="com re-encrypt: regrava mesmo os que já estão com os parâmetros atuais (sal e nonce novos)")
    bk.add_argument("--dry-run", action="store_true", help="com re-encrypt: só lista o que seria regravado")
    bk.add_argument("--with-reports", action="store_true", help="inclui a pasta de relatórios")
    bk.add_argument("--label", default="", help="identificação no nome do arquivo (ex.: antes-da-migracao)")
    bk.add_argument("--auto", action="store_true",
                    help="backup automático (o que o cron roda): usa backup.auto do settings.yaml (relatórios, "
                         "retenção local) e envia para o servidor externo de backup.remote, se ligado")
    bk.add_argument("--verify", nargs="?", const="__ultimo__", default=None, metavar="NOME",
                    help="teste de restauração sem restaurar (o que o cron roda): baixa o backup mais recente do "
                         "servidor externo (ou NOME), decifra, confere manifesto e SHA-256 e apaga a cópia; falha "
                         "abre o alarme do painel")
    bk.add_argument("--local", action="store_true",
                    help="com --verify: testa um backup de state/backups em vez do servidor externo")
    bk.add_argument("--decrypt", metavar="ARQUIVO", default="",
                    help="decifra um backup .tar.gz.enc (do servidor externo) para .tar.gz ao lado dele, com a senha "
                         "de NOC_BACKUP_ENCRYPTION_PASSWORD (ou pergunta, no terminal)")
    bk.add_argument("--send", metavar="ARQUIVO", default="",
                    help="só envia um backup já existente (nome em state/backups ou caminho) para o servidor "
                         "externo configurado em backup.remote")
    rs = sub.add_parser("restore", parents=common, help="restaura um backup gerado pelo backup/painel",
                        description="Confere o backup (manifesto e SHA-256), gera antes um backup do estado atual e "
                                    "restaura config, inventário, .env, histórico e usuários. Nunca altera o log de "
                                    "auditoria. Registrado na auditoria.")
    rs.add_argument("file", help="arquivo noc-toolkit-backup_*.tar.gz")
    rs.add_argument("-y", "--yes", action="store_true", help="não pergunta a confirmação")
    rs.add_argument("--check", action="store_true", help="só confere o arquivo, sem restaurar")
    rs.add_argument("--with-php-config", action="store_true",
                    help="restaura também web/config.php (código PHP do painel PHP; padrão: mantém o atual)")
    rs.add_argument("--no-hostkeys", action="store_true",
                    help="não confere as host keys SSH depois (padrão: grava as que faltam e alerta as trocadas)")

    sc = sub.add_parser("schedule", parents=common,
                        help="agendamento por marcação (config/schedule.yaml): list, run, crontab",
                        description="Tarefas agendadas por marcação: cada tarefa do schedule.yaml define filtros "
                                    "(tags, credential, site...), módulos e horário. 'list' mostra as tarefas, "
                                    "'run TAREFA...' roda agora, 'crontab' gera as linhas do cron.")
    sc.add_argument("action", choices=["list", "run", "crontab"], help="list, run ou crontab")
    sc.add_argument("jobs", nargs="*", metavar="TAREFA", help="tarefas para o run (ou use --all)")
    sc.add_argument("--file", metavar="ARQ",
                    help="arquivo de agendamento (padrão: $NOC_TOOLKIT_SCHEDULE ou config/schedule.yaml)")
    sc.add_argument("--all", action="store_true", help="run: todas as tarefas ativas")
    sc.add_argument("--dry-run", action="store_true",
                    help="run: mostra os comandos de cada tarefa e os equipamentos, sem conectar")
    sc.add_argument("--log", default="logs/schedule.log", metavar="ARQ",
                    help="crontab: arquivo de log das execuções (padrão: logs/schedule.log)")

    tf = sub.add_parser("tag-fix", parents=common,
                        help="separa tags juntadas no devices.yaml ([a+b], \"a, b\", [a b] → [a, b])",
                        description="Corrige no devices.yaml as tags escritas como uma só — tags: [a+b], tags: a, b "
                                    "ou tags: [a b] — separando-as numa lista (tags: [a, b]), em defaults, groups e "
                                    "devices. Mantém comentários e o resto do arquivo; cria backup.")
    tf.add_argument("--normalize", action="store_true",
                    help="também grava na grafia padrão (minúsculas; '_', '.' e espaço viram '-')")
    tf.add_argument("--dry-run", action="store_true", help="mostra o antes → depois, sem gravar")
    tf.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")

    tm = sub.add_parser("tag-remove", parents=common,
                        help="tira uma tag de todo o inventário",
                        description="Remove a TAG de defaults, groups e devices do devices.yaml, mantendo comentários "
                                    "e o resto do arquivo (com backup). Por padrão pega todas as grafias parecidas.")
    tm.add_argument("tag", metavar="TAG", help="tag a remover")
    tm.add_argument("--exact", action="store_true", help="só a grafia exata de TAG, não as parecidas")
    tm.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    tm.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")
    ii.add_argument("--skip-invalid", action="store_true",
                    help="importa as linhas válidas mesmo havendo linhas com erro")
    ii.add_argument("--default-port", type=int, default=22, help="porta SSH quando a coluna estiver vazia (padrão 22)")
    ii.add_argument("--no-hostkeys", action="store_true",
                    help="não busca as host keys SSH dos importados (padrão: busca e grava as novas, alerta as trocadas)")
    ii.add_argument("--delimiter", choices=["auto", ";", ",", "|", "tab", "space"], default="auto",
                    help="separador das colunas (padrão: detecta)")

    sub.add_parser("list-modules", help="lista módulos disponíveis", parents=common)
    ld = sub.add_parser("list-devices", parents=common,
                        help="lista os equipamentos do inventário com tags e credencial (aceita os filtros)",
                        description="Mostra nome, IP:porta, plataforma, site, função, tags e perfil de credencial "
                                    "de cada equipamento, já com as tags de defaults e do grupo somadas. Sem "
                                    "conectar. Use os filtros (-t, -c, -s...) para conferir os alvos de uma marcação.")
    _add_filters(ld)
    ld.add_argument("--format", choices=["table", "csv"], default="table",
                    help="table (padrão) ou csv (separador ;, para planilha)")
    cc = sub.add_parser("check-config", help="valida settings, inventário e credenciais sem conectar",
                        parents=common)
    _add_filters(cc)
    cc.add_argument("--write-missing", nargs="?", const="inventory/to_ssh.txt", metavar="ARQ",
                    help="grava os equipamentos sem host key no known_hosts em ARQ (padrão: inventory/to_ssh.txt), "
                         "no formato do scripts/add_known_hosts.sh; com filtros (-t, -c, -s...), só os selecionados")
    kr = sub.add_parser("keyring-set", help="grava a senha de um perfil no keyring do sistema", parents=common)
    kr.add_argument("profile", help="nome do perfil em credentials (ex.: default)")
    return parser


def _supported(module, devices, quiet: bool = False):
    ok = [d for d in devices if module.supports(d)]
    skipped = [d for d in devices if not module.supports(d)]
    if skipped and not quiet:
        names = ", ".join(f"{d.name} ({d.platform})" for d in skipped)
        print(f"Ignorados — não atendidos por '{module.name}' (plataforma, série ou função): {names}", file=sys.stderr)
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
        print("[INFO] tags: nenhum equipamento marcado")
        return
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    shown = ", ".join(f"{t}: {n}" for t, n in items[:TAG_LIST_MAX])
    more = f", ... e mais {len(items) - TAG_LIST_MAX}" if len(items) > TAG_LIST_MAX else ""
    print(f"[OK]  tags ({len(counts)}): {shown}{more}" + (f" · sem tag: {untagged}" if untagged else ""))
    groups: dict[str, list[str]] = {}
    for t in counts:
        groups.setdefault(_tag_key(t), []).append(t)
    for spellings in groups.values():
        if len(spellings) > 1:
            desc = " × ".join(f"{t} ({counts[t]})" for t in sorted(spellings, key=lambda t: -counts[t]))
            print(f"[AVISO] tags parecidas (erro de digitação?): {desc} — o filtro -t trata como tags diferentes; "
                  f"corrija com: noc-toolkit tag-rename {min(spellings, key=lambda t: counts[t])} "
                  f"{max(spellings, key=lambda t: counts[t])}")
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
        sample = ", ".join(names[:5]) + (f" e mais {len(names) - 5}" if len(names) > 5 else "")
        parts = [x for x in re.split(r"[\s,;|+]+", tag) if x]
        if len(parts) > 1:
            print(f"[AVISO] tag \"{tag}\" junta {len(parts)} tags numa só ({len(names)} equipamento(s): {sample}) — "
                  f"o -t {parts[0]} não encontra esses equipamentos. No devices.yaml separe com vírgula dentro dos "
                  f"colchetes: tags: [{', '.join(parts)}] — ou corrija tudo de uma vez: noc-toolkit tag-fix --dry-run")
        else:
            print(f"[AVISO] tag \"{tag}\" com caractere inválido ({len(names)} equipamento(s): {sample}) — use letras, "
                  f"números, '-', '_', '.' ou ':'")


def cmd_tag_fix(args) -> int:
    from .core.inventory_import import fix_tags
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize), dry_run=True)
    if not changes:
        print(f"Nenhuma tag juntada{' ou fora da grafia padrão' if args.normalize else ''} em {inventory_path} — "
              f"nada alterado.")
        return EXIT_OK
    for c in changes:
        print(f"  ~ {c.where:<30} [{', '.join(c.before)}]  →  [{', '.join(c.after)}]")
    total = f"{len(changes)} ponto(s) do inventário"
    if args.dry_run:
        print(f"Prévia: {total} seriam corrigidos (nada foi gravado). Grave sem o --dry-run.")
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(f"Corrigido: {inventory_path} — {total}.")
    if backup:
        print(f"Backup:    {backup}")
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
            print("ERRO: --remote sem servidor externo ligado (backup.remote.enabled)", file=sys.stderr)
            return EXIT_ERROR
        try:
            names = [b["name"] for b in brem.list_remote(rcfg, benv, settings.get("ssh") or {})
                     if b["name"].endswith(".enc") and (not args.files or b["name"] in args.files)]
        except brem.RemoteError as exc:
            print(f"ERRO: não consegui listar o servidor externo: {exc}", file=sys.stderr)
            return EXIT_ERROR
        remote_todo = names           # parâmetros só aparecem depois de baixar: --dry-run lista todos
    print(f"Parâmetros atuais do scrypt: {cur}")
    for p in todo:
        try:
            print(f"  regravar {p.name} (hoje N=2^%d r=%d p=%d)" % params_of(p))
        except (OSError, CryptError):
            print(f"  regravar {p.name}")
    for p in skipped:
        print(f"  já atual {p.name}")
    for n in remote_todo:
        print(f"  servidor externo: {n} (baixa e confere)")
    for b in bad:
        print(f"  ERRO {b}", file=sys.stderr)
    if args.dry_run or not (todo or remote_todo):
        if not (todo or remote_todo):
            print("Nada para regravar.")
        return EXIT_ERROR if bad else EXIT_OK
    pw = enc_password()
    if not pw:
        from .core.backup_crypt import PASSWORD_ENV
        print(f"ERRO: informe a senha (variável {PASSWORD_ENV} ou terminal)", file=sys.stderr)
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
            print(f"ERRO {p.name}: {exc} (original intacto)", file=sys.stderr)
    for n in remote_todo:
        with tempfile.TemporaryDirectory(dir=bdir if bdir.is_dir() else None, prefix=".recifrar-") as td:
            try:
                got = brem.fetch(rcfg, benv, n, Path(td), settings.get("ssh") or {})
                if not args.force and not outdated(got):
                    print(f"já atual (servidor externo) {n}")
                    continue
                old = params_of(got)
                reencrypt_file(got, pw)
                brem.send(got, dict(rcfg, keep=0, encrypt=False), benv, settings.get("ssh") or {})
                done += 1
                print(f"OK (servidor externo) {n}")
                audit_fn("backup-recifrado", n, origem=brem.describe(rcfg), de="N=2^%d r=%d p=%d" % old, para=cur)
            except (OSError, CryptError, brem.RemoteError) as exc:
                bad.append(f"{n}: {exc}")
                print(f"ERRO (servidor externo) {n}: {exc} (o arquivo de lá não foi trocado)", file=sys.stderr)
    print(f"Regravados: {done}; com erro: {len(bad)}")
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
            pw = getpass.getpass("Senha de criptografia do backup: ")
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
            print(f"[{stamp}] teste de restauração OK: {res['file']} ({res['source']}"
                  + (", decifrado" if res.get("decrypted") else "") + f"): {sm['files']} arquivo(s) conferidos, "
                  f"backup de {sm.get('created')}" + ("; alarme encerrado" if res["alarm_change"] == "encerrado" else ""))
            return EXIT_OK
        print(f"[{stamp}] teste de restauração FALHOU ({res['source']}{': ' + res['file'] if res.get('file') else ''}): "
              f"{res.get('error')}" + ("; alarme aberto no painel" if res["alarm_change"] == "aberto" else ""),
              file=sys.stderr)
        return EXIT_ERROR
    if args.command == "backup" and getattr(args, "action", None) == "re-encrypt":
        return _backup_reencrypt(args, settings, state_dir, benv, enc_password,
                                 lambda a, t, **kw: audit.write(log_dir, who, "cli", a, t, **kw))
    if args.command == "backup" and getattr(args, "decrypt", ""):
        from .core.backup_crypt import CryptError, decrypt_file, is_encrypted, plain_name
        src = Path(args.decrypt)
        if not src.is_file() or not is_encrypted(src):
            print(f"ERRO: {src} não existe ou não é um backup cifrado pelo noc-toolkit", file=sys.stderr)
            return EXIT_ERROR
        dest = src.with_name(plain_name(src.name))
        if dest == src or dest.exists():
            dest = src.with_name(plain_name(src.name).removesuffix(".tar.gz") + "_decifrado.tar.gz")
        pw = enc_password()
        if not pw:
            print(f"ERRO: informe a senha (variável {ENC_ENV} ou terminal)", file=sys.stderr)
            return EXIT_ERROR
        try:
            decrypt_file(src, dest, pw)
        except CryptError as exc:
            print(f"ERRO: {exc}", file=sys.stderr)
            return EXIT_ERROR
        print(f"Decifrado: {dest} — restaure com: noc-toolkit restore {dest}")
        return EXIT_OK
    if args.command == "backup" and getattr(args, "send", ""):
        from .core import backup_remote
        src = Path(args.send)
        if not src.is_file():
            src = bk.backup_dir(state_dir) / args.send
        if not src.is_file():
            print(f"ERRO: backup {args.send} não encontrado", file=sys.stderr)
            return EXIT_ERROR
        rcfg = backup_remote.config(settings)
        try:
            res = backup_remote.send(src, rcfg, benv, settings.get("ssh") or {})
        except backup_remote.RemoteError as exc:
            audit.write(log_dir, who, "cli", "backup-envio-externo-falhou", src.name, erro=str(exc)[:300])
            print(f"ERRO: envio para {backup_remote.describe(rcfg)}: {exc}", file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-enviado-externo", src.name, destino=res.location,
                    apagados=len(res.pruned))
        print(f"Enviado: {res.location}" + (f"; apagados no destino: {', '.join(res.pruned)}" if res.pruned else "")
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
            print(f"[{stamp}] backup automático: {st['file']} ({st['size'] / 1048576:.1f} MB)"
                  + (f"; apagados (retenção): {', '.join(st['pruned_local'])}" if st["pruned_local"] else ""))
        r = st.get("remote")
        if r:
            print(f"[{stamp}] envio para {r['target']}: " + (f"OK {r.get('location')}" if r["ok"] else
                                                               f"ERRO {r.get('error')}"))
        if st.get("error"):
            print(f"[{stamp}] ERRO: {st['error']}", file=sys.stderr)
        return EXIT_OK if st.get("ok") else EXIT_ERROR
    if args.command == "backup":
        try:
            dest = bk.create(root, state_dir, log_dir, reports, who, with_reports=args.with_reports, known_hosts=kh,
                             label=args.label, version=__version__,
                             encrypt_password=bk.local_password(settings, benv))
        except (OSError, bk.BackupError) as exc:
            audit.write(log_dir, who, "cli", "backup-falhou", "", erro=str(exc)[:200])
            print(f"ERRO: {exc}", file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-gerado", dest.name, tamanho=dest.stat().st_size,
                    relatorios=args.with_reports, cifrado=dest.name.endswith(".enc"))
        print(f"Backup: {dest.resolve()} ({dest.stat().st_size / 1048576:.1f} MB) — contém senhas, guarde com cuidado")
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
        print(f"ERRO: {exc}", file=sys.stderr)
        return EXIT_ERROR
    try:
        return _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used)
    finally:
        if src != orig:                    # cópia decifrada temporária: não fica em claro no disco
            src.unlink(missing_ok=True)


def _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used) -> int:
    from . import __version__
    from .core import audit
    print(f"Backup de {man.get('created')} por {man.get('user')} (v{man.get('version')}): {len(man['files'])} arquivo(s)")
    if args.check:
        print("OK: arquivo conferido (manifesto e caminhos).")
        return EXIT_OK
    if not args.yes:
        if not sys.stdin.isatty() or input("Restaurar sobre a instalação atual? Digite RESTAURAR: ").strip() != "RESTAURAR":
            print("Cancelado.")
            return EXIT_ERROR
    try:
        try:
            pre_pw = bk.local_password(settings, benv)
        except bk.BackupError:
            pre_pw = pw_used
            if not pre_pw:
                print("AVISO: backup.encrypt_local ligado e sem a senha de criptografia: a cópia do estado anterior "
                      "fica em claro.", file=sys.stderr)
        pre = bk.create(root, state_dir, log_dir, reports, who, with_reports=bool(man.get("with_reports")),
                        known_hosts=kh, label="antes-da-restauracao", version=__version__,
                        encrypt_password=pre_pw)
        audit.write(log_dir, who, "cli", "backup-gerado", pre.name, motivo="automático antes da restauração")
        res = bk.restore(src, root, state_dir, reports, known_hosts=kh, php_config=args.with_php_config)
    except (OSError, bk.BackupError) as exc:
        audit.write(log_dir, who, "cli", "backup-restauracao-falhou", src.name, erro=str(exc)[:300])
        print(f"ERRO: {exc}", file=sys.stderr)
        return EXIT_ERROR
    audit.write(log_dir, who, "cli", "backup-restaurado", src.name, arquivos=len(res["restored"]),
                chave_sessao_trocada=res.get("session_key_rotated", False),
                gerado_em=man.get("created"), gerado_por=man.get("user"), copia_anterior=pre.name)
    print(f"Restaurado: {len(res['restored'])} arquivo(s). Cópia do estado anterior: {pre}")
    if bk.PHP_CONFIG in res.get("skipped", []):
        print(f"{bk.PHP_CONFIG} do backup não foi restaurado (código PHP): o atual ficou. Para trazê-lo, confira o "
              "arquivo e use --with-php-config.")
    if res.get("known_hosts_added"):
        print(f"known_hosts: {res['known_hosts_added']} host key(s) do backup acrescentada(s) em {kh} "
              "(as já conhecidas não foram trocadas)")
    print("O log de auditoria não foi alterado. A chave das sessões do painel foi trocada (a do backup nunca é "
          "restaurada). Reinicie o painel: sudo systemctl restart noc-toolkit-web")
    if not args.no_hostkeys:
        _auto_hostkeys(args, None, "restauração")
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
        print("Nenhum equipamento selecionado.")
        return EXIT_OK
    print(f"Verificando {len(devices)} equipamento(s) (só a troca de chaves SSH, sem login)...")
    res = sshlegacy.scan(devices, settings, workers=args.workers, timeout=args.timeout)
    glob = bool((settings.get("ssh") or {}).get("legacy_algorithms", True))
    by = {d.name: d for d in devices}
    missing = []
    for name in res["sha1"]:
        dev = by[name].vars.get("legacy_ssh")
        exc = "legacy_ssh: true" if dev else ("SEM EXCEÇÃO" if not glob or dev is False else "sem exceção (vale o global)")
        if not dev:
            missing.append(name)
        print(f"  SHA-1  {name} ({by[name].host}): {'; '.join(res['results'][name]['legacy'])} [{exc}]")
    for name in res["erro"]:
        print(f"  ERRO   {name} ({by[name].host}): {res['results'][name]['error']}")
    print(f"Resumo: {len(res['sha1'])} precisam de SHA-1, {len(res['atual'])} com algoritmos atuais, "
          f"{len(res['erro'])} sem resposta.")
    audit.write(log_dir, getpass.getuser(), "cli", "ssh-sha1-verificacao", f"{len(devices)} equipamento(s)",
                sha1=len(res["sha1"]), sem_excecao=len(missing), erro=len(res["erro"]))
    if missing:
        print(f"Sem a exceção legacy_ssh: {', '.join(missing)}. Antes de ssh.legacy_algorithms: false, libere neles "
              "(painel: Equipamentos → SSH com SHA-1).")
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
            print("Nenhuma troca de host key pendente.")
            return EXIT_OK
        for r in rows:
            print(f"{r['device']} ({r['key']}) — visto em {r['seen'].replace('T', ' ')} ({r.get('source', '')})")
            for o in r.get("old") or []:
                print(f"    gravada: {o['type']} {o['sha256']}")
            print(f"    NOVA:    {r['new']['type']} {r['new']['sha256']}  {r['new']['md5']}")
        print("Confira a fingerprint nova no próprio equipamento (display/show ssh server key...) e troque com: "
              "noc-toolkit hostkeys accept -d NOME")
        return EXIT_CRITICAL
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    if args.action == "accept":
        if not args.device or len(devices) != 1:
            print("ERRO: accept precisa de um equipamento: -d NOME", file=sys.stderr)
            return EXIT_ERROR
        d = devices[0]
        cur = {r["device"]: r for r in hk.alerts(state_dir)}.get(d.name)
        if not cur:
            print(f"{d.name}: não há troca de host key pendente.")
            return EXIT_OK
        fp = cur["new"]["sha256"]
        if args.fingerprint:
            if args.fingerprint.strip() not in (fp, cur["new"]["md5"]):
                print(f"ERRO: a fingerprint informada não é a do alerta ({fp})", file=sys.stderr)
                return EXIT_ERROR
        else:
            print(f"{d.name}: trocar a host key gravada pela NOVA {cur['new']['type']} {fp} ({cur['new']['md5']})?")
            if not sys.stdin.isatty() or input("Confira no equipamento e digite TROCAR: ").strip() != "TROCAR":
                print("Cancelado.")
                return EXIT_ERROR
        try:
            res = hk.replace(d, ssh, state_dir, cur["new"]["b64"], timeout=args.timeout, settings=settings)
        except hk.HostKeyError as exc:
            audit.write(log_dir, who, "cli", "hostkey-troca-recusada", d.name, motivo=str(exc)[:200])
            print(f"ERRO: {exc}", file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "hostkey-trocada", d.name, host=res["name"], nova=res["new"]["sha256"],
                    antiga=",".join(o["sha256"] for o in res["old"]))
        print(f"{d.name}: host key trocada ({res['removed']} entrada(s) antiga(s) removida(s); cópia "
              f"known_hosts.bak-*) → {res['file']}")
        return EXIT_OK
    if not devices:
        print("Nenhum equipamento selecionado.")
        return EXIT_OK
    print(f"Conferindo a host key de {len(devices)} equipamento(s) (sem login)...")
    res = hk.verify(devices, ssh, state_dir, add=not args.no_add, workers=args.workers, timeout=args.timeout,
                    source="hostkeys scan", settings=settings)
    count: dict[str, int] = {}
    for r in res:
        count[r["status"]] = count.get(r["status"], 0) + 1
        via = (f"  (via jump host {r['via']}: " + {"confere": "o jump host conhece a mesma chave",
                                                   "desconhecida": "o jump host não conhecia"}.get(r.get("jump", ""), "")
               + ")") if r.get("via") else ""
        if r["status"] == "added":
            print(f"  + {r['device']:<24} gravada   {r['new']['type']} {r['new']['sha256']}{via}")
        elif r["status"] == "new":
            print(f"  ? {r['device']:<24} sem host key gravada: {r['new']['type']} {r['new']['sha256']}")
        elif r["status"] == "changed":
            print(f"  ! {r['device']:<24} HOST KEY TROCADA — nova {r['new']['type']} {r['new']['sha256']} "
                  f"(gravada: {', '.join(o['sha256'] for o in r['old'])})")
        elif r["status"] == "fail":
            print(f"  x {r['device']:<24} sem resposta: {r['error']}")
    added = [r["device"] for r in res if r["status"] == "added"]
    changed = [r for r in res if r["status"] == "changed"]
    if added:
        audit.write(log_dir, who, "cli", "hostkeys-gravadas", ",".join(added)[:500], total=len(added))
    for r in changed:
        if r.get("fresh"):
            audit.write(log_dir, who, "cli", "hostkey-alerta", r["device"], nova=r["new"]["sha256"])
    print(f"Resumo: {count.get('ok', 0)} conferem, {count.get('added', 0)} gravadas, {count.get('new', 0)} sem "
          f"gravar, {len(changed)} TROCADAS, {count.get('fail', 0)} sem resposta.")
    if changed:
        print("Troque só depois de conferir no equipamento: painel > Host keys, ou noc-toolkit hostkeys accept -d NOME")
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
    from .web.firewall import (MANUAL_CHOICES, Firewall, FirewallError, human, nft_script, parse_policy,
                               policy_text, stage_label)
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    g = settings["general"]
    pol, warns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in warns:
        print(f"AVISO: {w}", file=sys.stderr)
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
                print(f"ERRO: --from-file {spec}: {exc}", file=sys.stderr)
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
                    print(f"  {cc}: {d['v4']} redes IPv4, {d['v6']} IPv6 ({d['source']})")
                notes.append(f"redes de {', '.join(res['countries'])}: {res['total_v4']} IPv4, {res['total_v6']} IPv6")
                print(f"Redes permitidas gravadas em {st / 'geoip' / 'allow.json'}"
                      + ("" if pol["geo"]["countries"] else
                         " — ligue com web.firewall.geo.allow_countries no settings.yaml"))
            except GeoError as exc:
                audit.write(log_dir, who, "cli", "firewall-paises-falhou", ",".join(ccs), erro=str(exc)[:200])
                print(f"ERRO: {exc}", file=sys.stderr)
                notes.append(f"ERRO nas redes: {exc}")
                rc = EXIT_ERROR
        else:
            print("Bloqueio por país desligado (web.firewall.geo.allow_countries vazio): redes não baixadas.")
        if pol["geo"]["lookup"] or args.lookup_file:
            try:
                data = Path(args.lookup_file).expanduser().read_bytes() if args.lookup_file else None
                m = update_lookup(st / "geoip", pol["geo"]["lookup_source"] or LOOKUP_SOURCE, data=data,
                                  force=args.force)
                if m is None:
                    print("Base de países (país de cada IP) já é deste mês.")
                    notes.append("base de países já era deste mês")
                else:
                    audit.write(log_dir, who, "cli", "firewall-base-paises", m["source"], ipv4=m["v4"], ipv6=m["v6"])
                    print(f"Base de países atualizada: {m['v4']} faixas IPv4 e {m['v6']} IPv6 ({m['source']})")
                    notes.append(f"base de países: {m['v4']} faixas IPv4, {m['v6']} IPv6")
            except (GeoError, OSError) as exc:
                print(f"ERRO: base de países: {exc}", file=sys.stderr)
                notes.append(f"ERRO na base de países: {exc}")
                rc = EXIT_ERROR
        try:
            record_run(st / "geoip", run_origin(), rc == EXIT_OK, notes or ["nada a atualizar"])
        except OSError as exc:
            print(f"AVISO: não gravei o histórico ({exc})", file=sys.stderr)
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
                print("AVISO: bloqueio por país sem a lista de redes — rode geo-update", file=sys.stderr)
        script = nft_script(bans, pol["server"]["ports"], geo=geo_nets)
        if args.print_only:
            print(script, end="")
            return EXIT_OK
        if pol["server"]["method"] != "nftables":
            print("web.firewall.server_ban.method não é 'nftables': nada a aplicar (use --print para ver)")
            return EXIT_OK
        import shutil as _sh
        import subprocess as _sp
        nft = _sh.which("nft") or "/usr/sbin/nft"
        r = _sp.run([nft, "-f", "-"], input=script, text=True, capture_output=True, check=False)
        if r.returncode != 0:
            print(f"ERRO: nft: {r.stderr.strip() or r.stdout.strip()} (rode como root)", file=sys.stderr)
            return EXIT_ERROR
        print(f"nftables: tabela inet noc_toolkit com {len(bans)} endereço(s) bloqueado(s)")
        return EXIT_OK
    if args.action != "list" and not args.address:
        print(f"ERRO: {args.action} precisa do IP ou rede", file=sys.stderr)
        return EXIT_ERROR
    try:
        if args.action == "unblock":
            if not fw.unblock(args.address):
                print(f"{args.address}: não estava bloqueado (veja web-firewall list)")
                return EXIT_OK
            audit.write(log_dir, who, "cli", "firewall-desbloqueio", args.address)
            print(f"{args.address} desbloqueado.")
        elif args.action == "block":
            k = fw.block(args.address, MANUAL_CHOICES[args.duration], who, args.note)
            audit.write(log_dir, who, "cli", "firewall-bloqueio-manual", k, duracao=args.duration, nota=args.note)
            print(f"{k} bloqueado ({'sem prazo' if args.duration == 'perm' else args.duration}).")
        elif args.action == "allow":
            k = fw.allow(args.address, who, args.note)
            audit.write(log_dir, who, "cli", "firewall-lista-branca-add", k, nota=args.note)
            print(f"{k} na lista branca.")
        elif args.action == "disallow":
            if fw.disallow(args.address):
                audit.write(log_dir, who, "cli", "firewall-lista-branca-remove", args.address)
                print(f"{args.address} saiu da lista branca.")
            else:
                print(f"{args.address} não está na lista branca.")
        else:
            s = fw.summary()
            print(f"Política: {policy_text(pol)}; zera após {human(pol['reset_after'])} sem falhas")
            sm = pol["server"]
            print("Bloqueio no servidor: " + ("desligado" if sm["method"] == "none" else
                  f"{sm['method']} a partir de {human(sm['min_block'])} — {len(s['server'])} endereço(s) agora"))
            from .web.firewall import server_status
            from .web.geo import GeoAllow
            gmeta = GeoAllow(st / "geoip").loaded()
            fw.sync_geo(pol)
            if sm["method"] != "none":
                print(f"  situação: {server_status(fw, pol, gmeta)['text']}")
            gc = pol["geo"]["countries"]
            print("Bloqueio por país: " + ("desligado" if not gc else
                  f"só {', '.join(gc)} — " + (f"{gmeta['total_v4']} redes IPv4 e {gmeta['total_v6']} IPv6"
                                              if gmeta else "SEM a lista de redes (ninguém bloqueado): rode geo-update")))
            if gc or pol["geo"]["lookup"]:
                from .web.geo import runs_status
                rs = runs_status(st / "geoip")
                la = rs["last_auto"]
                print(f"Atualização automática dos países: {rs['text']}"
                      + (f" (última: {_dt.fromtimestamp(la['ts']).strftime('%d/%m/%Y %H:%M')}, "
                         f"{'ok' if la['ok'] else 'FALHOU'})" if la else ""))
            print(f"Falhas de login nas últimas 24 h: {s['fails_24h']} de {s['ips_24h']} IP(s)")
            print(f"Bloqueios ativos ({len(s['blocks'])}):")
            for b in s["blocks"]:
                until = _dt.fromtimestamp(b["until"]).strftime("%d/%m/%Y %H:%M") if b["until"] else "sem prazo"
                kind = f"automático ({stage_label(pol, b['stage'])})" if b["kind"] == "auto" else "manual"
                kind += " +servidor" if b.get("server") else ""
                left = f", falta {human(b['left'])}" if b.get("left") else ""
                print(f"  {b['key']:<20} {kind:<22} até {until}{left}")
            print(f"Lista branca ({len(s['allow'])}):")
            for a in s["allow"]:
                print(f"  {a['key']:<20} {a.get('note', '')}")
    except FirewallError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def cmd_web(args) -> int:
    """web: sobe o painel (waitress) — o diretório atual é a instalação."""
    try:
        from waitress import serve

        from .web.app import create_app
    except ImportError as exc:
        print(f"ERRO: dependência do painel ausente ({exc.name}) — bash scripts/install_deps.sh -e .",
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
        print("AVISO: nenhum usuário — crie o primeiro: noc-toolkit web-user add admin --role admin", file=sys.stderr)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"AVISO: escutando em {args.host}: prefira 127.0.0.1 atrás do nginx (HTTPS e restrição de acesso)",
              file=sys.stderr)
    print(f"Painel web em http://{args.host}:{args.port}/ (Ctrl+C para parar)")
    threads = args.threads
    if threads is None:
        try:
            threads = int((load_settings(settings_path).get("web") or {}).get("threads") or 8)
        except Exception:  # noqa: BLE001
            threads = 8
    threads = max(2, min(64, threads))
    print(f"Threads do painel: {threads}")
    app.config["NOC_THREADS"] = threads
    serve(app, host=args.host, port=args.port, threads=threads, ident="noc-toolkit")
    return EXIT_OK


def cmd_web_user(args) -> int:
    """web-user: usuários do painel."""
    import getpass

    from .web.auth import ROLES, UserError
    store = _web_store(args)

    def ask() -> str:
        if args.password_stdin:
            return sys.stdin.readline().rstrip("\n")
        pw = getpass.getpass("Senha (mínimo 10 caracteres): ")
        if pw != getpass.getpass("Confirme: "):
            raise UserError("a confirmação não confere")
        return pw

    try:
        if args.action == "rotate-key":
            from .core import audit
            from .core.backup import SESSION_KEY, rotate_session_key
            had = rotate_session_key(store.path.parent)
            log_dir = Path(load_settings(_paths(args)[0])["general"].get("log_dir", "logs")).expanduser()
            audit.write(log_dir if log_dir.is_absolute() else Path.cwd() / log_dir, getpass.getuser(), "cli",
                        "chave-sessao-trocada", SESSION_KEY, havia=had)
            print(("Chave das sessões apagada" if had else "Não havia chave de sessão") + f" ({store.path.parent / SESSION_KEY}). "
                  "Reinicie o painel (sudo systemctl restart noc-toolkit-web): ele gera outra e todos entram de novo.")
            return EXIT_OK
        if args.action == "list":
            rows = store.list()
            if not rows:
                print("Nenhum usuário. Crie o primeiro: noc-toolkit web-user add admin --role admin")
            for u in rows:
                mfa = "2FA ativo" if u["totp_enabled"] else "2FA pendente" if u.get("mfa_required") else "sem 2FA"
                print(f"{u['name']:<20} {ROLES[u['role']]:<13} {mfa:<13} último acesso: "
                      f"{(u.get('last_login') or '—').replace('T', ' ')}")
            return EXIT_OK
        if not args.name:
            raise UserError("informe o nome do usuário")
        if args.action == "add":
            store.add(args.name, ask(), args.role or "leitura")
            print(f"Usuário {args.name.lower()} criado ({ROLES[args.role or 'leitura']}).")
        elif args.action == "passwd":
            store.set_password(args.name, ask())
            print(f"Senha de {args.name} alterada (sessões abertas encerradas).")
        elif args.action == "role":
            if not args.role:
                raise UserError("informe --role admin ou --role leitura")
            store.set_role(args.name, args.role)
            print(f"Perfil de {args.name}: {ROLES[args.role]}.")
        elif args.action in ("2fa-on", "2fa-off"):
            store.set_mfa_required(args.name, args.action == "2fa-on")
            print(f"2FA de {args.name} " + ("ativado: no próximo acesso ele cadastra o aplicativo autenticador."
                                             if args.action == "2fa-on" else "desativado: entra só com a senha.")
                  + " Sessões abertas encerradas.")
        elif args.action == "reset-2fa":
            store.totp_reset(args.name)
            print(f"2FA de {args.name} desligado: no próximo login ele cadastra o aplicativo de novo.")
        elif args.action == "del":
            store.delete(args.name)
            print(f"Usuário {args.name} apagado.")
    except UserError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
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
            print("ERRO: --interactive precisa de terminal; use -o e -d", file=sys.stderr)
            return EXIT_ERROR
        org = input(f"Provedor/empresa [{g.get('organization') or ''}]: ").strip()
        dept = input(f"Setor [{cur['department']}]: ").strip()
        if org:
            want["organization"] = org
        if dept:
            want["department"] = dept
    for key in ("organization", "department"):
        v = getattr(args, key)
        if v is not None:
            if not v.strip() or len(v) > 120 or any(c in v for c in "\r\n"):
                print(f"ERRO: {key} vazio, com quebra de linha ou maior que 120 caracteres", file=sys.stderr)
                return EXIT_ERROR
            want[key] = v.strip()
    if args.logo:
        p = Path(args.logo).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full) if full.is_file() else f"general.logo: {full} não existe"
        if why:
            print(f"ERRO: {why}", file=sys.stderr)
            return EXIT_ERROR
        want["logo"] = args.logo
    if args.no_logo:
        want["logo"] = None
    if args.logo_dark:
        p = Path(args.logo_dark).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "logo_dark") if full.is_file() else f"general.logo_dark: {full} não existe"
        if why:
            print(f"ERRO: {why}", file=sys.stderr)
            return EXIT_ERROR
        want["logo_dark"] = args.logo_dark
    if args.no_logo_dark:
        want["logo_dark"] = None
    if args.favicon:
        p = Path(args.favicon).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "favicon") if full.is_file() else f"general.favicon: {full} não existe"
        if why:
            print(f"ERRO: {why}", file=sys.stderr)
            return EXIT_ERROR
        want["favicon"] = args.favicon
    if args.no_favicon:
        want["favicon"] = None
    if args.color:
        from .core.settings import brand_color_check
        c, why = brand_color_check(args.color)
        if why:
            print(f"ERRO: {why}", file=sys.stderr)
            return EXIT_ERROR
        want["brand_color"] = c
    if args.no_color:
        want["brand_color"] = None
    if args.theme:
        want["color_theme"] = None if args.theme == "padrao" else args.theme
        want["brand_color"] = None

    if not want:
        lp = logo_path(settings)
        print(f"Provedor:   {cur['organization'] or '(não preenchido — general.organization)'}")
        print(f"Setor:      {cur['department']}")
        print(f"Cabeçalho:  {cur['header']}")
        if lp is None:
            print("Logotipo:   (nenhum — general.logo)")
        else:
            why = logo_check(lp) if lp.is_file() else f"{lp} não existe"
            print(f"Logotipo:   {lp}" + (f"  [AVISO] {why}" if why else ""))
        dp = logo_path(settings, "logo_dark")
        if dp is None:
            print("Logo escuro: (o mesmo logotipo — general.logo_dark)")
        else:
            why = logo_check(dp, "logo_dark") if dp.is_file() else f"{dp} não existe"
            print(f"Logo escuro: {dp}" + (f"  [AVISO] {why}" if why else ""))
        fp = logo_path(settings, "favicon")
        if fp is None:
            print("Favicon:    (o logotipo — general.favicon)")
        else:
            why = logo_check(fp, "favicon") if fp.is_file() else f"{fp} não existe"
            print(f"Favicon:    {fp}" + (f"  [AVISO] {why}" if why else ""))
        from .core.settings import brand_colors
        bc, bwhy = brand_colors(settings)
        print(f"Cor:        {bc['color']} (tema escuro: {bc['color_dark']})" if bc else
              "Cor:        (padrão — general.brand_color)" + (f"  [AVISO] {bwhy}" if bwhy else ""))
        from .core.settings import COLOR_THEMES, color_theme
        th, twhy = color_theme(settings)
        print(f"Tema:       {th} — {COLOR_THEMES[th]['label']} ({COLOR_THEMES[th]['hint']})"
              + (f"  [AVISO] {twhy}" if twhy else ""))
        print(f"Arquivo:    {settings['_source']}")
        return EXIT_OK
    if not settings_path.is_file():
        print(f"ERRO: {settings_path} não existe — copie o exemplo: cp config/settings.example.yaml "
              f"{settings_path}", file=sys.stderr)
        return EXIT_ERROR

    mutate = identity_mutator(want)

    changes, _unused, _unused = edit_inventory(settings_path, mutate, dry_run=True)
    if not changes:
        print("Nada a alterar.")
        return EXIT_OK
    for k, old, new in changes:
        print(f"  ~ general.{k:<13} {old if old not in (None, '') else '(vazio)'}  →  "
              f"{new if new is not None else '(removido)'}")
    if args.dry_run:
        print("(--dry-run: nada gravado)")
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(settings_path, mutate, backup=not args.no_backup, in_place=True)
    load_settings(settings_path)          # valida o resultado
    print(f"Gravado:   {settings_path}")
    if backup:
        print(f"Backup:    {backup}")
    print(f"Cabeçalho: {identity(load_settings(settings_path))['header']} — vale para os próximos relatórios "
          f"e para o painel (logotipo até {LOGO_MAX_BYTES // 1024} KB).")
    return EXIT_OK


def cmd_tag_rename(args) -> int:
    """tag-rename ANTIGA NOVA e tag-remove TAG (NOVA = None)."""
    import re

    from .core.inventory_import import rename_tag
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    old, new = (args.tag, None) if args.command == "tag-remove" else (args.old, args.new)
    if new is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}", new):
        print(f"ERRO: tag nova '{new}' inválida (letras, números, '-', '_', '.', ':')", file=sys.stderr)
        return EXIT_ERROR
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact), dry_run=True)
    if not changes:
        print(f"Nenhuma tag '{old}'{'' if args.exact else ' (nem grafia parecida)'} em {inventory_path} — "
              f"nada alterado.")
        return EXIT_ERROR
    for c in changes:
        print(f"  ~ {c.where:<28} {', '.join(c.before)}  →  {', '.join(c.after) or '(sem tags)'}")
    total = f"{len(changes)} ponto(s) do inventário"
    if args.dry_run:
        print(f"Prévia: {total} mudariam (nada foi gravado).")
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(f"Atualizado: {inventory_path} — {total} " + (f"com '{new}'." if new else f"sem '{old}'."))
    if backup:
        print(f"Backup:     {backup}")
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
        print(f"ERRO: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.action == "list":
        devices = load_inventory(inventory_path)
        for j in jobs:
            n = len(filter_devices(devices, j.filters.get("device"), j.filters.get("site"), j.filters.get("role"),
                                   j.filters.get("tags"), j.filters.get("platform"), j.filters.get("credential")))
            print(f"{j.name:<22} {'ativa ' if j.enabled else 'DESATIVADA'}  {', '.join(j.modules):<28} "
                  f"{j.filter_text} ({n} equipamento(s))")
            for expr in j.cron:
                print(f"{'':<22}   quando: {expr}")
        print(f"\n{len(jobs)} tarefa(s) — {sched_path}")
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
            print("ERRO: informe as tarefas (ou --all)" + (f"; não existem: {', '.join(missing)}" if missing else "")
                  + f". Tarefas: {', '.join(j.name for j in jobs)}", file=sys.stderr)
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
            names = ", ".join(f"{b.get('job', '?')} (desde {str(b.get('since', ''))[11:16]})" for b in busy)
            print(f"\n... {_j.name}: as {lim.max_parallel} vaga(s) de execução simultânea estão ocupadas "
                  f"({names or 'outra execução'}); aguardando até {lim.queue_minutes:g} min na fila", flush=True)
        try:
            with jobslots.slot(state_dir, lim, j.name, on_wait=waiting) as vaga:
                if vaga:
                    print(f"\n{j.name}: vaga {vaga} de {lim.max_parallel} (general.schedule_max_parallel)",
                          flush=True)
                worst = _run_job(j, globals_, args, out_dir, slog, rid, started, worst)
        except jobslots.NoSlot as exc:
            print(f"\n{j.name}: PULADA — {exc}. Ajuste general.schedule_max_parallel / schedule_queue_minutes "
                  "ou os horários das agendas.", file=sys.stderr, flush=True)
            worst = max(worst, EXIT_ERROR)
            if slog and rid:
                with contextlib.suppress(OSError):
                    slog.skipped(rid, j.name, f"sem vaga: {exc}", started)
    print(f"\nAgendamento: {len(selected)} tarefa(s) concluída(s), pior código de saída {worst}")
    return worst


def _run_job(j, globals_, args, out_dir, slog, rid, started, worst):
    """Roda os módulos de uma tarefa (já com a vaga ocupada) e grava o fim no log das agendas."""
    from datetime import datetime
    results = []
    for mod in j.modules:
        argv = globals_ + j.argv(mod) + (["--dry-run"] if args.dry_run else [])
        print(f"\n=== {j.name} · {mod} · {j.filter_text} — {datetime.now():%d/%m/%Y %H:%M:%S}", flush=True)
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
        for r in [head, *rows]:
            print("  ".join(str(v).ljust(width[i]) for i, v in enumerate(r)).rstrip())
    flt = _filter_text(args)
    print(f"\n{len(rows)} equipamento(s)" + (f" com os filtros {flt}" if flt else "") + f" — {inventory_path}")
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
        print(f"[OK]  known_hosts: os {len(devices)} equipamentos do inventário têm host key conhecida")
        return
    files = ", ".join(str(f) for f in used) or "nenhum arquivo encontrado"
    print(f"[AVISO] {len(missing)} de {len(devices)} equipamentos sem host key no known_hosts ({files}) — "
          f"a coleta neles falha com 'Host key desconhecida':")
    for d in missing[:KNOWN_HOSTS_LIST_MAX]:
        via = (f"  (via jump host {d.jump_host}: aceita na coleta se o jump host já conhecer a chave)"
               if getattr(d, "jump_host", "") else "")
        print(f"        {d.name:<24} {host_lookup_key(d)}{via}")
    if len(missing) > KNOWN_HOSTS_LIST_MAX:
        print(f"        ... e mais {len(missing) - KNOWN_HOSTS_LIST_MAX}")
    print("        Adicione (confira as fingerprints): scripts/add_known_hosts.sh -i"
          + (f" {filters}" if filters else "") + "   (gera a lista do inventário e adiciona)")
    print("        (usa ssh-keyscan e, nos equipamentos que só aceitam SHA-1, o ssh com esses algoritmos)")


def cmd_check_config(args) -> int:
    settings_path, inventory_path = _paths(args)
    ok = True
    settings = load_settings(settings_path)
    print(f"[OK]  settings: {settings['_source']}")
    from .core.settings import identity
    ident = identity(settings)
    print(f"[OK]  identificação: {ident['header']}" + ("" if ident["organization"] else
          " (sem general.organization: noc-toolkit identity -i)"))
    from .core.settings import logo_check, logo_path
    lp = logo_path(settings)
    if lp is not None:
        why = logo_check(lp) if lp.is_file() else f"general.logo: {lp} não existe"
        print(f"[AVISO] {why} — os relatórios saem sem logotipo" if why else f"[OK]  logotipo: {lp}")
    from .core.settings import brand_colors as _bc, color_theme as _ct
    _c, _cw = _bc(settings)
    _th, _thw = _ct(settings)
    if _thw:
        print(f"[AVISO] {_thw} — usando o tema padrão")
    elif _th != "padrao":
        print(f"[OK]  tema de cores: {_th}")
    if _cw:
        print(f"[AVISO] {_cw} — usando a cor padrão")
    elif _c:
        print(f"[OK]  cor da empresa: {_c['color']}")
    from .web.firewall import parse_policy, policy_text
    fpol, fwarns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in fwarns:
        print(f"[AVISO] {w}")
    if not fwarns:
        sb = fpol["server"]["method"]
        print(f"[OK]  firewall do painel: {policy_text(fpol)}" + ("" if sb == "none" else f"; servidor: {sb}"))
    fp = logo_path(settings, "favicon")
    if fp is not None:
        why = logo_check(fp, "favicon") if fp.is_file() else f"general.favicon: {fp} não existe"
        print(f"[AVISO] {why} — a aba usa o logotipo" if why else f"[OK]  favicon: {fp}")
    import paramiko
    if int(paramiko.__version__.split(".")[0]) >= 5:
        print(f"[AVISO] paramiko {paramiko.__version__}: sem os algoritmos SSH com SHA-1 que equipamentos antigos "
              f"exigem (erro 'no acceptable kex algorithm') — rode 'pip install -e .' para voltar ao 4.x")
    else:
        print(f"[OK]  paramiko {paramiko.__version__} (aceita algoritmos SSH antigos com SHA-1)")
    devices = load_inventory(inventory_path)
    by_platform: dict[str, int] = {}
    for d in devices:
        by_platform[d.platform] = by_platform.get(d.platform, 0) + 1
    print(f"[OK]  inventário: {inventory_path} — {len(devices)} equipamentos "
          f"({', '.join(f'{k}: {v}' for k, v in sorted(by_platform.items()))})")
    _check_tags(devices)
    per_profile = {p: sum(1 for d in devices if d.credential == p) for p in {d.credential for d in devices}}
    for profile in sorted(per_profile):
        cfg = settings["credentials"].get(profile)
        if cfg is None:
            import difflib
            near = difflib.get_close_matches(profile, list(settings["credentials"]), n=1, cutoff=0.6)
            print(f"[ERRO] perfil '{profile}' usado no inventário ({per_profile[profile]} equipamento(s)) não existe "
                  f"em settings.yaml" + (f" — seria '{near[0]}'?" if near else ""))
            ok = False
            continue
        user_ok = bool(os.environ.get(cfg.get("username_env", "")) or cfg.get("username"))
        pass_ok = bool(os.environ.get(cfg.get("password_env", "")) or cfg.get("key_file"))
        status = "OK " if user_ok and pass_ok else "AVISO"
        en = ""
        if cfg.get("enable_password_env"):
            en_ok = bool(os.environ.get(str(cfg["enable_password_env"])))
            en = (", senha de enable definida" if en_ok else
                  f", senha de enable em branco ({cfg['enable_password_env']} não definida)")
            status = status if en_ok else "AVISO"
        elif str(cfg.get("enable_password", "")).lower() == "login":
            en = ", senha de enable = a do login"
        else:
            en = ", senha de enable em branco"
        print(f"[{status}] perfil '{profile}' ({per_profile[profile]} equipamento(s)): "
              f"usuário {'definido' if user_ok else 'ausente'}, "
              f"senha/chave {'definida' if pass_ok else 'ausente (keyring ou prompt será usado)'}{en}")
    for profile in sorted(set(settings["credentials"]) - set(per_profile)):
        print(f"[INFO] perfil '{profile}' definido em settings.yaml e não usado no inventário")
    from .core import jumphost as _jh
    _jprobs = _jh.problems(settings, devices)
    for pr in _jprobs:
        print(f"[ERRO] {pr}")
    ok = ok and not _jprobs
    for jn, js in sorted(_jh.specs(settings).items()):
        n = sum(1 for d in devices if d.jump_host == jn)
        print(f"[OK]  jump host '{jn}': {js.host}:{js.port}, perfil {js.credential}, {n} equipamento(s)"
              + (f", caminho {_jh.chain_text(jn, settings)}" if js.via else "")
              + ("" if js.learn_host_keys else ", sem aprender chaves pelo jump host"))
    sel = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
    flt = _filter_text(args)
    if flt:
        print(f"[OK]  filtros {flt}: {len(sel)} de {len(devices)} equipamentos na verificação de host keys")
        if not sel:
            print("[AVISO] nenhum equipamento com esses filtros")
    ssh = settings["ssh"]
    if ssh.get("strict_host_key_checking", True):
        kh = Path(ssh.get("known_hosts_file", "~/.ssh/known_hosts")).expanduser()
        print(f"[{'OK ' if kh.exists() else 'AVISO'}] verificação de host key ativa — known_hosts: {kh}"
              f"{'' if kh.exists() else ' (não existe)'}")
        if sel:
            # o script aceita -t e -c (os outros filtros ficam só aqui)
            script_flt = " ".join([f"-t {t}" for t in args.tag or []] + [f"-c {c}" for c in args.credential or []])
            _check_known_hosts(sel, ssh, script_flt)
    else:
        print("[AVISO] strict_host_key_checking desativado: vulnerável a MITM")
    if getattr(args, "write_missing", None):
        from .core.sshinfo import missing_host_keys, write_missing_list

        missing, _unused = missing_host_keys(sel, ssh)
        path = write_missing_list(missing, Path(args.write_missing), inventory_path,
                                  filters=flt)
        print(f"[OK]  {len(missing)} equipamentos sem host key gravados em {path}"
              + (" — rode scripts/add_known_hosts.sh" if missing else ""))
    return EXIT_OK if ok else EXIT_ERROR


def cmd_keyring_set(args) -> int:
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    cfg = settings["credentials"].get(args.profile)
    if cfg is None:
        raise ConfigError(f"Perfil '{args.profile}' não existe em settings.yaml")
    username = os.environ.get(cfg.get("username_env", ""), "") or cfg.get("username") or input("Usuário: ").strip()
    p1 = getpass.getpass(f"Senha para {username} [{args.profile}]: ")
    p2 = getpass.getpass("Confirme a senha: ")
    if not p1 or p1 != p2:
        print("Senhas vazias ou diferentes.", file=sys.stderr)
        return EXIT_ERROR
    keyring_set(args.profile, username, p1)
    print(f"Senha gravada no keyring (serviço 'noc-toolkit', conta '{args.profile}:{username}').")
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
        print("Nenhum equipamento corresponde aos filtros.", file=sys.stderr)
        return EXIT_ERROR

    if args.dry_run:
        print(f"{len(devices)} alvo(s) para '{module.title}':")
        for d in devices:
            from .core import savedconfig
            cmds = "; ".join(module.commands_for(d, settings)
                             + ([savedconfig.COMMAND] if savedconfig.applies(d, settings) else []))
            addr = d.host if d.port == 22 else f"{d.host}:{d.port}"
            print(f"  {d.name:<24} {addr:<22} {d.platform_label:<14} cred={d.credential:<10} {cmds}")
        if type(module).followup_commands is not BaseModule.followup_commands:
            print("  (+ 2ª rodada durante a coleta: comandos por porta/PON descobertas nas saídas acima)")
        return EXIT_OK

    if not args.demo:
        for profile in sorted({d.credential for d in devices}):
            credentials[profile] = resolve_credential(profile, settings)
            log.info("Credencial '%s' carregada via %s", profile, credentials[profile].source)

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    store = None
    if not args.demo and not args.no_history:
        store = HistoryStore(Path(general.get("state_dir", "state")).expanduser() / "history.json",
                             group=general.get("state_group"))
    state = (store.module_state(module.name) if store else
             module.demo_state(run.started_at) if args.demo else None)
    module.post_run(run, settings, state)

    from .core import marks as _marks
    html_target = report_path(output_dir, run, "html")
    try:
        mk = _marks.store_for(settings).apply(run, html_target.name)
    except OSError as exc:
        log.warning("Tratativas não aplicadas (state/tratativas.json): %s", exc)
    else:
        if not args.quiet and any(mk.values()):
            print(f"Tratativas: {mk['ignored']} ignorado(s), {mk['severity']} com criticidade alterada, "
                  f"{mk['validated']} resolvido(s) validado(s), {mk['not_validated']} não validado(s)",
                  file=sys.stderr)

    if store:
        n = store.apply(module, run)
        store.record_run(module, run, module.summarize(run))
        store.record_metrics(module, run)
        store.save()
        if n and not args.quiet:
            print(f"Histórico: {n} mudança(s) desde a última verificação", file=sys.stderr)

    from .core import descsuggest, savedconfig
    desc_path = descsuggest.write(module, run, settings, html_target)
    html = render_html(module, run, settings, include_raw=args.include_raw,
                       extra={"desc_file": desc_path.name if desc_path else None})
    html_path = write_html(html, html_target)
    _precache_totals(html_path, settings)
    print(f"\nRelatório: {html_path.resolve()}")
    if desc_path:
        print(f"Comandos de descrição sugeridos: {desc_path.resolve()}")
    if module.name in savedconfig.REPORT_MODULES:
        unsaved = savedconfig.write_unsaved_report(run, settings, output_dir, source=html_path.name)
        if unsaved:
            print(f"Config não salva: {unsaved.resolve()}")
    if args.json:
        json_path = write_json(run, report_path(output_dir, run, "json"), include_raw=args.include_raw)
        print(f"JSON:      {json_path.resolve()}")
    pdf_failed = False
    if getattr(args, "pdf", False) or getattr(args, "pdf_only_problems", False) or getattr(args, "pdf_title", None):
        from .core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if getattr(args, "pdf_title", None) else None
            pdf = html_to_pdf(html, html_path.with_suffix(".pdf"), settings, title=title,
                              only_problems=bool(getattr(args, "pdf_only_problems", False)))
            print(f"PDF:       {pdf.resolve()}")
        except PdfError as exc:
            print(f"ERRO no PDF: {exc}", file=sys.stderr)
            pdf_failed = True

    print(f"Resumo: {module.summary_line(module.summarize(run))}")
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
            print("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário.", file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print("Nenhum equipamento corresponde aos filtros.", file=sys.stderr)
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
        print(f"\n{r.device.name}: {len(found)} peers ({en} enabled, {len(found) - en} disabled; "
              f"disabled = sem conexão há mais de {days} dias)")
        for d in found:
            vrf = "" if d.vrf == "default" else f" vrf {d.vrf}"
            afi = ",".join(d.afis) or "AF?"
            print(f"  {d.status:<8} {d.address:<28} AS{d.remote_as:<8} {afi:<20}{vrf:<18} {d.reason}")

    for f in failed:
        print(f"\nFALHA {f} — equipamento não atualizado", file=sys.stderr)
    if not results:
        return EXIT_ERROR

    if args.demo:
        print("\n--- YAML gerado (demo, nada foi gravado) ---")
        for name, found in results.items():
            print(render_snippet(name, found))
        return EXIT_OK

    reports, backup, _unused = update_inventory(inventory_path, results, backup=not args.no_backup,
                                          dry_run=args.dry_run)
    for rep in reports:
        print(f"\n[{rep.device}] adicionados: {len(rep.added)} · atualizados: {len(rep.updated)} · "
              f"mudança de status: {len(rep.status_changed)}")
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(f"   = {line} (pin_status: mantido)")
        for line in rep.not_found:
            print(f"   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)")
    if args.dry_run:
        print("\n--dry-run: nenhuma alteração gravada.")
    else:
        print(f"\nInventário atualizado: {inventory_path}" + (f" (backup: {backup.name})" if backup else ""))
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
            print("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário.", file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print("Nenhum equipamento corresponde aos filtros.", file=sys.stderr)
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
                print(f"  {label.strip():<7} {len(items):>3} item(ns){f' ({dis} disabled)' if dis else ''}")
    for f in failed:
        print(f"\nFALHA {f} — equipamento não atualizado", file=sys.stderr)
    if not found_by_dev:
        return EXIT_ERROR

    if args.demo:
        from ruamel.yaml.comments import CommentedMap

        nodes = []
        for name, found in found_by_dev.items():
            node = CommentedMap(name=name)
            apply_to_device(node, found, MergeReport(name))
            nodes.append(node)
        print("\n--- YAML gerado (demo, nada foi gravado) ---")
        print(dump_snippet(nodes))
        return EXIT_OK

    def mutate(data):
        devs = {str(d.get("name")): d for d in data.get("devices") or []}
        reports = []
        for name, found in found_by_dev.items():
            if name not in devs:
                raise KeyError(f"Equipamento '{name}' não existe em {inventory_path}")
            rep = MergeReport(name)
            apply_to_device(devs[name], found, rep)
            reports.append(rep)
        return reports

    reports, backup, _unused = edit_inventory(inventory_path, mutate, backup=not args.no_backup, dry_run=args.dry_run)
    for rep in reports:
        print(f"\n[{rep.device}] adicionados: {len(rep.added)} · atualizados: {len(rep.updated)} · "
              f"mudança de status: {len(rep.status_changed)}")
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(f"   = {line} (pin_status: mantido)")
        for line in rep.not_found:
            print(f"   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)")
    if args.dry_run:
        print("\n--dry-run: nenhuma alteração gravada.")
    else:
        print(f"\nInventário atualizado: {inventory_path}" + (f" (backup: {backup.name})" if backup else ""))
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
        print("Datas devem estar no formato AAAA-MM-DD.", file=sys.stderr)
        return EXIT_ERROR
    if since > until:
        print("--since posterior a --until.", file=sys.stderr)
        return EXIT_ERROR
    events = demo_events(until) if args.demo else load_events(events_path)
    from .core.settings import module_settings
    scfg = module_settings(settings, "system", REGISTRY["system"].default_settings)
    peak_limit = scfg.get("cpu_peak_threshold")
    peak_limit = float(scfg["cpu_critical"] if peak_limit in (None, "") else peak_limit)
    ex = build(events, since, until, args.module, cpu_peak_limit=peak_limit)
    html = render(ex, settings, events_path, bool(events), args.demo)
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"executivo_quedas_{since:%Y%m%d}-{until:%Y%m%d}_{stamp}{'_DEMO' if args.demo else ''}"
    html_path = write_html(html, output_dir / f"{name}.html")
    print(f"Relatório: {html_path.resolve()}")
    if args.json:
        from .core.report import _secure_write
        payload = dataclasses.asdict(ex)
        _secure_write(output_dir / f"{name}.json", json.dumps(payload, default=str, ensure_ascii=False, indent=2))
        print(f"JSON:      {(output_dir / f'{name}.json').resolve()}")
    if args.pdf or args.pdf_title:
        from .core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if args.pdf_title else None
            pdf = html_to_pdf(html, output_dir / f"{name}.pdf", settings, title=title)
            print(f"PDF:       {pdf.resolve()}")
        except PdfError as exc:
            print(f"ERRO no PDF: {exc}", file=sys.stderr)
            return EXIT_ERROR
    prev = "" if ex.previous_total is None else f" (período anterior: {ex.previous_total})"
    print(f"Resumo: {ex.total_quedas} quedas{prev} · {ex.objetos_afetados} objetos · "
          f"{ex.equipamentos_afetados} equipamentos · {len(ex.recurrent)} reincidentes · {ex.execucoes} verificações")
    if not events:
        print(f"Aviso: nenhum evento em {events_path}. Rode as verificações (sem --no-history) para alimentar o "
              f"relatório, ou use --demo.", file=sys.stderr)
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
        print("ERRO: --days deve ser ≥ 1", file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    res = archive(folder, days, dry_run=args.dry_run)
    for month, m in sorted(res.months.items()):
        print(f"  {month}: {m['files']} arquivo(s){' seriam' if args.dry_run else ''} arquivado(s), "
              f"{m['reports']} relatório(s) no resumo, {size_label(m['bytes'])}")
    verb = "seriam arquivados" if args.dry_run else "arquivados"
    print(f"{folder}: {res.files} arquivo(s) {verb} em {len(res.months)} mês(es) — relatórios com mais de {days} "
          f"dia(s) → {folder / 'arquivo'}")
    for e in res.errors:
        print(f"  ERRO: {e}", file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK


def cmd_cleanup(args) -> int:
    from .core.cleanup import cleanup, size_label

    settings_path, _unused = _paths(args)
    general = load_settings(settings_path)["general"]
    keep = args.keep_days if args.keep_days is not None else int(general.get("keep_days") or 90)
    demo = args.demo_days if args.demo_days is not None else general.get("keep_demo_days")
    if keep < 1 or (demo is not None and int(demo) < 0):
        print("ERRO: --keep-days deve ser ≥ 1 e --demo-days ≥ 0", file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    arch_days = int(general.get("archive_after_days") or 0)
    if arch_days and not args.no_archive:
        # antes de apagar: o que já passou do prazo do arquivo vai para o arquivo mensal (Totais mantêm o histórico)
        from .core.archive import archive
        ar = archive(folder, min(arch_days, keep), dry_run=args.dry_run)
        if ar.files:
            print(f"{folder}: {ar.files} arquivo(s) {'seriam ' if args.dry_run else ''}arquivado(s) em "
                  f"{folder / 'arquivo'} antes da limpeza ({len(ar.months)} mês(es))")
        for e in ar.errors:
            print(f"  ERRO no arquivo mensal: {e}", file=sys.stderr)
    res = cleanup(folder, keep, None if demo is None else int(demo), dry_run=args.dry_run)
    verb = "seriam apagados" if args.dry_run else "apagados"
    for p in [] if args.quiet else res.removed:
        print(f"  {'(simulação) ' if args.dry_run else ''}{p.name}")
    print(f"{folder}: {len(res.removed)} arquivo(s) {verb} ({size_label(res.freed)}), {res.kept} mantido(s) "
          f"— últimos {keep} dia(s){'' if demo is None else f', demonstrações {demo} dia(s)'}")
    for e in res.errors:
        print(f"  ERRO: {e}", file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK


def cmd_inventory_import(args) -> int:
    from .core.inventory_import import apply_entries, ensure_inventory, parse_txt
    from .core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    src = Path(args.file).expanduser()
    if not src.is_file():
        print(f"ERRO: arquivo não encontrado: {src}", file=sys.stderr)
        return EXIT_ERROR
    if not 1 <= args.default_port <= 65535:
        print("ERRO: --default-port deve estar entre 1 e 65535", file=sys.stderr)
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
            print(f"ERRO: --columns: coluna desconhecida {exc} — use {', '.join(v for k, v in COLUMN_LABELS.items() if k)}"
                  " ou '-'", file=sys.stderr)
            return EXIT_ERROR
    try:
        text, encoding = read_source(src)
        if encoding != "UTF-8":
            print(f"{src}: lido como {encoding}" + (" (não é UTF-8)" if "xlsx" not in encoding else ""))
        _st = load_settings(_paths(args)[0])
        jumps = sorted((_st.get("jump_hosts") or {}).keys())
        from .core.jumphost import chain_errors
        res = parse_txt(text, args.default_port, delim, normalize_tags=not args.no_normalize_tags, columns=cols,
                        jump_hosts=jumps, default_jump=args.jump_host or "", jump_problems=chain_errors(_st))
    except ImportFileError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return EXIT_ERROR
    shown = {";": "ponto e vírgula", ",": "vírgula", "|": "barra vertical", "\t": "tabulação", " ": "espaços"}
    print(f"{src}: {len(res.entries)} equipamento(s) válido(s) · separador: {shown.get(res.delimiter, res.delimiter)}"
          f"{' · com cabeçalho' if res.header else ''}")
    for w in res.warnings:
        print(f"  aviso: {w}")
    for e in res.errors:
        print(f"  ERRO: {e}", file=sys.stderr)
    if res.errors and not args.skip_invalid:
        print(f"{len(res.errors)} linha(s) com erro: nada foi gravado (corrija ou use --skip-invalid).", file=sys.stderr)
        return EXIT_ERROR
    if not res.entries:
        print("Nenhum equipamento para importar.", file=sys.stderr)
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
            print(f"ERRO: --map-tag: {exc}", file=sys.stderr)
            return EXIT_ERROR
        missing = [b for b in tmap.values() if b not in existing]
        if missing:
            print(f"ERRO: --map-tag: a tag de destino não existe no inventário: {', '.join(missing)}", file=sys.stderr)
            return EXIT_ERROR
        used = apply_tag_map(res.entries, tmap)
        for a, b in tmap.items():
            print(f"  tag trocada: {a} → {b} em {used.get(a, 0)} equipamento(s) (só nesta importação)")
    nt = new_tags(res.entries, existing)
    if nt:
        print("Tags novas (serão criadas): " + ", ".join(
            f"{t['tag']} ({t['count']})" + (f" ≈ já existe {t['similar']}" if t["similar"] else "") for t in nt))
        sims = [t for t in nt if t["similar"]]
        if sims:
            print("  Parecidas com tags existentes? Para usar a existente: "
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
        print(f"  + {name:<24} {addr:<22} {e.platform:<18} grupo={e.group or '—'} site={e.site or '—'}"
              + (f" tags={','.join(e.tags)}" if e.tags else "") + (f" credencial={e.credential}" if e.credential else "")
              + (f" jump_host={e.jump_host}" if e.jump_host else ""))
    for name, changes in rep.updated:
        print(f"  ~ {name:<24} " + "; ".join(changes))
    if rep.unchanged:
        print(f"  = {len(rep.unchanged)} sem alteração")
    if rep.skipped:
        print(f"  · {len(rep.skipped)} já cadastrado(s), mantido(s) (--only-new): {', '.join(rep.skipped)}")
    if rep.not_found:
        print(f"  ! {len(rep.not_found)} não cadastrado(s) — linha só com o nome serve para marcar quem já existe; "
              f"inclua ip e plataforma para cadastrar: {', '.join(rep.not_found)}", file=sys.stderr)
    for g in rep.groups_created:
        print(f"  grupo novo '{g}' criado em groups (role: {g}, tags: [{g}]) — ajuste se necessário")
    summary = (f"{len(rep.added)} adicionado(s), {len(rep.updated)} atualizado(s), {len(rep.unchanged)} sem alteração"
               + (f", {len(rep.not_found)} não cadastrado(s)" if rep.not_found else "")
               + (f", {len(res.errors)} linha(s) ignorada(s) por erro" if res.errors else ""))
    if args.dry_run:
        print("\n--- devices.yaml (prévia, nada foi gravado) ---")
        print(text_out)
        print(f"Prévia: {summary}")
        return EXIT_OK
    load_inventory(inventory_path)   # valida o resultado com o mesmo carregador usado nas verificações
    print(f"{'Criado' if created else 'Atualizado'}: {inventory_path} — {summary}")
    if backup:
        print(f"Backup:     {backup}")
    names = [*rep.added, *[n for n, _unused in rep.updated]]
    if names and not args.no_hostkeys:
        _auto_hostkeys(args, names, "importação")
    return EXIT_OK


def _auto_hostkeys(args, names: list[str] | None, reason: str) -> None:
    """Depois de importar/restaurar: grava as host keys que faltam e alerta as trocadas (ssh.auto_hostkeys)."""
    import argparse as _ap
    settings_path, _unused = _paths(args)
    if not load_settings(settings_path)["ssh"].get("auto_hostkeys", True):
        return
    print(f"\nHost keys SSH ({reason}) — desligue com ssh.auto_hostkeys: false ou --no-hostkeys:")
    ns = _ap.Namespace(**{**vars(args), "action": "scan", "device": names, "site": None, "role": None, "tag": None,
                          "platform": None, "credential": None, "no_add": False, "workers": 10, "timeout": 8,
                          "fingerprint": None})
    try:
        cmd_hostkeys(ns)
    except Exception as exc:  # noqa: BLE001 — a importação/restauração já foi feita; só avisa
        print(f"AVISO: verificação de host keys não concluída: {exc} — rode 'noc-toolkit hostkeys scan'",
              file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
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
        parser.error(f"--lang: idioma desconhecido '{args.lang}' (disponíveis: {', '.join(i18n.available())})")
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
        print(f"ERRO de configuração: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyError as exc:
        print(f"ERRO: {exc.args[0]}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.", file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:  # saída encadeada com head/less e fechada antes do fim
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
