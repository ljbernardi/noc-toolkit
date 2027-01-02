---
name: NOC Automation Toolkit
description: Sala de controle. Matriz da rede em cinza neutro, cor só no que está anormal.
colors:
  bg: "#d3d5d2"
  card: "#f3f4f2"
  fg: "#15181a"
  muted: "#43484b"
  line: "#a7aba8"
  field: "#43484b"
  head: "#e3e5e2"
  accent: "#14509e"
  on-accent: "#ffffff"
  ok: "#0f5c31"
  ok-bg: "#d5e3d8"
  warn: "#6b3f00"
  warn-bg: "#ffe3a3"
  crit: "#a50f18"
  crit-bg: "#f3d0cd"
  info: "#15181a"
  info-bg: "#e3e5e2"
  code: "#15181a"
  ctl: "#ffffff"
  crit-fill: "#c1121c"
  on-crit: "#ffffff"
  warn-fill: "#ffb700"
  on-warn: "#15181a"
  bar: "#15181a"
  on-bar: "#f3f4f2"
  bar-muted: "#c3c7c4"
  bg-dark: "#17191a"
  card-dark: "#232627"
  fg-dark: "#eef0ee"
  muted-dark: "#b4b9b7"
  line-dark: "#4d5254"
  field-dark: "#b4b9b7"
  head-dark: "#2c3031"
  accent-dark: "#8ab8ff"
  on-accent-dark: "#0c0d0e"
  ok-dark: "#7fd6a0"
  ok-bg-dark: "#1e3a2a"
  warn-dark: "#ffc53d"
  warn-bg-dark: "#3f3110"
  crit-dark: "#ff9d98"
  crit-bg-dark: "#4a1d20"
  crit-fill-dark: "#d3202a"
  info-dark: "#eef0ee"
  info-bg-dark: "#2c3031"
  code-dark: "#0c0d0e"
  bar-dark: "#0c0d0e"
  ctl-dark: "#17191a"
typography:
  screen-title:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "36px"
    fontWeight: 600
    lineHeight: 1.1
  headline:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "32px"
    fontWeight: 600
    lineHeight: 1.1
  kpi:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "32px"
    fontWeight: 600
    lineHeight: 1.1
  title:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.2
  body:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.4
  table-header:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "14px"
    fontWeight: 600
    lineHeight: 1.4
  label:
    fontFamily: '"Open Runde", ui-rounded, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.4
  mono:
    fontFamily: '"IBM Plex Mono", Consolas, ui-monospace, monospace'
    fontSize: "13px"
rounded:
  small: "8px"
  field: "12px"
  card: "18px"
  pill: "99px"
spacing:
  grid-gap: "16px"
  card-y: "16px"
  card-x: "18px"
  main: "24px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.pill}"
  button-secondary:
    textColor: "{colors.fg}"
    rounded: "{rounded.pill}"
  card:
    backgroundColor: "{colors.card}"
    textColor: "{colors.fg}"
    rounded: "{rounded.card}"
    padding: "16px 18px"
  input:
    backgroundColor: "{colors.ctl}"
    textColor: "{colors.fg}"
    rounded: "{rounded.field}"
    padding: "5px 10px"
  nav-link-active:
    rounded: "{rounded.pill}"
    backgroundColor: "{colors.bg}"
    textColor: "{colors.fg}"
  cell-critical:
    rounded: "{rounded.small}"
    backgroundColor: "{colors.crit-fill}"
    textColor: "{colors.on-crit}"
  cell-warning:
    rounded: "{rounded.small}"
    backgroundColor: "{colors.warn-fill}"
    textColor: "{colors.on-warn}"
  cell-unread:
    rounded: "{rounded.small}"
    backgroundColor: "{colors.fg}"
    textColor: "{colors.bg}"
---

# Design System: NOC Automation Toolkit

## Overview

Registro do visual que existe no código. O contexto de produto está no [PRODUCT.md](PRODUCT.md).

A referência é a tela de sala de controle: fundo cinza neutro, texto quase preto e nenhuma cor enquanto a rede está
normal. Vermelho e amarelo aparecem em bloco cheio, no lugar exato do problema. A tela inicial é uma matriz de
equipamento por protocolo, e o tratamento acontece ao lado dela. As formas são arredondadas, com botões em pílula e uma fonte
de terminações redondas, tendo o site da Apple como referência de estilo.

São três superfícies, com a mesma linguagem e folhas de estilo separadas:

| Superfície | Onde está o CSS | Nomes das variáveis |
|---|---|---|
| Painel com login (Flask) | `noc_toolkit/web/templates/base.html` | `--card` `--fg` `--line` `--warn` `--crit` |
| Relatórios HTML | `noc_toolkit/templates/base.html` | `--panel` `--text` `--border` `--warning` `--critical` |
| Painel PHP (só consulta) | `web/panel_style.php` | as dos relatórios |

Os valores são iguais nas três. Os tokens do cabeçalho deste arquivo usam os nomes do painel com login, no tema Padrão. O
sufixo `-dark` marca o valor da mesma variável no modo escuro; a que não tem `-dark` vale nos dois.

Relatórios já gerados guardam o CSS da época em que foram feitos. O visual novo vale a partir da próxima coleta.

## Colors

### Severidade

| Estado | Rótulo | Fundo cheio (claro / escuro) | Texto no fundo cheio | Texto colorido (claro / escuro) |
|---|---|---|---|---|
| critical | CRÍTICO | `#c1121c` / `#d3202a` | `#ffffff` | `#a50f18` / `#ff9d98` |
| warning | ALERTA | `#ffb700` | `#15181a` | `#6b3f00` / `#ffc53d` |
| sem leitura | sem leitura | `#15181a` / `#eef0ee` | `#d3d5d2` / `#17191a` | |
| ok, info | OK, INFO | sem fundo, só contorno `line` | | `#15181a` / `#eef0ee` |

Nos relatórios e no PHP, `--crit-fill` se chama `--critical-fill` e `--warn-fill`, `--warning-fill`.

### Neutros

- **Fundo** (`bg`), **quadro** (`card`) e **cabeçalho ou faixa** (`head`): três tons do mesmo cinza. A diferença entre eles
  separa as áreas, sem borda no quadro.
- **Texto** (`fg`) e **secundário** (`muted`).
- **Linha** (`line`): divisória de tabela. **Borda de campo** (`field`): 1 px, acima de 3:1 no claro e no escuro.
- **Barra do topo** (`bar`, `on-bar`, `bar-muted`): escura nos dois modos.

### Ação

`accent` só aparece em botão primário, foco, caixa marcada e seleção. Link usa a cor do texto, com sublinhado. A cor da
empresa substitui o `accent`.

### Temas

Definidos uma vez em `COLOR_THEMES` (`noc_toolkit/core/settings.py`). `theme_css()` traduz cada um para as variáveis do
painel e dos relatórios. As cores de severidade são as mesmas em todos. `field` repete o `muted` e `info` repete o `text`.

| Tema | Modo | bg | surface | text | muted | line | head | accent | bar |
|---|---|---|---|---|---|---|---|---|---|
| Rosa | claro | `#ddcfd6` | `#f8f1f4` | `#24141c` | `#543f49` | `#bda3af` | `#ebdfe5` | `#a01049` | `#3d0f24` |
| Rosa | escuro | `#1b1318` | `#2a1f25` | `#f3e6ec` | `#c4a9b6` | `#5c4450` | `#352730` | `#f79ac9` | `#10090d` |
| Roxo | claro | `#d6d0dd` | `#f5f2f8` | `#1d1525` | `#4a4055` | `#aea3ba` | `#e5dfeb` | `#660099` | `#2b0f3f` |
| Roxo | escuro | `#17131c` | `#251f2c` | `#ece6f3` | `#b9acc6` | `#51465d` | `#302838` | `#d0a2ff` | `#0e0a12` |
| Azul | claro | `#cdd5de` | `#f1f4f8` | `#101b2b` | `#3b4a5d` | `#9fadbd` | `#dee5ed` | `#004a94` | `#0b2242` |
| Azul | escuro | `#11171f` | `#1c2530` | `#e3eaf3` | `#a5b4c6` | `#435164` | `#26313e` | `#7db4f7` | `#090d13` |

Quem decide a cor, na ordem:

1. Tema escolhido pelo usuário em Minha conta. Vale no painel e nos relatórios abertos por ele.
2. Tema da empresa (`general.color_theme`).
3. Cor da empresa (`general.brand_color`), só com o tema Padrão. Troca apenas o `accent`; no escuro, o tom é clareado 45%
   em direção ao branco.

O modo TV não segue o tema do usuário logado quando `general.tv_color_theme` está definido. O painel PHP tem só o Padrão.

### Claro, escuro e automático

`data-theme` no `<html>` fixa `light` ou `dark`. Em automático, vale o `prefers-color-scheme` do sistema. No painel com
login a escolha fica no usuário. Nos relatórios e no PHP fica no navegador (`noc-theme`). A impressão é sempre clara.

### Named Rules

**The Quiet Rule.** Rede normal não tem cor. Se uma tela sem problema mostra vermelho, amarelo ou verde, algo está errado. A
exceção é o vermelho em ação destrutiva.

**The Token Rule.** Cor nova entra como variável, com valor claro e escuro. Um hexadecimal solto num componente não
acompanha os temas.

## Typography

**Texto:** Open Runde, pesos 400 e 600. É uma versão arredondada da Inter, de desenho próximo ao da SF Pro Rounded, que não
pode ser embutida por licença.
**Mono:** IBM Plex Mono 400, para IP, comando, chave, caminho e objeto do problema.

Os arquivos `.woff2` ficam em `noc_toolkit/fonts/`, com as licenças OFL. O painel os serve em `/static/fontes/`, o PHP em
`?font=` e o relatório os leva embutidos no fim do arquivo, para abrir direto do disco sem atrasar a leitura do status pelas
listas. Nada vem de fora: a CSP só aceita a própria origem.

- **Título da tela Rede** (600, 36 px): uma frase com o estado da rede. No modo TV, 46 px.
- **Headline** (600, 32 px): `h1`; 28 px até 900 px de largura. **KPI:** mesmo tamanho.
- **Title** (600, 20 px): `h2`.
- **Body** (400, 15 px, entrelinha 1,4).
- **Table header** (600, 14 px): sem caixa alta, com linha de 1 px embaixo.
- **Label** (13 px) e mono (13 px). O menor texto é 12 px.

Números usam `tabular-nums`. Caixa alta só na palavra da severidade.

## Layout

Barra no topo, conteúdo, rodapé. O painel limita o conteúdo a 1320 px; a tela Rede usa a largura toda (`body.wide`). Os
relatórios e o PHP vão até 1500 px.

| Largura | O que muda no painel com login |
|---|---|
| até 1100 px | menu recolhido em "Menu"; painel lateral abaixo da matriz |
| até 900 px | `main` com 16 px, títulos menores |
| até 640 px | cada linha da matriz vira uma faixa: nome e site em cima, células rotuladas embaixo |
| até 520 px | KPIs em 2 colunas, campos empilhados |
| 1800, 2400 e 3200 px ou mais | zoom progressivo |

O **modo TV** (`body.tv`) é escuro por padrão, ocupa a largura toda, mostra a matriz, o relógio e a última execução de cada
módulo, e recarrega sozinho (120 s por padrão).

**The No Sideways Rule.** A página nunca rola para o lado. O CI confere em 360 px e em 4K (`scripts/check_layout.py`).

## Elevation & Shapes

| Variável | Raio | Onde |
|---|---|---|
| `--r-s` | 8 px | célula da matriz, logotipo |
| `--r` | 12 px | campos, opções de menu, blocos dentro de um quadro |
| `--r-l` | 18 px | quadros, tabelas, avisos, menus e janelas |
| `--pill` | 99 px | botões, etiquetas, tags, abas, item ativo do menu |

Um bloco dentro de outro usa o raio menor. Quadro não tem borda nem sombra. Só o que abre por cima do conteúdo (submenu,
listas, janela "Tratar") tem sombra, com borda fina.

## Components

- **Matriz** (`.mx`, macros em `_matrix.html`, dados em `noc_toolkit/web/matrix.py`): cabeçalho de linha com o nome, uma
  célula (`.cell`) por protocolo. `critical` e `warning` em fundo cheio, `err` invertida, `treated` só com o contorno, `old`
  com bolinha, normal só com o texto. A célula aberta leva `aria-current`, e o rótulo lido em voz alta traz equipamento,
  protocolo e estado.
- **Painel lateral** (`#net-side`, `_net_detail.html`): as outras colunas do equipamento, coletar, abrir relatório e um
  bloco por problema. Troca por `fetch` e funciona como link comum sem JavaScript.
- **Botões:** em pílula. Primário (`accent`), secundário (`.sec`, contorno de 1 px na cor do texto), destrutivo (`.danger`), link.
  Formulário que apaga leva `data-confirm`.
- **Etiqueta de severidade** (`.pill`, macro `status_pill`): pílula cheia em crítico e alerta, contorno nas demais.
- **Quadro** (`.card`): fundo `card`, sem borda. KPIs e módulos dividem um só quadro, com linhas de 1 px entre eles.
- **Tabela:** quadro arredondado, divisória `line`, cabeçalho com linha de 1 px na cor `field`. A tabela larga rola dentro do próprio quadro.
- **Campos:** borda de 1 px (`field`), rótulo acima. Listas longas usam `msel` ou `tag_picker`. Filtros ficam em `fbox`.
- **Avisos** (`.flash` no painel, `.banner` nos relatórios): fundo cheio em erro e alerta, neutro nos demais.
- **Chat com IA** (`#aichat`, `web/chat_js.py`): botão redondo de 56 px (`accent`) suspenso no canto inferior direito; quadro de 440 px acima dele, com sombra `lift`, tela
  inteira até 640 px. Anexos são pílulas `head` acima do campo. A pergunta tem fundo `head` e recuo; a resposta é texto direto no quadro. O estado e o modelo ficam sob o título.
- **Menu:** Rede, Relatórios, Coletas, Tratativas, Equipamentos, Configurações e Manual. O item atual é uma pílula com o fundo
  da página. As abas são um controle segmentado.
- **Gráficos:** SVG gerado no servidor, em cinza; crítico em `crit-fill`. "Ver dados" traz a tabela.

## Do's and Don'ts

### Do:

- **Do** escrever a severidade por extenso, ou no nome acessível da célula.
- **Do** usar as variáveis e as macros de `_m.html` e `_matrix.html` antes de criar classe nova.
- **Do** repetir a mudança nas três superfícies quando ela afetar cor, etiqueta ou quadro.
- **Do** conferir claro, escuro e os quatro temas, com 4,5:1 no texto normal (WCAG 2.2 AA).
- **Do** rodar `python scripts/check_layout.py` ao mexer em layout.
- **Do** passar todo texto de interface por `_()`, em pt_BR e en.

### Don't:

- **Don't** carregar fonte, ícone, script ou imagem de fora. A CSP bloqueia.
- **Don't** usar cor para dizer que está tudo bem.
- **Don't** pôr sombra ou borda colorida em quadro.
- **Don't** usar raio fora das quatro variáveis.
- **Don't** separar KPIs em cartões soltos.
- **Don't** fixar texto branco sobre o `accent`: no escuro ele é claro. Use `var(--on-accent)`.
- **Don't** gravar nome, logotipo ou cor de provedor no código. Vêm de `general.*`.

## Lacunas conhecidas

- **Cor da empresa:** o mínimo de 4,5:1 é medido contra o branco do botão, e não contra o cinza do fundo.
- **Relatórios antigos** mantêm o visual anterior.

`tests/test_contrast.py` confere, nos temas e nos modos claro e escuro, o contraste do texto, da severidade, das células
cheias, dos botões, da barra do topo e da borda de campo.
