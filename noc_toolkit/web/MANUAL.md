# Manual de operação

Guia de uso do NOC Automation Toolkit no dia a dia: o que fazer em cada tela do painel e os comandos de linha mais usados. Instalação e referência completa das opções ficam no `README.md` e em `docs/COMANDOS.md`.

## Sumário

1. [Acesso ao painel](#1-acesso-ao-painel)
2. [Rotina do turno](#2-rotina-do-turno)
3. [Rede: última leitura e totais](#3-rede-última-leitura-e-totais)
4. [Relatórios](#4-relatórios)
5. [Tratativas](#5-tratativas)
6. [Rodar uma coleta](#6-rodar-uma-coleta)
7. [Relatório executivo](#7-relatório-executivo)
8. [Equipamentos e tags](#8-equipamentos-e-tags)
9. [Credenciais e jump hosts](#9-credenciais-e-jump-hosts)
10. [Host keys e falhas de autenticação](#10-host-keys-e-falhas-de-autenticação)
11. [Agendamentos](#11-agendamentos)
12. [Administração](#12-administração)
13. [Linha de comando](#13-linha-de-comando)
14. [Problemas comuns](#14-problemas-comuns)
15. [Onde fica cada arquivo](#15-onde-fica-cada-arquivo)
16. [Chat com IA](#16-chat-com-ia)

## 1. Acesso ao painel

Entre com usuário e senha. Se a conta tiver verificação em duas etapas (2FA), o painel pede o código de 6 dígitos do aplicativo (Google Authenticator, Authy, Microsoft Authenticator ou FreeOTP). No primeiro acesso com 2FA exigido, o painel mostra o QR code para cadastrar o aplicativo e 8 códigos de recuperação; guarde os códigos fora do computador.

Há dois perfis:

| Perfil | O que faz |
|---|---|
| Leitura | Vê relatórios, totais, tratativas e o relatório executivo dos módulos liberados. Não altera nada e não vê as telas de configuração (credenciais, jump hosts, host keys, sistema, desempenho, identificação). |
| Acesso total | Tudo da leitura, mais coletas, equipamentos, credenciais, agendas, usuários, backup, firewall e auditoria. |

Grupos (Configurações → Grupos) liberam módulos específicos para usuários de leitura, inclusive a permissão de executar coletas.

Em **Minha conta** (clique no seu nome, no topo) você troca a senha, ativa o 2FA, escolhe o **idioma** e o tema de cores e vê as **sessões abertas** da sua conta, com **Encerrar as outras sessões** (use se esqueceu o painel aberto em outro computador). **Sair** encerra a sessão no servidor na hora. Cada função do painel tem um limite de pedidos por minuto: a mensagem "muitos pedidos para esta função" diz quantos segundos esperar (ajuste em `web.rate_limit`). O botão **Tema automático/claro/escuro** troca o modo de cor e **Modo TV** abre a visão para a tela de parede do NOC.

Idioma: o painel está em português (Brasil) e inglês. Cada usuário escolhe o seu em **Minha conta → Idioma**; na tela de login, os links no rodapé trocam o idioma e, sem escolha, vale o do navegador. Quem não escolheu usa o padrão do sistema (`general.language` no `config/settings.yaml`). Os relatórios são gravados no padrão do sistema e, abertos no painel, aparecem no seu idioma, com as descrições dos problemas traduzidas (o arquivo baixado e o PDF ficam no idioma em que o relatório foi gerado); numa agenda, o campo **Idioma dos relatórios** troca o idioma só daquela tarefa. As datas seguem o idioma do usuário (painel) ou do relatório.

Ajuda no painel: o botão **?** ao lado do título de cada tela abre a seção deste manual sobre ela. No menu **Manual**, o campo de busca mostra só as seções com todas as palavras digitadas (Enter vai para a primeira ocorrência, Esc limpa) e **Exportar PDF** baixa o manual inteiro para impressão ou treinamento.

O link **Sobre**, no rodapé de cada tela, mostra a versão instalada, o autor do projeto, a licença e o endereço do código-fonte.

Perdeu o celular do 2FA: peça a um administrador **Redefinir 2FA** em Configurações → Usuários. Você cadastra o aplicativo de novo no próximo login.

## 2. Rotina do turno

1. Abra **Rede** (a tela inicial) e veja os avisos do topo (host key trocada, agenda que não rodou, falhas de autenticação). Eles têm prioridade.
2. Na aba **Última leitura**, percorra a matriz: vermelho é crítico, amarelo é alerta e preto é equipamento sem leitura. A bolinha na célula indica leitura com mais de 24 h, sinal de agenda parada.
3. Clique na célula para ver os problemas ao lado. Para trabalhar por tag ou módulo, abra **Relatórios** e use a lista "Problemas da última leitura".
4. Para cada problema tratado, use **Tratar** no painel lateral ou **Tratar ▾** no relatório (resolvido, ignorar ou alterar criticidade). Veja a seção 5.
5. Se houver equipamento em **Falhas de autenticação**, teste de novo depois de corrigir a credencial (seção 10).
6. Precisou confirmar uma correção na hora: use **Coletar só este equipamento** no painel lateral, ou a tela Coletas (seção 6).

## 3. Rede: última leitura e totais

A tela inicial tem duas abas.

**Última leitura** mostra uma matriz com um equipamento por linha e um protocolo por coluna, montada com a última leitura de cada equipamento. OLT, BNG e CGNAT têm tabelas próprias.

| Célula | Significado |
|---|---|
| Vermelha | Há problema crítico |
| Amarela | Há alerta e nenhum crítico |
| Só o texto | Lida e sem problema |
| Preta, "sem leitura" | O SSH ou a coleta falhou |
| Só o contorno | Todos os problemas já foram tratados; aguarda a próxima coleta |
| Com bolinha | Leitura com mais de 24 h |
| Vazia | O módulo não leu esse equipamento |

Fração é sessão ativa sobre o total (11/14 em BGP: 11 de 14 estabelecidas). Número sozinho é quantidade de problemas. O campo de busca filtra por equipamento, site ou tag: `regiao` acha `regiao-sul` e `regiao-norte`, `#regiao-sul` traz só quem tem exatamente essa tag. **Só com problema** esconde as linhas normais.

Clique numa célula para abrir o painel lateral, com os problemas daquele equipamento naquele protocolo. Nele dá para **Tratar** cada problema, **Desfazer**, **Abrir relatório** no ponto do equipamento e **Coletar só este equipamento**: o andamento aparece ali mesmo e a matriz se atualiza no fim. Tratar e coletar dependem da mesma permissão das telas Tratativas e Coletas. O endereço da página guarda a célula aberta, então o link pode ser enviado a um colega.

Abaixo da matriz ficam a última execução de cada módulo, os relatórios por dia dos últimos 14 dias e as coletas recentes.

**Totais do servidor** soma todos os problemas (crítico e alerta) dos relatórios guardados, por tag, equipamento e módulo. Use o quadro **Filtros** para limitar por tags, período (últimos N dias) e situação. A leitura dos relatórios roda em segundo plano; se os números parecerem atrasados, um administrador pode usar **Ler os pendentes agora** em Configurações → Desempenho.

## 4. Relatórios

Menu **Relatórios**.

Todos os filtros ficam no quadro recolhido **Filtros e busca** (clique no título para abrir). Campos:

- Buscar: texto livre que procura também nas tags; `#tag` busca a tag exata.
- Tags, Equipamentos e Módulos: escolha um ou vários.
- De / até: período dos relatórios.

**Salvar este filtro** guarda a combinação para usar depois. O quadro **Problemas da última leitura** lista os problemas do relatório mais recente de cada módulo dentro do filtro, sem repetir o mesmo problema do mesmo equipamento. **⬇ PDF** exporta essa lista.

Clique num relatório para abri-lo. No relatório, cada ocorrência tem o botão **Tratar ▾**.

Relatórios com mais de 90 dias (padrão de `general.archive_after_days`) viram um arquivo mensal `.tar.gz` com resumo, listado em **Arquivo mensal** no fim da página.

## 5. Tratativas

Marque um problema pelo botão **Tratar** no painel lateral da tela Rede ou **Tratar ▾** no relatório aberto pelo painel. A marcação vale para o mesmo problema no mesmo equipamento e é aplicada na próxima execução do módulo.

| Marcação | Efeito na próxima execução |
|---|---|
| Resolvido | Se o problema sumiu, fica *validado*. Se continua, volta ao relatório como *Solução não validada*. |
| Ignorar | Sai da contagem e aparece no fim do relatório em *Problemas Suprimidos/Ignorados* até a marcação ser removida. |
| Alterar criticidade | Muda a criticidade só naquele equipamento; o relatório mostra ▲ ou ▼ e quem alterou. |

O menu **Tratativas** lista as marcações ativas e as não validadas; **Todas (histórico)** mostra também as encerradas. Use **Remover** para desfazer uma marcação.

## 6. Rodar uma coleta

Menu **Coletas** (acesso total ou grupo com permissão de executar).

1. Escolha o **Módulo**: bgp, ospf-mpls, system, environment, gpon, bng ou cgnat.
2. Selecione os alvos: Tags, Equipamentos (nomes), Função, Plataforma, Site ou Credencial. Sem filtro, roda em todos os equipamentos do módulo.
3. Clique em **Executar**. A tela acompanha o andamento e, ao terminar, mostra o link do relatório.

Os comandos enviados aos equipamentos são somente de leitura (`display`/`show`). O **Histórico** na mesma página lista as coletas anteriores.

Equipamento com erro de login entra em **Falhas de autenticação**. Timeout aparece no relatório e nos logs (Auditoria → Logs de execução).

O retorno separa os dois casos: **Falha de autenticação ... (sem acesso)** quer dizer que o login foi recusado e nenhum comando rodou. **Sem permissão** quer dizer que o login passou e o equipamento negou o comando: se negou só alguns, cada um vira ALERTA e o resto da coleta segue; se negou todos, o equipamento sai como crítico, com "Login aceito, mas sem permissão".

No módulo system, se o equipamento não terminar de enviar os logs, eles viram ALERTA e CPU, memória, disco e alarmes são verificados normalmente.

## 7. Relatório executivo

Menu **Equipamentos → Relatório executivo**. Junta quedas, retornos, picos de CPU, padronização de descrições e outros indicadores do período a partir do histórico das coletas.

1. Informe os dias do período e marque os módulos (nenhum marcado inclui todos).
2. Opcional: escreva um título para o topo do PDF.
3. Clique em **Gerar relatório executivo**. Os gerados ficam listados abaixo para baixar.

## 8. Equipamentos e tags

Menu **Equipamentos → Gestão de equipamentos**.

Para cadastrar um equipamento, clique em **+ Novo** e preencha Nome, Host (IP ou DNS) e Plataforma. Os demais campos são opcionais: porta, grupo, função (role), site/POP, credencial, jump host, tags e criticidade por item. A função define quais checagens cada módulo aplica (borda, core, pe, olt, bng, cgnat).

Para importar em lote, use **Importar TXT/CSV**. O arquivo pode ser TXT, CSV ou planilha .xlsx (só a primeira aba). Baixe o modelo em **Modelos: TXT · CSV**, preencha, envie e confira a **prévia** antes de **Importar agora**. A importação aceita a coluna `jump_host`; as linhas sem ela recebem o jump host escolhido na tela. Se o jump host tiver caminho inválido (`via` inexistente, laço ou mais de 5 saltos), a prévia avisa quais linhas são afetadas. O painel sugere a grafia de tags parecidas com as já existentes. A importação pode ser desfeita.

Ações em lote: marque os equipamentos na lista e use **Ação com os selecionados** (adicionar tag, remover tag, trocar credencial, vincular jump host ou apagar).

Limites por equipamento: em cada equipamento é possível ajustar os limites de alerta de um módulo só para ele.

Tags (menu **Equipamentos → Tags**): renomeie uma tag em todos os equipamentos, remova uma tag ou corrija tags juntadas num campo só (ex.: `a+b` ou `'a, b'` viram duas tags) e padronize as grafias.

Toda alteração no inventário gera backup do arquivo anterior e registro na Auditoria.

## 9. Credenciais e jump hosts

Menu **Configurações → Credenciais**. Um perfil de credencial reúne usuário SSH e senha (ou chave). As senhas ficam no `.env` do servidor ou no cofre (keyring), nunca no YAML, e o painel não mostra senha gravada.

1. Crie o perfil em **Novo perfil** (nome e usuário SSH).
2. Grave a senha em **Gravar senha** ou use uma chave: **Gerar chave ed25519** ou **Usar chave do servidor (caminho)**.
3. Clique em **Testar login**, escolha um equipamento e confira se o login passa antes de usar o perfil em massa.
4. Associe o perfil aos equipamentos (no cadastro ou pela ação em lote).

Use nos equipamentos um usuário só de leitura (README, seção 12).

Atenção com chave: vincule chave a um perfil só quando o usuário entra por chave em todos os equipamentos que usam esse perfil. O toolkit oferece a chave primeiro; se o equipamento recusar a chave e desconectar (acontece em alguns Huawei S), a senha não chega a ser tentada e o login falha com "chave ... recusada e conexão encerrada pelo equipamento; senha não tentada". Para quem entra por senha, crie um perfil separado, sem chave.

Menu **Configurações → Jump hosts**: cadastre o gateway SSH (nome, host, porta e credencial), clique em **Testar** e confirme a host key em **Confiar nesta chave**. Depois escolha o jump host no cadastro de cada equipamento ou na importação.

Quando um jump host só é alcançável a partir de outro, escolha o anterior em **Alcançado por** (até 5 jump hosts em sequência). O equipamento aponta só para o último; a coluna **Caminho** mostra a sequência completa. Teste e confie na chave de cada jump host do primeiro ao último. O botão **Testar caminho** confere a cadeia inteira de uma vez e mostra em qual salto parou (rede, host key ou login) e por quê.

## 10. Host keys e falhas de autenticação

**Host keys** (Equipamentos → Host Keys). O toolkit grava a chave SSH de cada equipamento no primeiro acesso e recusa a coleta se ela mudar, para evitar ataque de intermediário. Quando aparecer "Host key SSH trocada":

1. Confirme com a equipe se houve troca de equipamento, de supervisora ou reinstalação.
2. Se a troca for esperada, clique em **Aceitar a nova** (pede sua senha). Se não for, não aceite e investigue.

**Buscar as que faltam** grava as chaves dos equipamentos que ainda não têm, e **Verificar todos** confere todas.

**Falhas de autenticação** (Equipamentos → Falhas de autenticação) lista os equipamentos em que o login falhou na última coleta, sem repetição, com o perfil usado, a mensagem e quantas vezes falhou. Corrija a senha ou o perfil e clique em **Testar** ao lado do equipamento. **Testar todos** roda em segundo plano, um de cada vez, e a tela mostra o andamento. Quando o login passa, o equipamento sai da lista; ele também sai sozinho na próxima coleta que logar com sucesso.

**SSH com SHA-1** (Equipamentos → SSH com SHA-1, só administradores) lista os equipamentos que, na última coleta, ainda negociaram o SSH com algoritmos SHA-1 (ou recusaram a conexão sem eles), com o que foi negociado e se já têm a exceção `legacy_ssh: true`. Para desligar o SHA-1 sem perder acesso:

1. Clique em **Verificar todos os equipamentos agora** (ou `noc-toolkit ssh-sha1`): conecta só até a troca de chaves, sem login, e mostra quem precisa de SHA-1 de fato.
2. Marque os equipamentos da lista e clique em **Liberar SHA-1 nos marcados** (grava `legacy_ssh: true` no inventário).
3. Clique em **Desligar o SHA-1 nos demais** (grava `ssh.legacy_algorithms: false` no `config/settings.yaml`). Se ainda houver equipamento com SHA-1 sem a exceção, o painel avisa e só desliga marcando "desligar mesmo assim".

## 11. Agendamentos

Menu **Configurações → Agendamentos**. As agendas ficam no `config/schedule.yaml` e rodam pelo cron do servidor.

1. Crie a agenda: nome, módulos (rodam em sequência), alvos (tags, equipamentos, função, plataforma, site ou credencial), dias e horários.
2. Clique em **Instalar no cron**. A tela compara o esperado com o instalado.
3. Use **rodar agora** para testar a agenda.

**Execuções simultâneas** limita quantas agendas rodam ao mesmo tempo (0 = sem limite) e quanto tempo uma agenda espera na fila. Passado esse tempo, a execução fica como *pulada*. O mesmo ajuste vale em `config/settings.yaml`:

```yaml
general:
  schedule_max_parallel: 2
  schedule_queue_minutes: 30
```

**Logins simultâneos por perfil:** se o TACACS/RADIUS recusa a senha certa quando chegam muitos logins juntos, limite-os em **Configurações → Sistema → SSH** (0 = sem limite, o padrão) ou no `config/settings.yaml`. A conta soma todas as agendas, coletas e testes de login. Só o login espera; o resto da coleta não fica mais lento.

```yaml
ssh:
  max_logins_per_credential: 5
```

**Execuções das agendas** mostra o histórico com resultado (ok, alerta, erro, pulada) e o motivo. Agenda que deveria ter rodado e não rodou aparece como aviso na tela Rede.

## 12. Administração

Itens do menu Configurações visíveis só para acesso total.

| Tela | Uso |
|---|---|
| Usuários | Criar usuário (senha com no mínimo 10 caracteres), trocar perfil, redefinir senha, ativar/desativar 2FA, redefinir 2FA e incluir em grupos. Criar usuário, trocar perfil ou senha e desativar ou redefinir o 2FA pedem a sua senha do painel. |
| Grupos | Liberar módulos e a execução de coletas por grupo. **Exigir 2FA dos membros** obriga o 2FA de todos do grupo. Não dá para apagar o único grupo de um usuário de leitura: troque o grupo dele antes. |
| Identificação da Empresa | Nome do provedor, setor, logotipos (claro e escuro), favicon e tema de cores do painel, dos relatórios e do modo TV. |
| Desempenho | Conexões SSH simultâneas das coletas, threads do painel e processos de leitura dos Totais. |
| Sistema (settings.yaml) | Edita as opções do `config/settings.yaml` com prévia das mudanças e histórico de versões para restaurar. Campo em branco usa o padrão. |
| Backup | Duas abas. *Backup*: **Gerar backup agora**, backup automático local (diário ou semanal, horário e quantos manter; instala no cron) e envio automático para servidor externo por FTP/FTPS, SFTP, SCP ou Amazon S3 (com **Testar envio**; no FTPS o certificado é conferido, e um autoassinado é fixado com **Confiar neste certificado**), opcionalmente cifrado (AES-256-GCM; guarde a senha de criptografia fora do servidor); **Cifrar os backups locais** faz os backups de `state/backups` saírem como `.tar.gz.enc` com a mesma senha; a lista permite baixar, enviar e apagar. *Restauração*: restaurar um backup do servidor, do servidor externo (**Listar** e **Baixar e restaurar**) ou de um arquivo, inclusive `.tar.gz.enc` (digitando RESTAURAR e sua senha). Do servidor externo, backup sem criptografia é recusado quando a senha de criptografia está configurada (sem ela, só marcando **Restaurar mesmo sem criptografia**), e o `web/config.php` nunca vem de lá; nas outras restaurações ele só volta com **Restaurar também web/config.php** marcado. Falha ou atraso do backup automático aparece como aviso na tela Rede. Na aba Restauração, o **teste de restauração** (manual ou periódico) baixa o backup, decifra e confere tudo sem restaurar; se falhar, abre um alarme vermelho para todos os administradores, que fica até alguém reconhecer e depois aguarda um teste com sucesso. O backup contém segredos: guarde com cuidado. |
| Integração com IA | Chaves de API do Claude, Gemini, ChatGPT e NVIDIA, a IA padrão do sistema e a de cada usuário (seção 16). |
| Firewall da aplicação | Bloquear IP ou rede, lista branca, bloqueio por país e falhas de login das últimas 24 h. |
| Auditoria | Aba *Alterações no painel*: quem fez o quê, encadeado por SHA-256 e sem como apagar. Aba *Logs de execução*: logs das coletas e da saída do cron, com filtros de tag, equipamento, IP, palavras-chave e nível. Nas duas abas: baixar o arquivo completo ou exportar o resultado do filtro (TXT ou CSV). Os logs são gravados em português; com o painel em outro idioma, as mensagens aparecem traduzidas na tela (o mouse sobre a mensagem mostra o texto gravado). Na aba de alterações, cada ação aparece com um rótulo no idioma (o mouse mostra a chave gravada). |

Mudanças permanentes de configuração são feitas no arquivo `config/settings.yaml`. Depois de editar à mão, reinicie o painel:

```
sudo systemctl restart noc-toolkit-web
```

## 13. Linha de comando

Os comandos rodam no servidor, com o ambiente ativado (`cd /opt/sistemas/noc-toolkit && source .venv/bin/activate`).

| Tarefa | Comando |
|---|---|
| Conferir configuração e inventário | `noc-toolkit check-config` |
| Listar módulos / equipamentos | `noc-toolkit list-modules` · `noc-toolkit list-devices` |
| BGP das bordas | `noc-toolkit bgp -r borda` |
| Saúde de core e bordas | `noc-toolkit system -r core -r borda` |
| Um equipamento só, com detalhe | `noc-toolkit bgp -d BORDA-01 -v` |
| GPON | `noc-toolkit gpon -r olt` |
| Executivo dos últimos 7 dias | `noc-toolkit executive-report --days 7` |
| Gravar senha no cofre | `noc-toolkit keyring-set default` |
| Agendas: conferir e rodar | `noc-toolkit schedule list` · `noc-toolkit schedule run NOME --dry-run` |
| Usuários do painel | `noc-toolkit web-user list` · `noc-toolkit web-user passwd NOME` · `noc-toolkit web-user reset-2fa NOME` |
| Backup (gera em `state/backups`) e restauração | `noc-toolkit backup` · `noc-toolkit restore ARQUIVO` |
| Host keys: buscar e conferir / pendentes | `noc-toolkit hostkeys scan` · `noc-toolkit hostkeys list` |

`--dry-run` mostra alvos e comandos sem conectar. `--open` abre o relatório ao final. Todas as opções estão em `docs/COMANDOS.md` (inglês: `docs/COMANDOS.en.md`). A saída da linha de comando segue o `general.language`; `--lang en` ou `--lang pt_BR` troca só aquele comando.

Atualizar a ferramenta:

```
cd /opt/sistemas/noc-toolkit && git pull && bash scripts/install_deps.sh -e .
sudo systemctl restart noc-toolkit-web
```

## 14. Problemas comuns

| Sintoma | O que fazer |
|---|---|
| Equipamento em Falhas de autenticação | Teste o perfil em Credenciais → Testar login. Confira usuário, senha e se o perfil certo está no equipamento. Depois clique em Testar na lista de falhas. |
| Login recusado só em parte dos equipamentos, e eles entram quando testados um por vez | O TACACS/RADIUS pode estar recusando por excesso de logins simultâneos. Veja o motivo no log dele e limite os logins por perfil (seção 11). |
| "Sem permissão" ou "Login aceito, mas sem permissão" | A senha está certa. Libere o comando citado para o usuário do toolkit no TACACS/RADIUS ou no nível de privilégio do equipamento (README, seção 12). |
| "chave ... recusada e conexão encerrada pelo equipamento; senha não tentada" | O equipamento não aceita a chave do perfil e desconecta antes da senha. Use nele um perfil sem chave, ou cadastre a chave no equipamento. |
| "Senha do perfil X não encontrada" | Grave a senha do perfil em Credenciais (ou `noc-toolkit keyring-set X`). |
| Timeout ou porta SSH bloqueada | Teste ping e SSH a partir do servidor. Se o equipamento exige jump host, confira se ele está definido no cadastro. |
| "Host key SSH trocada" | Siga a seção 10. Não aceite sem confirmar a troca. |
| Agenda não rodou (aviso na tela Rede) | Em Agendamentos, compare esperado e instalado; reinstale no cron. Veja a aba Saída das agendas em Auditoria → Logs de execução. |
| "Já há 2 coletas rodando" ao iniciar uma coleta | O painel roda até duas coletas por vez. Espere uma terminar e tente de novo. |
| "Não foi possível iniciar a coleta" | O servidor não conseguiu abrir o processo ou gravar em `state/web_jobs/`. O motivo vem entre parênteses (disco cheio, permissão). Nada ficou rodando: corrija e tente de novo. |
| Agenda marcada como *pulada* | Faltou vaga no limite de execuções simultâneas. Aumente o limite ou o tempo de fila, ou espalhe os horários. |
| Totais do servidor desatualizados | Configurações → Desempenho → Ler os pendentes agora. |
| Backup automático com ERRO na última execução | Veja a mensagem em Configurações → Backup e o `logs/backup.log`. No envio externo, use **Testar envio**; host key desconhecida pede **Confiar nesta chave**. |
| ALARME: teste de restauração do backup falhou | Leia o motivo no alarme. Reconheça (com uma observação do que está fazendo), corrija (senha de criptografia, acesso ao destino, backup corrompido) e rode **Testar agora** na aba Restauração; o sucesso encerra o alarme. |
| Gerar PDF falha | Veja README, perguntas frequentes 15.4 e 15.5 (Chromium no servidor). |
| Perdeu o celular do 2FA | Administrador: Usuários → Redefinir 2FA, ou `noc-toolkit web-user reset-2fa NOME`. |
| Chat com IA: "Sem resposta da IA" | Leia o motivo no quadro. Chave recusada: grave outra em Configurações → Integração com IA. Falha de conexão: o servidor precisa sair para a internet na porta 443 (atrás de proxy, defina `HTTPS_PROXY` no serviço). |
| Chat com IA: "cadastre de novo" ao lado da chave | A chave foi cifrada em outro servidor ou o `state/web_ai.key` se perdeu. Grave a chave outra vez. |
| Erro sem causa aparente | Auditoria → Logs de execução, filtrando pelo equipamento ou pelo IP e nível ERROR. |
| Precisa anexar o log num chamado | Auditoria → Logs de execução: filtre pelo equipamento ou período e use Exportar filtrado (TXT). Para o suporte analisar tudo, Baixar arquivos completos (.zip). |

## 15. Onde fica cada arquivo

Caminhos relativos à pasta de instalação (ex.: `/opt/sistemas/noc-toolkit`).

| Arquivo ou pasta | Conteúdo |
|---|---|
| `config/settings.yaml` | Configuração geral, limites e opções do painel |
| `inventory/devices.yaml` | Inventário de equipamentos |
| `config/schedule.yaml` | Agendas |
| `.env` | Senhas dos perfis de credencial (permissão 600) |
| `reports/` | Relatórios HTML e arquivos mensais |
| `logs/noc-toolkit.log` | Log de execução das coletas (com rotação .1 a .5) |
| `logs/schedule.log` | Saída das agendas do cron |
| `logs/web-audit.log` | Auditoria do painel (só recebe registros novos) |
| `state/web_ai.json` e `state/web_ai.key` | Chaves de API do chat com IA, cifradas, e a chave que as abre (permissão 600; o `.key` não vai nos backups) |
| `state/` | Estado interno: histórico, falhas de autenticação, filas e caches |
| `noc_toolkit/i18n/` | Catálogos de tradução (`en.json`; idioma novo = arquivo novo) |

## 16. Chat com IA

O botão redondo no canto inferior direito, presente em todas as telas, abre o chat. Ele só aparece para quem tem uma IA que possa usar: leitura precisa da IA padrão do sistema; acesso total, de qualquer IA do sistema ou de uma chave própria. A IA responde perguntas de rede e ajuda a ler uma saída de comando que você colar. Ela não acessa equipamentos.

O texto digitado sai do servidor para o fornecedor da IA. Não cole senhas, chaves nem dados de assinantes.

- Enter envia, Shift+Enter quebra a linha, Esc fecha. **Parar** interrompe a resposta e **Nova conversa** apaga tudo.
- Ao trocar de tela o chat segue como estava: aberto ou fechado, com a conversa, o rascunho e até a resposta que ainda estava chegando. A conversa fica só nesta aba do navegador e some ao sair. O painel não a grava. A Auditoria registra quem abriu uma conversa e com qual fornecedor, e se a IA consultava os relatórios, sem o texto.

### Configurar

Em **Configurações → Integração com IA** (acesso total), cole a chave de API e clique em **Gravar e testar**. A chave é criada no site do fornecedor e o uso é cobrado por ele. A assinatura do Claude, do ChatGPT ou do Gemini não vale como chave.

| Quem | O que usa no chat |
|---|---|
| Leitura | Sempre a IA padrão do sistema. Não cadastra chave nem escolhe outra. |
| Acesso total | A padrão do sistema, outra IA do sistema ou uma chave própria, conforme **IA que eu uso no chat**. |

A primeira chave do sistema vira a padrão. Com mais de uma, use **Tornar padrão**. A chave própria serve só ao dono e é apagada se a conta for removida ou passar a leitura.

### Consulta aos relatórios

Vem desligada. No cadastro de uma IA do sistema, marque **Pode consultar os relatórios e o histórico de quedas** ou, com a chave já gravada, clique em **Autorizar relatórios**. Para as chaves próprias há uma autorização só, no fim da tela, que vale para todos os usuários.

- A cada pergunta a IA recebe um resumo da última leitura, os problemas e, para os equipamentos citados pelo nome, as tabelas do relatório. Isso inclui nomes, IPs e descrições. Credenciais, configurações e saídas brutas não são enviadas.
- Só entram os módulos que a pessoa que pergunta pode ver. O grupo dela vale no chat como vale nas telas.
- Citar o equipamento, o site, uma `#tag` ou o assunto (BGP, CPU, GPON) traz os dados certos.
- Para o histórico de quedas e flaps, pergunte por exemplo "o que caiu esta semana?", "quais peers BGP oscilaram nos últimos 30 dias?" ou "o que houve no PE-01 em 12/12?". Sem período na pergunta, valem 7 dias; o máximo é 90.
- O histórico vem da comparação entre uma coleta e a anterior, a mesma base do Relatório executivo, e exige acesso a ele no grupo. Os horários são aproximados, e uma queda curta entre duas coletas pode não aparecer.
- Autorização dada na versão 1.23.0 não inclui o histórico: clique em **Incluir histórico**.
- Na tela Relatórios, **Perguntar à IA** abre o chat com o nome daquele relatório já escrito. Complete a pergunta e envie. O que você já tinha digitado continua lá.
- Para um relatório antigo, cite o nome do arquivo, como aparece na tela Relatórios ("liste host, IP e problema do bgp_health_20261229_153054.html"), a data e o assunto ("relatório de BGP de ontem às 8h") ou "o relatório de BGP anterior". Com um período ("relatórios de BGP da última semana") a IA recebe a lista com o resumo de cada um, até 90 dias; pelo nome ou por uma data não há esse limite.
- São até 6 relatórios antigos por pergunta. Um relatório grande pode não caber inteiro: primeiro saem as linhas normais, depois o detalhe por equipamento, e a IA é avisada de que está incompleto. Dos meses arquivados só há as ocorrências.
- Confira a resposta no relatório antes de agir. O quadro do chat mostra **consulta os relatórios e o histórico** quando a autorização está ligada.

### Arquivos, CSV e imagens

O envio de arquivos vem desativado. No cadastro de uma IA do sistema, marque **Aceita arquivos anexados no chat** ou, com a chave já gravada, clique em **Ativar envio de arquivos**. O mesmo botão desativa. Para as chaves próprias há uma opção só, no fim da tela.

- Anexe pelo clipe ao lado da pergunta ou cole uma captura de tela com Ctrl+V. Valem imagem, PDF e texto (TXT, LOG, CSV, JSON), até 1,9 MB cada e 6 por pergunta. Imagem grande é reduzida antes de sair do navegador. Planilha precisa ser exportada em CSV. A NVIDIA não lê PDF.
- O arquivo vai inteiro para o fornecedor da IA. Confira antes se há senha, chave ou dado de assinante, principalmente em configuração de equipamento.
- O painel guarda o arquivo só em memória. Ele some ao sair ou quando o serviço reinicia; aí é preciso anexar de novo. As 6 anexações mais recentes da conversa acompanham cada pergunta.
- Embaixo de cada tabela da resposta há **Baixar CSV** e **Baixar imagem**.
- Para uma imagem no padrão de outra, anexe o modelo e peça, por exemplo, "monte os problemas do último relatório de BGP neste padrão". A IA escolhe cores, título e colunas pelo modelo; o painel desenha com os dados da tabela que aparece logo acima. Depois dá para ajustar: "deixe o cabeçalho azul".
- Para não anexar o modelo toda vez, clique em **Guardar como meu modelo** embaixo da imagem. **Guardar como modelo do sistema** vale para todos que não têm o seu, inclusive usuários de leitura. As próximas imagens, e o **Baixar imagem** de qualquer tabela, saem nesse visual. Só o acesso total guarda.
- O painel guarda as cores, a letra, as bordas e as regras de cor, com o título, o rodapé e as colunas como exemplo. A imagem anexada não é guardada nem enviada de novo, por isso o modelo vale também com o envio de arquivos desativado.
- Outro modelo anexado numa pergunta vale só para ela. O guardado aparece, e pode ser removido, em **Modelo de imagem**, no fim da tela Integração com IA.
- O logotipo cadastrado em Identificação da Empresa entra no topo da imagem, à direita do título (acima dele, se o título for centralizado). Em fundo escuro vale a versão para o modo escuro; sem ela, o normal sai sobre um quadro branco. Para uma imagem sem logotipo, peça "sem logotipo".
- O desenho é sempre uma tabela, com título, quadros de número e rodapé. O logotipo do modelo anexado, foto, gráfico e diagrama ficam de fora. Confira a tabela com o relatório: quem copia os dados para ela é a IA.

### Modelo usado

- **Claude, Gemini e ChatGPT:** sempre o intermediário, na versão mais nova que a chave libera (linhas Sonnet, Flash e Sol).
- **NVIDIA:** ao abrir, o chat testa se o modelo responde. Se não responder, passa para o próximo dos que a NVIDIA oferece, por até 45 segundos. Se ele parar no meio da conversa, o painel troca e avisa no quadro.
