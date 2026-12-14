#!/usr/bin/env python3
"""Extract text from bid/tender documents with location markers.

PDF  -> page markers  [[p.1]] ... (via pdftotext -layout, form-feed split)
DOCX -> paragraph markers [[¶1]] ... (stdlib zip+xml, no dependencies)
DOC/RTF/ODT (legacy .doc is still common for tender files) -> converted
     to PDF with LibreOffice headless first, then page markers as PDF;
     page numbers are the converted pagination, note that in reports
TXT/MD/CSV -> line markers every 50 lines [[L1]] ...

Usage: extract_doc.py FILE [FILE...] [-o OUTDIR]
Writes <name>.txt per input (stdout when a single file and no -o).
Exit code 2 when a file yields no text (likely scanned images -> needs OCR).
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def extract_pdf(path: Path) -> str:
    proc = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pdftotext failed: {proc.stderr.strip()[:200]}")
    pages = proc.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    out = []
    for i, page in enumerate(pages, 1):
        out.append(f"[[p.{i}]]\n{page.strip()}")
    return "\n\n".join(out)


def extract_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    out = []
    n = 0
    for para in root.iter(f"{{{NS['w']}}}p"):
        text = "".join(t.text or "" for t in para.iter(f"{{{NS['w']}}}t"))
        if text.strip():
            n += 1
            out.append(f"[[¶{n}]] {text.strip()}")
    # tables: cell text already appears via paragraphs above; nothing extra
    return "\n".join(out)


def extract_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    out = []
    for i, line in enumerate(lines, 1):
        if (i - 1) % 50 == 0:
            out.append(f"[[L{i}]]")
        out.append(line)
    return "\n".join(out)


def extract_via_libreoffice(path: Path) -> str:
    exe = shutil.which("libreoffice") or shutil.which("soffice")
    if not exe:
        raise RuntimeError("legacy .doc/.rtf/.odt needs LibreOffice "
                           "(libreoffice/soffice not found)")
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [exe, "--headless", "--convert-to", "pdf",
             "--outdir", td, str(path)],
            capture_output=True, text=True, timeout=300)
        pdf = Path(td) / (path.stem + ".pdf")
        if proc.returncode != 0 or not pdf.exists():
            raise RuntimeError(
                f"libreoffice convert failed: {proc.stderr.strip()[:200]}")
        return extract_pdf(pdf)


EXTRACTORS = {
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".doc": extract_via_libreoffice,
    ".rtf": extract_via_libreoffice,
    ".odt": extract_via_libreoffice,
    ".txt": extract_text,
    ".md": extract_text,
    ".csv": extract_text,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--outdir")
    args = ap.parse_args()

    failed = False
    for name in args.files:
        path = Path(name)
        fn = EXTRACTORS.get(path.suffix.lower())
        if fn is None:
            print(f"SKIP {path}: unsupported type {path.suffix}", file=sys.stderr)
            failed = True
            continue
        try:
            text = fn(path)
        except Exception as e:  # noqa: BLE001 - report and continue
            print(f"FAIL {path}: {e}", file=sys.stderr)
            failed = True
            continue
        body = re.sub(r"\[\[[^\]]+\]\]", "", text).strip()
        if body and body.count("\ufffd") / len(body) > 0.05:
            print(f"GARBLED {path}: 乱码率 {body.count(chr(0xfffd))}/{len(body)}"
                  "（编码错误/损坏），拒绝假装抽取成功", file=sys.stderr)
            failed = True
            continue
        if len(body) < 20:
            print(f"EMPTY {path}: no extractable text (scanned? needs OCR)",
                  file=sys.stderr)
            failed = True
            continue
        if args.outdir:
            out = Path(args.outdir) / (path.stem + ".txt")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"OK {path} -> {out} ({len(body)} chars)")
        else:
            print(text)
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
