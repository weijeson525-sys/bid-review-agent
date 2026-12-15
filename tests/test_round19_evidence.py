#!/usr/bin/env python3
"""round19 lane 多 evidence 锚定: validate_evidence 保逐字段、剔编造段。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from semantic_lane import SYSTEM, norm, validate_evidence  # noqa: E402

BID = ("报价表：展柜 6台 单价3100元 合价22200元；"
       "灯具 10套 单价800元 合价8000元。工期90日历天，质保24个月。")
BN = norm(BID)


def test_multi_segment_all_kept():
    ev, kept, dropped = validate_evidence(
        "展柜 6台 单价3100元 合价22200元；灯具 10套 单价800元 合价8000元", BN)
    assert (kept, dropped) == (2, 0) and "22200" in ev and "8000" in ev


def test_fabricated_segment_dropped_not_whole():
    ev, kept, dropped = validate_evidence(
        "展柜 6台 单价3100元 合价22200元；灯具合价9999元不存在", BN)
    assert (kept, dropped) == (1, 1) and "22200" in ev


def test_all_fabricated_and_empty():
    assert validate_evidence("编造的一段话", BN) == ("", 0, 1)
    assert validate_evidence("", BN) == ("", 0, 0)


def test_prompt_requires_multi_anchor():
    assert "多问题多锚定" in SYSTEM and "逐字抄整行" in SYSTEM


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
