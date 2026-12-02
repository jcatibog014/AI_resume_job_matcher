"""The Quality Lab (runs, problems, the test set) and the Admin page."""

from sqlalchemy import select

from swak import db, evals, runs
from swak.models import EvalRun, Run

from .conftest import browser, make_user, post, text, words
from .samples import RESUME


def test_only_the_admin_and_the_demo_see_the_lab(app, user, admin, demo):
    client, _ = user
    assert client.get("/lab").status_code == 404 and client.get("/admin").status_code == 404
    assert "Quality Lab" not in text(client.get("/home"))
    admin_client, _ = admin
    assert admin_client.get("/lab").status_code == 200 and admin_client.get("/admin").status_code == 200
    demo_client, _ = demo
    assert demo_client.get("/lab").status_code == 200 and demo_client.get("/admin").status_code == 404


def test_the_admin_sees_every_run_but_details_only_of_their_own(app, user, admin):
    client, _ = user
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    post(client, f"/documents/{resume_id}/read")
    with app.app_context():
        run_id = db.session().scalar(select(Run.id))
    admin_client, _ = admin
    page = text(admin_client.get("/lab"))
    assert f"Reading #{run_id}" in page and f"/lab/runs/{run_id}" not in page
    assert admin_client.get(f"/lab/runs/{run_id}").status_code == 404


def test_a_run_page_shows_each_try(app, admin):
    from swak import llm
    client, _ = admin
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    bad = {"headline": "x", "skills": [{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "made up words"}]}],
           "roles": [], "education": []}
    good = dict(bad, skills=[{"name": "SQL", "category": "hard", "evidence": [{"line": 8, "quote": "Wrote SQL queries"}]}])
    app.extensions["claude"] = llm.FakeClaude(script=[bad, good], practice=False)
    post(client, f"/documents/{resume_id}/read")
    with app.app_context():
        run_id = db.session().scalar(select(Run.id))
    page = words(client.get(f"/lab/runs/{run_id}"))
    assert "Try 1" in page and "Fixed later" in page and "Try 2 Passed every check." in page
    problems = words(client.get("/lab/problems"))
    assert "skills.#.evidence.#.quote" in problems and "Latest of yours" in problems


def test_the_test_set_in_practice_mode(app, admin):
    client, _ = admin
    response = post(client, "/lab/tests", {"prompt_version": "v1", "model": "claude-opus-5-5"})
    with app.app_context():
        found = db.session().scalar(select(EvalRun))
    assert response.location.endswith(f"/lab/tests/{found.id}")
    assert found.status == "done" and found.practice and len(found.results) == len(evals.CASES)
    assert found.summary["made_up"] == 0 and found.summary["grounding"] == 1.0
    page = words(client.get(f"/lab/tests/{found.id}"))
    assert "Data analyst to data analyst" in page and "Average" in page
    assert "Practice" in text(client.get("/lab/tests"))


def test_the_test_set_compares_prompt_versions(app, admin):
    client, _ = admin
    assert runs.prompt_versions() == ["v1", "v2"]
    post(client, "/lab/tests", {"prompt_version": "v2", "model": "claude-sonnet-5-5"})
    with app.app_context():
        found = db.session().scalar(select(EvalRun))
    assert (found.prompt_version, found.model) == ("v2", "claude-sonnet-5-5")
    assert "Choose a prompt version" in text(client.get(post(client, "/lab/tests", {"prompt_version": "v9", "model": "claude-opus-5-5"}).location))


def test_with_a_real_key_only_the_admin_runs_the_test_set(app, demo):
    from swak import llm
    app.extensions["claude"] = llm.FakeClaude(practice=False)
    client, _ = demo
    assert post(client, "/lab/tests", {"prompt_version": "v1", "model": "claude-opus-5-5"}).status_code == 403
    assert "Only the admin can run the test set" in text(client.get("/lab/tests"))


def test_scoring_a_case():
    case = evals.Case("x", "X", "", "", resume_skills=["SQL", "Python"], job_must=["SQL"], job_nice=["dbt"],
                      fits={"SQL": "have", "dbt": ("missing", "related")}, band=(50, 90), not_had=["dbt"])
    good = {"resume_skills": ["SQL", "Python"], "job_skills": {"SQL": "must", "dbt": "nice"},
            "fits": {"SQL": "have", "dbt": "related"}, "score": 80, "attempts": 3, "quotes": [True, True],
            "first_try": True, "problems_left": 0}
    result = evals.score(case, good)
    assert (result["found"], result["fits"], result["in_band"], result["made_up"], result["passed"]) == (1.0, 1.0, True, 0, True)
    bad = dict(good, fits={"SQL": "have", "dbt": "have"}, score=95, quotes=[True, False])
    result = evals.score(case, bad)
    assert (result["fits"], result["in_band"], result["made_up"], result["grounding"], result["passed"]) == (0.5, False, 1, 0.5, False)
    assert evals.score(case, {"error": "boom", "attempts": 1})["passed"] is False


def test_the_admin_page_and_choosing_the_model(app, admin):
    client, _ = admin
    make_user(app, "bea", "Bea")
    page = words(client.get("/admin"))
    assert "Accounts" in page and "bea" in page and "Claude for Everyone" in page
    post(client, "/admin", {"model": "claude-sonnet-5-5", "prompt_version": "v2"})
    with app.app_context():
        s = db.session()
        assert (runs.current_model(s), runs.current_prompt(s)) == ("claude-sonnet-5-5", "v2")
    response = post(client, "/admin", {"model": "gpt-9", "prompt_version": "v1"})
    assert "Choose a model and a prompt" in text(client.get(response.location))
    other = browser(app, make_user(app, "carl", "Carl"))
    assert post(other, "/admin", {"model": "claude-haiku-5-5", "prompt_version": "v1"}).status_code == 404


def test_try_claude_refuses_without_a_key(app):
    result = app.test_cli_runner().invoke(args=["try-claude"])
    assert result.exit_code != 0 and "There is no ANTHROPIC_API_KEY" in result.output


def test_try_claude_with_a_scripted_claude(app):
    from swak import llm, practice
    app.extensions["claude"] = llm.FakeClaude(script=[lambda m, shape: practice.answer(shape, m)], practice=False)
    result = app.test_cli_runner().invoke(args=["try-claude", "--case", "choice"])
    assert result.exit_code == 0, result.output
    assert "Score 100 (expected 85 to 100)" in result.output and "covered  Power BI" in result.output
