"""The Quality Lab, in Settings for the admin only: runs, problems, and the test set.
It is a tool for whoever runs Swak (how well Claude reads and judges), not for job seekers."""
import json

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select

from .. import db, evals, lab, llm, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from ..models import Document, EvalRun, Run
from .settings import PAGES

bp = Blueprint("lab", __name__)
TABS = (("lab.index", "Runs"), ("lab.problems", "Problems"), ("lab.tests", "Test Set"))


@bp.before_request
@login_required
def lab_users_only():
    """The Lab is for the admin (who runs the site); everyone else is told it doesn't exist."""
    if not g.user.is_admin:
        abort(404)


def tab_data():
    # The Lab shows inside Settings, so it needs the Settings menu (with "lab" as the open page).
    return {"tabs": TABS, "here": request.endpoint, "pages": PAGES, "page": "lab"}


@bp.get("/lab", defaults={"rest": ""})
@bp.get("/lab/<path:rest>")
def old_address(rest):
    """The Lab used to be at /lab, in the menu."""
    return redirect("/settings/lab" + ("/" + rest if rest else ""))


@bp.get("/settings/lab")
def index():
    s = db.session()
    return render_template("lab_runs.html", runs=lab.recent_runs(s, g.user), totals=lab.totals(s, g.user),
                           problems=lab.problem_counts(s, g.user), kinds=lab.KIND_WORDS, **tab_data())


@bp.get("/settings/lab/runs/<int:run_id>")
def run(run_id):
    s = db.session()
    found = s.get(Run, run_id)
    if found is None or found.user_id != g.user.id:
        abort(404)  # a run's details quote someone's resume: only its owner sees them
    try:
        pretty = json.dumps(json.loads(found.raw_output), indent=2, ensure_ascii=False) if found.raw_output else None
    except ValueError:
        pretty = found.raw_output  # broken JSON: show it as it came
    by_attempt = {}
    for issue in found.issues:
        by_attempt.setdefault(issue.attempt, []).append(issue)
    document = s.get(Document, found.document_id) if found.document_id else None
    return render_template("lab_run.html", run=found, document=document, raw=pretty, by_attempt=by_attempt,
                           layers={key: name for key, name, _ in lab.LAYERS}, model=pricing.model(found.model),
                           kinds=lab.KIND_WORDS, **tab_data())


@bp.get("/settings/lab/problems")
def problems():
    s = db.session()
    return render_template("lab_problems.html", groups=lab.problem_groups(s, g.user), layers=lab.LAYERS, **tab_data())


def eval_runs(s):
    query = select(EvalRun).order_by(EvalRun.id.desc())
    if not g.user.is_admin:
        query = query.where(EvalRun.user_id == g.user.id)
    return s.scalars(query).all()


@bp.get("/settings/lab/tests")
def tests():
    s = db.session()
    evals.expire_stale(s, utcnow())
    s.commit()
    found = eval_runs(s)
    app = current_app._get_current_object()
    return render_template("lab_tests.html", cases=evals.CASES, runs=found, versions=runs.prompt_versions(),
                           models=pricing.MODELS.values(), practice=llm.is_practice(app),
                           current_model=runs.current_model(s), current_prompt=runs.current_prompt(s),
                           estimate=evals.estimate(runs.current_model(s)),
                           running=any(r.status in ("queued", "running") for r in found), **tab_data())


@bp.post("/settings/lab/tests")
def start_tests():
    app = current_app._get_current_object()
    s = db.session()
    try:
        found = evals.start(s, app, g.user, request.form.get("prompt_version", ""), request.form.get("model", ""), utcnow())
    except runs.CantStart as problem:
        flash(str(problem), "error")
        return redirect(url_for("lab.tests"))
    s.commit()
    runs.launch(app, evals.work, found.id)
    return redirect(url_for("lab.test_run", run_id=found.id))


def load_eval(s, run_id):
    found = s.get(EvalRun, run_id)
    if found is None or (found.user_id != g.user.id and not g.user.is_admin):
        abort(404)
    return found


@bp.get("/settings/lab/tests/<int:run_id>")
def test_run(run_id):
    s = db.session()
    found = load_eval(s, run_id)
    by_case = {result["case"]: result for result in found.results or []}
    return render_template("lab_test_run.html", run=found, cases=evals.CASES, by_case=by_case,
                           model=pricing.model(found.model), **tab_data())


@bp.get("/settings/lab/tests/<int:run_id>/status.json")
def test_status(run_id):
    s = db.session()
    found = load_eval(s, run_id)
    return jsonify(status=found.status, attempts=0, words=f"{len(found.results or [])} of {len(evals.CASES)} cases done...",
                   finished=found.status not in ("queued", "running"))
