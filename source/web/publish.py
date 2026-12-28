"""公開の置き場に出す一式を作る: .venv/bin/python web/publish.py <出す先の空のフォルダ>

いちばん上がそのままページになり、`source/` に、もとのプログラムを置く（PyMuPDF の許諾 AGPL-3.0 のため）。
"""
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import build  # noqa: E402

README = """# Tensaku Studio（リンク版）

答案PDFをなぞって、点と文を書くだけの赤入れツールです。Mac でも Windows でも、リンクを開くだけで使えます。

- 新しい Chrome・Edge・Safari で開いてください。初めて開く時は、読み込みに少し時間がかかります。
- 答案はどこにも送りません。添削は、開いたブラウザの中だけに保存されます。
- 別のパソコンや別のブラウザとは共有されません。閲覧データを消すと添削も消えるので、終わった物はPDFで書き出してください。

`source/` は、もとのプログラムです（`source/web/build.py` で組み立てます。読み取りの型 `rec.onnx` は、いちばん上の物を `source/web/model/` に置いてください）。
使っている物の許諾は `source/web/NOTICE.md` にあります。全体の許諾は AGPL-3.0 です。
"""


def main(out: Path) -> None:
    assert out.is_dir() and not [p for p in out.iterdir() if p.name != ".git"], "空のフォルダを指定してください"
    build.main()
    shutil.copytree(build.OUT, out, dirs_exist_ok=True)
    for name, data in build.program().items():
        if name.startswith(("backend/", "engine/")):
            path = out / "source" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    listed = subprocess.run(["git", "ls-files", "-z", "frontend", "web"], cwd=build.ROOT, check=True, capture_output=True).stdout.decode()
    for name in filter(None, listed.split("\0")):
        if name.endswith(".onnx"):
            continue
        path = out / "source" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (build.ROOT / name).read_bytes()
        path.write_bytes(data)
    build_file = out / "source" / "web" / "build.py"        # 置き換える名前そのものも、公開の側には残さない
    build_file.write_text("\n".join("NAMES = {}" if line.startswith("NAMES = {") else line
                                    for line in build_file.read_text(encoding="utf-8").split("\n")), encoding="utf-8")
    (out / "README.md").write_text(README, encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
