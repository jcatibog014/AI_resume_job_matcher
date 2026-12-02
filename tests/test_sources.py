"""Job sources: import from a link (safely), the Send to Swak button, Find Jobs with its cache and Quick fit."""
import json

import pytest
from sqlalchemy import select

from swak import db, job_links, job_search
from swak.models import Document, Match, SearchCache

from .conftest import post, text, words
from .samples import JOB, RESUME

JOB_PAGE = """<html><head><title>Data Analyst | GCash | JobStreet</title>
<script type="application/ld+json">{"@context": "https://schema.org", "@graph": [{"@type": "Organization", "name": "x"},
 {"@type": "JobPosting", "title": "Data Analyst", "hiringOrganization": {"name": "GCash"},
  "jobLocation": {"address": {"addressLocality": "Taguig", "addressRegion": "Metro Manila"}},
  "description": "<p>We want a data analyst.</p><h3>Requirements</h3><ul><li>2+ years of SQL and Python</li><li>Tableau or Power BI dashboards</li><li>Good communication skills with product teams</li></ul>"}]}</script>
</head><body><nav>Menu</nav><main>ignored</main></body></html>"""
PLAIN_PAGE = """<html><head><title>Junior Analyst</title></head><body><nav>Home Jobs</nav><main>
<h1>Junior Analyst</h1><h2>Requirements</h2><ul><li>Excel and SQL for weekly reports</li><li>Clear writing</li>
<li>One year of work in any office, with data entry and reports for the team every week</li></ul></main></body></html>"""


class FakeResponse:
    def __init__(self, body="", status=200, content_type="text/html; charset=utf-8", location=None):
        self.body, self.status_code, self.encoding = body.encode(), status, "utf-8"
        self.headers = {"Content-Type": content_type, **({"Location": location} if location else {})}

    def iter_content(self, size):
        yield self.body

    def close(self):
        pass


def use_web(app, pages, address="104.18.1.1"):
    """Answer job-link fetches from a dict {url: FakeResponse}, every host on a public address."""
    seen = []

    def get(url, **kwargs):
        seen.append(url)
        return pages[url]
    app.extensions["http_get"] = get
    app.extensions["resolver"] = lambda host, port: {address}
    return seen


def the_job(app):
    with app.app_context():
        return db.session().scalar(select(Document).where(Document.role == "job"))


# ---------- Import from a link ----------

def test_importing_a_job_page_with_job_details(app, user):
    client, _ = user
    use_web(app, {"https://www.jobstreet.com.ph/job/123": FakeResponse(JOB_PAGE)})
    response = post(client, "/jobs/import", {"link": "https://www.jobstreet.com.ph/job/123"})
    job = the_job(app)
    assert response.location.endswith(f"/jobs/{job.id}")
    assert (job.title, job.company, job.location, job.source_kind, job.source_name) == (
        "Data Analyst", "GCash", "Taguig, Metro Manila", "link", "JobStreet")
    page = words(client.get(response.location))
    assert "Imported from JobStreet, using its job details" in page and "2+ years of SQL and Python" in page


def test_a_page_without_job_details_uses_its_main_text(app, user):
    client, _ = user
    use_web(app, {"https://careers.example.com/jr": FakeResponse(PLAIN_PAGE)})
    post(client, "/jobs/import", {"link": "https://careers.example.com/jr"})
    job = the_job(app)
    assert job.title == "Junior Analyst" and job.source_name == "careers.example.com"
    with app.app_context():
        lines = [line.text for line in db.session().get(Document, job.id).lines]
    assert "Excel and SQL for weekly reports" in lines and "Home Jobs" not in " ".join(lines)


def test_redirects_are_followed_and_checked_again(app, user):
    client, _ = user
    seen = use_web(app, {"https://short.example/j": FakeResponse(status=302, location="https://www.jobstreet.com.ph/job/123"),
                         "https://www.jobstreet.com.ph/job/123": FakeResponse(JOB_PAGE)})
    post(client, "/jobs/import", {"link": "https://short.example/j"})
    assert seen == ["https://short.example/j", "https://www.jobstreet.com.ph/job/123"]
    assert the_job(app).url == "https://short.example/j"


@pytest.mark.parametrize("address", ["10.0.0.5", "127.0.0.1", "169.254.169.254", "192.168.1.1"])
def test_private_addresses_are_never_fetched(app, user, address):
    client, _ = user
    seen = use_web(app, {}, address=address)
    response = post(client, "/jobs/import", {"link": "https://inside.example/admin"})
    assert seen == [] and the_job(app) is None
    assert "private network" in text(client.get(response.location))


def test_linkedin_says_no_and_the_page_explains(app, user):
    client, _ = user
    use_web(app, {"https://www.linkedin.com/jobs/view/1": FakeResponse("", status=999)})
    response = post(client, "/jobs/import", {"link": "https://www.linkedin.com/jobs/view/1"})
    assert response.location.endswith("/jobs/new?link=https://www.linkedin.com/jobs/view/1#import")
    page = text(client.get(response.location))
    assert "use the Send to Swak button there" in page and 'value="https://www.linkedin.com/jobs/view/1"' in page


def test_the_same_link_twice_opens_the_saved_job(app, user):
    client, _ = user
    use_web(app, {"https://www.jobstreet.com.ph/job/123": FakeResponse(JOB_PAGE)})
    post(client, "/jobs/import", {"link": "https://www.jobstreet.com.ph/job/123"})
    second = post(client, "/jobs/import", {"link": "https://www.jobstreet.com.ph/job/123"})
    assert second.location.endswith(f"/jobs/{the_job(app).id}")


def test_imports_are_limited_per_hour(app, user, monkeypatch):
    client, _ = user
    monkeypatch.setattr(job_links, "HOURLY_LIMIT", 1)
    use_web(app, {"https://a.example/1": FakeResponse(PLAIN_PAGE), "https://a.example/2": FakeResponse(PLAIN_PAGE)})
    post(client, "/jobs/import", {"link": "https://a.example/1"})
    response = post(client, "/jobs/import", {"link": "https://a.example/2"})
    assert "You can import 1 links an hour" in text(client.get(response.location))


# ---------- Send to Swak ----------

def test_the_button_is_in_settings_and_points_here(app, user):
    client, _ = user
    page = text(client.get("/settings/browser-button"))
    assert "The Send to Swak Button" in page and 'href="javascript:' in page
    assert "http://localhost/jobs/receive#" in page
    assert "Send From LinkedIn or JobStreet" in text(client.get("/jobs/new"))


def test_the_receive_page_waits_for_a_login(client):
    page = text(client.get("/jobs/receive"))
    assert "A Job Is Waiting" in page and "data-receive" in page and "/login?next=/jobs/receive" in page


def test_a_job_sent_by_the_button_is_saved_with_its_site(app, user):
    client, _ = user
    assert "data-receive-form" in text(client.get("/jobs/receive"))
    post(client, "/jobs/new", {"source": "bookmark", "title": "Data Analyst", "url": "https://www.linkedin.com/jobs/view/42",
                               "text": JOB})
    job = the_job(app)
    assert (job.source_kind, job.source_name, job.url) == ("bookmark", "LinkedIn", "https://www.linkedin.com/jobs/view/42")
    assert "Send to Swak" in text(client.get("/jobs"))


# ---------- Find Jobs ----------

REMOTIVE = {"jobs": [
    {"id": 1, "title": "Remote Data Analyst", "company_name": "Ani Agritech", "candidate_required_location": "Asia",
     "url": "https://remotive.com/remote-jobs/data/1", "publication_date": "2026-11-28T10:00:00",
     "description": "<p>We need a data analyst.</p><ul><li>SQL and Python every day</li><li>Looker dashboards</li>"
                    "<li>Clear communication with farmers and the team</li><li>Two years of work with data</li></ul>"},
    {"id": 2, "title": "BI Developer", "company_name": "Bayad Pay", "candidate_required_location": "Worldwide",
     "url": "https://remotive.com/remote-jobs/data/2", "publication_date": "2026-11-27",
     "description": "<p>Power BI, DAX and SQL Server. Excel for finance reports, and Python for small scripts every week.</p>"}]}


class JsonResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def remotive(monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs.get("params"))
        return JsonResponse(REMOTIVE)
    monkeypatch.setattr(job_search, "http_get", get)
    return calls


def read_resume(client):
    resume_id = int(post(client, "/resumes/new", {"text": RESUME}).location.rsplit("/", 1)[1])
    post(client, f"/documents/{resume_id}/read")
    return resume_id


def test_searching_shows_results_with_a_quick_fit(app, user, remotive):
    client, _ = user
    read_resume(client)
    page = words(client.get("/jobs/discover?q=data+analyst"))
    assert "Remote Data Analyst" in page and "Ani Agritech" in page and "Remotive 2" in page
    assert "Quick fit 3 of 5" in page  # SQL, Python and dashboards yes; Looker and communication no
    assert remotive == [{"search": "data analyst", "limit": 20}]


def test_a_search_is_kept_for_twelve_hours(app, user, remotive):
    client, _ = user
    client.get("/jobs/discover?q=Data  Analyst")
    page = words(client.get("/jobs/discover?q=data+analyst"))
    assert len(remotive) == 1 and "from the last 12 hours" in page
    with app.app_context():
        assert db.session().get(SearchCache, "remotive:data analyst:") is not None


def test_saving_a_result_and_matching_it(app, user, remotive):
    client, _ = user
    resume_id = read_resume(client)
    client.get("/jobs/discover?q=data+analyst")
    response = post(client, "/jobs/discover/save", {"provider": "remotive", "id": "remotive-1", "q": "data analyst",
                                           "location": "", "resume": resume_id, "then": "match"})
    job = the_job(app)
    assert (job.title, job.source_kind, job.source_name, job.company) == ("Remote Data Analyst", "search", "Remotive", "Ani Agritech")
    with app.app_context():
        found = db.session().scalar(select(Match))
    assert response.location.endswith(f"/matches/{found.id}") and found.status == "ready"


def test_jooble_is_searched_with_a_key(app, user, remotive, monkeypatch):
    client, _ = user
    app.config["JOOBLE_API_KEY"] = "test-key"
    sent = []

    def post_json(url, **kwargs):
        sent.append((url, kwargs.get("json")))
        return JsonResponse({"jobs": [{"id": 9, "title": "<b>Data</b> Analyst", "company": "Maya", "location": "Pasig",
                                       "link": "https://jooble.org/desc/9", "snippet": "SQL and Excel.", "updated": "2026-11-30"}]})
    monkeypatch.setattr(job_search, "http_post", post_json)
    page = words(client.get("/jobs/discover?q=data+analyst&location=Pasig"))
    assert sent == [("https://jooble.org/api/test-key", {"keywords": "data analyst", "location": "Pasig"})]
    assert "Jooble 1" in page and "Only a short snippet" in page
    # A snippet is too short to be a job description.
    response = post(client, "/jobs/discover/save", {"provider": "jooble", "id": "jooble-9", "q": "data analyst", "location": "Pasig"})
    assert "too short to match" in text(client.get(response.location))


def test_a_provider_that_fails_says_so(app, user, monkeypatch):
    client, _ = user

    def broken(url, **kwargs):
        raise job_search.requests.ConnectionError("down")
    monkeypatch.setattr(job_search, "http_get", broken)
    assert "Remotive didn't answer" in text(client.get("/jobs/discover?q=analyst"))


def test_the_demo_has_a_practice_board(demo, remotive):
    client, _ = demo
    page = words(client.get("/jobs/discover?q=analyst"))
    assert "Practice Board" in page and "Kape Cloud" in page


def test_quick_fit():
    fit = job_search.quick_fit("We need SQL, Tableau and Python.", ["PostgreSQL", "SQL", "Python"])
    assert fit == {"have": ["SQL", "Python"], "missing": ["Tableau"], "percent": 67}
    assert job_search.quick_fit("Be kind.", ["SQL"])["percent"] is None


def test_the_job_page_parser():
    found = job_links.read_posting(JOB_PAGE, "https://www.jobstreet.com.ph/job/123")
    assert found["structured"] and "• 2+ years of SQL and Python" in found["text"]
    assert json.loads(json.dumps(found))  # plain data
