"""The data model: every table, as a Python class (SQLAlchemy 2.0, typed).

Anyone can sign up, and each account is private: its resumes, jobs and
matches belong to that user alone (every table below hangs off users.id).
Every Try Demo click makes a demo user of its own, deleted after 24 hours
with everything in it (ON DELETE CASCADE does the deleting).

Times are naive UTC. Money is in MICRO-DOLLARS (1 = $0.000001), an int, so
adding up many small Claude calls never collects float rounding errors.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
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
    # Reading the skills (extract.py): new -> queued -> running -> ready | needs_review | failed
    read_status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    # What Claude read besides the skills. A resume: {"headline", "roles", "education"};
    # a job: {"title", "company", "location", "seniority", "min_years"}.
    profile: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # A resume's months of work, worked out by CODE from its roles' dates (overlaps counted once).
    experience_months: Mapped[int | None] = mapped_column(Integer)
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


class Run(Base):
    """One piece of Claude work: reading a document ("read") or judging a match ("judge"),
    with every call it took, what they cost, and how it ended (runs.py)."""
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))       # read, judge, advice, build
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    draft_id: Mapped[int | None] = mapped_column(ForeignKey("drafts.id", ondelete="CASCADE"), index=True)
    # queued -> running -> done | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    model: Mapped[str] = mapped_column(String(40))                 # the model asked for
    served_model: Mapped[str | None] = mapped_column(String(40))   # the one that answered (a fallback may step in)
    prompt_version: Mapped[str] = mapped_column(String(20))
    effort: Mapped[str] = mapped_column(String(10), default="medium", server_default="medium")
    practice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # The demo's sample runs: answers written for the demo, not by Claude. Free.
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    estimate_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stop_reason: Mapped[str | None] = mapped_column(String(30))
    error_code: Mapped[str | None] = mapped_column(String(30))
    error: Mapped[str | None] = mapped_column(Text)
    raw_output: Mapped[str | None] = mapped_column(Text)           # the last answer, as Claude wrote it
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    issues: Mapped[list["RunIssue"]] = relationship(back_populates="run", order_by="RunIssue.id",
                                                    cascade="all, delete-orphan", passive_deletes=True)

    @property
    def seconds(self):
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None


class RunIssue(Base):
    """One problem one attempt's answer had (schema.Problem), and whether a later attempt fixed it."""
    __tablename__ = "run_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    layer: Mapped[str] = mapped_column(String(20))     # schema, rules, grounding
    path: Mapped[str] = mapped_column(String(120), default="")
    message: Mapped[str] = mapped_column(Text)
    fixed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    run: Mapped[Run] = relationship(back_populates="issues")


class Skill(Base):
    """One skill read out of a document, with the lines that show it."""
    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(80))           # as Claude wrote it (or as the person edited it)
    canonical: Mapped[str] = mapped_column(String(80))      # skills_catalog.canonical(name): what matching compares
    category: Mapped[str] = mapped_column(String(20))       # schema.Category
    importance: Mapped[str | None] = mapped_column(String(10))  # jobs: must or nice
    # [{"line": 12, "quote": "...", "found": true}, ...]
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    # Why a check doubted it, after the last repair turn. None = no doubt.
    flag: Mapped[str | None] = mapped_column(Text)
    # Proof & Review: unreviewed, accepted or rejected.
    review: Mapped[str] = mapped_column(String(12), default="unreviewed", server_default="unreviewed")
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UsageEntry(Base):
    """What one Claude call cost, for the daily spending cap (budget.py). Kept when a user is deleted."""
    __tablename__ = "usage_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)  # the UTC day
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    cost_micros: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Match(Base):
    """One resume against one job: the fit of every skill the job asks for, and the score (match.py).
    One per resume and job: matching again replaces its items."""
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("resume_id", "job_id"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    job_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    # queued -> running -> ready | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    # What the work is doing now, in words for the page ("Reading the job post")
    step: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(Text)
    # The score (0-100) and how it was worked out, by CODE (match.score): {"rows": [...], "earned": ..., ...}
    score: Mapped[int | None] = mapped_column(Integer)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # Close the Gaps (advice.py): none -> queued -> running -> ready | needs_review | failed, and the tips.
    advice_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    advice: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    advice_error: Mapped[str | None] = mapped_column(Text)
    advice_at: Mapped[datetime | None] = mapped_column(DateTime)
    # How the score changed: [{"at": "2026-12-01T09:00:00", "score": 70, "what": "Matched"}, ...] (review.py)
    history: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # The demo's sample matches: judged for the demo, not by Claude.
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    resume: Mapped[Document] = relationship(foreign_keys=[resume_id])
    job: Mapped[Document] = relationship(foreign_keys=[job_id])
    items: Mapped[list["MatchItem"]] = relationship(back_populates="match", order_by="MatchItem.position",
                                                    cascade="all, delete-orphan", passive_deletes=True)


class MatchItem(Base):
    """One skill the job asks for, and how the resume fits it.

    fit: have (100%), related (50%), missing (0), or covered (the job accepts another skill
    you have instead: "Tableau OR Power BI"; it doesn't count either way).
    decided_by: catalog (code: same name or alias, or the same family), claude, or person (Proof & Review).
    The job skill's words are copied here, so reading the job again never changes an old match.
    """
    __tablename__ = "match_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    skill: Mapped[str] = mapped_column(String(80))          # the job skill's canonical name
    importance: Mapped[str] = mapped_column(String(10))     # must or nice
    category: Mapped[str] = mapped_column(String(20))
    job_evidence: Mapped[list] = mapped_column(JSON, default=list)
    fit: Mapped[str] = mapped_column(String(10))            # have, related, missing, covered
    decided_by: Mapped[str] = mapped_column(String(10))     # catalog, claude, person
    resume_skill: Mapped[str | None] = mapped_column(String(80))  # the resume skill it matched, if any
    resume_evidence: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str | None] = mapped_column(Text)
    flag: Mapped[str | None] = mapped_column(Text)
    # Proof & Review: unreviewed or accepted ("this is right"). A wrong fit is changed instead (decided_by person).
    review: Mapped[str] = mapped_column(String(12), default="unreviewed", server_default="unreviewed")
    # "I have this": the person says they have a skill their resume doesn't show yet.
    own_word: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    match: Mapped[Match] = relationship(back_populates="items")


class SearchCache(Base):
    """One job search's results, kept 12 hours so the free job APIs aren't asked again (job_search.py)."""
    __tablename__ = "search_cache"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)  # provider:query:location
    results: Mapped[list] = mapped_column(JSON, default=list)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class ApiKey(Base):
    """A key for the Swak API (api.py). Only a SHA-256 of the key is kept: it is shown once, when made."""
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    prefix: Mapped[str] = mapped_column(String(16))          # "swak_Ab3dE6", shown so people can tell keys apart
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)


class EvalRun(Base):
    """One run of the Quality Lab's test set (evals.py): every case, one prompt version and one model."""
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    prompt_version: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(40))
    practice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # queued -> running -> done | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    cost_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    estimate_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # One entry per case: {"case", "title", "found", "fits", "grounding", "score", "in_band", "made_up", ...}
    results: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)  # the averages (evals.summary)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Draft(Base):
    """A resume the Resume Builder writes (builder.py): improved from one of the person's resumes, or created
    from their answers, aimed at a saved job or a job title. It keeps a copy of the lines it was written from
    (`source`), so every bullet can show the line it came from, even if the resume changes later."""
    __tablename__ = "drafts"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(10))  # improve or create
    resume_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), index=True)
    target_title: Mapped[str] = mapped_column(String(160))
    # The create form's answers: {"about", "work": [...], "education": [...], "skills", ...}
    answers: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # The numbered lines the resume is written from: [[n, section, text], ...] (answers to questions included)
    source: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # Questions about the job's skills the source doesn't show: [{"skill", "question", "answer", "status"}]
    questions: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # The resume itself (builder.py says its shape). Empty until Claude has written it.
    content: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # Contact details for the downloads only: typed by the person, never sent to Claude.
    contact: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # new -> queued -> running -> ready | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    error: Mapped[str | None] = mapped_column(Text)
    # Save as a new resume: the resume it became, and the matches for the score before and after.
    saved_resume_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), index=True)
    before_match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), index=True)
    after_match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), index=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
