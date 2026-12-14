#!/usr/bin/env python3
"""覆盖护栏: every scan hit must be accounted for in the review output.

A hit counts as covered when its id (H0001) or its location+keyword
appears in the report/checklist text. Uncovered hits are listed;
exit 2 if any remain, so a review cannot silently skip a red line.

Usage: check_coverage.py hits.json REPORT.md [MORE.md ...]
"""
import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    report = "\n".join(
        Path(p).read_text(encoding="utf-8", errors="replace")
        for p in sys.argv[2:]
    )
    uncovered = []
    for h in data["hits"]:
        if h["id"] in report:
            continue
        if h["keyword"] in report and h["location"] in report:
            continue
        uncovered.append(h)
    total = data["total"]
    print(f"covered {total - len(uncovered)}/{total}")
    for h in uncovered:
        print(f"UNCOVERED {h['id']} [{h['category']}] {h['keyword']} "
              f"@ {h['location']}: {h['text'][:80]}")
    return 2 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
