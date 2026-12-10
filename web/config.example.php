<?php
// Copie para web/config.php e ajuste. Alternativa: variáveis de ambiente no pool do PHP-FPM
// (env[NOC_REPORTS_DIR] = /opt/noc-toolkit/reports).
return [
    'reports_dir' => '/opt/noc-toolkit/reports',   // mesma pasta de general.output_dir
    'title'       => 'Vero Internet — CGR',          // texto acima do título
    'timezone'    => 'America/Sao_Paulo',
    'max_files'   => 3000,                           // relatórios listados (os mais recentes)
    'theme'       => 'auto',                         // tema padrão: auto (sistema) | light | dark — o botão prevalece
    'tv_refresh'  => 120,                            // modo TV (?tv=1): recarrega a cada N segundos
    'pdf_generate' => true,                          // botão "Gerar PDF" (precisa do chromium no servidor)
    // 'pdf_browser' => '/usr/bin/chromium',         // padrão: procura chromium/google-chrome
    'exec_generate' => true,                         // botão "Gerar relatório executivo" (ver README, painel web)
    // 'toolkit_dir' => '/opt/noc-toolkit',          // padrão: a pasta acima de reports_dir
    // 'toolkit_bin' => '/opt/noc-toolkit/.venv/bin/noc-toolkit',
];
