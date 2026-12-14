#!/usr/bin/env python3
"""Extract text from bid/tender documents with location markers.

PDF  -> [[p.N]] page markers (pdftotext -layout). Pages with <20
     non-space chars are UNREAD (blank/scan/missing): listed in a
     [[未读页]] trailer + WARN on stderr; unread ratio >10% exits 2
     (output still written) so mixed scans cannot pass silently
     (v1.8.0: 42/49-page scan bid previously exited 0).
DOCX -> [[¶N]] paragraph markers; tables row-wise "cell | cell";
     headers/footers/comments/footnotes extracted with [[页眉]] etc
     markers; hidden (w:vanish) and white-text runs are EXCLUDED and
     counted in [[不可见文本]] trailer; images/OLE counted in
     [[未读部件]] trailer (v1.8.0, were silently dropped / counted
     as visible evidence).
XLSX -> [[表:名 R行]] row markers, formula cells annotated
     [公式:=.. 缓存值=..], hidden sheet/row annotated (v1.8.0).
ZIP  -> recursive (depth<=2, traversal-safe, GBK filenames), each
     member under [[文件:名]]; member failures listed, exit 2.
DOC/RTF/ODT/XLS -> LibreOffice to PDF, page markers (converted
     pagination, note in reports).
TXT/MD/CSV -> [[L1]] line markers; GB18030 fallback with note.
Extension lies are sniffed by magic bytes and processed as the real
type with a WARN (v1.8.0).

Usage: extract_doc.py FILE [FILE...] [-o OUTDIR]
Exit 2: no text / garbled / unread ratio >10% / member failure.
"""
import argparse
import io
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
UNREAD_RATIO_LIMIT = 0.10


class Result:
    def __init__(self, text, warn=None, hard_fail=False):
        self.text = text
        self.warn = warn or []
        self.hard_fail = hard_fail


def extract_pdf(path: Path) -> Result:
    proc = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"pdftotext failed: {proc.stderr.strip()[:200]}")
    pages = proc.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    out, unread = [], []
    for i, page in enumerate(pages, 1):
        out.append(f"[[p.{i}]]\n{page.strip()}")
        if len(re.sub(r"\s+", "", page)) < 20:
            unread.append(i)
    warn, hard = [], False
    if unread:
        lst = ",".join(f"p.{i}" for i in unread)
        out.append(f"[[未读页]] 共{len(unread)}/{len(pages)}页文本<20字"
                   f"（空白/扫描/缺页，需OCR或看图核）: {lst}")
        warn.append(f"UNREAD {path}: {len(unread)}/{len(pages)} 页未读 "
                    f"({lst})，需OCR/看图，不得假装读过")
        if pages and len(unread) / len(pages) > UNREAD_RATIO_LIMIT:
            hard = True
            warn.append(f"UNREAD-RATIO {path}: 未读占比 "
                        f"{len(unread)/len(pages):.0%}>10%，exit 2")
    return Result("\n\n".join(out), warn, hard)


def _run_visible(run) -> bool:
    rpr = run.find(f"{{{W}}}rPr")
    if rpr is None:
        return True
    if rpr.find(f"{{{W}}}vanish") is not None:
        return False
    color = rpr.find(f"{{{W}}}color")
    if color is not None:
        val = (color.get(f"{{{W}}}val") or "").upper()
        if val in ("FFFFFF", "FFF", "WHITE"):
            return False
    sz = rpr.find(f"{{{W}}}sz")
    if sz is not None and (sz.get(f"{{{W}}}val") or "0") == "0":
        return False
    return True


def _para_text(para, hidden_counter):
    parts = []
    for run in para.iter(f"{{{W}}}r"):
        t = "".join(x.text or "" for x in run.iter(f"{{{W}}}t"))
        if not t:
            continue
        if _run_visible(run):
            parts.append(t)
        else:
            hidden_counter.append(t)
    return "".join(parts).strip()


def _docx_part_text(xml_bytes, hidden):
    root = ET.fromstring(xml_bytes)
    lines = []
    for para in root.iter(f"{{{W}}}p"):
        t = _para_text(para, hidden)
        if t:
            lines.append(t)
    return lines


def extract_docx(path: Path) -> Result:
    hidden, out, n = [], [], 0
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        root = ET.fromstring(z.read("word/document.xml"))
        body = root.find(f"{{{W}}}body")
        children = list(body) if body is not None else []
        for child in children:
            if child.tag == f"{{{W}}}p":
                t = _para_text(child, hidden)
                if t:
                    n += 1
                    out.append(f"[[¶{n}]] {t}")
            elif child.tag == f"{{{W}}}tbl":
                for tr in child.findall(f"{{{W}}}tr"):
                    cells = []
                    for tc in tr.findall(f"{{{W}}}tc"):
                        cell = " ".join(
                            x for x in (_para_text(p, hidden)
                                        for p in tc.iter(f"{{{W}}}p")) if x)
                        cells.append(cell)
                    row = " | ".join(cells).strip(" |")
                    if row:
                        n += 1
                        out.append(f"[[¶{n}]] {row}")
        warn = []
        # non-body parts: headers/footers/comments/footnotes/endnotes
        part_labels = [("word/header", "页眉"), ("word/footer", "页脚"),
                       ("word/comments.xml", "批注"),
                       ("word/footnotes.xml", "脚注"),
                       ("word/endnotes.xml", "尾注")]
        for prefix, label in part_labels:
            for name in sorted(x for x in names if x.startswith(prefix)
                               and x.endswith(".xml")):
                lines = _docx_part_text(z.read(name), hidden)
                for t in lines:
                    n += 1
                    out.append(f"[[¶{n}]] [[{label}]] {t}")
                if lines:
                    warn.append(f"PART {path}: {label} {name} "
                                f"{len(lines)}段已并入（带[[{label}]]标记）")
        images = [x for x in names if x.startswith("word/media/")]
        ole = [x for x in names if x.startswith("word/embeddings/")]
        if images or ole:
            out.append(f"[[未读部件]] 图片{len(images)}张、OLE嵌入对象"
                       f"{len(ole)}个未读（图内文字/红线需看图或OCR）")
            warn.append(f"UNREAD-PARTS {path}: 图片{len(images)}张 "
                        f"OLE{len(ole)}个未读，需看图/OCR")
        if hidden:
            # NOTE: hidden text itself NOT emitted (would re-enter scan
            # as fake evidence); only the count is reported.
            out.append(f"[[不可见文本]] 隐藏/白字{len(hidden)}段"
                       f"共{sum(len(h) for h in hidden)}字已剔除（不计证据）")
            warn.append(f"HIDDEN {path}: 隐藏/白字{len(hidden)}段已剔除"
                        "不计证据（防假响应）")
    return Result("\n".join(out), warn)


# ---- XLSX (stdlib) ----
def _xlsx_sheets(path: Path):
    """Return [(sheet_name, state, [(row_no, hidden, [cell,...]),...])]"""
    S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{{{S}}}si"):
                shared.append("".join(t.text or ""
                                      for t in si.iter(f"{{{S}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rr = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in rr:
                rels[rel.get("Id")] = rel.get("Target")
        sheets = []
        for sh in wb.iter(f"{{{S}}}sheet"):
            name = sh.get("name") or "?"
            state = sh.get("state") or "visible"
            target = rels.get(sh.get(f"{{{R}}}id"), "")
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            rows = []
            if target in names:
                sroot = ET.fromstring(z.read(target))
                for row in sroot.iter(f"{{{S}}}row"):
                    cells = []
                    for c in row.findall(f"{{{S}}}c"):
                        t = c.get("t")
                        f = c.find(f"{{{S}}}f")
                        v = c.find(f"{{{S}}}v")
                        is_el = c.find(f"{{{S}}}is")
                        if t == "s" and v is not None and v.text is not None:
                            val = shared[int(v.text)]
                        elif is_el is not None:
                            val = "".join(x.text or ""
                                          for x in is_el.iter(f"{{{S}}}t"))
                        elif v is not None:
                            val = v.text or ""
                        else:
                            val = ""
                        if f is not None:
                            val = (f"[公式:={f.text or ''} "
                                   f"缓存值={val or '无'}]")
                        cells.append(str(val).strip())
                    if any(cells):
                        rows.append((row.get("r") or "?",
                                     row.get("hidden") in ("1", "true"),
                                     cells))
            sheets.append((name, state, rows))
        return sheets


def extract_xlsx(path: Path) -> Result:
    out, warn = [], []
    for name, state, rows in _xlsx_sheets(path):
        tag = f"[[表:{name}]]" + ("（隐藏表）" if state != "visible" else "")
        if state != "visible":
            warn.append(f"HIDDEN-SHEET {path}: 表「{name}」状态{state}，"
                        "内容已抽取并标注")
        out.append(tag)
        for rno, hidden, cells in rows:
            prefix = f"[[表:{name} R{rno}]]" + ("（隐藏行）" if hidden else "")
            out.append(f"{prefix} " + " | ".join(cells))
    return Result("\n".join(out), warn)


def extract_text(path: Path) -> Result:
    raw = path.read_bytes()
    warn = []
    try:
        text = raw.decode("utf-8")
        if text.count("\ufffd") / max(len(text), 1) > 0.02:
            raise UnicodeDecodeError("utf-8", raw, 0, 1, "garbled")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", errors="replace")
        warn.append(f"ENCODING {path}: 非UTF-8，已按GB18030解码，请核对")
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines, 1):
        if (i - 1) % 50 == 0:
            out.append(f"[[L{i}]]")
        out.append(line)
    return Result("\n".join(out), warn)


def extract_via_libreoffice(path: Path) -> Result:
    exe = shutil.which("libreoffice") or shutil.which("soffice")
    if not exe:
        raise RuntimeError("legacy .doc/.rtf/.odt/.xls needs LibreOffice")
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


def _decode_zip_name(info) -> str:
    name = info.filename
    if not (info.flag_bits & 0x800):  # not UTF-8 flag: likely GBK bytes
        try:
            name = name.encode("cp437").decode("gbk")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name


def extract_zip(path: Path, depth=0) -> Result:
    if depth > 2:
        raise RuntimeError("zip nesting too deep (>2)")
    out, warn, hard = [], [], False
    total = 0
    with zipfile.ZipFile(path) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if not infos:
            raise RuntimeError("empty zip")
        for info in infos:
            name = _decode_zip_name(info)
            total += info.file_size
            if total > 500 * 1024 * 1024:
                warn.append(f"ZIP {path}: 解压总量超500MB，后续成员跳过")
                hard = True
                break
            if name.startswith(("/", "\\")) or ".." in Path(name).parts:
                warn.append(f"ZIP-SKIP {path}: 路径穿越成员已跳过 {name}")
                hard = True
                continue
            data = z.read(info)
            suffix = Path(name).suffix.lower()
            with tempfile.TemporaryDirectory() as td:
                member = Path(td) / ("member" + (suffix or ".bin"))
                member.write_bytes(data)
                try:
                    res = extract_any(member, depth + 1)
                    out.append(f"[[文件:{name}]]\n{res.text}")
                    warn += res.warn
                    hard = hard or res.hard_fail
                except Exception as e:  # noqa: BLE001
                    out.append(f"[[文件:{name}]] [[抽取失败]] {e}")
                    warn.append(f"ZIP-MEMBER-FAIL {path}: {name}: {e}")
                    hard = True
    return Result("\n\n".join(out), warn, hard)


EXTRACTORS = {
    ".pdf": extract_pdf, ".docx": extract_docx, ".xlsx": extract_xlsx,
    ".zip": extract_zip, ".doc": extract_via_libreoffice,
    ".rtf": extract_via_libreoffice, ".odt": extract_via_libreoffice,
    ".xls": extract_via_libreoffice, ".txt": extract_text,
    ".md": extract_text, ".csv": extract_text,
}


def sniff(path: Path):
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF"):
        return ".pdf"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return ".doc"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
            if "word/document.xml" in names:
                return ".docx"
            if "xl/workbook.xml" in names:
                return ".xlsx"
            return ".zip"
        except zipfile.BadZipFile:
            return None
    return None


def extract_any(path: Path, depth=0) -> Result:
    suffix = path.suffix.lower()
    fn = EXTRACTORS.get(suffix)
    real = sniff(path)
    warn = []
    if real and real != suffix and not (suffix == ".zip" and real in
                                        (".docx", ".xlsx")):
        warn.append(f"TYPE {path}: 扩展名{suffix or '(无)'}与实型{real}"
                    "不符，按实型抽取")
        suffix, fn = real, EXTRACTORS[real]
    if suffix in (".docx", ".xlsx") and real == ".zip":
        raise RuntimeError(f"{suffix} 缺关键部件"
                           "（word/document.xml 或 xl/workbook.xml），文件损坏")
    if fn is None:
        raise RuntimeError(f"unsupported type {path.suffix} "
                           f"(sniffed: {real or 'unknown'})")
    if suffix == ".zip":
        res = extract_zip(path, depth)
    else:
        res = fn(path)
    res.warn = warn + res.warn
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--outdir")
    args = ap.parse_args()
    failed = False
    if args.outdir:
        _outs = {}
        for name in args.files:
            _o = (Path(args.outdir) / (Path(name).stem + ".txt")).resolve()
            if _o == Path(name).resolve():
                print(f"FAIL {name}: 输出会覆盖输入原件，拒绝", file=sys.stderr)
                return 2
            if _o in _outs:
                print(f"FAIL {name}: 与 {_outs[_o]} 输出同名 {_o}，"
                      "会互相覆盖，拒绝", file=sys.stderr)
                return 2
            _outs[_o] = name
    for name in args.files:
        path = Path(name)
        if not path.is_file():
            print(f"FAIL {path}: 文件不存在", file=sys.stderr)
            failed = True
            continue
        try:
            res = extract_any(path)
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {path}: {e}", file=sys.stderr)
            failed = True
            continue
        for w in res.warn:
            print(f"WARN {w}", file=sys.stderr)
        body = re.sub(r"\[\[[^\]]+\]\]", "", res.text)
        body = re.sub(r"(共\d+/\d+页文本<20字[^\n]*|图片\d+张、OLE嵌入对象"
                      r"\d+个未读[^\n]*|隐藏/白字\d+段共\d+字已剔除[^\n]*)",
                      "", body).strip()
        if body and body.count("\ufffd") / len(body) > 0.05:
            print(f"GARBLED {path}: 乱码率 {body.count(chr(0xfffd))}"
                  f"/{len(body)}，拒绝假装抽取成功", file=sys.stderr)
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
            out.write_text(res.text, encoding="utf-8")
            print(f"OK {path} -> {out} ({len(body)} chars)")
        else:
            print(res.text)
        if res.hard_fail:
            failed = True
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
