"""The Resume Builder pages: start a draft (improve or create), watch it being written, edit it,
answer its questions, save it as a new resume (with the score before and after), and download it."""
from urllib.parse import quote

from flask import (Blueprint, Response, current_app, flash, g, jsonify, redirect, render_template, request,
                   url_for)

from .. import budget, builder, db, documents, llm, match, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from ..models import Draft
from . import matches as match_views

bp = Blueprint("builder", __name__, url_prefix="/builder")
MODE_WORDS = {"improve": "Improved for a job", "create": "Created from scratch"}


def target_from(s, form):
    """(job or None, target title, error) from the form's job choice and typed title."""
    jobs = documents.listing(s, g.user, "job")
    job = next((j for j in jobs if j.id == form.get("job", type=int)), None)
    title = builder.clean(form.get("target_title"), 160)
    if job is None and not title:
        return None, "", "Choose a saved job, or type the position you want."
    return job, title or job.title, None


def start_draft(s, draft):
    """Queue the draft and start writing it. Returns a redirect (to the draft, or back with the reason)."""
    app = current_app._get_current_object()
    try:
        builder.start(s, app, g.user, draft, utcnow())
    except runs.CantStart as problem:
        draft.status, draft.error = "failed", str(problem)
        s.commit()
        return redirect(url_for("builder.show", draft_id=draft.id))
    s.commit()
    runs.launch(app, builder.work, draft.id)
    return redirect(url_for("builder.show", draft_id=draft.id))


def form_values(s):
    app = current_app._get_current_object()
    return {"resumes": documents.listing(s, g.user, "resume"), "jobs": documents.listing(s, g.user, "job"),
            "practice": llm.is_practice(app), "turns_left": budget.left_today(s, app, g.user, utcnow()),
            "model_label": pricing.model(runs.current_model(s)).label}


@bp.get("")
@login_required
def index():
    s = db.session()
    drafts = builder.listing(s, g.user)
    return render_template("builder.html", drafts=drafts, mode_words=MODE_WORDS, verdict=match.verdict,
                           scores={d.id: builder.scores(s, d) for d in drafts})


@bp.route("/improve", methods=["GET", "POST"])
@login_required
def improve():
    s = db.session()
    errors = {}
    if request.method == "POST":
        resume = next((r for r in documents.listing(s, g.user, "resume") if r.id == request.form.get("resume", type=int)), None)
        job, title, problem = target_from(s, request.form)
        if resume is None:
            errors["resume"] = "Choose the resume to improve."
        if problem:
            errors["target"] = problem
        room = builder.room_problem(s, g.user)
        if room:
            errors["form"] = room
        if not errors:
            draft = Draft(user_id=g.user.id, mode="improve", resume_id=resume.id, job_id=job.id if job else None,
                          target_title=title)
            s.add(draft)
            s.flush()
            return start_draft(s, draft)
    return render_template("builder_improve.html", errors=errors, form=request.values, **form_values(s)), 400 if errors else 200


@bp.route("/create", methods=["GET", "POST"])
@login_required
def create():
    s = db.session()
    errors = {}
    if request.method == "POST":
        answers, errors = builder.answers_from(request.form)
        job, title, problem = target_from(s, request.form)
        if problem:
            errors["target"] = problem
        room = builder.room_problem(s, g.user)
        if room:
            errors["form"] = room
        if not errors:
            draft = Draft(user_id=g.user.id, mode="create", job_id=job.id if job else None, target_title=title,
                          answers=answers)
            s.add(draft)
            s.flush()
            return start_draft(s, draft)
    return render_template("builder_create.html", errors=errors, form=request.values, slots=builder,
                           **form_values(s)), 400 if errors else 200


def matches_busy(s, draft, moment):
    before, after = builder.scores(s, draft)
    return any(m is not None and match.is_busy(m, moment) for m in (before, after))


@bp.get("/<int:draft_id>")
@login_required
def show(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    moment = utcnow()
    if builder.expire_stale(draft, moment):
        s.commit()
    before, after = builder.scores(s, draft)
    source = {n: (section, text) for n, section, text in draft.source or []}
    return render_template("draft.html", draft=draft, source=source, before=before, after=after, verdict=match.verdict,
                           mode_words=MODE_WORDS, busy=draft.status in ("queued", "running"),
                           scoring=matches_busy(s, draft, moment), flags=builder.flag_count(draft.content or {}),
                           open_questions=[q for q in draft.questions or [] if q.get("status") == "open"],
                           contact_fields=builder.CONTACT_FIELDS, draft_month=builder.month_words, **form_values(s))


@bp.get("/<int:draft_id>/status.json")
@login_required
def status(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    moment = utcnow()
    if builder.expire_stale(draft, moment):
        s.commit()
    writing = draft.status in ("queued", "running")
    return jsonify(status=draft.status, attempts=0,
                   words="Writing your resume..." if writing else "Matching both resumes with the job...",
                   finished=not writing and not matches_busy(s, draft, moment))


@bp.post("/<int:draft_id>/edit")
@login_required
def edit(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    builder.edit(draft, request.form)
    s.commit()
    flash("Your changes are saved.")
    return redirect(url_for("builder.show", draft_id=draft.id, _anchor="resume"))


@bp.post("/<int:draft_id>/questions")
@login_required
def questions(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    builder.answer_questions(draft, request.form)
    s.commit()
    if request.form.get("then") == "write":
        return start_draft(s, draft)
    flash("Your answers are saved. Write the resume again to use them.")
    return redirect(url_for("builder.show", draft_id=draft.id, _anchor="questions"))


@bp.post("/<int:draft_id>/again")
@login_required
def again(draft_id):
    s = db.session()
    return start_draft(s, builder.load(s, g.user, draft_id))


@bp.post("/<int:draft_id>/contact")
@login_required
def contact(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    draft.contact = {key: builder.clean(request.form.get(key), limit) for key, _, limit in builder.CONTACT_FIELDS
                     if builder.clean(request.form.get(key), limit)}
    s.commit()
    flash("Your contact details are saved for the downloads.")
    return redirect(url_for("builder.show", draft_id=draft.id, _anchor="download"))


@bp.post("/<int:draft_id>/save")
@login_required
def save(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    app = current_app._get_current_object()
    try:
        document, started = builder.save_as_resume(s, app, g.user, draft, utcnow())
    except runs.CantStart as problem:
        s.rollback()
        flash(str(problem), "error")
        return redirect(url_for("builder.show", draft_id=draft.id))
    s.commit()
    for found in started:
        runs.launch(app, match.work, found.id)
    flash(f"Saved as a new resume: \"{document.title}\"." + (" Matching it with the job now." if started else ""))
    return redirect(url_for("builder.show", draft_id=draft.id, _anchor="score"))


@bp.get("/<int:draft_id>/word")
@login_required
def word(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    if not draft.content:
        return redirect(url_for("builder.show", draft_id=draft.id))
    response = Response(builder.docx_bytes(draft),
                        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    name = builder.download_name(draft, "docx")
    response.headers["Content-Disposition"] = f"attachment; filename=\"resume.docx\"; filename*=UTF-8''{quote(name)}"
    return response


@bp.get("/<int:draft_id>/print")
@login_required
def print_page(draft_id):
    s = db.session()
    draft = builder.load(s, g.user, draft_id)
    return render_template("draft_print.html", draft=draft, month_words=builder.month_words)


@bp.post("/<int:draft_id>/delete")
@login_required
def delete(draft_id):
    s = db.session()
    s.delete(builder.load(s, g.user, draft_id))
    s.commit()
    flash("The draft is deleted. A resume saved from it stays in Resumes.")
    return redirect(url_for("builder.index"))


# ---------- On the match page: "Improve for this job" ----------

match_views.extras.append(("side", "_match_builder.html", lambda s, user, found: {}))
