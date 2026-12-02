"""Proof & Review: the person checks every claim, corrects what is wrong, and the score follows.

Nothing Claude says is final. On a document's page, each skill can be marked
right, wrong (rejected: left out of every match after this) or edited. On a
match's page, each job skill's fit can be marked right or changed (have,
related, missing), and a missing skill can be claimed: "I have this". A
claimed skill counts as have, but the page says it is the person's own word,
not on their resume yet, and suggests adding it.

Because the score is code (match.score), every change recomputes it at once,
for free, and the match keeps a short history of how the score moved.
"""
from flask import abort

from . import match as matching
from . import skills_catalog
from .dates import utcnow
from .models import Document, MatchItem, Skill

FITS = ("have", "related", "missing")
CATEGORIES = ("hard", "tool", "soft", "language", "certification", "domain")
NAME_MAX = 80
NOTE_MAX = 240
HISTORY_KEEP = 20


def load_skill(s, user, skill_id):
    skill = s.get(Skill, skill_id)
    document = s.get(Document, skill.document_id) if skill else None
    if document is None or document.user_id != user.id:
        abort(404)
    return skill, document


def load_item(s, user, item_id):
    item = s.get(MatchItem, item_id)
    if item is None:
        abort(404)
    found = matching.load(s, user, item.match_id)
    return item, found


def note(match, what, moment=None):
    """Add a line to the match's score history (newest last, the last 20 kept)."""
    entry = {"at": (moment or utcnow()).isoformat(timespec="seconds"), "score": match.score, "what": what}
    match.history = (list(match.history or []) + [entry])[-HISTORY_KEEP:]


# ---------- A document's skills ----------

def review_skill(skill, document, decision):
    """decision: accept, reject or undo. Rejected skills are left out of matching."""
    if decision not in ("accept", "reject", "undo"):
        abort(400, "Choose right, wrong or undo.")
    skill.review = {"accept": "accepted", "reject": "rejected", "undo": "unreviewed"}[decision]
    document.updated_at = utcnow()  # its matches can say "the skills changed since"


def edit_skill(skill, document, name, category, importance=None):
    """Rename a skill (and its category, and a job skill's importance). Returns a problem, or None."""
    name = " ".join((name or "").split())
    if not name:
        return "Give the skill a name."
    if len(name) > NAME_MAX:
        return f"Use at most {NAME_MAX} characters."
    if category not in CATEGORIES:
        return "Choose a kind of skill from the list."
    if document.role == "job" and importance not in ("must", "nice"):
        return "Choose must-have or nice to have."
    skill.name, skill.canonical, skill.category = name, skills_catalog.canonical(name)[:NAME_MAX], category
    if document.role == "job":
        skill.importance = importance
    skill.edited, skill.review, skill.flag = True, "accepted", None
    document.updated_at = utcnow()
    return None


# ---------- A match's fits ----------

def change_fit(item, match, fit, reason=None):
    """The person says this skill's fit is different. The score is worked out again at once."""
    if fit not in FITS:
        abort(400, "Choose you have it, related or missing.")
    reason = " ".join((reason or "").split())[:NOTE_MAX] or None
    before = item.fit
    item.fit, item.decided_by, item.review, item.flag, item.own_word = fit, "person", "accepted", None, False
    if fit == "missing":
        item.resume_evidence = []
    item.reason = reason or f"You changed this from {matching.FIT_WORDS[before].lower()} to {matching.FIT_WORDS[fit].lower()}."
    matching.rescore(match)
    note(match, f"You changed {item.skill} to {matching.FIT_WORDS[fit].lower()}")


def claim(item, match):
    """"I have this": a missing skill the person has, but their resume doesn't show yet."""
    if item.fit != "missing":
        abort(400, "Only a missing skill can be claimed.")
    item.fit, item.decided_by, item.review, item.flag, item.own_word = "have", "person", "accepted", None, True
    item.reason = (f"Your word: you have {item.skill}, but your resume doesn't show it yet. "
                   f"Add a line about it, so employers see it too.")
    matching.rescore(match)
    note(match, f"You said you have {item.skill}")


def review_item(item, match, decision):
    """decision: accept ("this is right") or undo."""
    if decision not in ("accept", "undo"):
        abort(400, "Choose right or undo.")
    item.review = "accepted" if decision == "accept" else "unreviewed"
    if decision == "accept":
        item.flag = None  # the person checked the doubt and agrees


def checked_count(items):
    return sum(1 for item in items if item.review == "accepted")


def skills_changed_since(match):
    """True when the resume's or job's skills were changed after this match was made."""
    if not match.finished_at:
        return False
    return any(doc.updated_at and doc.updated_at > match.finished_at for doc in (match.resume, match.job))
