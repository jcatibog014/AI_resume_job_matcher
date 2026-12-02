"""One resume, many jobs (ranking and Compare) and the Swak API."""
import re

from sqlalchemy import select

from swak import api, db
from swak.models import ApiKey, Document, Match

from .conftest import browser, make_user, post, text, words
from .samples import JOB, RESUME

BI_JOB = """Junior BI Analyst
Requirements
- SQL and Power BI every day
- Excel with pivot tables
Nice to have
- DAX and Power Query for the finance team's reports
"""


def add(client, role, body, **data):
    return int(post(client, f"/{role}s/new", {"text": body, **data}).location.rsplit("/", 1)[1])


# ---------- Ranking ----------

def test_jobs_are_ranked_for_a_resume(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    post(client, f"/documents/{resume_id}/read")
    data_job = add(client, "job", JOB)
    bi_job = add(client, "job", BI_JOB)
    post(client, "/matches/new", {"resume": resume_id, "job": data_job})
    page = text(client.get("/jobs"))
    assert "Fit for" in page and "quick fit" in page
    # The BI job has no match yet: a quick guess. The data job has its real score.
    with app.app_context():
        score = db.session().scalar(select(Match.score))
    assert f"<strong>{score}</strong>" in page
    rows = re.findall(r'href="/jobs/(\d+)"', page)
    assert set(map(int, rows[:2])) == {data_job, bi_job}


def test_a_new_account_sees_a_plain_list(user):
    client, _ = user
    add(client, "job", JOB)
    page = text(client.get("/jobs"))
    assert "Fit for" not in page and "Data Analyst" in page


# ---------- Compare ----------

def test_compare_two_jobs_skill_by_skill(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    post(client, f"/documents/{resume_id}/read")
    a, b = add(client, "job", JOB), add(client, "job", BI_JOB)
    unread = words(client.get(f"/jobs/compare?a={a}&b={b}&resume={resume_id}"))
    assert "Read Their Skills First" in unread
    post(client, f"/documents/{a}/read")
    post(client, f"/documents/{b}/read")
    page = words(client.get(f"/jobs/compare?a={a}&b={b}&resume={resume_id}"))
    assert "SQL Must Must Have" in page
    assert "DAX - Nice Related" in page  # same catalog family as Power BI
    assert "in both" in page and "only in A" in page


def test_compare_needs_two_jobs(user):
    client, _ = user
    assert "Add Another Job" in text(client.get("/jobs/compare"))


# ---------- API keys in Settings ----------

def make_key(client):
    post(client, "/settings", {"action": "api_key_new", "key_name": "Job tracker"})
    page = text(client.get("/settings/developer"))
    return re.search(r'value="(swak_[\w-]+)"', page).group(1)


def test_a_key_is_shown_once_and_kept_only_as_a_hash(app, user):
    client, user_id = user
    key = make_key(client)
    assert key not in text(client.get("/settings/developer"))  # gone after the first look
    with app.app_context():
        row = db.session().scalar(select(ApiKey))
        assert row.user_id == user_id and row.key_hash == api.hash_key(key) and row.prefix == key[:11]
    assert "Job tracker" in text(client.get("/settings/developer"))
    post(client, "/settings", {"action": "api_key_delete", "key_id": row.id})
    with app.app_context():
        assert db.session().scalar(select(ApiKey)) is None


# ---------- The API ----------

def call(client, method, url, key, **kwargs):
    return client.open(url, method=method, headers={"Authorization": f"Bearer {key}"}, **kwargs)


def test_no_key_or_a_wrong_key_is_refused(app, user):
    client, _ = user
    assert client.get("/api/v1/resumes").status_code == 401  # a logged-in browser is not a key
    response = call(browser(app), "GET", "/api/v1/resumes", "swak_wrong")
    assert response.status_code == 401 and "Send a Swak API key" in response.json["error"]


def test_listing_resumes(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME, title="Data resume")
    key = make_key(client)
    response = call(browser(app), "GET", "/api/v1/resumes", key)
    assert response.json["resumes"] == [{"id": resume_id, "title": "Data resume", "read": False, "words": 121,
                                         "added": response.json["resumes"][0]["added"]}]


def test_a_match_from_start_to_finish(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    key = make_key(client)
    outside = browser(app)  # no cookie, no form secret: only the key
    started = call(outside, "POST", "/api/v1/matches", key,
                   json={"resume_id": resume_id, "job_text": JOB, "company": "GCash"})
    assert started.status_code == 202 and started.json["url"].endswith(f"/api/v1/matches/{started.json['id']}")
    result = call(outside, "GET", f"/api/v1/matches/{started.json['id']}", key).json
    assert result["status"] == "ready" and result["job"]["company"] == "GCash"
    assert result["score"] == round(100 * result["breakdown"]["earned"] / result["breakdown"]["possible"]) - result["breakdown"]["penalty"]
    sql = next(s for s in result["skills"] if s["skill"] == "SQL")
    assert sql["fit"] == "have" and sql["job_evidence"] and sql["resume_evidence"][0]["line"] == 8
    assert "PostgreSQL" in result["extra_strengths"]
    with app.app_context():
        assert db.session().scalar(select(Document).where(Document.role == "job")).source_kind == "api"


def test_resume_text_and_bad_requests(app, user):
    client, _ = user
    key = make_key(client)
    outside = browser(app)
    assert call(outside, "POST", "/api/v1/matches", key, data="nope").json["error"].startswith("Send JSON")
    assert "resume_id" in call(outside, "POST", "/api/v1/matches", key, json={"job_text": JOB}).json["error"]
    short = call(outside, "POST", "/api/v1/matches", key, json={"resume_text": "SQL", "job_text": JOB})
    assert short.status_code == 400 and "too short to be a resume" in short.json["error"]
    good = call(outside, "POST", "/api/v1/matches", key, json={"resume_text": RESUME, "job_text": JOB})
    assert good.status_code == 202


def test_another_accounts_things_are_not_found(app, user):
    client, _ = user
    resume_id = add(client, "resume", RESUME)
    other_client = browser(app, make_user(app, "other", "Other Person"))
    other_key = make_key(other_client)
    outside = browser(app)
    response = call(outside, "POST", "/api/v1/matches", other_key, json={"resume_id": resume_id, "job_text": JOB})
    assert response.status_code == 404
    post(client, "/matches/new", {"resume": resume_id, "job": add(client, "job", JOB)})
    with app.app_context():
        match_id = db.session().scalar(select(Match.id))
    assert call(outside, "GET", f"/api/v1/matches/{match_id}", other_key).status_code == 404


def test_keys_have_an_hourly_limit(app, user, monkeypatch):
    client, _ = user
    monkeypatch.setattr(api, "REQUESTS_PER_HOUR", 2)
    key = make_key(client)
    outside = browser(app)
    assert [call(outside, "GET", "/api/v1/resumes", key).status_code for _ in range(3)] == [200, 200, 429]


def test_the_api_guide(user):
    client, _ = user
    page = text(client.get("/settings/developer"))
    assert "POST /api/v1/matches" in page and "http://localhost/api/v1/resumes" in page
