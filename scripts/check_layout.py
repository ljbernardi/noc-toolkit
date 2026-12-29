#!/usr/bin/env python3
"""Conferência de layout: nenhuma página do painel (nem relatório) pode estourar a largura da tela.

Monta uma instalação de demonstração temporária (inventário de exemplo, relatórios --demo de todos os módulos e o
executivo, um alerta de host key), sobe o painel em 127.0.0.1, entra como administrador e percorre **todas** as
páginas alcançáveis pelos links (página nova entra sozinha), nas larguras pedidas. Em cada página, no celular, abre
também o menu ☰ e a lista de tags. Falha se a página rolar para o lado ou se algum elemento visível passar da borda
(tabelas e quadros que rolam por dentro são permitidos).

    pip install playwright && python -m playwright install chromium
    python scripts/check_layout.py                     # 360x740 e 3840x2160 (o que a CI roda)
    python scripts/check_layout.py --sizes 360x740,1280x720,1920x1080,3840x2160 --shots /tmp/layout
    python scripts/check_layout.py --browser /usr/bin/google-chrome

Saída 0 = ok; 1 = página estourando (lista página, largura e elementos; com --shots, uma captura de cada).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

USER, PASSWORD = "conferente", "Tela-Larga-2026-ok"
# links que não são páginas (arquivo, ação ou saída)
SKIP = re.compile(r"(/sair|/logout|/baixar|/exportar|/modelo/|/static/|/favicon|\.pdf$|\.csv(\?|$)|\.json$|\.txt$|[?&]txt=|[?&]download|"
                  r"/apagar|/pdf$)")
CHECK = """() => {
  const W = document.documentElement.clientWidth, bad = [];
  for (const el of document.querySelectorAll('body *')) {
    if (el.offsetParent === null || el.closest('details:not([open])') || el.closest('pre')) continue;
    // conteúdo que rola dentro do próprio quadro é permitido
    let p = el.parentElement, inside = false;
    while (p && p !== document.body) {
      const cs = getComputedStyle(p);
      if (/(auto|scroll)/.test(cs.overflowX) || (p.tagName === 'TABLE' && cs.display === 'block')) { inside = true; break; }
      p = p.parentElement;
    }
    if (inside) continue;
    const r = el.getBoundingClientRect();
    // texto que vaza da caixa (número grande, palavra longa): a caixa cabe, o conteúdo não
    const textRight = el instanceof HTMLElement && getComputedStyle(el).overflowX === 'visible' && el.clientWidth > 0 && !el.children.length
      ? r.left + el.scrollWidth : 0;
    if (r.width > 0 && (r.right > W + 1 || textRight > W + 1)) {
      const cls = (el.className && el.className.baseVal === undefined) ? '.' + String(el.className).trim().split(/\\s+/).join('.') : '';
      bad.push(el.tagName.toLowerCase() + cls + ' até ' + Math.round(Math.max(r.right, textRight)) + 'px');
    }
  }
  return {sw: document.documentElement.scrollWidth, W, bad: bad.slice(0, 6)};
}"""


def build_install(tmp: Path) -> None:
    for d in ("config", "inventory", "logs", "state", "reports"):
        (tmp / d).mkdir()
    s = (ROOT / "config/settings.example.yaml").read_text(encoding="utf-8")
    s = s.replace("\nweb:", "\nweb:\n  require_2fa_admin: false", 1) if "\nweb:" in s \
        else s + "\nweb:\n  require_2fa_admin: false\n"
    import yaml
    conf = yaml.safe_load(s)
    conf["web"]["rate_limit"] = {"enabled": False}      # o percurso passa do limite e conferiria a página de erro 429
    (tmp / "config/settings.yaml").write_text(yaml.safe_dump(conf, allow_unicode=True), encoding="utf-8")
    shutil.copy2(ROOT / "inventory/devices.example.yaml", tmp / "inventory/devices.yaml")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp)}
    mods = ["bgp", "ospf-mpls", "system", "environment", "gpon", "bng", "cgnat"]
    for m in mods:
        subprocess.run([sys.executable, "-m", "noc_toolkit", m, "--demo", "-q", "--output-dir", str(tmp / "reports")],
                       cwd=tmp, env=env, capture_output=True, check=False)
    subprocess.run([sys.executable, "-m", "noc_toolkit", "executive-report", "--output-dir", str(tmp / "reports")],
                   cwd=tmp, env=env, capture_output=True, check=False)
    # um alerta de host key (faixa vermelha e contador no menu)
    import paramiko

    from noc_toolkit.core import hostkeys
    from noc_toolkit.core.inventory import load_inventory
    dev = load_inventory(tmp / "inventory/devices.yaml")[0]
    hostkeys.record_mismatch(tmp / "state", dev, paramiko.ECDSAKey.generate(), paramiko.ECDSAKey.generate())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", default="360x740,3840x2160", help="larguras×alturas separadas por vírgula")
    ap.add_argument("--browser", help="executável do Chrome/Chromium (padrão: o do Playwright)")
    ap.add_argument("--shots", help="pasta para salvar a captura de cada página com problema")
    ap.add_argument("--max-pages", type=int, default=150)
    args = ap.parse_args()
    sizes = [tuple(int(x) for x in s.lower().split("x")) for s in args.sizes.split(",") if s]

    tmp = Path(tempfile.mkdtemp(prefix="noc-layout-"))
    # o known_hosts da demonstração fica no HOME temporário; os navegadores do Playwright continuam no HOME real
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright"))
    os.environ["HOME"] = str(tmp)
    build_install(tmp)
    from werkzeug.serving import make_server

    from noc_toolkit.web.app import create_app
    app = create_app(tmp, Path("config/settings.yaml"), Path("inventory/devices.yaml"))
    app.extensions["noc"]["users"].add(USER, PASSWORD, "admin")
    # IA de faz de conta, para o ícone aparecer: o endereço recusa a conexão e nada sai desta máquina
    from noc_toolkit.web import aiclient
    from noc_toolkit.web.aistore import AIStore
    aiclient.URLS = {p: "http://127.0.0.1:9" for p in aiclient.URLS}
    AIStore(tmp / "state").set_key("system", "claude", "chave-de-demonstracao", {"name": USER, "role": "admin"}, reports=True)
    srv = make_server("127.0.0.1", 0, app)
    base = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    from playwright.sync_api import sync_playwright
    shots = Path(args.shots) if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=args.browser or None, args=["--no-sandbox", "--no-proxy-server", "--disable-dev-shm-usage"])
        pg = b.new_page(locale="pt-BR")   # a conferência da prévia procura o texto em português

        def check(w: int, h: int, path: str, tag: str = "") -> None:
            r = pg.evaluate(CHECK)
            if r["sw"] > r["W"] + 1 or r["bad"]:
                name = f"{w}x{h} {path}{tag}"
                problems.append(f"{name}: página {r['sw']}px > tela {r['W']}px — {'; '.join(r['bad']) or 'rolagem lateral'}")
                if shots:
                    pg.screenshot(path=str(shots / (re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") + ".png")),
                                  full_page=True)

        for w, h in sizes:                                                   # tela de login, sem sessão
            pg.set_viewport_size({"width": w, "height": h})
            pg.goto(base + "/login")
            check(w, h, "/login")
            # login com senha errada: a tela de erro também tem que caber — e sem menu nenhum
            pg.fill("input[name=user]", "ninguem")
            pg.fill("input[name=password]", "senha-errada")
            pg.click("button")
            pg.wait_for_load_state()
            check(w, h, "/login", " (senha errada)")
            if pg.locator("#mainnav, .navtoggle, .menu-btn").count():
                problems.append(f"{w}x{h} /login (senha errada): menus aparecem sem a pessoa ter entrado")
        pg.goto(base + "/login")
        pg.fill("input[name=user]", USER)
        pg.fill("input[name=password]", PASSWORD)
        pg.click("button")

        # descobre as páginas pelos links (o que for novo no painel entra sozinho)
        seen: list[str] = []
        queue = ["/", "/?tv=1"]
        while queue and len(seen) < args.max_pages:
            path = queue.pop(0)
            if path in seen:
                continue
            seen.append(path)
            resp = pg.goto(base + path)
            if not resp or resp.status >= 400 or "text/html" not in (resp.headers.get("content-type") or ""):
                seen.pop()
                continue
            for href in pg.eval_on_selector_all("a[href]", "els => els.map(e => e.getAttribute('href'))"):
                u = urlparse(urljoin(base + path, href))
                if u.netloc != urlparse(base).netloc or SKIP.search(u.path + ("?" + u.query if u.query else "")):
                    continue
                q = u.path + (f"?{u.query}" if u.query and not u.query.startswith(("q=", "tag=", "page=")) else "")
                if q not in seen and q not in queue:
                    queue.append(q)
        if os.environ.get("LAYOUT_LIST"):
            print("\n".join(seen))
        print(f"{len(seen)} página(s) descobertas; larguras: {', '.join(f'{w}x{h}' for w, h in sizes)}")

        for w, h in sizes:
            pg.set_viewport_size({"width": w, "height": h})
            for path in seen:
                pg.goto(base + path)
                check(w, h, path)
                if pg.locator(".navtoggle").count() and pg.locator(".navtoggle").first.is_visible():
                    pg.locator(".navtoggle").first.click()
                    check(w, h, path, " (menu ☰ aberto)")
                    pg.locator(".navtoggle").first.click()
                tag = pg.locator(".tagdd summary")
                if tag.count() and tag.first.is_visible():
                    tag.first.click()
                    check(w, h, path, " (lista de tags aberta)")
            # páginas que só aparecem depois de um envio: prévia da importação (mapeamento de colunas, tags novas)
            pg.goto(base + "/equipamentos/importar")
            pg.set_input_files("input[name=file]", str(ROOT / "inventory/devices.example.csv"))
            pg.locator("form[enctype] button").first.click()
            pg.wait_for_load_state()
            if "linha(s) válidas" not in pg.content():
                problems.append(f"{w}x{h} /equipamentos/importar: a prévia da importação não abriu")
            check(w, h, "/equipamentos/importar", " (prévia)")
            pg.goto(base + "/")
            pg.locator("#aichat-btn").click()                                # IA sem resposta: aviso com botões
            pg.wait_for_selector("#aichat .ai-n button")
            check(w, h, "/", " (chat com IA aberto)")
            pg.locator("#aichat .ai-x").click()                              # ele fica aberto ao trocar de tela
        b.close()
    srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    if problems:
        print(f"\n{len(problems)} problema(s) de layout:")
        for x in problems:
            print("  - " + x)
        return 1
    print("Layout OK: nenhuma página estoura a tela.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
