#!/usr/bin/env python3
"""coverage 语义判定介入 (round17): pool-adjudicate scan hits that the
deterministic coverage guard still alarms on, downgrading only clear
false alarms so the remaining 误报浓度 drops without losing true hits.

Why: round16 remaining coverage 误报 ~38% and row+context rules hit
their ceiling -- remaining false alarms are 程序叙述/定义/表单 shapes
that are textually identical to true hits. A semantic judge with the
prev/next context window can separate them; deterministic rules cannot.

Safety (redline first, F181 zero-harm gate borrowed from W02):
  1. Model must say 误报 AND name an allowed false-alarm type.
  2. Deterministic guard (scan_keywords._downgrade_guard shapes:
     联合体/分包禁令, 材料义务, ★▲义务, 无效情形枚举...) forces keep
     regardless of the model verdict.
  3. Uncertain / missing / malformed verdict = keep (真命中).
  4. Downgraded hits are NOT deleted: category becomes 语义降级,
     original categories/keyword/location/model reason stay on the
     hit, and check_coverage still requires an explicit
     汇总处置：语义降级 declaration to clear them. No declaration,
     still alarms. Gate semantics unchanged.
  5. Only P0a hits （废标判决/资格门槛/实质性标记） are adjudicated by
     default -- those are the per-hit-clearing burden. --all widens.

Sending hit lines+context to the pool is out-of-machine processing:
same explicit-consent rule as semantic_lane (see SKILL.md 铁律).
Pool input <20k tokens/batch, concurrency is the caller's job (<=3),
429/503 = PoolRateLimit hard stop, exit 3, no retry storm.

Usage:
  coverage_semantic.py hits.json -o hits-adjudicated.json
      [--report REPORT.md]   # only adjudicate uncovered hits
      [--batch 20] [--all] [--model gpt-latest]
Exit 0: adjudication complete, census clean.
Exit 2: census gap / bad input.  Exit 3: pool 429/503.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pool_call import chat, PoolRateLimit, PoolError  # noqa: E402
import scan_keywords as sk  # noqa: E402

P0A = {"废标判决", "资格门槛", "实质性标记"}
SEMANTIC_CATEGORY = "语义降级"
FALSE_TYPES = {"政策背景", "名单碎行", "定义说明", "标题目录", "表单残留",
               "程序叙述", "评分描述", "合同执行", "背景信息", "其他误报"}

SYSTEM = """你是审标覆盖护栏报警的语义判定员。下面是招标文件撒网扫描命中行（类别多为废标判决/资格门槛/实质性标记），覆盖护栏要求逐条处置，你判断每条是真命中还是误报，并结合前后行上下文。

真命中：该行含投标人须逐条核对的资格条件/废标无效后果/★▲实质性要求/证明材料义务/承诺声明义务/期限金额门槛，漏处置可能漏红线。包括：失信名单的资格后果句（未被列入…不得参加）、业绩/资质的具体门槛、▲参数后的证明材料要求、联合体/分包的禁止或限制、承诺函声明函的实质承诺内容、无效情形枚举项本身。

误报：该行只是政策背景套话、失信名单名称碎行（仅名单名续行、无资格后果）、★/偏离表定义与填写说明、标题目录标签、表单填空残留（字段名罗列）、程序叙述（采购人/代理/评审做什么，无投标人义务）、评分描述（打分档位本身，材料义务在别处）、合同执行套话、背景信息。汇总交代即可，无逐条处置价值。

判定纪律（红线优先）：拿不准一律判真命中。只有明确属于误报形态才判误报。同一行既有背景又有具体义务/门槛/后果的，判真命中。

只输出JSON数组，每条 {"id":"...","label":"真命中或误报","type":"真命中或误报类型","reason":"一句话依据"}。误报type从选：政策背景/名单碎行/定义说明/标题目录/表单残留/程序叙述/评分描述/合同执行/背景信息/其他误报。真命中type写"真命中"。不许漏条、不许合并、不许解释性文字。"""


def _categories(h):
    return h.get("categories") or [h.get("category", "")]


def guard_keep(h):
    """Deterministic never-downgrade guard, model verdict aside."""
    text = h.get("text", "")
    # round17 dual-judge residual losses (3/239): signature duties,
    # invalid-bid consequence lines naming the bidder, and bare
    # fragments too short to judge (context may carry the duty)
    if len(text.strip()) <= 8:
        return True
    if re.search(r"签字|盖章|加盖公章", text) and \
            re.search(r"须|应|必须", text):
        return True
    if re.search(r"无效|废标|否决", text) and \
            re.search(r"供应商|投标人", text):
        return True
    if re.search(r"失信|黑名单", text):
        return True  # dishonesty consequence lines, fresh200 loss
    ctx = (h.get("context_prev", "") + "|" + h.get("context_next", ""))
    for cat in _categories(h):
        if sk._downgrade_guard(cat, h.get("keyword", ""), sk._norm(text),
                               sk._norm(ctx)):
            return True
    return False


VERIFY_SYSTEM = """你是审标覆盖护栏的对抗复核员。另一判定员把下面命中行判为误报（拟降级为汇总处置）。你的任务是尽力找出它其实是真命中的理由：只要该行或其上下文含投标人须逐条核对的资格条件/废标无效后果/★▲实质性要求/证明材料义务/承诺声明/期限金额门槛/失信资格后果/联合体分包限制，或你拿不准，就判真命中（否决降级）。只有确属政策背景/名单碎行/定义说明/标题目录/表单残留/程序叙述/评分描述/合同执行/背景信息且无逐条处置价值，才判误报（同意降级）。
只输出JSON数组 {"id":"...","label":"真命中或误报","type":"...","reason":"一句话"}，不许漏条。"""


def adjudicate_batch(hits, model=None, system=None):
    payload = [{"id": h["id"], "category": "/".join(_categories(h)),
                "keyword": h.get("keyword", ""),
                "prev": (h.get("context_prev") or "")[:160],
                "text": h.get("text", "")[:400],
                "next": (h.get("context_next") or "")[:160]}
               for h in hits]
    prompt = ("逐条判定以下 %d 条，id 依次为 %s，必须恰好返回 %d 条。\n"
              % (len(hits), ",".join(h["id"] for h in hits), len(hits))
              + json.dumps(payload, ensure_ascii=False))
    res = chat([{"role": "system", "content": system or SYSTEM},
                {"role": "user", "content": prompt}],
               max_tokens=6000, timeout=900, model=model)
    txt = re.sub(r"^```(?:json)?|```$", "", res["content"].strip(),
                 flags=re.M).strip()
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        raise PoolError("语义判定输出无JSON数组: %s" % txt[:200])
    rows = json.loads(m.group(0))
    return {r["id"]: r for r in rows if isinstance(r, dict) and r.get("id")}, \
        res.get("usage")


def apply_verdicts(hits, verdicts, verify=None):
    """Mutate hits in place; return stats. Downgrade only on
    model 误报 + allowed type + guard pass + (when verify given)
    adversarial second judge also 误报. Everything else keeps.
    Round17 measured single-judge true loss 17/239 (7.1%) on the
    labelled 400 -- dual agreement is the zero-harm gate."""
    stats = Counter()
    for h in hits:
        v = verdicts.get(h["id"])
        if v is None:
            h["semantic_label"] = "真命中"
            h["semantic_reason"] = "判定缺条，按真命中保留"
            stats["missing_kept"] += 1
            continue
        label, typ = v.get("label"), v.get("type")
        h["semantic_label"] = label if label in ("真命中", "误报") else "真命中"
        h["semantic_type"] = typ
        h["semantic_reason"] = (v.get("reason") or "")[:200]
        if label != "误报":
            stats["kept_true"] += 1
        elif typ not in FALSE_TYPES:
            h["semantic_label"] = "真命中"
            h["semantic_reason"] += "（误报类型不在允许集，保留）"
            stats["kept_bad_type"] += 1
        elif verify is not None and \
                (verify.get(h["id"]) or {}).get("label") != "误报":
            h["semantic_label"] = "真命中"
            h["semantic_reason"] += "（对抗复核否决降级）"
            stats["kept_verify_veto"] += 1
        elif guard_keep(h):
            h["semantic_label"] = "真命中"
            h["semantic_reason"] += "（确定性护栏命中，模型误报判定被否决）"
            stats["kept_guard_veto"] += 1
        else:
            h["downgraded_from"] = _categories(h)
            h["downgrade_reason"] = "语义判定:%s" % typ
            h["categories"] = [SEMANTIC_CATEGORY]
            h["category"] = SEMANTIC_CATEGORY
            stats["downgraded"] += 1
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("hits")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--report", help="只判定报告未覆盖的命中")
    ap.add_argument("--batch", type=int, default=20)
    ap.add_argument("--all", action="store_true",
                    help="判定全部类别（默认只判定P0a）")
    ap.add_argument("--model")
    ap.add_argument("--verify-model", default="gpt-6-astra",
                    help="对抗复核模型（只复核拟降级候选，双判误报才降级）；"
                         "传 none 关闭复核（不推荐，真命中误丢率实测7%%）")
    a = ap.parse_args()
    data = json.loads(Path(a.hits).read_text(encoding="utf-8"))
    hits = data.get("hits") if isinstance(data, dict) else data
    if not hits:
        print("hits为空，拒绝判定", file=sys.stderr)
        return 2
    targets = [h for h in hits
               if a.all or P0A & set(_categories(h))]
    if a.report:
        import check_coverage as cc
        report = Path(a.report).read_text(encoding="utf-8",
                                          errors="replace")
        unc = {h["id"] for h in cc.uncovered_hits(hits, report)}
        targets = [h for h in targets if h["id"] in unc]
    print("[coverage-semantic] targets=%d/%d batch=%d"
          % (len(targets), len(hits), a.batch), file=sys.stderr)
    verdicts, usages = {}, []
    try:
        for i in range(0, len(targets), a.batch):
            got, usage = adjudicate_batch(targets[i:i + a.batch],
                                          model=a.model)
            verdicts.update(got)
            usages.append(usage)
            print("[coverage-semantic] batch %d got=%d"
                  % (i // a.batch + 1, len(got)), file=sys.stderr)
    except PoolRateLimit as e:
        print("RATE_LIMIT_STOP: %s" % e, file=sys.stderr)
        return 3
    except (PoolError, json.JSONDecodeError) as e:
        print("POOL_ERROR: %s" % e, file=sys.stderr)
        return 2
    verify = None
    if a.verify_model and a.verify_model != "none":
        cand = [h for h in targets
                if (verdicts.get(h["id"]) or {}).get("label") == "误报"
                and (verdicts.get(h["id"]) or {}).get("type")
                in FALSE_TYPES and not guard_keep(h)]
        print("[coverage-semantic] verify candidates=%d model=%s"
              % (len(cand), a.verify_model), file=sys.stderr)
        verify = {}
        try:
            for i in range(0, len(cand), a.batch):
                got, usage = adjudicate_batch(
                    cand[i:i + a.batch], model=a.verify_model,
                    system=VERIFY_SYSTEM)
                verify.update(got)
                usages.append(usage)
        except PoolRateLimit as e:
            print("RATE_LIMIT_STOP: %s" % e, file=sys.stderr)
            return 3
        except (PoolError, json.JSONDecodeError) as e:
            print("POOL_ERROR: %s" % e, file=sys.stderr)
            return 2
    stats = apply_verdicts(targets, verdicts, verify=verify)
    summary = {"targets": len(targets), "stats": dict(stats),
               "usage": usages}
    out = {"source": a.hits, "total": len(hits),
           "semantic_summary": summary, "hits": hits}
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print("降级命中须在报告写 汇总处置：语义降级 p.a-p.b 已汇总交代，见<表>"
          " 才清除；真命中仍逐条处置。")
    return 2 if stats.get("missing_kept") else 0


if __name__ == "__main__":
    sys.exit(main())
