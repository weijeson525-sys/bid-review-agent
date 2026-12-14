#!/usr/bin/env python3
"""Shared input guard (v1.7.0, adversarial test): downstream scripts must
never silently pass on empty/missing input. Empty extracted text means
extraction failed or was skipped; reporting '0 risks' then is a false
all-clear (red-level bug found 2026-12-14: 8 scripts exit0 on empty)."""
import sys
from pathlib import Path


def read_input(path: str, min_chars: int = 50) -> str:
    p = Path(path)
    if not p.is_file():
        print(f"文件不存在: {path}", file=sys.stderr)
        sys.exit(2)
    text = p.read_text(encoding="utf-8", errors="replace")
    # coordinate markers ([[p.1]]/[[¶3]]/[[L50]]/[[文件:x]]...) are not
    # body text: a file of markers alone must not pass the near-empty
    # guard (code audit 2026-12-14)
    import re as _re
    body = "".join(_re.sub(r"\[\[[^\]]*\]\]", "", text).split())
    if len(body) < min_chars:
        print(f"输入近空（{len(body)} 字 < {min_chars}）: {path}；"
              "抽取可能失败/扫描件未OCR，拒绝报平安", file=sys.stderr)
        sys.exit(2)
    if body.count("\ufffd") / max(len(body), 1) > 0.05:
        print(f"输入乱码率过高（替换字符 {body.count(chr(0xfffd))}/{len(body)}）: {path}；"
              "编码错误或损坏文件，拒绝报平安", file=sys.stderr)
        sys.exit(2)
    return text
