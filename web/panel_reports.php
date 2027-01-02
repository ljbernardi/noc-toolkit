<?php
/** Painel de relatórios (web/index.php) — leitura da pasta de relatórios. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}

/**
 * Scripts que podem rodar num relatório: os dos modelos do toolkit, pelo SHA-256 (a lista do painel Python, com as versões
 * antigas). Sem a lista (só a pasta web/ copiada para outro servidor), nenhum script roda: o relatório abre, sem os botões.
 */
function report_script_src(): string
{
    $list = (string)@file_get_contents(toolkit_pkg('web') . '/report_script_hashes.txt');
    preg_match_all('/^sha256-[A-Za-z0-9+\/=]{44}$/m', $list, $m);
    return $m[0] ? "'" . implode("' '", $m[0]) . "'" : "'none'";
}

/** Caminho seguro de um relatório: só nome simples (.html/.json) dentro da pasta. */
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
