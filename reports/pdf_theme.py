"""Blue-and-white house style for the PDF documents, plus the vector diagram engine.

WHY DIAGRAMS ARE DRAWN, NOT CONVERTED. The Markdown sources carry mermaid blocks, and
mermaid needs a JavaScript runtime to render. Converting them would mean shipping a
headless browser, and a Markdown-to-PDF pass without one silently drops the diagram or
prints its source code. So the four diagrams are redrawn here as native reportlab
graphics: they are vector, they scale, they print, and they cannot fail to appear.
"""
from __future__ import annotations

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, Paragraph

# ---------------------------------------------------------------- palette
NAVY = colors.HexColor("#1F3864")        # headings, cover, table headers
BLUE = colors.HexColor("#2E5FA3")        # sub-headings, links
MID_BLUE = colors.HexColor("#4A7EBB")    # diagram strokes
PALE_BLUE = colors.HexColor("#DDEBF7")   # diagram fills, table banding
FAINT_BLUE = colors.HexColor("#F2F7FC")  # code-block background
WHITE = colors.white
INK = colors.HexColor("#1A1A1A")         # body text
GREY = colors.HexColor("#5A5A5A")        # captions, notes
LINE_GREY = colors.HexColor("#C8D4E3")

# accents used sparingly, only where a status genuinely needs colour
GREEN = colors.HexColor("#2E7D4F")
AMBER = colors.HexColor("#B8860B")
RED = colors.HexColor("#B03A2E")

PAGE_W, PAGE_H = A4
MARGIN = 18 * mm
CONTENT_W = PAGE_W - 2 * MARGIN


# ---------------------------------------------------------------- styles
def build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    s: dict[str, ParagraphStyle] = {}

    s["body"] = ParagraphStyle(
        "body", parent=base["BodyText"], fontName="Helvetica", fontSize=9.2,
        leading=13.2, textColor=INK, spaceAfter=5, alignment=TA_LEFT)

    s["h1"] = ParagraphStyle(
        "h1", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=17,
        leading=21, textColor=NAVY, spaceBefore=16, spaceAfter=8)
    s["h2"] = ParagraphStyle(
        "h2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=12.5,
        leading=16, textColor=NAVY, spaceBefore=13, spaceAfter=5)
    s["h3"] = ParagraphStyle(
        "h3", parent=base["Heading3"], fontName="Helvetica-Bold", fontSize=10.5,
        leading=14, textColor=BLUE, spaceBefore=10, spaceAfter=4)
    s["h4"] = ParagraphStyle(
        "h4", parent=base["Heading4"], fontName="Helvetica-BoldOblique", fontSize=9.5,
        leading=13, textColor=BLUE, spaceBefore=8, spaceAfter=3)

    s["bullet"] = ParagraphStyle(
        "bullet", parent=s["body"], leftIndent=11, bulletIndent=2, spaceAfter=3)
    s["quote"] = ParagraphStyle(
        "quote", parent=s["body"], leftIndent=10, rightIndent=6, textColor=NAVY,
        fontName="Helvetica-Oblique", borderPadding=(5, 5, 5, 7),
        backColor=FAINT_BLUE, borderColor=MID_BLUE, borderWidth=0,
        spaceBefore=5, spaceAfter=7)
    s["code"] = ParagraphStyle(
        "code", parent=s["body"], fontName="Courier", fontSize=7.6, leading=10,
        textColor=colors.HexColor("#14304F"), backColor=FAINT_BLUE,
        borderColor=LINE_GREY, borderWidth=0.5, borderPadding=(5, 5, 5, 6),
        spaceBefore=4, spaceAfter=7)

    s["cell"] = ParagraphStyle(
        "cell", parent=s["body"], fontSize=7.8, leading=10.4, spaceAfter=0)
    s["cell_head"] = ParagraphStyle(
        "cell_head", parent=s["cell"], fontName="Helvetica-Bold", textColor=WHITE)
    s["cell_code"] = ParagraphStyle(
        "cell_code", parent=s["cell"], fontName="Courier", fontSize=6.9, leading=9.2)

    s["cover_title"] = ParagraphStyle(
        "cover_title", parent=base["Title"], fontName="Helvetica-Bold", fontSize=26,
        leading=31, textColor=WHITE, alignment=TA_CENTER, spaceAfter=6)
    s["cover_sub"] = ParagraphStyle(
        "cover_sub", parent=base["Normal"], fontName="Helvetica", fontSize=12,
        leading=17, textColor=PALE_BLUE, alignment=TA_CENTER)
    s["cover_meta"] = ParagraphStyle(
        "cover_meta", parent=base["Normal"], fontName="Helvetica", fontSize=9,
        leading=14, textColor=WHITE, alignment=TA_CENTER)
    s["caption"] = ParagraphStyle(
        "caption", parent=s["body"], fontSize=8, textColor=GREY,
        fontName="Helvetica-Oblique", alignment=TA_CENTER, spaceBefore=2, spaceAfter=9)
    return s


# ---------------------------------------------------------------- diagram engine
class _Canvas:
    """Thin drawing helper so the diagram functions read like descriptions of a picture."""

    def __init__(self, canvas, x0: float, y0: float) -> None:
        self.c = canvas
        self.x0, self.y0 = x0, y0

    def box(self, x, y, w, h, text, *, fill=PALE_BLUE, stroke=MID_BLUE, bold=False,
            size=7.0, text_colour=NAVY, radius=2.5, dashed=False) -> None:
        c = self.c
        c.saveState()
        c.setFillColor(fill)
        c.setStrokeColor(stroke)
        c.setLineWidth(0.9)
        if dashed:
            c.setDash(2.5, 2)
        c.roundRect(self.x0 + x, self.y0 + y, w, h, radius, fill=1, stroke=1)
        c.restoreState()
        self.text_block(x + w / 2, y + h / 2, text, w - 6, size=size, bold=bold,
                        colour=text_colour)

    def band(self, x, y, w, h, label, *, fill=colors.HexColor("#F7FAFD"),
             stroke=LINE_GREY) -> None:
        """A labelled container behind a group of boxes."""
        c = self.c
        c.saveState()
        c.setFillColor(fill)
        c.setStrokeColor(stroke)
        c.setLineWidth(0.8)
        c.setDash(3, 2)
        c.roundRect(self.x0 + x, self.y0 + y, w, h, 3, fill=1, stroke=1)
        c.restoreState()
        c.saveState()
        c.setFillColor(BLUE)
        c.setFont("Helvetica-Bold", 6.8)
        c.drawString(self.x0 + x + 5, self.y0 + y + h - 8.5, label)
        c.restoreState()

    def text_block(self, cx, cy, text, max_w, *, size=7.0, bold=False,
                   colour=NAVY) -> None:
        """Centre multi-line text, wrapping on '|' and on width."""
        c = self.c
        font = "Helvetica-Bold" if bold else "Helvetica"
        lines: list[str] = []
        for chunk in text.split("|"):
            words = chunk.strip().split()
            cur = ""
            for word in words:
                trial = f"{cur} {word}".strip()
                if c.stringWidth(trial, font, size) <= max_w:
                    cur = trial
                else:
                    if cur:
                        lines.append(cur)
                    cur = word
            if cur:
                lines.append(cur)
        c.saveState()
        c.setFillColor(colour)
        c.setFont(font, size)
        total = len(lines) * (size + 1.6)
        start = cy + total / 2 - size
        for i, line in enumerate(lines):
            c.drawCentredString(self.x0 + cx, self.y0 + start - i * (size + 1.6), line)
        c.restoreState()

    def label(self, x, y, text, *, size=6.4, colour=GREY, bold=False,
              centred=False) -> None:
        c = self.c
        c.saveState()
        c.setFillColor(colour)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        if centred:
            c.drawCentredString(self.x0 + x, self.y0 + y, text)
        else:
            c.drawString(self.x0 + x, self.y0 + y, text)
        c.restoreState()

    def arrow(self, x1, y1, x2, y2, *, colour=MID_BLUE, dashed=False, width=0.9,
              head=3.2) -> None:
        import math

        c = self.c
        c.saveState()
        c.setStrokeColor(colour)
        c.setFillColor(colour)
        c.setLineWidth(width)
        if dashed:
            c.setDash(2.5, 2)
        c.line(self.x0 + x1, self.y0 + y1, self.x0 + x2, self.y0 + y2)
        c.setDash()
        angle = math.atan2(y2 - y1, x2 - x1)
        for sign in (1, -1):
            a = angle + sign * 2.6
            c.line(self.x0 + x2, self.y0 + y2,
                   self.x0 + x2 + head * math.cos(a), self.y0 + y2 + head * math.sin(a))
        c.restoreState()

    def elbow(self, x1, y1, x2, y2, *, colour=MID_BLUE, dashed=False) -> None:
        """Right-angled connector: across, then down/up into the target."""
        mid_y = y1
        self.line(x1, y1, x2, mid_y, colour=colour, dashed=dashed)
        self.arrow(x2, mid_y, x2, y2, colour=colour, dashed=dashed)

    def line(self, x1, y1, x2, y2, *, colour=MID_BLUE, dashed=False, width=0.9) -> None:
        c = self.c
        c.saveState()
        c.setStrokeColor(colour)
        c.setLineWidth(width)
        if dashed:
            c.setDash(2.5, 2)
        c.line(self.x0 + x1, self.y0 + y1, self.x0 + x2, self.y0 + y2)
        c.restoreState()

    def cylinder(self, x, y, w, h, text, *, fill=NAVY, text_colour=WHITE) -> None:
        """A database shape."""
        c = self.c
        c.saveState()
        c.setFillColor(fill)
        c.setStrokeColor(NAVY)
        c.setLineWidth(0.9)
        c.roundRect(self.x0 + x, self.y0 + y, w, h, 6, fill=1, stroke=1)
        c.restoreState()
        self.text_block(x + w / 2, y + h / 2, text, w - 8, size=6.8, bold=True,
                        colour=text_colour)

    def diamond(self, cx, cy, w, h, text) -> None:
        c = self.c
        path = c.beginPath()
        path.moveTo(self.x0 + cx, self.y0 + cy + h / 2)
        path.lineTo(self.x0 + cx + w / 2, self.y0 + cy)
        path.lineTo(self.x0 + cx, self.y0 + cy - h / 2)
        path.lineTo(self.x0 + cx - w / 2, self.y0 + cy)
        path.close()
        c.saveState()
        c.setFillColor(colors.HexColor("#FFF8E1"))
        c.setStrokeColor(AMBER)
        c.setLineWidth(0.9)
        c.drawPath(path, fill=1, stroke=1)
        c.restoreState()
        self.text_block(cx, cy, text, w - 14, size=6.6, bold=True, colour=NAVY)


class Diagram(Flowable):
    """Wraps a draw function so it flows in the document like any other element."""

    def __init__(self, draw, width: float, height: float, caption: str = "") -> None:
        super().__init__()
        self._draw = draw
        self.width = width
        self.height = height
        self._caption = caption

    def wrap(self, available_w, available_h):
        return self.width, self.height

    def draw(self):
        self._draw(_Canvas(self.canv, 0, 0))

    def caption_paragraph(self, styles) -> Paragraph | None:
        if not self._caption:
            return None
        return Paragraph(self._caption, styles["caption"])
