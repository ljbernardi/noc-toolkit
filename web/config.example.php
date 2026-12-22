<?php
// Copie para web/config.php e ajuste. Alternativa: variáveis de ambiente no pool do PHP-FPM
// (env[NOC_REPORTS_DIR] = /opt/noc-toolkit/reports).
// Os caminhos têm como padrão a própria instalação (a pasta acima de web/): só descomente se forem outros.
return [
    // 'reports_dir' => '/opt/noc-toolkit/reports', // padrão: <instalação>/reports (mesma de general.output_dir)
    // 'title'     => 'Provedor — CGR',               // padrão: general.organization · general.department do settings.yaml
    // 'logo'      => 'config/logo.png',              // padrão: general.logo do settings.yaml (relativo à instalação)
    // 'favicon'   => 'config/favicon.png',           // ícone da aba; padrão: general.favicon, senão o logotipo
    // 'language'  => 'en',                           // idioma do painel (pt_BR, en); padrão: general.language do settings.yaml
    'timezone'    => 'America/Sao_Paulo',
    'max_files'   => 3000,                           // relatórios listados (os mais recentes)
    'theme'       => 'auto',                         // tema padrão: auto (sistema) | light | dark — o botão prevalece
    'tv_refresh'  => 120,                            // modo TV (?tv=1): recarrega a cada N segundos
    'pdf_generate' => false,                         // botão "Gerar PDF" (abre processo no servidor: ligue só com acesso restrito no nginx)
    // 'pdf_browser' => '/usr/bin/google-chrome-stable', // padrão: chromium/google-chrome .deb antes do snap
    'exec_generate' => false,                         // botão "Gerar relatório executivo" (ver README, painel web)
    // 'toolkit_dir' => '/opt/noc-toolkit',          // padrão: a instalação (acima de web/) ou a acima de reports_dir
    // 'toolkit_bin' => '/opt/noc-toolkit/.venv/bin/noc-toolkit',
];
