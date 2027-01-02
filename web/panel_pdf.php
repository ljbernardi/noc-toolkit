<?php
/** Painel de relatórios (web/index.php) — "Gerar PDF" (Chromium headless, download) e o que o relatório executivo também usa: pasta temporária e erros. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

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
