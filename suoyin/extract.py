"""把各种本地文件变成纯文本。

原型阶段的目标：不引入第三方库也能覆盖常见格式；装了就自动用更好的解析器。
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .config import (
    MAX_FILE_BYTES,
    OFFICE_SUFFIXES,
    TEXT_SUFFIXES,
)

# ---------------------------------------------------------------- 数据模型


@dataclass
class ExtractResult:
    text: str
    suffix: str
    kind: str          # 人类可读类型，例如 "Python"
    note: str = ""     # 抽取过程中的提示（跳过原因、降级信息）

    @property
    def ok(self) -> bool:
        return bool(self.text.strip())


class UnsupportedFile(Exception):
    """这个文件不抽取文本（二进制、过大、解析失败）。"""


# ---------------------------------------------------------------- 解码


def decode_bytes(data: bytes) -> str:
    """按 UTF-8 / GB18030 / UTF-16 依次尝试，最后宽松解码。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "utf-16-le"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


def looks_binary(data: bytes) -> bool:
    if not data:
        return False
    sample = data[:8192]
    if b"\x00" in sample:
        return True
    # 不可打印字符比例过高就当作二进制
    printable = sum(1 for b in sample if b >= 32 or b in (9, 10, 13))
    return printable / len(sample) < 0.85


# ---------------------------------------------------------------- HTML


class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(html)
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- Office（zip + xml）


_W_P = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
_W_T = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
_A_T = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"
_A_P = "{http://schemas.openxmlformats.org/drawingml/2006/main}p"


def _xml_of(zf: zipfile.ZipFile, name: str):
    import xml.etree.ElementTree as ET

    with zf.open(name) as fh:
        return ET.fromstring(fh.read())


def _docx_text(zf: zipfile.ZipFile) -> str:
    root = _xml_of(zf, "word/document.xml")
    lines = []
    for para in root.iter(_W_P):
        chunk = "".join(t.text or "" for t in para.iter(_W_T)).strip()
        if chunk:
            lines.append(chunk)
    return "\n".join(lines)


def _pptx_text(zf: zipfile.ZipFile) -> str:
    slides = sorted(
        (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
        key=lambda n: int(re.search(r"(\d+)", n).group(1)),
    )
    out = []
    for idx, name in enumerate(slides, 1):
        root = _xml_of(zf, name)
        lines = []
        for para in root.iter(_A_P):
            chunk = "".join(t.text or "" for t in para.iter(_A_T)).strip()
            if chunk:
                lines.append(chunk)
        if lines:
            out.append(f"[第 {idx} 页]\n" + "\n".join(lines))
    return "\n\n".join(out)


def _xlsx_text(zf: zipfile.ZipFile) -> str:
    """共享字符串 + 各 sheet 里的行内字符串，拼成可检索的文本。"""
    import xml.etree.ElementTree as ET

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    shared: list[str] = []
    if "xl/sharedStrings.xml" in zf.namelist():
        root = _xml_of(zf, "xl/sharedStrings.xml")
        for si in root.iter(f"{ns}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
    rows: list[str] = []
    for name in sorted(n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
        root = _xml_of(zf, name)
        for row in root.iter(f"{ns}row"):
            cells = []
            for cell in row.iter(f"{ns}c"):
                v = cell.find(f"{ns}v")
                if v is None or v.text is None:
                    isn = cell.find(f"{ns}is")
                    if isn is not None:
                        cells.append("".join(t.text or "" for t in isn.iter(f"{ns}t")))
                    continue
                if cell.get("t") == "s":
                    try:
                        cells.append(shared[int(v.text)])
                    except (ValueError, IndexError):
                        pass
                elif cell.get("t") in (None, "n", "str"):
                    cells.append(v.text)
            if cells:
                rows.append(" | ".join(cells))
        rows.append("")
    return "\n".join(rows).strip()


def office_to_text(path: Path, suffix: str) -> str:
    with zipfile.ZipFile(path) as zf:
        if suffix == ".docx":
            return _docx_text(zf)
        if suffix == ".pptx":
            return _pptx_text(zf)
        if suffix == ".xlsx":
            return _xlsx_text(zf)
    return ""


# ---------------------------------------------------------------- PDF（可选）


def pdf_to_text(path: Path) -> tuple[str, str]:
    """返回 (文本, 说明)。没有可用解析库时给出明确提示。"""
    import importlib.util

    if importlib.util.find_spec("pypdf") is not None:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages = [(p.extract_text() or "") for p in reader.pages]
        return "\n\n".join(pages), ""
    if importlib.util.find_spec("fitz") is not None:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        try:
            return "\n\n".join(page.get_text() for page in doc), ""
        finally:
            doc.close()
    if importlib.util.find_spec("pdfminer") is not None:
        from pdfminer.high_level import extract_text  # type: ignore

        return extract_text(str(path)), ""
    return "", "未安装 PDF 解析库（pip install pypdf），已跳过"


# ---------------------------------------------------------------- 入口


def classify(path: Path) -> tuple[str, str]:
    """返回 (suffix, 中文类型标签)。"""
    from .config import KIND_LABELS

    suffix = path.suffix.lower()
    if suffix == "" and path.name.lower() in ("dockerfile", "makefile", "readme", "license"):
        return "." + path.name.lower(), path.name
    label = KIND_LABELS.get(suffix)
    if label:
        return suffix, label
    if suffix in OFFICE_SUFFIXES:
        return suffix, suffix.lstrip(".").upper()
    return suffix, "文件"


def extract(path: Path, max_bytes: int = MAX_FILE_BYTES) -> ExtractResult:
    """抽取一个文件的文本。失败/不支持时抛 UnsupportedFile。"""
    suffix, label = classify(path)

    try:
        size = path.stat().st_size
    except OSError as exc:
        raise UnsupportedFile(f"无法读取：{exc}") from exc
    if size > max_bytes:
        raise UnsupportedFile(f"文件过大（{size / 1024 / 1024:.1f} MB）")
    if size == 0:
        raise UnsupportedFile("空文件")

    note = ""

    # Office 文档
    if suffix in (".docx", ".pptx", ".xlsx"):
        try:
            text = office_to_text(path, suffix)
        except (zipfile.BadZipFile, KeyError, OSError) as exc:
            raise UnsupportedFile(f"Office 解析失败：{exc}") from exc
        return ExtractResult(text, suffix, label, note)

    # PDF
    if suffix == ".pdf":
        text, note = pdf_to_text(path)
        if not text.strip():
            raise UnsupportedFile(note or "PDF 无可提取文本（可能是扫描件）")
        return ExtractResult(text, suffix, label, note)

    data = path.read_bytes()

    # 扩展名不认识时靠内容判断
    known = suffix in TEXT_SUFFIXES or suffix in (".dockerfile", ".makefile")
    if not known and looks_binary(data):
        raise UnsupportedFile("二进制文件")
    if known and looks_binary(data) and suffix not in (".ipynb",):
        raise UnsupportedFile("疑似二进制内容")

    text = decode_bytes(data)

    if suffix in (".html", ".htm", ".xhtml"):
        text = html_to_text(text)
    elif suffix == ".ipynb":
        try:
            nb = json.loads(text)
            parts = []
            for cell in nb.get("cells", []):
                src = cell.get("source", "")
                if isinstance(src, list):
                    src = "".join(src)
                if src.strip():
                    parts.append(src)
            text = "\n\n".join(parts)
        except json.JSONDecodeError:
            note = "Notebook 解析失败，按纯文本处理"
    elif suffix == ".json":
        # 保留原文即可；过长的单行 JSON 做美化方便分块
        if len(text) > 20000:
            try:
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
            except json.JSONDecodeError:
                pass

    if not text.strip():
        raise UnsupportedFile("空内容")
    return ExtractResult(text, suffix, label, note)
