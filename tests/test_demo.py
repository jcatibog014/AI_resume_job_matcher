"""The demo: every page it can open shows an example, everything is marked Sample, and it costs nothing."""

from sqlalchemy import select

from swak import db
from swak.models import Document, Draft, EvalRun, Match, Run, Skill, UsageEntry

from .conftest import text, words

EMPTY_TITLES = ("Nothing to save yet", "No jobs yet.", "No Resumes Yet", "No Jobs Yet", "No Matches Yet", "No Runs Yet", "No test runs yet",
                "First, Add a Resume", "Add Another Job", "Search for a Job", "None caught yet")


def ids(app, user_id):
    with app.app_context():
        s = db.session()
        docs = s.scalars(select(Document).where(Document.user_id == user_id)).all()
        matches = s.scalars(select(Match).where(Match.user_id == user_id)).all()
        return {
            "resume": next(d.id for d in docs if d.role == "resume"),
            "job": next(d.id for d in docs if d.role == "job"),
            "matches": [m.id for m in matches],
            "run": s.scalar(select(Run.id).where(Run.user_id == user_id)),
            "eval": s.scalar(select(EvalRun.id).where(EvalRun.user_id == user_id)),
            "skill": s.scalar(select(Skill.id).join(Document).where(Document.user_id == user_id)),
            "draft": s.scalar(select(Draft.id).where(Draft.user_id == user_id, Draft.mode == "improve")),
        }


def test_every_page_of_the_demo_shows_an_example(app, demo):
    client, user_id = demo
    found = ids(app, user_id)
    pages = ["/home", "/resumes", f"/resumes/{found['resume']}", "/jobs", f"/jobs/{found['job']}", "/jobs/new",
             "/resumes/new", "/matches", "/matches/new", "/jobs/discover", "/jobs/compare", "/settings/account", "/settings/preferences", "/settings/browser-button", "/settings/developer", "/settings/usage", "/settings/danger", "/lab",
             "/lab/problems", "/lab/tests", f"/lab/tests/{found['eval']}", f"/lab/runs/{found['run']}",
             f"/skills/{found['skill']}/edit", "/builder", "/builder/improve", "/builder/create",
             f"/builder/{found['draft']}", f"/builder/{found['draft']}/print"] + [f"/matches/{m}" for m in found["matches"]]
    for page in pages:
        response = client.get(page)
        assert response.status_code == 200, page
        body = text(response)
        for title in EMPTY_TITLES:
            assert title not in body, (page, title)


def test_the_demo_has_its_story(app, demo):
    client, user_id = demo
    home = words(client.get("/home"))
    assert "Latest Matches" in home and "Bayad Pay" in home
    jobs = words(client.get("/jobs"))
    assert "Fit for" in jobs and "quick fit" in jobs and "Send to Swak" in jobs and "JobStreet" not in jobs  # source words, not sites
    found = ids(app, user_id)
    first = words(client.get(f"/matches/{found['matches'][0]}"))
    assert "Why This Score" in first and "Close the Gaps" in first and "Score History" in first
    assert "You changed A/B Testing to you have it" in first and "Sample" in first
    assert any("Your word" in words(client.get(f"/matches/{m}")) for m in found["matches"])
    builder_page = words(client.get("/builder"))
    assert "Your Drafts" in builder_page and "Junior BI Analyst" in builder_page and "Operations Coordinator" in builder_page
    assert "Practice Board" in words(client.get("/jobs/discover"))
    assert "Hire Wire tracker" in words(client.get("/settings/developer"))
    compare = words(client.get("/jobs/compare"))
    assert "in both" in compare
    lab = words(client.get("/lab"))
    assert "Fixed by a repair turn" in lab and "Sample" in lab
    tests = text(client.get("/lab/tests"))
    assert tests.count("Sample") >= 2 and "v2" in tests


def test_the_demo_costs_nothing_and_is_marked_sample(app, demo):
    _, user_id = demo
    with app.app_context():
        s = db.session()
        assert s.scalars(select(UsageEntry)).first() is None
        assert all(d.sample for d in s.scalars(select(Document).where(Document.user_id == user_id)))
        assert all(r.sample and not r.practice and r.cost_micros == 0 for r in s.scalars(select(Run)))
        assert all(m.sample for m in s.scalars(select(Match)))


def test_sample_documents_and_matches_hide_their_paid_buttons(app, demo):
    client, user_id = demo
    found = ids(app, user_id)
    resume = text(client.get(f"/resumes/{found['resume']}"))
    assert "Read again" not in resume and "Sample skills, made for the demo" in resume
    match_page = text(client.get(f"/matches/{found['matches'][0]}"))
    assert "Match again" not in match_page and "Write it again" not in match_page


def test_a_demo_can_still_run_its_own_match(app, demo):
    from .conftest import post
    from .samples import JOB
    client, user_id = demo
    found = ids(app, user_id)
    job_id = int(post(client, "/jobs/new", {"text": JOB}).location.rsplit("/", 1)[1])
    response = post(client, "/matches/new", {"resume": found["resume"], "job": job_id})
    with app.app_context():
        new = db.session().scalar(select(Match).where(Match.job_id == job_id))
    assert response.location.endswith(f"/matches/{new.id}") and new.status == "ready" and not new.sample
