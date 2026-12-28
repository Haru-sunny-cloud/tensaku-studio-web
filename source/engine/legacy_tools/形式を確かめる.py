#!/usr/bin/env python3
"""受け渡しファイルの「形」を `道具/形式/<名前>.schema.json` で確かめる（段階2 項目1・2026-11-15）。

形の正本は `道具/形式/`（設計 §4 から移した）。ここでは形（項目の名前・型・選べる値・余分な項目がないこと）だけを見る。
ファイルどうしのつながり（引用の実在・判定の抜け・配点・SHA）は `道具/受け渡しを確かめる.py`。

外の部品を使わないため、JSON Schema の一部だけを自前で読む。使える言葉は 使える言葉 の集合。
それ以外の言葉が形のファイルにあれば、黙って無視せずに止める。

使い方:
  python3 道具/形式を確かめる.py <形の名前> <ファイル.json> [--見本]
      形の名前: 読み取り・資料読み取り・基準・採点・得点・赤入れ・用紙の型
      --見本: 赤入れの見本（資料/規則/赤入れの見本/）用。説明・参考_* を除き、入力・道具・講評がなくてもよい
"""
import copy
import json
import re
import sys
from pathlib import Path

ここ = Path(__file__).resolve().parent.parent
形の場所 = ここ / "道具" / "形式"
形の名前 = ["読み取り", "資料読み取り", "基準", "採点", "得点", "赤入れ", "用紙の型"]

使える言葉 = {
    "$schema", "$id", "$comment", "title", "description", "$defs", "$ref",
    "type", "properties", "required", "additionalProperties", "items", "minItems", "maxItems",
    "enum", "const", "minimum", "maximum", "minLength", "pattern", "oneOf", "allOf", "if", "then",
}
型の確かめ方 = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class 形の誤り(Exception):
    """形のファイルそのものの誤り（知らない言葉など）。"""


def 形を読む(名前: str) -> dict:
    if 名前 not in 形の名前:
        raise 形の誤り(f"形「{名前}」はない（{'・'.join(形の名前)}）")
    return json.loads((形の場所 / f"{名前}.schema.json").read_text(encoding="utf-8"))


def _引く(根: dict, ref: str) -> dict:
    if not ref.startswith("#/$defs/"):
        raise 形の誤り(f"$ref は #/$defs/… だけ: {ref}")
    名 = ref[len("#/$defs/"):]
    if 名 not in 根.get("$defs", {}):
        raise 形の誤り(f"$defs に {名} がない")
    return 根["$defs"][名]


def _見る(v, 形: dict, 根: dict, 場所: str, 誤り: list[str]):
    知らない = set(形) - 使える言葉
    if 知らない:
        raise 形の誤り(f"{場所}: この検査が読めない言葉 {sorted(知らない)}")
    if "$ref" in 形:
        _見る(v, _引く(根, 形["$ref"]), 根, 場所, 誤り)
    if "type" in 形:
        型 = 形["type"] if isinstance(形["type"], list) else [形["type"]]
        if not any(型の確かめ方[t](v) for t in 型):
            誤り.append(f"{場所}: 型が {'/'.join(型)} でない（{type(v).__name__}）")
            return
    if "const" in 形 and v != 形["const"]:
        誤り.append(f"{場所}: {形['const']!r} でなければならない（{v!r}）")
    if "enum" in 形 and v not in 形["enum"]:
        誤り.append(f"{場所}: 選べる値でない {v!r}（{形['enum']}）")
    if isinstance(v, str):
        if "minLength" in 形 and len(v) < 形["minLength"]:
            誤り.append(f"{場所}: 空または短すぎる")
        if "pattern" in 形 and not re.search(形["pattern"], v):
            誤り.append(f"{場所}: 書き方が合わない {v!r}（{形['pattern']}）")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in 形 and v < 形["minimum"]:
            誤り.append(f"{場所}: {v} は {形['minimum']} より小さい")
        if "maximum" in 形 and v > 形["maximum"]:
            誤り.append(f"{場所}: {v} は {形['maximum']} より大きい")
    if isinstance(v, list):
        if "minItems" in 形 and len(v) < 形["minItems"]:
            誤り.append(f"{場所}: 数が {形['minItems']} より少ない")
        if "maxItems" in 形 and len(v) > 形["maxItems"]:
            誤り.append(f"{場所}: 数が {形['maxItems']} より多い")
        if "items" in 形:
            for i, x in enumerate(v):
                _見る(x, 形["items"], 根, f"{場所}[{i}]", 誤り)
    if isinstance(v, dict):
        for k in 形.get("required", []):
            if k not in v:
                誤り.append(f"{場所}: 「{k}」がない")
        性質 = 形.get("properties", {})
        for k, x in v.items():
            if k in 性質:
                _見る(x, 性質[k], 根, f"{場所}.{k}", 誤り)
            elif "additionalProperties" in 形:
                追 = 形["additionalProperties"]
                if 追 is False:
                    誤り.append(f"{場所}: 決まりにない項目「{k}」")
                elif isinstance(追, dict):
                    _見る(x, 追, 根, f"{場所}.{k}", 誤り)
    if "allOf" in 形:
        for 子 in 形["allOf"]:
            _見る(v, 子, 根, 場所, 誤り)
    if "oneOf" in 形:
        合う = []
        for i, 子 in enumerate(形["oneOf"]):
            e: list[str] = []
            _見る(v, 子, 根, 場所, e)
            if not e:
                合う.append(i)
        if len(合う) != 1:
            名 = [子.get("title", str(i)) for i, 子 in enumerate(形["oneOf"])]
            誤り.append(f"{場所}: 形の候補（{'・'.join(名)}）のちょうど1つに合わない（合ったのは {len(合う)}）")
    if "if" in 形:
        e = []
        _見る(v, 形["if"], 根, 場所, e)
        if not e and "then" in 形:
            _見る(v, 形["then"], 根, 場所, 誤り)


def 見本用にする(形: dict) -> dict:
    """赤入れの見本は説明のための作り話なので、入力・道具・講評がなくてもよい。本番の形は緩めない。"""
    形 = copy.deepcopy(形)
    形["required"] = [k for k in 形["required"] if k not in ("入力", "道具", "講評")]
    形["properties"]["講評"] = {"oneOf": [形["properties"]["講評"], {"title": "なし", "type": "null"}]}
    return 形


def 確かめる(名前: str, データ, 見本: bool = False) -> list[str]:
    形 = 形を読む(名前)
    if 見本:
        if 名前 != "赤入れ":
            raise 形の誤り("--見本 は赤入れだけ")
        形 = 見本用にする(形)
        データ = {k: v for k, v in データ.items() if k != "説明" and not k.startswith("参考_")}
    誤り: list[str] = []
    _見る(データ, 形, 形, 名前, 誤り)
    return 誤り


def main() -> int:
    引数 = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(引数) != 2:
        print(__doc__)
        return 2
    名前, パス = 引数
    誤り = 確かめる(名前, json.loads(Path(パス).read_text(encoding="utf-8")), "--見本" in sys.argv)
    for e in 誤り:
        print("止める", e)
    print("形: 合格" if not 誤り else f"形: 不合格 {len(誤り)}件")
    return 1 if 誤り else 0


if __name__ == "__main__":
    sys.exit(main())
