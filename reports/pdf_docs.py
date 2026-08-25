"""Render the Markdown documentation as blue-and-white PDFs.

    python main.py pdfs

Produces Docs/pdf/*.pdf from the Markdown sources - the Markdown stays the editable
master, the PDFs are what gets sent.

Handles the Markdown subset these documents actually use: headings, paragraphs, tables,
fenced code, lists, blockquotes, rules, and inline bold/italic/code/links. A general
Markdown engine would be a heavier dependency than the job needs, and would still not solve
the diagrams.

DIAGRAMS. The sources carry mermaid blocks, which need a JavaScript runtime. Rather than
ship a headless browser - or silently print mermaid source into a PDF - each mermaid block
is replaced, in document order, by a hand-drawn vector diagram from reports/pdf_diagrams.py.
The ASCII fallback that follows each one in the Markdown is then skipped, since the vector
version supersedes it.
"""
from __future__ import annotations

import html
import io
import os
import re
import sys
from typing import Any, Callable, Iterable

from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, NextPageTemplate,
                               PageBreak, PageTemplate, Paragraph, Spacer, Table,
                               TableStyle)

from reports import pdf_diagrams as diagrams
from reports.pdf_theme import (BLUE, CONTENT_W, FAINT_BLUE, GREY, INK, LINE_GREY, MARGIN,
                               MID_BLUE, NAVY, PAGE_H, PAGE_W, PALE_BLUE, WHITE,
                               build_styles)

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DOCS = os.path.join(_ROOT, "Docs")
OUT_DIR = os.path.join(DOCS, "pdf")

# document -> (title, subtitle, diagram factories in order)
DOCUMENTS: dict[str, tuple[str, str, list[Callable[[], Any]]]] = {
    "IMPLEMENTATION.md": (
        "Implementation Documentation",
        "Architecture, pipeline, database schema and design decisions",
        diagrams.IMPLEMENTATION_DIAGRAMS),
    "API.md": (
        "REST API Reference",
        "18 operations across 17 paths, with test commands",
        []),
    "RUNBOOK.md": (
        "Runbook",
        "Setup, daily use and troubleshooting",
        []),
    "CODE_REVIEW_RESPONSE.md": (
        "Code Review Response",
        "Changes made, defects found, and every command to verify them",
        []),
    "COMMANDS.md": (
        "Command Reference",
        "Every CLI command, flag and API endpoint, with copy-paste examples",
        []),
    "TEST_SUMMARY.md": (
        "Test Summary",
        "What the system does, what was tested, and what the result means",
        []),
    "TEST_RESULTS.md": (
        "Test Results",
        "The full record - every check, every field, and how to reproduce it",
        []),
}

PROJECT = "AI Agent for Indicator Identification & Threshold Recommendation"
OWNER = "CIB Security & Technology Risk Management (STRM)"
PRINCIPLE = "AI recommends. Rules calculate. Data proves. Humans approve."


# ---------------------------------------------------------------- inline markup
_INLINE = re.compile(r"(\*\*.+?\*\*|(?<!\*)\*[^*\n]+?\*(?!\*)|`[^`]+?`|\[[^\]]+?\]\([^)]+?\))")


def inline(text: str, _depth: int = 0) -> str:
    """Markdown inline markup -> reportlab mini-HTML, with everything else escaped.

    Bold and italic RECURSE into their contents, because the sources contain bold links
    such as **[IMPLEMENTATION.md](IMPLEMENTATION.md)**. Escaping the inner text instead
    printed the raw link syntax inside bold type. `_depth` bounds the recursion so a
    pathological nesting cannot loop.
    """
    out: list[str] = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            body = inline(inner, _depth + 1) if _depth < 3 else html.escape(inner)
            out.append(f"<b>{body}</b>")
        elif part.startswith("`") and part.endswith("`"):
            out.append(f'<font face="Courier" size="8" color="#14304F">'
                       f'{html.escape(part[1:-1])}</font>')
        elif part.startswith("*") and part.endswith("*"):
            inner = part[1:-1]
            body = inline(inner, _depth + 1) if _depth < 3 else html.escape(inner)
            out.append(f"<i>{body}</i>")
        elif part.startswith("[") and "](" in part:
            label, _, _target = part[1:].partition("](")
            out.append(f'<font color="#2E5FA3"><u>{html.escape(label)}</u></font>')
        else:
            out.append(html.escape(part))
    return "".join(out)



# Characters the built-in Type-1 fonts cannot show. TRANSLATED, not dropped: an earlier
# version deleted anything above U+2000, which turned "Risk<->indicator links" into
# "Riskindicator links" and "Stage 3 -> Stage 2" into "Stage 3 Stage 2" - silently
# changing the meaning of the sentence rather than merely losing a glyph.
_TRANSLATE = {
    "→": "->", "←": "<-", "↔": "<->", "⇒": "=>", "▶": ">",
    "✅": "[done]", "❌": "[no]", "⏳": "[pending]", "🔄": "[in progress]",
    "⚠": "NOTE:", "⚠️": "NOTE:", "•": "-", "★": "*", "✓": "yes", "✗": "no",
    "≈": "~", "∼": "~", "🡒": "->",
    # box drawing, used by the folder trees in the code blocks. Courier has no glyphs for
    # these and rendered them as stray letters, so a tree read as "III settings.py".
    "├": "+", "└": "\\", "│": "|", "─": "-", "┌": "+", "┐": "+", "┘": "+",
    "┬": "+", "┴": "+", "┼": "+", "═": "=", "║": "|", "╪": "+",
}
_KEEP_ABOVE_2000 = set("–—‘’“”…·×÷≥≤°±§¶€£")


def _strip_emoji(text: str) -> str:
    """Make text safe for the built-in fonts without changing what it says."""
    out = []
    for ch in text:
        if ch in _TRANSLATE:
            out.append(_TRANSLATE[ch])
        elif ord(ch) < 0x2000 or ch in _KEEP_ABOVE_2000:
            out.append(ch)
        elif ch in ("️", "‍", "⁠"):
            continue                      # variation selectors and joiners: drop silently
        else:
            out.append("?")               # visible, so a lost glyph is never invisible
    return "".join(out)


# ---------------------------------------------------------------- table helpers
def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_separator(line: str) -> bool:
    return bool(re.fullmatch(r"\|[\s:\-|]+\|", line.strip()))


def _column_widths(rows: list[list[str]], total: float) -> list[float]:
    """Weight columns by their content length, with a floor so nothing collapses."""
    cols = max(len(r) for r in rows)
    weights = []
    for i in range(cols):
        longest = max((len(r[i]) if i < len(r) else 0) for r in rows)
        weights.append(max(longest, 6))
    scale = total / sum(weights)
    widths = [w * scale for w in weights]
    floor = total / (cols * 3.2)
    widths = [max(w, floor) for w in widths]
    over = sum(widths) - total
    if over > 0:                                  # give the excess back to the widest
        widest = widths.index(max(widths))
        widths[widest] -= over
    return widths


def build_table(rows: list[list[str]], styles: dict) -> Table:
    cols = max(len(r) for r in rows)
    body = []
    for i, row in enumerate(rows):
        padded = list(row) + [""] * (cols - len(row))
        style = styles["cell_head"] if i == 0 else styles["cell"]
        cells = []
        for cell in padded:
            text = inline(_strip_emoji(cell))
            # a cell that is entirely code reads better in a mono style
            if cell.startswith("`") and cell.endswith("`") and cell.count("`") == 2:
                cells.append(Paragraph(html.escape(cell.strip("`")), styles["cell_code"]))
            else:
                cells.append(Paragraph(text, style))
        body.append(cells)

    table = Table(body, colWidths=_column_widths(rows, CONTENT_W), repeatRows=1,
                  hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE_GREY),
        ("LINEBELOW", (0, 0), (-1, 0), 0.9, NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, FAINT_BLUE]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def code_block(lines: Iterable[str], styles: dict) -> Paragraph:
    """Preformatted text. Runs through the same character translation as prose, so the
    folder trees and arrows inside code fences are not left as unrenderable glyphs."""
    text = _strip_emoji("\n".join(lines).rstrip())
    safe = html.escape(text).replace(" ", "&nbsp;").replace("\n", "<br/>")
    return Paragraph(safe, styles["code"])


# ---------------------------------------------------------------- the parser
def render(md_path: str, styles: dict,
           diagram_factories: list[Callable[[], Any]]) -> list[Any]:
    lines = io.open(md_path, encoding="utf-8").read().splitlines()
    story: list[Any] = []
    diagram_index = 0
    skip_next_ascii = False
    i = 0
    first_heading_seen = False

    while i < len(lines):
        raw = lines[i]
        line = raw.strip()

        # ---- fenced blocks ------------------------------------------------
        if line.startswith("```"):
            lang = line[3:].strip().lower()
            block: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1

            if lang == "mermaid":
                if diagram_index < len(diagram_factories):
                    diagram = diagram_factories[diagram_index]()
                    story.append(Spacer(1, 4))
                    story.append(diagram)
                    caption = diagram.caption_paragraph(styles)
                    if caption is not None:
                        story.append(caption)
                    diagram_index += 1
                continue

            # Only ONE diagram in the source is followed by an ASCII twin (under a
            # "plain-text pipeline" heading), so the skip must be armed by that heading -
            # not by every mermaid block. A blanket flag swallowed the api/ folder tree
            # several sections later, leaving "API layer structure" empty.
            if not lang and skip_next_ascii:
                skip_next_ascii = False
                continue

            story.append(code_block(block, styles))
            continue

        # ---- tables -------------------------------------------------------
        if line.startswith("|") and i + 1 < len(lines) and _is_separator(lines[i + 1]):
            rows = [_split_row(line)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            story.append(Spacer(1, 2))
            story.append(build_table(rows, styles))
            story.append(Spacer(1, 7))
            continue

        # ---- headings -----------------------------------------------------
        heading = re.match(r"^(#{1,4})\s+(.*)", line)
        if heading:
            level = len(heading.group(1))
            text = _strip_emoji(heading.group(2)).strip()

            # A heading that introduces an ASCII redraw of a diagram we have already
            # drawn as vector: suppress both the heading and the block beneath it.
            if re.search(r"plain[- ]?text|same picture|ascii", text, re.I):
                skip_next_ascii = True
                i += 1
                continue

            if level == 1:
                # the cover carries the document title; skip the first H1 only
                if not first_heading_seen:
                    first_heading_seen = True
                    i += 1
                    continue
                story.append(PageBreak())
            story.append(Paragraph(inline(text), styles[f"h{level}"]))
            if level <= 2:
                story.append(_rule())
            i += 1
            continue

        # ---- horizontal rule ----------------------------------------------
        if line in ("---", "***", "___"):
            story.append(Spacer(1, 4))
            i += 1
            continue

        # ---- blockquote ---------------------------------------------------
        if line.startswith(">"):
            block = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                block.append(lines[i].strip().lstrip(">").strip())
                i += 1
            text = _strip_emoji(" ".join(b for b in block if b))
            story.append(Paragraph(inline(text), styles["quote"]))
            continue

        # ---- lists --------------------------------------------------------
        bullet = re.match(r"^[-*]\s+(.*)", line)
        if bullet:
            items = []
            while i < len(lines):
                m = re.match(r"^[-*]\s+(.*)", lines[i].strip())
                if not m:
                    if lines[i].startswith(("  ", "\t")) and lines[i].strip() and items:
                        items[-1] += " " + lines[i].strip()   # continuation line
                        i += 1
                        continue
                    break
                items.append(m.group(1))
                i += 1
            for item in items:
                story.append(Paragraph(inline(_strip_emoji(item)), styles["bullet"],
                                       bulletText="\u2022"))
            story.append(Spacer(1, 3))
            continue

        numbered = re.match(r"^(\d+)\.\s+(.*)", line)
        if numbered:
            while i < len(lines):
                m = re.match(r"^(\d+)\.\s+(.*)", lines[i].strip())
                if not m:
                    break
                story.append(Paragraph(inline(_strip_emoji(m.group(2))), styles["bullet"],
                                       bulletText=f"{m.group(1)}."))
                i += 1
            story.append(Spacer(1, 3))
            continue

        # ---- blank --------------------------------------------------------
        if not line:
            i += 1
            continue

        # ---- paragraph ----------------------------------------------------
        block = []
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(#{1,4}\s|[-*]\s|\d+\.\s|\||>|```|---$|\*\*\*$)", lines[i].strip()):
            block.append(lines[i].strip())
            i += 1
        story.append(Paragraph(inline(_strip_emoji(" ".join(block))), styles["body"]))

    return story


def _rule() -> Table:
    t = Table([[""]], colWidths=[CONTENT_W], rowHeights=[1.2])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE_BLUE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return t


# ---------------------------------------------------------------- page furniture
class _DocTemplate(BaseDocTemplate):
    def __init__(self, path: str, title: str, subtitle: str) -> None:
        super().__init__(path, pagesize=(PAGE_W, PAGE_H),
                         leftMargin=MARGIN, rightMargin=MARGIN,
                         topMargin=MARGIN + 8 * mm, bottomMargin=MARGIN + 6 * mm,
                         title=f"{title} - {PROJECT}", author=OWNER, subject=subtitle)
        self._doc_title = title
        frame = Frame(MARGIN, MARGIN + 6 * mm, CONTENT_W,
                      PAGE_H - (MARGIN + 8 * mm) - (MARGIN + 6 * mm), id="body")
        cover = Frame(MARGIN, MARGIN, CONTENT_W, PAGE_H - 2 * MARGIN, id="cover")
        self.addPageTemplates([
            PageTemplate(id="cover", frames=[cover], onPage=self._draw_cover),
            PageTemplate(id="body", frames=[frame], onPage=self._draw_furniture),
        ])

    def _draw_cover(self, canvas, doc) -> None:
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        # a lighter band behind the title area
        canvas.setFillColor(colors.HexColor("#2A4A7C"))
        canvas.rect(0, PAGE_H * 0.52, PAGE_W, PAGE_H * 0.20, fill=1, stroke=0)
        canvas.setStrokeColor(colors.HexColor("#6E9BD1"))
        canvas.setLineWidth(1.4)
        canvas.line(MARGIN, PAGE_H * 0.50, PAGE_W - MARGIN, PAGE_H * 0.50)
        canvas.restoreState()

    def _draw_furniture(self, canvas, doc) -> None:
        canvas.saveState()
        # header
        canvas.setFillColor(NAVY)
        canvas.rect(0, PAGE_H - 12 * mm, PAGE_W, 12 * mm, fill=1, stroke=0)
        canvas.setFillColor(WHITE)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawString(MARGIN, PAGE_H - 8 * mm, self._doc_title)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(PALE_BLUE)
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 8 * mm, PROJECT)
        # footer
        canvas.setStrokeColor(PALE_BLUE)
        canvas.setLineWidth(0.7)
        canvas.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GREY)
        canvas.drawString(MARGIN, 9 * mm, PRINCIPLE)
        canvas.setFillColor(NAVY)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"{doc.page - 1}")
        canvas.restoreState()


def cover_story(title: str, subtitle: str, styles: dict) -> list[Any]:
    return [
        Spacer(1, PAGE_H * 0.30),
        Paragraph(_strip_emoji(title), styles["cover_title"]),
        Spacer(1, 6),
        Paragraph(_strip_emoji(subtitle), styles["cover_sub"]),
        Spacer(1, PAGE_H * 0.16),
        Paragraph(PROJECT, styles["cover_meta"]),
        Paragraph(OWNER, styles["cover_meta"]),
        Spacer(1, 14),
        Paragraph(f"<i>{PRINCIPLE}</i>", styles["cover_sub"]),
        NextPageTemplate("body"),
        PageBreak(),
    ]


# ---------------------------------------------------------------- build
def build_one(md_name: str, styles: dict) -> str:
    title, subtitle, factories = DOCUMENTS[md_name]
    md_path = os.path.join(DOCS, md_name)
    if not os.path.exists(md_path):
        raise FileNotFoundError(md_path)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, md_name.replace(".md", ".pdf"))

    story = cover_story(title, subtitle, styles) + render(md_path, styles, factories)

    # the workbook and the PDFs share the same fallback: a file open in a viewer must not
    # lose the build
    base, ext = os.path.splitext(out_path)
    for suffix in ("",) + tuple(f"_v{n}" for n in range(2, 12)):
        target = f"{base}{suffix}{ext}"
        try:
            _DocTemplate(target, title, subtitle).build(list(story))
            return target
        except PermissionError:
            continue
    raise PermissionError(f"Could not write {out_path} - close the open copy.")


def build() -> None:
    styles = build_styles()
    written = []
    for md_name in DOCUMENTS:
        path = build_one(md_name, styles)
        size = os.path.getsize(path) / 1024
        sys.stdout.write(f"  {os.path.basename(path):<26} {size:>7.0f} KB\n")
        written.append(path)
    sys.stdout.write(f"\n{len(written)} PDF(s) in {os.path.relpath(OUT_DIR, _ROOT)}\n")


if __name__ == "__main__":
    build()
