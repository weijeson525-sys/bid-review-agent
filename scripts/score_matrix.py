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
import re
import sys

from _guard import read_input

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
ANCHOR = re.compile(r"(?:总分|分值组成|分值构成)\s*[^\d]{0,6}"
                    r"(\d+(?:\.\d+)?)\s*分|共\s*(100)\s*分|"
                    r"满分\s*100\s*分")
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
GARBLED = re.compile(r"[。；;]|\d|等$|分）|（|）")


def clean_name(s):
    s = MARKER.sub("", s)
    s = re.sub(r"\s+", "", s).strip("、，,；;：:|｜·-—")
    s = re.sub(r"^(\d+(\.\d+)*[.、]?|（\d+）|\(\d+\)|[一二三四五六]、)", "", s)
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
    start = max(pool, key=lambda i: (sum(
        1 for ln in lines[i:i + 200] if re.search(r"\d+\s*分", ln)), i))
    end = min(len(lines), start + 700)
    for i in range(start + 100, end):
        t = lines[i].strip()
        if len(re.sub(r"\s+", "", t)) <= 30 and re.search(
                r"投标文件格式|响应文件格式|合同条款及格式", t):
            end = i
            break
    return set(range(start, end))


def extract(text):
    raw_lines = text.splitlines()
    lines = [MARKER.sub("", ln) for ln in raw_lines]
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
        if not name_ok(name) or score <= 0 or score > 100:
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
        if score <= 0 or score > 100:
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
            val = float(am.group(1)) if am.group(1) else 100.0
            if 10 <= val <= 1000:
                anchors.append((pages[i], s[:60], val))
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
            continue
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
                r"[（(]\s*(?:满分\s*)?(?:\d+(?:\.\d+)?\s*[-~]\s*)?"
                r"(\d+(?:\.\d+)?)\s*分\s*[）)]", s))
            split_m = re.search(
                r"[（(]\s*(?:满分\s*)?(\d+(?:\.\d+)?)\s*[；;]?\s*$", s)
            if split_m and any(re.match(r"^\s*分\s*[）)]", lines[j])
                               for j in range(i + 1,
                                              min(i + 4, len(lines)))):
                parens.append(split_m)
            for pm in parens:
                score = float(pm.group(1))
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
                if name and not TIER.match(name) and score <= 100 and \
                        (score <= 60 or CAT_NAME.match(name)):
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
               (c["name"] in d["name"] or d["name"] in c["name"]
                or c["name"][:2] == d["name"][:2])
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
    return anchors, cats, leaves


def gate(anchors, cats, items):
    """Quantified finalization gate. Returns (final, reason)."""
    fails = []
    anchor_vals = sorted({a[2] for a in anchors})
    if len(anchor_vals) > 1:
        # Conflicting total anchors (e.g. an example total vs the real
        # one) block finalization instead of picking nearest-100 (H13).
        fails.append(f"总分锚点冲突{anchor_vals}，须人工确认真实总分")
    cat_sum = sum(c["score"] for c in cats)
    item_sum = sum(i["score"] for i in items)
    if anchors:
        total = min((a[2] for a in anchors), key=lambda v: abs(v - 100))
    elif cats and abs(cat_sum - item_sum) < 0.01 and cat_sum >= 50:
        total = cat_sum  # double-sum self-anchor, not an assumed 100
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
    by_name = {}
    for i in items:
        by_name.setdefault(i["name"], set()).add(i["score"])
    dup = [n for n, v in by_name.items() if len(v) > 1]
    if dup:
        fails.append(f"同名异分{dup[:4]}")
    return (not fails), "；".join(fails)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tender")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    text = read_input(a.tender, min_chars=20)
    anchors, cats, items = extract(text)
    total = min((a[2] for a in anchors),
                key=lambda v: abs(v - 100)) if anchors else 100.0
    cat_sum = sum(c["score"] for c in cats)
    item_sum = sum(i["score"] for i in items)
    print("锚点: %s" % (anchors or "无（默认总分100）"))
    for c in cats:
        print("类别 p.%s %s %g分" % (c["page"], c["name"], c["score"]))
    for i in items:
        print("条目 p.%s %s %g分" % (i["page"], i["name"], i["score"]))
    print("类别合计 %g / 条目合计 %g / 总分 %g" % (cat_sum, item_sum, total))
    final, reason = gate(anchors, cats, items)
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
