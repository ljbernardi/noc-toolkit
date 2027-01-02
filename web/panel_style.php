<?php
/** Painel de relatórios (web/index.php) — cores e estilo da página. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}
?>
<style>
<?php foreach (FONT_FACES as $f): ?>
@font-face{font-family:'<?= $f[0] ?>';font-weight:<?= $f[1] ?>;font-display:swap;src:url(?font=<?= $f[2] ?>) format('woff2')}
<?php endforeach; ?>
/* Sala de controle: fundo cinza neutro, cor só no que está anormal (DESIGN.md) */
:root{
  --bg:#d3d5d2; --panel:#f3f4f2; --text:#15181a; --muted:#43484b; --border:#a7aba8; --field:#43484b; --head:#e3e5e2;
  --ok:#0f5c31; --ok-bg:#d5e3d8; --info:#15181a; --info-bg:#e3e5e2;
  --warning:#6b3f00; --warning-bg:#ffe3a3; --critical:#a50f18; --critical-bg:#f3d0cd; --accent:#14509e; --on-accent:#ffffff;
  --critical-fill:#c1121c; --on-critical:#ffffff; --warning-fill:#ffb700; --on-warning:#15181a;
  --bar:#15181a; --on-bar:#f3f4f2; --bar-muted:#c3c7c4;
  --r-s:8px; --r:12px; --r-l:18px; --pill:99px;
  --sans:'Open Runde',ui-rounded,-apple-system,'Segoe UI',Roboto,Arial,sans-serif; --mono:'IBM Plex Mono',Consolas,ui-monospace,monospace;
  --series-1:#43484b;
}
<?php /* tema: sem data-theme segue o sistema; data-theme="light"|"dark" fixa (botão no cabeçalho, igual aos relatórios) */
$dark = '--bg:#17191a; --panel:#232627; --text:#eef0ee; --muted:#b4b9b7; --border:#4d5254; --field:#b4b9b7; --head:#2c3031;
    --ok:#7fd6a0; --ok-bg:#1e3a2a; --info:#eef0ee; --info-bg:#2c3031;
    --warning:#ffc53d; --warning-bg:#3f3110; --critical:#ff9d98; --critical-bg:#4a1d20; --critical-fill:#d3202a; --accent:#8ab8ff; --on-accent:#0c0d0e; --bar:#0c0d0e; --series-1:#b4b9b7;'; ?>
:root{color-scheme:light dark}
:root[data-theme=light]{color-scheme:light}
@media (prefers-color-scheme: dark){ :root:not([data-theme=light]){ <?= $dark ?> } }
:root[data-theme=dark]{color-scheme:dark; <?= $dark ?> }
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.4 var(--sans)}
b,strong,th{font-weight:600}
a{color:var(--text);text-decoration:underline;text-decoration-color:var(--muted);text-decoration-thickness:1px;text-underline-offset:3px}
a:hover{text-decoration-thickness:2px;text-decoration-color:currentColor}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
header.top{background:var(--bar);color:var(--on-bar);padding:14px 28px;display:flex;justify-content:space-between;align-items:flex-end;gap:12px 24px;flex-wrap:wrap}
header.top :focus-visible{outline-color:var(--warning-fill)}
header.top .brand{display:flex;align-items:center;gap:14px}
header.top .logo{border-radius:var(--r-s);max-height:46px;max-width:180px;object-fit:contain;display:block;background:#fff;padding:3px 6px}
header.top .org{font-size:14px;color:var(--bar-muted)}
header.top h1{margin:0;font-size:32px;font-weight:600;line-height:1.1;letter-spacing:-.022em}
header.top .meta{color:var(--bar-muted);font-size:13px;text-align:right}header.top a{color:inherit}
main{max-width:1500px;margin:0 auto;padding:24px 28px 40px}
h2{font-size:20px;font-weight:600;line-height:1.2;margin:28px 0 10px}h3{font-size:17px;font-weight:600}
.banner{border-radius:var(--r-l);padding:12px 18px;font-size:15px;font-weight:600;margin-bottom:18px;background:var(--panel)}
.banner.warning{background:var(--warning-fill);color:var(--on-warning)}
.banner.critical{background:var(--critical-fill);color:var(--on-critical)}
.banner.critical a,.banner.warning a{color:inherit;text-decoration-color:currentColor}
.banner.demo,.banner.info{font-weight:400}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:1px;background:var(--panel);border-radius:var(--r-l);overflow:hidden}
.card{background:var(--panel);box-shadow:0 0 0 1px var(--border);padding:14px 16px}
.card .v{font-size:32px;font-weight:600;line-height:1.1;font-variant-numeric:tabular-nums}
.card .l{color:var(--muted);font-size:14px;line-height:1.35;margin-top:4px}
.card.critical .v{color:var(--critical)} .card.warning .v{color:var(--warning)}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.mods{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:1px;background:var(--panel);border-radius:var(--r-l);overflow:hidden}
.mod{background:var(--panel);box-shadow:0 0 0 1px var(--border);padding:14px 16px;display:flex;flex-direction:column;gap:6px}
.desc-card .big{font-size:20px;font-weight:600} .desc-card .big.warning{color:var(--warning)}
.mod .t{font-size:17px;font-weight:600;display:flex;justify-content:space-between;gap:8px;align-items:center}
.mod .when{font-size:14px} .mod .sum{color:var(--muted);font-size:14px;min-height:18px}
.mod.stale .when{color:var(--warning)}
.panel{border-radius:var(--r-l);background:var(--panel);overflow:hidden}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--border);vertical-align:middle}
th{background:var(--head);font-size:14px;border-bottom:1px solid var(--field);position:sticky;top:0;z-index:1}
td.n,th.n{text-align:right;white-space:nowrap}
td.nw{white-space:nowrap}
tr:last-child td{border-bottom:none}
tr.day td{background:var(--head);font-weight:600;font-size:14px;padding:7px 10px}
.pill{display:inline-block;border-radius:var(--pill);padding:2px 9px;font-size:13px;font-weight:600;line-height:1.35;white-space:nowrap;background:var(--bg);color:var(--text)}
.pill.ok,.pill.info,.pill.neutral{background:none;box-shadow:inset 0 0 0 1px var(--border);font-weight:400}
.pill.warning{background:var(--warning-fill);color:var(--on-warning)}
.pill.critical{background:var(--critical-fill);color:var(--on-critical)}
.muted{color:var(--muted)} .mono{font-family:var(--mono);font-size:13px} .small{font-size:13px} .small.mono,.small .mono{font-size:12px}
.toolbar{display:flex;gap:10px 14px;align-items:center;flex-wrap:wrap;margin:12px 0}
.toolbar input[type=search],.toolbar select{font:inherit;min-height:38px;padding:5px 10px;border:1px solid var(--field);border-radius:var(--r);background:var(--panel);color:var(--text)}
.toolbar input[type=search]{min-width:min(280px,100%)}
.toolbar input::placeholder{color:var(--muted);opacity:1}
.toolbar input[type=checkbox]{width:18px;height:18px;vertical-align:-3px;accent-color:var(--accent)}
.toolbar label{user-select:none}
.pill.demo{background:none;box-shadow:inset 0 0 0 1px var(--border);font-weight:400}
.fchip{display:inline-block;border-radius:var(--pill);padding:0 8px;margin-left:2px;font-size:13px;white-space:nowrap;background:var(--bg)}
.seg{display:inline-flex;border:1px solid var(--field);border-radius:var(--pill);overflow:hidden}
.seg button{font:inherit;padding:5px 12px;border:0;border-right:1px solid var(--field);background:var(--panel);color:var(--text);cursor:pointer}
.seg button:last-child{border-right:0} .seg button.on{background:var(--text);color:var(--bg);font-weight:600}
.seg :focus-visible{outline-offset:-3px}
.chart{padding:14px 16px}
.chart svg{width:100%;height:auto;display:block}
.chart .grid{stroke:var(--border);stroke-width:1} .chart .axis{stroke:var(--text);stroke-width:1}
.chart .tick{fill:var(--muted);font-size:12px}
.chart .mark{fill:var(--series-1)} .chart .bar:hover .mark{fill:var(--text)}
.tip{border-radius:var(--r);position:fixed;pointer-events:none;background:var(--text);color:var(--bg);padding:6px 10px;font-size:13px;z-index:10}
details.data{margin-top:8px} details.data summary{cursor:pointer;font-size:14px}
details.data table{max-width:360px;margin-top:6px}
.empty{padding:28px;color:var(--muted)}
footer{color:var(--muted);font-size:13px;max-width:1500px;margin:0 auto;padding:20px 28px}
.theme-btn{background:none;color:inherit;border:0;padding:0;font:inherit;font-size:13px;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
.theme-btn:hover{text-decoration-thickness:2px}
.tv-link{font-size:13px;margin-left:6px}
.linkbtn{background:none;border:0;padding:0;font:inherit;color:inherit;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
dialog#pdfdlg,dialog#execdlg{background:var(--panel);color:var(--text);border:1px solid var(--border);border-radius:var(--r-l);padding:20px 22px;width:min(460px,92vw)}
dialog::backdrop{background:rgba(12,13,14,.6)}
#execdlg select{font:inherit;min-height:38px;padding:4px 8px;margin:4px 0 10px;width:100%;border:1px solid var(--field);border-radius:var(--r);background:var(--panel);color:var(--text)}
#pdfdlg h3,#execdlg h3{margin:0 0 4px;font-size:20px}
#pdfdlg label{display:block;margin-top:12px;font-weight:600;font-size:14px}
#pdfdlg .namebox{display:flex;align-items:center;gap:6px;margin-top:4px}
#pdfdlg input[type=text]{flex:1;min-width:0;min-height:38px;padding:5px 9px;border:1px solid var(--field);border-radius:var(--r);background:var(--panel);color:var(--text);font:inherit}
#pdfdlg .small{font-size:13px;color:var(--muted);margin-top:4px}
#pdfdlg .warn{color:var(--warning);min-height:16px}
#pdfdlg .chk{font-weight:400}
#pdfdlg .btns{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
#pdfdlg .btns button{font:inherit;font-weight:600;min-height:38px;padding:6px 18px;border-radius:var(--pill);border:1px solid var(--text);background:none;color:var(--text);cursor:pointer}
#pdfdlg .btns button.primary{background:var(--accent);border-color:var(--accent);color:var(--on-accent)}
#pdfdlg .btns button:disabled{opacity:.6;cursor:wait}
body.tv{font-size:19px}
body.tv main{max-width:none;padding:22px 34px}
body.tv header.top h1{font-size:40px}
body.tv .card .v{font-size:48px} body.tv .card .l{font-size:17px}
body.tv .mod .t{font-size:22px} body.tv .mod .when,body.tv .mod .sum{font-size:17px}
body.tv h2{font-size:24px}
body.tv th{font-size:15px} body.tv .pill{font-size:15px}
body.tv .clock{font-size:54px;font-weight:600;color:var(--on-bar);font-variant-numeric:tabular-nums;line-height:1}
body.tv footer{display:none}
@media (max-width:900px){header.top{padding:12px 14px}header.top .meta{text-align:left}header.top h1{font-size:26px}main{padding:16px 14px 30px}footer{padding:16px 14px}.panel{border-radius:var(--r-l);overflow-x:auto}}
@media print{ :root{ --bg:#fff !important; --panel:#fff !important; --text:#15181a !important; --muted:#43484b !important; --border:#a7aba8 !important; --head:#eceeeb !important; --ok:#0f5c31 !important; --ok-bg:#d5e3d8 !important; --info:#15181a !important; --info-bg:#e3e5e2 !important; --warning:#6b3f00 !important; --warning-bg:#ffe3a3 !important; --critical:#a50f18 !important; --critical-bg:#f3d0cd !important; --critical-fill:#c1121c !important; --accent:#14509e !important; --on-accent:#fff !important; --bar:#fff !important; --on-bar:#15181a !important; --bar-muted:#43484b !important; color-scheme:light !important; } header.top{border-bottom:3px solid var(--text);padding:0 0 10px} main{padding:14px 0} .toolbar,.theme-btn{display:none !important} body{background:#fff;font-size:13px} }
</style>
