"""CSV and PDF rendering of a report result."""
import csv
import io
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

MAX_PDF_ROWS = 2000
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def safe_cell(value) -> str:
    """Spreadsheet formula-injection guard: text that starts like a formula is quoted. Real numbers stay numbers."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r") and not NUMBER.match(text):
        return "'" + text
    return text


def to_csv(report: dict) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    columns = report["columns"]
    writer.writerow([c["label"] for c in columns])
    for row in report["rows"]:
        writer.writerow([safe_cell(row.get(c["key"])) for c in columns])
    if report["totals"]:
        writer.writerow(["Total" if i == 0 else safe_cell(report["totals"].get(c["key"], "")) for i, c in enumerate(columns)])
    return out.getvalue().encode("utf-8-sig")  # BOM so spreadsheet apps detect UTF-8


def to_pdf(report: dict, *, title: str, company: str, subtitle: str) -> bytes:
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    head = small.clone("head", fontName="Helvetica-Bold")
    columns = report["columns"]
    rows = report["rows"][:MAX_PDF_ROWS]

    def p(text, style=small):
        return Paragraph(escape(str(text)), style)

    data = [[p(c["label"], head) for c in columns]]
    data += [[p(r.get(c["key"], "")) for c in columns] for r in rows]
    if report["totals"]:
        data.append([p("Total" if i == 0 else report["totals"].get(c["key"], ""), head) for i, c in enumerate(columns)])
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), title=title, leftMargin=12 * mm, rightMargin=12 * mm)
    width = landscape(A4)[0] - 24 * mm
    table = Table(data, colWidths=[width / len(columns)] * len(columns), repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9"))]))
    story = [p(company, styles["Title"]), p(title, styles["Heading2"]), p(subtitle), Spacer(1, 4 * mm), table]
    if report["note"]:
        story += [Spacer(1, 3 * mm), p(report["note"])]
    if len(report["rows"]) > MAX_PDF_ROWS:
        story.append(p(f"Only the first {MAX_PDF_ROWS} rows are shown. Use the CSV export for everything."))
    doc.build(story)
    return buffer.getvalue()
