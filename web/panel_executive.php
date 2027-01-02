<?php
/** Painel de relatórios (web/index.php) — "Gerar relatório executivo" (noc-toolkit executive-report). */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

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
