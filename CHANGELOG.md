# Changelog

Todas as mudanças relevantes do NOC Automation Toolkit.

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/); versões seguem [SemVer](https://semver.org/lang/pt-BR/):
`0.x.Y` correção · `0.X.0` módulo ou funcionalidade nova · `1.0.0` validado em produção.

**Para publicar uma release:** crie a tag `vX.Y.Z` e use como descrição a seção da versão correspondente abaixo.

---

## [Não publicado]

### Planejado — aplicar ao fim da validação do IPv6 no `bng`
- [x] Pools de suspensão/débito como **cativos** — feito na 0.19.4.
- [x] Vínculo **pool → prefixo** IPv6 e domínios — feito na 0.20.0.
- [x] Uso do **PD no executivo** com previsão de esgotamento — feito na 0.21.0.

---

## [1.28.3] - 2027-01-02

### Interno
- **Painel PHP (modo A) dividido por assunto:** o `web/index.php`, que tinha 1.437 linhas, ficou com a configuração e a escolha do que responder;
  o resto está em `web/panel_*.php`, na mesma pasta. As páginas, os endereços e o `web/config.php` são os mesmos. O `update.sh` e o
  `git pull` já trazem os arquivos novos. **Quem copia só o `index.php` para outro servidor** precisa copiar também os `panel_*.php`;
  se faltar algum, o painel diz qual.
- **`check_panel.sh`** confere se os arquivos do painel estão completos e legíveis para o PHP-FPM.
- **Testes do painel com login** divididos por tela (`tests/test_web_<assunto>.py`).

---

## [1.28.2] - 2027-01-02

### Interno
- **Linha de comando dividida por assunto:** o `cli.py`, que tinha 2.324 linhas, virou um arquivo por grupo de comandos em `noc_toolkit/commands/`.
  Nada muda para quem usa: comandos, opções, mensagens, códigos de saída e arquivos gravados são os mesmos. Como está organizado:
  `docs/ARQUITETURA.md`.

---

## [1.28.1] - 2027-01-02

### Interno
- **Painel com login dividido por assunto:** o `web/app.py`, que tinha 5.897 linhas, virou um arquivo por grupo de telas em `web/routes/`. Nada muda
  para quem usa: endereços, nomes das rotas, limites de pedidos, telas e arquivos gravados são os mesmos. Como está organizado:
  `docs/ARQUITETURA.md`.

---

## [1.28.0] - 2027-01-02

### Atenção ao atualizar
- **`scripts/update.sh` das versões 0.31.0 a 1.27.0 parava em "SHA256SUMS não confere".** A lista tinha arquivos que ele não baixa. Foi
  corrigido no script e na lista publicada: o `update.sh` já instalado consegue trazer esta versão.
- **Site do nginx:** compare o seu com `web/nginx-web*.conf.example`. O modelo novo só recebe envio grande em `/backup` de quem já
  entrou com acesso total. Para gerar de novo: `scripts/install_web.sh --force` com as mesmas opções, e refaça o `allow`/`deny`.
- **Painel PHP sem login:** se o seu site do nginx tem `allow 100.64.0.0/10;`, tire essa linha, a menos que seja rede do NOC. É a faixa do
  CGNAT e pode incluir assinantes.
- **Senha de equipamento com `\\` (duas barras) ou `${...}`** gravada pelo painel antes desta versão: grave de novo em Credenciais. A que
  termina em barra invertida é consertada sozinha quando o painel sobe.

### Segurança
- **Usuários:** criar usuário, trocar perfil ou senha e desativar ou redefinir o 2FA pedem a senha de quem altera.
- **Grupos:** não dá mais para apagar o único grupo de um usuário de leitura. Ele passava a ver todos os módulos.
- **Conta apagada e criada de novo com o mesmo nome** não aceita mais a sessão da anterior.
- **Auditoria:** um caractere especial no nome digitado no login fazia o registro parecer violado. Registros já marcados por isso voltam a
  aparecer íntegros.
- **Restauração de backup:** só o `web/config.php` e o `.env` com o nome exato são aceitos fora das pastas de dados.
- **Painel PHP:** nos relatórios, só rodam os scripts do próprio toolkit, como no painel com login.
- **Release:** o job que instala dependências não tem mais permissão de escrita, e as actions são fixadas por commit.

### Corrigido
- **Senha terminada em barra invertida** impedia a leitura dela e da variável seguinte no `.env`.
- **Coletas do mesmo módulo iniciadas no mesmo segundo** gravavam no mesmo arquivo, e só a última ficava. Agora cada uma tem o seu.
- **Painel em outro idioma:** a tela da coleta volta a mostrar os links do relatório, do PDF e do JSON.

### Desempenho
- **Jump host fora do ar** não atrasa mais os equipamentos dos outros, e os dele falham juntos em vez de esperar um por um. Nova tentativa
  depois de 30 segundos.
- **`known_hosts`** é interpretado uma vez por coleta via jump host, e não a cada equipamento.
- **Relatório executivo** lê só o período pedido. Eventos com mais de 800 dias (`general.events_archive_days`; 0 = nunca) vão para
  `state/events_arquivo/AAAA-MM.jsonl.gz`, e o executivo continua lendo os dois.
- **Scripts do painel** ficam guardados no navegador até mudarem.

---

## [1.27.0] - 2026-12-29

### Adicionado
- **Logotipo do provedor nas imagens do chat com IA:** o cadastrado em Identificação da Empresa entra no topo de toda imagem
  de tabela. Em fundo escuro usa a versão para o modo escuro ou, sem ela, o normal sobre branco. Para tirar, peça "sem logotipo"; o modelo guardado lembra a escolha.

---

## [1.26.0] - 2026-12-29

### Adicionado
- **Anexar arquivos no chat com IA:** imagem (também colada com Ctrl+V), PDF ou texto, até 1,9 MB cada e 6 por pergunta. Começa
  desativado: quem tem acesso total ativa ou desativa em cada IA, em Configurações → Integração com IA, e uma vez para todas as
  chaves próprias. Desativado, o servidor também recusa o envio. O arquivo fica só em memória, até a pessoa sair. A NVIDIA não lê PDF.
- **Baixar em CSV ou como imagem** as tabelas que a IA monta no chat.
- **Imagem no padrão de outra:** anexe a imagem de modelo e peça os dados naquele formato. A IA lê as cores, o título e as colunas, e o
  painel desenha a imagem com a tabela da resposta, sem gerador de imagens. Logotipo, foto, gráfico e diagrama ficam de fora.
- **Modelo de imagem padrão:** embaixo da imagem, **Guardar como meu modelo** ou **Guardar como modelo do sistema** faz as próximas saírem
  no mesmo visual, sem anexar de novo. O painel guarda só cores, letra, bordas e regras de cor, com título, rodapé e colunas como exemplo,
  e não a imagem; por isso vale também com o envio de arquivos desativado. Outro modelo anexado vale só para aquela pergunta.

---

## [1.25.0] - 2026-12-29

### Adicionado
- **Perguntar à IA** em cada relatório das telas Relatórios e Relatório executivo: abre o chat com o nome do arquivo já escrito, sem enviar
  e sem apagar a conversa nem o rascunho. Só aparece quando a IA da pessoa pode consultar os relatórios.

---

## [1.24.0] - 2026-12-29

### Atenção ao atualizar
- **Autorizações dadas na 1.23.0 continuam sem o histórico.** Para liberar, clique em **Incluir histórico** em Configurações →
  Integração com IA.
- **Autorizações dadas na 1.23.0 passam a valer para os relatórios antigos**, só dos módulos que a pessoa pode ver. Quem não quiser
  isso deve clicar em **Retirar acesso aos relatórios**.

### Adicionado
- **Histórico de quedas e flaps no chat com IA**, para perguntas como "o que caiu esta semana?". Usa a base do Relatório executivo, com
  7 dias por padrão e até 90 conforme a pergunta. Vale a mesma autorização dos relatórios. Só entram os módulos que a pessoa pode
  ver, e é preciso ter acesso ao Relatório executivo.
- **Relatórios antigos no chat com IA:** cite o nome do arquivo ("liste host, IP e problema do environment_health_20261229_153054.html"),
  a data ("relatório de BGP de ontem às 8h") ou "o relatório anterior". Vai o conteúdo do relatório, com o IP ao lado do nome do
  equipamento. Se não couber inteiro, a IA é avisada do que faltou. Dos meses já arquivados vão só as ocorrências.
- O chat mostra tabelas.

### Alterado
- **O ícone do chat com IA virou um botão suspenso** no canto inferior direito, em todas as telas.
- **O chat continua o mesmo ao trocar de tela:** aberto ou fechado, com a conversa, o rascunho e a resposta que ainda estava chegando.
  Some ao sair do painel.

---

## [1.23.0] - 2026-12-29

### Adicionado
- **Chat com IA no painel com login:** ícone no topo de cada tela, com Claude, Gemini, ChatGPT e NVIDIA. As chaves de API ficam em
  **Configurações → Integração com IA**, com uma IA padrão do sistema. Cada usuário de acesso total escolhe a sua ou cadastra
  chave própria; leitura usa sempre a padrão. O ícone só aparece para quem tem uma IA que possa usar. Claude, Gemini e
  ChatGPT usam o modelo intermediário. Na NVIDIA o painel testa o modelo ao abrir o chat e troca se ele não responder.
  O servidor precisa de saída HTTPS para a internet.
- **Chat consultando os relatórios**, com autorização de quem tem acesso total no cadastro da IA (vem desligado). Autorizada, a IA
  recebe a última leitura, os problemas e as tabelas dos equipamentos citados, só dos módulos que a pessoa pode ver. Sem
  autorização, só vai ao fornecedor o que a pessoa digita. Chaves próprias têm uma autorização única, para todos os usuários.
- **Backup:** `state/web_ai.key`, que abre as chaves de API, fica fora. Ao restaurar em outro servidor, cadastre as chaves de novo.

### Interno
- **`check_layout.py`:** o percurso passava do limite de pedidos do painel e as últimas páginas eram conferidas na tela de erro
  429. A instalação temporária agora roda sem esse limite. Confere também o chat aberto.

---

## [1.22.0] - 2026-12-29

### Atenção ao atualizar
- **Quem acessa o painel por HTTPS terá de entrar de novo uma vez**, porque o cookie de sessão do HTTPS mudou de nome.

### Alterado
- **Autor no rodapé dos relatórios e do painel PHP:** Lucas José Bernardi, com link, ao lado de bernardi.inf.br. Vale para
  os relatórios novos; os já gravados não mudam.

### Adicionado
- **Painel por HTTP e HTTPS ao mesmo tempo:** `scripts/install_web.sh --tls-cert ARQ --tls-key ARQ --allow-http` (modelo
  `web/nginx-web-dual.conf.example`), sem redirecionar e sem HSTS. Sem `--allow-http` nada muda: a porta 80 redireciona.

### Corrigido
- **Acesso por HTTPS identificado como HTTP:** o waitress 3 descartava o `X-Forwarded-Proto` do nginx. O painel mostrava
  "Painel acessado sem HTTPS", o cookie ficava sem `Secure` e o HSTS não era enviado. Os `X-Forwarded-*` continuam aceitos
  só do loopback ou de `web.trusted_proxies`. Quem usa HTTPS entra de novo uma vez.
- **Login por HTTP depois de entrar por HTTPS** no mesmo endereço: cada protocolo tem o seu cookie de sessão.
- **`install_web.sh`:** oferece remover link quebrado em `sites-enabled` (impedia o nginx de subir), mostra o erro do
  `nginx -t`, inicia o nginx se estiver parado e informa o endereço com `https://` quando há certificado.
- **Release:** os modelos do nginx com HTTPS faltavam no `arquivos.tar.gz`.

### Interno
- **CI:** aviso no PR quando o toolkit muda e o README e o manual não, ou quando só um dos idiomas mudou. Não reprova.

---

## [1.21.0] - 2026-12-28

### Adicionado
- **Tela Sobre no painel** (`/sobre`, link no rodapé): versão, autor (Lucas José Bernardi), licença e código-fonte. O autor também
  entra nos metadados do pacote e no README.
- **Licença Apache-2.0:** arquivos `LICENSE` e `NOTICE`, incluídos no `.whl` e no `arquivos.tar.gz` da release. As fontes
  do pacote continuam na SIL Open Font License.

---

## [1.20.2] - 2026-12-28

### Corrigido
- **Limite de coletas simultâneas do painel:** dois pedidos ao mesmo tempo podiam passar das 2 coletas. Checar e reservar
  a vaga agora é uma operação só, que vale também entre processos.
- **Coleta do painel que falha ao iniciar** (sem processo, disco cheio): o log é fechado, o processo é encerrado, nada fica
  pela metade e o painel mostra o motivo. Antes o painel dava erro interno, e a coleta podia rodar sem aparecer na lista.
- **Alterações simultâneas em arquivos compartilhados não se perdem mais.** Trava entre processos cobrindo ler, alterar e
  gravar em: usuários do painel, inventário, `settings.yaml`, agendas, histórico das coletas, cache do `bng`,
  `known_hosts`, log das agendas e crontab. Na auditoria, dois registros simultâneos podiam quebrar a corrente de hashes.
- **Leitura durante a gravação:** inventário, `settings.yaml` e agendas eram regravados no próprio arquivo, e uma coleta no
  mesmo instante podia ler uma parte. Agora o arquivo é trocado de uma vez, com o mesmo dono, permissão e ACL.
- **F5: nenhuma preferência alterada no equipamento.** Driver próprio no lugar do `modify cli preference` do Netmiko, que
  mudava a paginação na conta do usuário. A paginação é respondida na leitura, e a conta não precisa mais de acesso ao
  bash. **Precisa ser validado em equipamento real.**

### Compatibilidade
- **Painel PHP (modo A) no PHP 8.5 e superiores:** testado no 8.5 e no 8.6, que entram na CI. O exemplo do nginx e o
  `install_panel.sh` usam `/run/php/php-fpm.sock`, que acompanha a versão instalada, em vez do socket de uma versão. O
  `check_panel.sh` mostra para qual versão ele aponta. Site já existente não é alterado: troque o `fastcgi_pass` (README).
- *Gerar PDF* e *Gerar relatório executivo* não param mais por função descontinuada numa versão nova do PHP: o aviso vai
  só para o log do PHP-FPM.

### Segurança
- **Allowlist como fonte única dos comandos:** o `compare configuration` passa a ser uma exceção declarada, aceita só em
  Huawei VRP. Os comandos que preparam a sessão têm lista fechada por plataforma, e um teste confere os que o Netmiko envia.

---

## [1.20.1] - 2026-12-24

### Documentação
- Manual de operação (português e inglês): diferença entre login recusado e falta de permissão, limite de logins
  simultâneos por perfil e logs que não terminam de chegar no `system`, com os sintomas em *Problemas comuns*.
- README: tela Rede e comportamento dos logs no `system`. `docs/COMANDOS`: comando negado por falta de permissão.

---

## [1.20.0] - 2026-12-24

### Adicionado
- **Limite de logins simultâneos por perfil de credencial:** `ssh.max_logins_per_credential` (padrão `0` = sem limite, o
  comportamento de antes). Para TACACS/RADIUS que recusa senha certa quando chegam logins demais juntos. A conta soma
  todas as coletas, agendas e testes de login do painel. Só o login espera; os comandos seguem com todos os workers.
  Editável em Configurações → Sistema → SSH.

---

## [1.19.6] - 2026-12-24

### Corrigido
- **Login recusado e falta de permissão agora são mensagens separadas.** A falha de login terminava em "ou sem permissão"
  mesmo sem nenhum comando ter sido executado. Agora ela diz "sem acesso: login recusado, nenhum comando
  executado". Falta de permissão só aparece quando o login passou e o equipamento negou o comando:
  - alguns comandos negados: ALERTA "Sem permissão" para cada um, com a resposta do equipamento, e a contagem na linha de
    progresso. Antes saía como INFO "comando não suportado" ou "não retornou dados";
  - todos negados: CRIT "Login aceito, mas sem permissão". Antes o relatório saía sem dados e sem o motivo.
- Sessão que o equipamento não abre depois do login: a mensagem cita a autorização de sessão no TACACS/RADIUS.
- Comando recusado por falta de permissão no Juniper tira o equipamento da lista de falhas de autenticação (o login passou).

---

## [1.19.5] - 2026-12-24

### Corrigido
- **Coleta com plataformas misturadas: os primeiros equipamentos falhavam com `_DeadlockError`.** Cada worker carregava o
  Netmiko por conta própria e, com Juniper e Huawei no mesmo grupo, as cargas se cruzavam. O equipamento saía como CRIT
  sem ter sido consultado. Ficou frequente na 1.19.3, com o driver próprio do Juniper. Agora só uma thread carrega as
  bibliotecas, e as outras esperam. Vale para todos os módulos e para os testes de login do painel.
- `hostkeys` e `ssh-sha1`: o paramiko é carregado antes de abrir as conexões em paralelo, pelo mesmo motivo.

---

## [1.19.4] - 2026-12-24

### Corrigido
- **Falhas de autenticação: "Testar todos" dava timeout na página.** Os logins rodavam um a um dentro da requisição e
  passavam dos 120 s do nginx. Agora rodam em segundo plano: a tela mostra o andamento, atualiza sozinha e, no fim, diz
  quantos passaram e quantos continuam falhando. O limite de 50 por vez saiu. Só um teste roda por vez.

---

## [1.19.3] - 2026-12-23

### Corrigido
- **Juniper: comando recusado por falta de permissão aparecia como "o equipamento parou de responder".** O Junos recusa a
  linha palavra por palavra e a coleta esperava o eco até o tempo esgotar. Agora a recusa é reconhecida na hora e a
  mensagem diz que falta permissão. No comando de logs do `system`, vira ALERTA e o resto da coleta segue na mesma sessão.
- README: o usuário recomendado para Juniper usava a classe `read-only`, que não lê logs. O exemplo agora cria uma classe
  com `allow-commands "show log"`.
- Ctrl-C no Junos com o prompt vazio não mostra nada, e a coleta esperava 20 s à toa antes de seguir.

---

## [1.19.2] - 2026-12-23

### Corrigido
- **`system`: comando de logs que trava a sessão não descarta mais o equipamento.** Na 1.19.1 a coleta dependia de o Ctrl-C
  devolver o prompt; quando ele não devolve, agora ela abre outra sessão, registra um ALERTA nos logs e segue com o resto.

---

## [1.19.1] - 2026-12-23

### Corrigido
- **`system` em Juniper parava em `show log messages | last 300`:** o comando padrão agora termina com `| no-more`. Sem ele, o
  Junos guarda a saída inteira e pode ficar no paginador à espera de uma tecla, e a coleta estourava `ssh.read_timeout`.
- **Falta de resposta no comando de logs não descarta mais o equipamento** (todas as plataformas do `system`): a coleta
  interrompe o comando com Ctrl-C, registra um ALERTA e segue com CPU, memória, disco e alarmes. Tratativas marcadas como
  resolvidas não são validadas por uma coleta incompleta.

---

## [1.19.0] - 2026-12-23

### Adicionado
- **Filtro da tela Rede busca por tag:** o campo procura em equipamento, site e tags do inventário, incluindo as que vêm do
  grupo e dos padrões. `regiao` acha `regiao-sul` e `regiao-norte`; `#regiao-sul` traz só quem tem exatamente essa tag.

---

## [1.18.1] - 2026-12-23

### Alterado
- **Formas e fonte mais arredondadas** no painel com login, nos relatórios HTML e no painel PHP: botões, etiquetas e abas em
  pílula, quadros, campos e células da matriz com cantos redondos, e fonte Open Runde (licença OFL) no lugar da Barlow
  Semi Condensed. As cores e a organização das telas não mudam.

### Corrigido
- Lista de relatórios (painel com login e PHP) mostrava RELATÓRIO no lugar de CRÍTICO ou ALERTA quando o logotipo da
  empresa era grande: na 1.18.0, com as fontes embutidas, bastavam cerca de 15 KB. Vale também para os relatórios já gerados.

---

## [1.18.0] - 2026-12-23

### Adicionado
- **Tela Rede no lugar do Início:** matriz de equipamento por protocolo com a última leitura de cada equipamento. Clicar
  na célula abre os problemas ao lado, com Tratar, Desfazer, Abrir relatório e Coletar só este equipamento.
- Fontes Barlow Semi Condensed e IBM Plex Mono (licença OFL) dentro do pacote e embutidas nos relatórios.

### Alterado
- **Visual novo no painel com login, nos relatórios HTML e no painel PHP:** fundo cinza neutro e cor só no que está
  anormal. Os temas Rosa, Roxo e Azul foram refeitos no mesmo padrão. Relatórios já gerados mantêm o visual antigo.
- Relatórios, Coletas e Tratativas passam a ficar direto no menu, fora de Equipamentos.
- Modo TV mostra a matriz e a última execução de cada módulo; a lista dos 10 últimos relatórios saiu.
- Borda de campo do tema escuro passa de 3:1.

### Corrigido
- A tela Identificação da Empresa abria em modo TV: tema claro fixo, letra maior e sem o botão de tema.
- Painel PHP em inglês nas instalações feitas pela release: o catálogo de tradução não era encontrado no `.venv`.

---

## [1.17.0] - 2026-12-23

### Adicionado
- **Descrições dos problemas no idioma de quem vê:** Relatórios, Totais, tratativas, CSV e PDF de problemas e o relatório
  aberto no painel com login aparecem no idioma do usuário, mesmo quando foram gerados noutro. Vale para os relatórios
  que já existem. O arquivo em disco não muda, e a chave das tratativas também não. O relatório baixado, o PDF dele e o
  painel PHP continuam no idioma da geração; nomes e logs dos equipamentos aparecem como estão.

### Corrigido
- **Textos que continuavam em português com o painel em inglês:** filtros da página Relatórios (módulos, tags, busca e o
  contador de selecionados), dicas e confirmações das telas, origem das coletas e dos testes de backup, rótulos dos
  relatórios, painel PHP, `--help` e mensagens da linha de comando. Nomes montados pelo toolkit ("regra 1", "grupo 0")
  são traduzidos só na exibição: histórico, métricas e chaves das tratativas não mudam.
- Botão de tema (claro/escuro) nos relatórios abertos no painel com login: a CSP recusava o script dele.
- Histórico de tratativas em inglês mostrava "earlieres" no plural.

### Alterado
- `scripts/i18n_untranslated.py` passa a conferir também os templates, o JavaScript do painel e o painel PHP.

---

## [1.16.2] - 2026-12-23

### Adicionado
- `DESIGN.md`: registro do visual do painel e dos relatórios (temas, cores, tipografia, layout e componentes).

### Corrigido
- **Contraste WCAG 2.2 AA no tema claro:** o verde de OK (`#1b7a43`) e o laranja de ALERTA (`#9a5a00`) passam a ser os
  mesmos no painel com login, nos relatórios e no painel PHP, com pelo menos 4,5:1 sobre o fundo da pílula. No painel
  com login, o azul do tema Padrão (`#1967d2`) agora chega a 4,5:1 também nos links sobre o fundo da página. O tema
  escuro não muda.
- **Borda dos campos de formulário no tema claro:** passa de cerca de 1,3:1 para pelo menos 3:1 (WCAG 2.2 AA), em todos
  os temas do painel com login, na busca dos relatórios, na janela *Tratar* e no painel PHP. O tema escuro não muda.

## [1.16.1] - 2026-12-23

### Alterado
- **Cor da empresa com contraste WCAG 2.2 AA:** o mínimo com o texto branco dos botões passou de 3:1 para 4,5:1
  (`general.brand_color`, `identity --color`). A mensagem de recusa sugere o tom mais próximo que passa.
- Cor já gravada com contraste entre 3:1 e 4,5:1 continua valendo, escurecida até o mínimo no tema claro (o
  `settings.yaml` não muda). `identity` e `check-config` mostram o aviso com o tom em uso. O tema escuro não muda, e
  os temas Padrão, Rosa, Roxo e Azul já passavam.

### Corrigido
- Painel PHP no tema escuro: o botão principal da janela *Gerar PDF* tinha texto branco sobre azul claro (2,4:1).
  Agora o texto é escuro (8:1), como no painel com login.

## [1.16.0] - 2026-12-22

### Adicionado
- **Auditoria → Alterações no painel no idioma de quem vê:** cada ação ganha um rótulo legível ("Backup gerado",
  "Login falhou" / "Backup generated", "Login failed"); o mouse mostra a chave gravada (`backup-gerado`). A busca acha
  pelo rótulo ou pela chave. O `web-audit.log` continua gravando a chave, então o encadeamento e a assinatura não mudam.
  Ação sem rótulo aparece com os hifens trocados por espaço; um teste exige rótulo para toda ação do código.
- **CSV no idioma de quem exporta:** auditoria (com as colunas *Ação* e *Descrição da ação*), problemas de Relatórios,
  Totais (situação e severidade traduzidas) e logs de execução (títulos, data no formato do idioma e, em outro idioma,
  a coluna *Mensagem traduzida*).
- **Firewall:** as notas gravadas pelos botões da lista de falhas e o motivo do bloqueio no servidor aparecem no idioma
  de quem vê (tela e `web-firewall list`). O motivo passa a ser gravado como código (`auto 86400s`); os gravados por
  versões anteriores aparecem como estão.
- `scripts/i18n_untranslated.py` também aponta exceções da lista que não existem mais no código (o teste falha até
  rodar `--update`).

### Corrigido
- Paginador: "Todos", "registro(s)" da Auditoria e as dicas dos botões («, ‹, ›, ») saíam em português no painel em
  inglês. O filtro vazio de uma agenda ("(todos)") também segue o idioma.

### Alterado
- Os títulos das colunas dos CSV exportados mudaram (antes fixos em português sem acento, como `situacao;severidade`).
  Planilhas ou scripts que leem esses arquivos pelo nome da coluna precisam de ajuste.

## [1.15.0] - 2026-12-22

### Adicionado
- **Logs de execução traduzidos no painel** (Auditoria → Logs de execução): o `logs/noc-toolkit.log` continua gravado
  em português, e cada mensagem do toolkit aparece no idioma do usuário. A chave de cada mensagem é o modelo da chamada
  do logger (`"Conectando em %s (%s:%s)"`), traduzido na seção `"_log"` do catálogo; o mouse sobre a mensagem mostra o
  texto gravado. A busca por palavras-chave vale para o texto gravado e para o traduzido. Mensagens de bibliotecas,
  tracebacks e os arquivos baixados/exportados ficam como estão.
- **`scripts/i18n_untranslated.py`** e um teste no CI: texto novo em português no código Python fora de `_()`/`N_()`
  faz os testes falharem. Exceções de propósito ficam em `scripts/i18n_untranslated.txt` ou na linha com `# i18n: ok`.
- `scripts/i18n_check.py` recolhe os modelos do logger e confere a seção `"_log"` (faltando e placeholders `%s`/`%d`).

### Corrigido
- Textos que ainda saíam em português com o painel ou a CLI em inglês: nomes das fontes dos logs, resultado das ações
  em lote em Gestão de equipamentos, usuário/grupo criado ou apagado, filtro aplicado no PDF/CSV de problemas, rótulo
  das tarefas de host keys em Coletas, "sim/não" em Configurações → Sistema, validações do backup externo e das agendas,
  ajuda do `--check`/`--feature` dos módulos, aviso de partição do CGNAT, erros do crontab.
- Saída das agendas em Auditoria → Logs: o cabeçalho de cada módulo é reconhecido também com a data no formato inglês
  (agendas com `lang: en`), e "ERROR"/"SKIPPED" contam como erro.

## [1.14.0] - 2026-12-22

### Adicionado
- **Linha de comando em português e inglês** (fase 3 da tradução): a ajuda (`--help` de cada comando e opção) e as
  mensagens do terminal seguem `general.language`, ou `--lang` (lido antes de montar a ajuda, então
  `noc-toolkit --lang en bgp --help` já sai em inglês). Datas do terminal no formato do idioma.
- **`docs/COMANDOS.en.md`**: a referência completa de comandos em inglês, com link entre as duas versões. O
  `scripts/check_docs.py` confere as duas contra a CLI e um teste exige a mesma estrutura de títulos e blocos.
- **Ajuda das opções em Configurações → Sistema** traduzida (os comentários do `settings.example.yaml` entram no
  catálogo), assim como os nomes das seções e das páginas próprias.
- **Painel PHP (modo A) em português e inglês**: segue `general.language`, ou `'language'` no `web/config.php`
  (variável `NOC_LANG`). Datas no formato do idioma e `<html lang>` correto.
- `scripts/i18n_check.py` também recolhe os textos do painel PHP e da ajuda do `settings.yaml`.

### Corrigido
- Resumo dos cards do Início e da lista de relatórios: o rótulo "Overall status: CRITICAL —" dos relatórios em inglês
  agora é retirado como o "Status geral: CRÍTICO —".

### Observação
- Os arquivos de log (`logs/noc-toolkit.log`, `logs/schedule.log`) e a auditoria continuam em português. Eventos e
  históricos gravados antes da troca de idioma mantêm o texto com que foram gravados.

## [1.13.0] - 2026-12-22

### Adicionado
- **Relatórios em português e inglês** (fase 2 da tradução): os relatórios HTML de todos os módulos, o de configuração
  não salva, o executivo, o PDF (incluindo a faixa do `--pdf-only-problems`), o arquivo de comandos de descrição
  sugeridos e as mensagens das ocorrências saem no idioma de `general.language`. As mensagens de erro de conexão
  (timeout, autenticação, host key, algoritmos SSH) também.
- **`--lang IDIOMA`** (opção global da linha de comando) e **`lang:`** nas agendas (campo **Idioma dos relatórios** no
  formulário do painel): trocam o idioma só daquela execução.
- **Datas no formato do idioma** no painel e nos relatórios: `31/12/2026 23:59` em português, `2026-12-31 23:59` em
  inglês. Cada catálogo define os seus formatos em `"_meta": {"formats": {...}}`.

### Alterado
- A identidade de cada problema (tratativas, ignorados, criticidade alterada) é calculada sobre o texto em português:
  trocar o idioma dos relatórios não perde nenhuma marcação. Um teste gera cada módulo nos dois idiomas e compara as
  chaves.
- Os rótulos do catálogo de ajuste de criticidade e das situações das tratativas aparecem no idioma do usuário.

### Observação
- Continuam em português nesta versão: a saída da linha de comando, o `docs/COMANDOS.md`, a ajuda das opções em
  Configurações → Sistema e o painel PHP (fase 3). Eventos e históricos gravados antes da troca de idioma mantêm o texto
  com que foram gravados.

## [1.12.0] - 2026-12-22

### Adicionado
- **Português (Brasil) e inglês no painel** (fase 1 da tradução): todas as telas, mensagens, avisos, confirmações e os
  scripts do painel (incluindo o **Tratar ▾** dos relatórios abertos pelo painel). Idioma por usuário em **Minha conta →
  Idioma**; na tela de login, links para trocar e, sem escolha, o idioma do navegador; padrão do sistema em
  `general.language` (`pt_BR` ou `en`, também em Configurações → Sistema).
- **Manual de operação em inglês** (`noc_toolkit/web/MANUAL.en.md`), aberto no idioma do usuário, com o botão **?**
  levando à seção certa, e **README em inglês** (`README.en.md`), com links entre as versões.
- **Base para novos idiomas:** catálogos JSON em `noc_toolkit/i18n/` (texto-fonte em português), `core/i18n.py` e
  `scripts/i18n_check.py` (o que falta, modelo para um idioma novo, `--strict` nos testes). Idioma novo = arquivo novo.

### Observação
- Relatórios HTML/PDF, a linha de comando e as mensagens dos módulos de coleta continuam em português; entram nas
  próximas fases (relatórios no idioma de `general.language`).

## [1.11.0] - 2026-12-18

### Segurança
- **Rotação automática da chave de sessão** (`web.session_key_rotation_days`, padrão 30; 0 desliga): a chave que
  assina os cookies (`state/web_secret.key`) é trocada sozinha. A anterior vai para `state/web_secret.prev.key` e
  continua aceita só para conferir cookies até `web.session_hours` depois da troca (`SECRET_KEY_FALLBACKS` do Flask
  3.1): ninguém é deslogado, e um cookie assinado com uma chave vazada deixa de valer no máximo uma rotação +
  `session_hours` depois. Funciona com vários processos (trava de arquivo; cada um relê a chave). Auditoria
  `chave-sessao-rotacionada`. A restauração de backup apaga as duas chaves.
- **Limite de pedidos por endpoint no painel** (`web.rate_limit`): janela deslizante por usuário logado (sem login,
  por IP). Padrão `120/min`, com limites próprios para login e 2FA (10/min por IP), disparar coleta e PDFs (6/min),
  CSVs (10/min), a API JSON das tratativas (60/min para gravar, 120/min para ler), testes e ações de backup.
  Configurável por endpoint (e por método), `off` por endpoint, `enabled: false` geral; mudanças valem sem reiniciar.
  Passou do limite: 429 com `Retry-After` (JSON nas chamadas JSON) e uma linha `limite-requisicoes` por janela na
  auditoria.
- **`noc-toolkit backup re-encrypt`**: os backups cifrados novos saem com scrypt N=2^17 (era 2^15; 128 MiB, mínimo
  recomendado pela OWASP). O comando regrava os `.enc` antigos de `state/backups` (e, com `--remote`, os do servidor
  externo) com os parâmetros atuais, decifrando e cifrando em fluxo, sem o backup em claro no disco; só troca o
  arquivo depois de conferir a tag do original. Opções `--dry-run`, `--force` e arquivos específicos. Auditoria
  `backup-recifrado`. Os antigos continuam abrindo sem regravar.
- **Endpoint S3 por `http://` bloqueado**: sem TLS, quem estiver no caminho lê e troca os backups. A aba Backup não
  grava e o envio, a lista e o download falham. Só em laboratório: `backup.remote.allow_http: true` (ou **Permitir
  endpoint http://**), com aviso permanente. O S3 também não segue mais redirecionamentos (levariam a assinatura para
  outro endereço).
- **Jump host sem `ssh-keygen`: fallback pelo paramiko.** O aprendizado da host key do equipamento usa o
  `ssh-keygen -F` no jump host (requisito agora documentado: `openssh-client` e permissão de exec). Sem ele, ou sem
  exec, o toolkit lê por SFTP o `~/.ssh/known_hosts` e o `/etc/ssh/ssh_known_hosts` do jump host e procura o
  equipamento com o paramiko (entende nomes com hash e `[host]:porta`; ignora `@revoked` e `@cert-authority`). O
  **Testar** do jump host diz qual caminho vale.

### Recomendado depois de atualizar
- Quem usa S3 por `http://` (MinIO de laboratório): marque **Permitir endpoint http://** ou troque para `https://`;
  até lá o envio para.
- Com backups cifrados: `noc-toolkit backup re-encrypt --remote --dry-run` mostra o que seria regravado; sem
  `--dry-run`, regrava.

## [1.10.2] - 2026-12-18

### Testes
- **Locks conferidos toda semana** (`.github/workflows/security.yml`, job `lock`): toda segunda (e sob demanda),
  `scripts/lock_deps.sh --check` instala os dois locks com hash num ambiente limpo em cada Python de 3.10 a 3.14.
  Pacote removido do PyPI, arquivo com hash diferente do lock ou versão sem wheel para algum Python aparecem antes de
  quebrar o `update.sh` nos servidores (falha = e-mail do GitHub Actions).
- **CI com Python 3.11** na matriz de testes (agora 3.10 a 3.14, com as versões mais novas permitidas das
  dependências). O 3.11 com as versões do lock já era coberto pelo job `panel-debian (bookworm)`.

## [1.10.1] - 2026-12-18

### Corrigido
- **`scripts/install_deps.sh -e .` sem o aviso genérico do setuptools** ("BuildBackendWarning: Editable installation...
  Please be careful with folders in your working directory"), que aparecia em toda instalação editável e parecia
  erro. Só esse aviso é omitido: qualquer outra mensagem continua aparecendo, e se a instalação falhar a saída sai
  inteira.

### Testes
- **CI com Python 3.14** (a versão dos servidores Ubuntu mais novos). Nele, a instalação é a mesma dos servidores:
  dependências do `requirements.hashes.lock` conferidas por hash (`install_deps.sh`), depois os testes, as demos e a
  sintaxe do painel e dos scripts.

## [1.10.0] - 2026-12-18

### Segurança
- **Dependências conferidas por hash**: novos `requirements.hashes.lock` e `requirements-keyring.hashes.lock`, com as
  mesmas versões do `requirements.lock` e o SHA-256 de cada arquivo publicado no PyPI. O novo
  `scripts/install_deps.sh` instala com `--require-hashes` (dependências exatamente como no lock, depois o toolkit com
  `--no-deps` e `pip check`): um pacote trocado no índice ou no caminho é recusado antes de instalar. Usado pelo
  `update.sh`, pelo `install_web.sh`, pelo build da release e pelo CI; detecta o keyring já instalado (ou
  `--keyring`). `scripts/lock_deps.sh` gera os três arquivos (`--keep` refaz só os hashes, sem mudar versões). O
  `requirements.lock` continua sem hash e com o mesmo formato (o `update.sh` das versões antigas instala a release
  nova com ele).
- **Atestação de origem nas releases**: o workflow `release.yml` assina os anexos (`.whl`, `arquivos.tar.gz`, locks e
  `SHA256SUMS`) com `actions/attest` (Sigstore: "gerado por este workflow, neste commit"). O `update.sh` confere com
  `gh attestation verify --signer-workflow <repo>/.github/workflows/release.yml` antes de instalar; falhou, apaga o
  download e para. Sem o `gh`, avisa e segue (`--require-attestation` exige; `--skip-attestation` pula). Releases
  anteriores à 1.10.0 não têm atestação. Conferir à mão: `gh attestation verify ARQUIVO -R ljbernardi/noc-toolkit`.
- **Bloqueio de login e de confirmação de senha persistente**: os erros agora ficam em `state/web_throttle.json` (600,
  com trava de arquivo), em vez da memória do painel. Valem depois de reiniciar o serviço e para todos os processos do
  painel. Arquivo fora dos backups; estragado ou sem gravação não derruba o login (conta na memória como antes).

### Recomendado depois de atualizar
- Instale o GitHub CLI (`gh`) no servidor para o `update.sh` conferir a atestação das próximas versões. A primeira
  atualização para a 1.10.0 ainda roda o `update.sh` antigo (só SHA256SUMS); a partir dela, a conferência é automática.
- Em clone do repositório: `git pull && bash scripts/install_deps.sh -e .`.

## [1.9.3] - 2026-12-18

### Segurança
- **Confirmações de senha sem limite de tentativas** (baixa): trocar a própria senha, desligar o 2FA, baixar, apagar
  e restaurar backup, gerar a senha de criptografia e aceitar host key trocada conferiam a senha sem contar erros.
  Quem tivesse um cookie de sessão copiado podia testar senhas à vontade. Agora valem os limites do login (5 erros
  por usuário + IP em 15 minutos, 50 somando todos os IPs); no 5º erro a sessão é encerrada e, até o fim do
  bloqueio, a confirmação é recusada (429) sem testar a senha. Auditoria: `reautenticacao-falhou` e
  `reautenticacao-bloqueada`.
- **Perfil leitura via perfil de credencial e jump host** (baixa): em Falhas de autenticação, na lista e no
  formulário de equipamentos (coluna, busca e campos) esses dados agora aparecem só para acesso total, como as telas
  de Credenciais e Jump hosts desde a 1.4.0.
- **Falhas de autenticação: abrir a tela não grava mais nada**: equipamento que saiu do inventário só some da tela e
  sai do arquivo no próximo **Testar** (acesso total).

### Documentação
- **Jump hosts: recomendado desligar `learn_host_keys`** (escolha do administrador; o padrão continua ligado). Ligado,
  um jump host comprometido consegue fazer o toolkit gravar uma chave falsa do equipamento no known_hosts, o que anula
  a verificação ponta a ponta. Explicado no `settings.example.yaml`, em `docs/COMANDOS.md` e no cadastro de jump hosts.

## [1.9.2] - 2026-12-18

### Segurança
- **Open redirect depois do login** (média): o destino `next=` só conferia "começa com `/` e não com `//`", e os
  navegadores tratam `\` como `/` e ignoram tab e quebra de linha na URL. Um link como
  `/login?next=/%5Cevil.com` (ou `/%09/evil.com`) levava o usuário, logo depois de digitar senha e 2FA, para outro
  site. Agora todo destino vindo do usuário (`next` do login e do 2FA, `back`/`next` dos formulários de tema, PDF e
  alarme de backup, e o Referer do PDF) passa por uma única checagem (`noc_toolkit/web/safeurl.py`): só caminho deste
  painel, sem barra invertida, caracteres de controle ou espaço, e sem esquema nem host. Fora disso, volta para a
  tela padrão.

## [1.9.1] - 2026-12-18

### Segurança
- **FTPS não conferia o certificado do servidor** (alta): o `ftplib` sem contexto aceita qualquer certificado, então
  quem estivesse no caminho pegava a senha do FTP, lia os backups enviados sem criptografia (com o `.env`) e podia
  entregar um backup trocado. Agora o certificado é conferido (TLS 1.2+, CAs do sistema ou `backup.remote.ca_file`, e
  o nome do host). Certificado autoassinado: o teste mostra a fingerprint SHA-256 e **Confiar neste certificado**
  grava `backup.remote.tls_fingerprint`; com ela vale só aquele certificado, no canal de controle e nos de dados.
  `tls_verify: false` (sem fingerprint) aceita qualquer um, com aviso na aba Backup.
- **Restauração aceitava backup sem criptografia vindo do servidor externo** (alta): o SHA-256 do manifesto só
  confere o arquivo com ele mesmo, então um backup montado por quem controla o destino (usuários do painel, `.env`,
  settings e `web/config.php`, que o painel PHP executa) era restaurado. Agora, do servidor externo: arquivo `.enc`
  sem criptografia é sempre recusado; sem criptografia é recusado quando a senha de criptografia está configurada
  (na lista, "sem criptografia: recusado"); sem senha configurada, só com **Restaurar mesmo sem criptografia**. Recusas
  na auditoria (`backup-externo-recusado`); o teste de restauração do externo falha nos mesmos casos.
- **`web/config.php` (código PHP) só volta com pedido explícito**: do servidor externo, nunca; do servidor ou por
  arquivo, com **Restaurar também web/config.php**; na CLI, `noc-toolkit restore --with-php-config`. Sem isso o atual
  fica.

### Recomendado depois de atualizar
- Com FTPS e certificado autoassinado, rode **Testar envio** na aba Backup e use **Confiar neste certificado** depois
  de conferir a fingerprint com quem administra o servidor; até lá o envio falha (antes ele aceitava qualquer
  certificado).
- Se ainda não tem, gere a senha de criptografia dos backups: só backups cifrados provam a origem.

## [1.9.0] - 2026-12-18

### Adicionado
- **Testar caminho** nos jump hosts encadeados: testa todos os saltos de uma vez (alcance, host key e login em cada
  um), para no primeiro que falhar e mostra o salto, a etapa e o motivo; os seguintes ficam como "não testado".
- **Importação TXT/CSV/XLSX** avisa quando o jump host informado tem caminho inválido (via inexistente, laço ou mais
  de 5 saltos), com as linhas afetadas, na prévia do painel e na CLI.

## [1.8.0] - 2026-12-18

### Adicionado
- **Jump hosts encadeados (até 5)**: campo **Alcançado por** no cadastro (`via` em `jump_hosts`). O equipamento aponta
  para o último jump host e o caminho sai da cadeia, como `ssh -J a,b,c`; cada salto tem login e host key conferidos
  daqui. Coluna **Caminho** na lista; **Testar**/**Confiar** chegam ao jump host pelo caminho dele. Laço, `via`
  inexistente e mais de 5 saltos são recusados ao gravar e apontados pelo `check-config`. Vale para coletas, teste de
  login, busca de host keys e `ssh-sha1`.

## [1.7.0] - 2026-12-18

### Adicionado
- **Verificação de SHA-1 sem login**: `noc-toolkit ssh-sha1` e o botão **Verificar todos os equipamentos agora**
  (Equipamentos → SSH com SHA-1). Só a troca de chaves SSH: tenta sem SHA-1 e, se o equipamento recusar, com SHA-1;
  grava em `state/ssh_algos.json`. Mostra quem precisa de SHA-1 de fato sem esperar as coletas. Saída 2 se algum
  deles está sem a exceção `legacy_ssh`.
- **Segurança semanal** (`.github/workflows/security.yml`): bandit e pip-audit toda segunda, mesmo sem mudança no
  código; também sob demanda (Run workflow).

### Corrigido
- **Troca de chaves (kex) vazia nos relatórios e na lista de SHA-1**: o paramiko descarta o algoritmo de kex logo que
  a troca termina, então o campo saía vazio e um kex `*-sha1` passava despercebido (host key e MAC eram detectados).
  O nome agora é guardado no momento da negociação.

## [1.6.0] - 2026-12-17

### Adicionado
- **Checagem de segurança no CI**: job `security` (exigido pelo "CI ok") com `bandit` no código e `pip-audit` nas
  dependências do `requirements.lock`; local com `bash scripts/security_check.sh`. Achados do bandit corrigidos
  (XML do S3 lido com `defusedxml`, endpoint S3 só `http`/`https`) ou anotados com o motivo. Exceção documentada:
  `PYSEC-2026-2858` (paramiko 4.x aceita RSA/SHA-1; travado em 4.x pelos equipamentos antigos).
- **Equipamentos → SSH com SHA-1** (admin): equipamentos que negociaram SSH com SHA-1 na última coleta, ou recusaram a
  conexão sem ele, com o que foi negociado e a exceção atual. Ações em lote: liberar SHA-1 nos marcados
  (`legacy_ssh: true`), tirar a exceção, e desligar o SHA-1 nos demais (`ssh.legacy_algorithms: false`, com trava se
  ainda faltar exceção). Cada coleta grava os algoritmos em `state/ssh_algos.json`.
- **Backups locais cifrados** (`backup.encrypt_local`, botão na aba Backup): backups em `state/backups` saem como
  `.tar.gz.enc` (mesma senha do envio externo); restauração e teste decifram numa cópia temporária apagada ao final.
  Lista mostra "cifrado"; baixar, enviar, apagar, testar e restaurar aceitam o `.enc`.

## [1.5.0] - 2026-12-17

### Segurança (fase 3)
- **CSP dos relatórios sem `'unsafe-inline'`**: no painel só rodam os `<script>` dos modelos do toolkit, autorizados
  por SHA-256 (histórico em `noc_toolkit/web/report_script_hashes.txt`; relatórios antigos continuam funcionando).
- **Auditoria assinada com HMAC** (chave `logs/.web-audit.key`, fora do backup): reescrever uma linha e refazer a
  corrente é detectado. `general.audit_syslog: true` copia cada registro para o syslog (AUTHPRIV).
- **Locks fora do `/tmp`**: agendas, backup automático e teste de restauração em `state/locks/`; painel PHP com
  pasta temporária própria (0700, conferida).
- **Unit do systemd endurecida** (`PrivateTmp`, `ProtectKernel*`, sem capabilities, famílias de socket restritas...).
- **Login travado por usuário + IP**: erros de outro IP não travam mais o usuário legítimo; o usuário inteiro só
  trava com 50 erros somados (ataque distribuído).
- Corpo `chunked` sem tamanho recusado (411); favicon SVG com `CSP: sandbox`; **PDF como root recusado** (Chromium
  sem sandbox), salvo `general.pdf_allow_root: true`.
- **`.env` com lock e gravação atômica**.
- **Algoritmos SSH SHA-1 por equipamento**: `ssh.legacy_algorithms` (padrão `true`, compatível) e `legacy_ssh` no
  equipamento/grupo para liberar só onde precisa.
- **Painel sem login (modo A)**: exemplo do nginx com `allow` das redes privadas e `deny all` ativos; "Gerar PDF" e
  "Gerar relatório executivo" desligados por padrão.

### Corrigido
- `noc-toolkit backup --auto`, `--send`, `--verify` e a restauração de `.enc` pela linha de comando (o que o cron
  roda) não liam do `.env` as variáveis `NOC_BACKUP_*` (servidor externo, S3, senha de criptografia): o envio
  automático pelo cron falhava por falta de senha. Agora carregam só essas variáveis (as senhas dos equipamentos
  continuam fora).

## [1.4.0] - 2026-12-17

### Segurança
- **HTTPS**: `scripts/install_web.sh --tls-cert ARQ --tls-key ARQ` gera o site do nginx com HTTPS (porta 80 só
  redireciona para a 443); novo modelo `web/nginx-web-https.conf.example`. `web.cookie_secure: auto` (novo padrão)
  marca o cookie de sessão como `Secure` quando o acesso chega por HTTPS, e o painel envia
  `Strict-Transport-Security` (`web.hsts`). Sem HTTPS, administradores veem um aviso no topo (`web.http_notice`);
  o instalador avisa quando gera o site só com HTTP.
- **Sessão revogável**: cada login registra a sessão no servidor (`state/web_sessions.json`); "Sair" a invalida na
  hora (um cookie copiado deixa de valer). Minha conta → **Sessões abertas** com **Encerrar as outras sessões**.
  Ao atualizar, todos entram de novo uma vez.
- **Telas de configuração só para acesso total**: Credenciais, Jump hosts, Host keys, Sistema, Desempenho e
  Identificação (antes o perfil leitura via usuários SSH, servidores e a configuração). Os itens saem do menu do
  perfil leitura.
- **CSV sem fórmula**: nas exportações (problemas, totais, logs, auditoria, `list-devices --format csv`), texto que
  começaria com `=`, `+`, `-`, `@`, tab ou CR ganha um apóstrofo; números como `-12,5` ficam como estão.
- **Criptografia automática no envio externo**: `backup.remote.encrypt: auto` (novo padrão) cifra sempre que existir
  a senha de criptografia; a aba Backup avisa quando os backups saem sem criptografia, FTP sem TLS e S3 por `http://`.

## [1.3.2] - 2026-12-17

### Segurança
- **Trava de comandos só de leitura aceitava `\r`** (média): `display version\rreboot` passava, e no CLI do
  equipamento o `\r` vale como Enter (2º comando). Agora qualquer caractere de controle no comando (`\r`, `\n`,
  tab, `\x0b`, `\x0c`, Ctrl-C, DEL, `\x85`, separadores de linha Unicode) bloqueia o envio.
- **Senha de criptografia gerada passava pelo cookie de sessão** (média): o cookie do painel é assinado, não
  cifrado. Agora a senha fica só na memória do painel, com um código de uso único válido por 2 minutos e só para
  quem gerou; o cookie leva apenas o código.

## [1.3.1] - 2026-12-17

### Segurança
- **Injeção de comando no crontab pela descrição da agenda** (alta): uma descrição com quebra de linha (ou `\r`,
  tabulação vertical, separadores Unicode) virava uma linha de comando do cron, executada como o usuário do serviço.
  Agora todo texto livre que vai para o crontab é reduzido a uma linha sem caracteres de controle (ao gravar no
  painel e ao ler o `schedule.yaml`), e o bloco inteiro é conferido antes de instalar: linha que não seja
  comentário ou entrada gerada pelo toolkit faz a gravação ser recusada. Vale para agendas, backup automático e
  teste de restauração.
- **Chave das sessões do painel nos backups** (alta): `state/web_secret.key`, que assina os cookies de sessão, ia no
  backup; com ela dava para forjar a sessão de qualquer usuário sem senha nem 2FA. Agora ela nunca vai no backup, a
  de um backup antigo é ignorada na restauração e a restauração troca a chave atual (todos entram de novo depois de
  reiniciar). Novo `noc-toolkit web-user rotate-key` para trocar à mão; o painel corrige a permissão do arquivo
  para 600 ao subir.

### Recomendado depois de atualizar
- `noc-toolkit web-user rotate-key` e reiniciar o painel; apagar do servidor externo (e de outras cópias) os
  backups gerados antes desta versão, que contêm a chave antiga.

## [1.3.0] - 2026-12-17

### Adicionado
- **Teste de restauração** na aba Restauração: baixa o backup (do servidor externo, ou o local), decifra se for
  `.enc`, confere manifesto, SHA-256 e tamanho de cada arquivo e os arquivos essenciais, e apaga a cópia, sem
  restaurar. Manual (o mais recente, ou **Testar** em cada backup das listas) e **periódico** pelo cron
  (`backup.verify`, diário ou semanal). Histórico dos testes na tela. CLI: `noc-toolkit backup --verify [NOME]`
  (`--local`).
- **Alarme de backup**: teste que falha abre um alarme vermelho no topo de todas as telas para todos os
  administradores, com **Reconhecer alarme** (observação opcional). Reconhecido, vira aviso aguardando um teste com
  sucesso, que encerra o alarme. Tudo na auditoria.

## [1.2.0] - 2026-12-17

### Adicionado
- **Criptografia dos backups enviados para fora** (`backup.remote.encrypt`): `.tar.gz.enc` com AES-256-GCM e chave
  derivada por scrypt; senha em `NOC_BACKUP_ENCRYPTION_PASSWORD` (gerar uma forte no painel, mostrada uma vez, ou
  definir a sua). `noc-toolkit backup --decrypt` e `restore` de arquivo cifrado.
- **Aviso no Início** quando o último backup automático falhou (com o motivo, inclusive do envio externo) ou está
  atrasado.
- **Restaurar do servidor externo** na aba Restauração: listar os backups do destino (FTP, SFTP, S3), baixar, decifrar
  e restaurar numa ação, com a sua senha e `RESTAURAR`. Upload de restauração aceita `.tar.gz.enc`.
- `cryptography` passa a ser dependência declarada (já vinha com o paramiko).

## [1.1.0] - 2026-12-17

### Adicionado
- Configurações → Backup em duas abas: **Backup** e **Restauração**.
- **Backup automático local**: diário ou semanal, no horário escolhido, mantendo os N automáticos mais recentes
  (os manuais nunca são apagados). Instala a linha no crontab num bloco próprio; **Executar agora**; resultado da
  última execução na tela e em `state/backup_auto.json`. Configuração em `backup.auto` do `config/settings.yaml`.
- **Backup automático em servidor externo** (`backup.remote`): FTP (com FTPS explícito), SFTP, SCP e Amazon S3 (ou
  compatível: MinIO, Wasabi...). Segredos só no `.env`; SFTP/SCP conferem a host key (botão **Confiar nesta chave**
  com a fingerprint); envio com nome temporário e renomeação no fim (FTP/SFTP); retenção remota dos automáticos
  (FTP, SFTP, S3); **Testar envio**; **Enviar** um backup existente pela lista. S3 com assinatura SigV4 própria,
  validada com os exemplos oficiais da AWS, sem dependência nova.
- CLI: `noc-toolkit backup --auto` (o que o cron roda) e `noc-toolkit backup --send ARQUIVO`.

## [1.0.2] - 2026-12-17

### Corrigido
- Configurações → Credenciais: alterar usuário, senha, chave ou senha da chave do perfil **default** dava erro 500
  (`KeyError: 'default'`) quando o `config/settings.yaml` não tinha esse perfil (ele vale pelo padrão interno). O
  painel agora cria o perfil no arquivo com os valores que estavam valendo e aplica a alteração.
- Ao trocar o usuário do perfil default para um usuário fixo, o `username_env: NOC_SSH_USER` do padrão interno
  voltava a valer na mesclagem (e ganhava do usuário digitado se a variável existisse no `.env`). Agora o painel
  grava `username_env: null` nesse caso; o mesmo vale para as outras chaves do padrão interno tiradas pelo painel.
- Apagar o perfil default (padrão interno) mostra uma mensagem explicando que ele não pode ser apagado, em vez de erro.

## [1.0.1] - 2026-12-17

### Corrigido
- Mensagem de falha de login dizia sempre "tentados os métodos password e keyboard-interactive", mesmo com chave.
  Agora diz o que foi tentado de fato: cada método (chave e o tipo dela, senha por `password` ou
  keyboard-interactive), o resultado, se o equipamento encerrou a conexão e se a senha ficou sem ser tentada. Ex.:
  "Falha de autenticação: chave ed25519 recusada e conexão encerrada pelo equipamento; senha não tentada". Vale para
  coletas, Falhas de autenticação, Testar login e logs.
- Equipamento que derruba a conexão no meio da autenticação passa a contar como falha de autenticação (antes podia
  aparecer como erro genérico de SSH).

### Documentação
- Aviso no README, no `docs/COMANDOS.md`, no manual e na tela de Credenciais: vincular chave só a perfis cujo
  usuário entra por chave em todos os equipamentos do perfil; quem entra por senha usa outro perfil, sem chave.

## [1.0.0] - 2026-12-17

Primeira versão estável. Coletas via SSH somente leitura (BGP, OSPF/MPLS, system, environment, GPON, BNG, CGNAT),
relatórios HTML/PDF, relatório executivo, painel web com login, 2FA, grupos, agendas no cron, auditoria encadeada,
backup/restauração e manual de operação.

### Adicionado
- Auditoria → Logs de execução: **⬇ Arquivos completos (.zip)** (.zip com o log atual e as rotações) e
  **Exportar filtrado / Exportar tudo** em TXT (formato original, com traceback) ou CSV (`;` e BOM), lendo os
  arquivos inteiros com os mesmos filtros da tela (tag, equipamento, IP, palavras-chave, nível).
- Auditoria → Alterações no painel: **⬇ Baixar log completo** (`web-audit.log` original, com o encadeamento
  SHA-256) e **Exportar (CSV)** da busca atual.
- Cada download registrado na auditoria com o filtro usado (`logs-baixar`, `logs-exportar`, `auditoria-baixar`,
  `auditoria-exportar`). Só acesso total. Células do CSV protegidas contra fórmula.

## [0.101.0] - 2026-12-17

### Adicionado
- Botão **?** ao lado do título de cada tela do painel, abrindo a seção do manual sobre ela (o mapa tela → seção usa o
  número da seção, então renomear o título não quebra o link).
- Busca no manual: mostra só as seções com todas as palavras (sem diferenciar acento), destaca as ocorrências; Enter
  vai para a primeira, Esc limpa.
- **Exportar PDF** do manual (`/manual.pdf`), em A4 retrato, com a identificação da empresa no topo. Auditoria:
  `manual-pdf`. `html_to_pdf` ganhou `portrait=True`.

## [0.100.0] - 2026-12-17

### Adicionado
- Manual de operação (`noc_toolkit/web/MANUAL.md`) com sumário: acesso, rotina do turno, cada tela do painel,
  agendas, administração, comandos de linha, problemas comuns e onde fica cada arquivo.
- Menu **Manual** ao lado de Configurações (`/manual`), visível para qualquer usuário logado, com botão para voltar ao
  sumário. Conversor de Markdown próprio, sem dependência nova; todo texto é escapado.

## [0.99.0] - 2026-12-17

### Adicionado
- **Auditoria → Logs de execução**: segunda aba da Auditoria com `logs/noc-toolkit.log` (e rotações) e `logs/schedule.log`,
  mais recentes primeiro, paginado, com filtros de tag, equipamento, IP (exato), palavras-chave (incluindo traceback) e
  nível mínimo, e destaque do termo buscado. Só acesso total.

### Alterado
- Todos os filtros e buscas do painel (Relatórios, Totais, Gestão de equipamentos, execuções das agendas, Auditoria) ficam
  num quadro recolhido "Filtros e busca", como "Problemas da última leitura"; abre sozinho quando há filtro ativo e o
  título resume o filtro. Botões de ação de equipamentos ficam fora do quadro.

## [0.98.0] - 2026-12-17

### Adicionado
- **Limite de agendas simultâneas:** `general.schedule_max_parallel` (0 = sem limite) e
  `general.schedule_queue_minutes` (fila, padrão 30 min). Sem vaga, a agenda espera; passado o prazo é **pulada** e
  fica registrada como "pulada" (com o motivo) no histórico do painel. Vagas por trava `flock` em `state/locks/` —
  processo morto libera a vaga. Pelo painel: Configurações → Agendamentos → **Execuções simultâneas**, com o que está
  rodando agora; também em Configurações → Sistema. Auditoria `agendas-limite`.

## [0.97.0] - 2026-12-17

### Adicionado
- **Equipamentos → Falhas de autenticação:** os equipamentos em que o login SSH foi recusado, um por equipamento
  (contagem, primeira/última vez, módulo, perfil, jump host, motivo). A coleta grava; a primeira coleta ou teste em
  que o login passa remove. **Testar autenticação** ao lado de cada um (sessão SSH só de login, pelo jump host do
  equipamento) e **Testar todos**. Contagem no menu. `state/auth_failures.json`; auditoria
  `falha-autenticacao-teste`.

## [0.96.0] - 2026-12-17

### Adicionado
- **2FA exigido por grupo:** Configurações → Grupos → **Exigir 2FA dos membros**. Vale para todos os membros, de
  qualquer perfil: quem ainda não tem o aplicativo cadastra no próximo acesso, ninguém do grupo desliga o próprio 2FA
  e o administrador não desliga individualmente enquanto a pessoa estiver no grupo. O grupo mostra "2FA obrigatório"
  e os membros pendentes; Usuários mostra "obrigatório (grupo X)". Auditoria `grupo-salvar` com `exige_2fa`.

## [0.95.0] - 2026-12-16

### Adicionado
- **2FA por usuário:** botão **Ativar 2FA / Desativar 2FA** em Configurações → Usuários (e
  `noc-toolkit web-user 2fa-on|2fa-off NOME`). Ativado pelo administrador, o usuário cadastra o aplicativo no
  próximo acesso e não pode desligar sozinho; desativado, volta a só senha (cadastro apagado). Coluna 2FA mostra
  ativo / pendente / desativado.
- **Aviso de 2FA desativado** no topo do painel (mesmo formato do aviso de versão nova), recomendando ativar —
  na própria conta e, para acesso total, quantos usuários estão sem. `web.mfa_notice: false` desliga.
- README reorganizado com sumário e a instalação separada em **sem autenticação** (CLI + relatórios estáticos) e
  **com autenticação** (painel web com login).

### Alterado
- **2FA desativado por padrão:** `web.require_2fa_admin` passa a ser `false` (antes, todo acesso total era obrigado a
  cadastrar). Quem já tem o aplicativo cadastrado continua usando; para voltar a exigir de todos, `true`.

## [0.94.0] - 2026-12-15

### Adicionado
- **Sistema (settings.yaml): conferir antes de gravar** — tabela com o valor de hoje e como vai ficar (ou "padrão",
  com a linha comentada), e **Confirmar e gravar**.
- **Sistema: versões anteriores** — últimas 30 cópias `settings.yaml.bak-…` com data, quem substituiu e de onde;
  **ver diferenças** (versão × atual) e **Restaurar** (confere a cópia, guarda o atual como versão, mantém
  dono/ACL). Autor das gravações em `state/settings_backups.json`. Auditoria `configuracoes-restaurar`.
- **Limites só de um equipamento** (editar equipamento → Limites dos módulos): system, environment, gpon, bng e
  cgnat, com o valor global como referência; em branco = global. Grava no `devices.yaml` com backup. Auditoria
  `equipamento-limites`.

## [0.93.0] - 2026-12-15

### Adicionado
- **Configurações → Sistema (settings.yaml):** edição das opções do `config/settings.yaml` pelo painel, por seção
  (Geral, SSH, Painel web e cada módulo). Os campos vêm do `settings.example.yaml` (comentário como ajuda) e dos
  padrões do código; mostra o padrão nos campos vazios; listas um item por linha (regex conferida); opções com
  escolha fixa viram lista. **Campo em branco = vale o padrão**: a chave sai do arquivo e a linha fica comentada
  (`# chave: valor antigo  # vazio no painel: vale o padrão`). Grava conferindo o arquivo antes, com backup
  `settings.yaml.bak-…` e mantendo os comentários; avisa as opções que pedem reiniciar o serviço. Auditoria
  `configuracoes-sistema`.

### Corrigido
- Seção do `settings.yaml` só com linhas comentadas (ex.: `web:` sem nenhuma chave ativa) agora vale pelo padrão
  em vez de quebrar a leitura.

## [0.92.0] - 2026-12-15

### Adicionado
- **Cache dos Totais gravado na coleta:** cada módulo, ao gravar o relatório, já grava a leitura dele no cache dos
  Totais do servidor (`state/cache/relatorios/`; com `general.state_group`, 640 com esse grupo) — o painel não
  precisa ler os relatórios novos.
- **Arquivo mensal dos relatórios antigos** (`general.archive_after_days`, padrão 90; 0 desliga): uma vez por dia o
  painel move os relatórios (HTML, PDF, JSON, sugestões) com mais de 90 dias para `reports/arquivo/AAAA-MM.tar.gz`
  e grava `AAAA-MM.resumo.json` com as ocorrências. Os Totais continuam contando esse histórico pelo resumo (na
  lista, "arquivado AAAA-MM" no lugar do link). Os originais só saem depois do arquivo gravado e conferido; rodar de
  novo acrescenta ao mês. Novo comando `noc-toolkit reports-archive [--days N] [--dry-run]`; o `cleanup` arquiva
  antes de apagar (`--no-archive` para não arquivar).
- **Relatórios → Arquivo mensal:** meses arquivados, quantidade e tamanho, com **⬇ baixar .tar.gz** (só quem vê
  todos os módulos). Auditoria `relatorios-arquivados` e `baixar-arquivo-mensal`.

## [0.91.0] - 2026-12-15

### Corrigido
- **Totais do servidor quase travando o painel na primeira abertura:** o leitor das Ocorrências voltava a varrer o
  relatório inteiro a cada linha que não era da tabela (custo quadrático) — agora lê linha a linha, ~15× mais rápido,
  com o mesmo resultado (teste compara com o leitor antigo).
- A aba Totais do Início considerava só os 2000 relatórios mais recentes (o CSV já usava todos): agora usa todos.

### Adicionado
- **Leitura em paralelo** dos relatórios dos Totais em vários processos (usa todos os núcleos; `web.totals_workers`,
  0 = núcleos − 1). Com mais de 40 relatórios ainda não lidos, a leitura roda **em segundo plano** com progresso na
  aba Totais (atualiza sozinha) e o painel segue respondendo.
- **Configurações → Desempenho:** conexões SSH simultâneas das coletas (`general.workers`), threads do painel
  (`web.threads`, usado pelo `noc-toolkit web` quando não se passa `--threads`) e processos dos Totais; mostra os
  núcleos, os relatórios pendentes e a última leitura, com **Ler os pendentes agora** e **Limpar o cache e ler tudo
  de novo**.

## [0.90.1] - 2026-12-15

### Corrigido
- Testes do painel (**Gerar relatório executivo**): rodando o `pytest` dentro da própria instalação
  (`/opt/noc-toolkit`, com o `.venv` dentro), `test_exec_generate_button_and_endpoint` e
  `test_exec_generate_failure_explains_permission` falhavam — o painel achava o `.venv/bin/noc-toolkit` real e
  ignorava o toolkit falso do teste. Os testes agora fixam `NOC_TOOLKIT_DIR` na pasta temporária. Sem mudança no
  painel: em produção ele continua usando o toolkit da instalação.

## [0.90.0] - 2026-12-15

### Adicionado
- **Testar login do perfil num equipamento** (Configurações → Credenciais → **Testar login**): escolha um equipamento
  do inventário (busca pelo nome) e o painel abre uma sessão SSH real com aquele perfil — pelo jump host do
  equipamento, quando houver — e mostra login aceito (senha ou chave, tempo, prompt, algoritmos SSH) ou o motivo da
  falha (autenticação, host key desconhecida, timeout, enable...). Só abre a sessão: o inventário não muda. Antes
  do login confere o perfil e o do jump host. Auditoria `credencial-teste`.

## [0.89.1] - 2026-12-15

### Corrigido
- Perfil de credencial criado pelo painel e usado num jump host: o **Testar** caía em "Senha do perfil ... não
  encontrada ... não há terminal" (até a 0.88.0 o teste não lia o `.env`). Agora, antes do login, o painel confere
  o perfil e diz exatamente o que falta (usuário, senha, chave, senha da chave ou `.env` sem permissão de leitura
  para o serviço), com o caminho para resolver na tela.

### Adicionado
- **Novo perfil de credencial completo pelo painel:** escolha **Senha** (com confirmação; gravada no `.env`),
  **Chave SSH** (gera a ed25519 na hora e mostra a pública) ou **Definir depois**. Ao criar, o painel diz se o perfil
  está **pronto** para as coletas, o cron e os jump hosts — sem nada na linha de comando.
- Situação de cada perfil em Credenciais (**pronto** / **incompleto**, com o motivo) e aviso "incompleto" no perfil
  dos jump hosts.
- Erro ao gravar no `.env` (dono/permissão) aparece na tela em vez de passar em branco.

## [0.89.0] - 2026-12-15

### Adicionado
- **Importação com jump host:** coluna `jump_host` (9ª na ordem padrão ou por cabeçalho; `direto` = sem jump host),
  lista "Jump host das linhas sem a coluna" na tela de importação (envio e prévia, com a contagem por jump host) e
  `inventory-import --jump-host NOME`. Nome não cadastrado = erro na linha.
- **Login por chave SSH nos perfis de credencial** (jump hosts e equipamentos): gerar chave ed25519 no painel
  (`state/ssh_keys/`, 600, mostra só a pública e a fingerprint para o `authorized_keys`), usar uma chave do servidor
  (recusa arquivo aberto para outros usuários ou que não seja chave; senha da chave no `.env`) ou tirar a chave.
  Jump hosts mostram se entram por senha ou chave.
- **"Via jump host"** na tela Host keys (seção com jump host, situação e origem da chave), nas trocas pendentes e nos
  sem chave, e nos relatórios (ao lado do IP, com a situação da host key na coleta).

### Corrigido
- `hostkeys scan`, a busca automática após importar/restaurar e a troca de chave em alerta agora passam pelo jump
  host do equipamento (antes tentavam direto). Chave que o jump host conhece diferente não é gravada.
- **Testar** jump host no painel: o login usa o `.env` (o painel não carrega as senhas no processo).

## [0.88.0] - 2026-12-15

### Adicionado
- **Jump hosts / gateway SSH:** equipamentos acessados por um servidor SSH intermediário (bastião), como o `ssh -J`.
  Cadastro em `jump_hosts:` do `config/settings.yaml` (host, porta, perfil de credencial — senha no `.env` —,
  descrição e `learn_host_keys`); no inventário, `jump_host: <nome>` em `devices`, `groups` ou `defaults`
  (`direto` anula). A sessão com o jump host é reaproveitada por todos os equipamentos da coleta (canal
  `direct-tcpip`); autenticação e verificação da chave do equipamento continuam ponta a ponta.
- **Aceite automático da host key pelo jump host:** equipamento sem chave no known_hosts deste servidor → o toolkit
  consulta o jump host (`ssh-keygen -F`, known_hosts do usuário e `/etc/ssh/ssh_known_hosts`); se ele já conhece o
  equipamento com a **mesma** chave que o equipamento apresentou, ela é gravada aqui e a coleta segue. Chave
  divergente ou desconhecida é recusada.
- Painel: **Configurações → Jump hosts** (cadastrar, editar, apagar — bloqueado em uso —, **Testar** com a
  fingerprint e **Confiar nesta chave**); campo **Jump host** no cadastro/edição do equipamento; ação em lote
  **Vincular jump host** em Gestão de equipamentos (lista com os cadastrados, direto ou remover); coluna Jump host
  e busca por jump host. Tudo na auditoria.
- `check-config` valida os jump hosts e os equipamentos que apontam para jump host inexistente; a lista de
  equipamentos sem host key indica os que serão aceitos pelo jump host.

## [0.87.1] - 2026-12-14

### Corrigido
- **IP do cliente** na auditoria, no firewall e no bloqueio por país: aceita `X-Forwarded-For` (último salto, ou `web.proxy_hops`) e, na falta, `X-Real-IP`, só quando a conexão vem do nginx (loopback) ou de `web.trusted_proxies`.
- Quando o nginx não repassa o IP (tudo aparece como 127.0.0.1), quem tem acesso total vê um aviso no topo do painel com as linhas exatas para o `location` do nginx.
- Firewall: falhas de login vindas de 127.0.0.1 nunca bloqueiam — com o nginx sem repassar o IP, isso travaria todos os usuários.
- `web/nginx-web.conf.example`: acrescentado `proxy_set_header X-Real-IP $remote_addr;`.

## [0.87.0] - 2026-12-14

### Adicionado
- Totais do servidor: gráfico de evolução **Total / Por módulo**; **De onde veio a alta** (equipamentos e tipos de problema que mais cresceram no período); **Problemas mais repetidos** (mesmo tipo em vários equipamentos).
- **Paginação** com 20 / 50 / Todos e contador "Mostrando X–Y de N" em Totais, Relatórios, Tratativas, Execuções das agendas, Auditoria e Equipamentos (a escolha fica na sessão).

### Alterado
- **Desempenho dos Totais:** resultado guardado em memória enquanto relatórios, tags e filtros não mudam; `settings.yaml` e inventário só são relidos quando mudam (antes, várias leituras do YAML por página); YAML lido com libyaml. Página dos Totais ~6× menor (só a página atual da lista). Num volume de 71 relatórios / 5.000 problemas: de ~0,5 s para ~0,01 s nas aberturas seguintes.
- Auditoria: sem o limite de 500 registros (paginada).

## [0.86.1] - 2026-12-14

### Corrigido
- Totais do servidor, gráfico "Evolução": com mais de 5.000 problemas a escala do eixo ia para 1.000.000.000 e as linhas ficavam coladas no zero. A escala agora se ajusta a qualquer tamanho (passos 1-2-5 × 10ⁿ), com separador de milhar nos números. Mesma correção no gráfico de relatórios por dia do Início e no de duração das agendas.

## [0.86.0] - 2026-12-14

### Adicionado
- System: **idade do alarme** — coluna "Desde" (data/hora de início lida da saída) com "há N dia(s)" ou **novo** (menos de `alarm_new_hours`, padrão 24 h); a ocorrência diz "NOVO" ou "ativo há N dia(s), desde DD/MM/AAAA".
- System: **alarme esperado por equipamento** (`system.expected_alarms` no inventário) — aparece como ESPERADO, sem alerta e fora dos cards. O `alarm_ignore` do equipamento passa a somar com o global.
- Relatórios (System, Environment, GPON, BNG, CGNAT): **⬇ baixar amostra** em cada saída não reconhecida — `.txt` com módulo, equipamento, comando, data e saída, pronto para enviar.

### Alterado
- Huawei `display alarm active` em colunas: a data/hora sai na coluna "Desde" em vez de entre colchetes na descrição.

## [0.85.2] - 2026-12-14

### Corrigido
- System (Huawei), `display alarm active` no formato de colunas fixas com **Level numérico** (legenda `1:Critical 2:Major 3:Minor 4:Warning`) e data/hora/descrição quebradas em várias linhas: antes "saída não reconhecida"; agora cada alarme sai com a severidade certa, a descrição remontada e a data/hora.
- IGP & MPLS (Huawei), `display mpls ldp adjacency` no formato `SN SourceAddr PeerID VrfID AdjAge RcvdHello Type` (sem interface): antes "nada foi reconhecido (possível falso OK)"; agora as adjacências locais são lidas e cruzadas com o IGP pelo endereço do vizinho no enlace (remotas e as marcadas com `*` não contam).

## [0.85.1] - 2026-12-14

### Corrigido
- BNG Huawei, `display radius-server configuration`: o equipamento para em "Are you sure to display next [Y/N]" a cada grupo — a coleta agora responde **y** e junta todas as páginas (outra pergunta [Y/N] recebe **n**; vale para todos os comandos dos Huawei, exceto OLT).
- RADIUS no formato por grupo (`Server-group-name` / `Authentication-server: IP:x Port:y Weight[n] [UP] [MASTER]`) passa a ser interpretado (antes: "saída não reconhecida"); o histórico "Status changing" é ignorado como estado atual.

## [0.85.0] - 2026-12-14

### Adicionado
- **Aviso de agenda que não rodou** (Início e Agendamentos, para quem tem acesso total): agenda ativa que passou do horário previsto (+20 min) sem execução registrada, com o horário previsto, a última execução e o motivo provável (cron não instalado, desatualizado ou ilegível).
- **Gráfico de duração das agendas** (últimos 30 dias, uma linha por agenda, com média/máximo/última e destaque nas execuções com erro ou crítico).

## [0.84.0] - 2026-12-14

### Adicionado
- Identificação da Empresa: **ver um relatório com este tema** — abre o relatório mais recente já com o tema marcado, sem gravar.
- **Tema do modo TV** separado (`general.tv_color_theme`), ou "Igual ao da empresa"; vale na TV para qualquer usuário.
- **Aviso de versão nova** para quem tem acesso total, com os comandos de atualização (tags lidas com `git ls-remote`, em segundo plano, a cada 6 h; `web.update_check: false` desliga).
- **Execuções das agendas** registradas em `state/schedule_runs.jsonl` (origem cron/painel/terminal, duração, resultado e relatório de cada módulo; interrompidas detectadas). Tabela com filtros em Agendamentos, coluna "Última execução" e página com a saída do cron (`logs/schedule.log`) para quem tem acesso total.

### Corrigido
- Agendas no Python 3.10/3.11 (Debian 12): `schedule run --file ARQ TAREFA` — a ordem usada pelo cron e pelo botão "rodar agora" — era recusada ("unrecognized arguments"); agora funciona em qualquer versão.

## [0.83.0] - 2026-12-14

### Adicionado
- Relatórios: **exportar "Problemas da última leitura"** já filtrado em **CSV** (problemas únicos, com "também em") ou **PDF** com título opcional (ex.: "Chamado 12345"), logotipo, filtro aplicado e quem gerou. Auditoria `exportar-problemas`.
- Relatórios: **período** — Tudo, últimas 24 h, 7 dias, 30 dias ou datas escolhidas (de/até), combinável com tags, equipamentos e módulos.
- Relatórios: **filtros salvos com nome**, por usuário (até 30), no topo da tela.
- `web.module_priority` no `settings.yaml`: ordem de prioridade dos módulos — decide em qual módulo o problema repetido fica listado (a ordem atual aparece na tela).

## [0.82.0] - 2026-12-14

### Adicionado
- **Tema por usuário:** Minha conta → Tema de cores — cada pessoa escolhe um tema só para si (ou "Tema da empresa"); vale no painel e nos relatórios abertos pelo painel. Arquivos e PDFs seguem o tema da empresa. Auditoria `tema-usuario`.
- **Logotipo do modo escuro** (`general.logo_dark`): versão clara do logotipo para fundo escuro, trocada sozinha no painel, login, modo TV e relatórios conforme o tema; o PDF usa o normal. Upload em Identificação da Empresa; CLI `identity --logo-dark ARQUIVO` / `--no-logo-dark`.
- **Prévia ao vivo dos temas:** clicar num tema (Identificação da Empresa ou Minha conta) já mostra o painel com ele; Gravar mantém.

## [0.81.0] - 2026-12-14

### Adicionado
- **Temas de cores** (`general.color_theme`) no painel e nos relatórios, cada um com versão clara e escura: **Padrão** (azul), **Rosa** (tons de rosa/magenta), **Roxo** (tons de roxo) e **Azul** (azul-marinho). Trocam fundo, cartões, bordas, textos e destaques; o PDF usa a versão clara.
- Configurações → Identificação da Empresa: seleção do tema com prévia (claro e escuro) no lugar do seletor de cor.
- CLI `identity --theme padrao|rosa|roxo|azul`; `identity` e `check-config` mostram o tema.

### Alterado
- Painel no modo escuro: texto dos botões escuro sobre a cor de destaque (mais contraste).
- A cor avulsa (`general.brand_color`, `identity --color`) continua funcionando, mas o tema prevalece; escolher um tema remove a cor avulsa.

## [0.80.1] - 2026-12-14

### Corrigido
- Cards do topo dos relatórios: a largura mínima de cada coluna passa a ser a do maior número (ex.: 110.597.565), calculada ao abrir, ao redimensionar e antes de imprimir; os cards que não cabem na linha descem para a próxima. Sem JavaScript, o número quebra dentro do card em vez de vazar.

## [0.80.0] - 2026-12-14

### Adicionado
- Totais do servidor: **período** (tudo ou últimos 7, 15, 30, 45, 60, 90 dias) e **situação** (todos, só abertos, só resolvidos).
- Totais: **⬇ CSV** com a lista de problemas filtrada (`;`, UTF-8 com BOM, para o Excel); auditoria `exportar-totais`.
- Totais: gráfico **Evolução — problemas abertos por dia** (abertos e críticos abertos), com tendência ▼ melhorando / ▲ piorando e "Ver dados".
- Cache em disco da leitura dos relatórios (`state/cache/relatorios/`), invalidado pelo mtime e limpo de hora em hora.
- Tratar ▾: **Desfazer** no aviso de confirmação; **comentários prontos** (`web.marks_comments`); histórico expansível em cada linha da tela Tratativas.

## [0.79.0] - 2026-12-14

### Adicionado
- Janela do **Tratar ▾**: aviso de confirmação no canto da tela ao salvar ou remover ("Tratativa salva…", "Marcação removida…").
- Atalhos: **Enter** salva, **Esc** cancela; o foco já vai para as opções ao abrir.
- **Histórico do problema** na própria janela: marcações anteriores com ação, situação (aguardando, validado, não validado, removida), quem, quando, comentário e observação. O histórico passa a guardar o comentário.

## [0.78.1] - 2026-12-14

### Corrigido
- Janela do **Tratar ▾** segue o tema do relatório (claro/escuro): fundo, texto, bordas, campo de comentário, opções e botões usam as cores do tema.

## [0.78.0] - 2026-12-14

### Adicionado
- Tratativa dos problemas: botão **Tratar ▾** em cada ocorrência do relatório aberto pelo painel (acesso total ou grupo com "executar").
  - **Resolvido**: a próxima execução valida; se o problema continua, volta no relatório e a tratativa vira "Solução não validada, verifique o relatório XYZ." com link.
  - **Ignorar**: sai das ocorrências e da contagem e vai para "Problemas Suprimidos/Ignorados" no fim do relatório.
  - **Alterar criticidade**: só no equipamento marcado; o relatório mostra ▲/▼ com legenda (quem alterou, de/para) ao passar o mouse.
- Tela **Equipamentos → Tratativas** (ativas, não validadas e histórico; Remover). Auditoria `tratativa` / `tratativa-removida`.
- `state/tratativas.json` (660, grupo `general.state_group`).

### Alterado
- Relatório servido pelo painel: CSP do cabeçalho permite o script do próprio painel (`script-src 'self'`, `connect-src 'self'`); o arquivo em disco continua com a CSP estrita.

## [0.77.0] - 2026-12-13

### Adicionado
- Relatórios: Tags, Equipamentos e Módulos viram listas de seleção com checkbox (busca e "limpar"); vários de cada.
- Com duas ou mais tags, opção **OU** / **E**; vários equipamentos ou módulos = OU.
- "Problemas da última leitura": problemas do relatório mais recente de cada módulo do filtro; o mesmo problema do mesmo equipamento em mais de um módulo é listado só no primeiro e referenciado nos outros (REPETIDO → link).

### Alterado
- O seletor único de Tag e o de Módulo foram substituídos pelas listas; `?tag=` e `?modulo=` continuam funcionando.

## [0.76.0] - 2026-12-13

### Adicionado
- Início com duas abas: **Última leitura** (visão atual) e **Totais do servidor** (`/?view=totais`).
- Totais do servidor: problemas de todos os relatórios gerados até agora, cada problema contado uma vez (módulo + equipamento + objeto + descrição, números normalizados), com pior severidade, quantidade de ocorrências, primeira/última vez, situação aberto/resolvido e link para o relatório.
- Cards, totais por módulo e ranking de equipamentos com mais problemas (clique filtra o equipamento).
- Filtro por tag com todas as tags já criadas; com duas ou mais marcadas, escolha entre **OU** e **E**. Filtro na URL.

## [0.75.0] - 2026-12-13

### Adicionado
- **Cor da empresa** (`general.brand_color`): em Configurações → Identificação da Empresa (seletor de cor, "voltar à
  cor padrão") e `noc-toolkit identity --color #RRGGBB` / `--no-color`. Vale para botões, links e destaques do
  painel e dos relatórios (inclusive PDF); no tema escuro usa uma versão mais clara. Cores claras demais são
  recusadas (contraste mínimo 3:1 com o texto branco dos botões). `identity` e `check-config` mostram a cor.
  A página reúne agora nome, setor, logotipo, favicon e cor.

### Corrigido
- Teste do `check_panel.sh` que falhou uma vez na CI (Python 3.13): os scripts liam o `web/config.php` com
  `php -r` usando o php.ini do sistema — um aviso do PHP (extensão, JIT) na saída virava parte do valor lido, e o
  navegador configurado deixava de ser reconhecido. Agora `php -n` (sem php.ini, avisos no stderr), com teste que
  simula o aviso. A detecção do Chromium snap deixou de usar `head | grep -q` (sujeito a SIGPIPE com `pipefail`), e o
  teste mostra a saída inteira se falhar de novo.

 - 2026-12-13

### Alterado
- Menu **Identificação** saiu de Equipamentos e foi para **Configurações**, com o nome **Identificação da Empresa**
  (título da página também). Mesmo endereço (`/identificacao`) e mesmas permissões.

 - 2026-12-13

### Corrigido
- `scripts/install_server_ban.sh` (e `scripts/check_layout.py`) chegavam sem permissão de execução
  (`sudo: … Permission denied`). Agora são executáveis no git, e um teste confere que todo script `.sh` está assim.

 - 2026-12-13

### Corrigido
- `scripts/install_server_ban.sh` terminava sempre com "Falta (no config/settings.yaml…)", mesmo com tudo já
  configurado — parecia erro. Agora lê a configuração de verdade (pelo toolkit, como o usuário do serviço) e diz
  **OK** quando o `server_ban.method` já é o instalado; senão mostra o que está valendo e o trecho para colar
  **na coluna 0** (o trecho antigo vinha com 2 espaços na frente e, colado assim, virava parte de outra seção).

 - 2026-12-13

### Adicionado
- **Situação da atualização automática dos países** na tela do Firewall: Em dia, Última falhou (com o erro),
  Parada (mais de 8 dias sem rodar) ou Sem agendamento; data da última atualização automática e as 5 últimas de
  qualquer origem (agendamento, linha de comando, botão do painel). Também no `web-firewall list`.

 - 2026-12-13

### Adicionado
- **Timer semanal das redes dos países**: `sudo scripts/install_server_ban.sh geo` instala
  `noc-toolkit-geo-update.timer` (segunda 4h, como o usuário do painel) rodando `web-firewall geo-update`; `remove`
  também o tira. `geo-update` sem países configurados não falha (só atualiza a base de países).
- **País de cada IP** na lista de falhas de login, nos bloqueios ativos e no aviso da tela inicial (verde = país
  permitido, laranja = fora). Base DB-IP lite (CC BY 4.0, atribuição na tela), mensal, compacta
  (`state/geoip/countries.bin`, busca binária), baixada pelo mesmo `geo-update`/botão; `--lookup-file` para servidor
  sem internet, `--force`; `web.firewall.geo.lookup: false` desliga.

 - 2026-12-13

### Adicionado
- **Bloqueio por país** (`web.firewall.geo.allow_countries`, ex.: `[BR]`): só esses países abrem o painel; os
  demais recebem "Acesso bloqueado" (403). Redes privadas e a lista branca sempre passam. Redes dos países do
  ipdeny.com (ou de arquivo, `--from-file`), atualizadas por `noc-toolkit web-firewall geo-update` ou pelo botão na
  tela; sem a lista ninguém é bloqueado, e lista baixada pequena demais é recusada. Com nftables, vale também no
  servidor (conjuntos `geo4`/`geo6`).
- **Situação da sincronização do bloqueio no servidor** na tela do Firewall (e no `web-firewall list`):
  Sincronizado, Aguardando, Parada, Erro ou Não instalado, com hora da última sincronização, quantos endereços e
  redes. O sincronizador grava o status em `/run/noc-toolkit/nft-sync.json` (sem seguir links) e uma assinatura do
  que aplicou, comparada pelo painel.

 - 2026-12-13

### Adicionado
- **Política do firewall no `config/settings.yaml`** (`web.firewall`): `fails`, `stages` (ex.: `[10m, 1h, 1d]`) e
  `reset_after`, valendo sem reiniciar. Valor inválido usa o padrão e aparece como aviso na tela e no `check-config`.
- **Bloqueio também no firewall do servidor**, antes do nginx (`web.firewall.server_ban`): bloqueios a partir de
  `min_block` (padrão 1 dia; manuais também) vão para o **nftables** (tabela `inet noc_toolkit`, sincronizada a cada
  minuto por um script do root que não executa nada da pasta da instalação) ou para o **fail2ban** (jail
  `noc-toolkit` lendo `logs/web-firewall.log`). Instalação: `sudo scripts/install_server_ban.sh nftables|fail2ban`
  (`remove` desliga). Etiqueta **servidor** na tela; desbloqueio no fail2ban mostra o comando `unbanip`.
- `noc-toolkit web-firewall nft-sync [--print]`; `web-firewall list` mostra a política e o bloqueio no servidor.

 - 2026-12-13

### Adicionado
- **Firewall da aplicação** (Configurações → Firewall da aplicação): bloqueio progressivo por IP para senha ou código
  2FA errados — 5 falhas → 10 min, mais 5 → 1 hora, mais 5 → 1 dia (e 1 dia a cada 5 depois); um dia limpo ou um
  login certo zera. IP bloqueado recebe "Acesso bloqueado" (403) em todo o painel. A tela mostra as falhas das
  últimas 24 h por IP (usuários tentados), os bloqueios ativos com **Desbloquear**, bloqueio manual de IP/rede (10 min
  a 30 dias ou sem prazo) e a **lista branca**. Protege contra se trancar (recusa rede com o próprio IP) e contra
  bloquear redes enormes. Tudo auditado. CLI de recuperação: `noc-toolkit web-firewall`.
- **Aviso na tela inicial** do administrador: logins com falha nas últimas 24 h, IPs com mais tentativas e
  bloqueios ativos.
- **Conferência de layout** cobre também a tela de login depois de senha errada e falha se aparecer menu nela.

### Alterado
- O bloqueio por usuário continua (5 erros → 15 min); o bloqueio por IP passou do contador em memória (15 min, se
  perdia ao reiniciar) para o firewall persistente.

 - 2026-12-13

### Corrigido
- **Login com senha errada mostrava os menus** (Início, Equipamentos, Configurações, Sair) e o nome digitado como se
  a pessoa tivesse entrado. Nada era liberado — qualquer clique voltava ao login —, mas a tela expunha a estrutura do
  painel. O nome tentado era posto como "usuário atual" só para a auditoria; agora vai direto para a auditoria
  (`login-falhou` / `2fa-falhou` continuam com o nome) e o cabeçalho só aparece para quem entrou de fato. As telas de
  login e do código 2FA não têm mais cabeçalho nenhum.

 - 2026-12-13

### Adicionado
- **Conferência de layout na CI** (`scripts/check_layout.py`, job `layout`, exigido pelo "CI ok"): instalação de
  demonstração, todas as páginas do painel descobertas pelos links (página nova entra sozinha), relatórios de todos os
  módulos e o executivo, login, modo TV e prévia da importação, em 360 px e 4K, com o menu ☰ e a lista de tags
  abertos no celular. Falha se a página rolar para o lado ou um elemento passar da borda; as capturas das páginas com
  problema ficam nos artefatos. Também pega texto que vaza da caixa (número grande, palavra longa).

### Corrigido (achado pela própria conferência, com as fontes do servidor da CI)
- Formulários de editar equipamento e de agendamento passavam da tela no celular (o `fieldset` não encolhia).
- Indicadores com números grandes (ex.: 18.542.661 sessões no CGNAT) vazavam do cartão no celular, no relatório e
  no painel.

 - 2026-12-13

### Adicionado
- **Painel e relatórios responsivos, do celular ao 4K.** Até 900 px, os menus viram o botão **☰** (com o contador
  de host keys trocadas), que abre a lista completa com Início, Equipamentos, Configurações, usuário, tema, modo TV e
  Sair; formulários em uma coluna; cartões e indicadores reorganizados; tabelas rolam dentro do quadro; lista de tags
  ajustada à tela. Em Full HD (≥ 1800 px), QHD (≥ 2400 px) e 4K (≥ 3200 px), conteúdo mais largo e ampliado
  proporcionalmente. Conferido no Chrome em 360, 414, 768, 1280×720, 1920×1080 e 3840×2160 em todas as páginas do
  painel, no login, no modo TV e nos relatórios de todos os módulos e no executivo, sem rolagem lateral da página.

### Corrigido
- Relatórios: tabelas largas (ex.: visão geral do BNG) eram cortadas pelo quadro; agora rolam. Relatório executivo:
  os gráficos lado a lado não cabiam no celular. Link do arquivo de comandos sugeridos estourava a largura.

 - 2026-12-13

### Adicionado
- **Trocar tag nova pela existente na prévia da importação**: cada tag nova parecida com uma já existente
  (`regiaosul` ≈ `regiao-sul`) tem o botão **Usar regiao-sul no lugar de regiaosul**, com aviso e confirmação. A
  troca vale só para aquela importação (o arquivo não é editado), aparece em "Trocas de tag nesta importação" com
  **desfazer**, só aceita tag de destino que existe no inventário e vai para a Auditoria. CLI: `--map-tag VELHA=NOVA`
  (a saída sugere o comando para as parecidas).

### Alterado
- **Menus agrupados**: **Início**; **Equipamentos** (Coletas, Identificação, Gestão de equipamentos — antigo
  Equipamentos —, Relatório, Relatório executivo, Tags, Host Keys); **Configurações** (Agendamentos — antigo
  Agendas —, Credenciais, Usuários, Grupos, Backup, Auditoria). Abrem com o mouse, Tab ou toque; o contador de host
  keys trocadas aparece no menu Equipamentos.

 - 2026-12-13

### Adicionado
- **Mapear as colunas na importação**: a prévia (Equipamentos → Importar) mostra cada coluna do arquivo com valores
  de exemplo e uma lista para escolher o que ela é (nome, ip, plataforma, grupo, site, porta, funcao, tags,
  credencial ou ignorar), além de "1ª linha é cabeçalho". Sugestão inicial pelo cabeçalho (inclusive com títulos
  próprios: a coluna com IPs é reconhecida), pela ordem padrão ou sem a coluna porta. CLI: `--columns`.
- **Tags novas na prévia**: lista as tags que serão criadas, com quantos equipamentos, e destaca com ≈ as parecidas
  com uma já existente (`regiaosul` ≈ `regiao-sul`). Também na saída do `inventory-import`.
- **Planilha `.xlsx` direto** no painel e no `inventory-import` (1ª aba, até 5 MB; `.xls` antigo recusado com
  orientação). Nova dependência: `openpyxl`.

 - 2026-12-11

### Corrigido
- Importação de equipamentos sem a coluna porta (`nome ip plataforma grupo site tags`): as tags caíam na coluna
  porta e todas as linhas eram recusadas ("porta 'a+b' inválida"). Agora, sem cabeçalho, o 6º valor que não é
  número e tem letras é lido como tags (porta 22), com um aviso único listando as linhas. Com cabeçalho, o erro
  continua, com a dica de que a coluna porta vem antes de tags.
- Texto de ajuda da tela de importação trazia a ordem de colunas errada (com `funcao` no meio); agora mostra
  `nome; ip; plataforma; grupo; site; porta; tags; credencial` e avisa que tags novas são criadas na hora.

 - 2026-12-11

### Adicionado
- **Host keys SSH automáticas com alerta de troca.** Ao importar equipamentos (painel ou `inventory-import`) e ao
  restaurar backup (painel ou `restore`), o toolkit busca a host key de cada equipamento — só a troca de chaves SSH,
  sem login — e grava no known_hosts as que faltam. Chave **diferente** da gravada nunca é trocada sozinha: vira
  **alerta** (faixa vermelha em todas as páginas do painel, contador no menu, `state/hostkeys.json`).
- Menu **Host keys**: trocas pendentes com a fingerprint gravada e a nova (SHA256 e MD5), comandos para conferir no
  equipamento e **Trocar no known_hosts** (acesso total, pede a senha). Antes de trocar, busca a chave de novo e só
  troca se for a mesma do alerta; remove as entradas antigas (texto ou hash) com cópia `known_hosts.bak-<data>`.
  Botões **Buscar as que faltam** e **Verificar todos** (tarefa em Coletas). Tudo na Auditoria.
- Comando `noc-toolkit hostkeys [scan|list|accept]` com os filtros de sempre; `--no-hostkeys` em `inventory-import`
  e `restore`; `ssh.auto_hostkeys` (padrão `true`).
- A coleta que recusa a conexão por chave trocada (`BadHostKeyException`) gera o mesmo alerta e o relatório mostra
  "HOST KEY TROCADA".
- O backup leva o known_hosts (`ssh/known_hosts`); a restauração acrescenta só as chaves de equipamentos que o
  servidor ainda não conhece (nenhuma chave existente é trocada).
- FAQ 16.8.

 - 2026-12-11

### Adicionado
- Seletor de tags também em **Coletas** e **Agendas** (nova/editar).
- A lista do seletor mostra **quantos equipamentos usam cada tag** (inclui as herdadas do grupo) e destaca com **≈**
  as tags parecidas (diferem só por hífen, sublinhado ou espaço, ex.: `regiao-sul` × `regiaosul`).

 - 2026-12-11

### Adicionado
- **Seletor de tags** em Equipamentos: botão **Tags (N)** ao lado do campo de tag (filtro, ação em lote e
  cadastro/edição) com a lista das tags existentes (equipamentos e grupos) em caixas de seleção, busca quando há
  mais de 8 e **Limpar**. Marcar/desmarcar atualiza o campo; digitar no campo atualiza as marcações.
- Filtro de Equipamentos com várias tags (vírgula): mostra os que têm qualquer uma delas.
- Ação em lote **Adicionar/Remover tag** aceita várias tags de uma vez.

 - 2026-12-11

### Adicionado
- **Favicon próprio**: `general.favicon` (PNG, ICO, SVG, JPG, WEBP ou GIF até 64 KB) para o ícone da aba, diferente
  do logotipo. Vale para os relatórios (embutido, inclusive os abertos direto do disco), o painel web (`/favicon.ico`
  e todas as páginas, inclusive o login) e o painel PHP (`'favicon'` no `web/config.php` ou `general.favicon`). Sem
  ele, a aba continua usando o logotipo.
- Envio e remoção do favicon no menu **Identificação**; `noc-toolkit identity --favicon ARQUIVO` / `--no-favicon`;
  `check-config` confere o arquivo.

### Corrigido
- Trocar o logotipo por outro formato no painel não deixa mais o arquivo antigo (`config/logo.png` após enviar um
  `.svg`) para trás.

 - 2026-12-11

### Adicionado
- **Menu Backup** no painel (acesso total): gera backup completo em `.tar.gz` (configuração, inventário, `.env`,
  histórico, usuários/2FA/grupos, `web/config.php`, cópia da auditoria; relatórios opcionais), lista, baixa, apaga e
  **restaura** (do servidor ou enviando o arquivo). Baixar/restaurar/apagar pedem a senha; restaurar pede `RESTAURAR`.
- Restauração segura: manifesto com SHA-256 conferido antes de gravar; recusa caminhos absolutos, `..`, links e
  arquivos fora das pastas da aplicação; backup automático do estado atual antes (`antes-da-restauracao`).
- Comandos `noc-toolkit backup [--with-reports] [--label]` e `noc-toolkit restore ARQUIVO [--check] [-y]`.
- **Modelos TXT e CSV** para importação de equipamentos disponíveis para download (Equipamentos e Importar).
- FAQ 16.7 (backup e restauração em outro servidor).

### Segurança
- **Auditoria só-acréscimo e encadeada**: cada registro leva o SHA-256 do anterior; o menu Auditoria mostra se o log
  está íntegro ou onde foi alterado, com busca. Nenhuma função apaga ou edita o log, e a restauração nunca o
  substitui. Todas as ações de backup (inclusive falhas e senhas incorretas) são registradas, também pela CLI.
- `scripts/install_web.sh` cria `logs/web-audit.log` (600) e aplica `chattr +a` (só o root remove o atributo).
- Uploads limitados a 2 MB, exceto a restauração de backup (até 1 GB; `location = /backup` no exemplo do nginx).

## [0.62.0] - 2026-12-11

### Adicionado
- **system — plano de gerência:** Telnet, HTTP e HTTPS habilitados = **CRÍTICO**; acesso SSH/VTY e SNMP sem ACL de origem = ALERTA, em Huawei VRP (não OLT), Cisco IOS/IOS-XE e Juniper. Comandos só de leitura, rodados fora do `raw_outputs` (as comunidades SNMP nunca vão para relatório, JSON ou `--include-raw`); seção "Plano de gerência" no relatório; `modules.system.check_management` desliga. O bloqueio de comandos aceita o filtro `| section` (IOS).
- **Criticidade por item e por equipamento** (`severity_overrides` no `devices.yaml`, editável em Equipamentos → editar): aumenta ou reduz (critical, warning, info, ok) um item pelo código (`mgmt.telnet`, `mgmt.https`, `mgmt.ssh_acl`, `mgmt.snmp_acl`, `config.nao_salva`, `if.sem_descricao`, `bgp.sem_descricao`...) ou pelo assunto exato da ocorrência, em todos os módulos; a mensagem mostra o ajuste.
- **Painel web — grupos por módulo:** menu Grupos (acesso total) com permissão **ver**/**executar** por módulo (BGP, IGP/MPLS, System, Environment, GPON, BNG, CGNAT, executivo); membros em Usuários. Relatórios, Início, modo TV, PDF, Coletas e execuções respeitam as permissões; leitura sem grupo continua vendo tudo.

---

## [0.61.0] - 2026-12-11

### Adicionado
- **Painel web — tema por usuário:** botão Automático → Claro → Escuro no menu (entre o tipo de acesso e Sair), salvo no usuário e aplicado em qualquer computador.
- **Painel web — modo TV:** Início para tela de parede (escuro, fonte maior, relógio, cards, última execução de cada módulo, últimos 10 relatórios), recarga automática (`web.tv_refresh`, padrão 120 s; `?refresh=` e `?theme=light`), link no menu.

### Alterado
- **Gerar PDF** abre o PDF numa nova aba (a lista de relatórios continua aberta).

---

## [0.60.0] - 2026-12-11

### Adicionado
- **Painel web — Início igual ao painel anterior:** cards de relatórios disponíveis (e de demonstração), gerados em 24 h, módulos com relatório, módulos em CRÍTICO/ALERTA; "Última execução de cada módulo" com status, data, "há X", resumo, filtros (`#tag`) e aviso de execução antiga; cards de peers BGP e interfaces ativas sem descrição; gráfico de relatórios por dia (14 dias) com "Ver dados"; coletas recentes.
- **Painel web — Relatórios com busca por tag:** texto livre também nas tags (dos equipamentos e dos filtros da execução), `#tag` exata, seletor de tag, tags clicáveis em cada linha; período do executivo e marca DEMO na lista.

### Corrigido
- **PDF com o Chromium snap:** o `/snap/bin/chromium` (link para `/usr/bin/snap`) não era reconhecido como snap e era escolhido antes do Google Chrome (`Fontconfig error ... ERR_FILE_NOT_FOUND`). Agora o snap é reconhecido também por esse caminho, o `.deb` (Chrome/Chromium) tem prioridade — inclusive sobre um `general.pdf_browser` configurado com o snap — e, com só o snap, o arquivo temporário vai para `~/snap/chromium/common`. `check_panel.sh`, `install_panel.sh` e o painel PHP reconhecem o mesmo caso.

---

## [0.59.0] - 2026-12-11

### Adicionado
- **Painel web — Gerar PDF:** em Relatórios (e no menu Executivo), cada relatório tem "Gerar PDF"/"Regerar PDF", com título opcional no topo, "só equipamentos com problema" e abertura ao terminar. Disponível também para o perfil leitura (não acessa a rede nem altera configuração); registrado na auditoria.
- **Painel web — menu Executivo:** gera o relatório executivo (24 h a 90 dias ou intervalo de datas, filtro de módulos, PDF com título, JSON) e lista os já gerados; a opção continua em Coletas. Disponível também para leitura.
- Tela da execução com botões para abrir o relatório, o PDF, o JSON e os comandos sugeridos gerados.

### Corrigido
- Títulos com `&` apareciam como `&amp;` na lista de relatórios (ex.: "IGP & MPLS Health Check").

---

## [0.58.2] - 2026-12-11

### Corrigido
- **Painel web — login sempre recusado ("A página estava aberta havia muito tempo"):** o pedido automático do navegador por `/favicon.ico` (sem login) limpava a sessão inteira, trocando o token do formulário que estava na tela; o login falhava mesmo em guia privada. Agora um pedido sem login tira só os dados de login da sessão (o token fica) e o `/favicon.ico` responde sem exigir login (com o logotipo, se houver).

---

## [0.58.1] - 2026-12-11

### Corrigido
- **Painel web — "Erro 400" no login:** a tela de login aberta antes de o serviço reiniciar (ou com o cookie da sessão bloqueado) dava "sessão expirada ou formulário inválido". Agora o login (e a etapa do código 2FA) renova a sessão e volta para a tela de login com a explicação: entrar de novo, cookie bloqueado pelo navegador ou `web.cookie_secure` ligado com acesso por HTTP.

---

## [0.58.0] - 2026-12-11

### Adicionado
- **Verificação em duas etapas (TOTP)** no painel web: obrigatória para o perfil de acesso total (`web.require_2fa_admin: true`), opcional para leitura (Minha conta). Compatível com Google Authenticator, Authy, Microsoft Authenticator e FreeOTP (RFC 6238: SHA-1, 6 dígitos, 30 s). Cadastro com QR code (ou chave para digitar) no primeiro login, 8 códigos de recuperação de uso único (guardados só como hash), código nunca aceito duas vezes, folga de ±30 s no relógio, bloqueio após 5 códigos errados e etapa do código que expira em 5 min. Administrador redefine o 2FA de quem perdeu o celular (Usuários) ou `noc-toolkit web-user reset-2fa NOME`; a coluna 2FA aparece em Usuários e no `web-user list`.
- **`scripts/install_web.sh`:** instala o painel web num comando — dependências no `.venv`, serviço systemd com o dono da instalação (nunca root), grupo, pasta e porta; `enable --now`/`restart`; primeiro administrador; site do nginx com `server_name` e porta (pergunta antes de desativar o painel PHP antigo e o `default`; `nginx -t` com desfazer) e conferência do `/health`. Idempotente, `--force`, `-y`, `--dry-run`.
- README — FAQ 16.6 (perdi o celular com o autenticador).

---

## [0.57.0] - 2026-12-11

### Adicionado
- **Painel web com login (`noc-toolkit web`):** serviço Python (Flask + waitress) que roda como o dono do toolkit em `127.0.0.1:8088`, atrás do nginx, com dois perfis — **leitura** e **acesso total** (`admin`). Faz pelo navegador:
  - relatórios (HTML, PDF, JSON, comandos sugeridos) com busca e a última execução de cada módulo;
  - **equipamentos**: cadastrar, editar, apagar, ações em lote (adicionar/remover tag, trocar credencial, apagar) e importar TXT/CSV com prévia;
  - **tags**: contagem, grafias parecidas, renomear, remover e corrigir juntadas;
  - **credenciais**: criar/apagar perfis, usuário SSH e senha — a senha vai só para o `.env` (600) e nunca é exibida;
  - **identificação**: provedor, setor e upload do logotipo;
  - **coletas** sob demanda (qualquer módulo com filtros, ou o executivo) com log ao vivo — no máximo 2 ao mesmo tempo;
  - **agendas**: criar/editar/apagar no `schedule.yaml`, rodar agora e **instalar no crontab** do usuário (bloco marcado, o resto do crontab fica como está);
  - **usuários** (criar, redefinir senha, perfil, apagar) e **auditoria** (`logs/web-audit.log`).
- **`noc-toolkit web-user`** (`add`, `passwd`, `role`, `del`, `list`): usuários do painel em `state/web_users.json` (600, hash scrypt).
- Segurança do painel: sessão `HttpOnly`/`SameSite=Strict` com expiração (`web.session_hours`), CSRF em todo POST, CSP sem recursos externos, bloqueio após 5 erros de login por usuário ou IP, troca de senha/perfil encerra as sessões, cada alteração de YAML validada numa cópia antes de gravar (com backup, comentários e ACL mantidos), o painel não carrega o `.env`.
- `web/noc-toolkit-web.service.example` (systemd) e `web/nginx-web.conf.example`; seção `web:` no `settings.yaml`.

---

## [0.56.0] - 2026-12-11

### Adicionado
- **`noc-toolkit identity`:** mostra ou grava provedor (`-o`), setor (`-d`) e logotipo (`--logo`/`--no-logo`) no `config/settings.yaml`; `-i` pergunta no terminal, `--dry-run` mostra a prévia. Grava no próprio arquivo (mantém comentários, dono, grupo e a ACL que o painel usa), com `settings.yaml.bak-<data>`; alterar o setor remove o `report_header` antigo.
- **Logotipo (`general.logo`):** PNG, JPG, SVG, WEBP ou GIF de até 256 KB, relativo à instalação, embutido como `data:` no topo de todos os relatórios (e PDFs) e do painel (`'logo'` no `web/config.php` tem prioridade). O `check-config` confere o arquivo.
- **`install_panel.sh`:** com `general.organization` vazio, pergunta o provedor e o setor (ou `--org`/`--dept`) e grava pelo `noc-toolkit identity` como o dono da instalação; libera a leitura do logotipo para o `www-data`.

---

## [0.55.0] - 2026-12-11

### Adicionado
- **Identificação do provedor e do setor:** `general.organization` (provedor) e `general.department` (setor) no `config/settings.yaml`. O texto "Provedor · Setor" vai no topo, no título da aba e no rodapé de todos os relatórios (módulos, executivo, configuração não salva, PDFs), no painel web (título e rodapé, lido do `settings.yaml`; `title`/`NOC_TITLE` têm prioridade), no cabeçalho dos arquivos `.descricoes.txt` e no `check-config`. `report_header` continua valendo como setor quando `department` não está preenchido.
- Crédito do projeto (bernardi.inf.br) no rodapé dos relatórios e do painel e no README; `project.urls` no `pyproject.toml`.

### Alterado
- Removidas as referências a um provedor específico: exemplos de configuração (`config.example.php`, `settings.example.yaml`), amostras do `bng` (domínios, RADIUS, pools), dados da demonstração, testes e documentação usam nomes genéricos.

---

## [0.54.1] - 2026-12-11

### Alterado
- **`check_panel.sh`:** na geração de teste do executivo como `www-data`, os avisos esperados — sem leitura do `.env` (as senhas ficam só com o dono) e sem gravação do log em arquivo — aparecem como `OK` com a explicação, alinhados aos demais itens; outros avisos dessa execução continuam como `AVISO`.

---

## [0.54.0] - 2026-12-11

### Adicionado
- **`general.state_group`** (ex.: `www-data`): o `state/events.jsonl` é gravado com permissão 640 e esse grupo, para o botão "Gerar relatório executivo" do painel ler o histórico sem ACL (funciona em qualquer sistema de arquivos e não se perde com `chmod`). Arquivo antigo com 600 volta a 640; sem permissão para trocar o grupo, o log mostra o comando que resolve.
- **`check_panel.sh` — diagnóstico de leitura:** quando o `www-data` não lê a pasta de relatórios, o `events.jsonl` ou o `settings.yaml`, mostra o `namei -l`, a pasta que bloqueia a passagem, o `getfacl` do arquivo (entrada ausente, sem leitura ou **máscara zerada**), sistema de arquivos sem ACL (`noacl`) e o comando que resolve — inclusive pelo grupo.

### Alterado
- **`install_panel.sh`:** o histórico passa a ser liberado pelo grupo (pasta `state/` no grupo do PHP-FPM com setgid, `events.jsonl` 640, ACL antiga removida) e o script indica o `state_group` no `settings.yaml`; a pasta de relatórios é conferida pelo grupo e setgid (a ACL de gravação muda a máscara exibida).

---

## [0.53.0] - 2026-12-11

### Adicionado
- **`scripts/install_panel.sh`:** prepara o painel aplicando o que o `check_panel.sh` aponta — pacotes `nginx`/`php-fpm`/`acl`, pasta de relatórios com grupo do PHP-FPM e setgid (e passagem pelas pastas acima da instalação), `web/config.php`, ACLs do botão do executivo, site do nginx gerado do `nginx.conf.example` (root, socket do PHP-FPM instalado, `server_name`; `nginx -t` e reload) e navegador `.deb` no lugar do Chromium snap. Pula o que já está certo, não sobrescreve site existente sem `--force`, pergunta antes de instalar/baixar/desativar o `default` (`-y`), `--dry-run` só mostra; roda o `check_panel.sh` no fim.
- **README — FAQ:** 16.4 (Gerar PDF no Ubuntu: "cannot track application process", Chromium snap) e 16.5 (instalação nova com erros de Chromium, pasta de relatórios, nginx e noc-toolkit no `check_panel.sh`).

---

## [0.52.0] - 2026-12-11

### Adicionado
- **Painel — caminhos pela instalação:** `reports_dir` padrão é `<instalação>/reports` (a pasta ao lado de `web/`) e o `toolkit_dir` padrão é a própria instalação quando ela tem o `.venv`; instalação em outro caminho (ex.: `/opt/sistemas/noc-toolkit`) funciona sem editar o `web/config.php`. Se o `reports_dir` configurado não existir e o padrão existir, o painel usa o padrão e avisa no topo. O `config.example.php` vem com os caminhos comentados.
- **Chromium snap:** o painel e o `--pdf` escolhem o navegador `.deb` antes do snap — inclusive o `/usr/bin/chromium-browser` do Ubuntu, um script que só chama o snap e falha como `www-data` ("cannot track application process").
- **`check_panel.sh`:** reconhece o Chromium snap (também pelo `chromium-browser`) e mostra a instalação do Google Chrome `.deb` com o `pdf_browser`; acusa `fastcgi_pass` com uma versão do PHP diferente da instalada e mostra a linha certa; sem site do nginx, mostra o `sed` que gera o site a partir do `nginx.conf.example` com a pasta da instalação e o socket do PHP-FPM instalado; `reports_dir` inexistente com o padrão disponível vira aviso, e pasta ausente mostra o `mkdir` e o `general.output_dir`.

---

## [0.51.0] - 2026-12-11

### Adicionado
- **Executivo — padronização de descrições:** seção "Padronização — peers BGP e interfaces sem descrição" com o total atual de cada um, variação no período (caindo/subindo/estável), equipamentos zerados, tabela semana a semana e os equipamentos com mais pendências (mini-gráfico). Cada equipamento conta pela última medição até o dia, para execuções filtradas por tag não parecerem queda. O `bgp` e o `environment` gravam a contagem no histórico (`values.nodesc`) só quando a descrição foi verificada.
- **Comandos de descrição sugeridos:** com pendências, o `bgp` e o `environment` gravam `<relatório>.descricoes.txt` ao lado do relatório, com os comandos por fabricante (Huawei VRP, Cisco IOS/XE/XR/NX-OS, Juniper, Datacom, Extreme) e `<DESCRICAO>` a preencher — peers agrupados por VRF e família, AS local do próprio equipamento. Rascunho: o toolkit não aplica nada. Link no relatório e no painel ("Comandos"); `description_commands: false` desliga.
- **Painel:** entrega o arquivo de comandos em `?txt=` (só nomes `*.descricoes.txt` da pasta de relatórios, como texto).

---

## [0.50.0] - 2026-12-11

### Adicionado
- **BGP — peers sem descrição (INFO):** peers IPv4 e IPv6 sem descrição na configuração nem em `expected_peers`. Descrição lida de `display current-configuration configuration bgp | include description` (Huawei) e `show running-config | include description` (Cisco IOS/XE), só as linhas de descrição; Juniper já traz no resumo; IOS-XR/NX-OS ficam como "sem verificação". Uma ocorrência por equipamento, card **Peers sem descrição** (IPv4 · IPv6) e seção no relatório. `check_descriptions: false` desliga.
- **Environment — interfaces ativas sem descrição (ALERTA):** interfaces up sem descrição (portas físicas e agregados; fora as lógicas e subinterfaces, `description_exclude`), a partir da mesma saída dos contadores; a descrição padrão do VRP conta como vazia. Uma ocorrência por equipamento, card e seção no relatório.
- **Painel:** cards **Peers BGP sem descrição** (INFO) e **Interfaces ativas sem descrição** (ALERTA) em "Última execução de cada módulo", com a contagem do último relatório do módulo e link direto para a seção. Os relatórios gravam as contagens em `<meta name="noc-counts">`; as linhas de resumo também trazem os totais.

---

## [0.49.0] - 2026-12-10

### Adicionado
- **`scripts/check_panel.sh` confere o botão "Gerar relatório executivo"**: `noc-toolkit` encontrado (`toolkit_dir`/`toolkit_bin`), leitura de `state/events.jsonl` e `config/settings.yaml` pelo usuário do PHP-FPM (com o `setfacl` pronto e o `apt install acl` quando falta), gravação na pasta de relatórios e, como root, uma geração real como `www-data` (`executive-report --days 1` num temporário apagado), mostrando o erro ou os avisos dessa execução.

---

## [0.48.2] - 2026-12-10

### Corrigido
- **Botão "Gerar relatório executivo":** o toolkit parava com `PermissionError` ao abrir `logs/noc-toolkit.log` como `www-data`. Sem permissão no arquivo de log, agora segue só com o console (com aviso). O pop-up passa a dizer qual arquivo está sem permissão, em vez de culpar sempre o histórico.

---

## [0.48.1] - 2026-12-10

### Corrigido
- Instruções do botão "Gerar relatório executivo" (README e mensagem do pop-up): incluem `sudo apt install acl`, já que o `setfacl` não vem instalado no Debian.

---

## [0.48.0] - 2026-12-10

### Adicionado
- **Hora real da queda do BGP também para sessões caídas:** o "Up/Down" de uma sessão fora de Established é o tempo desde a queda; o histórico grava essa hora (`at`) no evento "caiu", e o cruzamento com picos de CPU passa a ser exato (±15 min) nesses casos.
- **Executivo — "Peers BGP que caem sempre no mesmo horário":** sessões com 3+ quedas e metade ou mais no mesmo horário do dia (±45 min, atravessando a meia-noite), com horário típico, dias da semana, ocorrências e se houve pico de CPU junto.
- **Painel — botão "Gerar relatório executivo":** pop-up com período (1 a 90 dias) e módulo; roda o `executive-report` no servidor (só lê o histórico) e abre numa aba nova; grava na pasta de relatórios se o PHP puder. Configurável (`exec_generate`, `toolkit_dir`, `toolkit_bin`); erro de permissão mostra o `setfacl` necessário.

### Alterado
- `.env` sem permissão de leitura gera aviso em vez de erro (ex.: o painel gerando o executivo, que não usa senhas).

---

## [0.47.0] - 2026-12-10

### Adicionado
- **Executivo — picos de CPU × quedas:** cada pico recebe a etiqueta `↯` das quedas do mesmo equipamento no mesmo horário (BGP, OSPF, LDP, VPWS...): "caiu e voltou" pela hora estimada (a até 15 min), "caiu"/"nova queda" pela janela entre verificações (até 2h, etiqueta tracejada). A coluna "Ocorrências" conta os picos com queda.
- **Executivo — "Quem consome CPU quando ela está alta":** por equipamento, medições com CPU alta, serviço mais frequente em 1º lugar e os 5 mais frequentes com uso médio.
- **Histórico:** eventos de queda passam a gravar a janela (`window_from`) e, no "caiu e voltou", a hora estimada da volta (`at`); o `system` grava os maiores consumidores (`cpu_top`) quando a CPU está acima do limite de alerta.

---

## [0.46.0] - 2026-12-10

### Adicionado
- **Relatório executivo — Picos de CPU (≥ 90%)**: por equipamento, ocorrências no período com dia da semana, data e hora, maior pico e horário mais frequente; gráfico por hora do dia e contagem por dia da semana; marca **padrão** quando metade ou mais das ocorrências caem na mesma hora (3+). Fontes: o pico do equipamento (Huawei `Max`, hora do relógio dele, sem contar repetido) e as medições do toolkit acima do limite. Limite = `cpu_peak_threshold` (padrão `cpu_critical`). O `system` passa a gravar o pico no histórico (`cpu_peak` nos eventos `metrica`).
- **Maiores consumidores de CPU (Huawei)**: o `system` lê a tabela `ServiceName / UseRate` (VRP8) ou `TaskName` (VRP5), sem as tarefas ociosas; com a CPU atual acima do limite de alerta, os 5 maiores aparecem na ocorrência e na coluna "Detalhe" do relatório.

---

## [0.45.0] - 2026-12-10

### Corrigido
- **`system`, CPU dos Huawei VRP8 (NE40E/NE8000):** o `Max CPU Usage` (pico) era lido como uso atual e gerava CRÍTICO permanente. Agora o uso vem de `System CPU Using Percentage` (VRP8) ou `CPU Usage` (VRP5/linha S).

### Alterado
- **Pico de CPU avaliado pela idade:** o `Max` dos Huawei, a partir de `cpu_peak_threshold` (padrão = `cpu_critical`, 90%), vira **CRÍTICO** se ocorreu nas últimas `cpu_peak_critical_hours` (4h), **ALERTA** até `cpu_peak_warning_hours` (24h) e **INFO** depois disso ou sem horário. A idade é calculada pelo relógio do próprio equipamento (`Max CPU Usage Stat. Time` × hora da medição). O relatório mostra o pico abaixo da barra (`CPU · pico 98% há 2h10`). A demo passou a usar uma saída VRP8 (NE40E).

---

## [0.44.1] - 2026-12-10

### Documentação
- README, Perguntas frequentes **16.3**: qual role usar para cada tipo de equipamento (tabela com role e grupo sugerido), o que ela muda (filtro e identificação; plataforma decide o que roda) e a exceção do módulo `bng` (role/tag `bng`, `bras`, `cgnat`, `nat`, `cgn` ou seção `bng:`).

---

## [0.44.0] - 2026-12-10

### Adicionado
- **Painel: busca por tag.** Os relatórios gravam as tags dos equipamentos (`<meta name="noc-tags">`) e a caixa de busca do painel procura nelas além do nome e do resumo (e nas tags do filtro `-t`). `#tag` busca a tag exata. Relatórios anteriores a esta versão não têm as tags.

---

## [0.43.2] - 2026-12-10

### Documentação
- README, Perguntas frequentes **16.2**: em qual grupo e com qual plataforma as OLTs devem ser cadastradas (tabela de plataformas por modelo, armadilhas das plataformas genéricas, grupo `olt` recomendado e como conferir).

---

## [0.43.1] - 2026-12-10

### Documentação
- **README, nova seção 16 "Perguntas frequentes"**, com link no topo. Primeira pergunta: em qual arquivo a credencial de acesso aos equipamentos é cadastrada (perfil no `settings.yaml`, senha no `.env`/keyring, vínculo no inventário ou pelo `inventory-import`, e como conferir).

---

## [0.43.0] - 2026-12-10

### Adicionado
- **`inventory/devices.example.csv`**: modelo de importação para planilha (`nome;ip;plataforma;grupo;site;porta;tags;credencial`), com os mesmos equipamentos do `devices.example.txt`. Cópias em `inventory/*.csv` ficam fora do git; o modelo vai na release.
- `inventory-import` lê o **CSV do Excel em português** (Windows-1252) com os acentos preservados, avisando a codificação; UTF-8 com ou sem BOM continua igual.
- Cabeçalho aceita também `endereco_ip`/`endereço_ip`/`ip_address`/`ip_de_gerencia`.

### Corrigido
- Em arquivos com separador `;`, `,`, `|` ou tabulação, as aspas agora são respeitadas: `"Filial, Norte"` e `"regiao-sul,senha-nova"` ficam numa célula só (antes a vírgula dentro das aspas quebrava a linha).

---

## [0.42.0] - 2026-12-10

### Adicionado
- **`noc-toolkit tag-fix`**: separa no `devices.yaml` as tags juntadas (`tags: [a+b]`, `tags: a, b`, `tags: [a b]` → `tags: [a, b]`) em `defaults`, `groups` e equipamentos, sem duplicar e mantendo comentários e estilo das listas. `--dry-run` (prévia), backup por padrão, `--normalize` para aplicar também a grafia padrão. O aviso do `check-config` sugere o comando.

---

## [0.41.0] - 2026-12-10

### Adicionado
- **`check-config` acusa tags juntadas no `devices.yaml`**: `tags: [a+b]`, `tags: a, b` (texto em vez de lista) ou `tags: [a b]` viram uma tag só, que o `-t a` não encontra. O aviso mostra os equipamentos, a forma correta (`tags: [a, b]`) e o `grep` para achar a linha. Tag com caractere inválido (ex.: `/`) também é avisada.

---

## [0.40.0] - 2026-12-09

### Adicionado
- **Painel: filtro por marcação.** Os relatórios gravam os filtros da execução (`<meta name="noc-filters">`); o painel mostra etiquetas no resumo (`#regiao-sul`, `senha legado`) e o seletor "Todas as marcações" / "Sem filtro de marcação" / cada tag usada.
- **`noc-toolkit schedule {list|run|crontab}`** com `config/schedule.yaml` (modelo `config/schedule.example.yaml`): tarefas com filtros (tags, credential, site, role, platform, device), módulos e horário (`at` + `days`, ou `cron`), opções `json`/`pdf`/`pdf_only_problems`/`include_raw`/`workers` e `enabled`. `run` roda agora (`--all`, `--dry-run`); `crontab` gera as linhas do cron com `flock`. Validação estrita do arquivo.
- **`noc-toolkit tag-remove TAG`**: tira a marcação de todo o inventário (grafias parecidas; `--exact`, `--dry-run`, backup).

---

## [0.39.0] - 2026-12-09

### Adicionado
- **`noc-toolkit tag-rename ANTIGA NOVA`**: troca a tag em `defaults`, `groups` e `devices`, pegando todas as grafias parecidas (`--exact` só a informada), sem duplicar e mantendo comentários e estilo das listas; `--dry-run` e backup. O `check-config` sugere o comando ao achar tags parecidas.
- **Tags nos relatórios HTML**: ao lado do nome de cada equipamento (todos os módulos e o de configuração não salva); a busca do relatório também filtra por tag.

### Alterado
- **`inventory-import` grava as tags na grafia padrão** (minúsculas; `_`, `.` e espaço viram `-`), com aviso do que mudou; uma tag já existente em outra grafia não é duplicada. `--no-normalize-tags` mantém como está no arquivo.

---

## [0.38.0] - 2026-12-09

### Adicionado
- **`noc-toolkit list-devices`**: lista os equipamentos com IP:porta, plataforma, site, função, **tags** (somadas as do grupo/defaults) e **perfil de credencial**, sem conectar; aceita os filtros (`-t`, `-c`, `-s`...) e `--format csv`.
- **`check-config`**: quantos equipamentos por tag e por perfil de credencial; **aviso de tags parecidas** (`regiao-sul` × `Regiao_Sul`, provável erro de digitação); perfil inexistente sugere o nome parecido; perfil definido e não usado vira INFO.
- **Filtros no `check-config`** (`-t`, `-c`, `-s`...): restringem a lista de host keys e o `--write-missing`. **`scripts/add_known_hosts.sh -i -t TAG -c PERFIL`**: host keys só dos marcados.

### Corrigido
- `check-config` sem `--write-missing` mostrava o aviso falso "strict_host_key_checking desativado" (desde a 0.34.0).

---

## [0.37.0] - 2026-12-09

### Adicionado
- **Marcações (tags) no `inventory-import`**: colunas 7 e 8 do formato posicional — `nome ip plataforma grupo site porta tags credencial` (também `tags`/`marcacao` e `credencial` no cabeçalho). Várias tags na mesma coluna com `+`, `,` ou espaço.
- **Marcar quem já está cadastrado** (à mão ou por importação anterior): linha só com o nome e as tags/credencial (IP e plataforma vazios, ou cabeçalho `nome;tags;credencial`). Só esses campos mudam; comentários e campos manuais ficam. Nome fora do inventário é listado como "não cadastrado".
- Nos já cadastrados, as tags do arquivo são **somadas** às existentes; `--replace-tags` substitui.
- **Filtro `-c/--credential PERFIL`** em todos os comandos que acessam equipamentos: roda só nos que usam aquela senha. Combina com `-t` (ex.: `-t regiao-sul -c legado`).

### Alterado
- As tags de `defaults`, do grupo e do equipamento agora se **somam** (antes as do equipamento substituíam as do grupo): marcar um equipamento não tira dele o `-t <grupo>`.

---

## [0.36.0] - 2026-12-09

### Adicionado
- **Relatório de configuração não salva** a cada execução do `system`: HTML só com os Huawei em que a running ≠ startup (`config-nao-salva_health_AAAAMMDD_HHMMSS[_DEMO].html`), com nome, IP, plataforma, site, grupo e a diferença, filtro de busca e o nome do relatório completo. **Só é gerado quando há equipamentos com a configuração não salva.** Aparece no painel como "Configuração não salva (Huawei)" e entra no `cleanup`.

---

## [0.35.1] - 2026-12-09

### Corrigido
- A saída do `compare configuration` ia também para o leitor de cada módulo: `system`, `bng` e `environment` acusavam "saída não reconhecida" (alerta falso) nos Huawei e anexavam o diff ao relatório. Agora ela só alimenta a verificação de configuração salva e **não é anexada** (nem com `--include-raw`), porque mostra linhas da configuração.

---

## [0.35.0] - 2026-12-09

### Adicionado
- **Configuração salva nos Huawei, em todos os módulos**: os Huawei VRP (NE, linha S, CloudEngine; OLTs SmartAX ficam de fora) rodam `compare configuration` ao fim da coleta. Running diferente do arquivo de inicialização (ou sem arquivo) vira ocorrência **CRÍTICA** "Configuração não salva", com o número de trechos diferentes; a nova seção "Configuração salva" do relatório lista esses equipamentos. Comando negado ou não reconhecido vira INFO e nunca derruba a coleta. Desligue com `general.check_saved_config: false`.
- `compare configuration` (exatamente esse comando, que só compara) entra na lista de comandos de leitura permitidos.
- `--dry-run` mostra o comando nos Huawei; a demo simula equipamentos com a configuração não salva.

---

## [0.34.0] - 2026-12-09

### Adicionado
- `noc-toolkit check-config --write-missing [ARQ]`: grava em `ARQ` (padrão `inventory/to_ssh.txt`) os equipamentos do inventário sem host key no `known_hosts`, no formato do `scripts/add_known_hosts.sh` (`ip` ou `[ip]:porta`, nome em comentário).
- `scripts/add_known_hosts.sh -i`: gera a lista a partir do `inventory/devices.yaml` antes de rodar — não precisa mais manter o `to_ssh.txt` à mão. Sem nada faltando, termina com "Nada a fazer". Usa o `noc-toolkit` do `.venv` da instalação (ou do PATH) e respeita `NOC_TOOLKIT_SETTINGS`/`NOC_TOOLKIT_INVENTORY`.

---

## [0.33.0] - 2026-12-09

### Adicionado
- `scripts/add_known_hosts.sh` **em paralelo** (`-j N`, padrão 10): a espera pelos inacessíveis passa a ser ~um timeout por lote, não um por equipamento. O relatório sai na ordem do arquivo, com o tempo total no resumo; o `known_hosts` só é gravado no fim, pelo processo principal.
- **Fingerprints de referência** (`-r arquivo`): IP (ou `[ip]:porta`) e a fingerprint exportada do equipamento — `SHA256:…`, MD5 (com ou sem `MD5:` e `:`), SHA-256 em hex ou a chave pública OpenSSH. Só a chave que confere é gravada; a divergente não é gravada e aparece como **ATENÇÃO** (saída 3); sem referência também não grava, salvo com `-a`.

---

## [0.32.0] - 2026-12-09

### Adicionado
- **`scripts/add_known_hosts.sh`**: adiciona ao `known_hosts` as host keys dos equipamentos de `inventory/to_ssh.txt` (IP, `ip:porta`, `ip porta` ou o formato do `inventory-import`). Pula os já conhecidos, usa o `ssh-keyscan` e, nos equipamentos que só aceitam SHA-1 (que o `ssh-keyscan` novo não alcança), conecta pelo `ssh` com esses algoritmos habilitados só para gravar a chave, sem tentar login. Mostra a fingerprint de cada chave, os equipamentos só SHA-1 e as falhas; `-n` simula. Vai também no `arquivos.tar.gz` da release.
- `check-config` indica o script quando há equipamentos fora do `known_hosts`.

---

## [0.31.0] - 2026-12-09

### Adicionado
- **`check-config` lista os equipamentos do inventário sem host key no `known_hosts`** (`~/.ssh/known_hosts` e `ssh.known_hosts_file`; entende entradas com hash e `[ip]:porta`), com o comando para adicioná-los — pega o "Host key desconhecida" antes de rodar.
- **Algoritmos SSH negociados** em todos os relatórios (e no JSON: `ssh` e `ssh_legacy` por equipamento): troca de chaves, host key, cifra, MAC e versão do SSH do equipamento. Os que ainda dependem de **SHA-1** (`*-sha1`, `ssh-rsa`, `ssh-dss`, `hmac-sha1`) vêm primeiro e destacados, para planejar a atualização do SSH antes que um cliente novo pare de conectar. A demo simula alguns equipamentos legados.
- **`requirements.lock`**: versões exatas de todas as dependências (todas as plataformas, Python ≥ 3.10), gerado por `scripts/lock_deps.sh`. Vai na release como anexo e dentro do `arquivos.tar.gz`; o `scripts/update.sh` instala com ele (releases antigas, sem lock, seguem como antes), o build da release testa o pacote com ele e o CI no Debian roda todos os testes com essas versões. Instalação pelo git: `pip install -c requirements.lock -e .`

---

## [0.30.1] - 2026-12-09

### Corrigido
- **"Incompatible ssh peer (no acceptable kex algorithm)"** em equipamentos antigos: o **paramiko 5** (instalado como dependência mais nova) removeu os algoritmos SSH com SHA-1 (`diffie-hellman-group1/14-sha1`, `group-exchange-sha1`, chave `ssh-rsa`). O toolkit passa a exigir `paramiko>=3.4,<5` — o `pip install -e .` volta para o 4.x, que ainda negocia esses algoritmos quando o equipamento não oferece nada melhor.
- A falha vira mensagem clara no relatório ("Algoritmos SSH incompatíveis…", indicando o paramiko quando for o caso) e o traceback do paramiko deixa de aparecer no terminal (continua no `-v`).
- `check-config` mostra a versão do paramiko e avisa se for 5 ou mais nova.
- README: como adicionar ao `known_hosts` equipamentos que o `ssh-keyscan` não alcança (só SHA-1).

---

## [0.30.0] - 2026-12-09

### Alterado
- `cgnat` A10 — **alarme de falha de porta pela %**: TCP e UDP (`port_fail_protocols`) alarmam **CRÍTICO sempre que a % dos pedidos de porta que falharam passar de 15%** (`port_fail_pct_critical`), no NAT fixo e no dinâmico (também por partição). Vale a % do período desde a execução anterior; na 1ª leitura, a acumulada. Nesses protocolos, o aumento absoluto de "TCP/UDP NAT Port Unavailable" deixa de alarmar (antes: crítico a partir de 1.000 falhas, em toda execução). ICMP e a cota de sessões seguem a regra anterior.
- Relatório: linhas acima do limite em destaque na tabela "Alocação de portas e sessões".

---

## [0.29.0] - 2026-12-09

### Adicionado
- `cgnat` A10 — **cota de sessões**: "Sessions User Quota Exceeded" (fixo) e "Data Session User-Quota Exceeded" (dinâmico) como % das sessões novas recusadas (recusadas ÷ criadas + recusadas), acumulado e no período — mesma tabela, alarmes, histórico (`port_fail`, recurso "Sessões") e executivo das falhas de porta (validado no TH3350: 14,25% acumulado).
- `cgnat` A10 — **simulação de portas por assinante** no NAT fixo: para as portas atuais, ×2, ×4 e ×8 (em cada regra), IPs NAT necessários para toda a faixa inside e para os assinantes ativos agora ("Active Subscribers Added − Removed", também mostrado no relatório).
- `executive-report` — **"CGNAT — resumo por equipamento"**: uma linha por CGNAT com o pior pool de portas (e quando esgota), a maior % de falha de porta, a % de recusas pela cota de sessões e as sessões ativas, com a situação geral.

---

## [0.28.0] - 2026-12-09

### Adicionado
- `cgnat` A10 — **% de falhas de alocação de porta por protocolo** (TCP, UDP, ICMP; NAT fixo e dinâmico, também por partição): indisponível ÷ (alocadas + indisponível), acumulado e no período desde a execução anterior (formato validado no TH3350). Tabela "Alocação de portas" no relatório; a % do período entra na mensagem dos alarmes de "NAT Port Unavailable"; métrica `port_fail` no histórico.
- `executive-report` — seção **"CGNAT — falhas de alocação de porta"**: por equipamento, NAT e protocolo, início, atual, média, máximo, variação e evolução diária (atenção ≥ 5%, crítico ≥ 15%, subindo ≥ 3 pontos).
- `cgnat` A10 — **configuração do NAT fixo** (`show running-config | include fixed-nat`, novo check `config`) ⚠: faixas inside/NAT, IPs de cada lado, assinantes por IP NAT e **portas por assinante** (`ports-per-user` ou calculado com `ports_per_ip`), com IPs NAT configurados × em uso.

---

## [0.27.1] - 2026-12-09

### Corrigido
- `cgnat` A10 (validado num TH3350 só com NAT fixo, sem VRRP-A e sem partições):
  - `show cgnv6 nat pool statistics` com "No NAT Pool configured." gerava ALERTA de "saída não reconhecida"; agora é INFO "nenhum pool de NAT dinâmico (LSN) configurado".
  - `show vrrp-a` com "vrrp-a not enabled" vira INFO "VRRP-A não habilitado — equipamento sem par de HA".
  - Sessões: o ACOS não mostra "Max Sessions"; a capacidade passa a ser em uso + "Curr Free Conn", e o uso da tabela de sessões é avaliado.
  - `show partition` sem partições ("Total Number of active partitions: 0") confirmado: nenhuma consulta extra.
- Saídas reais anonimizadas viraram amostras de teste.

---

## [0.27.0] - 2026-12-09

### Adicionado
- **`cgnat` A10: partições L3V.** Depois das verificações no `shared`, lista as partições (`show partition`) e, na mesma sessão SSH, entra em cada uma (`active-partition NOME`) e repete pools, contadores, sessões e HA. Os itens aparecem com o prefixo da partição (`cgn-corp/pool-corp`), há a tabela **Partições (L3V)** por equipamento (pior pool, sessões, HA), os contadores entram no histórico por partição e as sessões das partições somam no resumo e nas métricas. Partição sem acesso vira ALERTA e a coleta segue nas outras. Configuração: `partitions` (padrão ligado), `partition_include`, `partition_exclude`, `max_partitions`. ⚠ formato de `show partition` e prompt dentro da partição a validar.

### Segurança
- `active-partition NOME` é o único comando fora de `show/display/dir` aceito pelo toolkit: só em A10, com nome de partição validado (letras, números, `_ . -`), e o comando dentro da partição continua passando pela lista de comandos permitidos. A sessão volta ao `shared` antes de qualquer comando sem partição.

---

## [0.26.2] - 2026-12-08

### Adicionado
- **`scripts/check_panel.sh`**: confere o que o painel precisa no servidor, sem alterar nada — `proc_open` em `disable_functions` (sem "Gerar PDF"), `open_basedir`, Chromium ausente/snap ou que não gera PDF como `www-data` (teste real, rodando como root), pasta de relatórios sem leitura/setgid ou com grupo errado, `web/config.php` e o `fastcgi_pass` do nginx apontando para socket inexistente. O `update.sh` roda ele no fim quando há nginx/PHP-FPM; vai no `arquivos.tar.gz`.
- **CI no Debian 12 e 13** (job `panel-debian`, contêineres `debian:bookworm` e `debian:trixie`): painel e scripts testados com o `php-cli`/bash do Debian, sem extensões extras — o "CI ok" passa a exigir esse job.

### Corrigido
- Painel — "Gerar PDF": numa falha (nome inválido, Chromium com erro…) o `exit` pulava a limpeza, deixando o diretório temporário em `/tmp` e o lock preso até o fim do processo do PHP-FPM; agora a falha é tratada por exceção e o temporário e o lock são sempre liberados.

---

## [0.26.1] - 2026-12-08

### Corrigido
- Painel — **"Gerar PDF" devolvia HTTP 500** em servidores sem a extensão `php-mbstring` (padrão do `php-fpm` no Debian): `mb_substr()` não existia e o PHP parava com erro fatal. O limite de 50 caracteres agora é feito sem mbstring.
- Painel — qualquer falha ao gerar o PDF (erro do PHP ou do Chromium) vira mensagem legível no pop-up e é registrada no log do PHP-FPM, em vez de um "HTTP 500" sem detalhes.
- Testes: o painel e o "Gerar PDF" passam a ser testados também com PHP sem extensões (`php -n`).

---

## [0.26.0] - 2026-12-08

### Adicionado
- **`noc-toolkit cleanup`**: apaga da pasta de relatórios os HTML, PDF e JSON do toolkit com mais de N dias (`--keep-days`, padrão `general.keep_days` ou 90; `--demo-days` para demonstrações; `--dry-run`; `-q`). Outros arquivos da pasta não são tocados.
- **Painel — "Gerar PDF"** em cada relatório (com o Chromium no servidor): **pop-up para o nome do arquivo**, limitado a 50 caracteres, bloqueando enquanto se digita os caracteres inválidos no Windows/Linux (`< > : " / \ | ? *` e de controle), sem ponto/espaço no fim e recusando nomes reservados do Windows (`CON`, `NUL`, `COM1`…); a mesma regra é validada no servidor. Opção "só equipamentos em ALERTA/CRÍTICO". O PDF é gerado em diretório temporário, entregue como download com o nome escolhido e apagado — a pasta de relatórios não é alterada. Um PDF por vez; só via POST do próprio painel. `'pdf_generate' => false` desliga.
- **`--pdf-title "TEXTO"`** (módulos e `executive-report`): título no topo do PDF (ex.: "Chamado 12345 - Operadora X"), com a mesma regra de 50 caracteres; implica `--pdf`. No painel, o nome do arquivo escolhido no pop-up vira o título.

### Alterado
- `docs/COMANDOS.md`: nova seção 15 (`cleanup`); as seções seguintes foram renumeradas (16–23).

---

## [0.25.0] - 2026-12-08

### Adicionado
- **`--pdf` em todos os módulos** (agora também `ospf-mpls`, `gpon` e `cgnat`).
- **`--pdf-only-problems`** (todos os módulos; implica `--pdf`): no PDF, o detalhe só traz os equipamentos em ALERTA/CRÍTICO — resumo, cards e ocorrências continuam completos, e um aviso informa quantos equipamentos sem problema foram omitidos. Para anexar a chamados sem dezenas de páginas de equipamentos OK.
- **Painel**: link **PDF** ao lado de "Abrir" e "JSON" quando o relatório tem PDF; entregue por `?pdf=arquivo.pdf` com a mesma validação de nome (a pasta continua sem exposição no nginx).

---

## [0.24.0] - 2026-12-08

### Adicionado
- **`--pdf` nos módulos `bgp`, `bng`, `environment` e `system`**: além do HTML, gera o PDF do relatório (mesmo nome, `.pdf`) pelo Chromium/Chrome headless — A4 paisagem, tema claro, detalhe de todos os equipamentos expandido e saídas brutas (`--include-raw`) completas. Útil para anexar a chamados com operadora ou fornecedor. Se o PDF falhar, o HTML é mantido e o código de saída só vira erro (3) quando não há ALERTA/CRÍTICO a reportar.

---

## [0.23.0] - 2026-12-08

### Adicionado
- **Tema padrão configurável**: `'theme' => 'auto'|'light'|'dark'` no `web/config.php` (ou `NOC_THEME`) para o painel e os relatórios abertos por ele; `general.report_theme` no `settings.yaml` para os relatórios abertos direto do arquivo. A escolha feita no botão continua prevalecendo.
- **Modo TV / parede** no painel (`?tv=1` ou link "modo TV"): tema escuro (`&theme=light` para telas claras), fonte maior, relógio, só cards, última execução de cada módulo e os 10 últimos relatórios reais, com **recarga automática** a cada `tv_refresh` segundos (padrão 120; `&refresh=N`, mínimo 30).
- **`executive-report --pdf`**: gera também o PDF (A4 paisagem, tema claro, sem as tabelas "Ver dados") pelo Chromium/Chrome headless, sem dependências Python novas. Navegador: o primeiro `chromium`/`google-chrome` do PATH ou `general.pdf_browser`. Sem navegador, o HTML é gerado e o comando explica como instalar (`sudo apt install chromium`).

### Melhorado
- Impressão: cores e barras preservadas (`print-color-adjust: exact`), títulos não ficam sozinhos no fim da página, e o executivo cabe na largura do A4 paisagem.

---

## [0.22.0] - 2026-12-08

### Adicionado
- **Tema claro / escuro** no painel (`web/index.php`) e em todos os relatórios (módulos e executivo): botão no cabeçalho alterna **Automático** (segue o sistema, como antes) → **Claro** → **Escuro**. A escolha fica no navegador (`localStorage`) e é a mesma no painel e nos relatórios abertos por ele, sincronizada entre abas; aplicada antes de desenhar a página (sem piscar).
- Impressão sempre no tema claro (antes, com o sistema em modo escuro, saía texto claro sobre fundo branco).

---

## [0.21.1] - 2026-12-08

Parte 5/5 das melhorias de 08/12.

### Adicionado
- **Tempo de cada comando**: na saída bruta do relatório (`--include-raw`, todos os módulos), no `-v` e na linha de progresso quando um comando passa de 10 s ("mais lento: '…' 31.2s").
- `bng` Huawei: **cache dos membros dos `ip-pool-group`** (`state/bng_cache.json`), relido a cada `pool_group_cache_hours` (padrão 6; 0 = sempre lê) — evita varrer a configuração inteira (~30 s no NE40) em toda execução. O relatório indica quando os grupos vieram do cache.
- Histórico: **perfil de credencial** usado em cada equipamento; a troca (ex.: TACACS → usuário local) vira evento "credencial" e INFO no relatório.

---

## [0.21.0] - 2026-12-08

Parte 4/5 das melhorias de 08/12.

### Adicionado
- `executive-report`: coluna **"Com IPv6"** nos assinantes por BNG — parcela com IPv6 na última leitura e variação no período (p.p.; queda de 5 p.p. ou mais em destaque).
- `executive-report`: **prefixos IPv6** (tipos "IPv6 PD" e "IPv6 ND/RA") na capacidade dos pools, com tendência e previsão de esgotamento.
- `executive-report`: nos Huawei, o IPv4 vem do **uso por domínio informado pelo BNG** (tipo "domínio IPv4") no lugar dos grupos de pools por domínio.
- Pools, grupos, prefixos e domínios **cativos** (suspensão/débito) ficam fora da capacidade no executivo.

---

## [0.20.0] - 2026-12-08

Parte 3/5 das melhorias de 08/12.

### Adicionado
- `bng` Huawei: **vínculo pool → prefixo IPv6** com `display ipv6 pool NOME` na 2ª rodada (`ipv6_pool_detail`, padrão ligado) ⚠; sem leitura, liga pelo nome (`pool_ipv6_pd` ↔ `prefix_ipv6_pd`, marcado "pelo nome"). A tabela de pools IPv6 mostra os pools e os **domínios** (`ipv6-pool` no AAA) de cada prefixo.
- `bng` Huawei: **rota BGP dos prefixos PD** (`ipv6_route_check: true`, desligado por padrão): `display bgp ipv6 routing-table PREFIXO TAMANHO` para cada PD global; prefixo fora da BGP do BNG = ALERTA. Comando configurável em `ipv6_route_cmd` ⚠.
- Testes: a demonstração agora é verificada também na 2ª rodada de comandos.

---

## [0.19.4] - 2026-12-08

Parte 2/5 das melhorias de 08/12.

### Adicionado
- `bng`: **pools e domínios cativos** (`captive_pools`, regex; padrão `suspens`, `debito`, `bloque`): pools IPv4, grupos, prefixos IPv6 e domínios de suspensão/débito não alarmam capacidade (INFO acima de `pool_warning`) e aparecem marcados "(cativo)".
- `bng`: **assinantes suspensos/em débito** — online nos domínios cativos (ou, sem online por domínio, endereços em uso nos pools cativos); card na seção de assinantes e métrica `subscribers_captive`.
- `bng` Huawei: RADIUS down num **template que nenhum domínio usa** (`radius-server` nos domínios AAA) vira INFO.

### Corrigido
- `bng`: leitor de RADIUS tomava um horário/duração (ex.: `00:56:49`) como endereço IPv6 do servidor, e a porta "engolia" o IP seguinte.

---

## [0.19.3] - 2026-12-08

Parte 1/5 das melhorias de 08/12.

### Adicionado
- `bng` Huawei: **online por domínio** com `display access-user` (resumo do NE40); a coluna "Online" da tabela de uso por domínio volta a ter dados. Proteção: se a versão listar usuário a usuário, a saída é ignorada com INFO (`domain_users: false` desliga).
- `bng`: **assinantes em domínio inesperado** (`unexpected_domains`, padrão `default0`/`default1`) = ALERTA — usuário fora do domínio certo.
- `bng` Huawei: **`ip-pool-group` inexistente ou vazio** usado por domínio = ALERTA (assinantes do domínio sem IPv4).
- `bng`: na queda do IPv6, indica quando os **dual-stack viraram só-IPv4** (reconexão sem IPv6).
- Histórico: contagem de só-IPv4 e só-IPv6 por BNG (`state/history.json`) e métrica `subscribers_v6_only`.

---

## [0.19.2] - 2026-12-08

### Corrigido
- `bng` Huawei: pool cheio dentro de um **`ip-pool-group`** com folga no grupo virava ALERTA ("confira a ordem de uso"). O NE40 esgota um pool antes de usar o próximo do grupo, então é o funcionamento normal: agora é INFO, como nas cadeias `link` do Junos — quem alarma é o grupo (ex.: `poolpub` a 80/90%).
- Relatório: coluna "Online" da tabela de uso por domínio só aparece quando o comando de assinantes traz o online por domínio.

---

## [0.19.1] - 2026-12-08

### Corrigido
- `bng` Huawei (NE40): o `display access-user online-total-number` escreve **"Dual users"** (e não "Dual-Stack users"); os dual-stack não eram contados e o relatório mostrava "0 com IPv6".

### Adicionado
- `bng`: **assinantes só com IPv6** (sem IPv4) acima de `ipv6_only_max` (padrão 0) = ALERTA — indica falha na entrega do IPv4 (pool/CGNAT, RADIUS ou perfil do domínio). `-1` desliga.
- `bng`: INFO quando IPv4 + IPv6 + Dual-stack não fecha com o total (rótulo de pilha não reconhecido), em vez de mostrar uma contagem de IPv6 errada.

---

## [0.19.0] - 2026-12-08

### Adicionado
- `bng` Huawei: **uso por domínio AAA** informado pelo próprio equipamento — `display ip-pool pool-usage` (IPv4) e `display ipv6-pool pool-usage` (IPv6 ND/RA e PD), formatos validados em NE40. Tabela "Uso por domínio" no relatório (domínios com os mesmos pools numa linha, com assinantes online), alarmes 80/90% sem duplicar os de grupo de pools/prefixo.
- `bng` Huawei: **assinantes online por domínio** (bloco "Domain-name / Online-user" do `display access-user`).
- Contagem por pilha (IPv4 / IPv6 / Dual-stack) validada com a saída real do NE40.

---

## [0.18.4] - 2026-12-08

### Corrigido
- `bng`: `-C ipv6` junto com outros `-C` (ex.: `-C ipv6 -C pools`) não coletava o total de assinantes — a contagem com IPv6 e a queda do IPv6 ficavam sem dados. Agora `-C ipv6` sempre inclui o comando de assinantes.
- `bng`: resumo e cards não mostram mais "0 assinantes", "RADIUS 0/0" e "CGNAT em 0" quando esses itens não foram coletados.
- `bng` Huawei: leitura dos membros de `ip pool-group` validada com a saída real do NE40 (linhas `acl ip-pool` ignoradas).

---

## [0.18.3] - 2026-12-08

### Corrigido
- `bng` Huawei (NE40): detalhe do prefixo IPv6 (`display ipv6 prefix NOME`) validado com a saída real — capacidade = livres + em uso; contadores `Bound Prefix Count`, `Radius Used Total/Online` e `Reserved Type` não são mais confundidos com uso, total ou tipo; `PD Prefix Len` lido como tamanho da delegação.
- `bng` Huawei: domínios com **`ip-pool-group`** (em vez de `ip-pool`) não eram reconhecidos ("nenhum domínio com ip-pool encontrado"). Os membros de cada grupo vêm de `display current-configuration | include ip.pool` ⚠ e o grupo aparece com o nome do `ip-pool-group` e os domínios que o usam (ex.: `poolpub (bras-empire, rede-nacional)`).
- `bng` Huawei: `ipv6-pool` dos domínios é lido (base para o vínculo pool → prefixo).

---

## [0.18.2] - 2026-12-08

### Corrigido
- `bng` Huawei (NE40): `display ipv6 pool` e `display ipv6 prefix` vinham como "saída não reconhecida". No NE40 elas são **listas** (nome, tipo LOCAL/DELEGATION, prefixo/tamanho), sem uso — agora são lidas.

### Adicionado
- `bng` Huawei: **uso de cada prefixo IPv6** numa 2ª rodada (`display ipv6 prefix NOME`, até `ipv6_max_prefixes`; `ipv6_prefix_detail: false` desliga). Capacidade do PD calculada pelo tamanho quando o equipamento não informa o total (/40 entregando /56 = 65.536). ⚠ formato do detalhe a validar.
- Relatório: tipo (PD ou ND/RA·NA) e prefixo de cada pool IPv6; lista dos pools IPv6 configurados. Prefixos sem uso informado viram INFO pedindo a saída do detalhe.

---

## [0.18.1] - 2026-12-08

### Adicionado
- **Senha de enable por perfil de credencial**: `enable_password_env: NOME_DA_VARIAVEL` (no `.env`) ou `enable_password: login` (a mesma do login). **Não informada — sem a chave, ou variável ausente/vazia — o enable vai em branco** (padrão do A10). Ex.: usuário local `redenoc` do A10.
- `check-config` mostra a situação da senha de enable de cada perfil.

### Melhorado
- Enable recusado no A10 com motivo claro: autorização TACACS ou senha do enable recusada (indicando quando foi enviada em branco).

---

## [0.18.0] - 2026-12-08

### Adicionado
- **`bng`: verificação de IPv6** (Huawei ME60/NE40E/NE8000 e Juniper MX), nova verificação `ipv6` (roda junto com `subscribers`/`pools`; `-C ipv6` sozinho; `ipv6: false` desliga):
  - **Assinantes com IPv6**: Huawei pela pilha IPv4/IPv6/Dual-stack do `display access-user online-total-number`; Juniper pelos vínculos de `show dhcpv6 server binding summary`.
  - **Queda só do IPv6** desde a execução anterior (20/50%, mínimo 100): identifica quando o total ficou estável — falha de DHCPv6/PD, RA ou rota IPv6, que passa despercebida porque os clientes continuam em IPv4. IPv6 zerado é crítico; queda que acompanha a geral vira INFO.
  - **Pools IPv6 (NA e PD)**: Huawei `display ipv6 pool` / `display ipv6 prefix`; Juniper linhas `inet6` dos address-pools (separadas dos pools IPv4). Limites `ipv6_pool_warning`/`ipv6_pool_critical` (80/90%).
  - `ipv6_min_share`: alerta se a parcela com IPv6 ficar abaixo do esperado.
  - Relatório: cards de assinantes com IPv6 e pools IPv6, coluna IPv6 na visão por equipamento, pilha por equipamento e tabela "Pools IPv6 (NA / PD)"; métrica `subscribers_v6` no histórico.
  - ⚠ Formatos ainda não validados em equipamento real: rode com `--include-raw` no primeiro uso.

### Corrigido
- `bng`: tipos IPv6/Dual-stack não são mais contados como tipo de acesso (PPPoE/IPoE).

---

## [0.17.5] - 2026-12-07

### Corrigido
- **A10: `enable` recusado pelo TACACS.** Com o login funcionando, o `enable` recebeu "% Command authorization
  failed" e o driver padrão do Netmiko travou esperando o eco do comando. Novo driver `A10AcosSSH`: lê até o prompt
  ou o pedido de senha com espera de até 40 s, responde a senha de enable em branco e repete o `enable` até 3 vezes
  quando a autorização é recusada; `terminal length 0` também com nova tentativa.
- Comando `show` com "Command authorization failed" é repetido uma vez (todas as plataformas). Se continuar
  recusado, o `cgnat` mostra "comando não autorizado (TACACS)" em vez de "saída não reconhecida".

---

## [0.17.4] - 2026-12-07

### Corrigido
- **A10: login.** Os logs mostraram que o A10 descarta o **primeiro pedido de autenticação de cada conexão** (leva
  13–15 s e recusa, seja `password` ou keyboard-interactive) e só aceita a senha por keyboard-interactive. O `ssh` do
  terminal não sofre porque o 1º pedido dele é `none` (só pergunta os métodos). Agora, nos A10, o toolkit faz igual:
  `none` → keyboard-interactive → `password`, e espera até 30 s pela autenticação e pelo banner
  (`SLOW_AUTH_PLATFORMS`). Teste com servidor SSH que reproduz o comportamento.

---

## [0.17.3] - 2026-12-07

### Corrigido
- **A10: conexão encerrada logo após o login.** O log com `-v` mostrou o A10 recusando a senha pelo método
  `password`, aceitando por keyboard-interactive e, em seguida, fechando a conexão ao abrir a sessão (`EOFError`).
  O `ssh` do terminal tenta keyboard-interactive antes de `password` e não passa pela recusa. Agora, nos A10, o
  toolkit também usa keyboard-interactive primeiro e só cai para `password` se o equipamento não oferecer o método.
  `ssh.keyboard_interactive: first` aplica essa ordem a todas as plataformas.
- Conexão encerrada pelo equipamento (`EOFError`) passa a ser explicada: "o equipamento encerrou a conexão SSH logo
  após o login — tempo de login esgotado, limite de sessões SSH ou política do equipamento".

---

## [0.17.2] - 2026-12-07

### Alterado
- **Erros de SSH dizem em que etapa a sessão parou.** Antes, qualquer timeout virava "equipamento inalcançável ou
  porta SSH bloqueada", inclusive quando o login já tinha passado. Agora:
  - "Timeout na conexão TCP" — inalcançável ou porta bloqueada;
  - "Timeout esperando o banner SSH" / "Timeout na autenticação";
  - "Login aceito, mas o equipamento não mostrou o prompt esperado ao preparar a sessão (enable / paginação)";
  - "Login aceito, mas o modo enable foi recusado";
  - "Sessão aberta, mas o equipamento parou de responder durante o comando '...'" (saída grande ou prompt diferente).
- **`-v` mostra o diálogo SSH** com o equipamento (netmiko em DEBUG: o que foi enviado e lido no canal; paramiko em
  INFO: métodos de autenticação). Senhas continuam mascaradas, inclusive nas formas escapadas que aparecem nesses logs.

---

## [0.17.1] - 2026-12-07

### Corrigido
- **Login SSH em equipamentos que só aceitam a senha por keyboard-interactive** (visto nos A10 Thunder): o
  equipamento anuncia o método `password` mas recusa a senha por ele; o `ssh` do terminal tenta keyboard-interactive
  sozinho e entra, o toolkit dava "Falha de autenticação". Agora, com a senha recusada pelo método `password`, o
  toolkit tenta uma vez por keyboard-interactive, respondendo a senha às perguntas do equipamento
  (`core/sshauth.py`). Vale para todas as plataformas; desligável com `ssh.keyboard_interactive: false`.
  Testado com um servidor SSH local que reproduz o comportamento.
- A mensagem de falha de autenticação passa a dizer que os dois métodos foram tentados.

### Documentação
- A10: `enable` com senha em branco (o driver já faz) e o fallback de keyboard-interactive.

---

## [0.17.0] - 2026-12-07

### Adicionado
- **Módulo `cgnat`** (`noc-toolkit cgnat`): CGNAT dedicado **A10 Thunder CGN**, **Juniper SRX**, **Hillstone** e
  **F5 BIG-IP**, com **NAT dinâmico** (PAT/NAPT e PBA) e **NAT fixo** (determinístico / Fixed-NAT / estático):
  - pools: uso de portas ou blocos (alarme no NAT dinâmico, 80/90%) e de IPs;
  - contadores de falha de tradução / porta indisponível, quota de portas por assinante e uso do pool reserva,
    avaliados pelo **aumento desde a execução anterior** (os contadores são acumulados no equipamento). No NAT fixo,
    porta indisponível = **assinante estourando o próprio bloco**, com orientação própria (aumentar portas por
    assinante / pool reserva); no F5, as causas do `failure-cause` entram na mensagem;
  - sessões em uso × máximo e falhas ao criar sessão;
  - alta disponibilidade: A10 VRRP-A, SRX chassis cluster (estado, failover count, monitor-failures), Hillstone HA
    group e F5 failover — par ausente, estado ruim e failover desde a última execução.
  - Tipo de NAT detectado pela fonte (A10 `fixed-nat`), pelo pool (SRX `Deterministic`/`Port block size`,
    Hillstone modo da regra) ou pela configuração (F5 `mode`, com capacidade de blocos do PBA pelos membros).
- **Plataformas novas no inventário:** `a10` (aliases `acos`, `thunder`), `hillstone` (`stoneos`), `f5` (`bigip`)
  e a série `srx` do Juniper (`juniper_srx`). Também aceitas pelo `inventory-import`.
- **Executivo:** o uso de portas dos pools de NAT dinâmico do `cgnat` entra na "Capacidade dos pools de IP"
  (tipo "CGNAT portas"), com previsão de esgotamento.
- Painel web, CI, release e demos incluem o `cgnat` (6 equipamentos fictícios).

### Alterado
- `docs/COMANDOS.md`: nova seção 12 (`cgnat`); as seções seguintes passam a 13–22 (manutenção e releases agora é a 22).

### A validar em equipamento real
- Todos os comandos do `cgnat` vêm da documentação dos fabricantes (⚠ em `docs/COMANDOS.md`). Saída não
  reconhecida já vem anexada no relatório.

---

## [0.16.1] - 2026-12-07

### Corrigido
- **`scripts/update.sh`:** pedir uma versão que não existe (ou um download que falha) não deixa mais uma pasta vazia
  em `.releases/`.

### Alterado
- Primeira versão publicada pelo fluxo de pull request: a alteração só entra no `main` depois do "CI ok" verde.

---

## [0.16.0] - 2026-12-07

### Adicionado
- **Release com pacote para instalar:** toda release passa a ter em anexo o `.whl`, o
  `noc-toolkit-X.Y.Z-arquivos.tar.gz` (exemplos de configuração e inventário, painel web e documentação) e
  `SHA256SUMS`. O `scripts/build_release.sh` gera os anexos e testa o `.whl` num ambiente limpo, rodando as demos,
  antes de publicar. As notas trazem os comandos para instalar sem clonar. A v0.15.1 recebeu os anexos depois de
  publicada.
- **`scripts/update.sh`:** atualiza ou instala com um comando a partir das releases: baixa (gh ou `GH_TOKEN`),
  confere o `SHA256SUMS`, instala o `.whl`, atualiza painel/exemplos/documentação com `.bak-<versão>` do que foi
  alterado, confere a versão e roda o `check-config`. Nunca toca em configuração, inventário, `.env`, `state/` e
  `reports/`; guarda as últimas 3 versões em `.releases/` para voltar de versão; recusa rodar num clone git.
  Vai dentro do `noc-toolkit-X.Y.Z-arquivos.tar.gz`.
- **CI:** verificação única **"CI ok"** (exigida pela proteção do `main`), checagem de sintaxe dos scripts de shell;
  o CI roda em pull requests e no `main`.

### Alterado
- Notas de release ensinam a atualizar com o `update.sh`.
- O `main` passa a aceitar alterações só por pull request com o "CI ok" verde (`docs/COMANDOS.md`, seção 21).

---

## [0.15.1] - 2026-12-07

### Adicionado
- **Release automática:** `.github/workflows/release.yml` cria a tag `vX.Y.Z` e a release no GitHub quando uma versão
  nova chega ao `main` e o CI passa. Notas de `.github/release-notes/vX.Y.Z.md` (se existir) ou da seção da versão no
  `CHANGELOG.md` (`scripts/release_notes.py`). Testes garantem versão igual nos 3 arquivos e nota no CHANGELOG.

### Corrigido
- **bng:** em equipamento com cadeias `link`, o agrupamento pelo nome fica desligado. Antes, num MX com pools
  "pool-N", os pools fora da cadeia (ex.: pool-43, pool-98..125) eram juntados num grupo "pool" indevido.

## [0.15.0] - 2026-12-07

### Adicionado
- **executive-report — licença de assinantes por BNG:** o `bng` grava o limite da licença de assinantes
  (Huawei "BAS user"/`LME0BASUSR`, Junos `scale-subscriber`); o executivo mostra licença, uso da licença e
  **em quantos dias o BNG chega ao limite** pela tendência do pico diário. Novas situações: **no limite** (crítico)
  e **licença** (≥ 80% ou limite em até 60 dias).
- Amostra real `juniper_pool_links_mx204.txt` (cadeia de 125 pools, fora de ordem e com saltos) com testes.

### Alterado
- **bng — cadeias `link`:** pools cheios dentro de uma cadeia não geram mais um achado cada (com 110 pools cheios
  eram 110 críticos); só a cadeia alarma pelo uso somado ("na cadeia"), e os pools ficam como INFO. No relatório, os
  pools da cadeia ficam recolhidos numa linha expansível e a lista de pools do grupo mostra início → … → fim.
- Tabela de assinantes do executivo mais enxuta (sem "pico início", "maior pico" e "menor leitura").

## [0.14.0] - 2026-12-07

### Adicionado
- **bng — pools encadeados do Juniper (`link`):** novo comando
  `show configuration access address-assignment | display set | match link` monta as cadeias (`A → B → C`) e as
  agrupa (origem "encadeado"). Pool esgotado com a cadeia ainda com folga vira alerta, com a mensagem de que os
  próximos pools do link seguem entregando IP. Também lê o formato hierárquico (`pool A { link B; }`).
- **executive-report — assinantes online por BNG:** pico diário, variação no período, maior pico, menor leitura e
  maior queda entre duas verificações seguidas (com horário). Situações queda/instável/crescendo/estável e gráfico,
  logo acima da capacidade dos pools.

### Alterado
- Lista de comandos somente leitura: `| display set` (formatação do Junos) passa a ser permitido.
- Mensagem de pool esgotado dentro de grupo com folga não diz mais "novos assinantes não recebem IP".
- Gráfico de linhas do executivo: escala automática "redonda" para unidades que não são dBm e números com milhar.

## [0.13.0] - 2026-12-07

### Adicionado
- **bng — grupos pelo domínio (Huawei):** novo comando `display current-configuration configuration aaa | exclude cipher`
  lê `domain X` → `ip-pool Y` e agrupa os pools de cada domínio. Domínios com os mesmos pools viram um grupo só;
  pool compartilhado entre domínios aparece em todos. Prioridade: `pool_groups` > domínio > nome.
  `pool_group_domain: false` desliga. A saída da configuração AAA nunca é anexada ao relatório.
  Também lê o formato `display domain name X` (`IP-pool-name :`).
- **executive-report — capacidade dos pools de IP:** o `bng` grava o uso de cada grupo (e de cada pool fora de grupo)
  no histórico; o executivo mostra uso no início e agora, pontos/dia, livres e **em quantos dias esgota**, com
  situações esgotado/crítico/atenção/crescendo/estável e gráfico dos 5 que mais preocupam.
- **environment e system — saída bruta automática** para comandos não reconhecidos (como `bng` e `gpon`).
  O relatório do `system` passa a mostrar as notas de comando por equipamento.

### Alterado
- Gráfico de linhas do executivo (Rx) generalizado: unidade, casas decimais e escala fixa configuráveis.
- Demo do executivo inclui execuções do `bng` (63 verificações na semana).

## [0.12.0] - 2026-12-07

### Adicionado
- **bng — grupos de pools (mesmo domínio):** pools com o mesmo nome e sufixo numérico diferente
  (`pool-x-01`, `pool-x-02`) são agrupados e avaliados pela soma. Pool cheio com o grupo com folga vira **alerta**
  (antes crítico), com a sugestão de conferir a ordem de uso no domínio; grupo sem folga continua crítico.
  Grupos explícitos em `modules.bng.pool_groups` (ou `bng.pool_groups` no equipamento); `pool_group_auto: false`
  desliga o automático. Nova tabela "Grupos de pools" no relatório.
- **bng — endereços desabilitados:** `Disable` do Huawei é descontado da capacidade; uso e livres passam a refletir o
  que pode ser entregue. Nova coluna "Desabilitados".
- **bng e gpon — saída bruta automática:** comando com saída não reconhecida já anexa a saída (até 150 linhas) no
  relatório, sem precisar de `--include-raw`.

### Alterado
- Demo do `bng`: BNG-HW-02 usa a saída real do NE40 (`huawei_ip_pool_ne40.txt`).

## [0.11.3] - 2026-12-07

### Corrigido
- **bng (Huawei):** `display ip pool` no formato em blocos do NE40 (`Pool-Name :` / `IP address Statistic` / `Ratio :`)
  não era reconhecido ("saída não reconhecida"). Agora lê total, usados e `Ratio` de cada pool, e o resumo global
  do fim da saída (`IP address pool Statistic`) não é mais confundido com o último pool.
- Amostra real adicionada em `modules/bng/samples/huawei_ip_pool_ne40.txt` com teste de regressão.

## [0.11.2] — 2026-12-07

### Corrigido
- Relatórios HTML: nomes de equipamento (links) usavam a cor padrão do navegador (azul/roxo de visitado), quase ilegíveis no modo escuro e sobre as linhas de crítico/alerta. Agora usam a cor do texto, em negrito, com sublinhado discreto; a cor de destaque aparece só ao passar o mouse

---

## [0.11.1] — 2026-12-07

### Corrigido
- Credenciais: `username_env`, `password_env` e `key_passphrase_env` com algo que não é nome de variável de ambiente (ex.: o próprio usuário ou a senha) agora geram erro claro explicando a correção, sem exibir o valor. Antes, o toolkit procurava uma variável com esse nome, não achava e seguia com usuário vazio
- Usuário vazio no prompt é pedido de novo (até 3 vezes) em vez de tentar a conexão sem usuário
- README: exemplo de perfil com `username:` + senha no `.env`

---

## [0.11.0] — 2026-12-07

Novo módulo **`bng`** para concentradores de assinantes **Huawei** (ME60/NE40E/NE8000) e **Juniper MX**, **com e sem CGNAT**.

### Adicionado
- **Módulo `bng`** (BNG Health Check):
  - Assinantes online por tipo (PPPoE, IPoE, DHCP, L2TP) e estado (Junos); **queda brusca** desde a execução anterior (desconexão em massa), mínimo esperado e sessões presas fora de ACTIVE
  - Pools de IP (esgotado, 80/90%), servidores RADIUS por grupo (todos down = crítico; parte down = alerta) e licenças (usuários BAS, `scale-subscriber`, sessões CGN)
  - **CGNAT opcional por equipamento** (`bng.cgnat: true`; `cgnat_card: spc3|msmpc` no Juniper; `subscribers: false` para CGNAT dedicado): uso de endereços e **portas** dos pools NAT, sessões NAT (queda e zero sessões com assinantes), placas de serviço (fora de operação, CPU)
  - RADIUS e placas CGNAT no histórico (categorias RADIUS e CGNAT no relatório executivo); totais de assinantes e sessões NAT gravados como métricas
  - Só atende Huawei NE / Juniper MX marcados como BNG/CGNAT (seção `bng:`, ou função/tag `bng`, `bras`, `cgnat`), para não enviar comandos de BNG a roteadores de núcleo e borda
  - `-C/--check`, `--cgnat`, `ignore_pools`, comandos por perfil (`huawei`, `juniper`, `huawei_cgnat`, `juniper_cgnat_spc3`, `juniper_cgnat_msmpc`)
- 15 testes novos (210 no total)

### A validar em equipamento real
- Huawei CGNAT (`display nat address-group usage`, `display nat session table size`, `display nat instance`) e Junos `show network-access address-assignment address-pools`

---

## [0.10.0] — 2026-12-07

### Adicionado
- **`noc-toolkit inventory-import ARQUIVO`:** gera ou atualiza o `devices.yaml` a partir de um TXT com nome, IP, plataforma, grupo, site e **porta SSH** (gravada em cada equipamento como `port:`)
  - Separador detectado (`;`, tabulação, `|`, `,` ou espaços com aspas); cabeçalho opcional define a ordem das colunas; colunas extras `role`, `tags` e `credential`
  - Validação por linha (IPv4/IPv6/hostname, plataforma e série, porta 1–65535, nome repetido); qualquer erro cancela a gravação, salvo `--skip-invalid`
  - Mescla preservando comentários e campos manuais; grupos novos criados em `groups`; idempotente; gravação atômica com backup; `--dry-run`, `--only-new`, `--default-port`
  - Modelo `inventory/devices.example.txt`
- `--dry-run` dos módulos mostra `IP:porta` quando a porta SSH não é a 22

### Alterado
- O carregador do inventário recusa `port` não numérica ou fora de 1–65535
- `.gitignore`: `inventory/*.txt` (exceto o modelo), backups do inventário e `web/config.php`
- 13 testes novos (195 no total)

---

## [0.9.1] — 2026-12-07

### Corrigido
- `web/nginx.conf.example`: o `try_files` dentro do `location = /` duplicava o do `snippets/fastcgi-php.conf` do Debian e o `nginx -t` falhava. Agora há um único `location = /` para o painel e bloqueios explícitos para outros `.php` e arquivos ocultos (configuração validada em servidor Debian com PHP 8.4)
- Exemplo traz o socket do PHP-FPM por versão (Debian 13: `php8.4-fpm.sock`, Debian 12: `php8.2`, Ubuntu 24.04: `php8.3`) e a adaptação para Fedora/RHEL

---

## [0.9.0] — 2026-12-07

**Painel web** para navegar pelos relatórios (nginx + PHP).

### Adicionado
- `web/index.php`: lista todos os relatórios HTML com o mesmo visual dos relatórios — última execução de cada módulo (status, data, "há quanto tempo", aviso de módulo parado há mais de 24h), gráfico de relatórios por dia (14 dias, clicável), lista agrupada por dia com hora de geração, módulo, resumo, tamanho e links para HTML/JSON; filtros por texto, módulo, status, período e demonstração (lembrados no navegador)
- Entrega dos relatórios pelo próprio painel (`?view=`/`?json=`), com validação do nome e do caminho e a mesma CSP dos relatórios — a pasta `reports/` não fica exposta
- `web/config.example.php` e `web/nginx.conf.example` (só o `index.php` publicado; exemplos de restrição por rede e `auth_basic`)
- Instruções de instalação no README (Debian/Ubuntu e Fedora/RHEL, permissões com setgid, SELinux)
- 4 testes do painel com o PHP de linha de comando (182 no total); CI valida a sintaxe do PHP

---

## [0.8.0] — 2026-12-07

Novo módulo **`gpon`** para OLTs (Huawei, ZTE, Nokia, FiberHome e Datacom) e **evolução do Rx por enlace** no relatório executivo.

### Adicionado
- **Módulo `gpon`** (GPON Health Check):
  - ONUs por PON com estado normalizado (online, offline, LOS, dying-gasp, desativada), serial, nome, Rx/Tx da ONU, Rx na OLT, distância e última queda/causa
  - Regras por PON: PON sem nenhuma ONU online, rajada de LOS (rompimento no feeder/splitter), rajada de dying-gasp (falta de energia na região), % de ONUs fora, sinal ruim generalizado na PON e ONUs isoladas com sinal ruim ou saturação
  - Coleta em duas rodadas: a lista de ONUs revela as PONs e o sinal é consultado por PON (`max_ports`); ou PONs fixas com `gpon.ports`/`--port` (aceita faixas)
  - Huawei MA5600T/MA5800 (`display ont info 0 all`, `display ont info summary`), ZTE C300/C320 e C600/C650 (`show gpon onu state`, `show pon power onu-rx/olt-rx`), Nokia ISAM (`show equipment ont status pon`, `show equipment ont optics`), FiberHome AN5516 RP1000+/AN6000 e Datacom DM4610/DM4615 (parser genérico de tabela)
  - PONs entram no histórico (queda de PON no relatório executivo, categoria PON); `-C status|signal`, `ignore_onus`, `ignore_ports`
- **Plataformas:** `zte` (`zte_c300`, `zte_c600`), `nokia`, `fiberhome` (`fiberhome_an5000`, `fiberhome_an6000`) e as séries `huawei_olt` (driver Netmiko `huawei_smartax`) e `datacom_olt`; driver SSH próprio para FiberHome (enable + `terminal length 0`)
- **Relatório executivo — evolução do Rx por enlace:** o `environment` grava o Rx de cada óptico e o `gpon` a mediana do Rx por PON; o relatório mostra, por enlace, Rx no início e agora, variação, tendência em dB/dia, margem até o limite e **dias até o alarme**, com classificação (no alarme, atenção, degradando, estável) e gráfico dos 5 enlaces mais críticos
- Contrato de módulo: `followup_commands()` (2ª rodada no runner); `--dry-run` avisa quando há 2ª rodada
- 23 testes novos (178 no total)

### Alterado
- OLT Huawei (`huawei_olt`) é atendida só pelo `gpon`; os demais módulos a ignoram (CLI SmartAX)
- Demo do `executive-report` inclui `environment` e `gpon`
- `README.md`, `docs/COMANDOS.md` (seção nova do `gpon`, filtros e seções renumeradas), `docs/ARQUITETURA.md`, exemplos e CI atualizados

### A validar em equipamento real
- FiberHome AN5516/AN6000 e Datacom: comandos e layout das tabelas do `gpon`
- Huawei: `display ont info summary` (MA5800 R018+); em versões antigas, troque o `signal_port`

---

## [0.7.0] — 2026-12-07

Novo módulo **`environment`** (fontes, ventiladores, temperatura, módulos ópticos e erros/CRC de interface) e **tendência de CPU e disco** no relatório executivo.

### Adicionado
- **Módulo `environment`** (Environment Health Check) para Huawei NE/S, Juniper MX/QFX/EX, Cisco IOS/IOS-XE/IOS-XR/NX-OS, Datacom e Extreme EXOS:
  - **Fontes e ventiladores:** falha = crítico, ausente = alerta (`absent_severity`), rotação 0 rpm no IOS-XR = falha
  - **Temperatura por sensor** com os limiares do próprio equipamento (Huawei Minor/Major/Fatal e Upper, NX-OS, IOS-XR, IOS-XE, EXOS); sem limiar informado, 70/85 °C
  - **Módulos ópticos (GBIC/SFP/SFP+/QSFP):** Rx, Tx, temperatura, tensão e corrente comparados aos limiares de alarme e aviso do próprio módulo (ou às indicações `++`/`--`/`LOW ALARM`); Rx perto do alarme baixo (margem < 2 dB); sem luz; pior lane em módulos multi-lane
  - **Taxa de erros e CRC:** os contadores de cada interface física ficam em `state/history.json` e a execução seguinte calcula CRCs novos e erros ÷ pacotes no intervalo; a primeira execução mostra o acumulado (INFO); clear/reboot reinicia a base
  - Interfaces lógicas e agregadas excluídas (`interface_exclude`), `ignore_interfaces`, `ignore_components`, `-C/--check`
  - Fontes, ventiladores e ópticos entram no histórico: falha ou perda de luz vira queda no relatório executivo (categorias Fonte, Ventilador e Óptico)
  - Relatório com visão consolidada de ópticos fora da faixa (posição do Rx na faixa do módulo) e de interfaces com erros/CRC
- **Relatório executivo — tendência de recursos:** o `system` grava métricas (CPU, memória e disco por equipamento) em `state/events.jsonl`; o `executive-report` mostra gráficos diários de CPU e disco (máximo e média da rede, limite crítico), ranking por equipamento com variação e mini-gráfico, e **previsão de dias até 90% de disco**
- Contrato de módulo: `post_run()`, `demo_state()` e `metrics()`; `HistoryStore.module_state()` e `record_metrics()`
- 19 testes novos (155 no total)

### Alterado
- Demo do `executive-report` inclui execuções e métricas do `system`
- `README.md`, `docs/COMANDOS.md` (seção nova do `environment`, seções renumeradas), `docs/ARQUITETURA.md`, exemplos e CI atualizados

### A validar em equipamento real
- Datacom: `show environment`, `show interface transceivers` e `show interface statistics` (parsers genéricos)
- Huawei NE40E: `display interface transceiver verbose` (alternativa: `display optical-module brief`)
- IOS-XR: ópticos exigem comando por porta (`show controllers optics R/S/I/P`)

---

## [0.6.0] — 2026-12-06

Descoberta automática para o `ospf-mpls`, **SR-TE** e **EVPN** no mesmo módulo, **relatório executivo de quedas** e o novo módulo **`system`** (CPU, memória, disco, logs e alarmes).

### Adicionado
- **`ospf-mpls-discover`:** coleta e grava no inventário, como esperados, vizinhos OSPF/OSPFv3/IS-IS, peers LDP, LSPs RSVP-TE, prefix-SIDs, policies SR-TE, serviços VPLS/VPWS e instâncias/peers EVPN. Mesmas regras do `bgp-discover`: preserva comentários e campos manuais, respeita `pin_status`, marca `disabled` o que está fora do ar há mais de `--days` (30), grava de forma atômica com backup; opções `--dry-run`, `--all`, `-F`, `--demo`
- **SR-TE** (feature `srte`): policies down, policy em candidate path de menor preferência (caminho principal indisponível), flap e `srte.expected_policies`, em Huawei (`display sr-te policy`), Junos (`show spring-traffic-engineering lsp`), IOS-XE e IOS-XR
- **EVPN** (feature `evpn`): sessões BGP L2VPN-EVPN (Huawei, IOS-XE, IOS-XR) e instâncias EVPN do Junos (down/degradada, interfaces e ESI); `evpn.expected_instances`. Ligada por padrão também nos QFX
- **Log de eventos** `state/events.jsonl` (600): cada queda, retorno, desaparecimento, recuperação, equipamento inacessível e execução vira uma linha JSON
- **`executive-report`:** relatório HTML de quedas por período (`--days`, `--since`, `--until`, `-m`): indicadores com variação sobre o período anterior, gráfico de quedas por dia, por categoria, por tipo, top equipamentos, reincidentes, últimas verificações e eventos filtráveis; `--json`, `--demo`
- **Módulo `system`** (System Health Check) para Huawei NE/S, Juniper MX/QFX/EX, Cisco IOS/IOS-XE/IOS-XR/NX-OS e Datacom:
  - CPU, memória e disco/flash por componente (RE, nó, partição), com limites de alerta/crítico ajustáveis no `settings.yaml` e por equipamento
  - Logs da janela (`--hours`, padrão 24h): eventos crit/alert/emerg, excesso de erros, eventos de hardware (fan, fonte, temperatura, tensão) e reinício do equipamento; severidade pelo formato do fabricante ou por palavras-chave no Junos
  - Alarmes ativos (Critical/Major = crítico, Minor/Warning = alerta) com lista `alarm_ignore`
  - `-C/--check` para verificar só parte dos itens; comandos personalizáveis por plataforma e tipo
- Contrato de módulo: `report_context(settings)` para variáveis extras no template
- 32 testes novos (136 no total)

### Alterado
- **Allowlist de comandos:** além de `show`/`display`, aceita `dir [caminho]` e até dois pipes de filtro (`include`, `match`, `exclude`, `except`, `last N`, `no-more`/`nomore`, `display xml/json`). Pipes que gravam ou desviam saída continuam bloqueados
- Itens `expected_*` do `ospf-mpls` aceitam texto ou dicionário; `status: disabled` suprime o alarme de ausência
- Rótulos do histórico usam "IS-IS" e "OSPFv3" (antes "ISIS"/"OSPFV3")
- `README.md`, `docs/COMANDOS.md` (três seções novas, renumeradas), `docs/ARQUITETURA.md`, exemplos de settings/inventário e CI atualizados

### A validar em equipamento real
- Datacom: comandos e formatos do `system` (`show system cpu`, `show system memory`, `show log`)
- SR-TE no Junos e EVPN no Huawei: formatos de amostra baseados na documentação

---

## [0.5.0] — 2026-12-06

Módulo `ospf-mpls` ampliado para **IGP & MPLS Health Check**. Agora cobre IS-IS, OSPFv3, adjacências LDP, RSVP-TE, SR-MPLS, VPLS e VPWS. Huawei NE/linha S e Juniper MX/QFX/EX passam a ser tratados como séries.

### Adicionado
- **IS-IS:** adjacências (estado, nível, interface, tempo desde a mudança) em Huawei, Junos, IOS/XE (`show clns neighbors detail`), IOS-XR, NX-OS e EXOS; dicas de causa para Init/Initializing
- **OSPFv3:** vizinhos em todos os fabricantes (XML Junos, tabela Huawei, blocos Cisco/EXOS)
- **Adjacências LDP por interface:** `display mpls ldp adjacency` (Huawei), `show ldp neighbor` (Junos) e fontes de descoberta (Cisco/Datacom). Novo alerta "adjacência IGP num enlace sem adjacência LDP", com normalização de nomes de interface entre comandos
- **RSVP-TE:** LSPs/túneis de cabeceira down e LSP no caminho de proteção (hot-standby/secundário)
- **SR-MPLS:** prefix-SIDs na tabela de rótulos (Huawei, Junos `inet.3`, IOS-XR, IOS-XE via SRGB); `sr.expected_prefixes`, `sr.min_prefixes`, `sr.required`
- **VPLS e VPWS:** serviços e PWs down, quedas recentes (uptime) e PWs instáveis (transições para Up no Junos), em Huawei (`display vsi verbose`, `display mpls l2vc`), Junos (`vpls`/`l2circuit`), IOS/XE (`l2vpn vfi`, `l2transport vc detail`), IOS-XR (`bridge-domain`, `xconnect`), EXOS (`show l2vpn`) e Datacom (a validar)
- **Histórico entre execuções** (`core/history.py`, `state/history.json`), também no `bgp`: detecta o que caiu e voltou, o que desapareceu e novas quedas entre duas verificações manuais; opção `--no-history`
- **Séries de equipamento:** `huawei_ne`, `huawei_s`, `juniper_mx`, `juniper_qfx`, `juniper_ex` (ou `series:`), com features padrão por série e filtro `-p` por série
- **Features configuráveis** por equipamento (`features:`), por plataforma/série (`settings.yaml`) e por execução (`-F/--feature`)
- **Proteção contra falso OK:** ALERTA "saída não reconhecida" quando há dados que o parser não reconhece
- Erros de comando no XML do Junos (`xnm:error`, ex.: protocolo não configurado) tratados como INFO
- Demo com 8 equipamentos (Huawei NE e S, Juniper MX e QFX, Cisco XE e XR, Datacom, Extreme); 26 testes novos (104 no total)

### Alterado
- Título do módulo: "IGP & MPLS Health Check" (o comando continua `ospf-mpls`)
- Mensagens de adjacência indicam o protocolo ("Adjacência OSPF em ExStart", "Adjacência IS-IS em Init")
- Relatório: seções por feature, cards de TE/SR/PW e coluna de adjacência LDP por enlace
- `README.md`, `docs/COMANDOS.md` (matriz de features e comandos), `docs/ARQUITETURA.md` e exemplos atualizados

### Limitações conhecidas
- **Datacom:** comandos `show` de VPLS/VPWS sem documentação pública (a validar); OSPFv3, IS-IS e RSVP-TE desligados por padrão
- **Extreme:** formato de RSVP-TE e IS-IS a validar; adjacência LDP por interface não disponível
- O uptime de PW no Huawei e no Junos é calculado a partir de datas, então depende de NTP nos equipamentos
- SR-TE (policies), OSPFv3 e IS-IS no sincronismo por router-id e EVPN ainda não são verificados

---

## [0.4.0] — 2026-12-06

Novo módulo **OSPF & MPLS Health Check** e suporte a **Datacom DmOS** e **Extreme EXOS**.

### Adicionado
- **Módulo `ospf-mpls`** (`noc-toolkit ospf-mpls`):
  - Adjacências OSPF: estado, uptime (possível flap), interface, área e papel (DR/BDR/DROther)
  - Sessões LDP: estado, uptime e interfaces de descoberta
  - **Sincronismo OSPF↔LDP:** alerta quando um vizinho OSPF Full não tem sessão LDP com o mesmo router-id (risco de blackhole de label)
  - Dicas de causa para adjacências travadas (ExStart/Exchange → MTU, Init → hello em um sentido etc.)
  - Regras opcionais por equipamento: `ospf.expected_neighbors`, `ospf.min_neighbors`, `ospf.ignore_neighbors`, `ldp.expected_peers`, `ldp.required`, `ldp.sync_exclude`
  - Relatório HTML próprio (tabelas OSPF e LDP por equipamento, coluna de sincronismo) e modo `--demo` com os 5 fabricantes
- **Plataformas novas:** `datacom` (DmOS) e `extreme_exos` (EXOS / Switch Engine)
  - Driver SSH próprio para Datacom DmOS (`core/drivers.py`), sem driver nativo no Netmiko
  - Pipe `| nomore` liberado na allowlist de comandos somente leitura
- Parser de duração aceita `dd:hh:mm:ss` e `0d:14h:51m:53s` (Extreme) e `DDDD:HH:MM` (SsnAge do LDP Huawei)
- Módulos declaram as plataformas suportadas; equipamentos de outras plataformas são ignorados com aviso
- Cada módulo define a própria linha de resumo no terminal
- CI executa também o demo do `ospf-mpls`
- `CHANGELOG.md`

### Alterado
- `README.md`, `docs/COMANDOS.md` e `docs/ARQUITETURA.md` cobrem o novo módulo e as novas plataformas
- Exemplos de `settings.yaml` e `devices.yaml` com seções `ospf`/`ldp`, Datacom e Extreme

### Limitações conhecidas
- **Datacom DmOS:** não há exemplos públicos de saída; o parser aceita tabela ou blocos, mas deve ser validado com `--include-raw` no primeiro uso
- Os parsers foram validados com saídas de exemplo, não com equipamentos em produção
- OSPFv3, IS-IS, RSVP-TE e Segment Routing ainda não são verificados

---

## [0.3.0] — 2026-12-06

Primeira versão publicada no GitHub.

### Adicionado
- Opções globais `-v`, `--inventory` e `--settings` aceitas **antes ou depois** do comando, em todos os comandos
- `scripts/check_docs.py`: confere se `docs/COMANDOS.md` cobre todos os comandos, opções, valores e argumentos da CLI
- Teste automatizado (`tests/test_docs.py`) que falha se a CLI ganhar algo sem documentação
- CI no GitHub Actions: `pytest`, `check_docs` e demos em Python 3.10, 3.12 e 3.13
- `docs/COMANDOS.md`: referência completa de comandos, opções, variações, códigos de saída e receitas

### Corrigido
- Argumento `profile` do `keyring-set` não documentado (detectado pelo `check_docs`)
- Comando encadeado com `head`/`less` (BrokenPipe) agora sai limpo

---

## [0.2.0] — 2026-12-06

### Adicionado
- **Comando `bgp-discover`:** coleta peers IPv4, IPv6, VPNv4 e VPNv6 (inclusive de VPN-instance/VRF) e grava em `bgp.expected_peers` do `devices.yaml`
  - `status: disabled` para peers sem conexão há mais de 30 dias (`--days` / `discover_disable_after_days`)
  - Preserva comentários e campos manuais, backup automático, gravação atômica, `pin_status` para exceções
  - Exige filtro ou `--all`; `--dry-run` e `--demo`
- Coleta de **VPNv6** no Huawei (`display bgp vpnv6 all peer`)
- Health check BGP respeita `status: disabled` (exibido como DESABILITADO, sem alarme)
- Alerta quando o AS remoto difere de `remote_as` do inventário
- Peers esperados identificados por endereço + VRF; `afi` aceita lista

---

## [0.1.0] — 2026-12-06

Versão inicial.

### Adicionado
- **Núcleo:** inventário YAML com grupos e filtros, configurações com padrões, execução paralela, relatório HTML (Jinja2) e exportação JSON
- **Segurança:**
  - Allowlist de comandos (`show`/`display` apenas)
  - Senhas nunca em YAML (variável de ambiente, `.env` com aviso de permissão, keyring ou prompt)
  - Verificação de host key SSH ligada por padrão
  - Logs com senhas mascaradas e `defusedxml` para XML do Junos
  - Relatórios com autoescape e CSP, gravados com permissão 640
- **Módulo `bgp`** (BGP Health Check) para Huawei VRP, Juniper Junos e Cisco IOS/IOS-XE/IOS-XR/NX-OS:
  - Sessões fora de Established, maximum-prefix, flaps, prefixos recebidos (0, mínimo, máximo), OutQ, peers esperados
- Comandos `check-config`, `keyring-set` e `list-modules`; modo `--demo`
- Códigos de saída para automação: 0 OK · 1 alerta · 2 crítico · 3 erro

[Não publicado]: https://github.com/ljbernardi/noc-toolkit/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/ljbernardi/noc-toolkit/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/ljbernardi/noc-toolkit/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/ljbernardi/noc-toolkit/releases/tag/v0.3.0
[0.2.0]: https://github.com/ljbernardi/noc-toolkit/releases/tag/v0.3.0
[0.1.0]: https://github.com/ljbernardi/noc-toolkit/releases/tag/v0.3.0
