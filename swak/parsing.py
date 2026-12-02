"""Document parsing: a resume or a job post becomes numbered lines that know their section.

This is the first lesson of Swak, so every step is written by hand and kept small:

1. **Read the file** into plain text: a PDF (pypdf), a Word file (python-docx,
   tables included), a .txt file, or pasted text.
2. **Clean it** line by line: ligatures and odd spaces become plain letters,
   page headers and footers that repeat on every page go, bullets become their
   own lines, a word broken at the end of a line is joined again, and a
   sentence that a PDF wrapped onto two lines becomes one line.
3. **Find the sections** ("Experience", "Skills", "Requirements", ...) from a
   list of heading words, so every line knows where it sits.
4. **Hide personal details** (emails, phone numbers, profile links, street
   addresses and the name at the top of a resume) BEFORE anything is saved or
   sent to Claude. The page says what was hidden.

The result is a list of Line(n, section, text). **The numbers never change once
saved**: every skill Claude finds must quote one of these lines, and the
checks (checks.py) look the quote up by its number.
"""
import io
import re
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field

MAX_BYTES = 2 * 1000 * 1000
MAX_CHARS = 100_000
MAX_LINES = 3_000
MIN_WORDS = {"resume": 30, "job": 20}
KINDS = {"pdf": "PDF file", "docx": "Word file", "txt": "Text file", "paste": "Pasted text"}


class ParseProblem(Exception):
    """Why a document can't be read, in plain words for the form."""


@dataclass
class Line:
    n: int
    section: str
    text: str
    heading: bool = False


@dataclass
class Parsed:
    lines: list
    hidden: dict = field(default_factory=dict)  # {"email": 1, "phone": 2, ...}
    kind: str = "paste"

    @property
    def word_count(self):
        return sum(len(line.text.split()) for line in self.lines)

    @property
    def sections(self):
        """The sections in the order they first appear."""
        seen = []
        for line in self.lines:
            if line.section not in seen:
                seen.append(line.section)
        return seen


# ---------- 1. Reading the file ----------

def kind_of(filename):
    """'pdf', 'docx' or 'txt' from a file's name, or None if we can't read that kind."""
    ending = (filename or "").lower().rsplit(".", 1)[-1]
    return {"pdf": "pdf", "docx": "docx", "txt": "txt", "text": "txt", "md": "txt"}.get(ending)


def read_upload(filename, data):
    """The pages of an uploaded file as text: a list with one string per page (one page for Word and .txt)."""
    if not data:
        raise ParseProblem("That file is empty.")
    if len(data) > MAX_BYTES:
        raise ParseProblem("That file is too big. A file can be at most 2 MB.")
    kind = kind_of(filename)
    if kind == "pdf":
        return kind, read_pdf(data)
    if kind == "docx":
        return kind, [read_docx(data)]
    if kind == "txt":
        return kind, [decode_text(data)]
    if (filename or "").lower().endswith(".doc"):
        raise ParseProblem("Old Word files (.doc) can't be read. Save it as .docx or PDF, or paste the text.")
    raise ParseProblem("Swak reads PDF, Word (.docx) and .txt files. You can also paste the text.")


def read_pdf(data):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ParseProblem("That PDF has a password. Save a copy without one, or paste the text.")
        pages = [page.extract_text() or "" for page in reader.pages]
    except ParseProblem:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as error:
        raise ParseProblem("That PDF couldn't be read. It may be damaged; try saving it again, or paste the text.") from error
    if sum(len(page.split()) for page in pages) < 5:
        # A scan is a picture of a page: it has no text to read.
        raise ParseProblem("This PDF is a picture of the page (a scan), so it has no text to read. "
                           "Upload the Word file, or paste the text.")
    return pages


def read_docx(data):
    """Paragraphs and tables in the order they appear. Each table cell becomes its own line,
    because resumes often use a table to put dates beside job titles."""
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        document = Document(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, ValueError, KeyError) as error:
        raise ParseProblem("That Word file couldn't be read. Save it again as .docx, or paste the text.") from error
    out = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.append(Paragraph(child, document).text)
        elif tag == "tbl":
            for row in Table(child, document).rows:
                seen = set()
                for cell in row.cells:
                    # A merged cell appears once per column it covers: keep it once.
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    out.extend(paragraph.text for paragraph in cell.paragraphs)
    return "\n".join(out)


def decode_text(data):
    if b"\x00" in data:
        raise ParseProblem("That file isn't plain text. Upload a PDF or Word file, or paste the text.")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ---------- 2. Cleaning ----------

BULLETS = "•●▪■◦‣∙·○◆◇►▶➢✓✔-–—*"
BULLET_START = re.compile(rf"^\s*[{re.escape(BULLETS)}]\s+")
INLINE_BULLETS = re.compile(r"\s+[•●▪■◦‣∙►▶➢]\s+")
SENTENCE_END = (".", "!", "?", ":", ";")
PAGE_MARK = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.I)


def clean_text(text):
    """Letters people would type: ligatures (ﬁ) split, odd spaces made plain, control characters gone."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("­", "")  # a soft hyphen is invisible
    text = re.sub(r"[​-‍﻿]", "", text)
    text = re.sub(r"[^\S\n]+", " ", text)  # every kind of space -> one plain space
    return "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")


def page_furniture(pages):
    """Lines that repeat at the top or bottom of most pages (a name header, 'Page 2 of 3')."""
    if len(pages) < 2:
        return set()
    edges = Counter()
    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        for line in set(lines[:2] + lines[-2:]):
            edges[re.sub(r"\d+", "#", line.lower())] += 1
    return {line for line, times in edges.items() if times >= max(2, len(pages) // 2 + 1)}


def raw_lines(pages):
    """The cleaned lines of every page, without page furniture, page numbers and blank lines."""
    furniture = page_furniture(pages)
    out = []
    for page in pages:
        for line in clean_text(page).splitlines():
            line = line.strip()
            if not line or PAGE_MARK.match(line) or re.sub(r"\d+", "#", line.lower()) in furniture:
                continue
            out.append(line)
    return out


def split_bullets(lines):
    """One bullet per line. "• Built a report • Cut costs" becomes two lines. Returns (text, is_bullet) pairs."""
    out = []
    for line in lines:
        is_bullet = bool(BULLET_START.match(line))
        if is_bullet:
            line = BULLET_START.sub("", line)
        parts = INLINE_BULLETS.split(line) if is_bullet else [line]
        out.extend((part.strip(), is_bullet) for part in parts if part.strip())
    return out


def join_wrapped(pairs):
    """Put back together what a PDF broke across lines.

    - "Built data pipe-" + "lines in Python" -> "Built data pipelines in Python"
      (a hyphen at the end, and the next line starts with a small letter).
    - "Built dashboards for the" + "sales team." -> one line (the first line has no
      full stop and the next starts with a small letter, and isn't a new bullet).
    """
    out = []
    for text, is_bullet in pairs:
        if out and not is_bullet and text[:1].islower():
            previous = out[-1]
            if re.search(r"[A-Za-z]-$", previous) and not looks_like_heading(previous[:-1]):
                out[-1] = previous[:-1] + text
                continue
            if not previous.endswith(SENTENCE_END) and not looks_like_heading(previous):
                out[-1] = f"{previous} {text}"
                continue
        out.append(text)
    return out


# ---------- 3. Sections ----------

# Heading words, each with the section it starts. A heading is a short line that IS one of these.
RESUME_HEADINGS = {
    "summary": ["summary", "profile", "professional summary", "career summary", "about me", "objective",
                "career objective", "professional profile", "overview"],
    "experience": ["experience", "work experience", "professional experience", "employment", "employment history",
                   "work history", "career history", "relevant experience", "internships", "internship"],
    "education": ["education", "academic background", "educational background", "education and training"],
    "skills": ["skills", "technical skills", "core skills", "key skills", "core competencies", "competencies",
               "tools", "technologies", "tools and technologies", "skills and tools", "areas of expertise",
               "technical proficiencies"],
    "certifications": ["certifications", "certificates", "licenses", "licenses and certifications",
                       "certifications and training", "training", "courses"],
    "projects": ["projects", "personal projects", "selected projects", "academic projects", "portfolio"],
    "awards": ["awards", "honors", "achievements", "awards and honors", "accomplishments"],
    "languages": ["languages", "language"],
    "volunteering": ["volunteer", "volunteering", "volunteer experience", "leadership", "activities",
                     "organizations", "affiliations", "extracurricular activities"],
    "references": ["references", "character references"],
}
JOB_HEADINGS = {
    "about": ["about the job", "about the role", "about us", "about the company", "job description",
              "description", "overview", "the role", "role overview", "who we are", "job summary", "summary"],
    "responsibilities": ["responsibilities", "key responsibilities", "duties", "duties and responsibilities",
                         "what you'll do", "what you will do", "your role", "the job", "job responsibilities",
                         "day to day", "your day to day"],
    "requirements": ["requirements", "qualifications", "minimum qualifications", "basic qualifications",
                     "job requirements", "what you'll need", "what you will need", "what we're looking for",
                     "what we are looking for", "who you are", "must have", "must haves", "skills",
                     "required skills", "requirements and qualifications", "you have"],
    "nice_to_have": ["nice to have", "nice-to-have", "preferred qualifications", "preferred", "bonus points",
                     "pluses", "a plus", "good to have", "bonus", "preferred skills", "it would be great if"],
    "benefits": ["benefits", "perks", "what we offer", "why join us", "perks and benefits", "compensation",
                 "salary", "what you'll get"],
    "how_to_apply": ["how to apply", "application process", "next steps"],
}
SECTION_LABELS = {
    "top": "Top", "summary": "Summary", "experience": "Experience", "education": "Education", "skills": "Skills",
    "certifications": "Certifications", "projects": "Projects", "awards": "Awards", "languages": "Languages",
    "volunteering": "Volunteering", "references": "References", "about": "About the Job",
    "responsibilities": "Responsibilities", "requirements": "Requirements", "nice_to_have": "Nice to Have",
    "benefits": "Benefits", "how_to_apply": "How to Apply",
}
FIRST_SECTION = {"resume": "top", "job": "about"}


def heading_key(text):
    """'WORK EXPERIENCE:' -> 'work experience' (what we look up in the heading lists)."""
    text = re.sub(r"[^\w\s'&-]", "", text.lower().replace("’", "'")).replace("&", "and")
    return " ".join(text.split())


def looks_like_heading(text):
    key = heading_key(text)
    return bool(key) and any(key in names for headings in (RESUME_HEADINGS, JOB_HEADINGS)
                             for names in headings.values())


def section_of_heading(text, role):
    """The section a heading line starts, or None if the line isn't a heading."""
    if len(text) > 60 or len(text.split()) > 6:
        return None
    key = heading_key(text)
    for section, names in (RESUME_HEADINGS if role == "resume" else JOB_HEADINGS).items():
        if key in names:
            return section
    return None


def label(section):
    return SECTION_LABELS.get(section, section.replace("_", " ").title())


# ---------- 4. Hiding personal details ----------

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# Philippine mobiles (0917 123 4567, +63 917 123 4567) and other numbers of 9+ digits with spaces,
# dots, dashes or brackets between them. A year range like 2019-2023 has only 8 digits, so it stays.
PHONE = re.compile(r"(?<![\w])(\+?\d[\d\s().-]{7,}\d)(?![\w])")
PROFILE_LINK = re.compile(r"(https?://)?(www\.)?(linkedin\.com/in|github\.com|gitlab\.com|behance\.net|"
                          r"dribbble\.com|facebook\.com|instagram\.com|x\.com|twitter\.com)/[\w./%-]+", re.I)
ADDRESS = re.compile(r"\b(\d+\s+\w+\s+(street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane)\b|"
                     r"(blk|block|lot|unit|brgy|barangay|purok|sitio|subd|subdivision|village|phase)\.?\s*\d*\b)", re.I)


def hide_details(lines, role):
    """Replace personal details with [email], [phone], [profile link], [address] and [name].
    Returns (new texts, counts). Works on the texts only; their order never changes."""
    counts = Counter()
    out = []
    for i, text in enumerate(lines):
        text, n = EMAIL.subn("[email]", text)
        counts["email"] += n
        text, n = PROFILE_LINK.subn("[profile link]", text)
        counts["profile link"] += n

        def phone(match):
            digits = re.sub(r"\D", "", match.group(1))
            if len(digits) < 9 or len(digits) > 15:
                return match.group(0)
            counts["phone number"] += 1
            return "[phone]"
        text = PHONE.sub(phone, text)
        # Street addresses are only looked for at the top of a resume, where people put them.
        if role == "resume" and i < 8 and ADDRESS.search(text) and len(text.split()) <= 14:
            counts["address"] += 1
            text = "[address]"
        out.append(text)
    if role == "resume":
        for i, text in enumerate(out[:3]):
            if looks_like_name(text):
                out[i] = "[name]"
                counts["name"] += 1
                break
    order = ("name", "email", "phone number", "address", "profile link")
    return out, {kind: counts[kind] for kind in order if counts[kind]}


def looks_like_name(text):
    """'MARIA L. SANTOS' or 'Juan dela Cruz': 2-5 words of letters, most of them capitalized."""
    words = text.replace(",", " ").split()
    if not 2 <= len(words) <= 5 or any(ch.isdigit() for ch in text) or "[" in text:
        return False
    if section_of_heading(text, "resume") or section_of_heading(text, "job"):
        return False
    particles = {"de", "dela", "del", "della", "van", "von", "da", "dos", "di", "la", "y", "bin", "binti"}
    named = [w for w in words if w.lower() not in particles]
    return all(re.fullmatch(r"[A-Z][A-Za-z'.-]*", w) for w in named) and len(named) >= 2


# ---------- Putting it together ----------

def parse_pages(pages, role, kind="paste"):
    """The pages' text -> Parsed (numbered lines with sections, and what was hidden)."""
    if sum(len(page) for page in pages) > MAX_CHARS:
        raise ParseProblem(f"That is too long. A document can be at most {MAX_CHARS:,} characters.")
    texts = join_wrapped(split_bullets(raw_lines(pages)))
    texts, hidden = hide_details(texts, role)
    if len(texts) > MAX_LINES:
        raise ParseProblem(f"That has too many lines. A document can have at most {MAX_LINES:,}.")
    section = FIRST_SECTION[role]
    lines = []
    for text in texts:
        starts = section_of_heading(text, role)
        if starts:
            section = starts
        lines.append(Line(len(lines) + 1, section, text, heading=bool(starts)))
    parsed = Parsed(lines, hidden, kind)
    if parsed.word_count < MIN_WORDS[role]:
        what = "resume" if role == "resume" else "job description"
        raise ParseProblem(f"That is too short to be a {what}. Paste or upload the whole thing "
                           f"(at least {MIN_WORDS[role]} words).")
    return parsed


def parse_text(text, role):
    return parse_pages([text or ""], role, "paste")


def parse_upload(filename, data, role):
    kind, pages = read_upload(filename, data)
    return parse_pages(pages, role, kind)


def numbered(lines):
    """The text Claude reads: one line each, "[12] (Experience) Built dashboards in Power BI".
    The section is in brackets so Claude knows a skill came from "Skills" or "Experience"."""
    return "\n".join(f"[{line.n}] ({label(line.section)}) {line.text}" for line in lines)
