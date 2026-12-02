"""Close the Gaps on the match page: the button, the progress, and the tips."""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, url_for

from .. import advice, budget, db, llm, match, pricing, runs
from ..auth import login_required
from ..dates import utcnow
from . import matches as match_views

bp = Blueprint("advice", __name__)


def card_values(s, user, found):
    moment = utcnow()
    if advice.expire_stale(found, moment):
        s.commit()
    app = current_app._get_current_object()
    return {"gaps": advice.gaps_of(found), "advice_estimate": advice.rough_estimate(s, found),
            "advice_practice": llm.is_practice(app), "advice_model": pricing.model(runs.current_model(s)).label,
            "advice_turns_left": budget.left_today(s, app, user, moment)}


match_views.extras.append(("after", "_gaps_card.html", card_values))


@bp.post("/matches/<int:match_id>/advice")
@login_required
def start(match_id):
    s = db.session()
    found = match.load(s, g.user, match_id)
    app = current_app._get_current_object()
    try:
        advice.start(s, app, g.user, found, utcnow())
    except runs.CantStart as problem:
        s.commit()
        flash(str(problem), "error")
        return redirect(url_for("matches.show", match_id=found.id, _anchor="gaps"))
    s.commit()
    runs.launch(app, advice.work, found.id)
    return redirect(url_for("matches.show", match_id=found.id, _anchor="gaps"))


@bp.get("/matches/<int:match_id>/advice-status.json")
@login_required
def status(match_id):
    s = db.session()
    found = match.load(s, g.user, match_id)
    if advice.expire_stale(found, utcnow()):
        s.commit()
    return jsonify(status=found.advice_status, attempts=0, words="Writing the advice...",
                   finished=found.advice_status not in ("queued", "running"))
