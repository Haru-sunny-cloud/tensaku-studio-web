#!/usr/bin/env python3
"""某資料集の索引が元の資料と合っているかを確かめる（D-012）。

1. 写したページファイル（資料/某資料集/）の SHA256 が、索引を作ったときと同じか（変わっていたら作り直す）。
2. 索引の全項目について、その見出しが、そのページファイルのその行に本当にあるか。
3. 項目数が、ページファイルの見出しの数（ページ区切りと表題を除く）と同じか。
4. 「資料＋話題＋ページ」で1つに決まらない項目の数（同じページに同じ見出しが2回）。

使い方: python3 道具/索引を確かめる.py [索引のフォルダ]
ほかのプログラムからは 出典を確かめる() を使う（赤入れの出典の検査）。
"""
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ここ = Path(__file__).resolve().parent.parent
既定の索引 = ここ / "資料" / "索引"
ページ区切り = re.compile(r"^#+ 原本(通し|PDF) p\.")
見出し = re.compile(r"^#{2,6} (.+)$")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def 読む(索引: Path = 既定の索引) -> tuple[dict, dict[str, list[dict]]]:
    全体 = json.loads((索引 / "索引.json").read_text(encoding="utf-8"))
    項目 = {}
    for 情報 in 全体["資料"]:
        with open(索引 / f"{情報['資料ID']}.jsonl", encoding="utf-8") as f:
            項目[情報["資料ID"]] = [json.loads(l) for l in f if l.strip()]
    return 全体, 項目


def _頁(s: str) -> int:
    return int(re.search(r"(\d+)", s).group(1))


ページの頭 = re.compile(r"^(# |## 原本|［ヘッダー|（ヘッダー|［フッター)")


def 話題の本文(資料ID: str, 話題: str, 索引: Path = 既定の索引) -> dict | None:
    """話題の始め（見出しの行）から次の見出しの手前までを、ページをまたいで返す（D-034）。
    返り値: {"話題", "ページ": [(ページ, [行…])…], "前の話題", "次の話題"}。ページの頭（資料名・ページ番号・ヘッダー）は除く。
    ページの終わりは索引の「終わり」ではなく、次の見出しの行で切る（終わりのページは次の話題で始まることがある）。"""
    全体, 項目 = 読む(索引)
    if 資料ID not in 項目:
        return None
    話題 = unicodedata.normalize("NFC", 話題).strip()
    並び = sorted(項目[資料ID], key=lambda e: (_頁(e["ページ"]), e["行"]))
    i = next((k for k, e in enumerate(並び) if 話題 in (e["話題"], e["元"])), None)
    if i is None:
        return None
    e = 並び[i]
    始め = (_頁(e["ページ"]), e["行"])
    次 = next((x for x in 並び[i + 1:] if (_頁(x["ページ"]), x["行"]) > 始め and x["話題"] != e["話題"]), None)
    終わり = (_頁(次["ページ"]), 次["行"]) if 次 else (_頁(e["終わり"]), 10 ** 6)
    前 = next((x for x in reversed(並び[:i]) if x["話題"] != e["話題"]), None)
    元 = next(ここ / x["元の場所"] for x in 全体["資料"] if x["資料ID"] == 資料ID)
    頁たち = []
    for n in range(始め[0], 終わり[0] + 1):
        名 = f"source_pages/page_{n:03d}.md"
        f = 元 / 名
        if not f.exists():
            continue
        行 = f.read_text(encoding="utf-8").splitlines()
        a = 始め[1] - 1 if n == 始め[0] else 0
        b = 終わり[1] - 1 if n == 終わり[0] else len(行)
        中 = [l for l in 行[a:b] if not ページの頭.match(l)]
        if any(l.strip() for l in 中):
            頁たち.append((名, 中))
    return {"話題": e["話題"], "ページ": 頁たち, "前の話題": 前["話題"] if 前 and 前.get("上") == e.get("上") else None,
            "次の話題": 次["話題"] if 次 and 次.get("上") == e.get("上") else None}


def 出典を確かめる(資料ID: str, 話題: str, ページ: str, 索引: Path = 既定の索引) -> str | None:
    """赤入れの出典 {資料, 話題, ページ} が索引にあるか。なければ理由を返す（あれば None）。

    話題は索引の「話題」か「元」と一致すればよい。ページは話題の始まりから終わり（次の見出しのページ）までのどれか。
    """
    _, 項目 = 読む(索引)
    if 資料ID not in 項目:
        return f"資料 {資料ID} は索引にない"
    話題 = unicodedata.normalize("NFC", 話題).strip()
    候補 = [e for e in 項目[資料ID] if 話題 in (e["話題"], e["元"]) or (e.get("語") and 話題 == e["語"])]
    if not 候補:
        return f"話題「{話題}」は {資料ID} の索引にない"
    n = lambda s: int(re.search(r"(\d+)", s).group(1))
    # 同じページに同じ話題が2回ある項目（見出しと［囲み］）は、どちらでも読むページは同じなので区別しない
    if any(n(e["ページ"]) <= n(ページ) <= n(e["終わり"]) for e in 候補):
        return None
    return f"話題「{話題}」は {', '.join(e['ページ'] for e in 候補)} にあり、{ページ} ではない"


def main() -> int:
    索引 = Path(sys.argv[1]) if len(sys.argv) > 1 else 既定の索引
    全体, 項目 = 読む(索引)
    だめ = []
    for 情報 in 全体["資料"]:
        ID = 情報["資料ID"]
        d = ここ / 情報["元の場所"]
        if not d.is_dir():
            だめ.append(f"{ID}: 元の場所がない {d}")
            continue
        変わった = [name for name, s in 情報["ページSHA256"].items() if _sha(d / "source_pages" / name) != s]
        増えた = sorted({p.name for p in (d / "source_pages").glob("page_*.md")} - set(情報["ページSHA256"]))
        if 変わった or 増えた:
            だめ.append(f"{ID}: ページファイルが変わった {len(変わった)}・増えた {len(増えた)} → 作り直す")
        # 2. 各項目の見出しがその行にある
        キャッシュ: dict[str, list[str]] = {}
        合わない = 0
        for e in 項目[ID]:
            p = d / e["ページ"]
            if e["ページ"] not in キャッシュ:
                キャッシュ[e["ページ"]] = unicodedata.normalize("NFC", p.read_text(encoding="utf-8")).splitlines() if p.exists() else []
            行 = キャッシュ[e["ページ"]]
            m = 見出し.match(行[e["行"] - 1]) if 0 < e["行"] <= len(行) else None
            if not m or m.group(1).strip() != e["元"]:
                合わない += 1
        if 合わない:
            だめ.append(f"{ID}: 見出しがその行にない項目 {合わない}")
        # 3. 項目数＝見出しの数
        数 = 0
        for p in sorted((d / "source_pages").glob("page_*.md")):
            for l in p.read_text(encoding="utf-8").splitlines():
                if 見出し.match(l) and not ページ区切り.match(l):
                    数 += 1
        if 数 != len(項目[ID]):
            だめ.append(f"{ID}: 項目数 {len(項目[ID])} とページの見出しの数 {数} が違う")
        # 4. 1つに決まらない項目
        重複 = sum(v for v in Counter((e["話題"], e["ページ"]) for e in 項目[ID]).values() if v > 1)
        print(f"{ID}: {len(項目[ID])} 項目・見出しの数 {数}・その行にない {合わない}・同じページに同じ話題 {重複}")
    for x in だめ:
        print("だめ:", x)
    print("合格" if not だめ else "不合格")
    return 1 if だめ else 0


if __name__ == "__main__":
    sys.exit(main())
