<?php
/** Painel de relatórios (web/index.php) — textos: idiomas, datas, rótulos e escape de HTML. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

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

function module_label(string $m): string
{
    return isset(MODULES[$m]) ? t(MODULES[$m]) : $m;
}
