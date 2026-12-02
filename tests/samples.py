"""Sample documents for the tests: a resume and a job post as text, and real PDF and Word files made in code."""
import io

RESUME = """MARIA L. SANTOS
Quezon City, Metro Manila | maria.santos@example.com | +63 917 123 4567
linkedin.com/in/maria-santos-data

PROFESSIONAL SUMMARY
Data analyst with 3 years of experience turning sales data into dashboards and reports.

WORK EXPERIENCE
Data Analyst, Kape Cloud Inc. | Jan 2023 - Present
• Built weekly sales dashboards in Power BI for the sales and finance teams
• Wrote SQL queries in PostgreSQL to clean and join order data
• Automated a monthly report with Python and pandas, saving 6 hours a month
Junior Analyst, Lakbay Travel | Jun 2021 - Dec 2022
• Kept the bookings spreadsheet in Excel with pivot tables and VLOOKUP
• Presented results to managers every week

EDUCATION
BS Statistics, University of the Philippines Diliman, 2021

SKILLS
SQL, Python, pandas, Excel, Power BI, Tableau, Git
"""

JOB = """Data Analyst
GCash · Taguig (Hybrid)

About the job
We are looking for a data analyst to help our product teams make better decisions.

Responsibilities
- Build dashboards in Tableau for product managers
- Write SQL to answer questions about how people use the app
- Present findings to leaders every week

Requirements
- 2+ years of experience as a data analyst
- Strong SQL and Python
- Experience with Tableau or Power BI
- Good communication skills

Nice to have
- Experience with dbt or Airflow
- Knowledge of A/B testing
"""


def _pdf_text(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages, columns=None):
    """A small but real PDF. pages: a list of pages, each a list of lines (or of (x, y, text)).
    Written by hand (objects + a cross-reference table) so the tests need no PDF library."""
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = len(objects) + 1 + 2 * len(pages)  # the Pages object comes after every page and its content
    kids = []
    for page in pages:
        parts = [b"BT /F1 11 Tf"]
        for i, line in enumerate(page):
            x, y, text = line if isinstance(line, tuple) else (60, 780 - 16 * i, line)
            parts.append(f"1 0 0 1 {x} {y} Tm ({_pdf_text(text)}) Tj".encode("latin-1"))
        parts.append(b"ET")
        if not page:  # a "scan": only a drawn box, no text at all
            parts = [b"0.5 g 50 50 500 700 re f"]
        stream = b"\n".join(parts)
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
                        f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>".encode()))
    add(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode())
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_docx(paragraphs, table=None):
    """A Word file: paragraphs, then a table (a list of rows, each a list of cell texts)."""
    from docx import Document
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                grid.cell(r, c).text = cell
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()
