#!/usr/bin/env python3
"""撒网扫描: find judgment-bearing lines in extracted tender text.

Deterministic guardrail (method absorbed from tender-review-kit's
双扫描 idea, implemented from scratch): the model must not rely on
reading alone; this scan produces a hit list that the review then
has to account for line by line (see check_coverage.py).

Categories: 废标判决 / 资格门槛 / 证明材料 / 时间节点 / 评分 / 实质性标记(★▲)
Usage: scan_keywords.py EXTRACTED.txt [-o hits.json]
"""
import argparse
import json
import re
import sys
from pathlib import Path

CATEGORIES = {
    "废标判决": ["废标", "无效投标", "否决", "不予受理", "取消投标资格",
                 "作废", "拒收", "不得参加", "一票否决", "视为撤销",
                 "视为撤回", "将被拒绝", "不予考虑", "按否决投标处理",
                 "取消中标资格", "异常低价"],
    "资格门槛": ["资格要求", "资质", "注册资本", "业绩", "信誉", "失信",
                 "联合体", "分包", "转包", "安全生产许可证"],
    "证明材料": ["营业执照", "资质证书", "检测报告", "审计报告", "社保证明",
                 "完税证明", "授权委托书", "法人代表", "身份证复印件"],
    "时间节点": ["投标截止", "开标时间", "递交截止", "保证金", "投标有效期",
                 "答疑", "澄清截止", "踏勘"],
    "评分": ["评分办法", "评分标准", "得分", "分值", "权重", "评标基准价",
             "价格分", "技术分", "商务分"],
    "实质性标记": ["★", "▲", "实质性响应", "负偏离", "正偏离", "偏离表"],
}
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


def scan(text: str) -> list[dict]:
    hits = []
    location = "?"
    for lineno, line in enumerate(text.splitlines(), 1):
        m = MARKER.search(line)
        if m:
            location = m.group(1)
        for cat, words in CATEGORIES.items():
            for w in words:
                if w in line:
                    hits.append({
                        "id": f"H{len(hits)+1:04d}",
                        "category": cat,
                        "keyword": w,
                        "location": location,
                        "line": lineno,
                        "text": line.strip()[:200],
                    })
                    break  # one hit per category per line
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    hits = scan(text)
    payload = {"source": args.file, "total": len(hits), "hits": hits}
    out = json.dumps(payload, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
        by_cat = {}
        for h in hits:
            by_cat[h["category"]] = by_cat.get(h["category"], 0) + 1
        print(f"{len(hits)} hits -> {args.out}  {by_cat}")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
