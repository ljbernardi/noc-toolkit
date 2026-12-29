"""Rótulos legíveis das ações da auditoria (aba Alterações no painel), no idioma de quem vê.

O ``logs/web-audit.log`` grava a ação como chave fixa (``backup-gerado``, ``login-falhou``...) e continua assim: o
encadeamento SHA-256 e a assinatura HMAC dependem do texto gravado. Aqui cada chave ganha um rótulo, traduzido na hora
de mostrar. Chave sem rótulo (ação nova ainda não listada) aparece com os hifens trocados por espaço.
"""
from __future__ import annotations

from ..core.i18n import N_, gettext as _

LABELS: dict[str, str] = {
    # acesso
    "login": N_("Login"),
    "logout": N_("Saída do painel"),
    "login-falhou": N_("Login falhou"),
    "2fa-falhou": N_("Código 2FA incorreto"),
    "2fa-ativado": N_("Verificação em duas etapas ativada"),
    "2fa-desativado": N_("Verificação em duas etapas desativada"),
    "reautenticacao-falhou": N_("Confirmação de senha falhou"),
    "reautenticacao-bloqueada": N_("Confirmação de senha bloqueada"),
    "senha-propria": N_("Troca da própria senha"),
    "sessoes-encerradas": N_("Outras sessões encerradas"),
    "chave-sessao-rotacionada": N_("Chave de sessão trocada (rotação automática)"),
    "chave-sessao-trocada": N_("Chave de sessão trocada"),
    "limite-requisicoes": N_("Limite de requisições atingido"),
    "idioma-usuario": N_("Idioma do usuário"),
    "tema-usuario": N_("Tema do usuário"),
    # usuários e grupos
    "usuario-novo": N_("Usuário criado"),
    "usuario-senha": N_("Senha de usuário redefinida"),
    "usuario-perfil": N_("Perfil de usuário alterado"),
    "usuario-grupos": N_("Grupos do usuário alterados"),
    "usuario-2fa": N_("2FA do usuário redefinido"),
    "usuario-2fa-ativar": N_("2FA ativado para o usuário"),
    "usuario-2fa-desativar": N_("2FA desativado para o usuário"),
    "usuario-apagar": N_("Usuário apagado"),
    "grupo-salvar": N_("Grupo salvo"),
    "grupo-apagar": N_("Grupo apagado"),
    # coletas, relatórios e tratativas
    "coleta": N_("Coleta iniciada"),
    "executivo": N_("Relatório executivo gerado"),
    "pdf": N_("PDF gerado"),
    "manual-pdf": N_("PDF do manual gerado"),
    "exportar-problemas": N_("Problemas exportados"),
    "exportar-totais": N_("Totais exportados"),
    "totais-cache-limpo": N_("Cache dos totais limpo"),
    "relatorios-arquivados": N_("Relatórios arquivados (mensal)"),
    "baixar-arquivo-mensal": N_("Arquivo mensal baixado"),
    "tratativa": N_("Tratativa marcada"),
    "tratativa-removida": N_("Tratativa removida"),
    "desempenho": N_("Desempenho alterado"),
    # inventário
    "equipamento-novo": N_("Equipamento adicionado"),
    "equipamento-editado": N_("Equipamento editado"),
    "equipamento-apagado": N_("Equipamento apagado"),
    "equipamento-limites": N_("Limites do equipamento alterados"),
    "equipamentos-lote": N_("Ação em lote nos equipamentos"),
    "importacao": N_("Importação de equipamentos"),
    "tags-renomear": N_("Tag renomeada"),
    "tags-remover": N_("Tag removida"),
    "tags-corrigir": N_("Tags juntadas corrigidas"),
    "falha-autenticacao-teste": N_("Teste de autenticação"),
    "ssh-sha1-liberar": N_("SHA-1 liberado nos equipamentos"),
    "ssh-sha1-remover": N_("Exceção de SHA-1 removida"),
    "ssh-sha1-global": N_("SHA-1 desligado nos demais"),
    "ssh-sha1-verificacao": N_("Verificação de SSH com SHA-1"),
    # credenciais e jump hosts
    "credencial-nova": N_("Perfil de credencial criado"),
    "credencial-usuario": N_("Usuário do perfil alterado"),
    "credencial-senha": N_("Senha do perfil alterada"),
    "credencial-senha-removida": N_("Senha do perfil removida"),
    "credencial-apagada": N_("Perfil de credencial apagado"),
    "credencial-teste": N_("Teste de login"),
    "credencial-chave-gerada": N_("Chave SSH gerada para o perfil"),
    "credencial-chave-definida": N_("Chave SSH definida no perfil"),
    "credencial-chave-removida": N_("Chave SSH removida do perfil"),
    "jump-host-novo": N_("Jump host criado"),
    "jump-host-editado": N_("Jump host editado"),
    "jump-host-apagado": N_("Jump host apagado"),
    "jump-host-teste": N_("Teste de jump host"),
    "jump-host-teste-caminho": N_("Teste do caminho de jump hosts"),
    "jump-host-confiar": N_("Chave do jump host confiada"),
    # host keys
    "hostkey-alerta": N_("Host key mudou (alerta)"),
    "hostkey-trocada": N_("Host key trocada"),
    "hostkey-troca-recusada": N_("Troca de host key recusada"),
    "hostkey-senha-incorreta": N_("Troca de host key: senha incorreta"),
    "hostkeys-gravadas": N_("Host keys gravadas"),
    "hostkeys-verificacao": N_("Verificação de host keys"),
    # configuração e agendas
    "identificacao": N_("Identificação da empresa alterada"),
    "configuracoes-sistema": N_("Configurações do sistema alteradas"),
    "configuracoes-restaurar": N_("Versão anterior das configurações restaurada"),
    "agenda-nova": N_("Agenda criada"),
    "agenda-editada": N_("Agenda editada"),
    "agenda-apagada": N_("Agenda apagada"),
    "agenda-rodada": N_("Agenda executada agora"),
    "agendas-limite": N_("Limite de agendas simultâneas alterado"),
    "cron-instalado": N_("Agendas instaladas no cron"),
    # chat com IA
    "ia-conversa": N_("Conversa com a IA iniciada"),
    "ia-gravar": N_("Chave de API de IA gravada"),
    "ia-remover": N_("Integração com IA removida"),
    "ia-padrao": N_("IA padrão do sistema alterada"),
    "ia-relatorios": N_("Acesso da IA aos relatórios alterado"),
    "ia-preferida": N_("IA preferida do usuário alterada"),
    "ia-arquivos": N_("Envio de arquivos para a IA alterado"),
    "ia-anexo": N_("Arquivo anexado no chat com IA"),
    # firewall
    "firewall-bloqueio": N_("IP bloqueado (automático)"),
    "firewall-bloqueio-manual": N_("IP bloqueado (manual)"),
    "firewall-desbloqueio": N_("IP desbloqueado"),
    "firewall-lista-branca-add": N_("Adicionado à lista branca"),
    "firewall-lista-branca-remove": N_("Removido da lista branca"),
    "firewall-paises-atualizado": N_("Redes dos países atualizadas"),
    "firewall-paises-falhou": N_("Atualização das redes dos países falhou"),
    "firewall-base-paises": N_("Base de países dos IPs atualizada"),
    # backup
    "backup-gerado": N_("Backup gerado"),
    "backup-falhou": N_("Backup falhou"),
    "backup-baixado": N_("Backup baixado"),
    "backup-apagado": N_("Backup apagado"),
    "backup-restaurado": N_("Backup restaurado"),
    "backup-restauracao-falhou": N_("Restauração de backup falhou"),
    "backup-senha-incorreta": N_("Backup: senha incorreta"),
    "backup-enviado": N_("Backup enviado"),
    "backup-enviado-externo": N_("Backup enviado ao servidor externo"),
    "backup-envio-externo-falhou": N_("Envio ao servidor externo falhou"),
    "backup-automatico": N_("Backup automático"),
    "backup-automatico-falhou": N_("Backup automático falhou"),
    "backup-automatico-config": N_("Backup automático configurado"),
    "backup-externo-config": N_("Servidor externo de backup configurado"),
    "backup-externo-teste": N_("Teste do servidor externo de backup"),
    "backup-externo-confiar": N_("Chave do servidor de backup confiada"),
    "backup-externo-confiar-certificado": N_("Certificado do servidor de backup confiado"),
    "backup-externo-baixado": N_("Backup baixado do servidor externo"),
    "backup-externo-baixar-falhou": N_("Download do servidor externo falhou"),
    "backup-externo-recusado": N_("Backup do servidor externo recusado"),
    "restaurar-externo": N_("Restauração a partir do servidor externo"),
    "backup-cifra-senha": N_("Senha de criptografia dos backups definida"),
    "backup-cifra-local": N_("Criptografia dos backups locais alterada"),
    "backup-recifrado": N_("Backups recifrados"),
    "backup-teste-restauracao": N_("Teste de restauração"),
    "backup-teste-restauracao-config": N_("Teste de restauração configurado"),
    "backup-alarme-reconhecido": N_("Alarme de backup reconhecido"),
    # downloads dos logs
    "logs-baixar": N_("Logs de execução baixados"),
    "logs-exportar": N_("Logs de execução exportados"),
    "auditoria-baixar": N_("Log de auditoria baixado"),
    "auditoria-exportar": N_("Log de auditoria exportado"),
}


def label(action: str | None) -> str:
    """Rótulo no idioma atual; chave desconhecida vira texto com espaços (``nova-acao`` → ``nova acao``)."""
    if not action:
        return "—"
    text = LABELS.get(action)
    return _(text) if text else action.replace("-", " ")
