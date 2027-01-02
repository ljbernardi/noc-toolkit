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
 *
 * Este arquivo lê a configuração e decide o que responder; o resto está em panel_*.php, na mesma pasta.
 */
declare(strict_types=1);

const VERSION = '1.28.3';
const NOC_PANEL = true;
/** O resto do painel, em web/panel_<nome>.php, ao lado deste arquivo. O scripts/check_panel.sh confere esta lista. */
const PANEL_PARTS = ['text', 'settings', 'reports', 'pdf', 'executive', 'page', 'style', 'script'];
$missing = array_filter(PANEL_PARTS, fn($p) => !is_readable(__DIR__ . "/panel_$p.php"));
if ($missing) {
    http_response_code(500);
    header('Content-Type: text/plain; charset=utf-8');
    exit('Painel incompleto: falta (ou o PHP não lê) web/panel_' . implode('.php, web/panel_', $missing)
        . ".php. Copie a pasta web/ inteira da mesma versão do index.php.\n");
}
foreach (['text', 'settings', 'reports', 'pdf', 'executive'] as $p) {
    require __DIR__ . "/panel_$p.php";
}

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

// ------------------------------------------------- "Gerar relatório executivo" (noc-toolkit executive-report)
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

require __DIR__ . '/panel_page.php';
