"""Find Jobs: search free job APIs, and a free Quick fit for every result.

LinkedIn and JobStreet have no public job search API, so Swak searches:

- **Remotive** (remote jobs, no key): `GET https://remotive.com/api/remote-jobs?search=...`.
  Remotive asks people not to call it often, so every search is CACHED for 12
  hours (SearchCache), and each account may search 20 times an hour.
- **Jooble** (many countries, the Philippines included), with a free key in
  `JOOBLE_API_KEY`: `POST https://jooble.org/api/<key>` with {"keywords", "location"}.
  Jooble gives a short snippet, not the whole post: saving one keeps the snippet,
  and the job page suggests importing the full post from its link.
- **Practice board**: a few built-in sample jobs, for the demo (no internet needed).

Each result gets a **Quick fit**: the catalog skills named in the result's text,
compared by name with the chosen resume's skills. It is free and instant, and
the page calls it a guess; "Save and match" runs the real match.
"""
from datetime import timedelta

import requests

from . import skills_catalog
from .job_links import text_of
from .models import SearchCache

CACHE_FOR = timedelta(hours=12)
HOURLY_LIMIT = 20
TIMEOUT = 12
RESULTS = 20
HEADERS = {"User-Agent": "Swak/1.0 (resume and job matcher)", "Accept": "application/json"}


class SearchProblem(Exception):
    """A provider couldn't search. The message is for people."""


def http_get(url, **kwargs):
    return requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kwargs)


def http_post(url, **kwargs):
    return requests.post(url, headers=HEADERS, timeout=TIMEOUT, **kwargs)


# ---------- Providers: each returns a list of results ----------
# A result: {"id", "title", "company", "location", "url", "posted", "text", "snippet_only"}

def remotive(query, location, app):
    try:
        response = http_get("https://remotive.com/api/remote-jobs", params={"search": query, "limit": RESULTS})
        response.raise_for_status()
        jobs = response.json().get("jobs", [])
    except (requests.RequestException, ValueError, AttributeError) as error:
        raise SearchProblem("Remotive didn't answer. Try again in a little while.") from error
    return [{"id": f"remotive-{job.get('id')}", "title": str(job.get("title") or "")[:160],
             "company": str(job.get("company_name") or "")[:120],
             "location": ("Remote, " + str(job.get("candidate_required_location") or "anywhere"))[:120],
             "url": str(job.get("url") or "")[:500], "posted": str(job.get("publication_date") or "")[:10],
             "text": text_of(job.get("description") or "", 20_000), "snippet_only": False}
            for job in jobs[:RESULTS] if job.get("title")]


def jooble(query, location, app):
    key = app.config.get("JOOBLE_API_KEY")
    try:
        response = http_post(f"https://jooble.org/api/{key}", json={"keywords": query, "location": location or ""})
        response.raise_for_status()
        jobs = response.json().get("jobs", [])
    except (requests.RequestException, ValueError, AttributeError) as error:
        raise SearchProblem("Jooble didn't answer. Try again in a little while.") from error
    return [{"id": f"jooble-{job.get('id')}", "title": text_of(job.get("title") or "", 160),
             "company": str(job.get("company") or "")[:120], "location": str(job.get("location") or "")[:120],
             "url": str(job.get("link") or "")[:500], "posted": str(job.get("updated") or "")[:10],
             "text": text_of(job.get("snippet") or "", 5_000), "snippet_only": True}
            for job in jobs[:RESULTS] if job.get("title")]


PRACTICE_JOBS = [
    ("Data Analyst", "Kape Cloud", "Makati (Hybrid)",
     "Data Analyst\nRequirements\n• 2+ years with SQL and Excel\n• Dashboards in Power BI or Tableau\n• Python is a plus\n"
     "• Clear communication with sales and finance teams"),
    ("Junior Business Intelligence Analyst", "Lakbay Travel", "Cebu City",
     "Junior BI Analyst\nRequirements\n• SQL and Power BI\n• Excel with pivot tables\n• Attention to detail\n"
     "Nice to have\n• DAX and Power Query"),
    ("Analytics Engineer", "Bayad Pay", "Taguig (Onsite)",
     "Analytics Engineer\nRequirements\n• 3+ years of SQL and Python\n• dbt and Airflow\n• Git\nNice to have\n• BigQuery"),
    ("Marketing Data Specialist", "Sari-Sari Store Co.", "Remote, Philippines",
     "Marketing Data Specialist\nRequirements\n• Google Analytics and Excel\n• A/B testing of emails and ads\n"
     "• Looker Studio dashboards\n• Communication"),
    ("Operations Reporting Analyst", "Hatid Logistics", "Pasig",
     "Operations Reporting Analyst\nRequirements\n• Excel and Google Sheets\n• SQL\n• Logistics or supply chain\n"
     "Nice to have\n• Power BI"),
    ("Data Scientist", "Ani Agritech", "Remote, Asia",
     "Data Scientist\nRequirements\n• Python, pandas and scikit-learn\n• Statistics and machine learning\n"
     "• SQL\nNice to have\n• Spark"),
]


def practice_board(query, location, app):
    words = [w for w in query.lower().split() if len(w) > 1]
    found = []
    for i, (title, company, place, text) in enumerate(PRACTICE_JOBS):
        if words and not any(w in (title + " " + text).lower() for w in words):
            continue
        found.append({"id": f"practice-{i}", "title": title, "company": company, "location": place,
                      "url": "", "posted": "", "text": text, "snippet_only": False})
    return found


PROVIDERS = {"remotive": ("Remotive", remotive), "jooble": ("Jooble", jooble), "practice": ("Practice Board", practice_board)}


def available(app, user):
    """The providers this account can search, in order."""
    names = []
    if user.is_demo:
        names.append("practice")
    if app.config.get("JOOBLE_API_KEY"):
        names.append("jooble")
    names.append("remotive")
    return names


# ---------- Searching, with the cache ----------

def cache_key(provider, query, location):
    return f"{provider}:{' '.join(query.lower().split())}:{' '.join((location or '').lower().split())}"[:200]


def search(s, app, provider, query, location, moment):
    """(results, from_cache) for one provider. The practice board is never cached (it's in the code)."""
    label, function = PROVIDERS[provider]
    if provider == "practice":
        return function(query, location, app), False
    key = cache_key(provider, query, location)
    row = s.get(SearchCache, key)
    if row is not None and row.fetched_at > moment - CACHE_FOR:
        return row.results, True
    results = function(query, location, app)
    if row is None:
        s.add(SearchCache(key=key, results=results, fetched_at=moment))
    else:
        row.results, row.fetched_at = results, moment
    return results, False


def cached(s, provider, query, location):
    """The results of a search done before (to save one of them), or []."""
    if provider == "practice":
        return practice_board(query, location, None)
    row = s.get(SearchCache, cache_key(provider, query, location))
    return row.results if row is not None else []


def purge(s, moment):
    from sqlalchemy import delete
    return s.execute(delete(SearchCache).where(SearchCache.fetched_at < moment - CACHE_FOR)).rowcount


# ---------- Quick fit ----------

def quick_fit(text, resume_skills):
    """{"have": [...], "missing": [...], "percent"}: catalog skills in the job text vs the resume's skills, by name."""
    asked = [name for name, _ in skills_catalog.find_in(text)]
    mine = {skills_catalog.key(skill) for skill in resume_skills}
    have = [name for name in asked if skills_catalog.key(name) in mine]
    missing = [name for name in asked if skills_catalog.key(name) not in mine]
    percent = round(100 * len(have) / len(asked)) if asked else None
    return {"have": have, "missing": missing, "percent": percent}


