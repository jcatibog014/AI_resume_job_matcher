"""Reading skills with Claude: the three layers of checks, repair turns, quiet fixes, flags, failures and limits."""
from datetime import date

import pytest
from sqlalchemy import select

from swak import checks, db, llm, schema
from swak.models import Document, Run, RunIssue, Skill, UsageEntry

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME


def add(client, role, body):
    response = post(client, f"/{role}s/new", {"text": body})
    assert response.status_code == 302, text(response)
    return int(response.location.rsplit("/", 1)[1])


def read(client, document_id):
    return post(client, f"/documents/{document_id}/read")


def skills(app, document_id):
    with app.app_context():
        return db.session().scalars(select(Skill).where(Skill.document_id == document_id).order_by(Skill.position)).all()


def doc(app, document_id):
    with app.app_context():
        return db.session().get(Document, document_id)


def last_run(app):
    with app.app_context():
        s = db.session()
        run = s.scalar(select(Run).order_by(Run.id.desc()))
        run.issues  # load them before the session closes
        return run


def use_claude(app, *answers, practice=False):
    """A scripted Claude: each answer in turn (dicts, broken strings, LLMErrors)."""
    fake = llm.FakeClaude(script=list(answers), practice=practice)
    app.extensions["claude"] = fake
    return fake


def resume_answer(**changes):
    answer = {"headline": "Data analyst with 3 years in sales data.",
              "skills": [{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "Wrote SQL queries"}]},
                         {"name": "Power BI", "category": "tool", "evidence": [{"line": 7, "quote": "dashboards in Power BI"}]}],
              "roles": [{"title": "Data Analyst", "organization": "Kape Cloud Inc.", "start": "2023-01", "end": None,
                         "evidence": [{"line": 6, "quote": "Data Analyst, Kape Cloud Inc."}]}],
              "education": [{"degree": "BS Statistics", "school": "University of the Philippines Diliman", "year": 2021,
                             "evidence": [{"line": 14, "quote": "BS Statistics"}]}]}
    answer.update(changes)
    return answer


# ---------- Practice mode (no key): the whole loop for free ----------

def test_reading_a_resume_in_practice_mode(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    assert "Read the skills" in text(client.get(f"/resumes/{resume_id}"))
    response = read(client, resume_id)
    assert response.status_code == 302
    found = {s.canonical: s for s in skills(app, resume_id)}
    assert {"SQL", "PostgreSQL", "Python", "pandas", "Power BI", "Tableau", "Excel", "Git"} <= set(found)
    assert found["Power BI"].evidence[0] == {"line": 7, "quote": "Power BI", "found": True}
    document = doc(app, resume_id)
    assert document.read_status == "ready"
    # 2023-01 to now, and 2021-06 to 2022-12, worked out by code.
    assert document.experience_months >= 47 + 19
    page = words(client.get(f"/resumes/{resume_id}"))
    assert "Tools" in page and "Line 7" in page and "practice mode" in page and "of work, worked out from the dates of 2 jobs" in page
    run = last_run(app)
    assert run.practice and run.cost_micros == 0 and run.status == "done"


def test_reading_a_job_sorts_must_haves_and_nice_to_haves(app, user):
    client, _ = user
    job_id = add(client, "job", JOB)
    read(client, job_id)
    found = {s.canonical: s.importance for s in skills(app, job_id)}
    assert found["SQL"] == "must" and found["Tableau"] == "must"
    assert found["dbt"] == "nice" and found["Airflow"] == "nice"
    assert doc(app, job_id).profile["min_years"] == 2
    page = text(client.get(f"/jobs/{job_id}"))
    assert "Must-Haves" in page and "Nice to Have" in page and "2+ years" in page


# ---------- The three layers and the repair turn ----------

def test_a_made_up_quote_is_sent_back_and_fixed(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    bad = resume_answer(skills=[{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "expert in SQL"}]}])
    fake = use_claude(app, bad, resume_answer())
    read(client, resume_id)
    assert len(fake.calls) == 2
    repair = fake.calls[1]["messages"][-1]["content"]
    assert "is not in the document" in repair and "Fix them" in repair
    run = last_run(app)
    assert run.attempts == 2 and run.status == "done"
    assert [(i.layer, i.fixed) for i in run.issues] == [("grounding", True)]
    assert all(s.flag is None for s in skills(app, resume_id))


def test_the_right_words_on_the_wrong_line_are_moved_quietly(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    fake = use_claude(app, resume_answer(skills=[
        {"name": "Power BI", "category": "tool", "evidence": [{"line": 3, "quote": "dashboards in Power BI"}]}]))
    read(client, resume_id)
    assert len(fake.calls) == 1  # certain: no repair turn needed
    assert skills(app, resume_id)[0].evidence[0]["line"] == 7


def test_a_doubt_left_after_three_tries_becomes_a_flag(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    bad = resume_answer(skills=[{"name": "Kubernetes", "category": "tool", "evidence": [{"line": 9, "quote": "ran Kubernetes"}]},
                                {"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "Wrote SQL queries"}]}])
    fake = use_claude(app, bad)
    read(client, resume_id)
    assert len(fake.calls) == 3
    kube, sql = skills(app, resume_id)
    assert "not in the document" in kube.flag and kube.evidence[0]["found"] is False
    assert sql.flag is None
    assert doc(app, resume_id).read_status == "needs_review"
    assert "1 skill still had a doubt" in words(client.get(f"/resumes/{resume_id}"))


def test_broken_rules_are_found_by_pydantic(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    bad_role = resume_answer(roles=[{"title": "Analyst", "organization": None, "start": "2023-05", "end": "2022-01",
                                     "evidence": [{"line": 6, "quote": "Data Analyst"}]}])
    fake = use_claude(app, "{not json", bad_role, resume_answer())
    read(client, resume_id)
    assert len(fake.calls) == 3
    issues = last_run(app).issues
    assert issues[0].layer == "schema" and "not valid JSON" in issues[0].message
    assert issues[1].layer == "rules" and "ends (2022-01) before it starts (2023-05)" in issues[1].message


def test_a_job_in_the_future_is_a_problem():
    lines = [type("L", (), {"n": 6, "text": "Data Analyst, Kape Cloud Inc. | Jan 2023 - Present", "section": "experience"})()]
    profile = schema.ResumeProfile.model_validate(resume_answer(skills=[], education=[], roles=[
        {"title": "Data Analyst", "organization": None, "start": "2027-01", "end": None,
         "evidence": [{"line": 6, "quote": "Data Analyst"}]}]))
    problems = checks.review_resume(profile, lines, date(2026, 12, 1), {})
    assert any("starts in the future" in p.message for p in problems)


def test_twins_become_one_skill(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    use_claude(app, resume_answer(skills=[
        {"name": "Postgres", "category": "tool", "evidence": [{"line": 8, "quote": "PostgreSQL"}]},
        {"name": "PostgreSQL", "category": "tool", "evidence": [{"line": 16, "quote": "SQL"}]}]))
    read(client, resume_id)
    (only,) = skills(app, resume_id)
    assert only.canonical == "PostgreSQL" and len(only.evidence) == 2


def test_a_nice_to_have_is_never_a_must_have(app, user):
    client, _ = user
    job_id = add(client, "job", JOB)
    use_claude(app, {"title": "Data Analyst", "company": "GCash", "location": None, "seniority": "mid", "min_years": 2,
                     "skills": [{"name": "dbt", "category": "tool", "importance": "must",
                                 "evidence": [{"line": 16, "quote": "Experience with dbt"}]}]})
    read(client, job_id)
    assert skills(app, job_id)[0].importance == "nice"
    # Claude filled in the company the person left empty.
    assert doc(app, job_id).company == "GCash"


def test_no_skills_for_a_resume_full_of_them_is_a_problem(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    fake = use_claude(app, resume_answer(skills=[]), resume_answer())
    read(client, resume_id)
    assert "no skills were found, but the resume names" in fake.calls[1]["messages"][-1]["content"]


# ---------- When Claude can't answer ----------

def test_an_api_error_fails_the_read_with_a_plain_message(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    use_claude(app, llm.LLMError("overloaded", "Claude is very busy right now. Try again in a few minutes.", retry=True))
    read(client, resume_id)
    assert doc(app, resume_id).read_status == "failed"
    assert "Claude is very busy right now" in text(client.get(f"/resumes/{resume_id}"))


def test_a_refusal_is_read_before_the_answer(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    use_claude(app, ("refusal", "{}"))
    read(client, resume_id)
    run = last_run(app)
    assert run.status == "failed" and run.error_code == "refusal" and "declined" in run.error


# ---------- Money and limits ----------

def test_real_reads_are_paid_for_and_counted(app, user):
    client, _ = user
    app.config["USER_MATCHES_PER_DAY"] = 1
    resume_id = add(client, "resume", RESUME)
    use_claude(app, resume_answer())
    read(client, resume_id)
    with app.app_context():
        spent = db.session().scalars(select(UsageEntry)).all()
        assert len(spent) == 1 and spent[0].cost_micros > 0
    response = read(client, resume_id)
    assert "You can run 1 matches a day" in text(client.get(response.location))


def test_the_daily_cap_stops_everyone(app, user):
    client, _ = user
    app.config["DAILY_CAP_CENTS"] = 0
    resume_id = add(client, "resume", RESUME)
    use_claude(app, resume_answer())
    read(client, resume_id)
    assert doc(app, resume_id).read_status == "new"
    assert "today's spending limit" in text(client.get(f"/resumes/{resume_id}"))


def test_the_admin_is_held_only_by_the_cap(app, admin):
    client, _ = admin
    app.config["USER_MATCHES_PER_DAY"] = 0
    resume_id = add(client, "resume", RESUME)
    use_claude(app, resume_answer())
    read(client, resume_id)
    assert doc(app, resume_id).read_status == "ready"


def test_nobody_reads_another_persons_document(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    other = browser(app, make_user(app, "other", "Other Person"))
    assert read(other, resume_id).status_code == 404
    assert other.get(f"/documents/{resume_id}/read-status.json").status_code == 404


def test_the_status_address(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    assert client.get(f"/documents/{resume_id}/read-status.json").json == {"status": "new", "attempts": 0, "finished": True}


# ---------- Years of experience by code ----------

@pytest.mark.parametrize("roles, months", [
    ([{"start": "2021-06", "end": "2022-12"}], 19),
    ([{"start": "2020-01", "end": "2020-12"}, {"start": "2020-06", "end": "2021-05"}], 17),  # overlap counted once
    ([{"start": "2019-01", "end": "2019-06"}, {"start": "2021-01", "end": "2021-06"}], 12),  # a gap isn't work
    ([{"start": "2026-01", "end": None}], 12),
])
def test_experience_months(roles, months):
    assert checks.experience_months(roles, date(2026, 12, 1)) == months
