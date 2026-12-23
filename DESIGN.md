---
name: NOC Automation Toolkit
description: Painel e relatórios de health check de rede, com a severidade em primeiro plano.
colors:
  accent: "#1967d2"
  on-accent: "#ffffff"
  bg: "#f4f6f9"
  card: "#ffffff"
  fg: "#1d2430"
  muted: "#5f6b7a"
  line: "#e1e6ee"
  field: "#7f8a99"
  ok: "#1b7a43"
  ok-bg: "#e6f4ea"
  warn: "#9a5a00"
  warn-bg: "#fef3e0"
  crit: "#c5221f"
  crit-bg: "#fce8e6"
  info: "#1967d2"
  info-bg: "#e8f0fe"
  code: "#0f1720"
  code-text: "#d6e2f0"
  accent-dark: "#6ea8fe"
  on-accent-dark: "#0b0f14"
  bg-dark: "#0f141b"
  card-dark: "#171e27"
  fg-dark: "#e4e9f0"
  muted-dark: "#94a1b2"
  line-dark: "#263140"
  ok-dark: "#57bb6f"
  ok-bg-dark: "#16301f"
  warn-dark: "#f0a945"
  warn-bg-dark: "#33270f"
  crit-dark: "#f2716c"
  crit-bg-dark: "#3a1a1a"
  info-dark: "#7cacf8"
  info-bg-dark: "#18273f"
  code-dark: "#0b0f14"
typography:
  kpi:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "26px"
    fontWeight: 700
    lineHeight: 1.45
  headline:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "20px"
    fontWeight: 700
    lineHeight: 1.45
  title:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "16px"
    fontWeight: 700
    lineHeight: 1.45
  body:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.45
  table-header:
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.45
    letterSpacing: "0.03em"
  mono:
    fontFamily: "ui-monospace, Consolas, monospace"
rounded:
  tag: "4px"
  control: "6px"
  flash: "8px"
  card: "10px"
  pill: "99px"
spacing:
  grid-gap: "12px"
  card-y: "14px"
  card-x: "16px"
  main: "20px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.control}"
    padding: "6px 12px"
  button-secondary:
    textColor: "{colors.accent}"
    rounded: "{rounded.control}"
    padding: "6px 12px"
  button-danger:
    backgroundColor: "{colors.crit}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.control}"
    padding: "6px 12px"
  card:
    backgroundColor: "{colors.card}"
    textColor: "{colors.fg}"
    rounded: "{rounded.card}"
    padding: "14px 16px"
  input:
    backgroundColor: "{colors.bg}"
    textColor: "{colors.fg}"
    rounded: "{rounded.control}"
    padding: "6px 8px"
  nav-link:
    textColor: "{colors.fg}"
    rounded: "{rounded.control}"
    padding: "5px 8px"
  nav-link-active:
    backgroundColor: "{colors.info-bg}"
    textColor: "{colors.info}"
  pill-ok:
    backgroundColor: "{colors.ok-bg}"
    textColor: "{colors.ok}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
  pill-warning:
    backgroundColor: "{colors.warn-bg}"
    textColor: "{colors.warn}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
  pill-critical:
    backgroundColor: "{colors.crit-bg}"
    textColor: "{colors.crit}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
  pill-info:
    backgroundColor: "{colors.info-bg}"
    textColor: "{colors.info}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
  tag:
    backgroundColor: "{colors.info-bg}"
    textColor: "{colors.info}"
    rounded: "{rounded.tag}"
    padding: "0 6px"
  log:
    backgroundColor: "{colors.code}"
    textColor: "{colors.code-text}"
    rounded: "{rounded.flash}"
    padding: "12px"
---

# Design System: NOC Automation Toolkit

## Overview

Registro do visual que existe no código. Não é proposta de redesenho. O contexto de produto está no
[PRODUCT.md](PRODUCT.md).

A interface é uma ferramenta de turno: fundo neutro, quadros brancos com borda fina, texto de 14 px e tabelas densas. A
cor forte fica para a severidade e para as ações. Não há fonte, ícone ou imagem de terceiros.

São três superfícies, com a mesma linguagem e folhas de estilo separadas:

| Superfície | Onde está o CSS | Nomes das variáveis |
|---|---|---|
| Painel com login (Flask) | `noc_toolkit/web/templates/base.html` | `--card` `--fg` `--line` `--warn` `--crit` |
| Relatórios HTML | `noc_toolkit/templates/base.html` | `--panel` `--text` `--border` `--head` `--warning` `--critical` |
| Painel PHP (só consulta) | `web/index.php` | as dos relatórios, mais `--on-accent` e `--series-1` |

Os tokens do cabeçalho deste arquivo são os do painel com login, no tema Padrão. O sufixo `-dark` marca o valor da mesma
variável no modo escuro (`--accent` vale `accent` no claro e `accent-dark` no escuro).

**Key Characteristics:**
- Severidade sempre com cor e palavra (CRÍTICO, ALERTA, INFO, OK).
- Quadros planos com borda de 1 px. Sombra só no que flutua.
- Claro, escuro e automático em todas as superfícies.
- De 360 px a 4K sem rolagem lateral da página.

## Colors

Neutros frios, um azul de ação e quatro cores de severidade, cada uma com um fundo suave próprio.

### Primary

- **Azul de ação** (`accent`): botões, links, item selecionado e barras de gráfico. Muda com o tema ou com a cor da
  empresa.
- **Texto sobre o azul** (`on-accent`): branco no claro, quase preto no escuro.

### Severidade

As quatro são iguais em todos os temas, exceto `info`, que acompanha o tema.

| Severidade | Rótulo | Painel: claro / escuro | Relatórios e PHP: claro / escuro |
|---|---|---|---|
| critical | CRÍTICO | `#c5221f` / `#f2716c` | `#c02626` / `#ff6b6b` |
| warning | ALERTA | `#9a5a00` / `#f0a945` | `#9a5a00` / `#f0a43a` |
| info | INFO | `#1967d2` / `#7cacf8` | `#245fc0` / `#6ea8ff` |
| ok | OK | `#1b7a43` / `#57bb6f` | `#1b7a43` / `#4cc38a` |

Os fundos (`*-bg`) nos relatórios e no PHP: crítico `#fde8e8` / `#3b1818`, alerta `#fff1d9` / `#382811`, info `#e7effc` /
`#16243d`, OK `#e5f5ec` / `#14301f`.

### Neutral

- **Fundo da página** (`bg`) e **quadro** (`card`): a separação entre os dois é o que organiza a tela.
- **Texto** (`fg`) e **texto secundário** (`muted`): rótulos, datas, resumos e cabeçalhos de tabela usam o secundário.
- **Linha** (`line`): borda de quadros e tabelas.
- **Borda de campo** (`field`): campos de texto, seletores e listas. No escuro, repete a `line`.
- **Log** (`code`, `code-text`): saída de coleta, escura nos dois modos.

Nos relatórios e no PHP os neutros têm valores próprios:

| Variável | Claro | Escuro |
|---|---|---|
| `--bg` | `#f4f6f9` | `#0f141b` |
| `--panel` | `#ffffff` | `#171d26` |
| `--text` | `#1b2230` | `#e4e8ee` |
| `--muted` | `#5e6a7b` | `#93a0b1` |
| `--border` | `#dfe4eb` | `#29323f` |
| `--field` | `#7f8a99` | igual à `--border` |
| `--head` (cabeçalho de tabela) | `#f8f9fb` | `#1c2430` |
| `--accent` | `#1d4e89` | `#6ea8ff` |

### Temas

Definidos uma vez em `COLOR_THEMES` (`noc_toolkit/core/settings.py`). `theme_css()` traduz cada um para as variáveis do
painel e dos relatórios. O Padrão usa os valores acima.

| Tema | Modo | bg | surface | text | muted | line | field | head | accent | info | info_bg |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Rosa | claro | `#fbf6f9` | `#ffffff` | `#2a1a22` | `#7a5d6b` | `#f0dbe5` | `#9b7f8d` | `#fdf0f6` | `#c2185b` | `#ad1457` | `#fce4ef` |
| Rosa | escuro | `#160d12` | `#21131b` | `#f3e6ec` | `#b394a3` | `#3d2533` | = line | `#2a1823` | `#f472b6` | `#f9a8d4` | `#3d1a2d` |
| Roxo | claro | `#f8f5fb` | `#ffffff` | `#231a2b` | `#6d6078` | `#e7dcf0` | `#8f839a` | `#f6effb` | `#660099` | `#6a1b9a` | `#f2e7fa` |
| Roxo | escuro | `#120d18` | `#1b1424` | `#ece6f3` | `#a99bb8` | `#33264a` | = line | `#22192f` | `#c084fc` | `#d8b4fe` | `#2e1a45` |
| Azul | claro | `#f3f6fa` | `#ffffff` | `#142033` | `#5a6b82` | `#d8e2ee` | `#7d8ca1` | `#eef3f9` | `#0050a0` | `#004691` | `#e3edf9` |
| Azul | escuro | `#0a1220` | `#111b2c` | `#e3eaf3` | `#8fa1b8` | `#21324d` | = line | `#162238` | `#5ea0ef` | `#8dbdf5` | `#142a48` |

Quem decide a cor, na ordem:

1. Tema escolhido pelo usuário em Minha conta. Vale no painel e nos relatórios abertos por ele.
2. Tema da empresa (`general.color_theme`).
3. Cor da empresa (`general.brand_color`), só com o tema Padrão. Troca apenas o `accent`; no escuro, o tom é clareado 45%
   em direção ao branco.

O modo TV não segue o tema do usuário logado quando `general.tv_color_theme` está definido. Os temas não chegam ao painel
PHP, que tem só o Padrão.

### Claro, escuro e automático

`data-theme` no `<html>` fixa `light` ou `dark`. Em automático, vale o `prefers-color-scheme` do sistema. No painel com
login a escolha fica no usuário. Nos relatórios e no PHP fica no navegador (`noc-theme`). A impressão é sempre clara.

### Gráficos

Nos relatórios, as séries têm cores próprias, fora do tema (claro / escuro): 1 `#257de0` / `#338ced`, 2 `#f47230` /
`#e76624`, 3 `#00b894` / `#00a888`, 4 `#f2a600` / `#d28e05`, 5 `#ee7fac` / `#e24d8b`. O painel com login usa o `accent` e,
para problemas críticos, o `crit`.

### Named Rules

**The Severity Rule.** Vermelho, laranja e verde são estado da rede, não decoração. A exceção é o vermelho em ação
destrutiva (`button.danger`) e na etiqueta do perfil "Acesso total".

**The Token Rule.** Cor nova entra como variável, com valor claro e escuro. Um hexadecimal solto num componente não
acompanha os temas.

## Typography

**Fonte de texto:** a do sistema (`system-ui`, com Segoe UI e Roboto de reserva). Os relatórios incluem também Ubuntu.
**Fonte mono:** `ui-monospace`, Consolas.

Não há fonte carregada: a CSP bloqueia e o relatório precisa abrir direto do disco.

### Hierarchy

- **KPI** (700, 26 px): número dos cartões. No modo TV, 40 px.
- **Headline** (700, 20 px): `h1` da página, 18 px até 900 px de largura. Nos relatórios, 22 px.
- **Title** (700, 16 px): `h2` de seção.
- **Body** (400, 14 px, entrelinha 1,45): texto e tabelas.
- **Label** (400, 12 px): rótulo de campo, legenda de KPI, nota (`.small`), em `muted`.
- **Table header** (600, 12 px, caixa alta, espaçamento 0,03em): `th`.
- **Mono**: IP, comando, chave SSH, caminho de arquivo. Herda o tamanho no painel e usa 12,5 px nos relatórios.

O nome da empresa no topo usa caixa alta com 0,06em (11 px no painel, 12 px nos relatórios). Números de tabela nos
relatórios usam `tabular-nums` e alinham à direita (`.n`).

## Layout

Cabeçalho no topo, conteúdo centralizado, rodapé. O painel limita o conteúdo a 1280 px com 20 px de margem interna; os
relatórios e o PHP, a 1500 px com 22 px por 28 px.

- **Grades:** `auto-fill` com mínimo de 200 px para KPIs (`.grid.kpis`) e 240 px para módulos (`.mods`), espaço de 12 px.
- **Formulários:** `.row`, colunas flexíveis com mínimo de 160 px e espaço de 10 px.
- **Tabelas:** dentro de `.tbl` no painel ou `.panel` nos relatórios. A tabela larga rola dentro do quadro.
- **Seções:** `h2` com 22 px acima e 10 px abaixo; quadros separados por 14 px.

| Largura | O que muda no painel com login |
|---|---|
| até 900 px | menu vira ☰, submenus abertos em lista, `main` com 12 px |
| até 520 px | KPIs em 2 colunas, módulos em 1, campos empilhados |
| até 360 px | tudo em 1 coluna |
| 1800 px ou mais | zoom 1,1 e conteúdo até 1440 px |
| 2400 px ou mais | zoom 1,35 e conteúdo até 1600 px |
| 3200 px ou mais | zoom 1,75 e conteúdo até 1700 px |

Os relatórios têm o corte de 900 px e os mesmos três níveis de zoom.

O **modo TV** (`body.tv`) é escuro por padrão, ocupa a largura toda, sobe o texto para 17 px, esconde o rodapé e o menu,
mostra o relógio e recarrega sozinho (120 s por padrão).

**The No Sideways Rule.** A página nunca rola para o lado. O CI confere em 360 px e em 4K (`scripts/check_layout.py`).

## Elevation & Depth

Superfície plana. A profundidade vem do contraste entre `bg` e `card` e da borda de 1 px. Só o que abre por cima do
conteúdo tem sombra.

**Shadow Vocabulary**
- **Submenu e lista de tags** (`0 6px 18px rgba(0,0,0,.18)`)
- **Seletor múltiplo** (`0 8px 24px rgba(0,0,0,.18)`)
- **Dica de gráfico** (`0 4px 14px rgba(0,0,0,.12)`), relatórios e PHP
- **Janela "Tratar"** (`0 10px 30px rgba(0,0,0,.35)`), nos relatórios abertos pelo painel
- **Aviso de ação** (`0 8px 24px rgba(0,0,0,.3)`), idem

O movimento é mínimo: a seta dos blocos de equipamento gira em 0,15 s e o aviso de ação some em 0,3 s.

## Shapes

Cantos pequenos, por tamanho do elemento: 4 px em tags e filtros, 6 px em botões, campos e links do menu, 8 px em avisos,
logs e listas suspensas, 10 px em quadros e tabelas, pílula completa em severidade e botões de tema.

A **faixa de severidade** é uma borda esquerda de 4 px na cor do estado, usada nos cartões de módulo e no aviso de ação. A
borda tracejada, nos relatórios, marca dado não interpretado ou aproximado.

## Components

### Buttons

Compactos e sem sombra (6 px de raio, 6 px por 12 px).
- **Primário** (`button`, `.btn`): fundo `accent`, texto `on-accent`.
- **Secundário** (`.sec`): transparente, borda e texto `accent`.
- **Destrutivo** (`button.danger`): fundo `crit`. Formulário que apaga leva `data-confirm`.
- **Link** (`button.link`): só o texto, em `accent`.
- **Chip** (`.chipbtn`): pílula com borda `line`; no hover, a borda vira `accent`.

Os botões cheios não têm estilo próprio de hover nem de desabilitado. O foco é o contorno padrão do navegador.

### Pills e tags

- **Severidade** (`.pill` com `critical`, `warning`, `ok` ou `info`): texto e borda na cor forte, fundo suave, 12 px,
  peso 600. Nos relatórios, 11,5 px e peso 700. Use a macro `status_pill`.
- **Neutra** (`.pill.neutral`): transparente, em `muted`. No painel, o relatório sem severidade aparece assim, com o
  rótulo RELATÓRIO.
- **Tag de equipamento** (`.tag`): canto de 4 px, cores `info`.
- **Filtro da execução** (`.fchip`): como a tag, só com borda.

### Cards

- **Quadro** (`.card`): borda `line`, raio de 10 px, 14 px por 16 px.
- **KPI** (`.card.kpi`): número (`.v`) e legenda (`.l`). O número só ganha cor quando há crítico ou alerta.
- **Módulo** (`.mod`): faixa de severidade, título com pílula, data e resumo. O cartão inteiro é o link. Sem execução nas
  últimas 24 h (`.stale`), a data fica em `warn`.

### Tables

Linha de 7 px por 9 px (10 px nos relatórios), divisória `line`, alinhada ao topo. Nos relatórios o cabeçalho é fixo com
fundo `--head`, e as linhas `sev-critical` e `sev-warning` levam 55% do fundo da severidade.

### Inputs

Borda `field`, fundo `bg`, raio de 6 px, rótulo de 12 px acima do campo. Listas longas usam o seletor múltiplo (`msel`) ou o
de tags (`tag_picker`), com busca acima de 8 opções. Filtros ficam recolhidos em `fbox` e abrem quando há filtro ativo.

### Navigation

- **Menu do topo:** Início, Equipamentos, Configurações e Manual. O item atual fica em `info` sobre `info-bg`.
- **Abas** (`.viewtabs`, `.tabs`): a ativa se junta ao quadro, com fundo `card` e peso 600.
- **Paginação** (macro `pager`): 20, 50 ou todos por página.
- **Ajuda** (`.helpq`): "?" redondo que abre o manual no ponto da tela.

### Avisos

- **Painel** (`.flash` com `ok`, `warning`, `error` ou `info`): fundo suave, raio de 8 px. Quando traz instrução longa, é um
  `<details>` com o comando pronto para copiar.
- **Relatórios** (`.banner`): igual, com borda na cor do estado e peso 600.

### Componentes próprios

- **Bloco de equipamento** (`details.device`, relatórios): linha recolhível com nome, severidade e resumo.
- **Janela "Tratar"** (`.mk-pop`): 320 px, com Resolvido, Ignorar ou Alterar criticidade, comentário e histórico. O
  resultado aparece no aviso de ação (`.mk-toast`), no canto inferior direito.
- **Cartões de tema** (macro `theme_cards`): amostra clara e escura lado a lado, com prévia ao vivo no painel.
- **Log** (`pre.log`): fundo escuro, 12,5 px, até 70% da altura da tela.
- **Gráficos:** SVG gerado no servidor, com "Ver dados" em tabela logo abaixo nos gráficos de barras.

## Do's and Don'ts

### Do:

- **Do** escrever a severidade por extenso junto da cor.
- **Do** usar as variáveis e as macros de `_m.html` antes de criar classe nova.
- **Do** repetir a mudança nas três superfícies quando ela afetar cor, pílula ou cartão.
- **Do** conferir claro, escuro e os quatro temas, com 4,5:1 no texto normal (WCAG 2.2 AA).
- **Do** rodar `python scripts/check_layout.py` ao mexer em layout.
- **Do** passar todo texto de interface por `_()`, em pt_BR e en.

### Don't:

- **Don't** carregar fonte, ícone, script ou imagem de fora. A CSP bloqueia.
- **Don't** usar vermelho, laranja ou verde como enfeite.
- **Don't** pôr sombra em quadro que não flutua.
- **Don't** fixar texto branco sobre o `accent`: no escuro ele é claro. Use `var(--on-accent,#fff)`: no painel com
  login, a variável só existe no escuro.
- **Don't** gravar nome, logotipo ou cor de provedor no código. Vêm de `general.*`.

## Lacunas conhecidas

A meta é 4,5:1 para texto normal e 3:1 para borda de campo. Não é uma auditoria completa.

- **Borda de campo no escuro:** repete a `line`, com cerca de 1,3:1 sobre `card`. No claro, `field` passa de 3:1.
- **Cor da empresa:** o mínimo de 4,5:1 é medido contra o branco. No modo claro, um tom no limite fica em 4,16:1 quando
  usado em link direto sobre `bg`.
- **Tons diferentes:** no modo claro, o verde e o laranja são os mesmos no painel e nos relatórios. O vermelho, o `info`,
  os fundos de severidade e todo o modo escuro ainda diferem um pouco.

`tests/test_contrast.py` confere o contraste das severidades, dos links e da borda de campo nos temas, claro e escuro.
