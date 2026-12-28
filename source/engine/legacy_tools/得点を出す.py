#!/usr/bin/env python3
"""基準.json ＋ 採点.json → 得点.json（工程5・プログラムだけが書く。段階2 項目1・2026-11-15）。

点の表示は `資料/規則/表現の表.json` の「選び方」の 点数 から取る（教科ごと。表にない教科・結果は止める）。
小計の数え方（設計 §4・D-031）:
  加点・一致 … 得た項目の点の和
  減点       … 満点 − 引いた点の和。引いた点の和は 減点の上限（なければ満点）で止める
採点の決まり（結果と方式・裁量の点・判定の抜けと重複）に反する採点からは得点を作らない。

使い方:
  python3 道具/得点を出す.py <答案フォルダ> [--基準 <基準.json>]
      答案フォルダの 採点.json を読み、得点.json を書く。
      基準.json は --基準 か、答案フォルダの 基準.json か、案件の 課題/<課題ID>/基準.json（設計 §2）。
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ここ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ここ / "道具"))
import 読めない字  # noqa: E402
表現の表 = json.loads((ここ / "資料" / "規則" / "表現の表.json").read_text(encoding="utf-8"))

方式ごとの結果 = {
    "加点": {"得た", "得ていない", "裁量"},
    "一致": {"得た", "得ていない", "裁量"},
    "減点": {"減点", "減点なし", "当てはまらない", "裁量"},
}


幅も照らす = True   # D-225（切ると「２～３点減点」「１点ずつ減点」の許容の点を照らさない）
少なくともを見る = True   # D-221（切ると「少なくとも２点減点」の許容が2点ちょうどしか通らない）


class 止める(Exception):
    def __init__(self, 決まり: str, 中身: str):
        super().__init__(f"{決まり}: {中身}")
        self.決まり, self.中身 = 決まり, 中身


def SHA(パス: Path) -> str:
    return hashlib.sha256(Path(パス).read_bytes()).hexdigest()


def 道具の版() -> str:
    try:
        return subprocess.run(["git", "-C", str(ここ), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip() or "不明"
    except Exception:
        return "不明"


def 点数の形(教科: str) -> dict[str, str]:
    """表現の表の「選び方」から 結果 → 点数の形（例「＋0/{配点}」）。対象の種類が違っても形は同じでなければ止める。"""
    形: dict[str, str] = {}
    for 行 in 表現の表["選び方"]:
        if 行["教科"] != 教科 or "止める" in 行:
            continue
        前 = 形.setdefault(行["結果"], 行["点数"])
        if 前 != 行["点数"]:
            raise 止める("教科の表", f"{教科}・{行['結果']} の点数の形が対象で違う（{前} と {行['点数']}）")
    if not 形:
        raise 止める("教科の表", f"表現の表に {教科} の選び方がない（その教科を始めるときに足す）")
    return 形


def 表示を作る(形: dict[str, str], 結果: str, 点: int, 配点: int) -> str:
    if 結果 not in 形:
        raise 止める("教科の表", f"表現の表に結果「{結果}」の点数がない")
    return 形[結果].replace("{点}", str(点)).replace("{配点}", str(配点))


def 項目の一覧(基準: dict) -> dict[str, tuple[dict, dict]]:
    """項目ID → (設問, 項目)。"""
    out = {}
    for 設 in 基準["設問"]:
        for 項 in 設["項目"]:
            out[項["項目ID"]] = (設, 項)
    return out


def 採点の決まり(基準: dict, 採点: dict) -> list[tuple[str, str]]:
    """結果と方式・裁量の点・判定の抜けと重複・知らない項目（R-49）。(決まり, 中身) の一覧。"""
    誤り = []
    一覧 = 項目の一覧(基準)
    見た: dict[str, int] = {}
    for 判 in 採点["判定"]:
        i = 判["項目ID"]
        見た[i] = 見た.get(i, 0) + 1
        if i not in 一覧:
            誤り.append(("知らない項目", f"{i} は基準にない"))
            continue
        設, 項 = 一覧[i]
        if 判.get("引用なし") == "空欄":
            if 判["結果"] != "得ていない":
                誤り.append(("結果と方式", f"{i}: 白紙（引用なし: 空欄）の結果は方式によらず「得ていない」（{判['結果']}）"))
        elif 判["結果"] not in 方式ごとの結果[設["方式"]]:
            誤り.append(("結果と方式", f"{i}: 方式「{設['方式']}」の設問で結果「{判['結果']}」は使えない"))
        if 判["結果"] == "裁量":
            if not 0 <= 判.get("点", -1) <= 項["点"]:
                誤り.append(("裁量の点", f"{i}: 裁量の点 {判.get('点')} が 0〜{項['点']} の外"))
        elif "点" in 判:
            誤り.append(("点は裁量だけ", f"{i}: 結果「{判['結果']}」に点を書いている（点はプログラムが出す）"))
    for i, n in 見た.items():
        if n > 1:
            誤り.append(("判定の重複", f"{i} を {n} 回判定している"))
    for i in 一覧:
        if i not in 見た:
            誤り.append(("判定の抜け", f"{i} を判定していない（R-49）"))
    for 設 in 基準["設問"]:
        ID = {k["項目ID"] for k in 設["項目"]}
        空 = {判["項目ID"] for 判 in 採点["判定"] if 判["項目ID"] in ID and 判.get("引用なし") == "空欄"}
        if 空 and len(空) != len(設["項目"]):
            # 区分の白紙（A-11）: 長文読解でカッコの欄は書いたが和訳の欄が白紙など。区分の項目を丸ごと「得ていない・引用なし: 空欄」にした所だけよい
            区 = {}
            for k in 設["項目"]:
                区.setdefault(k.get("区分"), []).append(k["項目ID"] in 空)
            if not 設.get("区分") or any(any(v) and not all(v) for v in 区.values()):
                誤り.append(("空欄の判定", f"{設['設問ID']}: 白紙なら全部の項目（区分のある設問で欄の1つだけが白紙なら、その区分の全部の項目）を「得ていない・引用なし: 空欄」にする（{len(空)}/{len(設['項目'])}）"))
    誤り += 追加の決まり(基準, 採点)
    if 段階を見る:
        誤り += 段階の決まり(基準, 採点)
    if 区分をまたぐ組を見る:
        誤り += 区分をまたぐ組の決まり(基準, 採点)
    return 誤り


段階を見る = True   # D-120（段階法）。試しでは False にして、直しを外すと落ちることを見る
区分をまたぐ組を見る = True   # D-296。試しでは False にして、直しを外すと判定のずれが通ることを見る


def 区分をまたぐ組(設: dict) -> list[list[dict]]:
    """区分をまたぐ減点（手順書 03 の 11d の③・D-296）: 減点の設問で、同じ根拠の文字列の項目が2つ以上・どれも別の区分・点の和が根拠の「－N点」の N の組。
    採点基準の「－６点」が区分の満点 4 を越えるとき、その語のある区分に 4・隣の区分に 2 の2項目に分けて写す。採点では一緒に判定する。"""
    import re
    import unicodedata
    if 設.get("方式") != "減点" or not 設.get("区分"):
        return []
    区 = {k["区分ID"] for k in 設["区分"]}
    群: dict[str, list[dict]] = {}
    for k in 設["項目"]:
        if isinstance(k.get("根拠"), dict) and k.get("区分") in 区:
            群.setdefault(k["根拠"]["文字列"], []).append(k)
    out = []
    for g, ks in 群.items():
        数 = re.findall(r"[-－−ー]([0-9]+)点", re.sub(r"\s", "", unicodedata.normalize("NFKC", g)))
        if len(ks) >= 2 and len({k["区分"] for k in ks}) == len(ks) and 数 and sum(k["点"] for k in ks) == int(数[-1]):
            out.append(ks)
    return out


def 区分をまたぐ組の決まり(基準: dict, 採点: dict) -> list[tuple[str, str]]:
    """D-296: 区分をまたぐ減点の組は一緒に判定する（片方だけ「減点」だと、採点基準の「－N点」の一部だけを引き、点が黙って高く出る）。
    白紙の区分（引用なし: 空欄）の項目は数えない（区分の小計は0）。"""
    誤り = []
    判 = {x["項目ID"]: x for x in 採点["判定"]}
    for 設 in 基準["設問"]:
        for ks in 区分をまたぐ組(設):
            結 = {("減点" if 判[k["項目ID"]]["結果"] in ("減点", "裁量") else "引かない") for k in ks if k["項目ID"] in 判 and 判[k["項目ID"]].get("引用なし") != "空欄"}
            if len(結) > 1:
                誤り.append(("区分をまたぐ減点", f"{設['設問ID']}: 同じ根拠の項目 {'・'.join(k['項目ID'] for k in ks)} は1つの「－{sum(k['点'] for k in ks)}点」を区分に分けた物なので、判定をそろえる（全部「減点」か全部「減点なし／当てはまらない」・手順書 04・03 の 11d の③）"))
    return 誤り


def 段階の決まり(基準: dict, 採点: dict) -> list[tuple[str, str]]:
    """段階法の区分（基準の区分の 段階・D-120）: 区分の小計が段階の並びのどれか。段階の区分に追加の減点を書かない。"""
    誤り = []
    判定 = {判["項目ID"]: 判 for 判 in 採点["判定"]}
    for 設 in 基準["設問"]:
        for 区 in 設.get("区分", []):
            if "段階" not in 区:
                continue
            for 追 in 採点.get("追加の減点", []):
                if 追["設問ID"] == 設["設問ID"] and 追.get("区分") == 区["区分ID"]:
                    誤り.append(("段階", f"{追['追加ID']}: 段階の区分 {区['区分ID']} に追加の減点（段階の判定の項目1つで点を決める）"))
            for 項 in [k for k in 設["項目"] if k.get("区分") == 区["区分ID"]]:
                判 = 判定.get(項["項目ID"])
                if not 判 or 判.get("引用なし") == "空欄":
                    continue
                引く = {"減点": 項["点"], "減点なし": 0, "当てはまらない": 0}.get(判["結果"], 判.get("点", 0))
                if 区["満点"] - 引く not in 区["段階"]:
                    誤り.append(("段階", f"{項['項目ID']}: 区分 {区['区分ID']} の小計 {区['満点'] - 引く} が段階 {区['段階']} にない（裁量の点は 区分の満点 − 選んだ段階）"))
    return 誤り


字数は設問から引く = True   # D-113（⑮）。試しでは False にして、直しを外すと落ちることを見る
_空白 = re.compile(r"[\s\u3000]")


def 字数を数える(行たち: list[str]) -> tuple[int, list[str]]:
    """確定した読み取りの行の字数（D-113・⑮）。空白（半角・全角）は数えず、ほかは1字1マス（句読点・英数字も1字。
    マス目の読み取りは1マスを1字に写す決まり）。読めない字の印は1字に数え、印の一覧を返す（字数が決まらない＝印にする）。"""
    文 = "".join(行たち)
    印たち = 読めない字.残り(文)
    文 = 読めない字.印の形.sub("□", 文)
    return len(_空白.sub("", 文)), 印たち


_語の区切り = re.compile(r"[“”\"]")
_語の印 = re.compile(r"[A-Za-z0-9]")


def 語数を数える(行たち: list[str]) -> tuple[int, list[str]]:
    """確定した読み取りの行の語数（D-162・ハイパー英作文の不具合メモ 2）。空白で切った片のうち英字か数字を含む物を1語
    （don't・non-smoking・his/her は1語）。“ ” と " も区切り（“Shogatsu”is は2語・解答例に刷られた語数 13 個と合う）。
    行の終わりが「英字-」なら次の行とつなぐ（2行に分けた語も複合語も1語）。読めない字の印の一覧も返す（語数が決まらない＝印）。"""
    文 = ""
    for 行 in 行たち:
        if re.search(r"[A-Za-z]-\s*$", 文):
            文 = 文.rstrip() + 行.lstrip()
        else:
            文 += " " + 行
    印たち = 読めない字.残り(文)
    片 = _語の区切り.sub(" ", 読めない字.印の形.sub(" □ ", 文)).split()
    return sum(1 for w in 片 if _語の印.search(w)), 印たち


def 語数に当たる(語数: dict, n: int) -> bool:
    """基準の項目の 語数（D-162）: 語数 n が 当たる のどれかの範囲（両端を含む）に入るか。"""
    return any(k.get("下限", 0) <= n <= k.get("上限", n) for k in 語数["当たる"])


def 字数の範囲(文: str) -> dict[str, set[int]]:
    """字数の決まりの文から、点の付く字数の下限・上限（両端を含む）を読む（D-232）。{"下限": {..}, "上限": {..}}（読めなければ空）。
    「A字以上B字以内」「A～B字」「N字以内」は中の数。「A字以下，B字以上は0点・減点・全得点なし・得点を与えない」は外の数（下限 A+1・上限 B-1）。
    「N字に満たない」「N字未満」は下限 N、「N字を超える」は上限 N。"""
    import unicodedata
    s = re.sub(r"[\s・／/]", "", unicodedata.normalize("NFKC", 文)).replace("〜", "~").replace("～", "~").replace("–", "~")
    出 = {"下限": set(), "上限": set()}
    def 取る(型, 下, 上):
        nonlocal s
        for m in list(re.finditer(型, s)):
            if 下 is not None:
                出["下限"].add(int(m[下[0]]) + 下[1])
            if 上 is not None:
                出["上限"].add(int(m[上[0]]) + 上[1])
        s = re.sub(型, "＿", s)
    for m in list(re.finditer(r"([0-9]+)字以下[^0-9。.]{0,6}([0-9]+)字以上", s)):   # 外の数
        if int(m[1]) < int(m[2]):
            出["下限"].add(int(m[1]) + 1); 出["上限"].add(int(m[2]) - 1)
            s = s.replace(m[0], "＿")
    取る(r"([0-9]+)字以上([0-9]+)字以[内下]", (1, 0), (2, 0))
    取る(r"([0-9]+)字?[~]([0-9]+)字", (1, 0), (2, 0))
    取る(r"([0-9]+)字以内", None, (1, 0))
    取る(r"([0-9]+)字(?:に満たない|未満)", (1, 0), None)
    取る(r"([0-9]+)字を?(?:超|越|こえ)", None, (1, 0))
    罰 = r"[^。.]{0,14}?(?:減点|0点|得点なし|得点を?与えない|[-−－][0-9]+点)"
    取る(r"([0-9]+)字以下(?=" + 罰 + ")", (1, 1), None)
    取る(r"([0-9]+)字以上(?=" + 罰 + ")", None, (1, -1))
    取る(r"([0-9]+)字以下", None, (1, 0))
    取る(r"([0-9]+)字以上", (1, 0), None)
    return 出


def 許容の最大(文字列: str) -> int | None:
    """許容の根拠の「（最大でも－10点まで）」「（最大－18 点）」から、1か所ごとの減点の合計の上限（D-232）。"""
    import unicodedata
    m = re.search(r"最大(?:でも|で|は)?\s*[-−－‐]?\s*([0-9]+)\s*点", unicodedata.normalize("NFKC", 文字列))
    return int(m[1]) if m else None


区分の和が越える = True   # D-233。試しでは False にして、直しを外すと満点を越えることを見る
許容の最大を見る = True   # D-232。試しでは False にして、直しを外すと上限を越えて引くことを見る
外れたら0点も見る = True   # D-230。試しでは False にして、直しを外すと照らさないことを見る


def 字数の減点(字数: dict, n: int, 満点: int | None = None) -> int:
    """基準の 字数（下限・上限・1字ごと）から、字数 n の減点。外れたら 0点（D-230・一橋大の形）は、範囲を外れれば設問の満点。"""
    if 字数.get("外れたら") == "0点" and 外れたら0点も見る:
        return 満点 if not 字数.get("下限", 0) <= n <= 字数.get("上限", n) else 0
    if isinstance(字数.get("外れたら"), int):   # 「字数超過：10点減点」（定額・D-232）
        return 字数["外れたら"] if not 字数.get("下限", 0) <= n <= 字数.get("上限", n) else 0
    if "1字ごと" not in 字数:
        return 0
    return 字数["1字ごと"] * max(0, 字数.get("下限", 0) - n, n - 字数.get("上限", n))


def 追加の決まり(基準: dict, 採点: dict) -> list[tuple[str, str]]:
    """追加の減点（基準の項目にない誤り・D-039）: 減点の設問だけ・区分の有無・点の範囲・ID。"""
    誤り = []
    設問 = {s["設問ID"]: s for s in 基準["設問"]}
    項目ID = set(項目の一覧(基準))
    空 = 白紙の設問(基準, 採点)
    見た = set()
    for 追 in 採点.get("追加の減点", []):
        i, 設問ID = 追["追加ID"], 追["設問ID"]
        if i in 見た or i in 項目ID:
            誤り.append(("追加の減点", f"{i}: ID が重なっている"))
        見た.add(i)
        if not i.startswith(設問ID + "-追"):
            誤り.append(("追加の減点", f"{i}: ID は <設問ID>-追<番号>（設問 {設問ID}）"))
        設 = 設問.get(設問ID)
        if 設 is None:
            誤り.append(("追加の減点", f"{i}: 設問 {設問ID} が基準にない"))
            continue
        if 設["方式"] != "減点":
            誤り.append(("追加の減点", f"{i}: 追加の減点は減点の設問だけ（{設問ID} は {設['方式']}）"))
        if 設問ID in 空:
            誤り.append(("追加の減点", f"{i}: 白紙の設問 {設問ID} に追加の減点（白紙は方式によらず0点・D-031）"))
        if (設問ID, 追.get("区分")) in 白紙の区分(基準, 採点):
            誤り.append(("追加の減点", f"{i}: 白紙の区分 {追.get('区分')} に追加の減点（白紙の区分は0点・A-11）"))
        区 = {k["区分ID"]: k for k in 設.get("区分", [])}
        if "許容" in 追:   # 採点基準の許容（「各−N点」・1か所ごと）による減点（A-12 の ⑩・D-114）: 許容があり、点が根拠の −N と同じ
            許 = 設.get("許容", [])
            if not 0 <= 追["許容"] < len(許):
                誤り.append(("許容", f"{i}: 許容 {追['許容']} が設問 {設問ID} の許容（{len(許)} 個・0から）にない"))
            else:
                根 = 許[追["許容"]].get("根拠")
                下 = 許容の下限(根["文字列"]) if 少なくともを見る and isinstance(根, dict) else None
                数 = 許容の点(根["文字列"]) if 下 is None and isinstance(根, dict) else None
                if 下 is not None and 追["点"] < 下:   # 「少なくとも２点減点」はそれ以上なら通す（D-221）
                    誤り.append(("許容", f"{i}: 点 {追['点']} が許容の根拠「{根['文字列']}」の少なくとも {下} 点に届かない"))
                幅 = 許容の幅(根["文字列"]) if 幅も照らす and isinstance(根, dict) and 下 is None and 数 is None else None
                if 幅 is not None and not 幅[0] <= 追["点"] <= 幅[1]:   # 「２～３点減点」「－２～３点」「１点ずつ減点」（D-225）
                    誤り.append(("許容", f"{i}: 点 {追['点']} が許容の根拠「{根['文字列']}」の {幅[0]}〜{幅[1]} 点の外"))
                if 数 is not None and 数 != 追["点"]:
                    誤り.append(("許容", f"{i}: 点 {追['点']} が許容の根拠「{根['文字列']}」の {数} 点と違う"))
        if 追.get("字数"):   # 字数の減点（D-113）: 基準に字数があり、区分を書かず、設問の満点まで
            if "字数" not in 設:
                誤り.append(("字数", f"{i}: 設問 {設問ID} の基準に 字数 がないのに字数の減点"))
            if "区分" in 追:
                誤り.append(("字数", f"{i}: 字数の減点は区分を書かない（設問の小計から引く）"))
            if not 1 <= 追["点"] <= 設["満点"]:
                誤り.append(("追加の減点", f"{i}: 点 {追['点']} が 1〜{設['満点']} の外"))
            continue
        if 区:
            if 追.get("区分") not in 区:
                誤り.append(("追加の減点", f"{i}: 区分 {追.get('区分')} が設問 {設問ID} の区分にない"))
                continue
            上 = 区[追["区分"]]["満点"]
        else:
            if "区分" in 追:
                誤り.append(("追加の減点", f"{i}: 設問 {設問ID} に区分がないのに区分を書いている"))
            上 = 設["満点"]
        if not 1 <= 追["点"] <= 上:
            誤り.append(("追加の減点", f"{i}: 点 {追['点']} が 1〜{上} の外"))
    return 誤り


def 許容の幅(文字列: str) -> tuple[int, int] | None:
    """許容の根拠の「２～３点減点」「－２～３点」「１～２点減点する」の幅、「１点ずつ減点する」の (1, 1)。1つに決まるときだけ（D-225）。"""
    import unicodedata
    s = unicodedata.normalize("NFKC", 文字列)
    幅 = re.findall(r"([0-9]+)\s*点?\s*[~〜～]\s*([0-9]+)\s*点", s)
    ずつ = re.findall(r"([0-9]+)\s*点\s*ずつ\s*減点", s)
    if len(幅) == 1 and not ずつ and len(re.findall(r"[0-9]+\s*点", s)) == 1:
        return (int(幅[0][0]), int(幅[0][1]))
    return (int(ずつ[0]), int(ずつ[0])) if len(ずつ) == 1 and not 幅 else None


def 許容の下限(文字列: str) -> int | None:
    """許容の根拠の「少なくとも２点減点とする」「少なくとも２点は減点する」から N（1つだけのときだけ。文に 少なくとも のほかの点があれば None・D-221）。"""
    import unicodedata
    s = unicodedata.normalize("NFKC", 文字列)
    下 = re.findall(r"少なくとも\s*([0-9]+)\s*点(?:は|の)?\s*減点", s)
    return int(下[0]) if len(下) == 1 and len(re.findall(r"[0-9]+\s*点", s)) == 1 else None


def 許容の点(文字列: str) -> int | None:
    """許容の根拠の「各－１点」「：－５点」「６点減点」「６ 点減点」「６点減」「減点５点」（D-134）から N（全角の数字も）。1つだけのときだけ返す
    （なければ・2つ以上なら None）。「２～４点減点」のような幅があれば None（照らさない・D-124）。"""
    import unicodedata
    s = unicodedata.normalize("NFKC", 文字列)
    if 許容の最大を見る:
        s = re.sub(r"最大(?:でも|で|は)?\s*[-−－‐]?\s*[0-9]+\s*点", "", s)   # 合計の上限は1か所の点でない（D-232）
    if re.search(r"[0-9]+\s*点?\s*[~〜～から]+\s*[0-9]+\s*点", s):
        return None
    数 = (re.findall(r"[－\-−‐]\s*([0-9]+)\s*点", s) + re.findall(r"([0-9]+)\s*点\s*(?:の)?\s*減(?:点)?", s)
          + re.findall(r"減点\s*([0-9]+)\s*点", s))   # 「６点減．」「減点５点」も（D-134）
    return int(数[0]) if len(set(数)) == 1 else None


def 白紙の設問(基準: dict, 採点: dict) -> set[str]:
    """全部の項目が 引用なし: 空欄 の設問（方式によらず小計0・D-031）。"""
    空 = {判["項目ID"] for 判 in 採点["判定"] if 判.get("引用なし") == "空欄"}
    return {設["設問ID"] for 設 in 基準["設問"] if all(k["項目ID"] in 空 for k in 設["項目"])}


def 白紙の区分(基準: dict, 採点: dict) -> set[tuple[str, str]]:
    """(設問ID, 区分ID): 区分の項目が全部 引用なし: 空欄 で、設問の全部ではない物（区分の小計0・A-11）。"""
    空 = {判["項目ID"] for 判 in 採点["判定"] if 判.get("引用なし") == "空欄"}
    白紙 = 白紙の設問(基準, 採点)
    out = set()
    for 設 in 基準["設問"]:
        if 設["設問ID"] in 白紙:
            continue
        for 区 in 設.get("区分", []):
            ks = [k for k in 設["項目"] if k.get("区分") == 区["区分ID"]]
            if ks and all(k["項目ID"] in 空 for k in ks):
                out.add((設["設問ID"], 区["区分ID"]))
    return out


def 得点を作る(基準: dict, 採点: dict, 基準のSHA: str, 採点のSHA: str) -> dict:
    誤り = 採点の決まり(基準, 採点)
    if 誤り:
        raise 止める(誤り[0][0], "／".join(f"{k} {v}" for k, v in 誤り))
    形 = 点数の形(基準["教科"])
    判定 = {判["項目ID"]: 判 for 判 in 採点["判定"]}
    警告, 設問 = [], []
    白紙 = 白紙の設問(基準, 採点)
    白区 = 白紙の区分(基準, 採点)
    for 設 in 基準["設問"]:
        項目, 動き, 区分の動き = [], [], []
        区の満点 = {k["区分ID"]: k["満点"] for k in 設.get("区分", [])}
        刷った区 = set()
        for 番, 項 in enumerate(設["項目"]):
            判 = 判定[項["項目ID"]]
            結果, 配点 = 判["結果"], 項["点"]
            裁量 = 結果 == "裁量"
            if 設["設問ID"] in 白紙 and 設["方式"] == "減点":
                # 白紙の減点の設問は「＋0/設問の満点」を1つだけ（表現の表の 空欄×得ていない）
                点, 表示 = 0, (表示を作る(形, "得ていない", 0, 設["満点"]) if 番 == 0 else None)
            elif (設["設問ID"], 項.get("区分")) in 白区:
                # 白紙の区分（A-11）は「＋0/区分の満点」を区分の最初の項目に1つだけ。区分の小計は0
                点, 表示 = 0, (表示を作る(形, "得ていない", 0, 区の満点[項["区分"]]) if 項["区分"] not in 刷った区 else None)
                刷った区.add(項["区分"])
            elif 裁量:
                n = 判["点"]
                if 設["方式"] == "減点":
                    結果に = "減点" if n > 0 else "減点なし"
                    点 = -n
                else:
                    結果に = "得た" if n > 0 else "得ていない"
                    点 = n
                表示 = 表示を作る(形, 結果に, n, 配点)
                段 = next((k for k in 設.get("区分", []) if k["区分ID"] == 項.get("区分") and "段階" in k), None)
                if 段:   # 段階法（D-120）: 選んだ段階で言う
                    警告.append(f"{項['項目ID']}: 段階法で {段['満点'] - n}/{段['満点']}点（段階 {'−'.join(map(str, 段['段階']))}・{表示}。完成PDFの確認で見る）")
                else:
                    警告.append(f"{項['項目ID']}: 裁量で {表示}（R-14。完成PDFの確認で見る）")
            elif 結果 == "得た":
                点, 表示 = 配点, 表示を作る(形, 結果, 配点, 配点)
            elif 結果 == "得ていない":
                点, 表示 = 0, 表示を作る(形, 結果, 配点, 配点)
            elif 結果 == "減点":
                点, 表示 = -配点, 表示を作る(形, 結果, 配点, 配点)
            elif 結果 == "減点なし":
                点, 表示 = 0, 表示を作る(形, 結果, 0, 配点)
            else:  # 当てはまらない
                点, 表示 = 0, None
            動き.append(点)
            項目.append({"項目ID": 項["項目ID"], "結果": 判["結果"], "点": 点, "表示": 表示, "裁量": 裁量})
            区分の動き.append((項.get("区分"), 点))
        許の和 = {}
        for 追 in [x for x in 採点.get("追加の減点", []) if x["設問ID"] == 設["設問ID"]]:   # 基準にない誤り（D-039）
            n = 追["点"]
            許番 = 追.get("許容")
            根 = 設["許容"][許番].get("根拠") if 許番 is not None and 0 <= 許番 < len(設.get("許容", [])) else None
            最 = 許容の最大(根["文字列"]) if 許容の最大を見る and isinstance(根, dict) else None
            止めた = 0
            if 最 is not None:   # 「1か所につき－2点（最大でも－10点まで）」: 書いた順に引き、上限の後は0点（刷るのは「点なし」・D-232）
                残 = max(0, 最 - 許の和.get(許番, 0))
                止めた = n - min(n, 残)
                n = min(n, 残)
                許の和[許番] = 許の和.get(許番, 0) + n
            表示 = 表示を作る(形, "減点", n, n) if n else "点なし"
            if 止めた:
                警告.append(f"{追['追加ID']}: 採点基準の「最大 {最} 点」に達したので {追['点']} 点のうち {止めた} 点は引かない（{表示}）")
                if not n:
                    項目.append({"項目ID": 追["追加ID"], "結果": "裁量", "点": 0, "表示": 表示, "裁量": True})
                    continue
            if 追.get("字数"):   # 字数の減点（D-113）は基準の字数から道具が照らした点（添削者の判断ではない）
                警告.append(f"{追['追加ID']}: 字数の減点 {表示}（基準の字数・道具の数えと照らした）")
            elif "許容" in 追 and 0 <= 追["許容"] < len(設.get("許容", [])):   # 採点基準の許容の「各−N点」（基準にある減点・D-114）
                警告.append(f"{追['追加ID']}: 採点基準の許容（1か所ごと）で {表示}: {追['内容']}")
            else:
                警告.append(f"{追['追加ID']}: 基準にない誤りで {表示}（添削者の判断。完成PDFの確認で見る）: {追['内容']}")
            動き.append(-n)
            区分の動き.append((追.get("区分"), -n))
            項目.append({"項目ID": 追["追加ID"], "結果": "裁量", "点": -n, "表示": 表示, "裁量": True})
        区分 = None
        if 設["設問ID"] in 白紙:
            小計 = 0
        elif 設["方式"] == "減点" and 設.get("区分"):
            区分 = []
            for 区 in 設["区分"]:
                引いた = 区["満点"] if (設["設問ID"], 区["区分ID"]) in 白区 else -sum(n for k, n in 区分の動き if k == 区["区分ID"])
                if 引いた > 区["満点"]:
                    警告.append(f"{設['設問ID']}・{区['名']}: 引いた点 {引いた} を区分の満点 {区['満点']} で止めた（刷った減点の和と小計が合わない）")
                区分.append({"区分ID": 区["区分ID"], "満点": 区["満点"], "引いた": 引いた, "小計": 区["満点"] - min(引いた, 区["満点"])})
            小計 = sum(k["小計"] for k in 区分)
            越 = sum(k["満点"] for k in 区分) - 設["満点"]
            if 区分の和が越える and 越 > 0:   # 解答解説の誤植（区分の点の和が満点を越える・仮で進めた設問・D-233）: 満点から区分ごとの引いた点を引く
                小計 = max(0, 小計 - 越)
                警告.append(f"{設['設問ID']}: 採点基準の区分の満点の和が設問の満点を {越} 越える（原本の誤植）。満点から区分ごとに引いた点を引いた")
            字数で引く = -sum(n for k, n in 区分の動き if k is None) if 字数は設問から引く else 0   # 字数の減点（区分なし・D-113）は区分でなく設問の小計から
            if 字数で引く > 小計 and 字数で引く < 設["満点"]:
                警告.append(f"{設['設問ID']}: 字数の減点 {字数で引く} を小計 {小計} で止めた（刷った減点の和と小計が合わない）")
            小計 -= min(字数で引く, 小計)
        elif 設["方式"] == "減点":
            上限 = 設.get("減点の上限", 設["満点"])
            引いた = -sum(動き)
            if 引いた > 上限 and not any(x["設問ID"] == 設["設問ID"] and x.get("字数") and x["点"] == 設["満点"] for x in 採点.get("追加の減点", [])):   # 字数で0点の設問は内容を点なしで刷る（D-231）ので和は合う
                警告.append(f"{設['設問ID']}: 引いた点 {引いた} を減点の上限 {上限} で止めた")
            小計 = 設["満点"] - min(引いた, 上限)
        else:
            小計 = sum(動き)
        行 = {"設問ID": 設["設問ID"], "方式": 設["方式"], "満点": 設["満点"], "小計": 小計,
             "表示": f"{小計}/{設['満点']}", "項目": 項目}
        if 区分 is not None:
            行["区分"] = 区分
        if (設.get("字数") or {}).get("外れたら") == "0点" and 外れたら0点も見る and 設["設問ID"] not in 白紙:   # 内容の指摘は点なしで刷る（D-231）
            零 = next((x["追加ID"] for x in 採点.get("追加の減点", []) if x["設問ID"] == 設["設問ID"] and x.get("字数") and x["点"] == 設["満点"]), None)
            if 零:
                行["字数の0点"] = 零
        設問.append(行)
    合計 = sum(s["小計"] for s in 設問)
    return {"答案ID": 採点["答案ID"], "課題ID": 採点["課題ID"], "教科": 基準["教科"], "道具": 道具の版(),
            "入力": {"基準": 基準のSHA, "採点": 採点のSHA}, "設問": 設問, "合計": 合計, "満点": 基準["満点"],
            "警告": 警告}


def 基準の場所(答案フォルダ: Path, 指定: str | None, 課題ID: str | None) -> Path:
    if 指定:
        return Path(指定)
    p = 答案フォルダ / "基準.json"
    if p.exists():
        return p
    if 課題ID:
        p = 答案フォルダ.parent.parent / "課題" / 課題ID / "基準.json"
        if p.exists():
            return p
    raise 止める("ファイル", f"基準.json が見つからない（{答案フォルダ}）")


def main() -> int:
    引数 = sys.argv[1:]
    指定 = None
    if "--基準" in 引数:
        i = 引数.index("--基準")
        指定 = 引数[i + 1]
        del 引数[i:i + 2]
    if len(引数) != 1:
        print(__doc__)
        return 2
    フォルダ = Path(引数[0])
    採点のパス = フォルダ / "採点.json"
    採点 = json.loads(採点のパス.read_text(encoding="utf-8"))
    try:
        基準のパス = 基準の場所(フォルダ, 指定, 採点.get("課題ID"))
        基準 = json.loads(基準のパス.read_text(encoding="utf-8"))
        if 採点.get("入力", {}).get("基準") != SHA(基準のパス):
            raise 止める("入力のSHA", "採点.json の入力の基準が今の基準.json と違う（採点が古い）")
        得点 = 得点を作る(基準, 採点, SHA(基準のパス), SHA(採点のパス))
    except 止める as e:
        print("止める", e)
        return 1
    (フォルダ / "得点.json").write_text(json.dumps(得点, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"得点.json を書いた: {得点['合計']}/{得点['満点']}" + (f"（警告 {len(得点['警告'])}）" if 得点["警告"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
