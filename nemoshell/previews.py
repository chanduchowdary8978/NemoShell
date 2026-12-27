"""Local, lightweight file previews for the result matrix.

Nothing here talks to the AI: previews are rendered from the file itself, on a worker thread, only
for the cards that are actually on screen. Only the first few kilobytes of a file are read.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QImageReader, QPainter, QPainterPath

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff", ".svg"}
PDF_EXT = {".pdf"}
DOCX_EXT = {".docx"}
CODE_LANGS = {
    ".py": "py", ".pyw": "py", ".js": "js", ".ts": "js", ".jsx": "js", ".tsx": "js", ".java": "c", ".c": "c",
    ".h": "c", ".cpp": "c", ".hpp": "c", ".cs": "c", ".go": "c", ".rs": "c", ".kt": "c", ".swift": "c", ".php": "c",
    ".ps1": "ps", ".psm1": "ps", ".bat": "ps", ".cmd": "ps", ".sh": "ps", ".json": "json", ".toml": "py", ".yaml": "py",
    ".yml": "py", ".ini": "py", ".css": "c", ".html": "c", ".xml": "c", ".sql": "sql",
}
TEXT_EXT = {".txt", ".md", ".log", ".csv", ".rst", ".cfg", ".conf", ".tsv"}

_KEYWORDS = {
    "py": "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield self",
    "js": "async await break case catch class const continue default delete do else export extends false finally for from function if import in instanceof let new null of return static super switch this throw true try typeof undefined var void while yield interface type enum",
    "c": "auto bool break case catch char class const continue default delete do double else enum extern false final float for func goto if import include int interface long namespace new null nullptr override package private protected public return short signed sizeof static struct switch template this throw true try typedef union unsigned using var virtual void volatile while fn let mut impl pub use mod match",
    "ps": "begin break catch class continue data do dynamicparam else elseif end exit filter finally for foreach from function if in param process return switch throw trap try until using var while echo set",
    "json": "true false null",
    "sql": "select from where insert into update delete create table join on group by order limit and or not null as values set",
}
_COMMENT = {"py": r"#.*", "ps": r"#.*", "js": r"//.*", "c": r"//.*", "json": r"(?!x)x", "sql": r"--.*"}
DARK_CODE = {"bg": "#16181e", "plain": "#d4d7de", "kw": "#c586c0", "str": "#ce9178", "com": "#6a9955", "num": "#b5cea8"}
LIGHT_CODE = {"bg": "#fbfbfd", "plain": "#2a2d36", "kw": "#8a2b9c", "str": "#a3472a", "com": "#3f7d3a", "num": "#2c7a52"}


def preview_kind(path: str, is_dir: bool = False) -> str:
    if is_dir:
        return "folder"
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in PDF_EXT:
        return "pdf"
    if ext in DOCX_EXT:
        return "docx"
    if ext in CODE_LANGS:
        return "code"
    if ext in TEXT_EXT:
        return "text"
    return "none"


def read_snippet(path: str, max_lines: int = 14, max_bytes: int = 4096) -> str | None:
    """First lines of a text file, or None for binary/unreadable files. Reads at most `max_bytes`."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes)
    except OSError:
        return None
    if b"\x00" in raw:
        return None
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    lines = [ln.rstrip("\r") for ln in text.split("\n")][:max_lines]
    return "\n".join(lines)


def docx_snippet(path: str, max_chars: int = 700) -> str | None:
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 20_000_000:
                return None
            with z.open(info) as fh:
                xml = fh.read(600_000).decode("utf-8", errors="replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    xml = re.sub(r"</w:p>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    text = re.sub(r"&amp;", "&", re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", text)))
    text = re.sub(r"\n{2,}", "\n", text).strip()
    return text[:max_chars] or None


def tokenize(line: str, lang: str) -> list[tuple[str, str]]:
    """Tiny regex highlighter: comments, strings, numbers, keywords. Good enough for a thumbnail."""
    keywords = set(_KEYWORDS.get(lang, "").split())
    pattern = re.compile(r"(?P<com>%s)|(?P<str>\"(?:\\.|[^\"\\])*\"?|'(?:\\.|[^'\\])*'?)|(?P<num>\b\d[\d_.]*\b)|(?P<word>[A-Za-z_][A-Za-z_0-9]*)|(?P<other>.)"
                         % _COMMENT.get(lang, r"#.*"))
    out: list[tuple[str, str]] = []
    for m in pattern.finditer(line):
        kind = m.lastgroup
        text = m.group(0)
        if kind == "word":
            kind = "kw" if (text in keywords or text.lower() in keywords and lang in {"ps", "sql"}) else "plain"
        elif kind == "other":
            kind = "plain"
        out.append((text, kind))
    return out


def _mono() -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setPixelSize(9)
    return font


def _code_image(text: str, lang: str, size: QSize, dark: bool) -> QImage:
    colors = DARK_CODE if dark else LIGHT_CODE
    img = QImage(size, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(colors["bg"]))
    p = QPainter(img)
    p.setFont(_mono())
    metrics = p.fontMetrics()
    step, y = metrics.height(), metrics.ascent() + 4
    for line in text.split("\n"):
        if y > size.height():
            break
        x = 6
        for chunk, kind in tokenize(line.replace("\t", "    ")[:90], lang):
            p.setPen(QColor(colors.get(kind, colors["plain"])))
            p.drawText(x, y, chunk)
            x += metrics.horizontalAdvance(chunk)
            if x > size.width():
                break
        y += step
    p.end()
    return img


def _text_image(text: str, size: QSize, dark: bool, plain: bool = False) -> QImage:
    colors = DARK_CODE if dark else LIGHT_CODE
    img = QImage(size, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(colors["bg"]))
    p = QPainter(img)
    font = QFont() if plain else _mono()
    font.setPixelSize(9 if not plain else 10)
    p.setFont(font)
    p.setPen(QColor(colors["plain"]))
    p.drawText(QRectF(6, 4, size.width() - 12, size.height() - 8), Qt.TextWordWrap | Qt.AlignTop | Qt.AlignLeft, text)
    p.end()
    return img


def icon_image(ext: str, is_dir: bool, size: QSize, label: str = "") -> QImage:
    """A flat file-type icon drawn locally: folder shape, or a page with the extension on it."""
    img = QImage(size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    h = (sum(ord(c) for c in (ext or label or "x")) * 37) % 360
    color = QColor.fromHsl(h, 120, 130)
    w, ht = size.width(), size.height()
    side = min(ht - 8, w * 0.5)
    cx, top = w / 2, (ht - side) / 2
    if is_dir:
        body = QPainterPath()
        body.addRoundedRect(QRectF(cx - side * 0.6, top + side * 0.2, side * 1.2, side * 0.78), 6, 6)
        tab = QPainterPath()
        tab.addRoundedRect(QRectF(cx - side * 0.6, top + side * 0.05, side * 0.5, side * 0.3), 4, 4)
        p.fillPath(tab, color.darker(120))
        p.fillPath(body, color)
    else:
        page = QPainterPath()
        page.addRoundedRect(QRectF(cx - side * 0.42, top, side * 0.84, side), 6, 6)
        p.fillPath(page, color)
        p.setPen(QColor("#ffffff"))
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(9, int(side * 0.22)))
        p.setFont(font)
        tag = (ext.lstrip(".") or label or "file").upper()[:5]
        p.drawText(QRectF(cx - side * 0.42, top + side * 0.35, side * 0.84, side * 0.4), Qt.AlignCenter, tag)
    p.end()
    return img


def render_preview(path: str, kind: str, size: QSize, dark: bool = True) -> QImage | None:
    """Return a preview image or None (caller falls back to the icon). Safe to call from a worker thread."""
    try:
        if kind == "image":
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            native = reader.size()
            if native.isValid() and native.width() and native.height():
                reader.setScaledSize(native.scaled(size, Qt.KeepAspectRatio))  # decode small, not full size
            img = reader.read()
            if img.isNull():
                return None
            canvas = QImage(size, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(QColor(DARK_CODE["bg"] if dark else LIGHT_CODE["bg"]))
            p = QPainter(canvas)
            p.drawImage((size.width() - img.width()) // 2, (size.height() - img.height()) // 2, img)
            p.end()
            return canvas
        if kind == "pdf":
            from PySide6.QtPdf import QPdfDocument
            doc = QPdfDocument()
            if doc.load(path) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
                return None
            page = doc.pagePointSize(0)
            scale = min(size.width() / max(page.width(), 1), size.height() / max(page.height(), 1))
            target = QSize(max(1, int(page.width() * scale)), max(1, int(page.height() * scale)))
            img = doc.render(0, target)
            canvas = QImage(size, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(QColor("#ffffff"))
            p = QPainter(canvas)
            p.drawImage((size.width() - img.width()) // 2, 0, img)
            p.end()
            return canvas
        if kind == "code":
            text = read_snippet(path)
            return _code_image(text, CODE_LANGS.get(Path(path).suffix.lower(), "py"), size, dark) if text is not None else None
        if kind == "text":
            text = read_snippet(path, 18, 2048)
            return _text_image(text, size, dark, plain=Path(path).suffix.lower() in {".md", ".txt", ".rst"}) if text is not None else None
        if kind == "docx":
            text = docx_snippet(path)
            return _text_image(text, size, dark=False, plain=True) if text else None
    except Exception:  # noqa: BLE001 - a bad file must never break the grid
        return None
    return None
