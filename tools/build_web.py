"""Build the hosted version of CognIAQ into dist/ (plain static files, no server needed).

    python tools/build_web.py            build
    vercel deploy dist --prod            publish

The page is the same frontend.  The Python gateway and the virtual ESP32 are zipped and run
in the visitor's browser by Pyodide, which is copied into the build so nothing loads from a CDN.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
VENDOR = os.path.join(ROOT, "web", "pyodide")
PYODIDE = "314.0.8"
RUNTIME = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
PY_FILES = ["cogniaq/__init__.py", "cogniaq/config.py", "cogniaq/labeling.py", "cogniaq/snn.py", "cogniaq/sensors.py",
            "cogniaq/rules.py", "cogniaq/decision.py", "cogniaq/closed_loop.py", "cogniaq/agent.py", "cogniaq/room.py",
            "cogniaq/environments.py", "cogniaq/environment_data.json", "cogniaq/hub.py", "model/artifacts/model_card.json", "model/artifacts/snn_weights.json"]
DOWNLOADS = ["wokwi/sketch.ino", "wokwi/diagram.json", "wokwi/libraries.txt",
             "firmware/cogniaq_esp32/snn_model.h", "firmware/cogniaq_esp32/cogniaq_core.h"]


def p(*a):
    return os.path.join(ROOT, *a)


def fetch_runtime():
    if all(os.path.exists(os.path.join(VENDOR, f)) for f in RUNTIME):
        return
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("npm is needed once, to download the Pyodide runtime")
    tmp = p("web", "_npm")
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(VENDOR, exist_ok=True)
    subprocess.run([npm, "pack", f"pyodide@{PYODIDE}", "--cache", "cache"], cwd=tmp, check=True, capture_output=True)
    import tarfile
    with tarfile.open(os.path.join(tmp, f"pyodide-{PYODIDE}.tgz")) as tar:
        names = {os.path.basename(m.name): m for m in tar.getmembers() if m.name.count("/") == 1}
        for f in RUNTIME:
            with tar.extractfile(names[f]) as src, open(os.path.join(VENDOR, f), "wb") as out:
                shutil.copyfileobj(src, out)
    shutil.rmtree(tmp)


def main():
    fetch_runtime()
    keep = os.path.join(DIST, ".vercel")           # project link made by the Vercel CLI
    os.makedirs(DIST, exist_ok=True)
    for name in os.listdir(DIST):
        full = os.path.join(DIST, name)
        if full == keep:
            continue
        shutil.rmtree(full) if os.path.isdir(full) else os.remove(full)
    shutil.copytree(p("frontend"), DIST, dirs_exist_ok=True)

    html = open(p("frontend", "index.html"), encoding="utf-8").read()
    assert '<html lang="en">' in html
    with open(os.path.join(DIST, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html.replace('<html lang="en">', '<html lang="en" data-mode="hosted">'))

    shutil.copy(p("web", "worker.js"), DIST)
    shutil.copytree(VENDOR, os.path.join(DIST, "py"))
    with zipfile.ZipFile(os.path.join(DIST, "py", "cogniaq.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for f in PY_FILES:
            z.write(p(*f.split("/")), f)
        z.write(p("simulator", "virtual_node.py"), "simulator/virtual_node.py")
        z.write(p("simulator", "oled.py"), "simulator/oled.py")
        z.write(p("web", "browser.py"), "browser.py")
    os.makedirs(os.path.join(DIST, "api", "firmware"))
    for f in DOWNLOADS:
        shutil.copy(p(*f.split("/")), os.path.join(DIST, "api", "firmware"))

    cfg = {"$schema": "https://openapi.vercel.sh/vercel.json", "framework": None, "buildCommand": None,
           "installCommand": None, "outputDirectory": ".",
           "headers": [
               {"source": "/(.*)", "headers": [
                   {"key": "X-Content-Type-Options", "value": "nosniff"},
                   {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                   {"key": "X-Frame-Options", "value": "SAMEORIGIN"}]},
               {"source": "/py/(pyodide.*|python_stdlib.zip)", "headers": [
                   {"key": "Cache-Control", "value": "public, max-age=604800"}]}]}
    with open(os.path.join(DIST, "vercel.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(DIST) for f in fs)
    print(f"dist/ ready, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
