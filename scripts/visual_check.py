#!/usr/bin/env python3
"""视觉核查: seal shape/position + image-hidden-text OCR lane.

Seal geometry (measured 2026-12-14 on constructed ground-truth pages,
A4 rendered at 72dpi, 4px grid cells = 1.41mm):
  - round seal （公章/专用章候选）: bbox ~29x29 cells (~41mm), fill ~0.46
  - square seal （法人章候选）:    bbox ~16x16 cells (~23mm), fill ~0.75
  - red annotation text:          bbox ~10x6 cells, aspect ~1.7 (not a seal)
  - black seals (photocopies) show the same geometry in the dark channel,
    while body text lines are only 4-5 cells tall, so a dark square-ish
    blob >=12 cells is a black-seal candidate, not text.
Classification is by size+aspect only -- candidates, never verdicts.
Arc text on round seals is not reliably OCR-readable (measured: company
name missed by RapidOCR, misread by a vision model), so seal identity /
authenticity stays human or vision-model confirmation.

Flags: demand page with no seal-shaped blob （疑似无章）; seal only in the
header strip; page demands 公章 but only a square seal is present (or
demands 法人章 but only a round seal) = 两章互换/代盖候选； black-seal
candidate (downgrades 疑似无章 to 人工确认复印件）; many non-seal red
blobs （红字批注候选）.

Image-hidden text （图片藏字）: embedded-image coverage per page from
pdfimages (display size = pixels/ppi vs page size). OCR candidates are
pages whose image coverage the extracted text cannot explain, embedded
screenshots in text pages, and seal-demand pages. OCR engines, in order:
  1. RapidOCR (rapidocr-onnxruntime) importable in this interpreter, or
     in the interpreter named by env BID_OCR_PYTHON (a venv python);
  2. tesseract binary with chi_sim;
  3. neither -> reported explicitly as OCR缺失 with install path, risk
     pages flagged for human image review -- never as "no hidden text".
Keyword hits count only when absent from the page's extracted text
(already-extracted clauses are not hidden text).
Measured 2026-12-14: RapidOCR venv 384MB slim (headless opencv),
~4-6s/page at 150dpi, hidden red-line clauses read verbatim.

Optional --pool-vision sends flagged seal pages (max 6, 2 per call) as
base64 image_url to the pool vision model via pool_call.py (env config
there). Explicit opt-in only: page images leave the machine. Measured:
seal type/color/swap judged correctly 4/4 pages, ~2385 image tokens/page.

Usage:
  visual_check.py BID.pdf EXTRACTED.txt [--no-ocr] [--ocr-max 60]
                  [--pool-vision] [--pool-max 6]
Env: BID_OCR_PYTHON=/path/to/venv/bin/python (RapidOCR venv)
Exit 2: any flagged page (incl. OCR-missing with risk pages).
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _guard import read_input

# 盖章/签字 are demand words, not red lines: OCR reading them off a
# 落款 line absent from extracted text is a measured false positive.
OCR_KEYWORDS = ["废标", "否决", "无效投标", "资格", "★", "▲",
                "保证金", "限价", "截止", "不得", "禁止",
                "联合体", "分包", "取消中标"]
CELL_MM = 4 / 72 * 25.4  # render 72dpi, 4px cells


def read_ppm(path):
    data = Path(path).read_bytes()
    idx, tokens = 0, []
    while len(tokens) < 4:
        while idx < len(data) and data[idx:idx + 1].isspace():
            idx += 1
        if idx >= len(data):
            raise ValueError(f"PPM头部不完整: {path}")
        if data[idx:idx + 1] == b"#":
            while idx < len(data) and data[idx:idx + 1] not in (b"\n", b""):
                idx += 1
            continue
        start = idx
        while idx < len(data) and not data[idx:idx + 1].isspace():
            idx += 1
        tokens.append(data[start:idx])
    if tokens[0] != b"P6":
        raise ValueError(f"PPM魔数非法 {tokens[0]!r}: {path}")
    # single whitespace separator after maxval; CRLF counts as one
    if data[idx:idx + 2] == b"\r\n":
        idx += 2
    elif idx < len(data):
        idx += 1
    w, h, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    if w <= 0 or h <= 0 or maxval != 255:
        raise ValueError(f"PPM尺寸/最大通道值非法 {w}x{h} max={maxval}")
    raster = data[idx:]
    if len(raster) < w * h * 3:
        raise ValueError(f"PPM像素数据不足 {len(raster)}<{w*h*3}: {path}")
    return w, h, raster

def _components(grid, gw, gh):
    blobs, seen = [], bytearray(gw * gh)
    for s in range(gw * gh):
        if not grid[s] or seen[s]:
            continue
        stack, cells, sx, sy = [s], 0, 0, 0
        x0 = x1 = s % gw
        y0 = y1 = s // gw
        seen[s] = 1
        while stack:
            c = stack.pop()
            cells += 1
            cx, cy = c % gw, c // gw
            sx += cx
            sy += cy
            x0, x1 = min(x0, cx), max(x1, cx)
            y0, y1 = min(y0, cy), max(y1, cy)
            for nb in (c - 1, c + 1, c - gw, c + gw):
                if 0 <= nb < gw * gh and grid[nb] and not seen[nb] \
                        and abs((nb % gw) - cx) <= 1:
                    seen[nb] = 1
                    stack.append(nb)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        blobs.append({"cells": cells, "bw": bw, "bh": bh,
                      "fill": round(cells / (bw * bh), 2),
                      "cx": round((sx / cells) / gw, 2),
                      "cy": round((sy / cells) / gh, 2)})
    blobs.sort(key=lambda b: -b["cells"])
    merged = []
    for b in blobs:  # concentric seal rings/star share a centroid
        if any(abs(b["cx"] - m["cx"]) < 0.05
               and abs(b["cy"] - m["cy"]) < 0.05 for m in merged):
            continue
        merged.append(b)
    return merged


def page_blobs(w, h, raster, cell=4):
    """One pass -> (red blobs, dark blobs) with bbox geometry."""
    gw, gh = (w + cell - 1) // cell, (h + cell - 1) // cell
    red, dark = bytearray(gw * gh), bytearray(gw * gh)
    for y in range(h):
        row, gy = y * w * 3, y // cell
        for x in range(w):
            i = row + x * 3
            r, g, b = raster[i], raster[i + 1], raster[i + 2]
            if r > 150 and r > g + 60 and r > b + 60:
                red[gy * gw + x // cell] = 1
            elif r < 110 and g < 110 and b < 110:
                dark[gy * gw + x // cell] = 1
    return _components(red, gw, gh), _components(dark, gw, gh)


def seal_kind(b):
    """'round' 公章候选 / 'square' 法人章候选 / None 非章形.
    Size thresholds in mm so they survive render-dpi changes."""
    w_mm, h_mm = b["bw"] * CELL_MM, b["bh"] * CELL_MM
    if b["cells"] < 80 or min(w_mm, h_mm) < 16:
        return None
    if not 0.72 <= b["bw"] / b["bh"] <= 1.38:
        return None
    return "round" if max(w_mm, h_mm) >= 30 else "square"


def quadrant(b):
    vert = "上" if b["cy"] < 0.33 else ("中" if b["cy"] < 0.67 else "下")
    horiz = "左" if b["cx"] < 0.33 else ("中" if b["cx"] < 0.67 else "右")
    return vert + horiz


def image_coverage(pdf):
    """{page: coverage 0..1} from pdfimages display size; None if no tool.
    Falls back to pixel-area heuristic when ppi/page-size unavailable."""
    if not shutil.which("pdfimages"):
        return None
    page_sizes = {}
    if shutil.which("pdfinfo"):
        r = subprocess.run(["pdfinfo", "-f", "1", "-l", "100000", pdf],
                           capture_output=True, text=True)
        for m in re.finditer(r"Page\s+(\d+) size:\s*([\d.]+) x ([\d.]+) pts",
                             r.stdout):
            page_sizes[int(m.group(1))] = (float(m.group(2)) / 72,
                                           float(m.group(3)) / 72)
        if not page_sizes:
            m = re.search(r"Page size:\s*([\d.]+) x ([\d.]+) pts", r.stdout)
            if m:
                page_sizes[0] = (float(m.group(1)) / 72,
                                 float(m.group(2)) / 72)
    r = subprocess.run(["pdfimages", "-list", pdf],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None  # tool failure is not coverage 0 (audit)
    cov = {}
    for ln in r.stdout.splitlines()[2:]:
        p = ln.split()
        if len(p) < 14 or not p[0].isdigit():
            continue
        try:
            pg, iw, ih = int(p[0]), int(p[3]), int(p[4])
            xppi, yppi = float(p[12]), float(p[13])
        except (ValueError, IndexError):
            continue
        _ps = page_sizes.get(pg) or page_sizes.get(0)
        if _ps and xppi > 0 and yppi > 0:
            c = (iw / xppi) * (ih / yppi) / (_ps[0] * _ps[1])
        else:
            c = 1.0 if iw * ih >= 800 * 1000 else 0.2
        cov[pg] = min(1.0, cov.get(pg, 0) + c)
    return cov


_PAGE_MARKER = re.compile(
    r"\[\[\s*(?:[pP]\.\s*(\d+)|[pP]age\s*(\d+)|第\s*(\d+)\s*页)\s*\]\]")
# Marker-like tokens that are NOT parseable page markers: single
# brackets, non-numeric page, bare 第N页 line.  Their presence with no
# parseable marker must be loud, never a silent {} (round32 residual:
# page_texts("第1页\n...盖章") == {} read as "no demand anywhere").
_PAGE_MARKER_LIKE = re.compile(
    r"\[\[[^\]]*(?:[pP]\.|[pP]age|第\s*\S{1,6}\s*页)[^\]]*\]\]"
    r"|\[\s*[pP]\.\s*\d+\s*\]|(?m:^\s*第\s*\d+\s*页\s*$)")


def _marker_pages(text):
    return [int(next(g for g in m.groups() if g is not None))
            for m in _PAGE_MARKER.finditer(text)]


def page_marker_diagnostics(text):
    """Explicit marker problems: malformed / duplicate / gap /
    non-monotonic / empty page.  Empty list = clean mapping."""
    issues = []
    pages = _marker_pages(text)
    if not pages:
        like = _PAGE_MARKER_LIKE.findall(text)
        if like:
            issues.append("页码标记格式不可识别: %s（须 [[p.N]]）"
                          % "、".join(like[:5]))
        elif text.strip():
            issues.append("抽取文本无 [[p.N]] 页码标记")
        return issues
    seen = set()
    for p in pages:
        if p in seen:
            issues.append("页码标记重复: p.%d（文本已合并，须人工核）" % p)
        seen.add(p)
    if pages != sorted(pages):
        issues.append("页码标记非单调递增: %s" % pages[:20])
    missing = [p for p in range(min(pages), max(pages) + 1)
               if p not in seen]
    if missing:
        issues.append("页码标记缺页: %s（该页签章需求未映射）"
                      % ",".join("p.%d" % p for p in missing[:20]))
    return issues


def page_texts(text):
    """{page: text}; accepts [[p.N]] / [[P. N]] / [[page N]] /
    [[第N页]] variants, merges duplicate-page text instead of
    overwriting.  Raises ValueError when non-empty text carries no
    parseable marker -- silent {} would read as no seal demand."""
    matches = list(_PAGE_MARKER.finditer(text))
    if not matches:
        if text.strip():
            raise ValueError("无可识别页码标记（须 [[p.N]]）: "
                             + "; ".join(page_marker_diagnostics(text)))
        return {}
    out = {}
    for i, m in enumerate(matches):
        page = int(next(g for g in m.groups() if g is not None))
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        seg = text[m.end():end]
        out[page] = out[page] + "\n" + seg if page in out else seg
    return out


def demand_kind(t):
    """(any_demand, expect_round, expect_square) from page text."""
    expect_round = bool(re.search(r"公章|专用章|投标人[（(]?盖章|单位盖章|投标单位盖章|单位签章", t))
    expect_square = bool(re.search(r"法人章|代表人章|法定代表人[（(]?(?:盖章|签章|签字)|法人代表[（(]?(?:盖章|签章)", t))
    any_d = expect_round or expect_square or bool(
        re.search(r"盖章|签字|签章", t))
    return any_d, expect_round, expect_square


_RAPID_SNIPPET = r"""
import json, sys
from rapidocr_onnxruntime import RapidOCR
e = RapidOCR()
out = {}
for f in sys.argv[1:]:
    try:
        r, _ = e(f)
        out[f] = "".join(x[1] for x in r) if r else ""
    except Exception:
        out[f] = None
print(json.dumps(out, ensure_ascii=False))
"""


def run_ocr(pngs):
    """{png_path: text} or (None, reason). RapidOCR first, tesseract next."""
    py = os.environ.get("BID_OCR_PYTHON", "")
    candidates = ([py] if py else []) + [sys.executable]
    for cand in candidates:
        try:
            r = subprocess.run([cand, "-c", _RAPID_SNIPPET] + pngs,
                               capture_output=True, text=True, timeout=1800)
            if r.returncode == 0 and r.stdout.strip():
                return json.loads(r.stdout.strip().splitlines()[-1]), \
                    "RapidOCR(%s)" % cand
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
    tess = shutil.which("tesseract")
    if tess:
        out = {}
        for png in pngs:
            o = subprocess.run([tess, png, "stdout", "-l", "chi_sim+eng"],
                               capture_output=True, text=True)
            out[png] = o.stdout if o.returncode == 0 else None
        return out, "tesseract"
    return None, "无RapidOCR(未装或BID_OCR_PYTHON未指)且无tesseract"


def pool_vision(pdf, pages_info, td, pool_max):
    """Send flagged seal pages to pool vision model, 2 per call."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pool_call import chat, PoolRateLimit, PoolError
    todo = pages_info[:pool_max]
    print("号池视觉复核 %d 页（页面图片将发往号池）: %s"
          % (len(todo), [p for p, _ in todo]))
    for i in range(0, len(todo), 2):
        batch = todo[i:i + 2]
        content = [{"type": "text", "text":
                    "投标文件页面图共%d张，依次为%s。逐张回答：有几个章、"
                    "分别是什么章（公章/法人章/无章）、颜色（红/黑）、"
                    "位置（落款区/页眉/其他）、与该页签章要求是否相符。"
                    "只输出结论，不要输出代码。"
                    % (len(batch),
                       "；".join("第%d张(p.%d，要求：%s)" % (j + 1, p, d)
                                 for j, (p, d) in enumerate(batch)))}]
        for p, _ in batch:
            subprocess.run(["pdftoppm", "-r", "130", "-f", str(p),
                            "-l", str(p), "-png", pdf,
                            "%s/pv%d" % (td, p)], capture_output=True)
            cand = sorted(Path(td).glob("pv%d*.png" % p))
            if cand:
                b64 = base64.b64encode(cand[0].read_bytes()).decode()
                content.append({"type": "image_url", "image_url": {
                    "url": "data:image/png;base64," + b64}})
        try:
            r = chat([{"role": "user", "content": content}],
                     max_tokens=700, timeout=600, retries=0)
            print("  号池视觉 p.%s (%.0fs): %s"
                  % (",".join(str(p) for p, _ in batch), r.get("sec", 0),
                     r["content"].strip()[:700]))
        except PoolRateLimit as e:
            print("  号池限流立停，视觉复核中止: %s" % e)
            return
        except PoolError as e:
            print("  号池视觉失败: %s" % str(e)[:200])
            return


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf")
    ap.add_argument("txt")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--ocr-max", type=int, default=60,
                    help="OCR页数上限（约5秒/页），超出部分报未核")
    ap.add_argument("--pool-vision", action="store_true",
                    help=" flagged签章页发号池视觉模型复核（显式开关）")
    ap.add_argument("--pool-max", type=int, default=6)
    a = ap.parse_args()
    if a.pool_max < 1 or a.ocr_max < 1:
        ap.error("--pool-max/--ocr-max 须为正整数")
    raw_text = read_input(a.txt)
    flags, ocr_candidates, vision_pages = [], [], []
    try:
        ptxt = page_texts(raw_text)
    except ValueError as e:
        ptxt = {}
        print("页码标记不可识别，签章需求无法映射到页，未核: %s" % e)
        flags.append((0, "页码标记不可识别，签章需求映射失效: %s" % e))
    for issue in page_marker_diagnostics(raw_text):
        if not ptxt:
            continue  # already flagged above
        print("页码标记异常，未核: %s" % issue)
        flags.append((0, "页码标记异常: %s" % issue))
    coverage = image_coverage(a.pdf)
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run(["pdftoppm", "-r", "72", a.pdf, td + "/pg"],
                           capture_output=True)
        if r.returncode != 0:
            print("PDF渲染失败（损坏/加密/不存在）: " + a.pdf, file=sys.stderr)
            return 2
        pages = sorted(Path(td).glob("pg*.ppm"))
        for i, pg in enumerate(pages, 1):
            w, h, raster = read_ppm(pg)
            red, dark = page_blobs(w, h, raster)
            seals = [(seal_kind(b), "红", b) for b in red if seal_kind(b)]
            black = [(seal_kind(b), "黑", b) for b in dark if seal_kind(b)]
            # a red seal's dark outline must not double-count as black
            black = [s for s in black if not any(
                abs(s[2]["cx"] - x[2]["cx"]) < 0.06
                and abs(s[2]["cy"] - x[2]["cy"]) < 0.06 for x in seals)]
            nonseal_red = [b for b in red if not seal_kind(b)
                           and b["cells"] >= 15]
            t = ptxt.get(i, "")
            any_d, exp_r, exp_s = demand_kind(t)
            kinds = {k for k, _, _ in seals}
            desc = ",".join(
                "%s%s章候选%s(%.0fmm)" % (
                    c, "圆/公" if k == "round" else "方/法人",
                    quadrant(b), max(b["bw"], b["bh"]) * CELL_MM)
                for k, c, b in seals + black) or "无章形块"
            marks = []
            if any_d and not seals and not black:
                marks.append("需签章页无章形块，疑似无章/无签")
            if any_d and not seals and black:
                marks.append("仅黑章候选（复印件？），人工确认原件")
            if exp_r and seals and "round" not in kinds:
                marks.append("要求公章但仅见方章，疑似法人章代盖/两章互换")
            if exp_s and seals and "square" not in kinds:
                marks.append("要求法人章但仅见圆章，疑似公章代盖/两章互换")
            all_seals = seals + black
            if all_seals and all(b["cy"] < 0.15 for _, _, b in all_seals) \
                    and any_d:
                marks.append("章仅在页眉区，落款章位置异常候选")
            if len(nonseal_red) >= 4 and not seals:
                marks.append("多处非章形红块%d个，红字/批注候选（不算章）"
                             % len(nonseal_red))
            cov = (coverage or {}).get(i, 0)
            txt_len = len("".join(t.split()))
            risk = cov >= 0.08 and (txt_len < 600 or cov < 0.9)
            if risk or (any_d and cov >= 0.08):
                ocr_candidates.append((txt_len, i))
            print("p.%d 章: %s%s 图覆盖%s 文本%d字%s"
                  % (i, desc, " 需签章" if any_d else "",
                     ("%.0f%%" % (cov * 100)) if coverage is not None else "未核",
                     txt_len, "  <-- " + "；".join(marks) if marks else ""))
            flags += [(i, m) for m in marks]
            if marks and any_d:
                vision_pages.append((i, "；".join(marks)))
        # ---- OCR lane ----
        if a.no_ocr:
            print("OCR已按 --no-ocr 跳过，图片藏字未核（人工看图）")
        elif ocr_candidates:
            ocr_candidates.sort()
            todo = [i for _, i in ocr_candidates[:a.ocr_max]]
            skipped = len(ocr_candidates) - len(todo)
            pngs = []
            for i in todo:
                r = subprocess.run(["pdftoppm", "-r", "150", "-f", str(i),
                                    "-l", str(i), "-png", a.pdf,
                                    "%s/ocr%d" % (td, i)], capture_output=True)
                cand = sorted(Path(td).glob("ocr%d*.png" % i))
                if cand and r.returncode == 0:
                    pngs.append((i, str(cand[0])))
                else:
                    flags.append((i, "OCR渲染失败，图片藏字未核"))
            texts, engine = run_ocr([p for _, p in pngs])
            if texts is None:
                todo = [i for _, i in ocr_candidates]
                print("OCR缺失：%s。图片藏字未自动核查，风险页 %s 须人工看图。"
                      "装法：python3 -m venv venv-ocr && venv-ocr/bin/pip "
                      "install rapidocr-onnxruntime --no-deps onnxruntime "
                      "opencv-python-headless numpy Pillow shapely pyclipper "
                      "PyYAML tqdm six（约384MB），然后 "
                      "BID_OCR_PYTHON=venv-ocr/bin/python 重跑。"
                      % (engine, todo))
                flags += [(i, "OCR缺失，图片藏字未核") for i in todo]
            else:
                print("OCR引擎 %s，核 %d 页%s"
                      % (engine, len(pngs),
                         "，超上限未核 %d 页" % skipped if skipped else ""))
                if skipped:
                    flags.append((0, "OCR超上限 %d 页未核" % skipped))
                for i, png in pngs:
                    ocr = texts.get(png)
                    if ocr is None:
                        flags.append((i, "OCR识别失败，图片藏字未核"))
                        continue
                    new_hits = [k for k in OCR_KEYWORDS
                                if k in ocr and k not in ptxt.get(i, "")]
                    # Segment-level: a new clause containing a keyword
                    # already present elsewhere on the page still counts.
                    page_norm = re.sub(r"\s+", "", ptxt.get(i, ""))
                    new_segs = [seg for seg in re.split(r"[。；;]", ocr)
                                if any(k in seg for k in OCR_KEYWORDS)
                                and re.sub(r"\s+", "", seg)
                                and re.sub(r"\s+", "", seg) not in page_norm]
                    if new_segs and not new_hits:
                        new_hits = ["新增条款:" + new_segs[0].strip()[:40]]
                    seal_tok = [k for k in ("专用章",)
                                if k in ocr and k not in ptxt.get(i, "")]
                    print("  OCR p.%d 字数=%d 新增红线词=%s%s"
                          % (i, len(ocr), new_hits or "无",
                             " 章面词=" + ",".join(seal_tok) if seal_tok
                             else ""))
                    if new_hits:
                        flags.append((i, "图片藏字命中红线词: "
                                      + ",".join(new_hits)))
        if a.pool_vision and vision_pages:
            pool_vision(a.pdf, vision_pages, td, a.pool_max)
    if coverage is None:
        print("pdfimages 缺失/失败：无法清点内嵌图片，图片藏字未核（人工看图）")
        flags.append((0, "pdfimages缺失/失败，图片清点未核"))
    print("flags: %d（章形为尺寸/形状候选判定，真伪与章面身份须人工或"
          "视觉模型确认）" % len(flags))
    return 2 if flags else 0


if __name__ == "__main__":
    sys.exit(main())
