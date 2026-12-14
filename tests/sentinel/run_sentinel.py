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
]


def main() -> int:
    flips = 0
    for script, case, want in CASES:
        r = subprocess.run([sys.executable, str(SCRIPTS / script),
                            str(HERE / case)],
                           capture_output=True, text=True)
        ok = r.returncode == want
        flips += 0 if ok else 1
        print(f"{'PASS' if ok else 'FLIP'} {script} {case} "
              f"exit={r.returncode} want={want}")
    print(f"sentinel {len(CASES)-flips}/{len(CASES)}")
    return 2 if flips else 0


if __name__ == "__main__":
    raise SystemExit(main())
