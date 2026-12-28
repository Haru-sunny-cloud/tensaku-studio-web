"""まとめた形（D-404・本人 2026-12-22）: 説明を答案のページの上で完結させ、入らない分だけを別紙に載せる組み方。
`答案のページを組む.py` が、道具/設定.json の「返却の形」が「まとめた形」のとき（か --形 まとめた形）に呼ぶ。単独では使わない。
- 下線・記号・点・判定印・小計・講評は今の形と同じ道具が描く。ここは説明だけを、出来たページの絵から空きを探して置く。文は凍結した 赤入れ.json の文だけ（新しい文は作らない）。
- 設問の欄の下に「（ア）点数 答案の上 → 四角（大前提）→ なぜ → 短評の一言」。入らなければ、なぜを外へ → 決まりも外へ、の順に送る（文は減らさない）。
- 外へ出した分は「問○の続き」として 同じページの下 → 最後のページ → ほかの後ろのページ の空きへ。それも入らなければ別紙（`続きのページを組む.py` の見た目・残った設問と指摘だけ）。
- 刷らない物: 当てはめ・結論・関連する知識・例文・満点の設問の次の一歩（別紙に回った指摘では刷る。最後のページが空いていれば「復習のポイント」に例文か関連する知識）。
- 組めないときは 組めない を投げる。呼んだ側が今の形で組み直す。
fitz だけ。"""
import json
import re
import shutil
import fitz


class 組めない(Exception):
    pass


組 = 部 = 続 = FONT = RED = 字体 = None
K = 2


def 用意(呼び元):
    """呼び元 = 答案のページを組む.py の中身（二重に読み込まない）。"""
    global 組, 部, 続, FONT, RED, 字体
    組, 部, FONT, RED = 呼び元, 呼び元.部品, 呼び元.FONT, 呼び元.RED
    続 = 呼び元._読み込む("続き", "続きのページを組む.py")
    字体 = 部.混ぜた字体(FONT)


def 講評の言い方(文):
    """続きのページを指す言い方は、この形では行き先がないので「各問の下の説明」にする。"""
    return re.sub("続きのページの例|続きのページ", "各問の下の説明", 文)


SZ,LH=9.0,12.6
def 文に(t):   # 文に分ける（“ ” と「」と（）の中では切らない）
    out,深,b=[],0,""
    for c in t:
        b+=c; 深+= (c in "「（“")-(c in "」）”")
        if c=="。" and 深<=0: out.append(b); b=""
    return out+([b] if b.strip() else [])
class 絵:
    def __init__(s,pg):
        x=pg.get_pixmap(matrix=fitz.Matrix(K,K),colorspace=fitz.csGRAY,alpha=False); s.w,s.h=x.width,x.height
        s.覚={}
        t=bytes(1 if i<205 else 0 for i in range(256)); b=x.samples.translate(t); s.r=[bytearray(b[i*x.stride:i*x.stride+s.w]) for i in range(s.h)]
    def 黒(s,x0,y0,x1,y1):   # 同じ横の幅で何度も聞くので、行ごとの数を足し上げて覚える（塗ると忘れる）
        a,b=max(0,int(x0*K)),min(s.w,int(x1*K)); 積=s.覚.get((a,b))
        if 積 is None:
            積=[0]
            for r in s.r: 積.append(積[-1]+r.count(1,a,b))
            s.覚[(a,b)]=積
        上,下=max(0,int(y0*K)),min(s.h,int(y1*K)+1); return 積[下]-積[上] if 下>上 else 0
    def 塗る(s,x0,y0,x1,y1):
        s.覚={}
        a,b=max(0,int(x0*K)),min(s.w,int(x1*K))
        for y in range(max(0,int(y0*K)),min(s.h,int(y1*K)+1)): s.r[y][a:b]=b"\1"*(b-a)
折覚={}
def 折る(t,幅):   # 段を下げながら同じ文を何度も折るので覚える
    if (t,幅) not in 折覚: 折覚[(t,幅)]=部.折り返す(t,字体,SZ,幅)
    return 折覚[(t,幅)]
def 行に(片,幅):   # 片=[(種類,文,指摘ID か None)] → [(種類,行,片の番,指摘ID か None)]
    out=[]
    for n,(k,t,誰) in enumerate(片):
        out+=[(k,l,n,誰) for l in 折る(t,幅-(12 if k=="四角" else 0))]
    return out
def 誰の(片,誰=None): return [(k,t,誰) for k,t in 片]
def 行の記録(p,設問ID,x0,行,ys):   # どの行がどの設問・指摘の文か（Studio の画面が、書いている指摘の行を見分ける・配置には使わない）
    return [{"ページ":p,"設問ID":設問ID,"指摘ID":l[3],"x":round(x0+(6 if l[0] in("四角","見出し") else 0),2),"y":round(y,2)} for l,y in zip(行,ys)]
短い文=3; 遅れ=45
def 置く(g,x0,x1,y0,限,行,間限=26,LH=LH,割らない=False):
    """1 行ずつ、筆跡も線もない帯に。四角の中は離さない。→ 基準線の並び か None
    割らない: 短い文（3 行まで）も離さない。印刷の英文の行をはさんで上下に分かれないよう、その行の下から始める（D-406）。始まりが 遅れ pt より下がるなら None"""
    if x1-x0<90: return None
    ys=[];y=y0+SZ;前=None
    空=lambda y,a=0,b=0: g.黒(x0-2,y-SZ+0.2-a,x1+2,y+2.6+b)<=10
    i=0
    while i<len(行):
        # 四角は まとめて置く
        j=i+1
        if 行[i][0]=="四角":
            while j<len(行) and 行[j][2]==行[i][2]: j+=1
        if 割らない and 行[i][0]=="文":
            while j<len(行) and 行[j][2]==行[i][2]: j+=1
            if j-i>短い文: j=i+1
        n=j-i; 足=3.5 if 行[i][0]=="四角" else 0
        yy=初=y+足
        while True:
            if yy+(n-1)*LH+3+足>限: return None
            if all(空(yy+m*LH,max(足,2 if 割らない and yy>初 else 0) if m==0 else 0,足 if m==n-1 else 0) for m in range(n)): break
            yy+=0.5
        if 前 is not None and yy-前>LH+足+間限 or 割らない and 前 is None and yy-初>遅れ: return None
        ys+=[yy+m*LH for m in range(n)]; 前=ys[-1]; y=前+LH+足; i=j
    return ys
def 文の割れ(行,ys,lh):
    """1 つの文の行と行の間が 8pt より離れた所の数"""
    return sum(行[m][2]==行[m+1][2] and ys[m+1]-ys[m]-lh>8 for m in range(len(ys)-1))
def 描く(pg,g,x0,x1,行,ys):
    i=0
    while i<len(行):
        j=i+1
        if 行[i][0]=="四角":
            while j<len(行) and 行[j][2]==行[i][2]: j+=1
            pg.draw_rect(fitz.Rect(x0,ys[i]-SZ-1.8,x1,ys[j-1]+4.4),color=RED,width=0.7)
        for m in range(i,j):
            if 行[m][0]=="見出し":
                pg.draw_rect(fitz.Rect(x0,ys[m]-SZ-0.4,x0+2,ys[m]+2),color=None,fill=RED)
            欠=[c for c in 行[m][1] if not c.isspace() and not 字体.has_glyph(ord(c))]
            if 欠: raise 組めない(f"フォントにない字: {''.join(欠)}")
            部.刷る(pg,(x0+(6 if 行[m][0] in("四角","見出し") else 0),ys[m]),行[m][1],SZ,color=RED)
        i=j
    if ys: g.塗る(x0-3,ys[0]-SZ-3,x1+3,ys[-1]+6)
def 指摘の片(x,記,点,L):
    """L0 全部 / 3 決まりまで / 4 答案の上だけ / 5 誤りだけ。0 でなければ残りを別の空きへ送る（人の文は 1 文も省かない・Studio 2026-12-28。前の 1・2 は、なぜの文を減らして捨てていた）"""
    頭=記+点+"　"+(x.get("答案の上") or ""); 片=[("文",頭 if L<5 else 記+点+"　"+(x.get("誤り") or x.get("答案の上") or ""))]
    v=(x.get("正しい考え") or {}).get("大前提"); 理="".join(filter(None,[x.get("理由"),x.get("手のつけ方")]))
    if v and L<=3: 片.append(("四角",v))
    if 理 and L==0: 片.append(("文",理))
    if x.get("直し方") and L==0: 片.append(("文","→ "+x["直し方"]))
    return 片
def 残りの片(i,物,評,記):
    全=誰の([("見出し",f"{部.問の名(i)}の続き")])
    for x,L in 物:
        片=[]
        v=(x.get("正しい考え") or {}).get("大前提"); 理="".join(filter(None,[x.get("理由"),x.get("手のつけ方")]))
        if L>=5: 片.append(("文",記[x["指摘ID"]]+x["答案の上"]))
        if L>=4 and v: 片.append(("四角",(記[x["指摘ID"]] if L<5 else "")+v)); 片+=[("文",理)] if 理 else []
        elif 理: 片.append(("文",("" if L>=5 else 記[x["指摘ID"]])+理))
        if x.get("直し方"): 片.append(("文",("" if L>=5 or L>=4 and v or 理 else 記[x["指摘ID"]])+"→ "+x["直し方"]))
        全+=誰の(片,x["指摘ID"])
    if 評: 全+=誰の([("文",評)])
    return 全
def 組む(答,姓,別紙数=0,途中先=False):
    """返却.pdf・続き.json（・続き.pdf）を書き、配置の記録を返す。"""
    元=json.loads((答/"赤入れ.json").read_text(encoding="utf-8")); 刷=lambda t:組.読めない字.刷る形(t)[0] if t else t
    for x in 元["指摘"]:   # 読めない字の印は生徒向けの言い方で刷る（A-5）
        for k in ("答案の上","誤り","理由","手のつけ方","直し方"):
            if isinstance(x.get(k),str): x[k]=刷(x[k])
    for x in 元["短評"]:
        if x.get("本文"): x["本文"]=刷(x["本文"])
    記録=組.組む(答,姓,まとめ={"別紙":別紙数})
    読=json.loads((答/"読み取り.json").read_text()); 記=記録["記号"]; 点=記録["点"]
    得={s["設問ID"]:s for s in json.loads((答/"得点.json").read_text())["設問"]}
    doc=fitz.open(答/"返却.pdf"); W,H=doc[0].rect.width,doc[0].rect.height; N=len(doc)
    G=[絵(p) for p in doc]
    for p in doc: p.insert_font(fontname="zen",fontfile=FONT)
    R=lambda b:fitz.Rect(b[0]*W,b[1]*H,b[2]*W,b[3]*H)
    位=json.loads((答/"行の位置.json").read_text())["欄"]
    短={s["設問ID"]:s for s in 元["短評"]}; 順=list(記); 結={"段":{},"残り":[]}
    得左=min([R(u["枠"]).x0 for u in 読["用紙の欄"] if u["種類"]=="得点欄"] or [W-組.余白-24])
    欄=読["欄"]; 残=[]
    入全=続.入力を集める(答,None); 区満={q["設問ID"] for q in 続.設問の並び(入全) if q.get("区分の満点まで")}; 小計済={x["設問ID"] for x in 記録["小計"]}
    def 底(e):
        r=位.get(e["欄ID"],{}).get("行",[]); return 組.材料.線のy(r[-1]["下"],0.5)*H if r else R(e["枠"]).y1
    枠下=min([R(u["枠"]).y0 for u in 読["用紙の欄"] if u["種類"] in("講評欄","総得点欄")] or [H])
    for i in dict.fromkeys(e["設問ID"] for e in 欄):
        es=[e for e in 欄 if e["設問ID"]==i]; p=max(e["ページ"] for e in es); es=[e for e in es if e["ページ"]==p]; g=G[p-1]
        y0=max(底(e) for e in es)+2; x0=min(R(e["枠"]).x0 for e in es)+4
        下=[R(e["枠"]).y0 for e in 欄 if e["ページ"]==p and e["設問ID"]!=i and R(e["枠"]).y0>y0-6]+[記録["印の箱"][k][2] for k in 記録["印の箱"] if k!=i and 記録["印の箱"][k][0]==p and 記録["印の箱"][k][2]>y0]
        限=min(下+[H-組.余白-16]+([枠下-3] if p==N else []))-1
        指=sorted([x for x in 元["指摘"] if x["設問ID"]==i],key=lambda x:順.index(x["指摘ID"]))
        候=[(x0,得左-6,y0,限),(x0+9,得左-6,y0,限)]
        右=max(R(e["枠"]).x1 for e in es)
        if 得左-右>210: 候+=[(右+k,得左-6,min(R(e["枠"]).y0 for e in es)+4,限-(9 if 下 else 0)) for k in (34,58)]
        説=lambda x:bool(x.get("理由") or x.get("手のつけ方") or x.get("直し方") or (x.get("正しい考え") or {}).get("大前提"))   # 外へ回せる説明のある指摘
        重=lambda x:abs(float(re.sub(r"[^0-9.]","",点[x["指摘ID"]].split("/")[-1]) or 0))
        L={x["指摘ID"]:0 for x in 指}; 評=短.get(i,{}).get("本文"); 決=None; 満=(短.get(i,{}).get("満点") or {}).get("使える知識"); 評=(評+(満 or "")) if 評 else 評
        評外=False
        if not 指 and not 評 and (i in 小計済 or i not in 得): continue   # 説明が 1 つもない設問（満点など）に、中身のない「→○ページに続く」を刷らない（D-408）
        while True:
            片=誰の([("文",f"得点 {得[i]['小計']}/{得[i]['満点']}点")] if i not in 小計済 and i in 得 else [])
            片+=[a for x in 指 for a in 誰の(指摘の片(x,記[x["指摘ID"]],点[x["指摘ID"]],L[x["指摘ID"]]),x["指摘ID"])]
            if i in 区満: 片.append(("文","（減点の合計は、この設問の配点の区分の満点までです）",None))
            if 評 and not 評外: 片.append(("文",評,None))
            余=評外 or any(L[x["指摘ID"]]>=3 and 説(x) for x in 指)
            if 余: 片.append(("文","→99ページの空きに続く",None))
            for lh in (12.6,11.7):
                案=[]
                for n,(a,b,c,d) in enumerate(候):
                    行=行に(片,b-a)
                    for 割 in (True,False):
                        ys=置く(g,a,b,c,d,行,LH=lh,割らない=割)
                        if ys: 案.append((文の割れ(行,ys,lh),max([y2-y1-lh for y1,y2 in zip(ys,ys[1:])]+[0])>8,n,(a,b,行,ys)))   # 1 つの文が割れない置き方、途中で離れない置き方を先に
                if 案: 決=min(案,key=lambda t:t[:3])[3]
                if 決: break
            if 決: break
            動=[x for x in 指 if L[x["指摘ID"]]<4 and 説(x)]
            if not 動 and 評 and not 評外: 評外=True; continue
            if not 動: 動=[x for x in 指 if L[x["指摘ID"]]<5 and 説(x)]
            if not 動: break
            x=min(動,key=lambda x:(L[x["指摘ID"]],重(x),-順.index(x["指摘ID"]))); L[x["指摘ID"]]=max(3,L[x["指摘ID"]]+1)
        結["段"][i]=list(L.values())+(["評外"] if 評外 else [])
        if not 決:   # 1 行も置けない設問: 全部を外へ。行き先の 1 行だけ試す
            残.append((i,[(x,5) for x in 指],評,p)); 結.setdefault("全部外へ",[]).append(i)
            for a,b,c,d in 候+[(max(x0,得左-130),得左-6,y0-14,限+10)]:
                ys=置く(g,a,b,c,d,[("文","→99ページの空きに続く",0,None)],LH=11.7)
                if ys: 結.setdefault("_",[]).append((i,p,(a,b,[("文","→99ページの空きに続く",0,None)],ys))); g.塗る(a-3,ys[0]-SZ-3,b+3,ys[-1]+6); break
            else: 記録["印"].append(f"{i}: まとめた形で、説明も行き先の 1 行も置く空きがない（記号と点数だけ。説明は後ろのページの「{部.問の名(i)}の続き」）")
            continue
        if 余: 残.append((i,[(x,L[x["指摘ID"]]) for x in 指 if L[x["指摘ID"]]>=3 and 説(x)],評 if 評外 else None,p))
        結.setdefault("_",[]).append((i,p,決))
        a,b,行,ys=決; g.塗る(a-3,ys[0]-SZ-3,b+3,ys[-1]+6)
    # 入らなかった「なぜ」を、同じページの下 → 最後のページの空き → ほかのページの空き
    def 空き(p):   # いちばん下の説明・欄の下
        e=max((e for e in 欄 if e["ページ"]==p),key=底,default=None)
        x0=min([R(e["枠"]).x0+4 for e in 欄 if e["ページ"]==p] or [min(R(e["枠"]).x0 for e in 欄)-10]); u=[y for i,q,(a,b,l,ys) in 結.get("_",[]) if q==p for y in ys]
        return x0,(得左-6),max([底(e)+4 if e else 組.余白+150]+[y+10 for y in u]+[積.get(p,0)+7]),(min(枠下-4,H-組.余白-16) if p==N else H-組.余白-16)
    先={}
    説行=[]
    def 流す(片,ps,設問ID=None):
        for p in ps:
            x0,x1,y0,限=空き(p)
            if p==N and not any(e["ページ"]==N for e in 欄): x1=W-組.余白-30; y0=max(y0,R(読["用紙の欄"][0]["枠"]).y0); y0=max(大枠,積.get(p,0)+7)
            for 詰 in (0,12,24):   # 用紙が横へずれて刷られ、端が枠の線にかかるときは幅を詰める（11-26 の答案01）
                a,b=x0+詰/2,x1-詰; 行=行に(片,b-a); ys=置く(G[p-1],a,b,y0,限,行,2000)
                if ys: 描く(doc[p-1],G[p-1],a,b,行,ys); 説行.extend(行の記録(p,設問ID,a,行,ys)); 積[p]=ys[-1]; return p
    積={}; 記録["説明"]=[{"設問ID":i,"ページ":p} for i,p,_ in 結.get("_",[])]
    大枠=max([0.245*H]+[R(u["枠"]).y1+12 for u in 読["用紙の欄"] if u["種類"]=="記名欄"])
    別=[]
    for i,物,外,p in 残:
        q=None
        q=流す(残りの片(i,物,外,記),([p]+list(range(p+1,N))+[N]) if 途中先 else ([p,N]+list(range(p+1,N))),i)
        if q: 先[i]=q; 記録["説明"].append({"設問ID":i,"ページ":q,"続き":True})
        else: 別.append((i,物,外)); 先[i]=N+1
        結["残り"].append((i,len(物),p,q))
    続記=json.loads((答/"続き.json").read_text(encoding="utf-8")); 別紙=None
    if 別:   # 今の続きのページと同じ見た目。残った設問・残った指摘だけ
        入=dict(入全); 残ID={x["指摘ID"] for _,物,_ in 別 for x,_ in 物}; 問=[i for i,_,_ in 別]; 生=入全["赤入れ"]
        入["赤入れ"]=dict(生,指摘=[x for x in 生["指摘"] if x["指摘ID"] in 残ID],短評=[dict(t,満点=None) for t in 生["短評"] if t["設問ID"] in 問]); 入["段"]={"本文を続きへ":[i for i,_,外 in 別 if 外]}|{i:2 for i,物,_ in 別 if any(L>=5 for _,L in 物)}   # 答案の上の文が答案のページにない指摘は、別紙の頭に載せる
        元の振り方=続.記号を振る; 続.記号を振る=lambda *a,**k:記   # 記号は答案の全部の指摘で振った物
        try:
            出=答/"作業"/"別紙"; 続記,問題=続.組んで確かめる(入,読["記名"]["氏名"],出,姓=姓)
        except 続.止める as e: raise 組めない(f"別紙: {e}")
        finally: 続.記号を振る=元の振り方
        if 問題: raise 組めない(f"別紙の検査: {問題[0]}")
        n=len(続記["ページ"])
        if n>1 and not 途中先: return 組む(答,姓,1,True)
        if n!=別紙数: return 組む(答,姓,n,途中先)
        続記["記号"]=記; 別紙=fitz.open(出/"続き.pdf"); 先.update({i:続記["続く"][i] for i in 問}); shutil.copy(出/"続き.pdf",答/"続き.pdf")
    elif 別紙数: return 組む(答,姓,0,途中先)
    else: (答/"続き.pdf").unlink(missing_ok=True)
    (答/"続き.json").write_text(json.dumps(続記,ensure_ascii=False,indent=1)+"\n",encoding="utf-8")
    for i,p,(a,b,行,ys) in 結.pop("_",[]):
        行=[(k,((f"→{先[i]}ページに続く") if 先[i]!=p else "→このページの下に続く") if t=="→99ページの空きに続く" else t,n,誰) for k,t,n,誰 in 行]
        描く(doc[p-1],G[p-1],a,b,行,ys); 説行+=行の記録(p,i,a,行,ys)
    # 復習のポイント（失点の大きい設問から、点検済みの例文と関連する知識）
    失=sorted((i for i in 短 if any(x["設問ID"]==i and x["類型"]!="減点なし" for x in 元["指摘"])),key=lambda i:-(得[i]["満点"]-得[i]["小計"]))
    数=0; 点々=[]
    for i in 失:
        x=max((x for x in 元["指摘"] if x["設問ID"]==i and (x.get("例文") or x.get("関連する知識"))),key=lambda x:bool(x.get("例文")),default=None)
        if x:
            e=x.get("例文"); 点々.append(("文",f"・{部.問の名(i)}　{短[i]['題']}："+(f"例：{e['英文']}　{e['訳']}{e['手がかり']}" if e else x["関連する知識"][0])))
    for 数 in range(min(6,len(点々)),0,-1):
        if 流す(誰の([("見出し","復習のポイント")]+点々[:数]),[N]): break
    else: 数=0
    結["復習"]=数; 結["別紙"]=[i for i,_,_ in 別]
    if 別紙: doc.insert_pdf(別紙)
    doc.subset_fonts(); 部.足した字体を仕上げる(doc); 出=答/"返却_作業中.pdf"; doc.save(出,garbage=4,deflate=True); 出.replace(答/"返却.pdf")
    結["残った中身"]=残った中身(答,元); 記録["まとめ"]=結; 記録["説明の行"]=説行; 記録["合計ページ数"]=N+別紙数
    if not 記録["まとめ"]["残った中身"]["全部ある"]: raise 組めない(f"刷られていない中身がある: {結['残った中身']}")
    return 記録
def 残った中身(答,元):
    """刷った PDF から数える。人が書いた文（直し方・決まり・なぜ・短評）が 1 文でも消えていれば 全部ある=False。"""
    詰=lambda t:re.sub(r"\s","",t or ""); 全=詰("".join(q.get_text() for q in fitz.open(答/"返却.pdf")))
    あ=lambda t:詰(t) in 全; 指=元["指摘"]; 理=[x.get("理由") or x.get("手のつけ方") for x in 指]; 決=[(x.get("正しい考え") or {}).get("大前提") for x in 指]
    数={"指摘":len(指),"直し方":sum(あ(x.get("答案の上")) or bool(x.get("誤り")) and あ(x["誤り"]) for x in 指),"決まり":[sum(あ(v) for v in 決 if v),sum(bool(v) for v in 決)],
        "なぜの1文目":[sum(あ(文に(v)[0]) for v in 理 if v),sum(bool(v) for v in 理)],"なぜの全文":sum(あ(v) for v in 理 if v),"字":len(全)}
    数["刷られていない"]=[x["指摘ID"] for x in 指 if any(t and not all(あ(y) for y in 文に(t)) for t in (x.get("理由"),x.get("手のつけ方"),x.get("直し方"),(x.get("正しい考え") or {}).get("大前提"))) or not (あ(x.get("答案の上")) or bool(x.get("誤り")) and あ(x["誤り"]))]
    数["刷られていない"]+=[x["設問ID"] for x in 元["短評"] if x.get("本文") and not all(あ(y) for y in 文に(x["本文"]))]
    数["全部ある"]=not 数["刷られていない"]
    return 数
