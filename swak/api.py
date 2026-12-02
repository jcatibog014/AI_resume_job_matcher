"""The Swak API: other apps (a job tracker, a script) can match a resume to a job and read the result as JSON.

Every request sends a key made in Settings:  Authorization: Bearer swak_...
Only a SHA-256 of each key is kept (keys are long random strings, so a fast
hash is safe here, unlike passwords). A key works for its account only, has
that account's daily Claude turns, and may make 60 requests an hour.

    GET  /api/v1/resumes             your resumes
    POST /api/v1/matches             start a match: {"resume_id" | "resume_text", "job_text" | "job_url", ...}
                                     -> 202 {"id", "status", "url", "page"}
    GET  /api/v1/matches/<id>        the match: status, score, verdict, breakdown, every skill with its proof

A match takes about a minute, so POST answers at once (202 Accepted) and the
caller asks GET until "status" is "ready" or "needs_review" (or "failed").
Errors are JSON too: {"error": "plain words"} with the right HTTP status.
"""
import hashlib
import secrets

from flask import Blueprint, current_app, g, jsonify, request, url_for
from sqlalchemy import select

from . import db, documents, job_links, limits, match, parsing, runs
from .dates import utcnow
from .models import ApiKey, Document, Match, User

bp = Blueprint("api", __name__, url_prefix="/api/v1")
REQUESTS_PER_HOUR = 60
MAX_KEYS = 5


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


@bp.errorhandler(ApiError)
def api_error(error):
    return jsonify(error=error.message), error.status


@bp.errorhandler(404)
def not_found(error):
    return jsonify(error="Not found."), 404


@bp.errorhandler(405)
def wrong_method(error):
    return jsonify(error="That address doesn't take this method."), 405


# ---------- Keys ----------

def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def make_key(s, user, name):
    """A new key: (ApiKey row, the key itself). The key is shown once; the caller commits."""
    key = "swak_" + secrets.token_urlsafe(24)
    row = ApiKey(user_id=user.id, name=" ".join((name or "").split())[:60] or "My key", prefix=key[:11],
                 key_hash=hash_key(key))
    s.add(row)
    s.flush()
    return row, key


def keys_of(s, user):
    return s.scalars(select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at)).all()


@bp.before_request
def check_key():
    """Every API request: a real key, its account, and the hourly limit."""
    header = request.headers.get("Authorization", "")
    key = header[7:].strip() if header.lower().startswith("bearer ") else ""
    s = db.session()
    row = s.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(key))) if key else None
    user = s.get(User, row.user_id) if row else None
    if user is None or (user.is_demo and (user.demo_expires_at or utcnow()) <= utcnow()):
        raise ApiError(401, "Send a Swak API key: Authorization: Bearer swak_... (make one in Settings).")
    moment = utcnow()
    if not limits.hit(s, f"api:{row.id}", REQUESTS_PER_HOUR, 3600, moment):
        s.commit()
        raise ApiError(429, f"This key may make {REQUESTS_PER_HOUR} requests an hour. Try again later.")
    row.last_used_at = moment
    s.commit()
    g.user, g.api_key = user, row


# ---------- Shapes ----------

def evidence(items):
    return [{"line": e["line"], "quote": e["quote"]} for e in items or []]


def match_json(found):
    word, sentence = match.verdict(found.score)
    s = db.session()
    return {
        "id": found.id, "status": found.status, "error": found.error,
        "score": found.score, "verdict": word, "verdict_sentence": sentence,
        "resume": {"id": found.resume.id, "title": found.resume.title},
        "job": {"id": found.job.id, "title": found.job.title, "company": found.job.company,
                "location": found.job.location, "url": found.job.url},
        "breakdown": found.breakdown if found.score is not None else None,
        "skills": [{"skill": item.skill, "importance": item.importance, "fit": item.fit,
                    "decided_by": item.decided_by, "reason": item.reason, "flag": item.flag,
                    "job_evidence": evidence(item.job_evidence), "resume_evidence": evidence(item.resume_evidence)}
                   for item in found.items] if found.status in ("ready", "needs_review") else [],
        "extra_strengths": [skill.canonical for skill in match.extras(s, found)]
        if found.status in ("ready", "needs_review") else [],
        "page": url_for("matches.show", match_id=found.id, _external=True),
    }


# ---------- Endpoints ----------

@bp.get("/resumes")
def resumes():
    s = db.session()
    return jsonify(resumes=[{"id": d.id, "title": d.title, "read": match.is_read(d), "words": d.word_count,
                             "added": d.created_at.isoformat(timespec="seconds")}
                            for d in documents.listing(s, g.user, "resume")])


def text_document(s, role, text, title=None, company=None, location=None, url=None):
    problem = documents.room_problem(s, g.user, role)
    if problem:
        raise ApiError(409, problem)
    try:
        parsed = parsing.parse_text(text, role)
    except parsing.ParseProblem as problem:
        raise ApiError(400, f"{'resume_text' if role == 'resume' else 'job_text'}: {problem}") from None
    return documents.save(s, g.user, role, parsed, title=title, company=company, location=location, url=url,
                          source_kind="api")


@bp.post("/matches")
def create_match():
    """Start a match. A resume by id or as text; a job as text or as a link to its page."""
    s = db.session()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "Send JSON, like {\"resume_id\": 3, \"job_text\": \"...\"}.")
    # The resume
    if data.get("resume_id") is not None:
        resume = s.get(Document, data["resume_id"]) if isinstance(data["resume_id"], int) else None
        if resume is None or resume.user_id != g.user.id or resume.role != "resume":
            raise ApiError(404, "There is no resume with that resume_id in your account.")
    elif isinstance(data.get("resume_text"), str):
        resume = text_document(s, "resume", data["resume_text"], title=data.get("resume_title"))
    else:
        raise ApiError(400, "Send resume_id (from GET /api/v1/resumes) or resume_text.")
    # The job
    if isinstance(data.get("job_text"), str):
        job = text_document(s, "job", data["job_text"], title=data.get("job_title"), company=data.get("company"),
                            location=data.get("location"), url=documents.valid_url(data.get("job_url")) or None)
    elif isinstance(data.get("job_url"), str) and documents.valid_url(data["job_url"]):
        problem = documents.room_problem(s, g.user, "job")
        if problem:
            raise ApiError(409, problem)
        from .views.sources import import_job
        try:
            job, _ = import_job(s, g.user, data["job_url"], source_kind="api")
        except job_links.FetchProblem as problem:
            raise ApiError(422, str(problem)) from None
    else:
        raise ApiError(400, "Send job_text, or job_url (an https:// address of a job post).")
    app = current_app._get_current_object()
    try:
        found = match.start(s, app, g.user, resume, job, utcnow())
    except runs.CantStart as problem:
        s.commit()  # keep the saved resume and job: the caller can try again tomorrow
        raise ApiError(429, str(problem)) from None
    s.commit()
    runs.launch(app, match.work, found.id)
    s.expire_all()
    found = s.get(Match, found.id)
    response = jsonify(id=found.id, status=found.status,
                       url=url_for("api.get_match", match_id=found.id, _external=True),
                       page=url_for("matches.show", match_id=found.id, _external=True))
    return response, 202


@bp.get("/matches/<int:match_id>")
def get_match(match_id):
    s = db.session()
    found = s.get(Match, match_id)
    if found is None or found.user_id != g.user.id:
        raise ApiError(404, "There is no match with that id in your account.")
    if match.expire_stale(s, found, utcnow()):
        s.commit()
    return jsonify(match_json(found))


def init_app(app):
    # API calls carry a key, not a browser's form secret, so the CSRF check doesn't apply to them.
    app.config["CSRF_EXEMPT"] = set(app.config.get("CSRF_EXEMPT") or ()) | {"api.create_match"}
