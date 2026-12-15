#!/usr/bin/env python3
"""哨兵回归集 (v1.13.0, 借鉴 W02 增强器哨兵 4/4 口径): fixed synthetic
cases with known expected exit codes; run before every release.
Any sentinel flip = regression, block the release.
Usage: python3 tests/sentinel/run_sentinel.py ; exit 2 on flip.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "scripts"
CASES = [
    ("check_date_chain.py", "date-chain-bad.txt", 2),   # 届满差一天必报
    ("check_date_chain.py", "date-chain-good.txt", 0),  # 减一天吻合不报
    ("degenerate_probe.py", "degenerate.txt", 2),       # 索要工具型退化
    # round12 新雷型固化 (2026-12-14)
    ("check_date_chain.py", "date-chain-inverted.txt", 2),  # 开工早于签订
    ("check_consistency.py", "parts-sum-bad.txt", 2),   # 分项枚举合计≠总价
    ("check_consistency.py", "parts-sum-good.txt", 0),  # 合计吻合不报
    ("vote_merge.py", ["vote-count-a.json", "vote-count-b.json"], 2),  # 计数捕获
    # audit batch1 pending (2026-12-14)
    ("check_consistency.py", ["money-wan-overlimit.txt", "--limit", "990000"], 2),  # 万元超限价
    ("check_amounts.py", "amounts-nearest.txt", 2),  # 最近邻配对
    ("check_date_chain.py", "date-chain-far.txt", 2),  # 届满差>366天
    ("vote_merge.py", ["vote-same-source.json", "vote-other.json"], 2),  # 同源一票+无绝对多数
    # round14 counting lane
    ("check_consistency.py", "count-sum-bad.txt", 2),   # 分区合计≠总数必报
    ("check_consistency.py", "count-sum-good.txt", 0),  # 合计吻合不报
    # round15 counting/date-chain governance
    ("check_date_chain.py", "date-chain-validity-bad.txt", 2),   # 有效期差1天
    ("check_date_chain.py", "date-chain-validity-good.txt", 0),
    ("check_date_chain.py", "date-chain-span-bad.txt", 2),       # 工期跨度+验收倒置
    ("check_date_chain.py", "date-chain-cert-expiry.txt", 0),    # 证书有效期至X年非期限
    ("check_consistency.py", "tax-triple-bad.txt", 2),           # 含税漏税额
    ("check_consistency.py", "tax-triple-good.txt", 0),
    ("check_consistency.py", "discount-bad.txt", 2),             # 下浮金额算术
    ("check_consistency.py", ["quota-bid.txt", "--tender", "quota-tender.txt"], 2),
    ("check_consistency.py", ["quota-bid-good.txt", "--tender", "quota-tender.txt"], 0),
    # round15 借鉴 W02 F176 closing等长守卫 / D8 cluster bootstrap
    ("degenerate_probe.py", "closing-frozen.txt", 2),  # 首末计数等长不等必报
    ("degenerate_probe.py", "closing-good.txt", 0),    # 首末计数一致不报
    ("paired_eval.py", "paired-cluster.json", 2),      # cluster CI + 有害14.3%超5%线exit2门禁(round22)
    # round15 B路 右列分值评分表车道
    ("score_matrix.py", "scorecol-good.txt", 0),       # 右列0-X分值定稿
    # round16 日期链证书覆盖/届满变体
    ("check_date_chain.py",
     ["date-chain-cert-bad.txt", "--tender", "date-chain-cert-tender.txt"], 2),
    ("check_date_chain.py",
     ["date-chain-cert-good.txt", "--tender", "date-chain-cert-tender.txt"], 0),
    ("check_date_chain.py", "date-chain-expiry-variant.txt", 2),
    ("check_date_chain.py",
     ["date-chain-example-bad.txt", "--tender",
      "date-chain-example-tender.txt"], 2),
    # round16 coverage downgrade: summary clears 降级背景 only,
    # P0a true alarm still per-hit (gate semantics unchanged)
    ("check_coverage.py", ["coverage-downgrade-hits.json",
                           "coverage-downgrade-summary-only.md"], 2),
    ("check_coverage.py", ["coverage-downgrade-hits.json",
                           "coverage-downgrade-good.md"], 0),
    # round16 C: mid-column score lane + F180 type-mismatch flag
    ("score_matrix.py", "scorecol-midcol.txt", 0),
    ("vote_merge.py", ["vote-type-a.json", "vote-type-b.json"], 2),
    # round17 quote lane: sentence amount_sum/unit_price/tax-rate/
    # discount named alarms; self-consistent version stays silent
    ("check_consistency.py", "quote-lane-bad.txt", 2),
    ("check_consistency.py", "quote-lane-good.txt", 0),
    # round18 count/quota lane: 定额/份数/分配/比例/每X配Y/分项下限
    ("check_counts.py", ["count-lane-bid.txt", "--tender",
                         "count-lane-tender.txt"], 2),
    ("check_counts.py", ["count-lane-good.txt", "--tender",
                         "count-lane-tender.txt"], 0),
    # round19 shape fuse: repetition abort + lane token cap
    ("degenerate_probe.py", "repeat-loop.txt", 2),
    ("degenerate_probe.py", ["closing-good.txt", "--token-cap=10",
                             "--completion-tokens=99"], 2),
]


def main() -> int:
    flips = 0
    for script, case, want in CASES:
        args = case if isinstance(case, list) else [case]
        r = subprocess.run([sys.executable, str(SCRIPTS / script)]
                           + [str(HERE / c) if not c.startswith("--")
                              and not c.replace(".", "").isdigit() else c
                              for c in args],
                           capture_output=True, text=True)
        ok = r.returncode == want
        flips += 0 if ok else 1
        print(f"{'PASS' if ok else 'FLIP'} {script} {case} "
              f"exit={r.returncode} want={want}")
    print(f"sentinel {len(CASES)-flips}/{len(CASES)}")
    return 2 if flips else 0


if __name__ == "__main__":
    raise SystemExit(main())
