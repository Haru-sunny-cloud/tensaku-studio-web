"""リンクで開ける版を `web/dist` に作る: .venv/bin/python web/build.py

画面・作業役・Python のプログラムだけを入れる。案件（data/）・見本（samples/）・PDF・運用の決まりの文書（engine/rules）は入れない。
"""
import ast
import hashlib
import os
import re
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "dist"
TOOLS = ROOT / "engine" / "legacy_tools"
STARTS = ("答案のページを組む", "続きのページを組む", "まとめた形", "得点を出す", "赤入れ部品", "読めない字", "読み取りの材料を作る")
# 人と塾の名前は、道具の説明と自己テストにだけ出てくる。人に配る写しからは外す
NAMES = {}
nfc = lambda text: unicodedata.normalize("NFC", text)


def without_names(data: bytes) -> bytes:
    text = data.decode("utf-8")
    for name, other in NAMES.items():
        text = text.replace(name, other)
    return text.encode("utf-8")


def needed() -> dict[str, Path]:
    """組版に要る道具だけを、読み込みのつながりから集める。"""
    files = {nfc(p.stem): p for p in TOOLS.glob("*.py")}
    found, queue = {}, [nfc(n) for n in STARTS]
    while queue:
        name = queue.pop()
        if name in found or name not in files:
            continue
        found[name] = files[name]
        for node in ast.walk(ast.parse(files[name].read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                queue += [nfc(a.name) for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                queue.append(nfc(node.module))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"[^/\s]+\.py", node.value):
                queue.append(nfc(node.value[:-3]))
    return found


def program() -> dict[str, bytes]:
    """配る Python のプログラム一式（置き場所 → 中身）。"""
    entries: dict[str, bytes] = {}
    for path in sorted((ROOT / "backend" / "app").rglob("*.py")):
        entries[f"backend/{nfc(str(path.relative_to(ROOT / 'backend')))}"] = path.read_bytes()
    for name, path in needed().items():
        entries[f"engine/legacy_tools/{name}.py"] = without_names(path.read_bytes())
    for path in sorted((TOOLS / "assets").rglob("*")):
        if path.is_file() and not path.name.startswith("."):
            entries[f"engine/legacy_tools/{nfc(str(path.relative_to(TOOLS)))}"] = path.read_bytes()
    # 点の計算と組版が読む表だけ。ほかの決まりの文書は、配る物に入れない
    for name in ("表現の表.json", "赤入れの部分.json"):
        entries[f"engine/rules/規則/{name}"] = without_names((ROOT / "engine" / "rules" / "規則" / name).read_bytes())
    for name in ("runtime.py", "reading.py"):
        entries[f"web/{name}"] = (ROOT / "web" / name).read_bytes()
    entries["model/letters.txt"] = (ROOT / "web" / "model" / "letters.txt").read_bytes()
    with zipfile.ZipFile(next((ROOT / "web" / "lib").glob("python_multipart-*.whl"))) as wheel:
        entries.update({f"lib/{n}": wheel.read(n) for n in wheel.namelist()})
    return entries


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    entries = program()
    version = hashlib.sha256(b"".join(k.encode() + v for k, v in sorted(entries.items())) + (ROOT / "web/worker.js").read_bytes()).hexdigest()[:12]
    subprocess.run(["npx", "vite", "build", "--base", "./", "--outDir", str(OUT), "--emptyOutDir", "--logLevel", "error"],
                   cwd=ROOT / "frontend", check=True, env=os.environ | {"VITE_WEB": version})
    # リンクを知っている人だけが使う物なので、検索には載せない
    index = OUT / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("<title>", '<meta name="robots" content="noindex, nofollow" />\n    <title>', 1), encoding="utf-8")
    with zipfile.ZipFile(OUT / "app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(entries.items()):
            z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
    for name in ("worker.js", "ocr.js", "sw.js", "model/rec.onnx"):
        shutil.copy(ROOT / "web" / name, OUT / Path(name).name)
    # 書体の条件の文は、配る写しごとに付ける決まり
    shutil.copy(ROOT / "frontend" / "LICENSES_FONTS.txt", OUT)
    (OUT / ".nojekyll").touch()
    print(version, f"{sum(p.stat().st_size for p in OUT.rglob('*') if p.is_file()) / 1e6:.1f}MB", "道具:", " ".join(sorted(needed())))


if __name__ == "__main__":
    main()
