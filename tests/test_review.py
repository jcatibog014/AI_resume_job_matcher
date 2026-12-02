"""Proof & Review: right, wrong and edit on skills; right, change and "I have this" on a match; the score follows."""
from sqlalchemy import select

from swak import db
from swak.models import Match, MatchItem, Skill

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME


def setup_match(client):
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    job_id = int(post(client, "/jobs/new", {"text": JOB}).location.rsplit("/", 1)[1])
    response = post(client, "/matches/new", {"resume": resume_id, "job": job_id})
    return resume_id, job_id, int(response.location.rsplit("/", 1)[1])


def get_match(app, match_id):
    with app.app_context():
        found = db.session().get(Match, match_id)
        found.items
        return found


def item_of(app, match_id, skill):
    return next(i for i in get_match(app, match_id).items if i.skill == skill)


def skill_of(app, document_id, canonical):
    with app.app_context():
        return db.session().scalar(select(Skill).where(Skill.document_id == document_id, Skill.canonical == canonical))


def test_the_match_page_has_the_review_buttons(user):
    client, _ = user
    _, _, match_id = setup_match(client)
    page = words(client.get(f"/matches/{match_id}"))
    assert "0 of 9 fits checked" in page and "Right" in page and "I have this" in page and "Change" in page


def test_changing_a_fit_recomputes_the_score_and_keeps_a_history(app, user):
    client, _ = user
    _, _, match_id = setup_match(client)
    before = get_match(app, match_id).score
    sql = item_of(app, match_id, "SQL")
    response = post(client, f"/match-items/{sql.id}/fit", {"fit": "missing"})
    assert response.location.endswith(f"/matches/{match_id}#item-{sql.id}")
    after = get_match(app, match_id)
    assert after.score < before
    sql = item_of(app, match_id, "SQL")
    assert (sql.fit, sql.decided_by, sql.resume_evidence) == ("missing", "person", [])
    assert [h["what"] for h in after.history] == ["Matched", "You changed SQL to missing"]
    assert "Score History" in text(client.get(f"/matches/{match_id}"))


def test_i_have_this_counts_but_says_it_is_your_word(app, user):
    client, _ = user
    _, _, match_id = setup_match(client)
    before = get_match(app, match_id).score
    dbt = item_of(app, match_id, "dbt")
    post(client, f"/match-items/{dbt.id}/claim")
    dbt = item_of(app, match_id, "dbt")
    assert dbt.fit == "have" and dbt.own_word and "Your word" in dbt.reason and "Add a line" in dbt.reason
    assert get_match(app, match_id).score > before
    assert "Your word" in text(client.get(f"/matches/{match_id}"))
    # Only a missing skill can be claimed.
    assert post(client, f"/match-items/{dbt.id}/claim").status_code == 400


def test_right_marks_it_checked_and_clears_a_doubt(app, user):
    client, _ = user
    _, _, match_id = setup_match(client)
    with app.app_context():
        s = db.session()
        item = s.scalar(select(MatchItem).where(MatchItem.skill == "Python"))
        item.flag = "a doubt"
        s.commit()
        item_id = item.id
    post(client, f"/match-items/{item_id}/review", {"decision": "accept"})
    item = item_of(app, match_id, "Python")
    assert item.review == "accepted" and item.flag is None
    assert "1 of 9 fits checked" in words(client.get(f"/matches/{match_id}"))
    post(client, f"/match-items/{item_id}/review", {"decision": "undo"})
    assert item_of(app, match_id, "Python").review == "unreviewed"


def test_a_wrong_skill_is_left_out_of_the_next_match(app, user):
    client, _ = user
    resume_id, _, match_id = setup_match(client)
    tableau = skill_of(app, resume_id, "Tableau")
    post(client, f"/skills/{tableau.id}/review", {"decision": "reject"})
    assert skill_of(app, resume_id, "Tableau").review == "rejected"
    page = words(client.get(f"/matches/{match_id}"))
    assert "skills changed after this match" in page
    post(client, f"/matches/{match_id}/again")
    # Tableau now isn't on the resume, but Power BI (same family) is: related, or covered by the "or".
    assert item_of(app, match_id, "Tableau").fit in ("related", "covered")


def test_editing_a_skill(app, user):
    client, _ = user
    resume_id, _, _ = setup_match(client)
    git = skill_of(app, resume_id, "Git")
    page = text(client.get(f"/skills/{git.id}/edit"))
    assert "Where It Came From" in page and "SQL, Python, pandas" in page
    assert "Give the skill a name." in text(post(client, f"/skills/{git.id}/edit", {"name": " ", "category": "tool"}))
    post(client, f"/skills/{git.id}/edit", {"name": "github", "category": "tool"})
    edited = skill_of(app, resume_id, "Git")  # GitHub is an alias of Git in the catalog
    assert edited.name == "github" and edited.edited and edited.review == "accepted"


def test_a_job_skill_can_become_a_nice_to_have(app, user):
    client, _ = user
    _, job_id, _ = setup_match(client)
    sql = skill_of(app, job_id, "SQL")
    post(client, f"/skills/{sql.id}/edit", {"name": "SQL", "category": "hard", "importance": "nice"})
    assert skill_of(app, job_id, "SQL").importance == "nice"


def test_nobody_reviews_another_persons_things(app, user):
    client, _ = user
    resume_id, _, match_id = setup_match(client)
    other = browser(app, make_user(app, "other", "Other Person"))
    skill = skill_of(app, resume_id, "SQL")
    item = item_of(app, match_id, "SQL")
    assert post(other, f"/skills/{skill.id}/review", {"decision": "reject"}).status_code == 404
    assert other.get(f"/skills/{skill.id}/edit").status_code == 404
    assert post(other, f"/match-items/{item.id}/fit", {"fit": "missing"}).status_code == 404
    assert post(other, f"/match-items/{item.id}/claim").status_code == 404


def test_bad_choices_are_refused(user):
    client, _ = user
    resume_id, _, match_id = setup_match(client)
    assert post(client, f"/match-items/1/fit", {"fit": "great"}).status_code == 400
    assert post(client, f"/skills/1/review", {"decision": "maybe"}).status_code == 400
