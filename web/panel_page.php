<?php
/** Painel de relatórios (web/index.php) — a página: dados, cartões, gráfico e lista. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

header("Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src 'self'; connect-src 'self'");
header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: no-store');

$now = time();
$rows = list_reports($dir, $config['max_files']);
$real = array_values(array_filter($rows, fn($r) => !$r['demo']));
// modo TV/parede (?tv=1): escuro, fonte maior, só o essencial e recarga automática
$tv = isset($_GET['tv']) && $_GET['tv'] !== '0';
$tvRefresh = max(30, min(3600, (int)($_GET['refresh'] ?? $config['tv_refresh'])));
$tvTheme = ($_GET['theme'] ?? '') === 'light' ? 'light' : 'dark';
$pdfGen = !$tv && pdf_browser($config) !== null;
$execGen = !$tv && exec_toolkit($config, $dir) !== null;
$last = [];
foreach (($tv && $real ? $real : $rows) as $r) {                                   // mais recente por módulo (preferindo não-demo)
    $k = $r['module'];
    if (!isset($last[$k]) || ($last[$k]['demo'] && !$r['demo'])) {
        $last[$k] = $r;
    }
}
$order = array_flip(array_keys(MODULES));
uksort($last, fn($a, $b) => ($order[$a] ?? 99) <=> ($order[$b] ?? 99));
$count24 = count(array_filter($rows, fn($r) => $now - $r['ts'] <= 86400));
$lastCrit = count(array_filter($last, fn($r) => $r['status'] === 'critical'));
$lastWarn = count(array_filter($last, fn($r) => $r['status'] === 'warning'));
$newest = $rows[0]['ts'] ?? null;

// relatórios por dia (14 dias), por status — visão de quando foram gerados
$days = [];
for ($i = 13; $i >= 0; $i--) {
    $d = strtotime("-$i day", strtotime('today', $now));
    $days[date('Y-m-d', $d)] = ['ts' => $d, 'n' => 0, 'critical' => 0, 'warning' => 0, 'ok' => 0, 'info' => 0];
}
foreach ($rows as $r) {
    $k = date('Y-m-d', $r['ts']);
    if (isset($days[$k])) {
        $days[$k]['n']++;
        $days[$k][$r['status']]++;
    }
}
$maxDay = max(1, max(array_column($days, 'n')));
$step = $maxDay <= 4 ? 1 : ($maxDay <= 10 ? 2 : ($maxDay <= 25 ? 5 : ($maxDay <= 50 ? 10 : 25)));
$top = (int)(ceil($maxDay / $step) * $step);
$modulesPresent = array_values(array_unique(array_column($rows, 'module')));
$tagsPresent = [];
foreach ($rows as $r) {
    foreach ($r['filters']['tag'] ?? [] as $t) {
        $tagsPresent[strtolower($t)] = $t;
    }
}
ksort($tagsPresent);

?>
<!DOCTYPE html>
<html lang="<?= h(html_lang()) ?>">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<?php if ($faviconUri !== ''): ?><link rel="icon" href="<?= h($faviconUri) ?>"><?php endif; ?>
<?php if ($tv): ?>
<script>document.documentElement.setAttribute('data-theme', <?= json_encode($tvTheme) ?>);</script>
<?php else: ?>
<script>
/* tema: escolha do navegador (noc-theme) > padrão do painel (config 'theme'); o padrão fica disponível
   para os relatórios abertos por aqui (noc-theme-default, mesma origem) */
(function(){try{var d=document.documentElement,def=<?= json_encode($theme) ?>;
  if(def==='auto')localStorage.removeItem('noc-theme-default');else localStorage.setItem('noc-theme-default',def);
  var t=localStorage.getItem('noc-theme')||def;if(t==='light'||t==='dark')d.setAttribute('data-theme',t)}catch(e){}})();
</script>
<?php endif; ?>
<title><?= h(t('Relatórios')) ?> — <?= h($config['title']) ?></title>
<?php require __DIR__ . '/panel_style.php'; ?>
</head>
<body<?= $tv ? ' class="tv"' : '' ?>>
<header class="top">
  <div class="brand">
    <?php if ($logoUri !== ''): ?><img class="logo" src="<?= h($logoUri) ?>" alt=""><?php endif; ?>
    <div>
      <div class="org"><?= h($config['title']) ?></div>
      <h1><?= h(t('Relatórios')) ?></h1>
    </div>
  </div>
  <div class="meta">
<?php if ($tv): ?>
    <div class="clock" id="clock"><?= h(date('H:i', $now)) ?></div>
    <span id="tv-next" data-refresh="<?= $tvRefresh ?>"><?= h(t('atualiza a cada {n} s', ['n' => $tvRefresh])) ?></span> · <a href="?"><?= h(t('sair do modo TV')) ?></a><br>
<?php else: ?>
    <?php if ($execGen): ?><button type="button" class="theme-btn" id="exec-btn" title="<?= h(t('Gera agora o relatório executivo de quedas a partir do histórico (sem acessar a rede)')) ?>"><?= h(t('Gerar relatório executivo')) ?></button> <?php endif; ?><button type="button" class="theme-btn" id="theme-btn"><?= h(t('Tema automático')) ?></button> <a class="tv-link" href="?tv=1" title="<?= h(t('Painel para tela de parede: escuro, fonte maior, recarrega sozinho')) ?>"><?= h(t('modo TV')) ?></a><br>
<?php endif; ?>
    <?= h(t('Atualizado em {when} · {n} relatório(s)', ['when' => fmt_date($now, 'datetime_s'), 'n' => count($rows)])) ?><br>
    <?= $newest ? h(t('Mais recente: {when} ({ago})', ['when' => fmt_date($newest), 'ago' => ago($newest, $now)])) : h(t('Nenhum relatório ainda')) ?>
  </div>
</header>
<main>
<?php if ($dir === null): ?>
  <div class="banner critical"><?= t('Pasta de relatórios não encontrada: <span class="mono">{dir}</span>. Ajuste <span class="mono">NOC_REPORTS_DIR</span> ou <span class="mono">web/config.php</span>.', ['dir' => h($config['reports_dir'])]) ?></div>
<?php elseif (!empty($GLOBALS['reports_fallback'])): ?>
  <div class="banner info"><?= t('A pasta <span class="mono">{bad}</span> (reports_dir do <span class="mono">web/config.php</span>) não existe; usando <span class="mono">{dir}</span>, a pasta de relatórios da instalação. Corrija ou remova o reports_dir no <span class="mono">web/config.php</span>.', ['bad' => h($GLOBALS['reports_fallback']), 'dir' => h($dir)]) ?></div>
<?php endif; ?>
<?php if ($dir !== null && !$rows): ?>
  <div class="banner info"><?= t('Nenhum relatório em <span class="mono">{dir}</span>. Gere um com, por exemplo, <span class="mono">noc-toolkit bgp</span> ou <span class="mono">noc-toolkit gpon --demo</span>.', ['dir' => h($dir)]) ?></div>
<?php endif; ?>

<div class="cards">
  <div class="card"><div class="v"><?= count($rows) ?></div><div class="l"><?= t('Relatórios disponíveis<br><span class="muted">{n} de demonstração</span>', ['n' => count($rows) - count($real)]) ?></div></div>
  <div class="card"><div class="v"><?= $count24 ?></div><div class="l"><?= h(t('Gerados nas últimas 24h')) ?></div></div>
  <div class="card"><div class="v"><?= count($last) ?></div><div class="l"><?= h(t('Módulos com relatório')) ?></div></div>
  <div class="card <?= $lastCrit ? 'critical' : 'ok' ?>"><div class="v"><?= $lastCrit ?></div><div class="l"><?= t('Módulos em CRÍTICO<br><span class="muted">na última execução</span>') ?></div></div>
  <div class="card <?= $lastWarn ? 'warning' : 'ok' ?>"><div class="v"><?= $lastWarn ?></div><div class="l"><?= t('Módulos em ALERTA<br><span class="muted">na última execução</span>') ?></div></div>
</div>

<?php if ($last): ?>
<h2><?= h(t('Última execução de cada módulo')) ?></h2>
<div class="mods">
<?php foreach ($last as $mod => $r):
    $stale = ($now - $r['ts']) > 86400 && $mod !== 'executivo'; ?>
  <a class="mod <?= h($r['status']) ?><?= $stale ? ' stale' : '' ?>" href="?view=<?= rawurlencode($r['name']) ?>" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">
    <div class="t"><span><?= h(module_label($mod)) ?></span><span class="pill <?= h($r['status']) ?><?= $r['status'] === 'info' ? ' neutral' : '' ?>"><?= h(t(STATUS[$r['status']][0])) ?></span></div>
    <div class="when"><b><?= h(fmt_date($r['ts'])) ?></b> · <?= h(ago($r['ts'], $now)) ?><?= $r['demo'] ? ' · <span class="pill demo">DEMO</span>' : '' ?><?= $stale ? ' · ' . h(t('sem execução nas últimas 24h')) : '' ?></div>
    <div class="sum"><?= h($r['period'] ? t('Período {p}', ['p' => $r['period']]) . ($r['summary'] ? ' · ' . $r['summary'] : '') : $r['summary']) ?><?= filter_chips($r['filters']) ?></div>
  </a>
<?php endforeach; ?>
<?php foreach (DESC_CARDS as $key => [$dmod, $dtitle, $dsev, $dpill]):
    $r = $last[$dmod] ?? null;
    if ($r === null || !isset($r['counts'][$key])) {
        continue;
    }
    $n = $r['counts'][$key];
    $cls = $n ? $dsev : 'ok';
    if ($key === 'bgp_nodesc') {
        $sub = $n ? t('{n} peer(s) sem descrição — IPv4 {v4} · IPv6 {v6} · em {d} equipamento(s).', ['n' => $n,
                'v4' => $r['counts']['bgp_nodesc_v4'] ?? 0, 'v6' => $r['counts']['bgp_nodesc_v6'] ?? 0,
                'd' => $r['counts']['bgp_nodesc_devices'] ?? 0])
            : t('todos os peers verificados têm descrição.');
    } else {
        $sub = $n ? t('{n} interface(s) ativa(s) sem descrição em {d} equipamento(s).', ['n' => $n,
                'd' => $r['counts']['if_nodesc_devices'] ?? 0])
            : t('todas as interfaces ativas verificadas têm descrição.');
    } ?>
  <a class="mod desc-card <?= h($cls) ?>" href="?view=<?= rawurlencode($r['name']) ?>#sem-descricao" target="_blank" rel="noopener" style="color:inherit;text-decoration:none" data-card="<?= h($key) ?>">
    <div class="t"><span><?= h(t($dtitle)) ?></span><span class="pill <?= h($cls) ?>"><?= h($n ? t($dpill) : 'OK') ?></span></div>
    <div class="when"><span class="big <?= h($cls) ?>"><?= $n ?></span> · <?= h(t('{module} de {when}', ['module' => module_label($dmod), 'when' => fmt_date($r['ts'], 'datetime_short')])) ?></div>
    <div class="sum"><?= h($sub) ?><?= filter_chips($r['filters']) ?></div>
  </a>
<?php endforeach; ?>
</div>
<?php endif; ?>

<?php if ($tv): ?>
<h2><?= h(t('Últimos relatórios')) ?></h2>
<div class="panel">
<table>
  <thead><tr><th><?= h(t('Status')) ?></th><th><?= h(t('Gerado em')) ?></th><th><?= h(t('Módulo')) ?></th><th><?= h(t('Resumo')) ?></th></tr></thead>
  <tbody>
<?php foreach (array_slice($real ?: $rows, 0, 10) as $r): ?>
    <tr class="<?= in_array($r['status'], ['critical', 'warning'], true) ? 'sev-' . h($r['status']) : '' ?>">
      <td><span class="pill <?= h($r['status']) ?><?= $r['status'] === 'info' ? ' neutral' : '' ?>"><?= h(t(STATUS[$r['status']][0])) ?></span></td>
      <td class="nw"><b><?= h(date('H:i', $r['ts'])) ?></b> <span class="muted"><?= h(fmt_date($r['ts'], 'date_short')) ?> · <?= h(ago($r['ts'], $now)) ?></span></td>
      <td class="nw"><?= h(module_label($r['module'])) ?></td>
      <td><?= h($r['period'] ? t('Período {p}', ['p' => $r['period']]) . ($r['summary'] ? ' · ' . $r['summary'] : '') : $r['summary']) ?><?= filter_chips($r['filters']) ?></td>
    </tr>
<?php endforeach; ?>
  </tbody>
</table>
</div>
<?php else: ?>
<h2><?= h(t('Relatórios por dia (últimos 14 dias)')) ?></h2>
<div class="panel chart">
<?php
$W = 1100; $H = 200; $L = 36; $B = 34; $T = 10;
$n = count($days); $slot = ($W - $L - 10) / $n; $bw = min($slot - 2, 46);
?>
  <svg viewBox="0 0 <?= $W ?> <?= $H ?>" role="img" aria-label="<?= h(t('Quantidade de relatórios gerados por dia')) ?>">
<?php for ($v = 0; $v <= $top; $v += $step): $y = $H - $B - ($H - $B - $T) * $v / $top; ?>
    <line x1="<?= $L ?>" x2="<?= $W - 10 ?>" y1="<?= $y ?>" y2="<?= $y ?>" class="grid"/>
    <text x="<?= $L - 8 ?>" y="<?= $y + 4 ?>" class="tick" text-anchor="end"><?= $v ?></text>
<?php endfor; $i = 0; foreach ($days as $key => $d):
    $x = $L + $slot * $i + ($slot - $bw) / 2; $h = ($H - $B - $T) * $d['n'] / $top; $y0 = $H - $B;
    $tip = t('{day}: {n} relatório(s)', ['day' => day_label($d['ts']), 'n' => $d['n']]) . ($d['n'] ? t(' — {c} crítico(s), {w} alerta(s), {ok} OK', ['c' => $d['critical'], 'w' => $d['warning'], 'ok' => $d['ok']]) : ''); ?>
    <g class="bar" data-tip="<?= h($tip) ?>" data-day="<?= h($key) ?>" style="cursor:pointer">
      <rect x="<?= $L + $slot * $i ?>" y="<?= $T ?>" width="<?= $slot ?>" height="<?= $H - $B - $T ?>" fill="transparent"/>
<?php if ($d['n'] > 0): $r = min(4, $h, $bw / 2); ?>
      <path class="mark" d="M<?= $x ?>,<?= $y0 ?> V<?= $y0 - $h + $r ?> Q<?= $x ?>,<?= $y0 - $h ?> <?= $x + $r ?>,<?= $y0 - $h ?> H<?= $x + $bw - $r ?> Q<?= $x + $bw ?>,<?= $y0 - $h ?> <?= $x + $bw ?>,<?= $y0 - $h + $r ?> V<?= $y0 ?> Z"/>
<?php endif; ?>
      <text x="<?= $x + $bw / 2 ?>" y="<?= $H - $B + 16 ?>" class="tick" text-anchor="middle"><?= h(t(WEEKDAYS[(int)date('w', $d['ts'])]) . ' ' . fmt_date($d['ts'], 'date_short')) ?></text>
    </g>
<?php $i++; endforeach; ?>
    <line x1="<?= $L ?>" x2="<?= $W - 10 ?>" y1="<?= $H - $B ?>" y2="<?= $H - $B ?>" class="axis"/>
  </svg>
  <details class="data"><summary><?= h(t('Ver dados')) ?></summary>
    <table><thead><tr><th><?= h(t('Dia')) ?></th><th class="n"><?= h(t('Relatórios')) ?></th><th class="n"><?= h(t('Críticos')) ?></th><th class="n"><?= h(t('Alertas')) ?></th><th class="n">OK</th></tr></thead><tbody>
<?php foreach ($days as $d): ?>
      <tr><td><?= h(day_label($d['ts'])) ?></td><td class="n"><?= $d['n'] ?></td><td class="n"><?= $d['critical'] ?></td><td class="n"><?= $d['warning'] ?></td><td class="n"><?= $d['ok'] ?></td></tr>
<?php endforeach; ?>
    </tbody></table>
  </details>
</div>

<h2><?= h(t('Todos os relatórios')) ?></h2>
<div class="toolbar">
  <input type="search" id="q" placeholder="<?= h(t('Filtrar por nome, módulo, resumo ou tag (#tag = exata)...')) ?>"
         title="<?= h(t('Texto livre procura também nas tags dos equipamentos do relatório; #regiao-sul busca só a tag exata')) ?>">
  <select id="mod"><option value=""><?= h(t('Todos os módulos')) ?></option>
<?php foreach ($modulesPresent as $m): ?>
    <option value="<?= h($m) ?>"><?= h(module_label($m)) ?></option>
<?php endforeach; ?>
  </select>
<?php if ($tagsPresent): ?>
  <select id="tag" title="<?= h(t('Relatórios rodados com -t (marcação)')) ?>"><option value=""><?= h(t('Todas as marcações')) ?></option><option value="-"><?= h(t('Sem filtro de marcação')) ?></option>
<?php foreach ($tagsPresent as $t): ?>
    <option value="<?= h(strtolower($t)) ?>">#<?= h($t) ?></option>
<?php endforeach; ?>
  </select>
<?php endif; ?>
  <select id="st"><option value=""><?= h(t('Todos os status')) ?></option><option value="critical"><?= h(t('CRÍTICO')) ?></option><option value="warning"><?= h(t('ALERTA')) ?></option><option value="ok">OK</option></select>
  <span class="seg" id="range"><button type="button" data-h="24">24h</button><button type="button" data-h="168"><?= h(t('7 dias')) ?></button><button type="button" data-h="720"><?= h(t('30 dias')) ?></button><button type="button" data-h="0" class="on"><?= h(t('Tudo')) ?></button></span>
  <label><input type="checkbox" id="nodemo"> <?= h(t('Ocultar demonstração')) ?></label>
  <span class="muted" id="count"></span>
</div>
<div class="panel">
<table id="list">
  <thead><tr><th><?= h(t('Status')) ?></th><th><?= h(t('Gerado em')) ?></th><th><?= h(t('Há')) ?></th><th><?= h(t('Módulo')) ?></th><th><?= h(t('Resumo')) ?></th><th><?= h(t('Arquivo')) ?></th><th class="n"><?= h(t('Tamanho')) ?></th><th></th></tr></thead>
  <tbody>
<?php $prevDay = null; foreach ($rows as $r):
    $day = date('Y-m-d', $r['ts']);
    if ($day !== $prevDay): $prevDay = $day; ?>
    <tr class="day" data-dayrow="<?= h($day) ?>"><td colspan="8"><?= h(day_label($r['ts'])) ?></td></tr>
<?php endif; ?>
    <tr data-row data-mod="<?= h($r['module']) ?>" data-tags="<?= h(strtolower(implode(',', $r['filters']['tag'] ?? []))) ?>" data-dtags="<?= h(implode(',', array_unique(array_merge($r['tags'] ?? [], array_map('strtolower', $r['filters']['tag'] ?? []))))) ?>" data-st="<?= h($r['status']) ?>" data-ts="<?= (int)$r['ts'] ?>" data-demo="<?= $r['demo'] ? 1 : 0 ?>" data-day="<?= h($day) ?>" class="<?= in_array($r['status'], ['critical', 'warning'], true) ? 'sev-' . h($r['status']) : '' ?>">
      <td><span class="pill <?= h($r['status']) ?><?= $r['status'] === 'info' ? ' neutral' : '' ?>"><?= h(t(STATUS[$r['status']][0])) ?></span></td>
      <td class="nw"><b><?= h(date('H:i:s', $r['ts'])) ?></b> <span class="muted"><?= h(fmt_date($r['ts'], 'date')) ?></span></td>
      <td class="nw muted"><?= h(ago($r['ts'], $now)) ?></td>
      <td class="nw"><?= h(module_label($r['module'])) ?><?= $r['demo'] ? ' <span class="pill demo">DEMO</span>' : '' ?></td>
      <td><?= h($r['period'] ? t('Período {p}', ['p' => $r['period']]) . ($r['summary'] ? ' · ' . $r['summary'] : '') : $r['summary']) ?><?= filter_chips($r['filters']) ?></td>
      <td class="mono"><?= h($r['name']) ?></td>
      <td class="n"><?= h(size_label($r['size'])) ?></td>
      <td class="nw"><a href="?view=<?= rawurlencode($r['name']) ?>" target="_blank" rel="noopener"><?= h(t('Abrir')) ?></a><?php if ($r['pdf']): ?> · <a href="?pdf=<?= rawurlencode($r['pdf']) ?>" target="_blank" rel="noopener">PDF</a><?php endif; ?><?php if ($pdfGen): ?> · <button type="button" class="linkbtn" data-pdfgen="<?= h($r['name']) ?>" data-mod="<?= h($r['module']) ?>" title="<?= h(t('Gerar um PDF com nome escolhido (download)')) ?>"><?= h(t('Gerar PDF')) ?></button><?php endif; ?><?php if ($r['json']): ?> · <a href="?json=<?= rawurlencode($r['json']) ?>" target="_blank" rel="noopener">JSON</a><?php endif; ?><?php if ($r['desc']): ?> · <a href="?txt=<?= rawurlencode($r['desc']) ?>" target="_blank" rel="noopener" title="<?= h(t('Comandos sugeridos para descrever interfaces/peers (rascunho)')) ?>"><?= h(t('Comandos')) ?></a><?php endif; ?></td>
    </tr>
<?php endforeach; ?>
<?php if (!$rows): ?>
    <tr><td colspan="8" class="empty"><?= h(t('Nenhum relatório encontrado.')) ?></td></tr>
<?php endif; ?>
  </tbody>
</table>
</div>
<?php endif; ?>
<div id="tip" class="tip" hidden></div>
<?php if ($pdfGen): ?>
<dialog id="pdfdlg">
  <form method="dialog" id="pdfform">
    <h3><?= h(t('Gerar PDF')) ?></h3>
    <div class="muted small mono" id="pdfsrc"></div>
    <label for="pdfname"><?= t('Nome do arquivo <span class="muted">(também vai como título no topo do PDF)</span>') ?></label>
    <div class="namebox"><input type="text" id="pdfname" maxlength="<?= PDF_NAME_MAX ?>" autocomplete="off" required
      placeholder="<?= h(t('Ex.: Chamado 12345 - Operadora X')) ?>"><span>.pdf</span></div>
    <div class="small"><span id="pdfcount">0</span>/<?= PDF_NAME_MAX ?> · <?= h(t('sem')) ?> <span class="mono">&lt; &gt; : &quot; / \ | ? *</span></div>
    <div class="small warn" id="pdfmsg" aria-live="polite"></div>
    <label class="chk" id="pdfonlybox"><input type="checkbox" id="pdfonly"> <?= h(t('Só equipamentos em ALERTA/CRÍTICO no detalhe')) ?></label>
    <div class="btns"><button type="button" id="pdfcancel"><?= h(t('Cancelar')) ?></button><button type="submit" id="pdfgo" class="primary"><?= h(t('Gerar PDF')) ?></button></div>
  </form>
</dialog>
<?php endif; ?>
<?php if ($execGen): ?>
<dialog id="execdlg">
  <form method="dialog" id="execform">
    <h3><?= h(t('Gerar relatório executivo')) ?></h3>
    <div class="muted small"><?= h(t('Quedas, tendências, picos de CPU, Rx, assinantes e pools — a partir do histórico das verificações (não acessa a rede).')) ?></div>
    <label for="execdays"><?= h(t('Período')) ?></label>
    <select id="execdays"><option value="1"><?= h(t('Último dia')) ?></option><option value="7" selected><?= h(t('Últimos 7 dias')) ?></option><option value="15"><?= h(t('Últimos 15 dias')) ?></option><option value="30"><?= h(t('Últimos 30 dias')) ?></option><option value="90"><?= h(t('Últimos 90 dias')) ?></option></select>
    <label for="execmod"><?= h(t('Módulo')) ?></label>
    <select id="execmod"><option value=""><?= h(t('Todos')) ?></option>
<?php foreach (EXEC_MODULES as $m): ?>
      <option value="<?= h($m) ?>"><?= h(module_label($m)) ?></option>
<?php endforeach; ?>
    </select>
    <div class="small warn" id="execmsg" aria-live="polite"></div>
    <div class="btns"><button type="button" id="execcancel"><?= h(t('Cancelar')) ?></button><button type="submit" id="execgo" class="primary"><?= h(t('Gerar')) ?></button></div>
  </form>
</dialog>
<?php endif; ?>
</main>
<footer><?= h($config['title']) ?> · NOC Automation Toolkit v<?= VERSION ?> · <?= h(t('painel de leitura (não altera os relatórios)')) ?> · <?= h($dir ?? '') ?> · <a href="https://bernardi.inf.br" rel="noopener" target="_blank" style="color:inherit">bernardi.inf.br</a> · <a href="https://carreira.bernardi.inf.br/" rel="noopener" target="_blank" style="color:inherit">Lucas José Bernardi</a></footer>
<?php require __DIR__ . '/panel_script.php'; ?>
</body>
</html>
