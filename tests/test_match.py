"""Matching: code matches by name, Claude judges the rest, "or" choices, and a score that adds up on the page."""
import re
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from swak import db, llm, match, practice
from swak.models import Document, Match, MatchItem, Run

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME


def add(client, role, body):
    return int(post(client, f"/{role}s/new", {"text": body}).location.rsplit("/", 1)[1])


def run_match(client, resume_id, job_id):
    return post(client, "/matches/new", {"resume": resume_id, "job": job_id})


def the_match(app):
    with app.app_context():
        s = db.session()
        found = s.scalar(select(Match))
        found.items, found.resume, found.job  # load them before the session closes
        return found


def fits(app):
    return {item.skill: item.fit for item in the_match(app).items}


def item(skill, importance="must", fit="have"):
    return SimpleNamespace(skill=skill, importance=importance, fit=fit, review="unreviewed")


# ---------- The score, by code ----------

def test_the_score_is_points_earned_over_points_possible():
    items = [item("SQL"), item("Tableau", fit="related"), item("Airflow", "nice", "missing"), item("dbt", "nice")]
    score, b = match.score(items, experience_months=36, min_years=2)
    # SQL 2 of 2, Tableau 1 of 2, Airflow 0 of 1, dbt 1 of 1 = 4 of 6
    assert (b["earned"], b["possible"], b["skills_percent"], score) == (4.0, 6, 67, 67)
    assert sum(row["points"] for row in b["rows"]) == b["earned"]
    assert sum(row["weight"] for row in b["rows"]) == b["possible"]


def test_covered_skills_are_left_out():
    score, b = match.score([item("Power BI"), item("Tableau", fit="covered")], 24, None)
    assert (score, b["possible"]) == (100, 2)


def test_too_few_years_cost_four_points_each_at_most_ten():
    _, one_short = match.score([item("SQL")], experience_months=12, min_years=2)
    assert one_short["penalty"] == 4 and one_short["experience"]["short_years"] == 1.0
    score, far_short = match.score([item("SQL")], experience_months=0, min_years=8)
    assert far_short["penalty"] == 10 and score == 90


@pytest.mark.parametrize("score, word", [(100, "Swak"), (85, "Swak"), (84, "Good fit"), (70, "Good fit"),
                                         (55, "Partial fit"), (10, "Stretch"), (None, None)])
def test_verdict_words(score, word):
    assert match.verdict(score)[0] == word


# ---------- Code matches the sure things ----------

def skill(canonical, line=1, quote=None, importance="must"):
    return SimpleNamespace(id=hash(canonical), canonical=canonical, importance=importance, category="tool",
                           evidence=[{"line": line, "quote": quote or canonical}], review="unreviewed")


def test_same_name_is_have_and_same_family_is_related():
    sure, unsure = match.pair_by_catalog([skill("PostgreSQL"), skill("Tableau"), skill("Communication")],
                                         [skill("PostgreSQL"), skill("Power BI")])
    assert [(d.job.canonical, d.fit) for d in sure] == [("PostgreSQL", "have"), ("Tableau", "related")]
    assert "close to Tableau" in sure[1].reason
    assert [s.canonical for s in unsure] == ["Communication"]


def test_a_choice_on_one_line_is_covered_once_one_is_had():
    lines = [SimpleNamespace(n=12, text="Experience with Tableau or Power BI")]
    job_skills = [skill("Tableau", 12), skill("Power BI", 12)]
    groups = match.alternatives(job_skills, lines)
    assert groups == [{"Tableau", "Power BI"}]
    drafts = [match.Draft(job_skills[0], "related"), match.Draft(job_skills[1], "have")]
    match.apply_alternatives(drafts, groups)
    assert drafts[0].fit == "covered" and "Tableau or Power BI" in drafts[0].reason
    # "and" is not a choice.
    assert match.alternatives(job_skills, [SimpleNamespace(n=12, text="Tableau and Power BI")]) == []


# ---------- A whole match ----------

def test_a_practice_match_from_start_to_finish(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    response = run_match(client, resume_id, job_id)
    assert response.status_code == 302
    found = the_match(app)
    assert found.status == "ready" and found.resume.read_status == "ready" and found.job.read_status == "ready"
    got = fits(app)
    assert got["SQL"] == got["Python"] == got["Tableau"] == got["Power BI"] == "have"
    assert got["dbt"] == "missing" and got["Airflow"] == "missing"
    decided = {i.skill: i.decided_by for i in found.items}
    assert decided["SQL"] == "catalog" and decided["Communication"] == "claude"
    page = words(client.get(response.location))
    assert "Why This Score" in page and f"{found.score} /100" in page
    assert "Your Extra Strengths" in page and "PostgreSQL" in page


def test_the_page_shows_a_sum_that_adds_up(app, user):
    client, _ = user
    run_match(client, add(client, "resume", RESUME), add(client, "job", JOB))
    found = the_match(app)
    page = text(client.get(f"/matches/{found.id}"))
    points = [float(p) for p, _ in re.findall(r'<td class="num">([\d.]+) of (\d)</td>', page)]
    possible = [int(w) for _, w in re.findall(r'<td class="num">([\d.]+) of (\d)</td>', page)]
    assert round(100 * sum(points) / sum(possible)) - found.breakdown["penalty"] == found.score
    assert f"Skills: {sum(points):g} of {sum(possible)} points" in page


def test_claude_judges_only_what_code_could_not(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    judged = {"judgements": [
        {"skill": "Communication", "fit": "have", "resume_evidence": [{"line": 12, "quote": "Presented results to managers"}],
         "reason": "You present results to managers every week."},
        {"skill": "dbt", "fit": "missing", "resume_evidence": [], "reason": "Nothing shows dbt."},
        {"skill": "Airflow", "fit": "related", "resume_evidence": [{"line": 9, "quote": "Automated a monthly report"}],
         "reason": "You automated a report."},
        {"skill": "A/B Testing", "fit": "missing", "resume_evidence": [], "reason": "Nothing shows A/B testing."}]}
    fake = llm.FakeClaude(script=[lambda m, shape: practice.answer(shape, m)] * 2 + [judged], practice=False)
    app.extensions["claude"] = fake
    run_match(client, resume_id, job_id)
    asked = fake.calls[2]["messages"][0]["content"][1]["text"]
    assert "Communication (must-have)" in asked and "SQL (" not in asked  # SQL was matched by name
    got = the_match(app)
    by_skill = {i.skill: i for i in got.items}
    assert by_skill["Communication"].fit == "have" and by_skill["Communication"].resume_evidence[0]["found"] is True
    assert by_skill["Airflow"].fit == "related" and by_skill["Airflow"].decided_by == "claude"
    with app.app_context():
        kinds = [r.kind for r in db.session().scalars(select(Run).order_by(Run.id))]
    assert kinds == ["read", "read", "judge"]


def test_a_skill_left_unjudged_is_sent_back_then_flagged(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    post(client, f"/documents/{resume_id}/read")
    post(client, f"/documents/{job_id}/read")
    partial = {"judgements": [{"skill": "Communication", "fit": "missing", "resume_evidence": [], "reason": "Not shown."}]}
    fake = llm.FakeClaude(script=[partial], practice=False)
    app.extensions["claude"] = fake
    run_match(client, resume_id, job_id)
    assert len(fake.calls) == 3 and "these skills weren't judged: dbt" in fake.calls[1]["messages"][-1]["content"]
    got = the_match(app)
    assert got.status == "needs_review"
    dbt = next(i for i in got.items if i.skill == "dbt")
    assert dbt.fit == "missing" and "weren't judged" in dbt.flag


def test_a_match_counts_once_however_much_it_reads(app, user):
    client, _ = user
    app.config["USER_MATCHES_PER_DAY"] = 1
    app.extensions["claude"] = llm.FakeClaude(script=[lambda m, shape: practice.answer(shape, m)], practice=False)
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    run_match(client, resume_id, job_id)
    assert the_match(app).status == "ready"
    again = post(client, f"/matches/{the_match(app).id}/again")
    assert "You can run 1 matches a day" in text(client.get(again.location))


def test_a_failed_read_fails_the_match_with_its_reason(app, user):
    client, _ = user
    app.extensions["claude"] = llm.FakeClaude(script=[llm.LLMError("timeout", "Claude took too long to answer. Try again.")],
                                              practice=False)
    run_match(client, add(client, "resume", RESUME), add(client, "job", JOB))
    got = the_match(app)
    assert got.status == "failed" and "Swak couldn't read the resume: Claude took too long" in got.error


def test_matching_again_replaces_the_items(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    run_match(client, resume_id, job_id)
    first = the_match(app)
    post(client, f"/matches/{first.id}/again")
    with app.app_context():
        s = db.session()
        assert s.scalar(select(Match.id)) == first.id
        assert len(s.scalars(select(MatchItem)).all()) == len(first.items)


def test_lists_and_side_cards(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    run_match(client, resume_id, job_id)
    score = str(the_match(app).score)
    assert score in text(client.get("/matches")) and "Latest Matches" in text(client.get("/home"))
    assert "Data Analyst" in text(client.get(f"/resumes/{resume_id}"))
    assert "Match a resume" in text(client.get(f"/jobs/{job_id}"))


def test_the_new_match_form(app, user):
    client, _ = user
    assert "First, Add a Resume" in text(client.get("/matches/new"))
    resume_id = add(client, "resume", RESUME)
    job_id = add(client, "job", JOB)
    page = text(client.get(f"/matches/new?resume={resume_id}"))
    assert f'<option value="{resume_id}" selected>' in page
    assert "Choose a job." in text(post(client, "/matches/new", {"resume": resume_id}))
    assert post(client, "/matches/new", {"resume": resume_id, "job": job_id}).status_code == 302


def test_nobody_sees_another_persons_match(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    run_match(client, resume_id, job_id)
    other = browser(app, make_user(app, "other", "Other Person"))
    match_id = the_match(app).id
    assert other.get(f"/matches/{match_id}").status_code == 404
    assert post(other, f"/matches/{match_id}/delete").status_code == 404
    # And nobody can match another person's resume.
    their_job = add(other, "job", JOB)
    add(other, "resume", RESUME)
    assert "Choose a resume." in text(post(other, "/matches/new", {"resume": resume_id, "job": their_job}))


def test_deleting_the_job_deletes_its_matches(app, user):
    client, _ = user
    resume_id, job_id = add(client, "resume", RESUME), add(client, "job", JOB)
    run_match(client, resume_id, job_id)
    post(client, f"/jobs/{job_id}/delete")
    with app.app_context():
        assert db.session().scalar(select(Match)) is None
        assert db.session().get(Document, resume_id) is not None
