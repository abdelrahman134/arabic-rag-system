"""python-docx helpers for features it does not expose: RTL, footnotes, tracked changes,
VML text boxes, page fields. Dev-only (corpus generator)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document as new_docx
from docx.document import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt
from docx.table import Table
from docx.text.paragraph import Paragraph

from eval.generate_corpus.context import FAMILY_AR, FAMILY_LATIN

_AR = re.compile("[\u0600-\u06FF]")
FIXED_DATE = datetime(2026, 1, 15, 9, 0, 0)
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def has_arabic(text: str) -> bool:
    """True if the text contains Arabic letters."""
    return bool(_AR.search(text))


def new_document(rtl: bool, title: str, author: str = "ESES Document Control") -> Document:
    """New document with Arabic/Latin fonts configured and fixed core properties."""
    doc = new_docx()
    cp = doc.core_properties
    cp.title, cp.author, cp.last_modified_by = title, author, author
    cp.created = cp.modified = FIXED_DATE
    for style_name in ["Normal", "Heading 1", "Heading 2", "Heading 3", "Title"]:
        style = doc.styles[style_name]
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.insert(0, fonts)
        for attr in ("w:ascii", "w:hAnsi"):
            fonts.set(qn(attr), FAMILY_LATIN)
        fonts.set(qn("w:cs"), FAMILY_AR)
        for theme_attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            if fonts.get(qn(theme_attr)) is not None:
                del fonts.attrib[qn(theme_attr)]
        lang = OxmlElement("w:lang")
        lang.set(qn("w:val"), "en-US")
        lang.set(qn("w:bidi"), "ar-SA")
        rpr.append(lang)
        if rtl:
            style.element.get_or_add_pPr().append(OxmlElement("w:bidi"))
    doc.styles["Normal"].font.size = Pt(12)
    _set_cs_size(doc.styles["Normal"].element.get_or_add_rPr(), 12)
    if rtl:
        sect = doc.sections[0]._sectPr
        sect.append(OxmlElement("w:bidi"))
    return doc


def _set_cs_size(rpr: OxmlElement, size_pt: float) -> None:
    sz = OxmlElement("w:szCs")
    sz.set(qn("w:val"), str(int(size_pt * 2)))
    rpr.append(sz)


def _style_run(run: object, text: str, bold: bool, size: float | None) -> None:
    r = run._r  # type: ignore[attr-defined]
    rpr = r.get_or_add_rPr()
    if has_arabic(text):
        rpr.append(OxmlElement("w:rtl"))
    if bold:
        run.bold = True  # type: ignore[attr-defined]
        rpr.append(OxmlElement("w:bCs"))
    if size:
        run.font.size = Pt(size)  # type: ignore[attr-defined]
        _set_cs_size(rpr, size)


def set_rtl(paragraph: Paragraph, rtl: bool) -> None:
    """Set paragraph direction explicitly."""
    ppr = paragraph._p.get_or_add_pPr()
    for el in ppr.findall(qn("w:bidi")):
        ppr.remove(el)
    bidi = OxmlElement("w:bidi")
    if not rtl:
        bidi.set(qn("w:val"), "0")
    ppr.append(bidi)


def para(
    doc: Document,
    text: str,
    *,
    style: str | None = None,
    bold: bool = False,
    size: float | None = None,
    rtl: bool | None = None,
) -> Paragraph:
    """Add a paragraph; direction follows the text unless ``rtl`` is given."""
    p = doc.add_paragraph(style=style)
    set_rtl(p, has_arabic(text) if rtl is None else rtl)
    run = p.add_run(text)
    _style_run(run, text, bold, size)
    return p


def add_run(p: Paragraph, text: str, *, bold: bool = False) -> None:
    """Append a run to an existing paragraph."""
    run = p.add_run(text)
    _style_run(run, text, bold, None)


def heading(doc: Document, text: str, level: int) -> Paragraph:
    """Add a real heading-styled paragraph (``Heading N``)."""
    return para(doc, text, style=f"Heading {level}")


def table(doc: Document, rows: list[list[str]], *, rtl: bool, header: bool = True) -> Table:
    """Add a bordered table; first row bold if ``header``."""
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = doc.styles["Table Grid"]
    if rtl:
        t._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            cell = t.cell(i, j)
            p = cell.paragraphs[0]
            set_rtl(p, rtl)
            run = p.add_run(value)
            _style_run(run, value, header and i == 0, None)
    return t


def page_break(doc: Document) -> None:
    """Insert a hard page break."""
    p = doc.add_paragraph()
    br = OxmlElement("w:br")
    br.set(qn("w:type"), "page")
    p.add_run()._r.append(br)


def header_footer(doc: Document, header_text: str, footer_prefix: str, rtl: bool) -> None:
    """Repeated header text and a footer with a live PAGE field."""
    sec = doc.sections[0]
    hp = sec.header.paragraphs[0]
    set_rtl(hp, rtl)
    _style_run(hp.add_run(header_text), header_text, False, 9)
    fp = sec.footer.paragraphs[0]
    set_rtl(fp, rtl)
    _style_run(fp.add_run(footer_prefix), footer_prefix, False, 9)
    for kind, text in (("begin", None), (None, " PAGE "), ("end", None)):
        r = fp.add_run()._r
        if kind:
            fld = OxmlElement("w:fldChar")
            fld.set(qn("w:fldCharType"), kind)
            r.append(fld)
        else:
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = text
            r.append(instr)


def two_columns(doc: Document) -> None:
    """Make the (single) section two-column."""
    cols = OxmlElement("w:cols")
    cols.set(qn("w:num"), "2")
    cols.set(qn("w:space"), "720")
    doc.sections[0]._sectPr.append(cols)


def tracked_change(
    p: Paragraph, before: str, deleted: str, inserted: str, after: str, author: str
) -> None:
    """Append ``before`` + <del>deleted</del><ins>inserted</ins> + ``after`` to a paragraph."""
    date = FIXED_DATE.isoformat() + "Z"
    add_run(p, before)
    p._p.append(
        parse_xml(
            f'<w:del {nsdecls("w")} w:id="901" w:author="{escape(author)}" w:date="{date}">'
            f'<w:r><w:delText xml:space="preserve">{escape(deleted)}</w:delText></w:r></w:del>'
        )
    )
    p._p.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="902" w:author="{escape(author)}" w:date="{date}">'
            f'<w:r><w:t xml:space="preserve">{escape(inserted)}</w:t></w:r></w:ins>'
        )
    )
    add_run(p, after)


def text_box(doc: Document, lines: list[str], rtl: bool) -> None:
    """Add an inline VML text box (legacy shape; read by Word and LibreOffice)."""
    paras = "".join(
        f"<w:p><w:pPr>{'<w:bidi/>' if rtl else ''}</w:pPr><w:r><w:rPr>"
        f"{'<w:rtl/>' if has_arabic(line) else ''}<w:b/><w:bCs/></w:rPr>"
        f'<w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>'
        for line in lines
    )
    xml = (
        f'<w:r {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office"><w:pict>'
        '<v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" '
        'path="m,l,21600r21600,l21600,xe"><v:stroke joinstyle="miter"/>'
        '<v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>'
        '<v:shape id="NoteBox" type="#_x0000_t202" '
        'style="width:400pt;height:70pt" strokeweight="1.5pt" fillcolor="#fff7d6">'
        f"<v:textbox><w:txbxContent>{paras}</w:txbxContent></v:textbox>"
        "</v:shape></w:pict></w:r>"
    )
    p = doc.add_paragraph()
    p._p.append(parse_xml(xml))


class Footnotes:
    """Collects footnotes and writes a ``word/footnotes.xml`` part on :meth:`attach`."""

    def __init__(self, rtl: bool) -> None:
        """Create an empty collection."""
        self.rtl = rtl
        self.notes: list[str] = []

    def add(self, p: Paragraph, text: str) -> None:
        """Insert a footnote reference at the end of ``p`` with the given note text."""
        self.notes.append(text)
        fid = len(self.notes)
        p._p.append(
            parse_xml(
                f'<w:r {nsdecls("w")}><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
                f'<w:footnoteReference w:id="{fid}"/></w:r>'
            )
        )

    def attach(self, doc: Document) -> None:
        """Create the footnotes part. Call once, before saving."""
        bidi = "<w:bidi/>" if self.rtl else ""
        body = [
            '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p>'
            "</w:footnote>",
            '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r>'
            "<w:continuationSeparator/></w:r></w:p></w:footnote>",
        ]
        for i, note in enumerate(self.notes, start=1):
            rtl = "<w:rtl/>" if has_arabic(note) else ""
            body.append(
                f'<w:footnote w:id="{i}"><w:p><w:pPr>{bidi}</w:pPr>'
                '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r>'
                f'<w:r><w:rPr>{rtl}<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
                f'<w:t xml:space="preserve"> {escape(note)}</w:t></w:r></w:p></w:footnote>'
            )
        blob = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:footnotes xmlns:w="{W_NS}">{"".join(body)}</w:footnotes>'
        ).encode()
        part = Part(
            PackURI("/word/footnotes.xml"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
            blob,
            doc.part.package,
        )
        doc.part.relate_to(part, RT.FOOTNOTES)


def save(doc: Document, path: Path) -> None:
    """Save the document."""
    doc.save(str(path))
