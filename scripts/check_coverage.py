#!/usr/bin/env python3
"""覆盖护栏: every scan hit must be accounted for in the review output.

定义（round19-B）：「报警」=扫描命中行在报告里尚无处置交代
（uncovered hit），是处置债，报警 ≠ 问题/缺陷/废标结论，禁止
把报警数写成问题数。「剩余误报率」=语义降级后保留的报警中
独立标注为误报的占比（保留误报/保留报警），分母不是全部扫描
命中、也不是分类器假阳性率（无真阴性集）；汇报须连同原始
误报占比、降级数、真误丢（被降级真命中/全部真命中）、n/N 与
置信区间一起报，富集层只报分层不混入 random 总体口径。
降级 ≠ 删除：降级命中仍须汇总处置声明才清除，无声明仍报警。

v1.6.0 anti-gaming: a hit is covered only when ONE report line
contains the id AND a disposition and is at least 20 chars, OR one
line contains both the keyword and its location. Appendix id dumps
do not pass. Use --legacy for the old rule (not for delivery).
v1.8.0: hits=0 exits 2; page-range citations p.a-p.b (width<=15)
count as location; P0a （废标判决/资格门槛/实质性标记）must be
cleared per-hit, other categories may be cleared by an explicit
summary-declaration line "汇总处置：<类别> p.a-p.b 已汇总交代，
见<表/节>" (range<=40 pages, named table required);
uncovered alarms summarized by category x location cluster.
Spiral-9 (unreleased): merge the round-2 v2.2 prototype that was
recommended but never landed -- narrow equivalence words + object
bigram overlap on a page-citing report line (width<=15 per-hit;
wider citations only clear non-P0a). The wide synonym variant that
swallowed 6/16 true alarms stays banned. Clustered hits (scan
same-line merge) are P0a if ANY category is P0a, and a summary
declaration must cover EVERY category of the hit. Delete-section
and appendix-dump gaming tests must still fail closed.
Round16: scan_keywords may downgrade P0a background shapes to
降级背景 (context-window judged, original category preserved).
Gate semantics unchanged: P0A set is the same, true P0a hits still
clear per-hit only; 降级背景 hits are retained in hits.json and
clear only via an explicit 汇总处置：降级背景 declaration (or a
per-hit disposition), never silently. Uncovered output counts
downgraded hits separately so the summary debt stays visible.

Usage: check_coverage.py hits.json REPORT.md [MORE.md ...] [--legacy]
       [--categories 废标判决,资格门槛]   # only gate these categories
"""
import json
import re
import sys
from pathlib import Path

DISPOSITION = ["已拆", "已核", "不适用", "未找到", "红线", "材料", "合同",
               "评分", "日期", "金额", "风险", "矛盾", "人工", "通过",
               "未通过", "缺失", "附件", "签章", "资格", "响应", "部分响应"]
P0A = {"废标判决", "资格门槛", "实质性标记"}

# Narrow equivalence groups only. Broad category synonyms （合同/澄清/
# 不得...) swallowed true alarms in round-2 testing -- do not widen.
EQUIV = [{"签字", "签章", "盖章", "电子签章", "签字盖章"},
         {"承诺函", "承诺书", "承诺"},
         {"声明函", "声明书", "声明"},
         {"工作日内", "工作日"},
         {"投标截止", "截止时间", "截止"},
         {"无效投标", "投标无效", "无效", "否决", "拒绝", "废标",
          "不予受理"},
         {"资格要求", "资格"},
         {"失信", "信用名单"}]
_STOP = "投标人供应商采购人招标文件投标文件应当必须不得可以进行规定要求相关内容"
PAGE_RE = re.compile(r"p\.(\d+)(?:\s*[-—~至]\s*p?\.?(\d+))?")


def _equiv_words(kw):
    out = {kw}
    for g in EQUIV:
        if kw in g:
            out |= g
    return out


def _bigrams(s):
    s = re.sub(r"[^一-鿿]", "", s)
    stop = {_STOP[i:i + 2] for i in range(len(_STOP) - 1)}
    return {s[i:i + 2] for i in range(len(s) - 1)} - stop


def _categories(h):
    return h.get("categories") or [h["category"]]


def _keywords(h, cat=None):
    by_cat = h.get("keywords_by_cat") or {}
    if cat is not None and cat in by_cat:
        return by_cat[cat]
    return h.get("keywords_all") or h.get("keywords") or [h["keyword"]]


def _rep_keywords(h):
    """First keyword of each category: matching ANY keyword of a
    clustered hit lets an unrelated keyword on the citing line
    swallow a true alarm (01 变更 hit cleared by 争议 on p.31 line)."""
    by_cat = h.get("keywords_by_cat") or {}
    if by_cat:
        return [v[0] for v in by_cat.values() if v]
    return [h["keyword"]]


def uncovered_hits(hits, report, cats=None, legacy=False):
    """Return the sublist of hits not accounted for in report text."""
    lines = report.splitlines()
    summary = []
    for ln in lines:
        m = re.search(r"汇总处置[:：]\s*(\S+)\s*p\.(\d+)\s*[-—~]\s*p?\.(\d+)"
                      r"[^\n]*已汇总交代[^\n]*见\S+", ln)
        if m and int(m.group(3)) - int(m.group(2)) <= 40:
            summary.append((m.group(1), int(m.group(2)), int(m.group(3))))
    citations = []
    for ln in lines:
        pages, widths = set(), []
        for m in PAGE_RE.finditer(ln):
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else a
            if b < a:
                a, b = b, a
            widths.append(b - a + 1)
            pages.update(range(a, min(b, a + 200) + 1))
        if pages:
            citations.append((pages, max(widths), ln, _bigrams(ln)))

    def loc_page(h):
        m = re.match(r"p\.(\d+)$", h.get("location", ""))
        return int(m.group(1)) if m else None

    def range_cited(ln, page):
        if page is None:
            return False
        for a, b in re.findall(r"p\.(\d+)\s*[-—~]\s*p?\.(\d+)", ln):
            if int(b) - int(a) <= 15 and int(a) <= page <= int(b):
                return True
        return False

    def v22_covered(h, page):
        if page is None:
            return False
        cats_h = _categories(h)
        p0a_cats = [c for c in cats_h if c in P0A]
        eval_cats = p0a_cats if p0a_cats else cats_h
        hb = _bigrams(h.get("text", ""))
        wide_ok = False
        for pages, width, ln, lb in citations:
            if page not in pages:
                continue
            overlap = len(hb & lb) if hb else 0
            for cat in eval_cats:
                # representative keyword only: using every keyword of
                # a clustered hit lets a different keyword on the
                # citing line swallow a true alarm (01 变更/争议 case)
                kws = _equiv_words(_keywords(h, cat)[0])
                kw_hit = any(k in ln for k in kws)
                if cat == "判决动词":
                    hit = kw_hit and overlap >= 4
                elif cat in P0A:
                    hit = kw_hit or overlap >= 6
                else:
                    hit = (kw_hit and (width <= 3 or overlap >= 1)) \
                        or overlap >= 5
                if hit:
                    if width <= 15:
                        return True
                    wide_ok = True
        return wide_ok and not p0a_cats

    uncovered = []
    gated = [h for h in hits
             if cats is None or cats & set(_categories(h))]
    for h in gated:
        if legacy:
            if h["id"] in report:
                continue
            if h["keyword"] in report and h["location"] in report:
                continue
        else:
            ok = False
            id_re = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(h["id"])
                               + r"(?![A-Za-z0-9_-])")
            for ln in lines:
                if id_re.search(ln) and len(ln.strip()) >= 20 and \
                        any(d in ln for d in DISPOSITION):
                    ok = True
                    break
                if any(k in ln for k in _rep_keywords(h)) and \
                        (h["location"] in ln
                         or range_cited(ln, loc_page(h))):
                    ok = True
                    break
            if not ok:
                ok = v22_covered(h, loc_page(h))
            if ok:
                continue
            cats_h = _categories(h)
            if not (set(cats_h) & P0A):
                pg = loc_page(h)
                if pg is not None and all(
                        any(c == cat and lo <= pg <= hi
                            for c, lo, hi in summary)
                        for cat in cats_h):
                    continue
        uncovered.append(h)
    return uncovered


def main() -> int:
    argv = sys.argv[1:]
    legacy = "--legacy" in argv
    cats = None
    args = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--categories="):
            cats = {c for c in a.split("=", 1)[1].split(",") if c}
        elif a == "--categories" and i + 1 < len(argv):
            i += 1
            cats = {c for c in argv[i].split(",") if c}
        elif not a.startswith("--"):
            args.append(a)
        i += 1
    if any(a in ('-h', '--help') for a in sys.argv[1:]):
        print(__doc__)
        return 0
    if len(args) < 2:
        print(__doc__)
        return 1
    for p in args:
        if not Path(p).is_file():
            print(f'文件不存在: {p}', file=sys.stderr)
            return 2
    data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    report = "\n".join(
        Path(p).read_text(encoding="utf-8", errors="replace")
        for p in args[1:]
    )
    if not data.get("hits"):
        print("covered 0/0 -- hits为空: 扫描漏检或确无判决词须人工确认，"
              "拒绝0/0假满分", file=sys.stderr)
        return 2
    hits = [h for h in data["hits"]
            if cats is None or cats & set(_categories(h))]
    if cats is not None and not hits:
        print(f"covered 0/0 -- --categories {sorted(cats)} 未命中任何"
              "类别（类别名写错会假满分），拒绝放行", file=sys.stderr)
        return 2
    uncovered = uncovered_hits(data["hits"], report, cats=cats,
                               legacy=legacy)
    total = len(hits)
    print(f"covered {total - len(uncovered)}/{total}"
          + (" (legacy)" if legacy else ""))
    if uncovered:
        from collections import Counter
        clusters = Counter((h["category"], h["location"])
                           for h in uncovered)
        p0a = sum(1 for h in uncovered
                  if set(_categories(h)) & P0A)
        dg = sum(1 for h in uncovered
                 if "降级背景" in _categories(h))
        print(f"uncovered clusters （类别x位置）: {len(clusters)} 簇, "
              f"其中P0a逐条必清 {p0a} 条, 降级背景待汇总处置 {dg} 条")
        for (cat, loc), c in clusters.most_common(20):
            print(f"  CLUSTER [{cat}] @ {loc}: {c} 条")
    for h in uncovered[:200]:
        print(f"UNCOVERED {h['id']} [{'/'.join(_categories(h))}] "
              f"{h['keyword']} @ {h['location']}: {h['text'][:80]}")
    if len(uncovered) > 200:
        print(f"... and {len(uncovered) - 200} more uncovered")
    return 2 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
