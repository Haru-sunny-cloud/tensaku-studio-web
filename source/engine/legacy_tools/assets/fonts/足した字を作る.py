"""3 つ目の字体のファイル（NotoSansJP-Medium-足した字.ttf）を作る（D-182）。ふだんは使わない（作った物を置いてある）。

元: Noto Sans JP Medium（公式 https://github.com/notofonts/noto-cjk の Sans/SubsetOTF/JP/NotoSansJP-Medium.otf・OFL・NotoSansJP-OFL.txt）。
- 残す字: 元にあって Zen Maru Gothic Medium にも Inter Medium にもない字だけ（字の一覧は 道具 の python で fitz から作り、--字 で渡す）。
- 形: CFF の字形を TrueType の字形（2次の曲線）に直す。MuPDF（fitz）は CFF の字体を PDF の中で絞れず、そのままだと返却PDF が 4MB を越えるため。
- 名: OFL の「予約された名前」はないので Noto Sans JP の名のまま（中身を減らしただけ）。

使い方（fontTools が要る。道具の python には入れない。作業の場所に venv を作って入れる）:
  python3 -m venv <作業>/ftv && <作業>/ftv/bin/pip install fonttools==4.55.3
  （字の一覧の作り方は NotoSansJP-足した字-作り方.md）
  <作業>/ftv/bin/python 足した字を作る.py NotoSansJP-Medium.otf <作業>/u.txt NotoSansJP-Medium-足した字.ttf
"""
import sys

from fontTools import subset
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable


def CFFをTrueTypeに(f: TTFont):
    order = f.getGlyphOrder()
    gs = f.getGlyphSet()
    glyf = newTable("glyf")
    glyf.glyphOrder = order
    glyf.glyphs = {}
    for name in order:
        pen = TTGlyphPen(gs)
        gs[name].draw(Cu2QuPen(pen, max_err=1.0, reverse_direction=True))
        glyf[name] = pen.glyph()
    f["glyf"] = glyf
    f["loca"] = newTable("loca")
    del f["CFF "]
    if "VORG" in f:
        del f["VORG"]
    maxp = f["maxp"]
    maxp.tableVersion = 0x00010000
    for k in ("maxZones", "maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs",
              "maxStackElements", "maxSizeOfInstructions", "maxComponentElements"):
        setattr(maxp, k, 0)
    maxp.maxZones = 1
    f["head"].glyphDataFormat = 0
    f["head"].indexToLocFormat = 0
    f["post"].formatType = 2.0
    f["post"].extraNames = []
    f["post"].mapping = {}
    f.sfntVersion = "\x00\x01\x00\x00"


def main():
    元, 字の一覧, 出 = sys.argv[1:4]
    字 = [int(x, 16) for x in open(字の一覧).read().split()]
    f = TTFont(元)
    opt = subset.Options()
    opt.layout_features = []          # 横書きの字を1つずつ刷るだけ（字の置き換えの機能は要らない）
    opt.name_IDs = ["*"]
    opt.notdef_outline = True
    opt.hinting = False
    s = subset.Subsetter(opt)
    s.populate(unicodes=字)
    s.subset(f)
    CFFをTrueTypeに(f)
    f.save(出)
    print(len(字), "字 →", 出)


if __name__ == "__main__":
    main()
