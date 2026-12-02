"""Resumes and jobs in the database: saving a parsed document, finding one, naming it.

A resume and a job are both a Document (models.py) with numbered DocLine rows.
`load()` is the only way a page finds one: another person's document is a 404,
never a 403, so nobody learns that it exists.
"""
import re

from flask import abort
from sqlalchemy import func, select

from . import parsing
from .dates import utcnow
from .models import Document, DocLine

ROLES = ("resume", "job")
TITLE_MAX = 160
FIELD_MAX = 120
URL_MAX = 500
# How many of each one account may keep (a demo keeps fewer).
LIMITS = {"resume": 20, "job": 300}
DEMO_LIMITS = {"resume": 6, "job": 40}
SOURCE_WORDS = {"paste": "Pasted", "pdf": "PDF file", "docx": "Word file", "txt": "Text file", "link": "Job link",
                "bookmark": "Send to Swak", "search": "Discover Jobs", "api": "Swak API",
                "builder": "Resume Builder"}


def load(s, user, document_id, role=None):
    """The user's document, or a 404."""
    document = s.get(Document, document_id)
    if document is None or document.user_id != user.id or (role and document.role != role):
        abort(404)
    return document


def listing(s, user, role):
    return s.scalars(select(Document).where(Document.user_id == user.id, Document.role == role)
                     .order_by(Document.created_at.desc(), Document.id.desc())).all()


def count(s, user, role):
    return s.scalar(select(func.count()).select_from(Document)
                    .where(Document.user_id == user.id, Document.role == role))


def room_problem(s, user, role):
    """Why this account can't add another one, or None."""
    limit = (DEMO_LIMITS if user.is_demo else LIMITS)[role]
    if count(s, user, role) >= limit:
        what = "resumes" if role == "resume" else "jobs"
        return f"You can keep at most {limit} {what}. Delete one you no longer need first."
    return None


def clean(text, limit):
    return " ".join((text or "").split())[:limit] or None


def guess_title(parsed, role):
    """A job's title is usually its first short line ("Data Analyst"). A resume gets a plain name."""
    if role == "job":
        for line in parsed.lines[:6]:
            words = line.text.split()
            if not line.heading and 1 <= len(words) <= 10 and not line.text.endswith((".", ":")) and "[" not in line.text:
                return line.text[:TITLE_MAX]
        return "Untitled job"
    return f"Resume, {utcnow():%d %b %Y}".replace(" 0", " ")


def save(s, user, role, parsed, title=None, company=None, location=None, url=None, source_kind=None,
         source_name=None, sample=False):
    """Make the Document and its lines. The caller commits."""
    document = Document(user_id=user.id, role=role, title=clean(title, TITLE_MAX) or guess_title(parsed, role),
                        company=clean(company, FIELD_MAX), location=clean(location, FIELD_MAX),
                        url=clean(url, URL_MAX), source_kind=source_kind or parsed.kind,
                        source_name=clean(source_name, 200), line_count=len(parsed.lines),
                        word_count=parsed.word_count, hidden=parsed.hidden, sample=sample)
    s.add(document)
    s.flush()
    s.add_all(DocLine(document_id=document.id, n=line.n, section=line.section, heading=line.heading, text=line.text)
              for line in parsed.lines)
    s.flush()
    return document


def as_lines(document):
    """The saved rows as parsing.Line, for the checks and for the text Claude reads."""
    return [parsing.Line(row.n, row.section, row.text, row.heading) for row in document.lines]


def sections(document):
    """[(section, label, [rows])] in reading order, for the document page."""
    groups = []
    for row in document.lines:
        if not groups or groups[-1][0] != row.section:
            groups.append((row.section, parsing.label(row.section), []))
        groups[-1][2].append(row)
    return groups


def hidden_words(hidden):
    """{"email": 1, "phone number": 2} -> "1 email and 2 phone numbers"."""
    parts = []
    for kind, n in (hidden or {}).items():
        word = kind if n == 1 else ("addresses" if kind == "address" else kind + "s")
        parts.append(f"{n} {word}")
    if len(parts) > 1:
        return ", ".join(parts[:-1]) + " and " + parts[-1]
    return parts[0] if parts else ""


def valid_url(text):
    text = (text or "").strip()
    if not text:
        return None
    if not re.match(r"^https?://[^\s/]+\.[^\s]+$", text, re.I) or len(text) > URL_MAX:
        return False
    return text
