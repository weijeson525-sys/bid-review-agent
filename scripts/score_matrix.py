#!/usr/bin/env python3
"""评分矩阵抽取 + 定稿门 (v1.10.0, spiral-9 extraction rework).

Measured on real tenders, the old extractor produced category
explosions （一档（3分） tier rows counted as categories) and near-zero
items on DOCX cell-sequence tables. Spiral-9 structure rules:
  - strip [[p.N]]/[[¶N]] markers (they broke name matching);
  - DOCX table mode: 序号/评分项/标准/分值 header, then rows of
    seq / name / standard... / bare score;
  - parenthesized rows 名称（X分） incl. name split over the previous
    line, score split （X / 分）, and name-only-previous-line rows;
    tier rows （一档/二档/优秀/良好...) are sub-criteria, excluded;
  - category rows only from anchor blocks （分值构成/组成/共X分其中）
    or category-shaped names （技术分/综合部分/商务技术分...);
    everything else is a leaf item, so parent+child double counting
    shows up as item_sum > total instead of a fake subset-sum pass;
  - weight rows （权重占30%) become categories when total is 100.

FINALIZATION GATE (quantified, all must hold for 定稿候选）:
  1. explicit total anchor, or category/item double-sum
     self-anchor (no assumed 100);
  2. category scores sum to total (or no categories extracted);
  3. leaf item scores sum to total, with >=3 items;
  4. no unnamed/garbled rows （名待核， or names containing 。；/digits
     or ending 等） -- a sum that adds up with garbled names is not
     finalizable;
  5. no duplicate item name carrying two different scores.
Otherwise output is 候选清单 with the exact gap and gate failures.
Even 定稿候选 needs human spot-check of row names against the
original table (layout extraction can garble names while scores
still add up). Subset-sum reconciliation is banned: it passed on
parent+child double counts in round-2 testing.

Usage: score_matrix.py TENDER.txt [-o matrix.csv]
Exit 0: 定稿候选. Exit 2: only candidates / gap remains.
"""
import argparse
import csv
import math
import unicodedata
import re
import sys

from _guard import read_input

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
# round15 anchor guards: 主观分总分值在15分以下 (threshold, not a
# total), 商务部分总分20分 (subtotal, handled as category), and
# 考核满分100分 (performance appraisal) are not total anchors.
ANCHOR = re.compile(r"(?:总分|满分|分值组成|分值构成)(?:为|是)?\s*[:：]?\s*"
                    r"(\d+(?:\.\d+)?)\s*分|共\s*(\d+(?:\.\d+)?)\s*分|"
                    r"累计最高得分\s*(100)\s*分|"
                    r"(?:合计|总计|共计)\s*[:：]?\s*(100)\s*分|"
                    r"评分细则\s*[（(]\s*(100)\s*分\s*[）)]")
# round23 S07: 中文数词总分锚点（满分一百二十分）
ANCHOR_CN = re.compile(r"(?:总分|满分)(?:为|是)?\s*[:：]?\s*"
                       r"([零〇一二两三四五六七八九十百千]+)\s*分")
_CN_DIG = dict(zip("零〇一二两三四五六七八九", (0,0,1,2,2,3,4,5,6,7,8,9)))
def _cn_total(tok):
    total = section = digit = 0
    for ch in tok:
        if ch in _CN_DIG: digit = _CN_DIG[ch]
        elif ch == "千": section += (digit or 1) * 1000; digit = 0
        elif ch == "百": section += (digit or 1) * 100; digit = 0
        elif ch == "十": section += (digit or 1) * 10; digit = 0
    return float(total + section + digit)
CAT_NAME = re.compile(
    r"^(技术|商务|价格|报价|综合|商务技术|技术商务|施工组织设计|"
    r"资信|信誉|服务)(分|部分|标|评审)?$|"
    r"^(综合|技术|商务|价格|报价)部分$|部分$|^(商务|技术|综合)标$")
TIER = re.compile(r"^[一二三四五六七八九十]档|^(优秀|良好|较好|一般|"
                  r"合格|不合格|满足|基本满足)")
SUBCRIT = re.compile(r"得\s*\d|最多|最高得|扣\s*\d|基准|每[提供项有]|"
                     r"\d+\s*[-~至]\s*\d+\s*分|不得分|满分\s*\d")
NAME_BAD = re.compile(r"^\d+$|序号|内容|分数|备注|评标|评审因素|得分|"
                      r"分值|标准|评分项")
GARBLED = re.compile(r"[。；;]|等$|分）|（|）")  # r32D: ISO9001等合法编号数字不算乱码


def clean_name(s):
    s = MARKER.sub("", s)
    s = re.sub(r"\s+", "", s).strip("、，,；;：:|｜·-—")
    s = re.sub(r"^(\d+(\.\d+)*[.、]?|（\d+）|\(\d+\)|[一二三四五六七八九十]、)", "", s)
    s = re.sub(r"^\d+", "", s)
    return s


def name_ok(name):
    return (2 <= len(name) <= 16 and not NAME_BAD.search(name)
            and not GARBLED.search(name) and not TIER.match(name))


def scoring_region(lines):
    pat = re.compile(r"详细评审|评分办法|评标办法|评分标准|评分细则|"
                     r"分值构成|分值组成|评审标准|评分表")
    cands = [i for i, ln in enumerate(lines) if pat.search(ln)
             and "...." not in ln and "…" not in ln]
    if not cands:
        return set()
    def heading_like(i):
        t = lines[i].strip()
        return len(re.sub(r"\s+", "", t)) <= 40 or \
            bool(re.match(r"^(第[一二三四五六]章|\d+(\.\d+)*\s*\S{0,6}"
                          r"(评分|评标|评审|分值))", t))
    pool = [i for i in cands if heading_like(i)] or cands
    # round23 S01: 演示/示例/培训评分表不得替换真实表; 平局取最早
    real = [i for i in pool if not re.search(
        r"演示|示例|样例|培训|模拟|例题", lines[i])]
    if real:
        pool = real
    start = max(pool, key=lambda i: (sum(
        1 for ln in lines[i:i + 200] if re.search(r"\d+\s*分", ln)), -i))
    end = min(len(lines), start + 700)
    for i in range(start + 100, end):
        t = lines[i].strip()
        if len(re.sub(r"\s+", "", t)) <= 30 and re.search(
                r"投标文件格式|响应文件格式|合同条款及格式", t):
            end = i
            break
    return set(range(start, end))


# --- round14 column-table lane -------------------------------------
# Real-tender expansion (23 docs) showed fine-grained recall 27.6%:
# column tables （序号/标题/评分标准/分值， 评分项目/分值/主客观分，
# 序号/评分项/评审因素/评分说明， 评标要素/分值/评标标准，
# 条款号/评审因素/评审标准） were systematically missed or only
# parent rows extracted. This lane parses column position (leading
# spaces preserved by PDF extraction), vertical-centering lead-in
# (standard text starts before the name/score line), wrapped name
# fragments, and parent->child expansion guarded by sub-sum == parent
# score (tier rows 得15/12/10/8 therefore never double-count).
def _col_clean(s): return re.sub(r'\s+','',s).strip('、，,；;：:|｜·-—')
def _col_xoff(s): return len(s)-len(s.lstrip(' '))

_COL_HEADER=re.compile(r'(评分项目|评标要素|评分项|评审因素|标题).*(分值|评分标准|评审标准|评分说明|评标标准)|(序号).*(标题|评分项|评审因素).*(分值|评分标准|评审标准|评分说明)')
# header must be heading-like: short, no sentence punctuation
_COL_END=re.compile(r'评标委员会全体成员签字|政府采购政策评分标准|^\s*第[一二三四五六]章[^。；]{0,20}$|拟签订的合同文本|^\s*\d+\.\s*评审方法\s*$|备注：提供相同品牌|满分\s*100\s*分\s*$')

def _col_regions(lines):
    out=[]
    for i,l in enumerate(lines):
        if _COL_HEADER.search(l) and len(l.strip())<70 and not re.search(r'[。；;]',l):
            end=min(len(lines),i+420)
            for j in range(i+5,end):
                if _COL_END.search(lines[j]) and j>i+10:
                    end=j+1 if '满分' in lines[j] else j; break
            out.append((i,end))
    # merge overlapping
    specific=[(a,b) for a,b in out if re.search(r'标题|评分项目|评标要素|评分项',lines[a])]
    return [(a,b) for a,b in out if (a,b) in specific
            or not any(a<=sa<b for sa,sb in specific)]

def _col_expand(parent_name,score,block,rtype='col'):
    """parent-child expansion; only when sub-sum == parent score."""
    text='；'.join(_col_clean(l) for l in block)  # round30 D: keep line boundaries
    text=re.sub(r'\[\[p\.\d+\]\]','',text)
    text=text.replace(parent_name,'')
    text=re.sub(r'[（(]%s\s*分[）)]'%re.escape(('%g'%score)),'',text)
    text=re.sub(r'第\d+页共\d+页','',text)
    text=re.sub(r'(?<!0-)[（(]\d+(?:\.\d+)?分[）)]','',text)
    subs=[]
    # i. (0-X分) numbered subitems (Shanghai)
    parts=re.split(r'(?=\d+[.、])',text)
    cand=[]
    for p in parts:
        m=re.search(r'（0-(\d+(?:\.\d+)?)分）',p)
        if m and re.match(r'\d+[.、]',p):
            name=re.sub(r'^\d+[.、]','',p[:m.start()])[:16]
            cand.append((name,float(m.group(1))))
    if len(cand)>=2 and abs(sum(s for _,s in cand)-score)<0.01:
        return [(f"{parent_name}-{n}",s) for n,s in cand]
    # ii. ①.. enumeration + 每项X分
    m=re.search(r'每项(?:内容)?\s*(\d+(?:\.\d+)?)\s*分',text) if rtype=='seqcol' else None
    if m:
        per=float(m.group(1))
        # enumeration segment: from first ① to 每项
        seg=text[:m.start()]
        items=re.findall(r'[①②③④⑤⑥⑦⑧⑨⑩]([^①②③④⑤⑥⑦⑧⑨⑩；;。]{2,24})',seg)
        items=[re.sub(r'等$','',_col_clean(x)) for x in items]
        items=[x for x in items if len(x)>=2]
        if len(items)>=2 and abs(len(items)*per-score)<0.01:
            return [(x,per) for x in items]
    # ii-b. 每有一项...得X分，最高Y (样品/业绩-like within parent)
    m=re.search(r'每有?一项[^。；]{0,20}得\s*(\d+(?:\.\d+)?)\s*分',text) if rtype=='seqcol' else None
    if m:
        per=float(m.group(1))
        seg=text[:m.start()]
        items=re.findall(r'[①②③④⑤⑥⑦⑧⑨⑩]([^①②③④⑤⑥⑦⑧⑨⑩；;。：:]{2,24})',seg)
        items=[_col_clean(x) for x in items if len(_col_clean(x))>=2]
        # dedupe preserving order (list repeated in standard)
        seen=[]
        for x in items:
            x=re.sub(r'等$','',x)
            hit=[y for y in seen if x in y or y in x]
            if hit:
                if len(x)>len(hit[0]): seen[seen.index(hit[0])]=x
            else: seen.append(x)
        if len(seen)>=2 and abs(len(seen)*per-score)<0.01:
            return [(x,per) for x in seen]
    # iii. cert lines: 已经取得...认证得X分 (Beijing 企业情况)
    certs=re.findall(r'已经取得有效期内的([^，。；]{4,20}认证)得\s*(\d+(?:\.\d+)?)\s*分',text)
    if len(certs)>=2 and abs(sum(float(s) for _,s in certs)-score)<0.01:
        return [(n,float(s)) for n,s in certs]
    # iv. numbered subitems with 得X分 each (Chengyang 技术方案/产品认证/体系认证)
    # split by N. at sentence starts in block text
    cand=[]
    for p in re.split(r'(?=(?:^|。|；)\d+[.、])',text):
        p=p.strip('。；')
        mm=re.match(r'(\d+)[.、](.{2,240}?)得\s*(\d+(?:\.\d+)?)\s*分',p)
        if not mm: continue
        body=mm.group(2); sc=float(mm.group(3))
        # cert enumeration inside: 具有A、B、C每提供一项得X分最多得Y分
        em=re.search(r'具有(.+?)每提供一项得\s*(\d+(?:\.\d+)?)\s*分[^。]{0,12}最多得\s*(\d+(?:\.\d+)?)\s*分',p)
        if em:
            names=[_col_clean(x) for x in re.split(r'[、，,]',em.group(1)) if len(_col_clean(x))>=4]
            per=float(em.group(2))
            if names and abs(len(names)*per-float(em.group(3)))<0.01:
                cand+=[(n,per) for n in names]; continue
        # name: before ： or first clause, strip supplier prefixes
        qm=re.search(r'“([^”]{2,16})”类(软件著作权登记证书)',body)
        cm2=re.search(r'(三级及以上[^，。；]{4,20}证明|[^，。；]{4,16}认证证书)',body)
        if qm: name=qm.group(1)+'类'+qm.group(2)
        elif cm2 and '提供' in body[:30]: name=cm2.group(1)
        else:
            name=re.split(r'[：:]',body)[0]
            name=re.sub(r'^(供应商或生产商提供|供应商提供|提供)','',name)
            name=re.sub(r'“[^”]*”','',name)
            name=_col_clean(name)[:20]
        if len(name)>=2: cand.append((name,sc))
    # round30 D: prefix-sum==parent must not silently drop later subitems
    if len(cand)>=2 and abs(sum(s for _,s in cand)-score)<0.01:
        return [(f"{parent_name}-{n}" if not n.startswith(parent_name) else n,s) for n,s in cand]
    # v. colon subitems: 培训方式及时间：...得2分；培训内容：...得2分；培训目标：...得1分
    cand=[]
    for mm in re.finditer(r'([^：:，。；]{2,14})[：:][^：:]{0,90}?得\s*(\d+(?:\.\d+)?)\s*分',text):
        if not re.search(r'评审|标准|说明|依据|备注',mm.group(1)):
            cand.append((_col_clean(mm.group(1)),float(mm.group(2))))
    if len(cand)>=2 and abs(sum(s for _,s in cand)-score)<0.01:
        return [(f"{parent_name}-{n}",s) for n,s in cand]
    return None

def _parse_column(lines,pages):
    cats=[]; items=[]; anchors=[]
    for (a,b) in _col_regions(lines):
        header=lines[a]
        rows=[]  # (line, name, score, kind)
        i=a
        while i<b:
            l=lines[i]; s=l.strip(); x=_col_xoff(l)
            # A Shanghai seq row
            m=re.match(r'^(\d+)\s+([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9\s]{1,16}?)\s+0-(\d+(?:\.\d+)?)\s+(主观分|客观分)',l) if '评分项目' in header else None
            if m:
                name=_col_clean(m.group(2))
                # name continuation next line left column fragment
                if i+1<b:
                    nl=lines[i+1]
                    cm=re.match(r'^([\u4e00-\u9fff]{1,6})(?:\s{2,}|\s*$)',nl)
                    if _col_xoff(nl)<=2 and cm:
                        name+=_col_clean(cm.group(1))
                rows.append([i,name,float(m.group(3)),'item','seq']); i+=1; continue
            # D Xianyang seq + right score
            m=re.match(r'^(\d+)\s{2,}.*?\s(\d+(?:\.\d+)?)\s*分\s*$',l) if ('标题' in header and '分值' in header) else None
            if m and x<=2:
                # title fragments: short lines x 3..10 around (prev up to 3, next up to 3) not standard (standard x>=9 usually longer)
                frags=[]
                for j in range(max(a,i-3),min(b,i+4)):
                    if j==i: continue
                    t=lines[j].strip(); xx=_col_xoff(lines[j])
                    tm=re.match(r'^\s{2,8}([\u4e00-\u9fff、]{2,6})(?:\s{2,}|\s*$)',lines[j])
                    if tm and not re.search(r'评审|标准|说明|供应商|投标人',tm.group(1)):
                        frags.append((j,tm.group(1)))
                # also fragment on seq line itself between seq and score? e.g. '5   方案及   ... 6分'
                mid=re.match(r'^\d+\s+([\u4e00-\u9fff、]{2,6})\s{2,}',l)
                parts=[]
                for j,t in frags:
                    if j<i: parts.append(t)
                if mid: parts.append(mid.group(1))
                for j,t in frags:
                    if j>i: parts.append(t)
                name=_col_clean(''.join(parts))
                if name and len(name)>=2:
                    rows.append([i,name,float(m.group(2)),'item','seqcol']); i+=1; continue
            # parent centered header （X分）alone-ish (Xianyang) / cat rows
            m=re.search(r'^([\u4e00-\u9fff]{2,10})[（(](\d+(?:\.\d+)?)\s*分[）)]\s*$',s)
            if m and re.search(r'评审|报价|部分|标$',m.group(1)) and len(s)<=16:
                rows.append([i,_col_clean(m.group(1)),float(m.group(2)),'cat','col']); i+=1; continue
            i+=1
        # B/E name+（X分） rows and bare-name rows: scan region lines
        # collect candidate name lines: x in 6..20, short CJK, optional （X分） same/next line
        j=a
        while j<b:
            l=lines[j]; s=l.strip(); x=_col_xoff(l)
            m=re.match(r'^([\u4e00-\u9fff]{2,12})[（(](\d+(?:\.\d+)?)\s*分[）)]$',s)
            m2=re.match(r'^[（(](\d+(?:\.\d+)?)\s*分[）)]',s)
            if m and 4<=x<=22 and m.group(1) not in ('分值构成','总分','满分'):
                name=_col_clean(m.group(1)); score=float(m.group(2))
                kind='cat' if re.search(r'^(商务|技术|综合|价格|报价)(部分|标|评审)?$',name) else 'item'
                if not any(r[0]==j for r in rows): rows.append([j,name,score,kind,'col'])
                j+=1; continue
            if m2 and x<=22 and 0<float(m2.group(1))<100:
                # name on previous line(s) at similar x
                name=''
                for k in range(j-1,max(a,j-5),-1):
                    if re.search(r'[（(]\d+(?:\.\d+)?\s*分[）)]',lines[k]): break
                    tm=re.match(r'^\s*(?:\d+\s+)?\s{0,22}([\u4e00-\u9fff]{2,12})(?:\s{2,}|\s*$)',lines[k])
                    xmax=14 if float(m2.group(1))>=40 else 22
                    if tm and _col_xoff(lines[k])>xmax: tm=None
                    if tm and not re.search(r'评审|标准|说明|供应商|投标人|响应文件',tm.group(1)):
                        frag=_col_clean(tm.group(1))
                        if frag not in name and name not in frag: name=frag+name
                        elif len(frag)>len(name): name=frag
                        if len(name)>=4: break
                if name:
                    kind='cat' if re.search(r'^(商务|技术|综合|价格|报价)(部分|标|评审)?$',name) else 'item'
                    rows.append([j-1,name,float(m2.group(1)),kind,'col'])
                j+=1; continue
            j+=1

        if '评分项' in header and '评审因素' in header:
            for j in range(a,b):
                tm=re.match(r'^\s{10,20}([\u4e00-\u9fff]{3,8})(?:\s{2,}|\s*$)',lines[j])
                if not tm: continue
                name=_col_clean(tm.group(1))
                if re.search(r'评审|标准|说明|供应商|响应|方案内容|根据|通过|依据|方面|编制|内容',name): continue
                if any(abs(r[0]-j)<=2 and r[1]==name for r in rows): continue
                # continuation fragment next line
                if j+1<b:
                    cm=re.match(r'^\s{10,20}([\u4e00-\u9fff]{1,3})(?:\s{2,}|\s*$)',lines[j+1])
                    if cm and len(name)>=5: name+=_col_clean(cm.group(1))
                if not re.search(r'(方案|制度|预案|业绩|情况|服务)$',name): continue
                # score = max tier in surrounding block
                blk=''.join(lines[max(a,j-4):min(b,j+5)])
                tiers=[float(x) for x in re.findall(r'得\s*(\d+(?:\.\d+)?)\s*分',blk)]
                if tiers and max(tiers)>=5:
                    rows.append([j,name,max(tiers),'item','col'])
        if '评标要素' in header:
            for j in range(a,b):
                # score token in column x~11-16, alone or after name token
                m=re.match(r'^(\s{0,16}(?:[\u4e00-\u9fff]{2,6}\s+)?)(\d+(?:\.\d+)?)\s{2,}',lines[j])
                if not m: continue
                col=len(m.group(1))
                if not (10<=col<=17): continue
                score=float(m.group(2))
                if score<=0 or score>60: continue
                if '满分' in lines[j]: continue
                frags=[]
                for k in range(max(a,j-2),min(b,j+3)):
                    tm=re.match(r'^\s{0,10}([\u4e00-\u9fff、]{1,6})(?:\s{2,}|\s*$)',lines[k])
                    if tm and tm.group(1) not in ('技术','评审','商务','评标要素') \
                            and not re.search(r'标准|供应商|响应',tm.group(1)):
                        frags.append((k,tm.group(1)))
                name=_col_clean(''.join(t_ for _,t_ in frags))
                if len(name)>=2 and not any(r[0]==j for r in rows):
                    rows.append([j,name,score,'item','bare'])
        rows.sort(key=lambda r:r[0])
        # dedupe same line/name/score; drop cat duplicates of items handled later
        seen=set(); uniq=[]
        for r in rows:
            k=(r[1],r[2],r[3])
            if k in seen: continue
            seen.add(k); uniq.append(r)
        rows=uniq
        # blocks until next row
        for idx,(ln,name,score,kind,rtype) in enumerate(rows):
            nxt=rows[idx+1][0] if idx+1<len(rows) else b
            if rtype in ('col','seqcol','bare'):
                start=max(a,ln-8); end=max(ln+1,nxt-2) if idx+1<len(rows) else b
            else:
                start=ln; end=nxt
            block=lines[start:end]
            if kind=='cat':
                cats.append({'page':pages[ln],'name':name,'score':score,'kind':'cat','line':ln})
                # 投标报价 cat also leaf if no item with same score/name
                if name in ('投标报价','报价','价格'):
                    items.append({'page':pages[ln],'name':name,'score':score,'kind':'item','line':ln})
                continue
            subs=_col_expand(name,score,block,rtype)
            if subs:
                for sn,ss in subs:
                    items.append({'page':pages[ln],'name':sn,'score':ss,'kind':'item','line':ln})
            else:
                items.append({'page':pages[ln],'name':name,'score':score,'kind':'item','line':ln})
    # cat-as-leaf duplicates seq item (Xianyang 投标报价 cat + row1)
    cseen=set(); cuniq=[]
    for c in cats:
        k=(c['name'],c['score'])
        if k in cseen: continue
        cseen.add(k); cuniq.append(c)
    cats=cuniq
    seen=set(); uniq=[]
    for it in items:
        k=(it['name'],it['score'])
        if k in seen: continue
        seen.add(k); uniq.append(it)
    return cats,uniq


# --- round15 right-column score lane --------------------------------
# 16/23 finalization failures were mostly unparsed column tables:
# 评审项/详细描述/分值， 评标因素/分值（分）/评价要素，
# 评标因素/评分标准/分值， 序号/评审因素/评审细则/分值，
# 评审条款/评审细则/分值说明， 序号/评分因素/评分细则（评分范围）.
# Common shape: score token in a right column (bare number, 0-X,
# X分 at line end / alone), item name in a left column, often
# vertically centred and wrapped into 2-8 char fragments around the
# score line. Category rows are （X部分（N分）) headings.
_SCOL_HEADER = re.compile(
    r'(评审项|评审因素|评分因素|评标因素|评分内容|评审条款|评分项目)'
    r'.*(分值|详细描述|评价要素|评审细则|评分细则|评分标准|评标标准|'
    r'评审标准)')
_SCOL_END = re.compile(r'^\s*合计\s*\d+\s*分|响应文件格式|投标文件格式|'
                       r'^\s*第[一二三四五六]章|采购项目需求|'
                       r'最小评分单位')
_NAME_FRAG_BAD = re.compile(r'评审|标准|说明|供应商|投标人|响应文件|根据|'
                            r'提供|满足|完整|合理|针对|缺陷|缺失|不得分|'
                            r'满分|基准价|报价得分|得分|扣|分）|（\d|'
                            r'第\d+页|详见|按照|统一|公式|计算|公章|电子版|复印件|加盖|序号')


def _parse_scorecol(lines, pages):
    cats, items = [], []
    regions = []
    for i, l in enumerate(lines):
        if _SCOL_HEADER.search(l) and len(l.strip()) < 80 \
                and not re.search(r'[。；;]', l):
            end = min(len(lines), i + 460)
            for j in range(i + 5, end):
                if _SCOL_END.search(lines[j]) and len(lines[j].strip()) <= 40 \
                        and not re.search(r'提供|按照|进行评价|应当|须', lines[j]):  # r32D 正文提及不截断
                    end = j + 1 if '合计' in lines[j] else j
                    break
            regions.append((i, end))
    # merge overlapping regions
    merged = []
    for a, b in sorted(regions):
        if merged and a < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    for a, b in merged:
        # category headings inside/just before region
        for j in range(max(0, a - 12), b):
            s = lines[j].strip()
            m = re.match(r'^[（(]?[一二三四五]?[）)]?\s*'
                         r'([\u4e00-\u9fff]{2,8}(?:部分|标|评审|评分))'
                         r'\s*[：:]?\s*[（(](\d+(?:\.\d+)?)\s*分[）)]', s)
            if m and float(m.group(2)) > 0:
                name = _col_clean(m.group(1))
                if not any(c['name'] == name
                           and c['score'] == float(m.group(2))
                           for c in cats):
                    cats.append({'page': pages[j], 'name': name,
                                 'score': float(m.group(2)),
                                 'kind': 'cat', 'line': j})
            m = re.match(r'^\s*\d+[、.]\s*([\u4e00-\u9fff]{2,8}部分)'
                         r'(?:[（(][^）)]*[）)])?\s*总分\s*'
                         r'(\d+(?:\.\d+)?)\s*分', s)
            if m:
                name = _col_clean(m.group(1))
                if not any(c['name'] == name for c in cats):
                    cats.append({'page': pages[j], 'name': name,
                                 'score': float(m.group(2)),
                                 'kind': 'cat', 'line': j})
        rows = []
        for j in range(a, b):
            l = lines[j]
            s = l.strip()
            score = None
            # 评分范围：0～5分 (range header precedes the row);
            # round16: non-zero lower bound 1～10分 is also a range.
            m = re.search(r'评分范围[:：]?\s*\d+(?:\.\d+)?\s*[～~\-]\s*'
                          r'(\d+(?:\.\d+)?)\s*分', s)
            if m:
                rows.append([j, float(m.group(1)), 'range'])
                continue
            # right-column token at line end: bare / 0-X / 1-X / X分
            # (round16: 1-10 tier range; column-position guard below
            # keeps 得4-5分 standard text out)
            m = re.search(r'(?:^|\s{2,})(?:\d+(?:\.\d+)?\s*[-~～]\s*)?'
                          r'(\d+(?:\.\d+)?)\s*分?\s*$', l)
            if m:
                # token must sit in right column (digit position);
                # round16: a wide gap (>=5 spaces) before the token
                # marks a score-column token even when the standard
                # text ends with 得 (…认证证书得         3).
                gap = len(l[:m.start(1)]) - len(l[:m.start(1)].rstrip())
                if m.start(1) >= 24 and (gap >= 5 or not re.search(
                        r'得\s*$|满分\s*$|扣\s*$|最高\s*$|每.{0,6}$',
                        l[:m.start(1)])):
                    score = float(m.group(1))
            # middle-column X分 followed by standard text (07 style)
            if score is None:
                m = re.match(r'^\s{0,10}(\d+(?:\.\d+)?)\s*分\s{2,}\S', l)
                if m:
                    score = float(m.group(1))
            # round16: left name + X分 + standard text on one line
            # （服务团队   9分   投标供应商公章）: preset the name.
            preset = None
            if score is None:
                m = re.match(r'^\s{0,4}([\u4e00-\u9fff]{2,8})\s+'
                             r'(\d+(?:\.\d+)?)\s*分(?:\s{2,}\S|\s*$)', l)
                if m and not _NAME_FRAG_BAD.search(m.group(1)):
                    score = float(m.group(2))
                    preset = _col_clean(m.group(1))
            # score alone on its line
            if score is None:
                m = re.match(r'^\s*(\d+(?:\.\d+)?)\s*分\s*$', l)
                if m and float(m.group(1)) <= 60:
                    score = float(m.group(1))
            if score is not None and 0 < score <= 60:
                if re.search(r'合计|总分|满分\s*100', s):
                    continue
                # bare page number in right column: neighbours are
                # blank / repeated header / marker remnants
                if re.fullmatch(r'\d+', s):
                    nb = [lines[k].strip() for k in (j - 1, j + 1)
                          if 0 <= k < len(lines)]
                    if any(not x or _SCOL_HEADER.search(x)
                           or x in ('分', '值') for x in nb):
                        continue
                rows.append([j, score, 'col', preset])
        # name fragments: left-column short CJK lines in the window
        # between neighbouring score rows (vertically centred names
        # can sit ~10 lines from the score token).
        def frag_at(k, allow_heading=False):
            l = lines[k]
            if _col_xoff(l) > 16:
                return None
            t = l.strip()
            # round16: standalone category fragments in the far-left
            # column （商务/技术/部分） pollute item names; 价格 alone
            # can be a real item name and stays.
            if t in ('商务', '技术', '综合', '部分', '经济'):
                return None
            m = re.match(r'^[一二三四五六七八九十]+、'
                         r'([\u4e00-\u9fff]{3,16})[:：]$', t)
            if m and (_col_xoff(l) <= 10 or allow_heading):
                return _col_clean(m.group(1))
            m = re.match(r'^(?:\d+\s+)?([\u4e00-\u9fff、，（）]{2,12})$', t)
            if m and not _NAME_FRAG_BAD.search(m.group(1)) \
                    and _col_clean(m.group(1)) not in (
                        '商务', '技术', '综合', '部分', '经济'):
                return _col_clean(m.group(1))
            # left fragment followed by standard text / score token
            m = re.match(r'^\s*(?:\d+\s+)?([\u4e00-\u9fff、]{2,12})'
                         r'\s{2,}\S', l)
            if m and _col_xoff(l) <= 10 \
                    and not _NAME_FRAG_BAD.search(m.group(1)) \
                    and _col_clean(m.group(1)) not in (
                        '商务', '技术', '综合', '部分', '经济'):
                return _col_clean(m.group(1))
            # round16: name fragment separated from standard text by
            # a single space (资源配备计划（劳 资源配备计划合理… /
            # 14   质量工期承诺 质量工期承诺满足…); fragment sits in
            # the name column x 4-16, standard remainder is long.
            m = re.match(r'^(\s{4,16})([\u4e00-\u9fff、]{3,12})'
                         r'(?:（[\u4e00-\u9fff、]{0,6})?\s(\S.{7,})$', l)
            if m and not _NAME_FRAG_BAD.search(m.group(2)):
                return _col_clean(m.group(2))
            m = re.match(r'^\s*\d+\s{2,}([\u4e00-\u9fff、]{3,12})'
                         r'\s(\S.{7,})$', l)
            if m and not _NAME_FRAG_BAD.search(m.group(1)):
                return _col_clean(m.group(1))
            return None
        used_name_lines = set()
        row_lines = [r[0] for r in rows]
        for idx, row in enumerate(rows):
            j, score, kind = row[0], row[1], row[2]
            preset = row[3] if len(row) > 3 else None
            if preset:
                items.append({'page': pages[j], 'name': preset[:20],
                              'score': score, 'kind': 'item',
                              'line': j})
                continue
            lo = row_lines[idx - 1] + 1 if idx > 0 else a
            hi = row_lines[idx + 1] if idx + 1 < len(rows) else b
            lo = max(a, lo, j - 22)
            hi = min(b, hi, j + 23)
            fr = []
            for k in range(lo, hi):
                if k in used_name_lines:
                    continue
                t = frag_at(k)
                if t:
                    fr.append((k, t))
            if not fr:
                # same name reused for a second sub-row （技术指标响应
                # 14+16): allow reusing the fragment line; round16:
                # also allow a 一、名称： heading in the standard
                # column as last resort （二、多媒体…服务方案：).
                for k in range(lo, hi):
                    t = frag_at(k, allow_heading=True)
                    if t:
                        fr.append((k, t))
            if not fr:
                continue
            fr.sort(key=lambda kt: (abs(kt[0] - j), kt[0]))
            # take closest fragments that form a contiguous-ish name
            chosen = [fr[0]]
            for k, t in fr[1:]:
                if len(chosen) >= 3:
                    break
                if abs(k - chosen[0][0]) <= 6:
                    chosen.append((k, t))
            chosen.sort()
            name = ''.join(t for _, t in chosen)
            name = re.sub(r'^(价格部分|商务部分|技术部分|综合部分)', '',
                          name)
            name = re.sub(r'(价格部分|商务部分|技术部分)$', '', name)
            if len(name) < 2:
                continue
            for k, _ in chosen:
                used_name_lines.add(k)
            items.append({'page': pages[j], 'name': name[:20],
                          'score': score, 'kind': 'item', 'line': j})
    # dedupe identical name+score (repeated header regions)
    by_name = {}
    for it in items:
        by_name.setdefault(it['name'], set()).add(it['score'])
    seen_name = {}
    for it in items:
        if len(by_name[it['name']]) > 1:
            seen_name[it['name']] = seen_name.get(it['name'], 0) + 1
            it['name'] = it['name'] + ('一二三四五六七八九十'[seen_name[it['name']] - 1] if seen_name[it['name']] <= 10 else str(seen_name[it['name']]))
    uniq = []
    for it in items:
        if any(u['name'] == it['name'] and u['score'] == it['score']
               and abs(u['line'] - it['line']) <= 6 for u in uniq):
            continue
        uniq.append(it)
    return cats, uniq

# --- round16 middle/left-column score lane ---------------------------
# Layouts the right-column lane cannot see (pool A design, column
# guards): 序号/评分因素/分值/评分标准 with bare score at x19-23
# (23), 序号+中列X分 with name fragments around (24),
# 评审要素及分值一览表 with left name fragments + left score +
# 主/客观分 right (25), 序号/项目/分项标准 and 评分因素/评分标准
# two-column tables with 名称（X分）on its own line (17/10).
_MID_HEADER = re.compile(
    r'序号.*评分因素.*分值|序号.*项目.*分项标准|'
    r'评审要素及分值一览表|^\s*评分因素\s+评分标准\s*$|'
    r'详细评审表')
_MID_END = re.compile(r'合同条款及格式|响应文件格式|投标文件格式|'
                      r'第[一二三四五六七]部分|第[一二三四五六]章|'
                      r'评标委员会全体成员签字|备注：以上|'
                      r'最小评分单位|拟签订的合同')
_MID_CAT = re.compile(r'^(价格部分|商务部分|技术部分|综合部分|'
                      r'经济部分|商务技术部分)$')
_MID_NAME_BAD = re.compile(r'评审|标准|说明|供应商|响应文件|根据|'
                           r'提供|满足|完整|合理|针对|缺陷|缺失|不得分|'
                           r'满分|基准价|报价得分|得分|扣|分）|（\d|'
                           r'第\d+页|详见|按照|统一|公式|计算|公章|电子版|复印件|加盖|序号')


def _mid_frags(lines, lo, hi, xmax=10):
    """Left-column name fragments in [lo,hi): short CJK tokens at
    x<=xmax, alone or before standard text; category fragments and
    standard-column words excluded."""
    out = []
    for k in range(lo, hi):
        l = lines[k]
        if _col_xoff(l) > xmax:
            continue
        t = l.strip()
        if t in ('商务', '技术', '综合', '部分', '经济', '价格',
                 '评审内容', '评审标准', '赋分依据', '名称', '分值', '最高'):
            continue
        m = re.match(r'^([\u4e00-\u9fff、]{1,7})$', t)
        if not m:
            m = re.match(r'^\s*([\u4e00-\u9fff、]{1,7})\s{2,}\S', l)
            if m and _col_xoff(l) > 10:
                m = None
        if m and not _MID_NAME_BAD.search(m.group(1)) \
                and _col_clean(m.group(1)) not in (
                    '名称', '分值', '最高', '评审要素', '评分因素'):
            out.append((k, _col_clean(m.group(1))))
    return out


def _parse_midcol(lines, pages):
    cats, items = [], []
    regions = []
    for i, l in enumerate(lines):
        if _MID_HEADER.search(l) and len(l.strip()) < 80:
            end = min(len(lines), i + 560)
            for j in range(i + 8, end):
                if _MID_END.search(lines[j]) and len(lines[j].strip()) <= 40 \
                        and not re.search(r'提供|按照|进行评价|应当|须', lines[j]):
                    end = j
                    break
            regions.append((i, end))
    merged = []
    for a, b in sorted(regions):
        if merged and a < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    for a, b in merged:
        rows = []  # [line, name-or-None, score, kind]
        for j in range(a, b):
            l = lines[j]
            s = l.strip()
            # category heading: 商务部分（21分）centred, or
            # 价格部分/(10分) two-line left column
            m = re.search(r'(价格部分|商务部分|技术部分|综合部分|'
                          r'经济部分)\s*[（(](\d+(?:\.\d+)?)\s*分[）)]', s)
            if m and _col_xoff(l) <= 24 and len(s) <= 30:
                rows.append([j, m.group(1), float(m.group(2)), 'cat'])
                continue
            m = re.match(r'^(价格部分|商务部分|技术部分|综合部分)\s*$', s)
            if m and _col_xoff(l) <= 4:
                for k in range(j + 1, min(b, j + 3)):
                    cm = re.match(r'^\s*[（(](\d+(?:\.\d+)?)\s*分[）)]',
                                  lines[k])
                    if cm:
                        rows.append([j, m.group(1),
                                     float(cm.group(1)), 'cat'])
                        break
                continue
            # vertical category fragments 技/术/部/分/(15分) and
            # 综合部/分（15分）split: handled by cat completion in
            # extract(); here only record the score line as cat if
            # fragments above spell a category.
            # left score + 主/客观分 right (25 style)
            m = re.match(r'^([\u4e00-\u9fff]{2,5})\s+'
                         r'(\d+(?:\.\d+)?)\s{2,}.*(主观分|客观分)\s*$', l)
            if m:
                rows.append([j, None, float(m.group(2)), 'left'])
                continue
            m = re.match(r'^\s{4,8}(\d+(?:\.\d+)?)\s{2,}'
                         r'.*(主观分|客观分)\s*$', l)
            if m:
                rows.append([j, None, float(m.group(1)), 'left'])
                continue
            # seq + middle score (24 style): 1            10 分
            m = re.match(r'^\s*\d+\s{4,}(\d+(?:\.\d+)?)\s*分'
                         r'(?:\s{2,}.*)?$', l)
            if m and float(m.group(1)) <= 60:
                rows.append([j, None, float(m.group(1)), 'seqmid'])
                continue
            # seq + name + score: 2    企业资质    3分
            m = re.match(r'^\s*\d+\s{2,}([\u4e00-\u9fff、]{2,10})'
                         r'\s{2,}(\d+(?:\.\d+)?)\s*分\s*$', l)
            if m and not _MID_NAME_BAD.search(m.group(1)):
                rows.append([j, _col_clean(m.group(1)),
                             float(m.group(2)), 'item'])
                continue
            # score alone in middle column (23 style):
            # '                   10' / '          10   性，得7分；'
            m = re.match(r'^\s{6,20}(\d+(?:\.\d+)?)'
                         r'(?:\s{2,}\S.*|\s*)$', l)
            if m and float(m.group(1)) <= 30:
                nb = [lines[k].strip() for k in (j - 1, j + 1)
                      if a <= k < b]
                if not any(not x for x in nb):
                    rows.append([j, None, float(m.group(1)), 'seqmid'])
                    continue
            # name + bare middle score at line end / before standard
            # (23 style): score digit column x14-32
            m = re.match(r'^(\s*)([\u4e00-\u9fff、]{2,14})\s{2,}'
                         r'(\d+(?:\.\d+)?)(?:\s{2,}\S.*|\s*)$', l)
            if m and 6 <= m.start(3) <= 32 and (len(m.group(1)) >= 4 or len(m.group(2)) >= 4) \
                    and not _MID_NAME_BAD.search(m.group(2)) \
                    and float(m.group(3)) <= 60:
                name = _col_clean(m.group(2))
                kind = 'cat' if _MID_CAT.match(name) else 'item'
                rows.append([j, name, float(m.group(3)), kind])
                continue
            # name（X分）same line, name column x4-20 (17/10 style);
            # numbered sub-items 1.项目负责人（5分）: included
            m = re.match(r'^(\s*)(?:\d+[.、]\s*)?'
                         r'([\u4e00-\u9fff、]{2,14})\s*'
                         r'[（(](\d+(?:\.\d+)?)\s*分[）)]', l)
            if m and 4 <= len(m.group(1)) <= 20 \
                    and not _MID_NAME_BAD.search(m.group(2)) \
                    and float(m.group(3)) <= 60 \
                    and not re.search(r'[）)]\s*不得分', l) \
                    and not m.group(2).endswith('要求') \
                    and not (re.match(r'^\s*\d+[.、]', l)
                             and len(m.group(1)) > 9
                             and not re.search(r'[）)]\s*[：:]', l)):
                name = _col_clean(m.group(2))
                kind = 'cat' if _MID_CAT.match(name) else 'item'
                rows.append([j, name, float(m.group(3)), kind])
                continue
            # split paren: 企业信誉（18 / 分）next line
            m = re.match(r'^(\s*)(?:[\u4e00-\u9fff]{1,3}\s+)?'
                         r'([\u4e00-\u9fff、]{2,14})\s*'
                         r'[（(](\d+(?:\.\d+)?)(?:\s+\S.*|\s*)$', l)
            if m and 4 <= len(m.group(1)) <= 20 and j + 1 < b and \
                    re.match(r'^\s*分[）)]', lines[j + 1]):
                rows.append([j, _col_clean(m.group(2)),
                             float(m.group(3)), 'item'])
                continue
            # price item embedded after category fragments:
            # 2.1    部分 投标报价（10分）
            m = re.search(r'(投标报价|报价得分)\s*[（(]'
                          r'(\d+(?:\.\d+)?)\s*分[）)]', l)
            if m and _col_xoff(l) <= 20:
                rows.append([j, m.group(1), float(m.group(2)),
                             'item'])
                continue
            # （X分）line start (possibly second token after a
            # category （75分）), name token on previous lines (17/10)
            parens = list(re.finditer(
                r'[（(](\d+(?:\.\d+)?)\s*分[）)]', l))
            if parens and _col_xoff(l) <= 20 and \
                    parens[0].start() <= 24 and \
                    not re.search(r'要求\s*[（(]\d', l):
                for pm in parens[:2]:
                    score = float(pm.group(1))
                    if score > 100:
                        continue
                    # category fragments above/left spell a category
                    frag_text = ''.join(
                        tok for k in range(max(a, j - 3), j)
                        for tok in re.findall(
                            r'[\u4e00-\u9fff]+', lines[k][:26]))
                    frag_text += l[:pm.start()]
                    cat_m = re.search(
                        r'(价格部分|商务部分|技术部分|综合部分|'
                        r'经济部分)', re.sub(r'\s+', '', frag_text))
                    if cat_m and score >= 10 and pm is parens[0]:
                        rows.append([j, cat_m.group(1), score, 'cat'])
                        continue
                    if score > 60:
                        continue
                    # name fragments on previous lines, assembled
                    frags = []
                    for k in range(j - 1, max(a, j - 5), -1):
                        if re.search(r'[（(]\d+(?:\.\d+)?\s*分[）)]',
                                     lines[k]) and k < j - 1:
                            break
                        tm = re.match(
                            r'^\s{0,20}([\u4e00-\u9fff、]{2,14})'
                            r'(?:\s{2,}|\s(?=\S)|$)', lines[k])
                        if not tm:
                            tm = re.match(
                                r'^\s{4,20}([\u4e00-\u9fff、]{2,12}?'
                                r'(?:情况|方案|要求|能力|制度|预案|'
                                r'业绩|认证|服务|管理))'
                                r'(?=[\u4e00-\u9fff])', lines[k])
                        if tm and not _MID_NAME_BAD.search(
                                tm.group(1)) and \
                                _col_xoff(lines[k]) <= 20:
                            frags.append((_col_clean(tm.group(1)),
                                          _col_xoff(lines[k])))
                            if len(frags) >= 2:
                                break
                    name = None
                    if frags:
                        # nearest fragment first; prepend the one
                        # above it when both are short and in the
                        # same column （质量控制和保+障措施）; a far
                        # -left category fragment （综合部） must not
                        # glue onto the item name.
                        name = frags[0][0]
                        if len(frags) > 1 and len(frags[0][0]) <= 6 \
                                and len(frags[1][0]) <= 8 \
                                and abs(frags[0][1] - frags[1][1]) <= 4:
                            name = frags[1][0] + frags[0][0]
                    if name:
                        kind = 'cat' if _MID_CAT.match(name) else 'item'
                        rows.append([j, name, score, kind])
                continue
        # assign names to fragment rows from windows between rows
        rows.sort(key=lambda r: r[0])
        # drop duplicate row lines (first pattern wins)
        seen_line = set()
        uniq_rows = []
        for r in rows:
            key = (r[0], r[1], r[2])
            if key in seen_line:
                continue
            seen_line.add(key)
            uniq_rows.append(r)
        rows = uniq_rows
        for idx, (j, name, score, kind) in enumerate(rows):
            if kind == 'cat':
                if not any(c['name'] == name and c['score'] == score
                           for c in cats):
                    cats.append({'page': pages[j], 'name': name,
                                 'score': score, 'kind': 'cat',
                                 'line': j})
                if name in ('价格部分', '投标报价') and not any(
                        i['name'] in ('投标报价', '报价', '价格',
                                      '价格部分')
                        and i['score'] == score for i in items):
                    items.append({'page': pages[j], 'name': name,
                                  'score': score, 'kind': 'item',
                                  'line': j})
                continue
            if name is None:
                lo = rows[idx - 1][0] + 1 if idx > 0 else a
                hi = rows[idx + 1][0] if idx + 1 < len(rows) else b
                if kind == 'seqmid':
                    fr = _mid_frags(lines, max(lo, j - 3),
                                    min(hi, j + 4), xmax=10)
                else:  # left: name fragments sit within +-4 lines
                    fr = _mid_frags(lines, max(lo, j - 4),
                                    min(hi, j + 5), xmax=6)
                # fragments on the score line itself (考核 4.5 …)
                sm = re.match(r'^([\u4e00-\u9fff]{2,5})\s+\d', lines[j])
                if sm and not any(k == j for k, _ in fr):
                    fr.append((j, _col_clean(sm.group(1))))
                    fr.sort()
                name = ''.join(t for _, t in fr)
                # dedupe contained repeats （服务方案+方案）
                if len(name) > 4:
                    for cut in range(2, len(name) // 2 + 1):
                        if name.endswith(name[-cut:]) and \
                                name.count(name[-cut:]) > 1 and \
                                name[:-cut].endswith(name[-cut:]):
                            name = name[:-cut]
                            break
            if not name or len(name) < 2:
                continue
            items.append({'page': pages[j], 'name': name[:20],
                          'score': score, 'kind': 'item', 'line': j})
    # dedupe identical name+score on nearby lines
    uniq = []
    for it in items:
        if any(u['name'] == it['name'] and u['score'] == it['score']
               and abs(u['line'] - it['line']) <= 6 for u in uniq):
            continue
        uniq.append(it)
    return cats, uniq



PARSE_ERRORS = []

def extract(text):
    PARSE_ERRORS.clear()
    raw_lines = text.splitlines()
    lines = [MARKER.sub("", ln).translate(str.maketrans(
        "０１２３４５６７８９．", "0123456789.")) for ln in raw_lines]
    region = scoring_region(lines)
    pages, page = [], "?"
    for ln in raw_lines:
        m = MARKER.search(ln)
        if m:
            page = m.group(1).replace("p.", "")
        pages.append(page)
    anchors, cats, items = [], [], []
    seen_cat, seen_item = set(), set()

    def add_cat(name, score, i):
        name = clean_name(name)
        if not name_ok(name) or score <= 0 or score > 1000:
            return
        # Row identity includes line: same name+score on different
        # lines are distinct rows, not duplicates (audit H14).
        key = (name, score, i)
        if key not in seen_cat:
            seen_cat.add(key)
            cats.append({"page": pages[i], "name": name, "score": score,
                         "kind": "cat", "line": i})

    def add_item(name, score, i):
        name = clean_name(name)
        if score <= 0 or score > 1000:
            return
        if not name_ok(name):
            name = "条目(名待核)"
        key = (name, score, i)
        if key not in seen_item:
            seen_item.add(key)
            items.append({"page": pages[i], "name": name, "score": score,
                          "kind": "item", "line": i})

    def add_row(name, score, i, force_cat=False):
        name = clean_name(name)
        if name in ("投标报价", "价格分", "报价分"):
            add_cat(name, score, i)
            add_item(name, score, i)
        elif force_cat or CAT_NAME.match(name):
            add_cat(name, score, i)
            # a category that is also a leaf （投标报价10 under its own
            # category) still needs its leaf row for the item sum;
            # handled by caller when the row is a table leaf.
        else:
            add_item(name, score, i)

    # --- DOCX cell-sequence table: header then seq/name/std.../score
    for i in range(len(lines) - 3):
        window = [clean_name(x) for x in lines[i:i + 6]]
        if not (any(w in ("评分项", "评审因素", "评分因素", "评审内容")
                    for w in window)
                and any(w in ("分值", "分数", "得分") for w in window)):
            continue
        j = i + 1
        while j < len(lines) and lines[j].strip() in (
                "序号", "评分项", "评审因素", "评分因素", "评审依据及标准",
                "评审标准", "标准", "分值", "分数", "得分", "备注"):
            j += 1
        rows, expect = 0, 1
        while j < len(lines) - 2 and rows < 60:
            if lines[j].strip() != str(expect):
                break
            name = clean_name(lines[j + 1])
            k = j + 2
            score = None
            while k < min(j + 40, len(lines)):
                s = lines[k].strip()
                if re.fullmatch(r"\d+(?:\.\d+)?", s) and \
                        lines[k + 1].strip() == str(expect + 1) \
                        if k + 1 < len(lines) else False:
                    score = float(s)
                    break
                if re.fullmatch(r"\d+(?:\.\d+)?", s) and k > j + 2 and \
                        float(s) <= 60 and rows >= 0 and \
                        (k + 1 >= len(lines)
                         or lines[k + 1].strip() in
                         (str(expect + 1), "备注", "")
                         or re.match(r"^(备注|\d+(\.\d+)?\s*(价格|商务|技术))",
                                     lines[k + 1].strip())):
                    score = float(s)
                    break
                k += 1
            if score is None or not name_ok(name):
                break
            add_item(name, score, j)
            rows += 1
            expect += 1
            j = k + 1
        if rows >= 3:
            break

    anchor_block_until = -1
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            continue
        for am in ANCHOR.finditer(s):
            if re.search(r'部分[^。；]{0,14}总分|标总分|总分值|考核|绩效|'
                         r'得分满分|报价[^。；]{0,6}满分|'
                         r'(?:总分|满分)\s*[:：]?\s*\d+(?:\.\d+)?\s*分\s*'
                         r'(?:以下|以内|不超过|封顶)', s):  # r32D 阈值非总分
                continue
            # round16: 考核评分总分100 (performance appraisal, not
            # tender scoring) -- context in the previous two lines.
            ctx = "".join(lines[max(0, i - 2):i])
            if re.search(r'考核|绩效|满意度|扣分制', ctx) and \
                    '评分标准' not in ctx and '评标' not in ctx:
                continue
            val = float(am.group(1) or am.group(2)) if (am.group(1) or am.group(2)) else 100.0
            if 10 <= val <= 1000:
                anchors.append((pages[i], s[:60], val))
        for am in ANCHOR_CN.finditer(s):  # round23 S07
            if re.search(r'部分[^。；]{0,14}总分|考核|绩效', s):
                continue
            val = _cn_total(am.group(1))
            if 10 <= val <= 1000:
                anchors.append((pages[i], s[:60], val))
        # round16: 分值比重 row under a 总分 column header:
        # 评分因素 经济部分 商务、技术部分 总分 / 分值比重 10分 90分 100分
        wm2 = re.match(r'^\s*分值比重\s+(?:\d+(?:\.\d+)?\s*分\s+)+'
                       r'(\d+(?:\.\d+)?)\s*分\s*$', s)
        if wm2 and '总分' in "".join(lines[max(0, i - 2):i]):
            anchors.append((pages[i], s[:60], float(wm2.group(1))))
        if re.search(r"分值构成|分值组成|共\s*\d+\s*分[，,].{0,4}其中|"
                     r"评分标准[:：]共", s):
            anchor_block_until = i + 6
        # inline composition: 其中商务技术分 90 分，价格分 10 分
        if "其中" in s and s.count("分") >= 2:
            for name, score in re.findall(
                    r"([一-鿿]{2,10}?)\s*(\d+(?:\.\d+)?)\s*分", s):
                name = re.sub(r"^其中", "", name)
                if not re.search(r"共|总|满", name):
                    add_cat(name, float(score), i)
            # round30 D: no continue -- rest of line may carry items
        # weight category: 技术部分的权重占 50%
        wm = re.search(r"([一-鿿]{2,10}?)(?:的)?权重占\s*(\d+(?:\.\d+)?)\s*%",
                       s)
        if wm:
            add_cat(wm.group(1), float(wm.group(2)), i)
            continue
        # colon row: 施工组织设计：35分 / （1）投标报价：10分
        if i <= anchor_block_until:
            for name, score in re.findall(
                    r"(?:（\d+）|\(\d+\))\s*([一-鿿]{2,10})[:：]"
                    r"\s*(\d+(?:\.\d+)?)\s*分", s):
                add_cat(name, float(score), i)
        cm = re.match(r"^\s*(?:（\d+）|\(\d+\)|\d+[.、])?\s*"
                      r"([一-鿿]{2,14})[:：]\s*(\d+(?:\.\d+)?)\s*分\s*$", s)
        if cm and not SUBCRIT.search(s) and \
                (i in region or i <= anchor_block_until):
            if cm.group(1) in ("投标报价", "价格分", "报价分"):
                add_cat(cm.group(1), float(cm.group(2)), i)
                add_item(cm.group(1), float(cm.group(2)), i)
            else:
                add_row(cm.group(1), float(cm.group(2)), i,
                        force_cat=i <= anchor_block_until)
            continue
        # parenthesized rows: a line may carry category+item or
        # item+tier parens together; handle each, skip tiers.
        if i in region:
            parens = list(re.finditer(
                r"[（(]\s*(?:满分\s*)?(?:(\d+(?:\.\d+)?)\s*[-~]\s*)?"
                r"(\d+(?:\.\d+)?)\s*分\s*[）)]", s))
            split_m = re.search(
                r"[（(]\s*(?:满分\s*)?(\d+(?:\.\d+)?)\s*[；;]?\s*$", s)
            if split_m and any(re.match(r"^\s*分\s*[）)]", lines[j])
                               for j in range(i + 1,
                                              min(i + 4, len(lines)))):
                parens.append(split_m)
            for pm in parens:
                # round30 D: inverted range (25-13分) is not a score
                if pm.re.groups >= 2 and pm.group(1) and \
                        float(pm.group(1)) > float(pm.group(2)):
                    continue
                score = float(pm.group(pm.re.groups))
                # round23 S08: 本包适用上限明示时不得取区间上限
                _ap = re.search(r"(?:本包|本标段|本项目)[^。；]{0,12}?"
                                r"(?:仅适用|适用|上限为?|取)\s*"
                                r"(\d+(?:\.\d+)?)\s*分", s)
                if _ap:
                    score = float(_ap.group(1))
                before = clean_name(s[:pm.start()])
                seg = re.split(r"[。；;：:]", before)[-1]
                seg = re.sub(r"^.*[）)]", "", seg)
                # trailing name after standard-text column: last token
                tokens = [t for t in re.split(r"\s+", s[:pm.start()].strip())
                          if t]
                if tokens:
                    last = clean_name(re.sub(r"[（(]\d.*$", "",
                                             tokens[-1]))
                    if name_ok(last) and len(last) <= 14:
                        seg = last
                if TIER.match(seg) or seg.endswith(("证", "证书")) \
                        or "颁发" in seg:
                    continue
                name = seg
                if name_ok(name) and len(name) <= 4:
                    for j in range(i - 1, max(i - 3, -1), -1):
                        prev = clean_name(lines[j])
                        # round23 S10: 标准单元格短语不得拼入行名
                        if re.search(r"承诺|条件|要求|无需|不得|应当|必须",
                                     prev):
                            continue
                        if name_ok(prev) and len(prev) + len(name) <= 16:
                            name = prev + name
                            break
                if not name_ok(name) and (len(seg) > 14 or
                        re.search(r"颁发|持有|得\s*\d", s[:pm.start()])):
                    continue
                if not name_ok(name):
                    name = ""
                    for j in range(i - 1, max(i - 4, -1), -1):
                        prev = clean_name(lines[j])
                        if name_ok(prev):
                            name = prev
                            if j - 1 >= 0:
                                prev2 = clean_name(lines[j - 1])
                                if name_ok(prev2) and len(prev2) <= 8 \
                                        and not re.search(
                                            r"\d|。", lines[j - 1]):
                                    cand = prev2 + prev
                                    if len(cand) <= 16:
                                        name = cand
                            break
                        # name token embedded in a standard-text line
                        toks = [clean_name(t) for t in
                                re.split(r"\s{2,}", lines[j].strip())]
                        toks = [t for t in toks if name_ok(t)
                                and len(t) <= 10]
                        if toks:
                            name = toks[0]
                            break
                if name and not TIER.match(name) and score <= 1000 and \
                        (score <= 60 or CAT_NAME.match(name)
                         or any(a[2] > 100 for a in anchors)):
                    if "满分" in s[max(0, pm.start() - 2):pm.end()] \
                            and CAT_NAME.match(name) and name not in (
                                "投标报价", "价格分", "报价分"):
                        add_cat(name, score, i)
                    else:
                        add_row(name, score, i)
            sm2 = re.search(r"([一-鿿]{2,14})[（(](\d+(?:\.\d+)?)\s", s)
            if sm2 and i + 1 < len(lines) and re.match(
                    r"^\s*分\s*[）)]", lines[i + 1]) and \
                    not TIER.match(sm2.group(1)):
                add_row(sm2.group(1), float(sm2.group(2)), i)
            if parens:
                continue
        if i in region:
            bn = re.match(r"^(\d+(?:\.\d+)?)\s{2,}\S", s)
            if bn and float(bn.group(1)) <= 60 and any(
                    lines[j].strip().startswith("分")
                    for j in range(i + 1, min(i + 4, len(lines)))):
                for j in range(i + 1, min(i + 4, len(lines))):
                    cand = clean_name(lines[j])
                    if name_ok(cand) and not lines[j].strip().startswith("分"):
                        add_row(cand, float(bn.group(1)), i)
                        break
                continue
        # bare-number / next-line-分 split score with name lookback
        if i in region and re.fullmatch(r"\d+(?:\.\d+)?", s) and \
                any(lines[j].strip().startswith("分")
                    for j in range(i + 1, min(i + 4, len(lines)))):
            for j in list(range(i - 1, max(i - 4, -1), -1)) + \
                    list(range(i + 1, min(i + 4, len(lines)))):
                cand = clean_name(lines[j])
                if name_ok(cand) and not re.match(r"^分", lines[j].strip()):
                    add_row(cand, float(s), i)
                    break
            continue
        if i in region:
            sq = re.match(r"^\d+\s+(\d+(?:\.\d+)?)\s*分\s*$", s)
            if sq:
                parts = []
                for j in range(i - 1, max(i - 4, -1), -1):
                    prev = clean_name(lines[j])
                    if name_ok(prev) and len(prev) <= 8:
                        parts.append(prev)
                    elif prev:
                        toks = [clean_name(t) for t in
                                re.split(r"\s{2,}", lines[j].strip())]
                        toks = [t for t in toks if name_ok(t)
                                and len(t) <= 8]
                        if toks:
                            parts.append(toks[-1])
                        break
                if parts:
                    add_row("".join(reversed(parts)),
                            float(sq.group(1)), i)
                    continue
        # end-of-line item: 项目业绩 3分 (region only, short name)
        if i in region:
            mm = re.match(r"^([一-鿿]{2,14})\s+(\d+(?:\.\d+)?)\s*分\s*$", s)
            if mm:
                add_row(mm.group(1), float(mm.group(2)), i)
                continue
            mid = re.match(r"^\s*([一-鿿]{2,12})\s{2,}(\d+(?:\.\d+)?)"
                           r"\s*分(?:\s|$)", ln)
            if not mid:
                mn2 = re.match(r"^\s*([一-鿿]{2,12})\s{2,}"
                               r"(\d+(?:\.\d+)?)\s{2,}\S", ln)
                if mn2 and float(mn2.group(2)) <= 60 and any(
                        re.search(r"(^|\s)分(\s|$)", lines[j])
                        for j in range(i + 1, min(i + 4, len(lines)))):
                    name = mn2.group(1)
                    for j in range(i - 1, max(i - 3, -1), -1):
                        prev = clean_name(lines[j])
                        if name_ok(prev) and len(prev) <= 6:
                            name = prev + name
                            break
                    add_row(name, float(mn2.group(2)), i)
                    continue
                # 名称  29  (分 on a following line: split score column)
                mn = re.match(r"^\s*([一-鿿]{2,12})\s{2,}"
                              r"(\d+(?:\.\d+)?)\s*$", ln)
                if mn and any("分" in lines[j]
                              for j in range(i + 1, min(i + 4, len(lines)))):
                    name = mn.group(1)
                    for j in range(i - 1, max(i - 3, -1), -1):
                        prev = clean_name(lines[j])
                        if name_ok(prev) and len(prev) <= 6:
                            name = prev + name
                            break
                    add_row(name, float(mn.group(2)), i)
                    continue
            if mid:
                add_row(mid.group(1), float(mid.group(2)), i)
    # dedup categories: 报价30 vs 投标报价30 (containment, same score)
    dedup_cats = []
    for c in sorted(cats, key=lambda c: -len(c["name"])):
        if any(c["score"] == d["score"] and
               (c["name"] in d["name"] or d["name"] in c["name"])
               for d in dedup_cats):
            continue
        dedup_cats.append(c)
    cats[:] = dedup_cats
    seen_cat.clear()
    seen_cat.update((c["name"], c["score"], c["line"]) for c in cats)
    # category-shaped items are parents, not leaves: move to cats
    items = [it for it in items if not any(
        it["score"] == c["score"] and it["score"] >= 20
        and it["name"] != c["name"]
        and any(core in it["name"] for core in
                ("技术标", "商务标", "技术部分", "商务部分"))
        for c in cats)]
    leaves = []
    for it in items:
        if CAT_NAME.match(it["name"]) and \
                (it["name"], it["score"]) not in seen_cat:
            # keep as leaf too if no other leaf shares its score block;
            # simplest safe rule: parent rows duplicate category sum,
            # so move them out of leaves.
            add_cat(it["name"], it["score"], it["line"])
        else:
            leaves.append(it)
    # round14: column lane wins when it reconciles to ~100 and the
    # legacy lane does not, or when it is strictly finer at same sum.
    try:
        col_cats, col_items = _parse_column(lines, pages)
    except Exception as _e:  # round30 D: parse failure != no match
        PARSE_ERRORS.append("column:" + type(_e).__name__)
        col_cats, col_items = [], []
    col_sum = sum(i["score"] for i in col_items)
    leaf_sum = sum(i["score"] for i in leaves)
    if len(col_items) >= 5 and 90 <= col_sum <= 110 and (
            not (90 <= leaf_sum <= 110) or len(col_items) > len(leaves)):
        leaves = col_items
        if abs(sum(c["score"] for c in col_cats) - col_sum) < 0.01:
            cats = col_cats
        elif col_cats:
            # round16: column cats missing only the price category
            # （商务30+技术60, price leaf 投标报价10 in items):
            # complete cats from the price leaf, then adopt.
            csum = sum(c["score"] for c in col_cats)
            for it in col_items:
                if it["name"] in ("投标报价", "报价", "价格", "价格分",
                                  "报价得分") and \
                        abs(csum + it["score"] - col_sum) < 0.01:
                    cats = col_cats + [{"page": it["page"],
                                        "name": it["name"],
                                        "score": it["score"],
                                        "kind": "cat",
                                        "line": it["line"]}]
                    break
    # round15: right-column lane + numbered range headings
    # （2、展览展示设计方案（13-25分）max is the item score;
    # 打分区间 tier rows are sub-criteria, never items).
    leaves = [i for i in leaves if '打分区间' not in i['name']]
    range_items = []
    for i, ln in enumerate(lines):
        m = re.match(r'^\s*\d+[、.]\s*([\u4e00-\u9fff]{3,20})'
                     r'[（(](\d+(?:\.\d+)?)\s*[-~～]\s*'
                     r'(\d+(?:\.\d+)?)\s*分[）)]', ln.strip())
        if m and i in region and float(m.group(2)) <= float(m.group(3)):
            range_items.append({'page': pages[i],
                                'name': _col_clean(m.group(1)),
                                'score': float(m.group(3)),
                                'kind': 'item', 'line': i})
    if len(range_items) >= 4:
        # add the price/quote leaf if present as a category only
        cand = list(range_items)
        for c in cats:
            if c['name'] in ('报价', '投标报价', '价格') and not any(
                    i['name'] in ('报价', '投标报价', '价格')
                    for i in cand):
                cand.append({'page': c['page'], 'name': c['name'],
                             'score': c['score'], 'kind': 'item',
                             'line': c['line']})
        for i, ln in enumerate(lines):
            m = re.match(r'^\s*\d+[、.]\s*([\u4e00-\u9fff]{3,20})'
                         r'[（(](\d+(?:\.\d+)?)\s*分[）)]', ln.strip())
            if m and i in region and not any(
                    c['name'] == _col_clean(m.group(1)) for c in cand):
                cand.append({'page': pages[i],
                             'name': _col_clean(m.group(1)),
                             'score': float(m.group(2)),
                             'kind': 'item', 'line': i})
        if abs(sum(i['score'] for i in cand) - 100) < 0.01:
            leaves = cand
    try:
        sc_cats, sc_items = _parse_scorecol(lines, pages)
    except Exception as _e:  # round30 D: parse failure != no match
        PARSE_ERRORS.append("scorecol:" + type(_e).__name__)
        sc_cats, sc_items = [], []
    sc_sum = sum(i['score'] for i in sc_items)
    leaf_sum = sum(i['score'] for i in leaves)
    # round16: a scorecol lane at 65/73/80 still beats a legacy
    # lane at 0/27 as candidate list (gate unchanged); require it
    # to be strictly closer and at least half the total, so garbage
    # lanes (115, or equal-sum coarser lanes) never replace.
    if len(sc_items) >= 4 and abs(sc_sum - 100) < abs(leaf_sum - 100) \
            and 50 <= sc_sum <= 115:
        leaves = sc_items
        if sc_cats and abs(sum(c['score'] for c in sc_cats)
                           - sc_sum) < 0.01:
            cats = sc_cats
        elif sc_cats and not cats:
            cats = sc_cats
    # round16: middle/left-column lane, same selection guard
    try:
        mid_cats, mid_items = _parse_midcol(lines, pages)
    except Exception as _e:  # round30 D: parse failure != no match
        PARSE_ERRORS.append("midcol:" + type(_e).__name__)
        mid_cats, mid_items = [], []
    mid_sum = sum(i['score'] for i in mid_items)
    leaf_sum = sum(i['score'] for i in leaves)
    if len(mid_items) >= 4 and 50 <= mid_sum <= 115 and \
            abs(mid_sum - 100) < abs(leaf_sum - 100):
        leaves = mid_items
        if mid_cats and abs(sum(c['score'] for c in mid_cats)
                            - mid_sum) < 0.01:
            cats = mid_cats
        elif mid_cats and not cats:
            cats = mid_cats
    # category completion: item sum reconciles but a price leaf is
    # missing from categories （投标报价30 under 技术50+商务20), or a
    # subtotal heading （商务部分总分20+技术部分总分80) supplies cats.
    for it in leaves:
        n = it['name']
        if len(n) % 2 == 0 and n[:len(n) // 2] == n[len(n) // 2:]:
            it['name'] = n[:len(n) // 2]
    # wrapped category: 技术/部分/（60分） fragments within 4 lines
    for i, ln in enumerate(lines):
        m = re.search(r'(技术|商务|价格|综合|报价)\s*$', ln.strip())
        if not m or _col_xoff(ln) > 16:
            continue
        window = ''.join(lines[i:i + 5])
        cm = re.search(r'部分\s*[（(](\d+(?:\.\d+)?)\s*分[）)]',
                       re.sub(r'\s+', '', window))
        if cm and float(cm.group(1)) >= 10:
            name = m.group(1) + '部分'
            if not any(c['name'] == name for c in cats):
                cats.append({'page': pages[i], 'name': name,
                             'score': float(cm.group(1)),
                             'kind': 'cat', 'line': i})
    leaf_sum = sum(i['score'] for i in leaves)
    cat_sum = sum(c['score'] for c in cats)
    if cats and abs(leaf_sum - 100) < 0.01 \
            and abs(cat_sum - 100) >= 0.01:
        for it in leaves:
            if it['name'] in ('投标报价', '报价', '价格', '价格部分') \
                    and abs(cat_sum + it['score'] - 100) < 0.01 \
                    and not any(c['name'] == it['name'] for c in cats):
                cats = cats + [{'page': it['page'], 'name': it['name'],
                                'score': it['score'], 'kind': 'cat',
                                'line': it['line']}]
                break
    for i, ln in enumerate(lines):
        m = re.match(r'^\s*(技术部分|商务部分|价格部分|综合部分)\s*$', ln)
        if m and _col_xoff(ln) <= 16:
            window = re.sub(r'\s+', '', ''.join(lines[i:i + 5]))
            cm = re.search(r'[（(](\d+(?:\.\d+)?)分[）)]', window)
            if cm and float(cm.group(1)) >= 10 and not any(
                    c['name'] == m.group(1) for c in cats):
                cats.append({'page': pages[i], 'name': m.group(1),
                             'score': float(cm.group(1)),
                             'kind': 'cat', 'line': i})
    # round16 parent/child + duplicate governance (pool C guards:
    # evidence first, never subset-sum fishing to force 100).
    # (a) same name+score on adjacent lines = same row extracted
    #     by two patterns （投标报价30 at lines N/N+1).
    ded = []
    for it in leaves:
        if any(d['name'] == it['name'] and d['score'] == it['score']
               and abs(d['line'] - it['line']) <= 2 for d in ded):
            continue
        ded.append(it)
    leaves = ded
    # (b) unnamed price row: recover from a unique
    #     报价得分（X分） heading with the same score.
    for it in leaves:
        if '名待核' in it['name']:
            hits = []
            for i, ln in enumerate(lines):
                m = re.search(r'(报价得分|投标报价|价格分|响应报价)'
                              r'\s*[（(]\s*(\d+(?:\.\d+)?)\s*分\s*[）)]',
                              ln)
                if m and abs(float(m.group(2)) - it['score']) < 0.01:
                    hits.append(m.group(1))
            if len(set(hits)) == 1:
                it['name'] = hits[0]
    # (c) numbered sub-items summing to a parent item, with the
    #     overshoot exactly the parent score: drop the parent
    #     （应急方案10 = 1.场景化解决方案（5分）：+2.应急预案完整性（5分）：).
    leaf_sum = sum(i['score'] for i in leaves)
    cat_sum = sum(c['score'] for c in cats)
    anchor_total = min((a[2] for a in anchors),
                       key=lambda v: abs(v - 100)) if anchors else None
    gov_targets = {100.0, cat_sum}
    if anchor_total:
        gov_targets.add(anchor_total)
    for p in list(leaves):
        structural = p['score'] >= 10
        if not structural and not any(
                abs(leaf_sum - p['score'] - t) < 0.01
                for t in gov_targets):
            continue
        subs = []
        for q in leaves:
            # numbered sub-items sit in the parent block: adjacent
            # (16 style) or spread around the parent row (10 style
            # 企业团队27 with 1..5 numbered subs before/after it)
            if q is p or abs(q['line'] - p['line']) > 6:
                continue  # round23 S03: 无父块结构证据不删父项
            ln = lines[q['line']] if q['line'] < len(lines) else ''
            pat = (r'\d+[.、]\s*' + re.escape(q['name']) +
                   r'\s*[（(]\s*' + re.escape('%g' % q['score']) +
                   r'\s*分\s*[）)]\s*[：:]')
            if re.search(pat, ln):
                subs.append(q)
        # exact sub-sum with the smallest sufficient prefix in
        # line order; wide-window matches need >=3 subs
        subs.sort(key=lambda q: q['line'])
        acc = []
        for q in subs:
            acc.append(q)
            if abs(sum(x['score'] for x in acc) - p['score']) < 0.01:
                break
            if sum(x['score'] for x in acc) > p['score'] + 0.01:
                acc = []
                break
        if len(acc) >= 2 and \
                abs(sum(q['score'] for q in acc) - p['score']) < 0.01 \
                and all(abs(q['line'] - p['line']) <= 6 for q in acc) \
                and any(abs(leaf_sum - p['score'] - t) < 0.01
                        for t in gov_targets):
            leaves.remove(p)
            leaf_sum -= p['score']
            break
    # (d) duplicate category name+score （价格分10 from composition
    #     and again from the table) when removal reconciles.
    cat_sum = sum(c['score'] for c in cats)
    leaf_sum = sum(i['score'] for i in leaves)
    for c in list(cats):
        if sum(1 for x in cats if x['name'] == c['name']
               and x['score'] == c['score']) < 2:
            continue
        if any(abs(cat_sum - c['score'] - t) < 0.01
               for t in {100.0, leaf_sum} |
               ({anchor_total} if anchor_total else set())):
            cats.remove(c)
            cat_sum -= c['score']
            break
    # (e) false category that is merely a fragment of a leaf name
    #     with the same score （服务7.5 from 绿化养护服务方案7.5)
    cats = [c for c in cats if not (
        len(c['name']) <= 3 and any(
            i['score'] == c['score'] and c['name'] in i['name']
            and len(i['name']) > len(c['name']) for i in leaves))]
    # round16 completion, reconciliation-guarded only: category
    # headings stated as X部分总分N分 / X部分得分满分N分 outside the
    # parsed table region, and the price leaf stated as
    # 响应报价得分满分N分. A candidate is adopted only when it makes
    # cat_sum == item_sum or == anchor/100 exactly -- never to
    # force a sum (pool B evidence grading).
    leaf_sum = sum(i['score'] for i in leaves)
    cat_sum = sum(c['score'] for c in cats)
    anchor_total = min((a[2] for a in anchors),
                       key=lambda v: abs(v - 100)) if anchors else None
    targets = {100.0, leaf_sum}
    if anchor_total:
        targets.add(anchor_total)
    cand_cats = []
    for i, ln in enumerate(lines):
        s = ln.strip()
        m = re.search(r'(商务技术部分|技术部分|商务部分|价格部分|'
                      r'综合部分|经济部分)(?:[（(][^）)]*[）)])?\s*'
                      r'(?:得分\s*)?(?:总分|满分)\s*'
                      r'(\d+(?:\.\d+)?)\s*分', s)
        if m and float(m.group(2)) >= 5:
            cand_cats.append((i, m.group(1), float(m.group(2))))
    # category fragments + （X分）within 3 lines （技术/部分/（75分）,
    # 综合部/分（15分）, 价格/部分/（10分）): collect as a set and
    # adopt only when the whole set reconciles (round16).
    frag_cats = {}
    for i in range(len(lines)):
        window = lines[i:i + 6]
        left = ''.join(m.group(0) for ln in window
                       for m in re.finditer(r'[\u4e00-\u9fff]+', ln)
                       if m.start() <= 12)
        cm = re.search(r'(价格部分|商务部分|技术部分|综合部分|'
                       r'经济部分)', left)
        if not cm or cm.group(1) in frag_cats:
            continue
        sm = None
        for ln in window:
            sm = re.search(r'[（(](\d+(?:\.\d+)?)\s*分[）)]', ln) or \
                re.search(r'分[（(](\d+(?:\.\d+)?)\s*$', ln.strip())
            if sm and float(sm.group(1)) >= 10:
                break
            sm = None
        if sm:
            frag_cats[cm.group(1)] = (i, float(sm.group(1)))
    new_cats = [(i, n, sc) for n, (i, sc) in frag_cats.items()
                if not any(c['name'] == n for c in cats)]
    frag_set = [(i, n, sc) for n, (i, sc) in frag_cats.items()]
    if len(frag_set) >= 2 and any(
            abs(sum(sc for _, _, sc in frag_set) - t) < 0.01
            for t in targets) and not any(
            abs(cat_sum - t) < 0.01 for t in targets) and not any(
            c['name'] == n and abs(c['score'] - sc) >= 0.01
            for _, n, sc in frag_set for c in cats):
        # round23 S04: 同名类别冲突不得以凑齐为由覆盖
        # existing cats are fragments （部分75+部分10) that do not
        # reconcile; the fragment set does -- replace wholesale.
        cats = [{'page': pages[i], 'name': n, 'score': sc,
                 'kind': 'cat', 'line': i} for i, n, sc in frag_set]
        cat_sum = sum(sc for _, _, sc in frag_set)
    elif new_cats and any(
            abs(cat_sum + sum(sc for _, _, sc in new_cats) - t) < 0.01
            for t in targets):
        for i, name, score in new_cats:
            cats.append({'page': pages[i], 'name': name,
                         'score': score, 'kind': 'cat', 'line': i})
            cat_sum += score
    for i, name, score in cand_cats:
        if any(c['name'] == name for c in cats):
            continue
        if any(abs(cat_sum + score - t) < 0.01 for t in targets) \
                and cat_sum + score <= 100.01:
            cats.append({'page': pages[i], 'name': name,
                         'score': score, 'kind': 'cat', 'line': i})
            cat_sum += score
            # a price-bearing category with no parsed sub-items is
            # also its own leaf （商务部分（磋商响应报价）总分20分)
            if '报价' in lines[i] and \
                    abs(leaf_sum + score - cat_sum) < 0.01 and \
                    not any(x['name'] == name for x in leaves):
                leaves.append({'page': pages[i], 'name': name,
                               'score': score, 'kind': 'item',
                               'line': i})
                leaf_sum += score
    # price leaf from an existing price category, or from a
    # 报价得分满分N分 statement, when it exactly reconciles.
    price_names = ('投标报价', '报价', '价格', '价格分', '报价得分',
                   '响应报价得分', '价格部分')
    if not any(i['name'] in price_names for i in leaves):
        price_cand = [(c['line'], c['name'], c['score']) for c in cats
                      if c['name'] in price_names]
        for i, ln in enumerate(lines):
            m = re.search(r'(响应报价得分|投标报价得分|报价得分)'
                          r'\s*满分\s*(\d+(?:\.\d+)?)\s*分', ln)
            # round23 S05: 演示/不适用公式不得补齐缺口
            ctx = "".join(lines[max(0, i - 2):i + 1])
            if m and not re.search(r"演示|示例|样例|培训|不适用|仅供参考", ctx):
                price_cand.append((i, m.group(1), float(m.group(2))))
        for i, name, score in price_cand:
            if any(abs(leaf_sum + score - t) < 0.01
                   for t in targets | {cat_sum}) and score <= 40:
                leaves.append({'page': pages[i], 'name': name,
                               'score': score, 'kind': 'item',
                               'line': i})
                leaf_sum += score
                if not any(c['name'] == name for c in cats) and \
                        abs(cat_sum + score - leaf_sum) < 0.01:
                    cats.append({'page': pages[i], 'name': name,
                                 'score': score, 'kind': 'cat',
                                 'line': i})
                    cat_sum += score
                break
    # cats that are merely a subset of leaves （报价25 alone) are not
    # a category partition; clearing them lets the gate judge items.
    leaf_sum = sum(i['score'] for i in leaves)
    cat_sum = sum(c['score'] for c in cats)
    if cats and abs(leaf_sum - 100) < 0.01 and cat_sum < 100 and all(
            any(i['name'] == c['name'] and i['score'] == c['score']
                for i in leaves) for c in cats):
        cats = []
    return anchors, cats, leaves


def gate(anchors, cats, items):
    """Quantified finalization gate. Returns (final, reason)."""
    fails = []
    # round23 S09: 数值域封闭（NaN/零/负/无穷/布尔不得过门）
    for label, seq in (("类别", cats), ("条目", items)):
        for x in seq:
            v = x.get("score")
            if type(v) is bool or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or v <= 0:
                fails.append(f"{label}分值非法{x.get('name')}={v!r}")
    for a in anchors:
        if type(a[2]) is bool or not isinstance(a[2], (int, float)) \
                or not math.isfinite(a[2]) or a[2] <= 0:
            fails.append(f"锚点非法{a[2]!r}")
    anchor_vals = sorted({a[2] for a in anchors})
    if len(anchor_vals) > 1:
        # Conflicting total anchors (e.g. an example total vs the real
        # one) block finalization instead of picking nearest-100 (H13).
        fails.append(f"总分锚点冲突{anchor_vals}，须人工确认真实总分")
    cat_sum = sum(c["score"] for c in cats)
    item_sum = sum(i["score"] for i in items)
    if anchors:
        total = min((a[2] for a in anchors), key=lambda v: abs(v - 100))
    elif len(cats) >= 2 and abs(cat_sum - item_sum) < 0.01 \
            and cat_sum >= 50:
        # double-sum self-anchor, not an assumed 100; round16:
        # a single category （技术部分80 alone, price part missing)
        # self-anchoring at 80 is an incomplete table, not final.
        total = cat_sum
    else:
        fails.append("无总分锚点且双合计不能自锚（总分靠假设）")
        total = 100.0
    if cats and abs(cat_sum - total) >= 0.01:
        fails.append(f"类别合计{cat_sum:g}≠总分{total:g}")
    if len(items) < 3:
        fails.append(f"条目仅{len(items)}条（<3）")
    if abs(item_sum - total) >= 0.01:
        fails.append(f"条目合计{item_sum:g}≠总分{total:g}"
                     f"（差{total - item_sum:g}）")
    garbled = [i["name"] for i in cats + items
               if "名待核" in i["name"] or GARBLED.search(i["name"])]
    if garbled:
        fails.append(f"行名待核/乱码{len(garbled)}条：{garbled[:4]}")
    def _ident(name):
        # round23 S12: NFKC+零宽剥离作身份; 零宽本身另报异常
        return re.sub(r"\s+", "", unicodedata.normalize(
            "NFKC", re.sub(r"[\u200b-\u200f\ufeff]", "", name)))  # r32D 全角空格绕重复
    if any(re.search(r"[\u200b-\u200f\ufeff]", i["name"]) for i in cats + items):
        fails.append("行名含零宽字符，须人工核")
    by_name = {}
    for i in items:
        by_name.setdefault((_ident(i["name"]), i.get("parent")),
                           set()).add(i["score"])
    dup = [n for n, v in by_name.items() if len(v) > 1]
    if dup:
        fails.append(f"同名异分{dup[:4]}")
    # round23 S02: 同名同分重复记录不得凑条目数/合计（父项不同除外）
    seen_ident = {}
    for i in items:
        k = (_ident(i["name"]), i.get("parent"), i["score"])
        seen_ident[k] = seen_ident.get(k, 0) + 1
    repeated = [k[0] for k, v in seen_ident.items() if v > 1]
    if repeated:
        fails.append(f"同名同分重复{repeated[:4]}，独立性待核")
    return (not fails), "；".join(fails)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tender")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    text = read_input(a.tender, min_chars=20)
    anchors, cats, items = extract(text)
    cat_sum = sum(c["score"] for c in cats)
    item_sum = sum(i["score"] for i in items)
    if anchors:
        total = min((a[2] for a in anchors), key=lambda v: abs(v - 100))
        total_note = ""
    elif len(cats) >= 2 and abs(cat_sum - item_sum) < 0.01 and cat_sum >= 50:
        total = cat_sum; total_note = "（双合计自锚推定，无独立总分锚点）"
    else:
        total = 100.0; total_note = "（无锚点，100为假设）"
    print("锚点: %s" % (anchors or "无"))
    for c in cats:
        print("类别 p.%s %s %g分" % (c["page"], c["name"], c["score"]))
    for i in items:
        print("条目 p.%s %s %g分" % (i["page"], i["name"], i["score"]))
    print("类别合计 %g / 条目合计 %g / 总分 %g%s" % (cat_sum, item_sum, total, total_note))
    if PARSE_ERRORS:
        print("⚠️ 解析车道失败（非无匹配）: %s" % PARSE_ERRORS)
    final, reason = gate(anchors, cats, items)
    if PARSE_ERRORS:  # r32D 解析失败不得定稿
        final, reason = False, (reason + '；' if reason else '') + f'解析车道失败{PARSE_ERRORS}'
    if final:
        print("定稿门: 锚点+双合计+行名全过 -> 定稿候选（行名仍须人工抽查）")
    else:
        print("定稿门未过: %s，只能作候选清单，禁止自动定稿" % reason)
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["page", "kind", "name", "score", "status"])
            for r in cats + items:
                w.writerow([r["page"], r["kind"], r["name"], r["score"],
                            "定稿候选" if final else "候选"])
    return 0 if final else 2


if __name__ == "__main__":
    sys.exit(main())
