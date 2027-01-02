<?php
/**
 * NOC Automation Toolkit — painel de relatórios.
 *
 * Lista os relatórios HTML gerados pelo toolkit (pasta reports/), com data/hora de criação,
 * módulo, status geral (OK / ALERTA / CRÍTICO) e filtros. Também entrega os relatórios
 * (?view=arquivo.html), o PDF (?pdf=arquivo.pdf), o JSON (?json=arquivo.json) e os comandos de descrição
 * sugeridos (?txt=arquivo.descricoes.txt), sem expor a pasta.
 *
 * Configuração (variáveis de ambiente do PHP-FPM, ou web/config.php — veja config.example.php):
 *   NOC_REPORTS_DIR  pasta dos relatórios           (padrão: ../reports, relativo a este arquivo)
 *   NOC_TITLE        texto acima do título            (padrão: general.organization · general.department
 *                                                      do config/settings.yaml; sem eles, "NOC Automation Toolkit")
 *   NOC_TIMEZONE     fuso horário                     (padrão: America/Sao_Paulo)
 *   NOC_MAX_FILES    máximo de relatórios listados    (padrão: 3000, os mais recentes)
 *   NOC_THEME        tema padrão: auto | light | dark  (padrão: auto — segue o sistema)
 *   NOC_TV_REFRESH   modo TV (?tv=1): recarrega a cada N segundos (padrão: 120)
 *
 *   NOC_PDF_BROWSER  Chromium/Chrome para "Gerar PDF" (padrão: procura chromium/google-chrome)
 *   NOC_PDF_GENERATE 1 liga o botão "Gerar PDF" (padrão: desligado; precisa de navegador e proc_open)
 *
 *   NOC_EXEC_GENERATE 1 liga o botão "Gerar relatório executivo" (padrão: desligado; precisa do toolkit)
 *   NOC_TOOLKIT_DIR   pasta do toolkit (config/, state/)   (padrão: a pasta acima da de relatórios)
 *   NOC_TOOLKIT_BIN   executável noc-toolkit               (padrão: <NOC_TOOLKIT_DIR>/.venv/bin/noc-toolkit)
 *
 * Não apaga nem altera relatórios. Execuções: o "Gerar PDF" (Chromium headless converte um relatório existente
 * num PDF temporário, entregue como download e apagado) e o "Gerar relatório executivo" (noc-toolkit
 * executive-report, que só lê o histórico state/events.jsonl e não acessa a rede; o HTML é gravado na pasta de
 * relatórios se o PHP tiver permissão, senão é só exibido).
 */
declare(strict_types=1);

$config = [
    'reports_dir' => getenv('NOC_REPORTS_DIR') ?: __DIR__ . '/../reports',
    'title'       => getenv('NOC_TITLE') ?: '',
    'timezone'    => getenv('NOC_TIMEZONE') ?: 'America/Sao_Paulo',
    'max_files'   => (int)(getenv('NOC_MAX_FILES') ?: 3000),
    'theme'       => getenv('NOC_THEME') ?: 'auto',
    'tv_refresh'  => (int)(getenv('NOC_TV_REFRESH') ?: 120),
    'pdf_browser' => getenv('NOC_PDF_BROWSER') ?: '',
    // sem autenticação neste modo: gerar PDF e o executivo abre processos no servidor para qualquer visitante;
    // desligados por padrão (ligue em web/config.php ou com NOC_PDF_GENERATE=1 / NOC_EXEC_GENERATE=1)
    'pdf_generate' => getenv('NOC_PDF_GENERATE') === '1',
    'exec_generate' => getenv('NOC_EXEC_GENERATE') === '1',
    'toolkit_dir' => getenv('NOC_TOOLKIT_DIR') ?: '',
    'toolkit_bin' => getenv('NOC_TOOLKIT_BIN') ?: '',
    // idioma do painel: vazio = general.language do config/settings.yaml (pt_BR, en...)
    'language'    => getenv('NOC_LANG') ?: '',
    'i18n_dir'    => getenv('NOC_I18N_DIR') ?: '',
];
if (is_file(__DIR__ . '/config.php')) {
    $local = require __DIR__ . '/config.php';
    if (is_array($local)) {
        $config = array_merge($config, $local);
    }
}
if ((string)$config['title'] === '') {
    $config['title'] = settings_identity(__DIR__ . '/../config/settings.yaml') ?? 'NOC Automation Toolkit';
}
date_default_timezone_set($config['timezone']);
$theme = in_array($config['theme'], ['auto', 'light', 'dark'], true) ? $config['theme'] : 'auto';

const VERSION = '1.28.1';
// i18n:begin — os textos (valores) destas constantes passam por t() na exibição; scripts/i18n_check.py lê este bloco
const MODULES = [
    'bgp'         => 'BGP Health Check',
    'ospf-mpls'   => 'IGP & MPLS Health Check',
    'system'      => 'System Health Check',
    'environment' => 'Environment Health Check',
    'gpon'        => 'GPON Health Check',
    'bng'         => 'BNG Health Check',
    'cgnat'       => 'CGNAT Health Check',
    'config-nao-salva' => 'Configuração não salva (Huawei)',
    'executivo'   => 'Relatório Executivo',
];
const FILTER_LABELS = ['tag' => '#', 'credential' => 'senha ', 'site' => 'site ', 'role' => 'função ',
                       'platform' => '', 'device' => ''];
const STATUS = [
    'critical' => ['CRÍTICO', 3],
    'warning'  => ['ALERTA', 2],
    'ok'       => ['OK', 1],
    'info'     => ['RELATÓRIO', 0],
];
const WEEKDAYS = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
// cards de "sem descrição": contagem gravada no relatório mais recente do módulo (<meta name="noc-counts">)
const DESC_CARDS = [
    'bgp_nodesc' => ['bgp', 'Peers BGP sem descrição', 'info', 'INFO'],
    'if_nodesc' => ['environment', 'Interfaces ativas sem descrição', 'warning', 'ALERTA'],
];
// i18n:end

function h(?string $s): string
{
    return htmlspecialchars((string)$s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

/** Pasta do pacote noc_toolkit (i18n, fonts): ao lado de web/ no checkout; dentro do .venv na instalação pela release. */
function toolkit_pkg(string $sub): string
{
    $root = __DIR__ . '/..';
    foreach (array_merge([$root . '/noc_toolkit'], glob($root . '/.venv/lib/python3*/site-packages/noc_toolkit') ?: []) as $d) {
        if (is_dir($d . '/' . $sub)) {
            return $d . '/' . $sub;
        }
    }
    return $root . '/noc_toolkit/' . $sub;
}

/**
 * Scripts que podem rodar num relatório: os dos modelos do toolkit, pelo SHA-256 (a lista do painel Python, com as versões
 * antigas). Sem a lista (só o index.php copiado para outro servidor), nenhum script roda: o relatório abre, sem os botões.
 */
function report_script_src(): string
{
    $list = (string)@file_get_contents(toolkit_pkg('web') . '/report_script_hashes.txt');
    preg_match_all('/^sha256-[A-Za-z0-9+\/=]{44}$/m', $list, $m);
    return $m[0] ? "'" . implode("' '", $m[0]) . "'" : "'none'";
}

/**
 * Idiomas: o texto-fonte é o português; os outros vêm dos catálogos do toolkit (noc_toolkit/i18n/<código>.json),
 * os mesmos do painel Python. Idioma: 'language' do web/config.php (ou NOC_LANG), senão general.language do
 * settings.yaml, senão pt_BR.
 */
function i18n_catalog(): array
{
    static $cat = null;
    if ($cat !== null) {
        return $cat;
    }
    global $config;
    $cat = ['_lang' => 'pt_BR', '_meta' => []];
    $lang = (string)($config['language'] ?? '');
    if ($lang === '') {
        $lang = (string)(settings_general(__DIR__ . '/../config/settings.yaml')['language'] ?? '');
    }
    $lang = str_replace('-', '_', trim($lang));
    if ($lang === '' || !preg_match('/^[A-Za-z]{2,3}(_[A-Za-z0-9]{2,8})?$/', $lang) || strcasecmp($lang, 'pt_BR') === 0) {
        return $cat;
    }
    $dirI = (string)($config['i18n_dir'] ?? '') !== '' ? (string)$config['i18n_dir'] : toolkit_pkg('i18n');
    foreach ([$lang, explode('_', $lang)[0]] as $cand) {
        $data = json_decode((string)@file_get_contents($dirI . '/' . $cand . '.json'), true);
        if (is_array($data)) {
            $cat = $data;
            $cat['_lang'] = $cand;
            $cat['_meta'] = is_array($data['_meta'] ?? null) ? $data['_meta'] : [];
            break;
        }
    }
    return $cat;
}

/** Texto no idioma do painel; {nome} é trocado pelo valor (o chamador escapa os valores com h() se for HTML). */
function t(string $s, array $kw = []): string
{
    $cat = i18n_catalog();
    $out = (isset($cat[$s]) && is_string($cat[$s]) && $cat[$s] !== '') ? $cat[$s] : $s;
    foreach ($kw as $k => $v) {
        $out = str_replace('{' . $k . '}', (string)$v, $out);
    }
    return $out;
}

/** Texto para dentro de um <script> (string JS com aspas). */
function js(string $s): string
{
    return (string)json_encode($s, JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT);
}

function html_lang(): string
{
    return str_replace('_', '-', i18n_catalog()['_lang']);
}

/** Data no formato do idioma (formatos do catálogo, como no toolkit): date, datetime, datetime_s, date_short... */
function fmt_date(int $ts, string $kind = 'datetime'): string
{
    $src = ['date' => '%d/%m/%Y', 'datetime' => '%d/%m/%Y %H:%M', 'datetime_s' => '%d/%m/%Y %H:%M:%S',
            'date_short' => '%d/%m', 'datetime_short' => '%d/%m %H:%M'];
    $f = (string)((i18n_catalog()['_meta']['formats'] ?? [])[$kind] ?? $src[$kind] ?? $src['datetime']);
    return date(strtr($f, ['%d' => 'd', '%m' => 'm', '%Y' => 'Y', '%H' => 'H', '%M' => 'i', '%S' => 's']), $ts);
}

/** Chaves simples de "general:" do config/settings.yaml (sem biblioteca YAML): texto, sem aspas e comentário. */
function settings_general(string $file): array
{
    static $cache = [];
    if (isset($cache[$file])) {
        return $cache[$file];
    }
    $v = [];
    $text = @file_get_contents($file);
    if (is_string($text) && preg_match('/^general:[^\n]*\n((?:(?:[ \t]+[^\n]*|[ \t]*#[^\n]*|[ \t]*)\n)*)/m', $text . "\n", $m)) {
        if (preg_match_all('/^[ \t]+([a-z_]+)[ \t]*:[ \t]*(.*)$/m', $m[1], $all, PREG_SET_ORDER)) {
            foreach ($all as [, $k, $s]) {
                $s = trim($s);
                if ($s !== '' && ($s[0] === '"' || $s[0] === "'")) {
                    $end = strpos($s, $s[0], 1);
                    $s = $end === false ? substr($s, 1) : substr($s, 1, $end - 1);
                } else {
                    $s = trim((string)preg_replace('/\s+#.*$/', '', $s));
                }
                $v[$k] ??= $s;
            }
        }
    }
    return $cache[$file] = $v;
}

/** Logotipo como data: URI (PNG/JPG/SVG/WEBP/GIF até 256 KB; caminho relativo à instalação), ou ''.
 *  Com $max = 64 KB serve para o favicon (aceita também ICO). */
function logo_data_uri(string $path, int $max = 262144): string
{
    $types = ['png' => 'image/png', 'jpg' => 'image/jpeg', 'jpeg' => 'image/jpeg', 'svg' => 'image/svg+xml',
              'webp' => 'image/webp', 'gif' => 'image/gif', 'ico' => 'image/x-icon'];
    if ($path === '') {
        return '';
    }
    if ($path[0] === '~') {
        return '';
    }
    $full = $path[0] === '/' ? $path : INSTALL_DIR . '/' . $path;
    $ext = strtolower(pathinfo($full, PATHINFO_EXTENSION));
    $size = @filesize($full);
    if (!isset($types[$ext]) || $size === false || $size > $max || !is_readable($full)) {
        return '';
    }
    $data = @file_get_contents($full);
    return is_string($data) ? 'data:' . $types[$ext] . ';base64,' . base64_encode($data) : '';
}

/**
 * Provedor e setor do config/settings.yaml (general.organization e general.department; report_header antigo vale
 * como setor) — o mesmo texto do topo dos relatórios.
 */
function settings_identity(string $file): ?string
{
    $v = settings_general($file);
    if (!$v) {
        return null;
    }
    $org = $v['organization'] ?? '';
    $dept = ($v['department'] ?? '') !== '' ? $v['department'] : ($v['report_header'] ?? '');
    if ($org === '' && $dept === '') {
        return null;
    }
    if ($dept === '') {
        $dept = 'CGR — Centro de Gerência de Rede';
    }
    return $org !== '' ? "$org · $dept" : $dept;
}

/** Pasta da instalação do toolkit: a pasta acima de web/ (onde fica este index.php). */
const INSTALL_DIR = __DIR__ . '/..';

/** Pasta de relatórios: a configurada; se ela não existir, <instalação>/reports (config.php copiado de outro
 *  servidor) — o aviso fica em $GLOBALS['reports_fallback'] e aparece no topo do painel. */
function reports_dir(array $config): ?string
{
    $dir = realpath((string)$config['reports_dir']);
    if ($dir !== false && is_dir($dir)) {
        return $dir;
    }
    $def = realpath(INSTALL_DIR . '/reports');
    if ($def !== false && is_dir($def)) {
        $GLOBALS['reports_fallback'] = (string)$config['reports_dir'];
        return $def;
    }
    return null;
}

/** Navegador .deb antes do snap: o snap (inclusive o /usr/bin/chromium-browser do Ubuntu, que só chama o snap)
 *  não roda como www-data ("cannot track application process"). */
function is_snap_browser(string $path): bool
{
    $real = @realpath($path);
    if (str_starts_with($path, '/snap/') || ($real !== false && (str_starts_with($real, '/snap/') || basename($real) === 'snap'))) {
        return true;                       // /snap/bin/chromium é um link para /usr/bin/snap
    }
    $size = @filesize($path);
    if ($size !== false && $size < 65536) {
        $head = (string)@file_get_contents($path, false, null, 0, 4096);
        return str_starts_with($head, '#!') && str_contains($head, '/snap/');
    }
    return false;
}

/** Caminho seguro de um relatório: só nome simples (.html/.json) dentro da pasta. */
/** Pasta temporária só deste usuário (0700, conferida): locks e arquivos de trabalho fora do /tmp compartilhado,
 *  onde outro usuário do servidor poderia criar o arquivo antes e segurar o lock ou trocar o conteúdo. */
function private_tmp(): string
{
    $base = rtrim(sys_get_temp_dir(), '/') . '/noc-toolkit-' . (function_exists('posix_geteuid') ? posix_geteuid() : getmyuid());
    if (!is_dir($base)) {
        @mkdir($base, 0700);
    }
    $st = @lstat($base);
    if ($st === false || is_link($base) || ($st['mode'] & 0077) !== 0
        || (function_exists('posix_geteuid') && $st['uid'] !== posix_geteuid())) {
        pdf_fail(500, t('Pasta temporária insegura: {base} (precisa ser do usuário do PHP, 0700, sem link).', ['base' => $base]));
    }
    return $base;
}

function safe_path(?string $dir, string $name, string $ext): ?string
{
    if ($dir === null || !preg_match('/^[A-Za-z0-9][A-Za-z0-9_.\-]{0,200}\.' . $ext . '$/', $name)) {
        return null;
    }
    $path = realpath($dir . DIRECTORY_SEPARATOR . $name);
    if ($path === false || dirname($path) !== $dir || !is_file($path) || !is_readable($path)) {
        return null;
    }
    return $path;
}

/** Módulo, data de geração e período (executivo) a partir do nome do arquivo. */
function parse_name(string $name, int $mtime): array
{
    $info = ['module' => 'outro', 'ts' => $mtime, 'demo' => str_contains($name, '_DEMO'), 'period' => ''];
    if (preg_match('/^(.+?)_health_(\d{8})_(\d{6})(?:_DEMO)?\.html$/', $name, $m)) {
        $info['module'] = $m[1];
        $info['ts'] = stamp($m[2], $m[3]) ?? $mtime;
    } elseif (preg_match('/^executivo_quedas_(\d{8})-(\d{8})_(\d{8})_(\d{6})(?:_DEMO)?\.html$/', $name, $m)) {
        $info['module'] = 'executivo';
        $info['ts'] = stamp($m[3], $m[4]) ?? $mtime;
        $info['period'] = substr($m[1], 6, 2) . '/' . substr($m[1], 4, 2) . ' a '
            . substr($m[2], 6, 2) . '/' . substr($m[2], 4, 2) . '/' . substr($m[2], 0, 4);
    }
    return $info;
}

function stamp(string $ymd, string $his): ?int
{
    $d = DateTime::createFromFormat('YmdHis', $ymd . $his);
    return $d ? $d->getTimestamp() : null;
}

/** Status geral e resumo, lidos do início do HTML (banner e título). */
function read_meta(string $path): array
{
    $meta = ['status' => 'info', 'title' => '', 'summary' => ''];
    $fh = @fopen($path, 'rb');
    if (!$fh) {
        return $meta;
    }
    // até o primeiro <h2 (o status vem antes): logotipo e fontes embutidos empurram o status para depois dos 96 KB
    $head = '';
    while (strlen($head) < 2 * 1024 * 1024 && strpos($head, '<h2') === false && !feof($fh)) {
        $head .= (string)fread($fh, 96 * 1024);
    }
    fclose($fh);
    if (preg_match('/<div class="banner (critical|warning|ok)">\s*(.*?)\s*<\/div>/s', $head, $m)) {
        $meta['status'] = $m[1];
        $meta['summary'] = trim(preg_replace('/\s+/', ' ', html_entity_decode(strip_tags($m[2]), ENT_QUOTES, 'UTF-8')));
        // "Status geral: CRÍTICO — ..." (ou o mesmo em outro idioma): fica só o resumo
        $meta['summary'] = preg_replace('/^[^:—<]{2,40}:\s*[^\s—-]+\s*[—-]\s*/u', '', $meta['summary']);
    }
    if (preg_match('/<h1>(.*?)<\/h1>/s', $head, $m)) {
        $meta['title'] = trim(html_entity_decode(strip_tags($m[1]), ENT_QUOTES, 'UTF-8'));
    }
    // filtros da execução (noc-toolkit ... -t TAG -c PERFIL): <meta name="noc-filters" content="tag=a,b;credential=x">
    $meta['filters'] = [];
    if (preg_match('/<meta name="noc-filters" content="([^"]*)">/', $head, $m)) {
        foreach (explode(';', html_entity_decode($m[1], ENT_QUOTES, 'UTF-8')) as $part) {
            $kv = explode('=', $part, 2);
            if (count($kv) === 2 && preg_match('/^[a-z]+$/', $kv[0])) {
                $meta['filters'][$kv[0]] = array_values(array_filter(array_map('trim', explode(',', $kv[1])), 'strlen'));
            }
        }
    }
    // contagens para os cards do painel (peers BGP e interfaces sem descrição): <meta name="noc-counts" content="k=n;...">
    $meta['counts'] = [];
    if (preg_match('/<meta name="noc-counts" content="([^"]*)">/', $head, $m)) {
        foreach (explode(';', $m[1]) as $part) {
            if (preg_match('/^([a-z0-9_]+)=(\d+)$/', trim($part), $kv)) {
                $meta['counts'][$kv[1]] = (int)$kv[2];
            }
        }
    }
    // tags dos equipamentos do relatório (busca do painel): <meta name="noc-tags" content="acesso,regiao-sul">
    $meta['tags'] = [];
    if (preg_match('/<meta name="noc-tags" content="([^"]*)">/', $head, $m)) {
        $meta['tags'] = array_values(array_filter(array_map('trim',
            explode(',', strtolower(html_entity_decode($m[1], ENT_QUOTES, 'UTF-8')))), 'strlen'));
    }
    if (preg_match('/<div class="v">(\d+)<\/div>\s*<div class="l">(?:Quedas no período|Drops in the period)/s', $head, $m)) {
        $meta['summary'] = t('{n} quedas no período', ['n' => $m[1]]);
    }
    return $meta;
}

function list_reports(?string $dir, int $max): array
{
    if ($dir === null) {
        return [];
    }
    $files = [];
    foreach (new DirectoryIterator($dir) as $f) {
        if ($f->isFile() && strtolower($f->getExtension()) === 'html' && $f->isReadable()) {
            $files[] = [$f->getFilename(), $f->getMTime(), $f->getSize()];
        }
    }
    $rows = [];
    foreach ($files as [$name, $mtime, $size]) {
        $rows[] = array_merge(['name' => $name, 'size' => $size], parse_name($name, $mtime));
    }
    usort($rows, fn($a, $b) => $b['ts'] <=> $a['ts'] ?: strcmp($a['name'], $b['name']));
    $rows = array_slice($rows, 0, max(1, $max));
    foreach ($rows as &$r) {
        $r = array_merge($r, read_meta($dir . DIRECTORY_SEPARATOR . $r['name']));
        $json = preg_replace('/\.html$/', '.json', $r['name']);
        $r['json'] = is_file($dir . DIRECTORY_SEPARATOR . $json) ? $json : null;
        $pdf = preg_replace('/\.html$/', '.pdf', $r['name']);
        $r['pdf'] = is_file($dir . DIRECTORY_SEPARATOR . $pdf) ? $pdf : null;
        $txt = preg_replace('/\.html$/', '.descricoes.txt', $r['name']);
        $r['desc'] = is_file($dir . DIRECTORY_SEPARATOR . $txt) ? $txt : null;
    }
    return $rows;
}

/** Filtros da execução como etiquetas: "#regiao-sul", "senha legado". */
function filter_chips(array $filters): string
{
    $out = '';
    foreach ($filters as $k => $vals) {
        foreach ($vals as $v) {
            $out .= ' <span class="fchip" title="' . h(t('filtro da execução: {k}', ['k' => $k])) . '">'
                . h((isset(FILTER_LABELS[$k]) ? t(FILTER_LABELS[$k]) : ($k . ' ')) . $v) . '</span>';
        }
    }
    return $out;
}

function ago(int $ts, int $now): string
{
    $s = max(0, $now - $ts);
    if ($s < 60) {
        return t('agora');
    }
    if ($s < 3600) {
        return t('há {n} min', ['n' => intdiv($s, 60)]);
    }
    if ($s < 86400) {
        return t('há {h}h{m}', ['h' => intdiv($s, 3600), 'm' => str_pad((string)intdiv($s % 3600, 60), 2, '0', STR_PAD_LEFT)]);
    }
    $d = intdiv($s, 86400);
    return $d === 1 ? t('há 1 dia') : t('há {n} dias', ['n' => $d]);
}

function day_label(int $ts): string
{
    return t(WEEKDAYS[(int)date('w', $ts)]) . ' ' . fmt_date($ts, 'date');
}

function size_label(int $b): string
{
    return $b >= 1048576 ? number_format($b / 1048576, 1, ',', '.') . ' MB' : number_format($b / 1024, 0, ',', '.') . ' KB';
}

// ----------------------------------------------------------------- "Gerar PDF" (Chromium headless, download)
const PDF_NAME_MAX = 50;
// mesma regra do toolkit (noc_toolkit/core/pdf.py: safe_pdf_name) e do pop-up
function safe_pdf_name(string $s): ?string
{
    $s = preg_replace('/[<>:"\/\\\\|?*\x00-\x1f\x7f]/u', '', $s) ?? '';
    $s = trim(preg_replace('/\s+/u', ' ', $s) ?? '');
    // até 50 caracteres (não bytes) sem depender da extensão mbstring
    $s = preg_match('/^.{0,' . PDF_NAME_MAX . '}/su', $s, $m) ? $m[0] : '';
    $s = rtrim($s, '. ');
    if ($s === '' || $s === '.' || $s === '..' || preg_match('/^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$/iu', $s)) {
        return null;
    }
    return $s;
}

function pdf_browser(array $config): ?string
{
    if (!$config['pdf_generate'] || !function_exists('proc_open')) {
        return null;
    }
    if ($config['pdf_browser'] !== '') {
        $c = (string)$config['pdf_browser'];
        return (@is_file($c) && @is_executable($c)) ? $c : null;
    }
    $snap = null;
    foreach (['/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable',
              '/snap/bin/chromium'] as $c) {
        if (@is_file($c) && @is_executable($c)) {
            if (!is_snap_browser($c)) {
                return $c;
            }
            $snap ??= $c;
        }
    }
    return $snap;
}

/** Prepara o HTML para o PDF: abre os equipamentos, esconde o que é de tela; título e "só problemas" opcionais. */
function pdf_prepare(string $html, string $title, bool $onlyProblems): string
{
    $t = htmlspecialchars($title, ENT_QUOTES, 'UTF-8');
    $js = '';
    if ($onlyProblems) {
        $js .= "<script>(function(){var n=0;document.querySelectorAll('details.device').forEach(function(d){"
             . "var s=d.getAttribute('data-sev');if(s!=='warning'&&s!=='critical'){d.remove();n++}});"
             . "var h=document.querySelector('details.device');var m=document.querySelector('main');"
             . "if(n&&m){var p=document.createElement('div');p.className='banner info';"
             . "p.textContent=" . js(t('PDF só com equipamentos em ALERTA ou CRÍTICO: {n} equipamento(s) sem problema omitido(s) do detalhe (veja o relatório HTML completo).')) . ".replace('{n}',n);"
             . "(h?h.parentNode.insertBefore(p,h):m.appendChild(p))}})();</script>";
    }
    $js .= "<script>(function(){var m=document.querySelector('main');if(!m)return;var d=document.createElement('div');"
         . "d.className='banner info pdf-title';d.style.fontSize='16px';d.innerHTML='" . $t . "';"
         . "m.insertBefore(d,m.firstChild);document.title='" . $t . "'})();</script>";
    $js .= "<script>document.querySelectorAll('details:not(.data)').forEach(function(d){d.open=true});</script>"
         . "<style>.theme-btn,.tip,.toolbar{display:none!important}"
         . "@page{size:A4 landscape;margin:10mm} body{zoom:.78} .panel,details.device .body{overflow:visible!important}"
         . "pre.raw,details.unparsed pre{max-height:none!important;white-space:pre-wrap}</style>";
    $pos = strripos($html, '</body>');
    return $pos === false ? $html . $js : substr($html, 0, $pos) . $js . substr($html, $pos);
}

function rmtree(string $d): void
{
    foreach (glob($d . '/{,.}[!.,!..]*', GLOB_BRACE) ?: [] as $f) {
        is_dir($f) && !is_link($f) ? rmtree($f) : @unlink($f);
    }
    @rmdir($d);
}

final class PdfFail extends RuntimeException
{
}

/** Interrompe a geração com código HTTP e mensagem — por exceção, para o finally limpar o temporário e o lock. */
function pdf_fail(int $code, string $msg): void
{
    throw new PdfFail($msg, $code);
}

/** Durante "Gerar PDF" e "Gerar relatório executivo", aviso do PHP vira exceção (mensagem no pop-up). Descontinuação
 *  não: a função ainda funciona, e um PHP mais novo derrubaria a geração. Vai só para o log do PHP-FPM. */
function gen_error_handler(int $no, string $msg, string $file, int $line): bool
{
    if (!(error_reporting() & $no)) {
        return false;
    }
    if ($no === E_DEPRECATED || $no === E_USER_DEPRECATED) {
        error_log('noc-toolkit: ' . $msg . ' em ' . $file . ':' . $line);
        return true;
    }
    throw new ErrorException($msg, 0, $no, $file, $line);
}

function pdf_respond_error(int $code, string $msg): void
{
    if (!headers_sent()) {
        http_response_code($code);
        header('Content-Type: text/plain; charset=utf-8');
    }
    echo $msg;
}

function module_label(string $m): string
{
    return isset(MODULES[$m]) ? t(MODULES[$m]) : $m;
}

// --------------------------------------------------------------------------- entrega de arquivos
$dir = reports_dir($config);
// logotipo: 'logo' no web/config.php ou general.logo do settings.yaml (o mesmo dos relatórios)
$logoUri = logo_data_uri((string)($config['logo'] ?? '') !== '' ? (string)$config['logo']
    : (settings_general(__DIR__ . '/../config/settings.yaml')['logo'] ?? ''));
// favicon: 'favicon' no web/config.php ou general.favicon do settings.yaml (até 64 KB); sem ele, o logotipo
$faviconUri = logo_data_uri((string)($config['favicon'] ?? '') !== '' ? (string)$config['favicon']
    : (settings_general(__DIR__ . '/../config/settings.yaml')['favicon'] ?? ''), 65536);
$faviconUri = $faviconUri !== '' ? $faviconUri : $logoUri;
header('X-Content-Type-Options: nosniff');
header('Referrer-Policy: no-referrer');
header('X-Frame-Options: SAMEORIGIN');

// fontes da interface (noc_toolkit/fonts); sem elas o painel usa a fonte do sistema
const FONT_FACES = [['Open Runde', 400, 'open-runde-400'],
    ['Open Runde', 600, 'open-runde-600'], ['IBM Plex Mono', 400, 'ibm-plex-mono-400']];
if (isset($_GET['font'])) {
    $file = toolkit_pkg('fonts') . '/' . basename((string)$_GET['font']) . '.woff2';
    if (!in_array($_GET['font'], array_column(FONT_FACES, 2), true) || !is_readable($file)) {
        http_response_code(404);
        exit;
    }
    header('Content-Type: font/woff2');
    header('Cache-Control: public, max-age=2592000');
    readfile($file);
    exit;
}

if (isset($_GET['view']) || isset($_GET['json']) || isset($_GET['pdf']) || isset($_GET['txt'])) {
    $isJson = isset($_GET['json']);
    $isPdf = !$isJson && isset($_GET['pdf']);
    $isTxt = !$isJson && !$isPdf && isset($_GET['txt']);
    $ext = $isJson ? 'json' : ($isPdf ? 'pdf' : ($isTxt ? 'descricoes\\.txt' : 'html'));
    $path = safe_path($dir, (string)($_GET[$isJson ? 'json' : ($isPdf ? 'pdf' : ($isTxt ? 'txt' : 'view'))]), $ext);
    if ($path === null) {
        http_response_code(404);
        header('Content-Type: text/plain; charset=utf-8');
        echo t('Relatório não encontrado.') . "\n";
        exit;
    }
    header('Cache-Control: private, max-age=300');
    if ($isJson) {
        header('Content-Type: application/json; charset=utf-8');
        header('Content-Disposition: inline; filename="' . basename($path) . '"');
    } elseif ($isPdf) {
        header('Content-Type: application/pdf');
        header('Content-Disposition: inline; filename="' . basename($path) . '"');
    } elseif ($isTxt) {
        header('Content-Type: text/plain; charset=utf-8');
        header('Content-Disposition: inline; filename="' . basename($path) . '"');
    } else {
        // mesma política dos relatórios: sem recursos externos e só os scripts dos modelos do toolkit
        header("Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src " . report_script_src() . "; img-src data:; font-src data:; form-action 'none'; base-uri 'none'");
        header('Content-Type: text/html; charset=utf-8');
    }
    header('Content-Length: ' . filesize($path));
    readfile($path);
    exit;
}

// --------------------------------------------------------------------------- gerar PDF (POST, download)
if (isset($_GET['pdfgen'])) {
    // qualquer falha (inclusive erro fatal do PHP) vira texto para o pop-up, em vez de um 500 vazio
    register_shutdown_function(function (): void {
        $e = error_get_last();
        if ($e && in_array($e['type'], [E_ERROR, E_PARSE, E_CORE_ERROR, E_COMPILE_ERROR], true)) {
            error_log('noc-toolkit Gerar PDF: ' . $e['message'] . ' em ' . $e['file'] . ':' . $e['line']);
            if (!headers_sent()) {
                http_response_code(500);
                header('Content-Type: text/plain; charset=utf-8');
            }
            echo t('Erro no PHP ao gerar o PDF: {error} (detalhes no log do PHP-FPM).', ['error' => $e['message']]);
        }
    });
    set_error_handler('gen_error_handler');
    try {
        pdf_generate($config, $dir);
    } catch (PdfFail $e) {
        pdf_respond_error($e->getCode() ?: 500, $e->getMessage());
    } catch (Throwable $e) {
        error_log('noc-toolkit Gerar PDF: ' . $e->getMessage() . ' em ' . $e->getFile() . ':' . $e->getLine());
        pdf_respond_error(500, t('Erro ao gerar o PDF: {error}', ['error' => $e->getMessage()]));
    }
    exit;
}

function pdf_generate(array $config, ?string $dir): void
{
    if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST' || ($_SERVER['HTTP_X_NOC_PDF'] ?? '') !== '1') {
        pdf_fail(405, t('Use o botão "Gerar PDF" do painel.'));
    }
    $origin = $_SERVER['HTTP_ORIGIN'] ?? '';
    if ($origin !== '' && parse_url($origin, PHP_URL_HOST) !== parse_url('http://' . ($_SERVER['HTTP_HOST'] ?? ''), PHP_URL_HOST)) {
        pdf_fail(403, t('Origem não permitida.'));
    }
    $browser = pdf_browser($config);
    if ($browser === null) {
        pdf_fail(503, t('Geração de PDF indisponível: instale o chromium no servidor (sudo apt install chromium).'));
    }
    $src = safe_path($dir, (string)$_GET['pdfgen'], 'html');
    if ($src === null) {
        pdf_fail(404, t('Relatório não encontrado.'));
    }
    $name = safe_pdf_name((string)($_POST['name'] ?? ''));
    if ($name === null) {
        pdf_fail(400, t('Nome inválido: até {n} caracteres, sem < > : " / \\ | ? * e sem nomes reservados (CON, NUL, COM1...).', ['n' => PDF_NAME_MAX]));
    }
    $lock = fopen(private_tmp() . '/pdf.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX | LOCK_NB)) {
        pdf_fail(429, t('Outro PDF está sendo gerado agora; tente de novo em alguns segundos.'));
    }
    $tmp = private_tmp() . '/pdf-' . bin2hex(random_bytes(8));
    mkdir($tmp, 0700);
    try {
        file_put_contents("$tmp/r.html", pdf_prepare((string)file_get_contents($src), $name, ($_POST['only'] ?? '') === '1'));
        $cmd = [$browser, '--headless=new', '--disable-gpu', '--no-first-run', '--disable-extensions',
                "--user-data-dir=$tmp/perfil", '--no-pdf-header-footer', '--virtual-time-budget=3000',
                "--print-to-pdf=$tmp/r.pdf", "file://$tmp/r.html"];
        if (function_exists('posix_geteuid') && posix_geteuid() === 0) {
            array_splice($cmd, 1, 0, ['--no-sandbox']);
        }
        if (is_executable('/usr/bin/timeout')) {
            $cmd = array_merge(['/usr/bin/timeout', '90'], $cmd);
        }
        $env = ['HOME' => $tmp, 'XDG_CONFIG_HOME' => "$tmp/cfg", 'XDG_CACHE_HOME' => "$tmp/cache", 'PATH' => '/usr/bin:/bin'];
        $p = proc_open($cmd, [0 => ['file', '/dev/null', 'r'], 1 => ['file', '/dev/null', 'w'], 2 => ['file', "$tmp/err.txt", 'w']], $pipes, $tmp, $env);
        $rc = is_resource($p) ? proc_close($p) : -1;
        if (!is_file("$tmp/r.pdf") || filesize("$tmp/r.pdf") === 0) {
            $err = trim((string)@file_get_contents("$tmp/err.txt"));
            $lines = preg_split('/\R/', $err) ?: [];
            $last = $err === '' ? t('código {n}', ['n' => $rc]) : (string)end($lines);
            pdf_fail(500, t('O navegador não gerou o PDF: ') . (preg_match('/^.{0,300}/su', $last, $m) ? $m[0] : $last));
        }
        header('Content-Type: application/pdf');
        header('Content-Disposition: attachment; filename="' . str_replace(['"', '\\'], '', $name) . '.pdf"; filename*=UTF-8\'\''
            . rawurlencode($name . '.pdf'));
        header('Cache-Control: no-store');
        header('Content-Length: ' . filesize("$tmp/r.pdf"));
        readfile("$tmp/r.pdf");
    } finally {
        rmtree($tmp);
        flock($lock, LOCK_UN);
    }
}

// ------------------------------------------------- "Gerar relatório executivo" (noc-toolkit executive-report)
const EXEC_MODULES = ['bgp', 'ospf-mpls', 'system', 'environment', 'gpon', 'bng', 'cgnat'];

/** [executável, pasta do toolkit] ou null se o botão estiver desligado ou o toolkit não for encontrado. */
function exec_toolkit(array $config, ?string $dir): ?array
{
    if (!$config['exec_generate'] || !function_exists('proc_open')) {
        return null;
    }
    $cwd = (string)$config['toolkit_dir'];
    if ($cwd === '') {
        // padrão: a instalação onde está o painel; senão, a pasta acima da de relatórios
        $inst = realpath(INSTALL_DIR);
        $cwd = ($inst !== false && is_file($inst . '/.venv/bin/noc-toolkit')) ? $inst : ($dir !== null ? dirname($dir) : '');
    }
    $bin = (string)$config['toolkit_bin'] !== '' ? (string)$config['toolkit_bin'] : $cwd . '/.venv/bin/noc-toolkit';
    return ($cwd !== '' && is_dir($cwd) && is_file($bin) && is_executable($bin)) ? [$bin, $cwd] : null;
}

function php_user(): string
{
    if (function_exists('posix_geteuid') && function_exists('posix_getpwuid')) {
        $pw = posix_getpwuid(posix_geteuid());
        if (is_array($pw) && isset($pw['name'])) {
            return (string)$pw['name'];
        }
    }
    return 'www-data';
}

function exec_generate(array $config, ?string $dir): void
{
    if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST' || ($_SERVER['HTTP_X_NOC_EXEC'] ?? '') !== '1') {
        pdf_fail(405, t('Use o botão "Gerar relatório executivo" do painel.'));
    }
    $origin = $_SERVER['HTTP_ORIGIN'] ?? '';
    if ($origin !== '' && parse_url($origin, PHP_URL_HOST) !== parse_url('http://' . ($_SERVER['HTTP_HOST'] ?? ''), PHP_URL_HOST)) {
        pdf_fail(403, t('Origem não permitida.'));
    }
    $tk = exec_toolkit($config, $dir);
    if ($tk === null) {
        pdf_fail(503, t('Geração do executivo indisponível: noc-toolkit não encontrado (ajuste toolkit_dir/toolkit_bin no web/config.php).'));
    }
    [$bin, $cwd] = $tk;
    $days = (int)($_POST['days'] ?? 7);
    if ($days < 1 || $days > 365) {
        pdf_fail(400, t('Período inválido: de 1 a 365 dias.'));
    }
    $module = (string)($_POST['module'] ?? '');
    if ($module !== '' && !in_array($module, EXEC_MODULES, true)) {
        pdf_fail(400, t('Módulo inválido.'));
    }
    // o executivo lê o histórico: sem leitura, explica como liberar em vez de um erro genérico
    $user = php_user();
    foreach (["$cwd/state/events.jsonl", "$cwd/config/settings.yaml"] as $f) {
        if (file_exists($f) && !is_readable($f)) {
            pdf_fail(503, t('O PHP (usuário {user}) não tem leitura em {f}. Libere com: sudo apt install acl && sudo setfacl -m u:{user}:x {d} && sudo setfacl -m u:{user}:r {f}   (ver README, painel web).', ['user' => $user, 'f' => $f, 'd' => dirname($f)]));
        }
    }
    $lock = fopen(private_tmp() . '/exec.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX | LOCK_NB)) {
        pdf_fail(429, t('Outro relatório executivo está sendo gerado agora; tente de novo em alguns segundos.'));
    }
    $tmp = private_tmp() . '/exec-' . bin2hex(random_bytes(8));
    mkdir($tmp, 0700);
    try {
        $cmd = [$bin, 'executive-report', '--days', (string)$days, '-o', $tmp];
        if ($module !== '') {
            array_push($cmd, '-m', $module);
        }
        if (is_executable('/usr/bin/timeout')) {
            $cmd = array_merge(['/usr/bin/timeout', '120'], $cmd);
        }
        $env = ['HOME' => $tmp, 'PATH' => '/usr/bin:/bin', 'LANG' => 'C.UTF-8'];
        foreach (['NOC_TOOLKIT_SETTINGS', 'NOC_TOOLKIT_INVENTORY'] as $k) {
            if (getenv($k)) {
                $env[$k] = (string)getenv($k);
            }
        }
        $p = proc_open($cmd, [0 => ['file', '/dev/null', 'r'], 1 => ['file', "$tmp/out.txt", 'w'], 2 => ['file', "$tmp/err.txt", 'w']], $pipes, $cwd, $env);
        $rc = is_resource($p) ? proc_close($p) : -1;
        $html = glob("$tmp/executivo_quedas_*.html") ?: [];
        if ($rc !== 0 || !$html) {
            $err = trim((string)@file_get_contents("$tmp/err.txt") . "\n" . (string)@file_get_contents("$tmp/out.txt"));
            $lines = array_values(array_filter(preg_split('/\R/', $err) ?: [], 'strlen'));
            $last = $lines ? (string)end($lines) : t('código {n}', ['n' => $rc]);
            if (preg_match("/Permission denied: '([^']+)'/", $err, $pm)) {
                $last = t('o PHP (usuário {user}) não tem permissão em {path} — libere a leitura (ver README, painel web)', ['user' => $user, 'path' => $pm[1]]);
            } elseif (stripos($err, 'Permission denied') !== false || stripos($err, 'PermissionError') !== false) {
                $last .= t(' — o PHP (usuário {user}) precisa de leitura no histórico (ver README, painel web)', ['user' => $user]);
            }
            pdf_fail(500, t('O toolkit não gerou o relatório: ') . (preg_match('/^.{0,400}/su', $last, $m) ? $m[0] : $last));
        }
        $src = $html[0];
        $name = basename($src);
        $saved = false;
        if ($dir !== null && is_dir($dir) && is_writable($dir)) {
            $saved = @copy($src, $dir . DIRECTORY_SEPARATOR . $name);
            if ($saved) {
                @chmod($dir . DIRECTORY_SEPARATOR . $name, 0644);
            }
        }
        header('Content-Type: text/html; charset=utf-8');
        header('Cache-Control: no-store');
        header('X-NOC-Report: ' . ($saved ? $name : ''));
        readfile($src);
    } finally {
        rmtree($tmp);
        flock($lock, LOCK_UN);
    }
}

if (isset($_GET['execgen'])) {
    set_error_handler('gen_error_handler');
    try {
        exec_generate($config, $dir);
    } catch (PdfFail $e) {
        pdf_respond_error($e->getCode() ?: 500, $e->getMessage());
    } catch (Throwable $e) {
        error_log('noc-toolkit Gerar executivo: ' . $e->getMessage() . ' em ' . $e->getFile() . ':' . $e->getLine());
        pdf_respond_error(500, t('Erro ao gerar o relatório executivo: ') . $e->getMessage());
    }
    exit;
}

// --------------------------------------------------------------------------- painel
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
<script>
(function(){
  const q = document.getElementById('q'), mod = document.getElementById('mod'), st = document.getElementById('st');
  const tag = document.getElementById('tag') || {value: '', addEventListener: function(){}};
  const nodemo = document.getElementById('nodemo'), count = document.getElementById('count');
  const rows = Array.from(document.querySelectorAll('#list tr[data-row]'));
  const days = Array.from(document.querySelectorAll('#list tr[data-dayrow]'));
  let hours = 0, day = '';
  const now = <?= $now ?>;
  function apply(){
    const t = q.value.trim().toLowerCase();
    let n = 0; const seen = new Set();
    // "#tag": só relatórios com essa tag exata (dos equipamentos ou do filtro -t); texto livre: nome, resumo ou tag
    function match(r, t){
      if (!t) return true;
      const tags = (r.dataset.dtags || '').split(',').filter(Boolean);
      if (t.charAt(0) === '#') return tags.indexOf(t.slice(1)) >= 0;
      return r.textContent.toLowerCase().includes(t) || tags.some(function(x){ return x.includes(t); });
    }
    rows.forEach(function(r){
      const ok = match(r, t) && (!mod.value || r.dataset.mod === mod.value)
        && (!st.value || r.dataset.st === st.value) && (!nodemo.checked || r.dataset.demo === '0')
        && (!tag.value || (tag.value === '-' ? !r.dataset.tags : r.dataset.tags.split(',').indexOf(tag.value) >= 0))
        && (!hours || now - Number(r.dataset.ts) <= hours * 3600) && (!day || r.dataset.day === day);
      r.hidden = !ok;
      if (ok){ n++; seen.add(r.dataset.day); }
    });
    days.forEach(function(d){ d.hidden = !seen.has(d.dataset.dayrow); });
    count.textContent = <?= js(t('{n} de {total} relatório(s)')) ?>.replace('{n}', n).replace('{total}', rows.length) + (day ? <?= js(t(' · dia {day} (clique de novo no gráfico para limpar)')) ?>.replace('{day}', day.split('-').reverse().join('/')) : '');
    try { localStorage.setItem('noc-index', JSON.stringify({mod: mod.value, st: st.value, tag: tag.value, nodemo: nodemo.checked, hours: hours})); } catch(e) {}
  }
  try {
    const s = JSON.parse(localStorage.getItem('noc-index') || '{}');
    if (s.mod) mod.value = s.mod; if (s.st) st.value = s.st; nodemo.checked = !!s.nodemo; hours = s.hours || 0;
    if (s.tag && Array.from(tag.options || []).some(function(o){ return o.value === s.tag; })) tag.value = s.tag;
  } catch(e) {}
  document.querySelectorAll('#range button').forEach(function(b){
    b.classList.toggle('on', Number(b.dataset.h) === hours);
    b.addEventListener('click', function(){
      hours = Number(b.dataset.h);
      document.querySelectorAll('#range button').forEach(function(x){ x.classList.toggle('on', x === b); });
      apply();
    });
  });
  [q, mod, st, tag, nodemo].forEach(function(el){ el.addEventListener('input', apply); el.addEventListener('change', apply); });
  const tip = document.getElementById('tip');
  document.querySelectorAll('[data-tip]').forEach(function(el){
    el.addEventListener('mousemove', function(ev){
      tip.textContent = el.dataset.tip; tip.hidden = false;
      const w = tip.offsetWidth, x = ev.clientX + 14 + w > window.innerWidth ? ev.clientX - w - 14 : ev.clientX + 14;
      tip.style.left = x + 'px'; tip.style.top = (ev.clientY + 14) + 'px';
    });
    el.addEventListener('mouseleave', function(){ tip.hidden = true; });
    el.addEventListener('click', function(){ day = (day === el.dataset.day) ? '' : el.dataset.day; apply(); });
  });
  apply();
})();
</script>
<?php if ($tv): ?>
<script>
/* modo TV: relógio e recarga automática */
(function(){
  var c = document.getElementById('clock'), n = document.getElementById('tv-next');
  var left = parseInt(n.getAttribute('data-refresh'), 10);
  function pad(x){ return (x < 10 ? '0' : '') + x; }
  setInterval(function(){
    var d = new Date(); c.textContent = pad(d.getHours()) + ':' + pad(d.getMinutes());
    left--; n.textContent = <?= js(t('atualiza em {n} s')) ?>.replace('{n}', Math.max(left, 0));
    if (left <= 0) location.reload();
  }, 1000);
})();
</script>
<?php else: ?>
<script>
/* tema: automático (segue o sistema) → claro → escuro; a escolha fica no navegador (noc-theme) e vale para o
   painel e os relatórios abertos por ele, sincronizada entre abas. Sem escolha, vale o padrão configurado. */
(function(){
  var b = document.getElementById('theme-btn'), root = document.documentElement;
  if (!b) return;
  var label = {auto: <?= js(t('Tema automático')) ?>, light: <?= js(t('Tema claro')) ?>, dark: <?= js(t('Tema escuro')) ?>}, next = {auto: 'light', light: 'dark', dark: 'auto'};
  function def(){ try { return localStorage.getItem('noc-theme-default') || root.getAttribute('data-theme-default') || 'auto'; } catch (e) { return 'auto'; } }
  function cur(){ return root.getAttribute('data-theme') || 'auto'; }
  function set(t){ if (t === 'light' || t === 'dark') root.setAttribute('data-theme', t); else root.removeAttribute('data-theme'); show(); }
  function show(){ var t = cur(); b.textContent = label[t]; b.title = <?= js(t('Clique para trocar (automático, claro, escuro)')) ?>; }
  b.addEventListener('click', function(){
    var t = next[cur()]; set(t);
    try { localStorage.setItem('noc-theme', t); } catch (e) {}
  });
  window.addEventListener('storage', function(e){
    if (e.key === 'noc-theme' || e.key === 'noc-theme-default') { var v = null; try { v = localStorage.getItem('noc-theme'); } catch (x) {} set(v || def()); }
  });
  show();
})();
</script>
<?php endif; ?>
<?php if ($execGen): ?>
<script>
/* "Gerar relatório executivo": roda o noc-toolkit executive-report no servidor e abre o resultado numa aba */
(function(){
  var dlg = document.getElementById('execdlg'), btn = document.getElementById('exec-btn'), msg = document.getElementById('execmsg');
  var go = document.getElementById('execgo'), days = document.getElementById('execdays'), mod = document.getElementById('execmod');
  if (!dlg || !btn) return;
  btn.addEventListener('click', function(){ msg.textContent = ''; go.disabled = false; dlg.showModal(); });
  document.getElementById('execcancel').addEventListener('click', function(){ dlg.close(); });
  document.getElementById('execform').addEventListener('submit', function(ev){
    ev.preventDefault();
    var win = window.open('about:blank', '_blank');           /* aberta no clique: não é barrada como pop-up */
    if (win) win.document.write('<p style="font:16px system-ui;padding:24px">' + <?= js(h(t('Gerando o relatório executivo…'))) ?> + '</p>');
    go.disabled = true; msg.textContent = <?= js(t('Gerando… (pode levar alguns segundos)')) ?>;
    var body = new URLSearchParams({days: days.value, module: mod.value});
    fetch('?execgen=1', {method: 'POST', headers: {'X-NOC-EXEC': '1'}, body: body, credentials: 'same-origin'})
      .then(function(r){
        return r.text().then(function(t){
          if (!r.ok) throw new Error(t || ('HTTP ' + r.status));
          var saved = r.headers.get('X-NOC-Report');
          if (saved) {
            if (win) win.location = '?view=' + encodeURIComponent(saved);
            dlg.close(); setTimeout(function(){ location.reload(); }, 800);
          } else {
            var url = URL.createObjectURL(new Blob([t], {type: 'text/html'}));
            if (win) win.location = url; else window.open(url, '_blank');
            dlg.close();
          }
        });
      })
      .catch(function(e){
        if (win) win.close();
        go.disabled = false; msg.textContent = e.message;
      });
  });
})();
</script>
<?php endif; ?>
<?php if ($pdfGen): ?>
<script>
/* "Gerar PDF": pop-up com o nome do arquivo (até 50 caracteres, sem caracteres inválidos no Windows/Linux) */
(function(){
  var dlg = document.getElementById('pdfdlg'), name = document.getElementById('pdfname'), msg = document.getElementById('pdfmsg');
  var count = document.getElementById('pdfcount'), only = document.getElementById('pdfonly'), go = document.getElementById('pdfgo');
  var MAX = <?= PDF_NAME_MAX ?>, BAD = /[<>:"\/\\|?*\x00-\x1f\x7f]/g, RES = /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$/i;
  var src = '';
  function clean(v){ return v.replace(BAD, '').replace(/\s+/g, ' '); }
  function final(v){ return clean(v).trim().slice(0, MAX).replace(/[. ]+$/, ''); }
  function check(){
    var raw = name.value, c = clean(raw);
    if (c !== raw) {
      var bad = Array.from(new Set((raw.match(BAD) || []).map(function(x){ return x < ' ' ? <?= js(t('controle')) ?> : x; })));
      var pos = name.selectionStart - (raw.length - c.length);
      name.value = c; name.setSelectionRange(Math.max(pos, 0), Math.max(pos, 0));
      msg.textContent = <?= js(t('Caractere não permitido em nome de arquivo: ')) ?> + bad.join(' ');
    } else msg.textContent = '';
    var f = final(name.value);
    count.textContent = name.value.length;
    if (f && RES.test(f)) msg.textContent = <?= js(t('"{name}" é um nome reservado do Windows.')) ?>.replace('{name}', f);
    else if (!f && name.value) msg.textContent = <?= js(t('O nome não pode ser só pontos ou espaços.')) ?>;
    go.disabled = !f || RES.test(f);
  }
  name.addEventListener('input', check);
  document.getElementById('pdfcancel').addEventListener('click', function(){ dlg.close(); });
  document.querySelectorAll('[data-pdfgen]').forEach(function(b){
    b.addEventListener('click', function(){
      src = b.getAttribute('data-pdfgen');
      document.getElementById('pdfsrc').textContent = src;
      name.value = src.replace(/\.html$/, '').slice(0, MAX);
      document.getElementById('pdfonlybox').hidden = b.getAttribute('data-mod') === 'executivo';
      only.checked = false; go.textContent = <?= js(t('Gerar PDF')) ?>; check();
      dlg.showModal(); name.select();
    });
  });
  document.getElementById('pdfform').addEventListener('submit', function(ev){
    ev.preventDefault();
    var f = final(name.value);
    if (!f || RES.test(f)) { check(); return; }
    go.disabled = true; go.textContent = <?= js(t('Gerando… (até 1 min)')) ?>; msg.textContent = '';
    var body = new URLSearchParams({name: f, only: only.checked && !document.getElementById('pdfonlybox').hidden ? '1' : '0'});
    fetch('?pdfgen=' + encodeURIComponent(src), {method: 'POST', headers: {'X-NOC-PDF': '1'}, body: body,
                                                  credentials: 'same-origin'})
      .then(function(r){
        if (r.ok) return r.blob();
        return r.text().then(function(t){
          throw new Error((t || '').trim() || ('HTTP ' + r.status + <?= js(t(' sem detalhes — veja o log do nginx/PHP-FPM (journalctl -u "php*-fpm" ou /var/log/nginx/error.log)')) ?>));
        });
      })
      .then(function(blob){
        var a = document.createElement('a'), url = URL.createObjectURL(blob);
        a.href = url; a.download = f + '.pdf'; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function(){ URL.revokeObjectURL(url); }, 10000);
        dlg.close();
      })
      .catch(function(e){ msg.textContent = e.message; })
      .finally(function(){ go.disabled = false; go.textContent = <?= js(t('Gerar PDF')) ?>; });
  });
})();
</script>
<?php endif; ?>
</body>
</html>
