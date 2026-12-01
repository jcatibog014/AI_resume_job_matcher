"""The data model: every table, as a Python class (SQLAlchemy 2.0, typed).

Anyone can sign up, and each account is private: its resumes, jobs and
matches belong to that user alone (every table below hangs off users.id).
Every Try Demo click makes a demo user of its own, deleted after 24 hours
with everything in it (ON DELETE CASCADE does the deleting).

Times are naive UTC. Money is in MICRO-DOLLARS (1 = $0.000001), an int, so
adding up many small Claude calls never collects float rounding errors.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .dates import utcnow
from .db import Base


class User(Base):
    __tablename__ = "users"
    # AUTOINCREMENT: SQLite would otherwise give a deleted demo's id to the next one,
    # and an old cookie could open the new demo (ShiroMoto's lesson).
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)
    # The name the pages greet you with. Empty = the username.
    name: Mapped[str | None] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    # Sign-up shows a recovery code once; only its hash is kept (auth.py). It sets a new password.
    recovery_hash: Mapped[str | None] = mapped_column(String(255))
    # The admin (made with `flask --app swak create-owner`) sees the Admin page and the Quality Lab.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    demo_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    time_zone: Mapped[str] = mapped_column(String(64), default="Asia/Manila", server_default="Asia/Manila")
    # Part of the login cookie. Changing the password adds 1, so every old cookie stops working.
    session_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def display_name(self):
        return self.name or self.username

    @property
    def initial(self):
        return (self.display_name or "?")[:1].upper()

    @property
    def first_name(self):
        return (self.display_name or "").split(" ")[0]


class RateLimit(Base):
    """A counter per key ("login-ip:1.2.3.4") and when its window started (limits.py)."""
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    window_start: Mapped[datetime] = mapped_column(DateTime)


class Setting(Base):
    """One site-wide choice the admin makes on the Admin page ("model", "prompt_version")."""
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Document(Base):
    """A resume or a job description (role), as numbered lines (DocLine rows).

    Resumes and jobs share one table because they are read the same way (parsing.py)
    and a match points at one of each. Jobs also have a company, a place and where they came from.
    """
    __tablename__ = "documents"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))            # resume or job
    title: Mapped[str] = mapped_column(String(160))
    company: Mapped[str | None] = mapped_column(String(120))   # jobs only
    location: Mapped[str | None] = mapped_column(String(120))  # jobs only
    url: Mapped[str | None] = mapped_column(String(500))       # where the job post is
    # How it came in: paste, pdf, docx, txt, link, bookmark, search, api (views say it in words)
    source_kind: Mapped[str] = mapped_column(String(10))
    source_name: Mapped[str | None] = mapped_column(String(200))  # the uploaded file's name, or the job site
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    # What parsing.hide_details hid before saving: {"email": 1, "phone number": 1}
    hidden: Mapped[dict] = mapped_column(JSON, default=dict)
    # The demo's sample documents: their skills were written for the demo, not by Claude.
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    lines: Mapped[list["DocLine"]] = relationship(back_populates="document", order_by="DocLine.n",
                                                  cascade="all, delete-orphan", passive_deletes=True)

    @property
    def is_resume(self):
        return self.role == "resume"


class DocLine(Base):
    """One numbered line of a document. The numbers never change once saved: skills quote them."""
    __tablename__ = "doc_lines"
    __table_args__ = (UniqueConstraint("document_id", "n"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    n: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(30))
    heading: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship(back_populates="lines")
