"""Turn the plain-text tailored resume into ATS-friendly PDF and DOCX files.

Pure Python, no extra packages. Every template is single column with real,
selectable text in standard fonts and standard section headings. No tables,
images, text boxes or columns, which are what usually break ATS parsers.
"""
import io
import re
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape

# ======================================================================= templates
NAVY, TEAL, WINE, GRAY = (0.11, 0.23, 0.42), (0.04, 0.42, 0.42), (0.45, 0.12, 0.2), (0.35, 0.35, 0.35)

TEMPLATES = {
    "classic": dict(
        label="Classic", font="helv", docx_font="Arial",
        name_size=20, name_align="center", name_color=(0, 0, 0), name_spacing=0,
        head_style="rule", head_size=11.5, head_color=(0, 0, 0), head_spacing=0, rule_color=GRAY,
        body=10.5, lead=14, dates_right=False, order=None, margin=50),
    "jake": dict(
        label="Jake's (Software)", font="times", docx_font="Times New Roman",
        name_size=24, name_align="center", name_color=(0, 0, 0), name_spacing=0,
        head_style="smallcaps", head_size=13, head_color=(0, 0, 0), head_spacing=0, rule_color=(0, 0, 0),
        body=10.5, lead=13, dates_right=True, order=None, margin=42),
    "modern": dict(
        label="Modern Blue", font="helv", docx_font="Calibri",
        name_size=24, name_align="left", name_color=NAVY, name_spacing=0,
        head_style="rule", head_size=11.5, head_color=NAVY, head_spacing=0.6, rule_color=NAVY,
        body=10.5, lead=14, dates_right=True, order=None, margin=48),
    "campus": dict(
        label="Campus Fresher", font="helv", docx_font="Arial",
        name_size=20, name_align="center", name_color=(0, 0, 0), name_spacing=0,
        head_style="bar", head_size=11, head_color=(0, 0, 0), head_spacing=0.4, rule_color=GRAY,
        body=10.5, lead=14, dates_right=True, margin=46,
        order=["SUMMARY", "EDUCATION", "SKILLS", "PROJECTS", "EXPERIENCE", "CERTIFICATIONS", "ACHIEVEMENTS"]),
    "executive": dict(
        label="Executive", font="times", docx_font="Georgia",
        name_size=22, name_align="center", name_color=WINE, name_spacing=2.2,
        head_style="center", head_size=12, head_color=WINE, head_spacing=1.6, rule_color=WINE,
        body=11, lead=14.5, dates_right=True, order=None, margin=54),
    "minimal": dict(
        label="Minimal Teal", font="helv", docx_font="Calibri",
        name_size=22, name_align="left", name_color=(0.1, 0.1, 0.1), name_spacing=0,
        head_style="plain", head_size=10, head_color=TEAL, head_spacing=1.8, rule_color=TEAL,
        body=10, lead=14, dates_right=True, order=None, margin=52),
}
DEFAULT_TEMPLATE = "classic"

SECTION_ALIASES = {
    "PROFESSIONAL SUMMARY": "SUMMARY", "OBJECTIVE": "SUMMARY", "CAREER OBJECTIVE": "SUMMARY", "PROFILE": "SUMMARY",
    "TECHNICAL SKILLS": "SKILLS", "WORK EXPERIENCE": "EXPERIENCE", "INTERNSHIPS": "EXPERIENCE",
    "INTERNSHIP": "EXPERIENCE", "ACADEMIC PROJECTS": "PROJECTS", "CERTIFICATES": "CERTIFICATIONS",
}

# ======================================================================= parsing
BULLET_RE = re.compile(r"^\s*(?:[-*•▪●–‣]|\d+[.)])\s+")
CONTACT_HINT = re.compile(r"@|\+?\d[\d\s\-()]{7,}|linkedin|github|\|", re.I)
DATE_HINT = re.compile(r"\b(19|20)\d\d\b|\bpresent\b|\bcurrent\b|\bongoing\b|"
                       r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d", re.I)


def parse_resume(text: str) -> list:
    """Split resume text into blocks: name, contact, heading, bullet, line, gap."""
    lines = [l.rstrip() for l in text.replace("\r\n", "\n").split("\n")]
    blocks, i = [], 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines):
        blocks.append(("name", lines[i].strip()))
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and CONTACT_HINT.search(lines[i]) and not _is_heading(lines[i]):
        blocks.append(("contact", lines[i].strip()))
        i += 1
    for line in lines[i:]:
        s = line.strip()
        if not s:
            if blocks and blocks[-1][0] != "gap":
                blocks.append(("gap", ""))
        elif _is_heading(s):
            blocks.append(("heading", s.rstrip(":").upper()))
        elif BULLET_RE.match(s):
            blocks.append(("bullet", BULLET_RE.sub("", s, count=1)))
        else:
            blocks.append(("line", s))
    return blocks


def _is_heading(s: str) -> bool:
    s = s.strip().rstrip(":")
    letters = [c for c in s if c.isalpha()]
    return (3 <= len(s) <= 40 and bool(letters) and all(c.isupper() for c in letters)
            and not s.endswith(".") and "|" not in s)


def _reorder(blocks: list, order) -> list:
    if not order:
        return blocks
    head, sections, cur = [], [], None
    for b in blocks:
        if b[0] == "heading":
            cur = [b]
            sections.append(cur)
        elif cur is None:
            head.append(b)
        else:
            cur.append(b)

    def rank(item):
        idx, sec = item
        key = SECTION_ALIASES.get(sec[0][1], sec[0][1])
        return (order.index(key), idx) if key in order else (len(order), idx)

    sections = [s for _, s in sorted(enumerate(sections), key=rank)]
    out = list(head)
    for s in sections:
        while s and s[-1][0] == "gap":
            s = s[:-1]
        out.extend(s)
    return out


def _split_label(s: str):
    """'Languages: Python, Java' -> ('Languages:', ' Python, Java')"""
    m = re.match(r"^([A-Za-z][A-Za-z /&+\-]{1,30}:)(\s.*)$", s)
    return (m.group(1), m.group(2)) if m else (None, s)


def _split_entry(s: str, dates_right: bool):
    """'Web Intern | ABC Tech | Jun 2024 - Aug 2024' -> ('Web Intern | ABC Tech', 'Jun 2024 - Aug 2024')"""
    if " | " not in s or not dates_right:
        return s, ""
    parts = [p.strip() for p in s.split(" | ")]
    for k in range(len(parts) - 1, 0, -1):
        if DATE_HINT.search(parts[k]) and len(parts[k]) <= 30:
            return " | ".join(parts[:k] + parts[k + 1:]), parts[k]
    return s, ""


def resume_filename(text: str, ext: str) -> str:
    name = next((v for k, v in parse_resume(text) if k == "name"), "")
    name = re.sub(r"[^A-Za-z0-9 ]", "", name).strip()
    name = "_".join(name.split()[:3]) if name and len(name) <= 40 else ""
    return f"{name}_Resume.{ext}" if name else f"Tailored_Resume.{ext}"


def _template(tid):
    return TEMPLATES.get(tid or DEFAULT_TEMPLATE, TEMPLATES[DEFAULT_TEMPLATE])


# ======================================================================= PDF
# Glyph widths (1/1000 em) for the standard PDF fonts, from Adobe's AFM files.
FONT_WIDTHS = {
    "Helvetica": [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584],
    "Helvetica-Bold": [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584],
    "Times-Roman": [250, 333, 408, 500, 500, 833, 778, 180, 333, 333, 500, 564, 250, 333, 250, 278, 500, 500, 500, 500, 500, 500, 500, 500, 500, 500, 278, 278, 564, 564, 564, 444, 921, 722, 667, 667, 722, 611, 556, 722, 722, 333, 389, 722, 611, 889, 722, 722, 556, 722, 667, 556, 611, 722, 722, 944, 722, 722, 611, 333, 278, 333, 469, 500, 333, 444, 500, 444, 500, 444, 333, 500, 500, 278, 278, 500, 278, 778, 500, 500, 500, 500, 333, 389, 278, 500, 500, 722, 500, 500, 444, 480, 200, 480, 541],
    "Times-Bold": [250, 333, 555, 500, 500, 1000, 833, 278, 333, 333, 500, 570, 250, 333, 250, 278, 500, 500, 500, 500, 500, 500, 500, 500, 500, 500, 333, 333, 570, 570, 570, 500, 930, 722, 667, 722, 722, 667, 611, 778, 778, 389, 500, 778, 667, 944, 722, 778, 611, 778, 722, 556, 667, 722, 722, 1000, 722, 722, 667, 333, 278, 333, 581, 500, 333, 500, 556, 444, 556, 444, 333, 500, 556, 278, 333, 556, 278, 833, 556, 500, 556, 556, 444, 389, 333, 556, 500, 722, 500, 500, 444, 394, 220, 394, 520],
}
FONT_EXTRA = {
    "Helvetica": {145: 222, 146: 222, 147: 333, 148: 333, 149: 350, 150: 556, 151: 1000, 133: 1000, 160: 278, 233: 556, 183: 278},
    "Helvetica-Bold": {145: 278, 146: 278, 147: 500, 148: 500, 149: 350, 150: 556, 151: 1000, 133: 1000, 160: 278, 233: 556, 183: 278},
    "Times-Roman": {145: 333, 146: 333, 147: 444, 148: 444, 149: 350, 150: 500, 151: 1000, 133: 1000, 160: 250, 233: 444, 183: 250},
    "Times-Bold": {145: 333, 146: 333, 147: 500, 148: 500, 149: 350, 150: 500, 151: 1000, 133: 1000, 160: 250, 233: 444, 183: 250},
}

PDF_FONTS = {"helv": ("Helvetica", "Helvetica-Bold"), "times": ("Times-Roman", "Times-Bold")}
PAGE_W, PAGE_H = 595.28, 841.89          # A4


def _enc(s: str) -> bytes:
    return s.encode("cp1252", errors="replace")


def _width(s: str, font: str, size: float, tc: float = 0) -> float:
    table, extra = FONT_WIDTHS[font], FONT_EXTRA[font]
    b = _enc(s)
    total = sum(table[c - 32] if 32 <= c <= 126 else extra.get(c, 500) for c in b)
    return total * size / 1000 + tc * max(0, len(b) - 1)


def _wrap(s: str, font: str, size: float, max_w: float) -> list:
    lines, cur = [], ""
    for w in s.split():
        trial = f"{cur} {w}" if cur else w
        if _width(trial, font, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _pdf_str(s: str) -> str:
    out = []
    for byte in _enc(s):
        c = chr(byte)
        if c in "()\\":
            out.append("\\" + c)
        elif byte < 32 or byte > 126:
            out.append("\\%03o" % byte)
        else:
            out.append(c)
    return "(" + "".join(out) + ")"


def _rgb(c):
    return f"{c[0]:.3f} {c[1]:.3f} {c[2]:.3f}"


class _PdfWriter:
    def __init__(self, t):
        self.t = t
        self.reg, self.bold = PDF_FONTS[t["font"]]
        self.m = t["margin"]
        self.cw = PAGE_W - 2 * self.m
        self.pages, self.ops = [], []
        self.y = PAGE_H - self.m

    def new_page(self):
        if self.ops:
            self.pages.append("\n".join(self.ops))
        self.ops, self.y = [], PAGE_H - self.m

    def need(self, h):
        if self.y - h < self.m:
            self.new_page()

    def text(self, x, s, size, bold=False, color=(0, 0, 0), tc=0):
        fid = "F2" if bold else "F1"
        self.ops.append(f"BT {_rgb(color)} rg /{fid} {size} Tf {tc} Tc {x:.2f} {self.y:.2f} Td {_pdf_str(s)} Tj ET")

    def rule(self, x1, x2, y, color, w=0.6):
        self.ops.append(f"{w} w {_rgb(color)} RG {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")

    def fname(self, bold):
        return self.bold if bold else self.reg

    # ---- blocks
    def name(self, val):
        t = self.t
        self.need(t["name_size"] + 10)
        self.y -= t["name_size"]
        w = _width(val, self.bold, t["name_size"], t["name_spacing"])
        x = (PAGE_W - w) / 2 if t["name_align"] == "center" else self.m
        self.text(x, val, t["name_size"], True, t["name_color"], t["name_spacing"])
        self.y -= 7

    def contact(self, val):
        t, size = self.t, self.t["body"] - 1
        for ln in _wrap(val, self.reg, size, self.cw):
            self.need(13)
            self.y -= size + 2.5
            w = _width(ln, self.reg, size)
            x = (PAGE_W - w) / 2 if t["name_align"] == "center" else self.m
            self.text(x, ln, size, color=(0.2, 0.2, 0.2))
        self.y -= 3

    def heading(self, val):
        t, size, style = self.t, self.t["head_size"], self.t["head_style"]
        self.need(size + 40)
        self.y -= size + 9
        if style == "smallcaps":                        # fake small caps: big first letters
            x = self.m
            for wi, word in enumerate(val.split()):
                if wi:
                    x += _width(" ", self.bold, size)
                self.text(x, word[0], size, True, t["head_color"])
                x += _width(word[0], self.bold, size)
                if word[1:]:
                    self.text(x, word[1:], size * 0.8, True, t["head_color"])
                    x += _width(word[1:], self.bold, size * 0.8)
            self.y -= 4
            self.rule(self.m, PAGE_W - self.m, self.y, t["rule_color"], 0.7)
            self.y -= 3
        elif style == "bar":
            self.ops.append(f"0.9 0.9 0.9 rg {self.m:.2f} {self.y - 4:.2f} {self.cw:.2f} {size + 6:.2f} re f")
            self.text(self.m + 5, val, size, True, t["head_color"], t["head_spacing"])
            self.y -= 9
        elif style == "center":
            w = _width(val, self.bold, size, t["head_spacing"])
            x = (PAGE_W - w) / 2
            mid = self.y + size * 0.33
            self.rule(self.m, x - 10, mid, t["rule_color"], 0.5)
            self.rule(x + w + 10, PAGE_W - self.m, mid, t["rule_color"], 0.5)
            self.text(x, val, size, True, t["head_color"], t["head_spacing"])
            self.y -= 6
        elif style == "plain":
            self.y -= 2
            self.text(self.m, val, size, True, t["head_color"], t["head_spacing"])
            self.y -= 5
        else:                                           # rule
            self.text(self.m, val, size, True, t["head_color"], t["head_spacing"])
            self.y -= 4
            self.rule(self.m, PAGE_W - self.m, self.y, t["rule_color"])
            self.y -= 2

    def bullet(self, val):
        t, size, indent = self.t, self.t["body"], 14
        for n, ln in enumerate(_wrap(val, self.reg, size, self.cw - indent)):
            self.need(t["lead"])
            self.y -= t["lead"]
            if n == 0:
                self.text(self.m + 3, "•", size, color=t["head_color"] if t["head_style"] != "rule" else (0, 0, 0))
            self.text(self.m + indent, ln, size)

    def line(self, val):
        t, size = self.t, self.t["body"]
        label, rest = _split_label(val)
        if label:
            lw = _width(label, self.bold, size) + 3
            first, *more = _wrap(rest.strip(), self.reg, size, self.cw - lw)
            self.need(t["lead"])
            self.y -= t["lead"]
            self.text(self.m, label, size, True)
            self.text(self.m + lw, first, size)
            if more:
                for ln in _wrap(" ".join(more), self.reg, size, self.cw):
                    self.need(t["lead"])
                    self.y -= t["lead"]
                    self.text(self.m, ln, size)
            return
        if " | " in val:                                # entry line: title | org | dates
            left, right = _split_entry(val, t["dates_right"])
            rw = _width(right, self.reg, size) + 12 if right else 0
            self.y -= 3
            for n, ln in enumerate(_wrap(left, self.bold, size, self.cw - rw)):
                self.need(t["lead"])
                self.y -= t["lead"]
                self.text(self.m, ln, size, True)
                if n == 0 and right:
                    self.text(PAGE_W - self.m - _width(right, self.reg, size), right, size, color=(0.25, 0.25, 0.25))
            return
        for ln in _wrap(val, self.reg, size, self.cw):
            self.need(t["lead"])
            self.y -= t["lead"]
            self.text(self.m, ln, size)


def to_pdf(text: str, template: str = DEFAULT_TEMPLATE) -> bytes:
    t = _template(template)
    blocks = _reorder(parse_resume(text), t.get("order"))
    w = _PdfWriter(t)
    for kind, val in blocks:
        if kind == "gap":
            w.y -= 4
        else:
            getattr(w, kind)(val)
    w.new_page()
    pages = w.pages or [""]

    objs = []
    page_ids = [5 + 2 * i for i in range(len(pages))]
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {len(pages)} >>")
    for base in (w.reg, w.bold):
        objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>")
    for i, content in enumerate(pages):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_ids[i] + 1} 0 R >>")
        data = content.encode("latin-1")
        objs.append((f"<< /Length {len(data)} >>\nstream\n", data, b"\nendstream"))
    name = next((v for k, v in blocks if k == "name"), "Resume")
    objs.append(f"<< /Title {_pdf_str(name + ' - Resume')} /Author {_pdf_str(name)} "
                f"/Producer (Job Application Assistant) >>")
    info_id = len(objs)

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode())
        if isinstance(obj, tuple):
            out.write(obj[0].encode("latin-1"))
            out.write(obj[1])
            out.write(obj[2])
        else:
            out.write(obj.encode("latin-1"))
        out.write(b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {info_id} 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


# ======================================================================= DOCX
_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _hex(c):
    return "".join(f"{round(v * 255):02X}" for v in c)


def _run(text, bold=False, size=None, color=None, spacing=0, small_caps=False, tab_before=False):
    props = ("<w:b/>" if bold else "") + ("<w:smallCaps/>" if small_caps else "") \
        + (f'<w:color w:val="{_hex(color)}"/>' if color else "") \
        + (f'<w:spacing w:val="{round(spacing * 20)}"/>' if spacing else "") \
        + (f'<w:sz w:val="{round(size * 2)}"/>' if size else "")
    tab = "<w:tab/>" if tab_before else ""
    return f'<w:r>{"<w:rPr>" + props + "</w:rPr>" if props else ""}{tab}<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r>'


def _para(runs, ppr=""):
    return f"<w:p>{'<w:pPr>' + ppr + '</w:pPr>' if ppr else ''}{''.join(runs)}</w:p>"


def _sp(before=None, after=None):
    return "<w:spacing" + (f' w:before="{before}"' if before is not None else "") \
        + (f' w:after="{after}"' if after is not None else "") + "/>"


def to_docx(text: str, template: str = DEFAULT_TEMPLATE) -> bytes:
    t = _template(template)
    blocks = _reorder(parse_resume(text), t.get("order"))
    margin = round(t["margin"] * 20)
    content_w = 11906 - 2 * margin
    align = '<w:jc w:val="center"/>' if t["name_align"] == "center" else ""
    accent = t["head_color"]
    body = []
    for kind, val in blocks:
        if kind == "name":
            body.append(_para([_run(val, True, t["name_size"], t["name_color"], t["name_spacing"] / 2)],
                              _sp(0, 40) + align))
        elif kind == "contact":
            body.append(_para([_run(val, size=t["body"] - 1, color=(0.2, 0.2, 0.2))], _sp(0, 120) + align))
        elif kind == "heading":
            style = t["head_style"]
            if style == "smallcaps":
                body.append(_para([_run(val.title(), small_caps=True, color=accent)], '<w:pStyle w:val="Heading1"/>'))
            else:
                body.append(_para([_run(val, color=accent, spacing=t["head_spacing"])], '<w:pStyle w:val="Heading1"/>'))
        elif kind == "bullet":
            body.append(_para([_run(val)], '<w:pStyle w:val="ListBullet"/>'
                              '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'))
        elif kind == "line":
            label, rest = _split_label(val)
            if label:
                body.append(_para([_run(label, True), _run(rest)], _sp(after=30)))
            elif " | " in val:
                left, right = _split_entry(val, t["dates_right"])
                runs = [_run(left, True)]
                if right:
                    runs.append(_run(right, color=(0.25, 0.25, 0.25), tab_before=True))
                body.append(_para(runs, f'<w:keepNext/><w:tabs><w:tab w:val="right" w:pos="{content_w}"/></w:tabs>'
                                  + _sp(100, 30)))
            else:
                body.append(_para([_run(val)]))
    body.append(f'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                f'<w:pgMar w:top="{margin}" w:right="{margin}" w:bottom="{margin}" w:left="{margin}" '
                f'w:header="400" w:footer="400" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<w:document {_W}><w:body>{"".join(body)}</w:body></w:document>')

    style = t["head_style"]
    rule_hex = _hex(t["rule_color"])
    head_ppr = {
        "rule": f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="{rule_hex}"/></w:pBdr>',
        "smallcaps": f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="{rule_hex}"/></w:pBdr>',
        "bar": '<w:shd w:val="clear" w:color="auto" w:fill="E6E6E6"/><w:ind w:left="60"/>',
        "center": f'<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="{rule_hex}"/></w:pBdr><w:jc w:val="center"/>',
        "plain": "",
    }[style]
    font = t["docx_font"]
    styles = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {_W}>
  <w:docDefaults>
    <w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>
      <w:sz w:val="{round(t['body'] * 2)}"/><w:szCs w:val="{round(t['body'] * 2)}"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>
    <w:pPrDefault><w:pPr><w:spacing w:after="30" w:line="252" w:lineRule="auto"/></w:pPr></w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/><w:qFormat/>
    <w:pPr><w:keepNext/><w:spacing w:before="220" w:after="80"/>{head_ppr}<w:outlineLvl w:val="0"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="{round(t['head_size'] * 2)}"/><w:szCs w:val="{round(t['head_size'] * 2)}"/></w:rPr></w:style>
  <w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:spacing w:after="20"/><w:ind w:left="360" w:hanging="260"/></w:pPr></w:style>
</w:styles>'''
    numbering = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering {_W}>
  <w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>
    <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>
      <w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="260"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>'''
    name = next((v for k, v in blocks if k == "name"), "Resume")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>{xml_escape(name)} - Resume</dc:title><dc:creator>{xml_escape(name)}</dc:creator>
  <dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>
</cp:coreProperties>'''
    content_types = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>'''
    rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>'''
    doc_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
</Relationships>'''
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/numbering.xml", numbering)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()
