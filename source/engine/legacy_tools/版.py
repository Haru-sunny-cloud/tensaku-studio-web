#!/usr/bin/env python3
"""運用の版（前の版・今の版・新しい版）を選ぶ（D-408）。くわしくは 道具/手順/版の戻し方.md。

使い方:
  python3 道具/版.py                              今の設定の版と、選べる3つを並べる（本人が「戻して」と言ったら、まずこれを見て、どの版か尋ねる）
  python3 道具/版.py 選ぶ <版>                    これからの案件の版を変える（道具/設定.json）
  python3 道具/版.py 選ぶ <版> 案件/<今回>        進んでいる案件の版だけを変える（AI が確定した読み取りは控えへ動かし、本人の確認からやり直しになる）
  python3 道具/版.py 手順 <01〜06>                新しい版の案件で読む分だけの手順書。畳んだ行は番号つきの頭だけ
  python3 道具/版.py 手順 <01〜06> <行の番号|語>  畳んだ行・「落ちたとき」の表から、その行（語のある行）だけを全部出す
  python3 道具/版.py --試す
"""
import json
import re
import sys
import tempfile
import time
from pathlib import Path

ここ = Path(__file__).resolve().parent.parent
設定のファイル = ここ / "道具" / "設定.json"
新 = "新しい版"
版たち = {
    "前の版": {"読み取り": "本人が確認画面で確認（1回目と /二回目）", "赤入れの量": "今までの量", "説明の場所": "答案の上は短い指摘だけ。くわしい説明は後ろの続きのページ",
             "返却の形": "今の形"},
    "今の版": {"読み取り": "本人が確認画面で確認（1回目と /二回目）", "赤入れの量": "今までの量", "説明の場所": "答案のすぐ下（入らない分だけ後ろ）",
             "返却の形": "まとめた形"},
    新: {"読み取り": "AI が1回読み直す。本人は「判読できない」減点だけ見る", "赤入れの量": "短め（今までの約6割）", "説明の場所": "答案のすぐ下（入らない分だけ後ろ）",
        "返却の形": "まとめた形"},
}
書き方 = "短め"   # 新しい版の 赤入れ.json の「書き方」
AIの印 = "AI が読み直して確定（本人は見ていない・D-408）"


def 読む(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def 書く(p: Path, d) -> None:
    t = Path(p).with_name(Path(p).name + ".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    t.replace(p)


def 設定の版(p: Path | None = None) -> str:
    v = 読む(p or 設定のファイル).get("版", "今の版")
    if v not in 版たち:
        raise ValueError(f"道具/設定.json の版「{v}」は {'・'.join(版たち)} のどれでもない")
    return v


def 案件の版(案件: Path) -> str | None:
    """案件/<今回>/版.json の版（受付が書く）。なければ None（D-408 の前の案件・写し。本人の確認がある物として扱う）。"""
    p = Path(案件) / "版.json"
    if not p.exists():
        return None
    v = 読む(p).get("版")
    if v not in 版たち:
        raise ValueError(f"{p} の版「{v}」は {'・'.join(版たち)} のどれでもない")
    return v


def 案件に付ける(案件: Path, 版: str | None = None) -> str:
    """受付が呼ぶ。もう版があれば変えない（途中で設定が変わっても、その案件は始めた版のまま）。"""
    今 = 案件の版(案件)
    if 今 is None:
        今 = 版 or 設定の版()
        書く(Path(案件) / "版.json", {"説明": "この案件の版（D-408）。変えるのは 道具/版.py だけ", "版": 今, "付けた時刻": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return 今


def 新しい版か(案件: Path) -> bool:
    return 案件の版(案件) == 新


def 答案の案件(答案: Path) -> Path:
    return Path(答案).resolve().parent.parent


def 確認のだめ(記: dict, 案件: Path) -> str | None:
    """AI が確定した記録を、新しい版でない案件で使っていれば止めの文（本人の確認の代わりにならない）。"""
    if "AIで確定" in 記 and not 新しい版か(案件):
        return f"AI が確定した読み取り（本人は見ていない）で、この案件は「{案件の版(案件) or '版の記録なし'}」。確認画面で本人の確認が要る（道具/手順/版の戻し方.md）"
    return None


def 設定を選ぶ(版: str, p: Path | None = None) -> None:
    if 版 not in 版たち:
        raise ValueError(f"版は {'・'.join(版たち)} のどれか（「{版}」はない）")
    p = p or 設定のファイル
    d = 読む(p)
    d["版"], d["返却の形"] = 版, 版たち[版]["返却の形"]
    書く(p, d)


def 案件を変える(版: str, 案件: Path) -> list[str]:
    """進んでいる案件の版を変える。新しい版から戻すときは、AI が確定した物を 作業/補助/AIの確定_<時刻>/ へ動かす（消さない）。"""
    if 版 not in 版たち:
        raise ValueError(f"版は {'・'.join(版たち)} のどれか（「{版}」はない）")
    案件 = Path(案件).resolve()
    if not (案件 / "案件.json").exists():
        raise ValueError(f"{案件} は受け付けた案件でない")
    if (案件 / "提出").exists():
        raise ValueError("提出の物ができている案件の版は変えない（提出済みの添削は変えない）")
    出 = []
    if 版 != 新:
        時 = time.strftime("%Y%m%d_%H%M%S")
        for 記p, 名たち in [(p, ("読み取り.json", "確認_読み取り.json", "採点.json", "採点の記録.json", "得点.json", "赤入れ.json", "赤入れの記録.json"))
                         for p in sorted(案件.glob("答案/*/確認_読み取り.json"))] + \
                        [(p, ("資料読み取り.json", "確認_資料.json")) for p in sorted(案件.glob("課題/*/確認_資料.json"))]:
            if "AIで確定" not in 読む(記p):
                continue
            先 = 記p.parent / "作業" / "補助" / f"AIの確定_{時}"
            先.mkdir(parents=True)
            動 = [n for n in 名たち if (記p.parent / n).exists()]
            for n in 動:
                (記p.parent / n).rename(先 / n)
            出.append(f"{記p.parent.name}: {'・'.join(動)} を {先.relative_to(案件)} へ（確認画面で本人の確認からやり直す）")
    d = 読む(案件 / "版.json") if (案件 / "版.json").exists() else {}
    d.setdefault("前の版の記録", []).append({"版": d.get("版"), "変えた時刻": time.strftime("%Y-%m-%dT%H:%M:%S")})
    書く(案件 / "版.json", {**d, "版": 版})
    return 出


# ---------- 新しい版で読む分だけの手順書 ----------
手順書 = {"01": "01_受付.md", "02": "02_読み取り.md", "03": "03_基準.md", "04": "04_採点.md", "05": "05_赤入れ.md", "06": "06_位置と組版.md"}
# 全部出す節（見出しの字・手順の番号）。ほかの行は頭だけ畳む。見出しごと出さない節は 出さない に書く
全部出す = {
    "01": {"守ること": "*", "手順": "*"},
    "02": {"守ること": "*", "A.": ["1", "2", "3", "4", "5", "6", "7", "8"], "B.": "*"},
    "03": {"守ること": "*", "手順": ["0", "1", "2", "3", "4", "5", "6", "6l", "7", "8", "9", "9b", "10", "11", "11a"]},
    "04": {"守ること": "*", "手順": ["1", "2", "3", "3k", "3l", "4", "5", "6", "7", "8"]},
    "05": {"守ること": "*", "手順": ["2", "3", "3e", "6a", "6b", "7", "8", "8b", "8c", "9"]},
    "06": {"手順": ["1", "2", "3", "4", "6", "7"]},
}
出さない = {"01": ["落ちたとき"], "02": ["C.", "C-2", "D.", "落ちたとき"], "03": ["落ちたとき", "本人に見せる物"], "04": ["落ちたとき"], "05": ["落ちたとき"], "06": ["止まるとき"]}
新しい版で替わる = {"02": ["6b"], "04": ["9"], "05": ["1", "3c", "3d", "4", "5", "6", "10"], "06": ["0", "2a", "5"]}   # 新しい版.md が替わりに言う（畳んだ頭も出さない）
長い行 = 420   # 全部出す節でも、箇条の下の行（形ごとの細かい話）がこれより長ければ畳む


def 手順の行(工程: str) -> list[tuple[int, str, str]]:
    """[(行の番号, 全部|畳む|なし, 文)]"""
    if 工程 not in 手順書:
        raise ValueError(f"工程は {'・'.join(手順書)} のどれか")
    出, 節, 番, 隠す = [], "", None, False
    for n, l in enumerate((ここ / "道具" / "手順" / 手順書[工程]).read_text(encoding="utf-8").split("\n"), 1):
        m = re.match(r"(#+)\s*(.*)", l)
        if m:
            番 = None
            if len(m.group(1)) > 1:
                節 = m.group(2)
                隠す = any(節.startswith(x) for x in 出さない.get(工程, []))
            出.append((n, "なし" if 隠す else "全部", l))
            continue
        if (m := re.match(r"(\d+[0-9a-z]*)\. ", l)):
            番 = m.group(1)
        if 隠す or 番 in 新しい版で替わる.get(工程, []):
            出.append((n, "なし", l))
            continue
        決 = next((v for k, v in 全部出す[工程].items() if 節.startswith(k)), "*" if not 節 else [])
        全 = 決 == "*" or 番 in 決
        if 全 and re.match(r"\s+- ", l) and len(l) > 長い行:
            全 = False
        出.append((n, "全部" if 全 or not l.strip() else "畳む", l))
    return 出


def 手順を出す(工程: str, 探す: str | None = None) -> str:
    行 = 手順の行(工程)
    if 探す is not None:
        当 = [(n, l) for n, _, l in 行 if (str(n) == 探す if 探す.isdigit() else 探す in l)]
        return "\n".join(f"{n}: {l}" for n, l in 当) or f"「{探す}」の行はない"
    頭 = [f"（{手順書[工程]} のうち、新しい版の案件で読む分。頭だけの行は、今の答案・講座がその形のときだけ `python3 道具/版.py 手順 {工程} <行の番号>` で読む。"
         f"止まったら `python3 道具/版.py 手順 {工程} <止めの文の語>`）"]
    空 = False
    for n, 扱, l in 行:
        if 扱 == "なし" or (not l.strip() and 空):
            continue
        空 = not l.strip()
        頭.append(l if 扱 == "全部" else f"〔{n}〕{l.strip()[:70]}…")
    return "\n".join(頭)


def 並べる() -> str:
    今 = 設定の版()
    出 = [f"これからの案件の版: {今}", ""]
    for 名, v in 版たち.items():
        出.append(f"- {名}{'（今の設定）' if 名 == 今 else ''}: 読み取り＝{v['読み取り']}／赤入れ＝{v['赤入れの量']}／説明＝{v['説明の場所']}")
    return "\n".join(出 + ["", "本人が「戻して」「前に戻して」「版を変えて」と言ったら、推し量らずに、この3つを見せてどれにするか尋ねる（道具/手順/版の戻し方.md）"])


def 試す() -> int:
    だめ = []

    def 見る(名, 当):
        print(f"  {'○' if 当 else '×'} {名}")
        当 or だめ.append(名)

    def 断る(名, f, 語):
        try:
            f()
            見る(名, False)
        except ValueError as e:
            見る(名, 語 in str(e))
    with tempfile.TemporaryDirectory() as t:
        設 = Path(t) / "設定.json"
        書く(設, {"返却の形": "まとめた形", "添削者の姓": "作り話"})
        見る("版のない前の設定は 今の版", 設定の版(設) == "今の版")
        for v in list(版たち) * 2:
            設定を選ぶ(v, 設)
            d = 読む(設)
            見る(f"{v} を選ぶと返却の形も変わり、ほかは残る", 設定の版(設) == v and d["返却の形"] == 版たち[v]["返却の形"] and d["添削者の姓"] == "作り話")
        断る("ない版は断る", lambda: 設定を選ぶ("古い版", 設), "どれか")
        案 = Path(t) / "2026-01-01_作り話"
        (案 / "答案" / "答案01").mkdir(parents=True)
        (案 / "課題" / "英語_作り話_01").mkdir(parents=True)
        書く(案 / "案件.json", {})
        AI = {"AIで確定": AIの印}
        見る("版の記録のない案件では AI の確定を認めない", bool(確認のだめ(AI, 案)) and not 確認のだめ({}, 案))
        案件に付ける(案, 新)
        見る("新しい版の案件では認める・付けた版は後の設定で変わらない", not 確認のだめ(AI, 案) and 案件に付ける(案, "前の版") == 新)
        a, k = 案 / "答案" / "答案01", 案 / "課題" / "英語_作り話_01"
        書く(a / "読み取り.json", {}); 書く(a / "確認_読み取り.json", AI); 書く(a / "採点.json", {}); 書く(a / "読み取り_下書き.json", {})
        書く(k / "資料読み取り.json", {}); 書く(k / "確認_資料.json", {"本人": 1}); 書く(k / "基準.json", {})
        出 = 案件を変える("前の版", 案)
        見る("途中で戻すと AI の確定だけ控えへ動き、本人の確定・下書き・基準は残る", len(出) == 1 and not (a / "読み取り.json").exists() and not (a / "採点.json").exists()
           and (a / "読み取り_下書き.json").exists() and (k / "確認_資料.json").exists() and (k / "基準.json").exists() and len(list(a.glob("作業/補助/AIの確定_*/*"))) == 3)
        見る("案件の版が変わった", 案件の版(案) == "前の版")
        (案 / "提出").mkdir()
        断る("提出の物ができた案件は断る", lambda: 案件を変える(新, 案), "提出")
    with tempfile.TemporaryDirectory() as t:   # 関門: 本人の2回目は、新しい版の案件だけ通る
        sys.path.insert(0, str(ここ / "道具" / "確認画面"))
        import 二回目
        for v, 通る in (("前の版", False), ("今の版", False), (None, False), (新, True)):
            案 = Path(t) / f"2026-01-01_{v}"
            (案 / "答案" / "答案01").mkdir(parents=True)
            v and 案件に付ける(案, v)
            見る(f"2回目の確認: {v or '版の記録なし'} は{'なしで通る' if 通る else '止まる'}", (not 二回目.確かめる(案)) == 通る)
    見る("今の設定が読める", 設定の版() in 版たち and 読む(設定のファイル)["返却の形"] == 版たち[設定の版()]["返却の形"])
    for k in 手順書:
        文, 元 = 手順を出す(k), (ここ / "道具" / "手順" / 手順書[k]).read_text(encoding="utf-8")
        節 = [x for x in list(全部出す[k]) + 出さない.get(k, []) if not re.search(r"^#+ " + re.escape(x), 元, re.M)]
        番 = [x for v in 全部出す[k].values() if v != "*" for x in v] + 新しい版で替わる.get(k, [])
        ない = [x for x in 番 if not re.search(rf"^{x}\. ", 元, re.M)]
        見る(f"手順 {k}: 書いた節と番号が手順書にある・短くなる（{len(元)} → {len(文)} 字）{節 or ''}{ない or ''}", not 節 and not ない and len(文) < len(元))
    見る("畳んだ行を番号で全部出せる", all(手順を出す("03", str(n)) == f"{n}: {l}" for n, 扱, l in 手順の行("03") if 扱 == "畳む"))
    print("合格" if not だめ else f"落ちた {len(だめ)}")
    return 1 if だめ else 0


def main() -> int:
    a = sys.argv[1:]
    try:
        if a == ["--試す"]:
            return 試す()
        if not a:
            print(並べる())
        elif a[0] == "手順" and len(a) in (2, 3):
            print(手順を出す(*a[1:]))
        elif a[0] == "選ぶ" and len(a) == 2:
            設定を選ぶ(a[1])
            print(並べる())
        elif a[0] == "選ぶ" and len(a) == 3:
            for x in 案件を変える(a[1], Path(a[2])):
                print(x)
            print(f"{Path(a[2]).name} の版: {a[1]}（これからの案件の版は {設定の版()} のまま）")
        else:
            print(__doc__)
            return 2
    except ValueError as e:
        print("止める:", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
