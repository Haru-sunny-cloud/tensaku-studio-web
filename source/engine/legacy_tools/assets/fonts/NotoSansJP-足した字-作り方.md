# 3 つ目の字体 `NotoSansJP-Medium-足した字.ttf` の出どころと作り方（D-182）

- 使い道: Zen Maru Gothic Medium にも Inter Medium にもない字（㉑ 以上の丸数字・ⓐ〜ⓩ・⒑〜⒛・㋐〜㋾・＄・記名の 𠮷 など）だけを刷る（`赤入れ部品.py` の 混ぜた字体・順は Zen → 置き換えの表 → Inter → この字体）。
- 元: Noto Sans JP Medium（Google の Noto・公式 https://github.com/notofonts/noto-cjk の `Sans/SubsetOTF/JP/NotoSansJP-Medium.otf`・2026-11-27 に取得・4,549,132 バイト・SHA256 `f396a3b57256e4515be9cb41f7aac54766d654890082a9f1b5c2451b5c093d8a`）。元のファイルはここに置かない（大きいので）。
- ライセンス: SIL Open Font License 1.1（`NotoSansJP-OFL.txt` は同じ所の `Sans/LICENSE` の写し）。字体の中の著作権の表示は「© 2014-2021 Adobe (http://www.adobe.com/).」（名前の表 0・そのまま残した）で、予約された名前（Reserved Font Name）の書きはライセンスにも字体にもない → 字を減らした物を同じライセンスで、名（Noto Sans JP Medium）のまま置く。
- 残した字: 元にあって Zen にも Inter にもない 8,691 字（2026-11-27 の 3 つのファイルで数えた）。このうち刷るのは 7,914 字: 部首の字・互換の漢字（ふつうの漢字と同じ形）と、置き換えの表の字・合字・組み合わせの字・見えない字、1つの字形を分け合う2つ目の字（➓ など）は `赤入れ部品.py` が刷らない（今までどおり止める）。
- 形: CFF の字形を TrueType の字形（2次の曲線・誤差 1 単位）に直した。MuPDF（fitz）は CFF の字体を PDF の中で絞れず（「Index bounds」）、返却PDF が 4MB を越えるため。TrueType の形なら保存の前の `subset_fonts()` が使った字だけに絞る（作り話で ㉑ ⓐ 𠮷 の続き.pdf は 1MB 未満）。
- 写しの表: MuPDF は BMP の外の字（𠮷 U+20BB7）の ToUnicode を4桁で切る（「₻」になる）。`赤入れ部品.足した字体を仕上げる` が保存の前にこの字体の写しの表を字体の cmap から書き直す。

## 作り直すとき
1. 元の OTF を上の所から取り、SHA256 を比べる。
2. 道具の python で字の一覧を作る:
   ```
   python3 -c "import fitz;F='道具/assets/fonts/';z=fitz.Font(fontfile=F+'ZenMaruGothic-Medium.ttf');i=fitz.Font(fontfile=F+'Inter-Medium.ttf');n=fitz.Font(fontfile='<元のOTF>');print(' '.join('%X'%c for c in range(0x21,0x110000) if n.has_glyph(c) and not z.has_glyph(c) and not i.has_glyph(c)))" > <作業>/u.txt
   ```
3. 作業の場所の venv に fontTools 4.55.3 を入れ、`足した字を作る.py <元のOTF> <作業>/u.txt NotoSansJP-Medium-足した字.ttf`。
4. `続きのページを組む.py --試す`・`受け付ける.py --試す`・`受け渡しを確かめる.py --試す` と前後比べ（`案件/開発_確かめ/D-182_足した字体/`）。
