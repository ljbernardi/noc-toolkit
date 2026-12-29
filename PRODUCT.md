# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Principal:** analista de NOC/CGR de provedor, em turno, que abre o painel para ver o que está crítico ou em alerta, tratar cada problema e confirmar a correção com uma coleta.
- **Administrador do toolkit:** cadastra equipamentos, credenciais, jump hosts, agendas e usuários; cuida de backup, firewall e auditoria (perfil "Acesso total").
- **Leitura:** consulta relatórios, totais e tratativas dos módulos liberados pelo grupo. Um grupo também pode liberar a execução de coletas.
- **Gestão:** lê o relatório executivo em HTML ou PDF.

## Product Purpose

Verifica a saúde da rede de um provedor por SSH, somente leitura, e entrega relatórios HTML com o que está crítico, em alerta ou normal. Cobre BGP, IGP/MPLS, sistema, ambiente, GPON, BNG e CGNAT, mais um relatório executivo de quedas e capacidade.

Sucesso: o analista descobre o problema pelo painel e chega ao equipamento e à causa sem entrar em cada caixa.

## Positioning

Um só kit para redes com vários fabricantes (Huawei, Juniper, Cisco, Datacom, Extreme, OLTs e CGNAT dedicado). Compara cada execução com a anterior para achar o que caiu e voltou, sem alterar nada nos equipamentos.

## Operating Context

- **Rotina do turno:** Rede (avisos e matriz da última leitura; tratar e coletar na mesma tela), Relatórios (problemas da última leitura), Tratar, coleta só do equipamento corrigido.
- **Superfícies:** painel web com login (Flask, modo B, o recomendado), painel PHP só de consulta (modo A), relatórios HTML autocontidos, PDF, modo TV para a tela de parede e CLI.
- **Onde roda:** servidor Linux do provedor, em rede interna, atrás do nginx.
- **Telas:** de 360 px a 4K.

## Capabilities and Constraints

- Nos equipamentos, só `show`/`display` e `dir`, por allowlist. O produto não configura a rede.
- O relatório é um único arquivo HTML, sem dependência externa, e precisa abrir direto do disco.
- CSP: no painel Flask, scripts só de `'self'`; nos relatórios servidos por ele, scripts inline autorizados por SHA-256 (o painel PHP ainda aceita scripts inline). Imagens só locais ou `data:`. Sem CDN.
- HTML renderizado no servidor (Jinja2 no Flask e nos relatórios; PHP sem dependências no modo A).
- Todo texto de interface em pt_BR e en, com `_()`/`N_()`. O CI falha com texto sem tradução.
- O CI falha se uma página rolar para o lado ou se um elemento vazar da caixa (`scripts/check_layout.py`, 360 px e 4K).
- Senhas nunca são exibidas nem gravadas em settings, inventário ou log.
- **Termos fixos:** CRÍTICO, ALERTA, INFO, OK; tratativa (Resolvido, Ignorar, Alterar criticidade); coleta; última leitura; agenda.

## Brand Commitments

- Nome: NOC Automation Toolkit (`noc-toolkit`), projeto de bernardi.inf.br. Autor: Lucas José Bernardi (https://carreira.bernardi.inf.br/).
- O código não traz marca de provedor. Nome, setor, logotipo, favicon e cor vêm da configuração (`general.*`).
- Já existem os temas Padrão, Rosa, Roxo e Azul, cada um em claro e escuro, com escolha por usuário.
- Voz: direta e operacional, dizendo o que houve e o que fazer.

## Evidence on Hand

- Dados fictícios de todos os módulos e do executivo com `--demo`.
- Manual em `noc_toolkit/web/MANUAL.md` e `MANUAL.en.md`.
- Não há no repositório depoimento, número de clientes ou métrica de ganho. Não inventar.

## Product Principles

1. O que está crítico aparece primeiro, com equipamento e motivo.
2. A rede nunca é alterada pelo toolkit.
3. O mesmo problema tem o mesmo nome e a mesma severidade no painel, no relatório, no PDF e na CLI.
4. O produto serve a qualquer provedor sem mexer no código.

## Accessibility & Inclusion

- Padrão adotado: WCAG 2.2 nível AA, no painel e nos relatórios. É a meta; a conformidade atual ainda não foi auditada.
- Já existe: rótulos de formulário, `aria-label` e, desde a 1.16.1, contraste mínimo de 4,5:1 entre a cor da empresa e o texto branco dos botões.
