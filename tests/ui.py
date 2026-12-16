"""Opens every tab and settings page of the app, in both languages, with the pretend engine.

python tests/ui.py APP_DIR [path of Chrome]    Without a path it uses Edge, which Windows has.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

bad, errors = [], []
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
    app = subprocess.Popen([sys.executable, str(Path(sys.argv[1]).resolve() / "server.py")], env=dict(os.environ, CAPSHOW_FAKE="1", CAPSHOW_DATA=data))
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(**(dict(executable_path=sys.argv[2]) if len(sys.argv) > 2 else dict(channel="msedge")))
            g = b.new_page(viewport=dict(width=1400, height=860))
            g.on("pageerror", lambda e: errors.append(str(e)))
            g.add_init_script("window.chrome=window.chrome||{};chrome.webview={addEventListener(){},postMessage(){}}")
            for _ in range(40):
                try:
                    g.goto("http://127.0.0.1:8710/")
                    break
                except Exception:
                    time.sleep(0.5)
            for lang in ("pt", "en"):
                time.sleep(2)
                g.evaluate(f"send('ui', {{lang: '{lang}'}})")
                time.sleep(2)
                for tab in g.evaluate("[...document.querySelectorAll('[data-tab]')].map(b => b.dataset.tab)"):
                    g.click(f"[data-tab={tab}]")
                    time.sleep(0.6)
                    if tab == "som":
                        desk = g.evaluate("""[...document.querySelectorAll('#som .strip')].map(s => [s.querySelector('h3').textContent,
                            [...s.querySelectorAll('select')].every(x => x.options.length && x.selectedIndex >= 0), [...s.querySelectorAll('button')].every(x => x.textContent.trim())])""")
                        print(lang, desk, flush=True)
                        if len(desk) != 10 or not all(x[1] and x[2] for x in desk):
                            bad.append(f"desk {lang}")
                for c in ("geral", "entrada", "legendas", "saidas", "linguas", "voz", "evento", "espaco"):
                    g.evaluate(f"category('{c}')")
                    time.sleep(0.4)
                    if len(g.inner_text("#settings")) < 40:
                        bad.append(f"settings {c} {lang}")
            b.close()
    finally:
        app.kill()
        app.wait()
bad += errors
print("problems:", bad)
sys.exit(bool(bad))
