<?php
/** Painel de relatórios (web/index.php) — o que vem da instalação: pastas, config/settings.yaml e logotipo. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

/** Pasta da instalação do toolkit: a pasta acima de web/ (onde fica o index.php). */
const INSTALL_DIR = __DIR__ . '/..';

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
