#!/usr/bin/env python3
"""视觉核查 (v1.10.0): seal position blobs + image-hidden-text OCR lane.

Extends seal_hint.py (red-pixel count per page) with what can honestly
be scripted about seal POSITION:
  - red connected components per page (pure-python flood fill on the
    rendered PPM, downsampled grid): blob count, each blob's centroid
    quadrant and relative size.
  - flags: page demands 盖章/签字 but has no red blob (疑似无章);
    red blob only in the top strip (页眉区红章, 落款章位置异常候选);
    many scattered small red blobs (红字/批注冒充章候选).
  What it cannot do: tell 公章 from 法人章, read seal text, verify
  authenticity, or catch two seals swapped between pages whose blobs
  sit in plausible positions. Those stay human/OCR checks -- stated in
  the output, never silently passed.

Image-hidden text (图片藏字: red lines inside scanned images):
  - embedded images per page are listed via pdfimages -list (poppler);
    pages with large images and little extracted text are 藏字风险页.
  - if tesseract is installed (tesseract-ocr + chi_sim), those pages
    are rendered and OCR'd, and keyword hits （废标/否决/资格/★/▲...)
    are reported. If tesseract is absent this is reported explicitly
    as OCR缺失 with the degradation path (install it, or human image
    review of the listed risk pages) -- never as "no hidden text".

Usage:
  visual_check.py BID.pdf EXTRACTED.txt [--red-min 200] [--no-ocr]
Exit 2: flagged pages or OCR-missing with risk pages present.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _guard import read_input

OCR_KEYWORDS = ["废标", "否决", "无效投标", "资格", "★", "▲", "盖章",
                "签字", "保证金", "限价", "截止", "不得", "禁止"]


def read_ppm(path):
    data = Path(path).read_bytes()
    idx, tokens = 0, []
    while len(tokens) < 4:
        while data[idx:idx + 1].isspace():
            idx += 1
        if data[idx:idx + 1] == b"#":
            while data[idx:idx + 1] not in (b"\n", b""):
                idx += 1
            continue
        start = idx
        while not data[idx:idx + 1].isspace():
            idx += 1
        tokens.append(data[start:idx])
    idx += 1
    w, h = int(tokens[1]), int(tokens[2])
    return w, h, data[idx:]


def red_blobs(w, h, raster, cell=4):
    """Connected components of red pixels on a downsampled grid.
    Returns [{cells, cx, cy}] with centroid as page fractions."""
    gw, gh = (w + cell - 1) // cell, (h + cell - 1) // cell
    grid = bytearray(gw * gh)
    for y in range(h):
        row = y * w * 3
        gy = y // cell
        for x in range(w):
            i = row + x * 3
            r, g, b = raster[i], raster[i + 1], raster[i + 2]
            if r > 150 and r > g + 60 and r > b + 60:
                grid[gy * gw + x // cell] = 1
    blobs, seen = [], bytearray(gw * gh)
    for s in range(gw * gh):
        if not grid[s] or seen[s]:
            continue
        stack, cells, sx, sy = [s], 0, 0, 0
        seen[s] = 1
        while stack:
            c = stack.pop()
            cells += 1
            sx += c % gw
            sy += c // gw
            for nb in (c - 1, c + 1, c - gw, c + gw):
                if 0 <= nb < gw * gh and grid[nb] and not seen[nb]:
                    # avoid row wrap for left/right neighbours
                    if abs((nb % gw) - (c % gw)) > 1:
                        continue
                    seen[nb] = 1
                    stack.append(nb)
        blobs.append({"cells": cells,
                      "cx": round((sx / cells) / gw, 2),
                      "cy": round((sy / cells) / gh, 2)})
    blobs.sort(key=lambda b: -b["cells"])
    merged = []
    for b in blobs:  # concentric seal rings share a centroid: count once
        if any(abs(b["cx"] - m["cx"]) < 0.05 and abs(b["cy"] - m["cy"]) < 0.05
               for m in merged):
            continue
        merged.append(b)
    return merged


def quadrant(b):
    vert = "上" if b["cy"] < 0.33 else ("中" if b["cy"] < 0.67 else "下")
    horiz = "左" if b["cx"] < 0.33 else ("中" if b["cx"] < 0.67 else "右")
    return vert + horiz


def embedded_images(pdf):
    """pdfimages -list -> {page: [(w,h), ...]}; {} if tool missing."""
    if not shutil.which("pdfimages"):
        return None
    r = subprocess.run(["pdfimages", "-list", pdf],
                       capture_output=True, text=True)
    pages = {}
    for ln in r.stdout.splitlines()[2:]:
        parts = ln.split()
        if len(parts) >= 5 and parts[0].isdigit():
            try:
                pages.setdefault(int(parts[0]), []).append(
                    (int(parts[3]), int(parts[4])))
            except ValueError:
                pass
    return pages


def page_texts(text):
    pages = {}
    for m in re.finditer(r"\[\[p\.(\d+)\]\](.*?)(?=\[\[p\.\d+\]\]|\Z)",
                         text, re.S):
        pages[int(m.group(1))] = m.group(2)
    return pages


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf")
    ap.add_argument("txt")
    ap.add_argument("--red-min", type=int, default=30,
                    help="最小红块格数（4px网格）才算章候选")
    ap.add_argument("--no-ocr", action="store_true")
    a = ap.parse_args()
    text = read_input(a.txt)
    ptxt = page_texts(text)
    demand = {p for p, t in ptxt.items()
              if any(k in t for k in ("盖章", "签字", "签章", "公章"))}
    images = embedded_images(a.pdf)
    tess = shutil.which("tesseract")
    flags = []
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run(["pdftoppm", "-r", "72", a.pdf, td + "/pg"],
                           capture_output=True)
        if r.returncode != 0:
            print("PDF渲染失败（损坏/加密/不存在）: " + a.pdf, file=sys.stderr)
            return 2
        pages = sorted(Path(td).glob("pg*.ppm"))
        for i, pg in enumerate(pages, 1):
            w, h, raster = read_ppm(pg)
            blobs = [b for b in red_blobs(w, h, raster)
                     if b["cells"] >= a.red_min]
            small = [b for b in red_blobs(w, h, raster)
                     if b["cells"] < a.red_min]
            desc = ",".join("%s(%.2f,%.2f,%d格)"
                            % (quadrant(b), b["cx"], b["cy"], b["cells"])
                            for b in blobs) or "无红块"
            marks = []
            if i in demand and not blobs:
                marks.append("需签章页无红块，疑似无章/无签")
            if blobs and all(b["cy"] < 0.15 for b in blobs) and i in demand:
                marks.append("红块仅在页眉区，落款章位置异常候选")
            if len(small) >= 8 and not blobs:
                marks.append("多处分散小红块%d个，红字/批注候选" % len(small))
            img = (images or {}).get(i, [])
            big_img = [im for im in img if im[0] * im[1] >= 400 * 400]
            txt_len = len("".join(ptxt.get(i, "").split()))
            risk = bool(big_img) and txt_len < 200
            if risk:
                marks.append("大图%d张且文本仅%d字，图片藏字风险页"
                             % (len(big_img), txt_len))
            print("p.%d 红块: %s%s%s" % (i, desc,
                                         " 需签章" if i in demand else "",
                                         "  <-- " + "；".join(marks)
                                         if marks else ""))
            flags += [(i, m) for m in marks]
            if risk and tess and not a.no_ocr:
                png = "%s/ocr%d.png" % (td, i)
                subprocess.run(["pdftoppm", "-r", "200", "-f", str(i),
                                "-l", str(i), "-png", a.pdf,
                                "%s/ocr%d" % (td, i)], capture_output=True)
                cand = sorted(Path(td).glob("ocr%d*.png" % i))
                if cand:
                    o = subprocess.run([tess, str(cand[0]), "stdout",
                                        "-l", "chi_sim+eng"],
                                       capture_output=True, text=True)
                    hits = [k for k in OCR_KEYWORDS if k in o.stdout]
                    print("  OCR p.%d 字数=%d 关键词命中=%s"
                          % (i, len(o.stdout), hits or "无"))
                    if hits:
                        flags.append((i, "OCR命中红线词: " + ",".join(hits)))
    if images is None:
        print("pdfimages 缺失：无法清点内嵌图片，图片藏字未核（降级：人工看图）")
    if not tess:
        print("OCR缺失：本机无 tesseract，图片藏字未自动核查。"
              "降级路径：安装 tesseract-ocr + tesseract-ocr-chi-sim 后重跑，"
              "或对上面标出的藏字风险页逐页人工看图。")
    print("flags: %d（脚本只能提示位置/有无，章的种类与真伪、"
          "两章互换位置须人工/OCR确认）" % len(flags))
    return 2 if flags else 0


if __name__ == "__main__":
    sys.exit(main())
