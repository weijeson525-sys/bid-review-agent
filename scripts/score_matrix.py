#!/usr/bin/env python3
"""评分矩阵抽取 + 定稿门 (v1.10.0).

v1.8.0 measured scoring extraction recall ~63% and forbade auto-final
matrices. This script narrows the gap with structure instead of more
regex luck:
  - anchors first: 总分/满分/分值组成/权重 lines pin the total;
  - category rows （综合部分（20分）) and item rows （项目业绩 3分） are
    extracted separately; sub-criteria （得2分/最多得4分/扣2分/4-5分
    ranges) are excluded, they are not matrix rows;
  - split scores across lines (12 / 分） and inline lists
    （评分：技术40分、商务30分） are handled;
  - FINALIZATION GATE: the matrix may be called 定稿候选 only when
    category scores sum to the total AND item scores sum to their
    category (or, with no categories, items sum to the total).
    Otherwise output is 候选清单 with the exact gap -- never a silent
    subset-sum story. Even 定稿候选 needs human spot-check of row
    names against the original table (layout extraction can garble
    names while scores still add up).

Usage: score_matrix.py TENDER.txt [-o matrix.csv]
Exit 0: 定稿候选. Exit 2: only candidates / gap remains.
"""
import argparse
import csv
import re
import sys

from _guard import read_input

ANCHOR = re.compile(r"(?:总分|分值组成)[^\d]{0,8}(\d+(?:\.\d+)?)\s*分|满分\s*100\s*分")
CAT_RE = re.compile(r"^(.{2,12}?)[（(](\d+(?:\.\d+)?)\s*分[）)]\s*$")
ITEM_RE = re.compile(r"^(.{2,20}?)\s+(\d+(?:\.\d+)?)\s*分\s*$")
INLINE_RE = re.compile(r"评分[:：](.+)")
INLINE_ITEM = re.compile(r"([一-鿿]{2,10}?)\s*(\d+(?:\.\d+)?)\s*分")
SUBCRIT = re.compile(r"得\s*\d|最多|扣\s*\d|满分|基准|权重|每[提供项有]|"
                     r"\d+\s*[-~至]\s*\d+\s*分|不得分")
NAME_BAD = re.compile(r"^\d+$|序号|内容|分数|备注|评标|评审因素|得分")


def clean_name(s):
    s = re.sub(r"\s+", "", s).strip("、，,；;：:|｜")
    s = re.sub(r"^\d+[.、]?", "", s)
    return s


def scoring_region(lines):
    """Loose table patterns only inside the scoring section; elsewhere
    bare numbers are clause numbers/dates, not scores."""
    cands = [i for i, ln in enumerate(lines)
             if re.search(r"详细评审|评分办法|评标办法|评分标准|分值构成", ln)]
    if not cands:
        return set()
    # TOC / cross-references also match; the real table is the candidate
    # with the densest score lines after it
    start = max(cands, key=lambda i: sum(
        1 for ln in lines[i:i + 300] if re.search(r"\d+\s*分", ln)))
    end = min(len(lines), start + 500)
    for i in range(start + 10, end):
        if re.search(r"评标程序|评审程序|定标|中标候选人.*确定", lines[i]):
            end = i
            break
    return set(range(start, end))


def extract(text):
    lines = text.splitlines()
    region = scoring_region(lines)
    page = "?"
    anchors, cats, items = [], [], []
    seen = set()
    for i, ln in enumerate(lines):
        m = re.search(r"\[\[p\.(\d+)\]\]", ln)
        if m:
            page = m.group(1)
        s = ln.strip()
        if not s:
            continue
        for am in ANCHOR.finditer(s):
            anchors.append((page, s[:60],
                            float(am.group(1)) if am.group(1) else 100.0))
        im = INLINE_RE.search(s)
        if im and ("、" in im.group(1) or "，" in im.group(1)):
            for name, score in INLINE_ITEM.findall(im.group(1)):
                key = (clean_name(name), float(score))
                if key not in seen and not NAME_BAD.search(key[0]):
                    seen.add(key)
                    items.append({"page": page, "name": key[0],
                                  "score": key[1], "kind": "item"})
            continue
        # split score: bare number line, next line starts with 分
        if re.fullmatch(r"\d+(?:\.\d+)?", s) and i + 1 < len(lines) \
                and lines[i + 1].strip().startswith("分"):
            # name = nearest preceding short line
            for j in list(range(i - 1, max(i - 4, -1), -1)) + \
                    list(range(i + 2, min(i + 5, len(lines)))):
                cand = clean_name(lines[j])
                if 2 <= len(cand) <= 14 and not SUBCRIT.search(lines[j]):
                    key = (cand, float(s))
                    if key not in seen:
                        seen.add(key)
                        items.append({"page": page, "name": cand,
                                      "score": float(s), "kind": "item"})
                    break
            continue
        if i in region:
            loose = None
            m1 = re.match(r"^\s*(?:\d+\s+)?(\d+(?:\.\d+)?)\s*分\s*$", s)
            m2 = re.match(r"^\s*([一-鿿]{2,12})\s{2,}(\d+(?:\.\d+)?)\s{2,}", ln)
            m3 = re.match(r"^\s*(\d+(?:\.\d+)?)\s{2,}", ln)
            if m1 and float(m1.group(1)) <= 60:
                loose = (None, float(m1.group(1)))
            elif m2 and float(m2.group(2)) <= 60 \
                    and not SUBCRIT.search(m2.group(1)):
                loose = (clean_name(m2.group(1)), float(m2.group(2)))
            elif m3 and float(m3.group(1)) <= 60 and any(
                    lines[j].strip().startswith("分")
                    for j in range(i + 1, min(i + 5, len(lines)))):
                loose = (None, float(m3.group(1)))
            if loose:
                name, score = loose
                if not name:
                    for j in list(range(i - 1, max(i - 4, -1), -1)) + \
                            list(range(i + 1, min(i + 5, len(lines)))):
                        cand = clean_name(lines[j])
                        if 2 <= len(cand) <= 12 and not SUBCRIT.search(lines[j]) \
                                and not re.search(r"\d", cand):
                            name = cand
                            break
                name = name or "条目(名待核)"
                key = (name, score)
                if key not in seen and not NAME_BAD.search(name):
                    seen.add(key)
                    items.append({"page": page, "name": name,
                                  "score": score, "kind": "item",
                                  "line": i})
                continue
        # parenthesized category score anywhere in line: （20 分）
        pm = re.search(r"[（(](\d+(?:\.\d+)?)\s*分[）)]", s)
        if pm and "满分" not in s and "得" not in s[:pm.start()]:
            before = clean_name(re.sub(r"^\d+", "", s[:pm.start()]))
            name = before if 2 <= len(before) <= 10 else "类别(名待核)"
            key = ("CAT:" + name, float(pm.group(1)))
            if key not in seen:
                seen.add(key)
                cats.append({"page": page, "name": name,
                             "score": float(pm.group(1)), "kind": "cat",
                             "line": i})
            continue
        # mid-line item: 名称<多空格>4分<标准文本>
        mid = re.match(r"^\s*([一-鿿]{2,12})\s{2,}(\d+(?:\.\d+)?)\s*分(?:\s|$)", ln)
        if mid and not SUBCRIT.search(s[:mid.end()]):
            name = clean_name(mid.group(1))
            key = (name, float(mid.group(2)))
            if key not in seen and not NAME_BAD.search(name):
                seen.add(key)
                items.append({"page": page, "name": name,
                              "score": float(mid.group(2)),
                              "kind": "item", "line": i})
            continue
        if SUBCRIT.search(s):
            continue
        cm = CAT_RE.match(re.sub(r"\s+", "", s)) or CAT_RE.match(s)
        if cm and not NAME_BAD.search(clean_name(cm.group(1))):
            key = ("CAT:" + clean_name(cm.group(1)), float(cm.group(2)))
            if key not in seen:
                seen.add(key)
                cats.append({"page": page, "name": clean_name(cm.group(1)),
                             "score": float(cm.group(2)), "kind": "cat",
                             "line": i})
            continue
        mm = ITEM_RE.match(s)
        if mm:
            name = clean_name(mm.group(1))
            # table rows often carry the standard text after the name;
            # keep only rows whose name part is short and score-like
            if 2 <= len(name) <= 14 and not NAME_BAD.search(name):
                key = (name, float(mm.group(2)))
                if key not in seen:
                    seen.add(key)
                    items.append({"page": page, "name": name,
                                  "score": float(mm.group(2)),
                                  "kind": "item", "line": i})
    return anchors, cats, items


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tender")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    text = read_input(a.tender, min_chars=20)
    anchors, cats, items = extract(text)
    total = anchors[0][2] if anchors else 100.0
    # category rows that duplicate an item name+score are the same row
    item_keys = {(i["name"], i["score"]) for i in items}
    cats = [c for c in cats if (c["name"], c["score"]) not in item_keys]
    cat_sum = sum(c["score"] for c in cats)
    item_sum = sum(i["score"] for i in items)
    print("锚点: %s" % (anchors or "无（默认总分100）"))
    for c in cats:
        print("类别 p.%s %s %g分" % (c["page"], c["name"], c["score"]))
    for i in items:
        print("条目 p.%s %s %g分" % (i["page"], i["name"], i["score"]))
    print("类别合计 %g / 条目合计 %g / 总分 %g" % (cat_sum, item_sum, total))
    final = False
    if cats and abs(cat_sum - total) < 0.01 and abs(item_sum - total) < 0.01:
        final = True
        print("定稿门: 类别与条目双合计=总分 -> 定稿候选（行名仍须人工抽查）")
    elif not cats and items and abs(item_sum - total) < 0.01:
        final = True
        print("定稿门: 条目合计=总分 -> 定稿候选（行名仍须人工抽查）")
    else:
        gap = total - (item_sum if not cats else cat_sum)
        print("定稿门未过: 差额 %g 分，只能作候选清单，禁止自动定稿" % gap)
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
