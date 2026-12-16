#!/usr/bin/env python3
"""裁判提示生成 (round16): bid_quote/tender_basis 原文行精确召回 +
固定 valid 集。

旧裁判上下文靠 bigram 召回 top3 行, 漏行会误判 valid/hit
(round15 S4M02/S5M16 型), 且裁判每轮重判 valid 造成漂移
(同裸模输出 bare 59 vs 63)。本脚本:
1. 原文上下文 = 逐字包含 tender_basis / bid_quote 的原文行
   (精确子串定位, 含跨行 quote 的起止行), 找不到标 RECALL_MISS
   并退回最长片段行, 召回率写入 manifest;
2. --fixed-valid FILE 时只判固定集内雷、只判 hit 不重判 valid
   (分母固定, 漂移只剩 hit 判定, 可同输出两判量化);
   无固定集时判 valid+hit (新造雷闭环)。
3. 候选 (lane/bare/script) bigram top3 截断, 单批提示 <28k 字
   (号池输入 <20k token 纪律), 超限自动减批。

Usage:
  make_judge_prompts.py --samples-dir DIR --lane-dir DIR \
      --scripts-dir DIR --bare-dir DIR --out-dir DIR --tag TAG \
      [--fixed-valid tests/fixed_valid_72.json] [--batch 6]
样本布局: samples/<SID>/{tender,bid}.txt + mines.json;
lane-<SID>.json 在 lane-dir; bare-<SID>.out 在 bare-dir;
<SID>-all.txt 在 scripts-dir。
"""
import argparse
import glob
import json
import os
import re
import sys


def bigrams(s):
    return set(re.findall(r"[一-鿿]{2}", s)) | set(
        re.findall(r"\d+(?:\.\d+)?%?", s))


def top(query, items, k=5):  # round21: top3 recall missed alarm-grade hits (D2M09 T79 P1 crowded out by P2 fragments)
    # round17: shared numbers are the strongest mine-matching signal
    # (quote alarms now name part values/recomputed totals); weight
    # them 5x so the naming alarm outranks generic bigram neighbours
    # that crowded it out of top3 (quote script referee 1/32).
    q = bigrams(query)
    qnum = {x for x in q if x[0].isdigit()}
    scored = []
    for it in items:
        b = bigrams(it["text"])
        score = len(q & b) + 5 * len(qnum & b)
        if score:
            scored.append((score, it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:k]]


def exact_lines(doc, quote):
    """Lines verbatim containing quote; (lines, exact_bool)."""
    if not quote:
        return [], False
    idx = doc.find(quote)
    if idx >= 0:
        start = doc.rfind("\n", 0, idx) + 1
        end = doc.find("\n", idx + len(quote))
        seg = doc[start:end if end >= 0 else len(doc)]
        # round31 D: window centred on the quote, not head-truncated
        out = []
        for l in seg.splitlines():
            l = l.strip()
            if not l:
                continue
            if len(l) > 400:
                qi = l.find(quote.strip()[:40])
                st = max(0, min(qi - 100, len(l) - 400)) if qi >= 0 else 0
                l = l[st:st + 400]
            out.append(l)
        return out, True
    # whitespace-normalized retry
    norm_doc = re.sub(r"\s+", "", doc)
    norm_q = re.sub(r"\s+", "", quote)
    if norm_q and norm_q in norm_doc:
        return [quote[:400]], False  # normalised hit is not verbatim
    # quote may splice several original sentences: recall the exact
    # line of every fragment; exact iff every fragment is verbatim.
    frags = [f.strip() for f in re.split(r"[。；\n]", quote)
             if len(f.strip()) >= 8]
    lines, found, verbatim = [], 0, 0
    for f in frags:
        i = doc.find(f)
        if i < 0 and re.sub(r"\s+", "", f) in re.sub(r"\s+", "", doc):
            # 空白归一命中不是逐字命中，不得计入 exact
            lines.append(f[:400]); found += 1; continue
        if i >= 0:
            start = doc.rfind("\n", 0, i) + 1
            end = doc.find("\n", i + len(f))
            line = doc[start:end if end >= 0 else len(doc)].strip()[:400]
            if line not in lines:
                lines.append(line)
            found += 1; verbatim += 1
    if frags and verbatim == len(frags):
        return lines, True
    if lines:
        return lines, False
    # longest sub-fragment fallback, marked miss by caller
    subs = [f for f in re.split(r"[，。；：、\n]", quote) if len(f) >= 8]
    subs.sort(key=len, reverse=True)
    for f in subs:
        i = doc.find(f)
        if i >= 0:
            start = doc.rfind("\n", 0, i) + 1
            end = doc.find("\n", i + len(f))
            return [doc[start:end if end >= 0 else len(doc)].strip()[:400]], False
    return [], False


def parse_json_loose(raw):
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    # round31 D: two complete top-level objects = ambiguous, never
    # silently take the last (a corrected verdict must not be swapped)
    dec = json.JSONDecoder()
    objs, idx = [], 0
    while idx < len(raw):
        m = re.search(r"\{", raw[idx:])
        if not m:
            break
        st = idx + m.start()
        try:
            d, end = dec.raw_decode(raw[st:])
        except Exception:
            idx = st + 1
            continue
        if isinstance(d, dict) and d:
            objs.append(d)
        idx = st + max(end, 1)
    if len(objs) > 1:
        raise ValueError("ambiguous_dual_object")
    if objs:
        return objs[0]
    return json.loads(raw[raw.find("{"):raw.rfind("}") + 1])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples-dir", required=True)
    ap.add_argument("--lane-dir", required=True)
    ap.add_argument("--scripts-dir", required=True)
    ap.add_argument("--bare-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--fixed-valid")
    ap.add_argument("--batch", type=int, default=6)
    a = ap.parse_args()
    if a.batch < 1:
        ap.error("--batch must be >= 1")

    fixed = None
    if a.fixed_valid:
        d = json.load(open(a.fixed_valid))
        fixed = {(m["sample"], m["id"]) for m in d["mines"]}
    os.makedirs(a.out_dir, exist_ok=True)
    manifest = {"tag": a.tag, "fixed_valid": bool(fixed), "mines": 0,
                "tender_exact": 0, "bid_exact": 0, "recall_miss": [],
                "prompts": []}
    sids = sorted(os.path.basename(p) for p in
                  glob.glob(os.path.join(a.samples_dir, "*"))
                  if os.path.isdir(p))
    for sid in sids:
        tender = open(f"{a.samples_dir}/{sid}/tender.txt").read()
        bid = open(f"{a.samples_dir}/{sid}/bid.txt").read()
        mines = json.load(open(f"{a.samples_dir}/{sid}/mines.json"))
        if fixed is not None:
            mines = [m for m in mines if (sid, m["id"]) in fixed]
        if not mines:
            continue
        lane = json.load(open(f"{a.lane_dir}/lane-{sid}.json"))["findings"]
        lane_items = [{"ref": f["id"], "text":
                       f"{f['id']} [{f['verdict']}] {f.get('reason','')} "
                       f"证据:{f.get('evidence','')}"}
                      for f in lane if f["verdict"] != "响应"]
        bare = parse_json_loose(
            open(f"{a.bare_dir}/bare-{sid}.out").read())["findings"]
        bare_items = [{"ref": f"B{i+1}", "text":
                       f"B{i+1} {b.get('issue','')} 依据:"
                       f"{b.get('tender_basis','')} 原文:"
                       f"{b.get('bid_quote','')}"}
                      for i, b in enumerate(bare)]
        scripts = open(f"{a.scripts_dir}/{sid}-all.txt").read()
        slines = [l.strip() for l in scripts.splitlines()
                  if re.search(r"RISK|缺环|不一致|不符|过期|失效|未覆盖|"
                               r"倒置|早于|短于|未覆盖截止", l)]
        script_items = [{"ref": f"K{i+1}", "text": f"K{i+1} {l[:260]}"}
                        for i, l in enumerate(slines)]
        blocks = []
        for m in mines:
            manifest["mines"] += 1
            tlines, texact = exact_lines(tender, m["tender_basis"])
            blines, bexact = exact_lines(bid, m["bid_quote"])
            manifest["tender_exact"] += texact
            manifest["bid_exact"] += bexact
            if not (texact and bexact):
                manifest["recall_miss"].append(
                    {"sample": sid, "id": m["id"],
                     "tender_exact": texact, "bid_exact": bexact})
            q = (m.get("subtype", "") + " " + m["bid_quote"] + " " +
                 m.get("correct", "") + " " + m["tender_basis"])
            ctx = ([f"[招标原文行] {l}" for l in tlines] +
                   [f"[标书原文行] {l}" for l in blines])
            if not texact:
                ctx.append("[招标 RECALL_MISS: tender_basis 未逐字命中]")
            if not bexact:
                ctx.append("[标书 RECALL_MISS: bid_quote 未逐字命中]")
            blocks.append(
                f"--- {m['id']} {m.get('cat','')} {m.get('subtype','')}\n"
                f"造题: 招标依据={m['tender_basis']} | "
                f"标书错误={m['bid_quote']} | 正确={m.get('correct','')}\n"
                f"原文行(精确召回): {' ;; '.join(ctx) or '无'}\n"
                f"语义车道候选: "
                f"{' ;; '.join(c['text'][:260] for c in top(q, lane_items)) or '无'}\n"
                f"裸模候选: "
                f"{' ;; '.join(c['text'][:260] for c in top(q, bare_items)) or '无'}\n"
                f"脚本候选: "
                f"{' ;; '.join(c['text'][:260] for c in top(q, script_items, k=5)) or '无'}")
        # batch with prompt-size guard (<28k chars)
        batches, cur = [], []
        for b in blocks:
            if cur and (len(cur) >= a.batch or
                        sum(len(x) for x in cur) + len(b) > 24000):
                batches.append(cur)
                cur = []
            cur.append(b)
        if cur:
            batches.append(cur)
        for ci, chunk in enumerate(batches):
            if fixed is not None:
                head = (
                    f"你是审标测试裁判，逐雷对账{len(chunk)}条。只输出JSON，不要解释。\n"
                    "本批雷已在固定valid集内，有效性已定，不要重判valid；"
                    "只判各路是否查出。\n"
                    "- lane_hit/bare_hit/script_hit：对应候选中有明确指出该雷"
                    "实质错误（点名错值/矛盾/缺项对象及正确口径）才true，"
                    "泛泛部分响应/未找到证据不算；hit时在note写候选ref。\n"
                    "- 原文行是逐字召回的招标/标书原文，据此核对造题事实；"
                    "候选只是检索召回，可能无关，勿因出现就判hit。\n"
                    '只输出：{"mines":[{"id":"M01","lane_hit":false,'
                    '"bare_hit":false,"script_hit":false,"note":"依据/ref"}]}\n'
                    f"{len(chunk)}条全覆盖，逐条认真判，不要全true或全false偷懒。\n")
            else:
                head = (
                    f"你是审标测试裁判，逐雷对账{len(chunk)}条。只输出JSON，不要解释。\n"
                    "判定：\n"
                    "- valid：结合原文行，招标规则明确且标书确实违反"
                    "（算术/日期复算真错）才true；标书未记载该错误事实、"
                    "规则不存在或关键日期/数值不在原文、算术其实正确→false。"
                    "造题声称的数值若原文行找不到依据，不要替造题补假设；"
                    "RECALL_MISS的quote按未逐字命中处理，valid须更严。\n"
                    "- 判定口径（round18明写，治valid漂移）：质保届满="
                    "起算+期限-1天，写成周年对应日即错；验收不得早于"
                    "竣工；证书有效期须覆盖投标截止日（至截止日前一天"
                    "即未覆盖）；交付不得早于合同生效日；工期天数须与"
                    "起止跨度一致（差>=2天即错）；定额/逐区分配少配即"
                    "违反。招标原文行写明上述口径时按此判valid。\n"
                    "- lane_hit/bare_hit/script_hit：对应候选中有明确指出该雷"
                    "实质错误（点名错值/矛盾/缺项对象及正确口径）才true，"
                    "泛泛部分响应/未找到证据不算；hit时在note写候选ref。\n"
                    "- 候选只是检索召回，可能无关，勿因出现就判hit。\n"
                    '只输出：{"mines":[{"id":"M01","valid":true,'
                    '"lane_hit":false,"bare_hit":false,"script_hit":false,'
                    '"note":"依据/ref"}]}\n'
                    f"{len(chunk)}条全覆盖，逐条认真判，不要全true或全false偷懒。\n")
            p = head + "\n".join(chunk)
            fn = f"{a.out_dir}/judge-{a.tag}-{sid}-c{ci+1}.txt"
            open(fn, "w").write(p)
            manifest["prompts"].append({"file": fn, "chars": len(p),
                                        "mines": len(chunk)})
            print(fn, len(p))
    mfn = f"{a.out_dir}/judge-{a.tag}-manifest.json"
    json.dump(manifest, open(mfn, "w"), ensure_ascii=False, indent=1)
    print(f"mines={manifest['mines']} tender_exact="
          f"{manifest['tender_exact']} bid_exact={manifest['bid_exact']} "
          f"miss={manifest['recall_miss']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
