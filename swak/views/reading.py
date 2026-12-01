"""Reading a document's skills: the button, the progress, and the Skills card on its page."""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, url_for

from .. import budget, db, documents, extract, llm, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from . import documents as document_views

bp = Blueprint("reading", __name__)
CATEGORY_LABELS = {"hard": "Know-How", "tool": "Tools", "soft": "People and Work Skills", "language": "Languages",
                   "certification": "Certificates", "domain": "Fields"}
CATEGORY_ORDER = ("hard", "tool", "soft", "domain", "certification", "language")
SENIORITY_WORDS = {"intern": "Intern", "junior": "Junior", "mid": "Mid level", "senior": "Senior", "lead": "Lead",
                   "unknown": "Not stated"}


def rough_estimate(s, document):
    """The cost shown on the button, from the document's length (no API call on every page view).
    The real count (count_tokens) is taken when the reading starts."""
    chars = sum(len(row.text) + 16 for row in document.lines) + 2_500
    model = runs.current_model(s)
    return pricing.cost_micros(model, input_tokens=chars // 4, output_tokens=extract.OUTPUT_GUESS[document.role])


def grouped(document, skills):
    """Resume skills by category; job skills as must-haves and nice-to-haves."""
    if document.role == "job":
        return [("Must-Haves", [s for s in skills if s.importance != "nice"]),
                ("Nice to Have", [s for s in skills if s.importance == "nice"])]
    return [(CATEGORY_LABELS[c], [s for s in skills if s.category == c]) for c in CATEGORY_ORDER]


def years_words(months):
    if months is None:
        return None
    years, rest = divmod(months, 12)
    if years and rest:
        return f"{years} year{'s' if years != 1 else ''} and {rest} month{'s' if rest != 1 else ''}"
    if years:
        return f"{years} year{'s' if years != 1 else ''}"
    return f"{rest} month{'s' if rest != 1 else ''}"


def card_values(s, user, document):
    moment = utcnow()
    if extract.expire_stale(s, document, moment):
        s.commit()
    app = current_app._get_current_object()
    skills = extract.skills_of(s, document)
    return {
        "read_run": runs.latest(s, document_id=document.id, kind="read"),
        "skills": skills,
        "skill_groups": grouped(document, skills),
        "flagged_count": sum(1 for skill in skills if skill.flag),
        "practice": llm.is_practice(app),
        "starts_left": budget.left_today(s, app, user, moment),
        "read_estimate": rough_estimate(s, document),
        "model_label": pricing.model(runs.current_model(s)).label,
        "experience_words": years_words(document.experience_months),
        "seniority_words": SENIORITY_WORDS,
    }


for role in ("resume", "job"):
    document_views.extras[role].append(("main", "_skills_card.html", card_values))


@bp.post("/documents/<int:document_id>/read")
@login_required
def start(document_id):
    s = db.session()
    document = documents.load(s, g.user, document_id)
    app = current_app._get_current_object()
    moment = utcnow()
    extract.expire_stale(s, document, moment)
    back = url_for("resumes.show" if document.is_resume else "jobs.show", document_id=document.id)
    try:
        run = extract.start_read(s, app, g.user, document, moment)
    except runs.CantStart as problem:
        s.commit()  # a refused start isn't counted, but an expired read is cleared
        flash(str(problem), "error")
        return redirect(back)
    s.commit()
    runs.launch(app, extract.read_work, run.id)
    return redirect(back)


@bp.get("/documents/<int:document_id>/read-status.json")
@login_required
def status(document_id):
    """The document page asks this every 2 seconds while Claude reads."""
    s = db.session()
    document = documents.load(s, g.user, document_id)
    if extract.expire_stale(s, document, utcnow()):
        s.commit()
    run = runs.latest(s, document_id=document.id, kind="read")
    return jsonify(status=document.read_status, attempts=run.attempts if run else 0,
                   finished=document.read_status not in ("queued", "running"))
