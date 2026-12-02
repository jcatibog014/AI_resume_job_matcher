"""Proof & Review pages: right / wrong / edit on a document's skills; right / change fit / "I have this" on a match."""
from flask import Blueprint, g, redirect, render_template, request, url_for

from .. import db, review
from ..auth import login_required
from . import matches as match_views

bp = Blueprint("review", __name__)


def back_to_document(document, skill):
    page = "resumes.show" if document.is_resume else "jobs.show"
    return redirect(url_for(page, document_id=document.id, _anchor=f"skill-{skill.id}"))


def back_to_match(item):
    return redirect(url_for("matches.show", match_id=item.match_id, _anchor=f"item-{item.id}"))


@bp.post("/skills/<int:skill_id>/review")
@login_required
def skill_review(skill_id):
    s = db.session()
    skill, document = review.load_skill(s, g.user, skill_id)
    review.review_skill(skill, document, request.form.get("decision"))
    s.commit()
    return back_to_document(document, skill)


@bp.route("/skills/<int:skill_id>/edit", methods=["GET", "POST"])
@login_required
def skill_edit(skill_id):
    s = db.session()
    skill, document = review.load_skill(s, g.user, skill_id)
    error = None
    if request.method == "POST":
        error = review.edit_skill(skill, document, request.form.get("name"), request.form.get("category"),
                                  request.form.get("importance"))
        if error is None:
            s.commit()
            return back_to_document(document, skill)
    by_n = {row.n: row for row in document.lines}
    proof = [(e, by_n.get(e["line"])) for e in skill.evidence]
    return render_template("skill_edit.html", skill=skill, document=document, proof=proof, error=error,
                           categories=review.CATEGORIES, form=request.form), 400 if error else 200


@bp.post("/match-items/<int:item_id>/fit")
@login_required
def item_fit(item_id):
    s = db.session()
    item, found = review.load_item(s, g.user, item_id)
    review.change_fit(item, found, request.form.get("fit"), request.form.get("reason"))
    s.commit()
    return back_to_match(item)


@bp.post("/match-items/<int:item_id>/claim")
@login_required
def item_claim(item_id):
    s = db.session()
    item, found = review.load_item(s, g.user, item_id)
    review.claim(item, found)
    s.commit()
    return back_to_match(item)


@bp.post("/match-items/<int:item_id>/review")
@login_required
def item_review(item_id):
    s = db.session()
    item, found = review.load_item(s, g.user, item_id)
    review.review_item(item, found, request.form.get("decision"))
    s.commit()
    return back_to_match(item)


# ---------- What the match page shows for Proof & Review ----------

def match_values(s, user, found):
    return {"checked": review.checked_count(found.items), "changed_since": review.skills_changed_since(found),
            "item_templates": ["_item_actions.html"]}


match_views.extras.append(("main", "_review_bar.html", match_values))
match_views.extras.append(("side", "_score_history.html", lambda s, user, found: {}))
