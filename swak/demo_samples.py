"""The demo's samples: Bea Santos's resumes, her saved jobs, matches, reviews and Lab runs.

Honest on purpose. Every skill, fit and tip here is a SAMPLE made for the demo,
never presented as Claude's: the documents, matches and runs are marked
`sample`, so every page says "Sample", they cost nothing and write no spending
rows. But they go through the REAL code: the readings, the matches, the
judgements and the advice run through runs.ask_and_check with a scripted
FakeClaude (`sample_answer`), so the checks, the repair turns, the score
formula and the Lab's numbers are all the app's own. Where the practice reader
would be too plain, a few judgements and tips are written by hand (HAND_FITS,
HAND_TIPS), each quoting Bea's real resume lines (the checks still look them up).

Each Try Demo click builds all of this (it takes well under a second).
"""
import hashlib
import secrets
import time
from datetime import timedelta

from flask import current_app

from . import documents, evals, extract, llm, match, parsing, practice, practice_advice, practice_match, review, runs
from .models import ApiKey, EvalRun, Match

DATA_RESUME = """BEA SANTOS
Pasig City, Metro Manila | bea.santos@example.com | 0917 555 0142
PROFILE
Junior data analyst who turns messy sales data into clear weekly reports for busy managers.
EXPERIENCE
Junior Data Analyst, Kape Cloud Coffee Subscriptions | Mar 2024 - Present
• Built weekly sales dashboards in Power BI for the sales and finance teams
• Wrote SQL queries in PostgreSQL to clean and join subscription data
• Automated a monthly churn report with Python and pandas, saving 5 hours a month
• Presented the numbers to the managers every Monday
Operations Assistant, Lakbay Travel | Jun 2022 - Feb 2024
• Kept the bookings tracker in Excel with pivot tables and XLOOKUP
• Answered customer emails and chat messages during peak season
• Trained two new assistants on the bookings tracker
EDUCATION
BS Statistics, Polytechnic University of the Philippines, 2022
CERTIFICATIONS
Google Data Analytics Certificate, 2023
SKILLS
SQL, Python, pandas, Excel, Power BI, Google Sheets, Git
LANGUAGES
English and Filipino
"""

MARKETING_RESUME = """BEA SANTOS
Pasig City | bea.santos@example.com
PROFILE
Analyst who helps marketing teams see which campaigns work.
EXPERIENCE
Junior Data Analyst, Kape Cloud Coffee Subscriptions | Mar 2024 - Present
• Tracked email and Meta Ads campaigns in Google Analytics and Looker Studio
• Ran A/B tests on subscription emails with the marketing team
• Wrote SQL queries to count sign-ups by campaign
Operations Assistant, Lakbay Travel | Jun 2022 - Feb 2024
• Kept the bookings tracker in Excel
• Wrote short posts for the company Facebook page
SKILLS
SQL, Excel, Google Analytics, Looker Studio, Canva
"""

RESUMES = [
    {"title": "Data analyst resume", "source_kind": "pdf", "source_name": "Bea Santos - Data Analyst.pdf",
     "text": DATA_RESUME, "days": 9},
    {"title": "Marketing analytics resume", "source_kind": "docx", "source_name": "Bea Santos - Marketing.docx",
     "text": MARKETING_RESUME, "days": 8},
]

JOBS = [
    {"title": "Data Analyst", "company": "Bayad Pay", "location": "Taguig (Hybrid)", "source_kind": "link",
     "source_name": "JobStreet", "days": 7, "text": """Data Analyst
About the job
Bayad Pay helps small shops take digital payments. Our product teams need clear numbers to decide what to build next.
Responsibilities
• Build dashboards for product managers
• Write SQL to answer questions about how people use the app
• Present findings to leaders every week
Requirements
• 2+ years of experience as a data analyst
• Strong SQL and Python
• Experience with Tableau or Power BI
• Good communication skills
Nice to have
• Experience with dbt or Airflow
• Knowledge of A/B testing
"""},
    {"title": "Junior BI Analyst", "company": "Hatid Logistics", "location": "Cebu City", "source_kind": "bookmark",
     "source_name": "LinkedIn", "days": 6, "text": """Junior BI Analyst
About the job
Hatid Logistics delivers parcels across the Visayas. Join the small team that keeps our branch reports right.
Requirements
• SQL and Power BI
• Excel, including pivot tables
• Attention to detail
• Some knowledge of logistics or deliveries
Nice to have
• DAX and Power Query
"""},
    {"title": "Marketing Data Specialist", "company": "Sari-Sari Store Co.", "location": "Remote, Philippines",
     "source_kind": "search", "source_name": "Practice Board", "days": 5, "text": """Marketing Data Specialist
About the job
We sell to thousands of neighbourhood stores online, and our marketing team wants to know which campaigns work.
Requirements
• Google Analytics and Excel
• A/B testing of emails and ads
• Looker Studio dashboards
• Clear communication with the marketing team
Nice to have
• SQL
"""},
    {"title": "Analytics Engineer", "company": "Ani Agritech", "location": "Remote, Asia", "source_kind": "search",
     "source_name": "Remotive", "days": 4, "text": """Analytics Engineer
About the job
Ani Agritech helps farmers plan their harvests with data. You will build the pipelines behind our reports.
Requirements
• 3+ years of experience with SQL and Python
• dbt and Airflow
• Git
Nice to have
• BigQuery
"""},
    {"title": "Operations Reporting Analyst", "company": "Tindahan Online", "location": "Pasig", "source_kind": "paste",
     "source_name": None, "days": 3, "text": """Operations Reporting Analyst
About the job
Tindahan Online runs a busy marketplace. You will make the daily reports our operations leads read first thing.
Requirements
• Excel and Google Sheets
• SQL
• Experience in logistics or supply chain
Nice to have
• Power BI
"""},
    {"title": "Data Scientist", "company": "Isla Health", "location": "Makati", "source_kind": "pdf",
     "source_name": "isla-health-data-scientist.pdf", "days": 3, "text": """Data Scientist
About the job
Isla Health runs clinics in six cities. You will help us predict which patients need a follow-up call.
Requirements
• 3+ years of experience with Python, pandas and scikit-learn
• Statistics and machine learning
• SQL
Nice to have
• Spark
"""},
    {"title": "Reporting Associate", "company": "Kalye Foods", "location": "Quezon City", "source_kind": "link",
     "source_name": "Kalibrr", "days": 2, "text": """Reporting Associate
About the job
Kalye Foods runs forty food stalls. Our managers need one clear sales report every Monday morning.
Requirements
• Excel and PowerPoint
• Presentation skills
• Attention to detail
"""},
    {"title": "Customer Insights Analyst", "company": "Tindahan Online", "location": "Manila", "source_kind": "api",
     "source_name": None, "days": 1, "text": """Customer Insights Analyst
About the job
Find out what our shoppers want, from survey answers, reviews and order data.
Requirements
• SQL and Excel
• Market research or surveys
• Customer service experience
Nice to have
• Tableau
"""},
]

# (resume, job, days ago): the finished matches.
MATCHES = [(0, 0, 7), (0, 1, 6), (1, 2, 5), (0, 3, 4), (0, 7, 1)]

# Judgements written by hand, for the skills the practice reader can't see. Each option is
# (fit, words that must be on a resume line, reason); the first option whose words are on a line wins.
HAND_FITS = {
    "Communication": [("have", "Presented the numbers to the managers every Monday",
                       "You present the weekly numbers to managers, which shows clear communication."),
                      ("have", "Ran A/B tests on subscription emails with the marketing team",
                       "You ran tests together with the marketing team.")],
    "Presentation Skills": [("have", "Presented the numbers to the managers every Monday",
                             "Every Monday you present the numbers to managers."),
                            ("have", "Presented the numbers to the branch heads every Monday",
                             "You present the numbers to the branch heads every week.")],
    "Attention to Detail": [("related", "Kept the bookings tracker in Excel",
                             "Keeping a bookings tracker right takes care with details, but your resume doesn't say it out loud.")],
    "Logistics": [("related", "Operations Assistant, Lakbay Travel",
                   "Travel operations is close to delivery work, but it isn't logistics itself.")],
    "Data Visualization": [("have", "Built a weekly chart pack",
                            "Your weekly chart pack shows you turn numbers into charts.")],
    "JavaScript": [("related", "Built a recipe website in React",
                    "React is written in JavaScript, but your resume doesn't name it.")],
    "HTML": [("related", "Built a recipe website in React",
              "A website needs HTML, but your resume doesn't name it.")],
    "CSS": [("related", "Built a recipe website in React",
             "A website needs CSS, but your resume doesn't name it.")],
}

HAND_TIPS = {
    "dbt": {"steps": ["Do dbt's free Fundamentals course with its sample project.",
                      "Rebuild one of your Kape Cloud SQL reports as dbt models with tests.",
                      "Write what each model does in dbt's docs, the way a team would."],
            "project": "Your churn report as a dbt project on GitHub, with tests that catch bad subscription rows.",
            "time_needed": "about 3 weeks of evenings",
            "resources": [{"name": "dbt documentation", "url": "https://docs.getdbt.com/"}]},
    "Airflow": {"steps": ["Run Airflow on your computer with its quick start.",
                          "Schedule your Python churn report to run every month as a small DAG.",
                          "Add a retry and an email when it fails."],
                "project": "The monthly churn report, run by Airflow, with the DAG on GitHub.",
                "time_needed": "about 2 weeks of evenings",
                "resources": [{"name": "Airflow tutorials", "url": "https://airflow.apache.org/docs/"}]},
    "A/B Testing": {"steps": ["Learn what a control group and a p-value are, with a short statistics refresher.",
                              "Take a public A/B test data set and decide which version won, step by step.",
                              "Write up the result in plain words, the way you would for a manager."],
                    "project": "A one-page A/B test write-up from a Kaggle data set, shared as a link.",
                    "time_needed": "about 1 to 2 weeks of evenings",
                    "resources": [{"name": "Kaggle Learn", "url": "https://www.kaggle.com/learn"}]},
}


# ---------- The scripted Claude ----------

def _quote_on(lines, words):
    """(line number, the words exactly as written on that line) for the first line that has them."""
    for n, _, text in lines:
        at = text.lower().find(words.lower())
        if at >= 0:
            return n, text[at:at + len(words)]
    return None


def _plain_reason(reason):
    """The practice reader's reasons, said to Bea instead of about practice mode."""
    return (reason.replace("Practice mode found \"", "Your resume says \"")
            .replace("Practice mode found ", "You have ")
            .replace("Practice mode didn't find ", "Nothing in your resume shows ")
            .replace(" in your resume.", "."))


def sample_answer(messages, shape):
    """What the demo's 'Claude' says: the practice answer, with the hand-written parts on top."""
    name = shape.__name__
    if name == "MatchJudgement":
        found = practice_match.blocks(messages)
        answer = practice_match.judge(found["asked"], found["resume"])
        for judgement in answer["judgements"]:
            judgement["reason"] = _plain_reason(judgement["reason"])
            for fit, words, reason in HAND_FITS.get(judgement["skill"], []):
                place = _quote_on(found["resume"], words)
                if place:
                    judgement.update(fit=fit, resume_evidence=[{"line": place[0], "quote": place[1]}], reason=reason)
                    break
        return answer
    if name == "GapAdvice":
        answer = practice_advice.answer(shape, messages)
        for tip in answer["tips"]:
            if tip["kind"] == "learn" and tip["skill"] in HAND_TIPS:
                tip.update(HAND_TIPS[tip["skill"]])
        return answer
    answer = practice.answer(shape, messages)
    if name == "ResumeProfile":
        # The headline: the resume's own profile line (the practice reader only says what it counted).
        profile = next((text for _, section, text in practice.document_lines(messages)
                        if section == "Summary" and text.upper() != text), None)
        if profile:
            answer["headline"] = profile[:160]
    return answer


def first_answer_slips(messages, shape):
    """A first answer with one quote that isn't on its line, so the Lab shows a repair turn."""
    answer = sample_answer(messages, shape)
    if answer.get("skills"):
        answer["skills"][0]["evidence"][0]["quote"] = "advanced " + answer["skills"][0]["evidence"][0]["quote"]
    return answer


def dates_backwards(messages, shape):
    """A second answer that breaks a rule (a job that ends before it starts), for the Lab's Rules card."""
    answer = sample_answer(messages, shape)
    if answer.get("roles"):
        answer["roles"][0]["end"] = "2019-01"
    return answer


def client(*script):
    return llm.FakeClaude(script=list(script or [sample_answer]), practice=False)


# ---------- Building the demo ----------

def fill(s, me, moment):
    app = current_app._get_current_object()
    resumes = [_save(s, me, "resume", spec, moment) for spec in RESUMES]
    jobs = [_save(s, me, "job", spec, moment) for spec in JOBS]

    # Read every document. Two need repair turns, so the Lab has an example in each layer: the marketing
    # resume's first answer isn't JSON (shape) and its second has a job ending before it starts (rules);
    # the BI job's first answer has a quote that isn't on its line (grounding).
    for document in resumes + jobs:
        if document is resumes[1]:
            reader = client("{\"headline\": \"Analyst\", \"skills\": [", dates_backwards, sample_answer)
        elif document is jobs[1]:
            reader = client(first_answer_slips, sample_answer)
        else:
            reader = client()
        run = runs.new_run(s, app, me, "read", document.created_at, document_id=document.id, sample=True)
        extract.read(s, app, run, reader)

    # Bea checked her data resume's skills (before matching, so the matches use them).
    for skill in extract.skills_of(s, resumes[0])[:6]:
        review.review_skill(skill, resumes[0], "accept")
    s.commit()

    # The matches, through the real matching.
    made = []
    for r, j, days in MATCHES:
        found = Match(user_id=me.id, resume_id=resumes[r].id, job_id=jobs[j].id, status="queued", sample=True,
                      created_at=moment - timedelta(days=days))
        s.add(found)
        s.flush()
        match._work(s, app, found, client())
        made.append(found)

    # Bayad Pay: two fits checked, A/B testing changed to "you have it" (her marketing resume shows it),
    # and gap advice for what is left. Customer Insights: "I have this" on customer service (she answered
    # customers' emails at Lakbay Travel, but her resume never names the skill).
    first = made[0]
    for item in first.items:
        if item.skill in ("SQL", "Python"):
            review.review_item(item, first, "accept")
        if item.skill == "A/B Testing" and item.fit != "have":
            review.change_fit(item, first, "have", "Your marketing resume shows A/B tests on subscription emails.")
    for item in made[4].items:
        if item.skill == "Customer Service" and item.fit == "missing":
            review.claim(item, made[4])
    from . import advice
    first.advice_status = "queued"
    advice._work(s, app, first, client())
    s.commit()

    _builder_drafts(s, app, me, resumes, jobs, moment)
    _api_key(s, me, moment)
    _lab_runs(s, me, moment)
    s.commit()


def _builder_drafts(s, app, me, resumes, jobs, moment):
    """Two Resume Builder drafts. The first improves the data resume for the Hatid Logistics BI job: Bea answers
    its question about attention to detail (and says she has no logistics work), it is written again with her
    answer, saved as a new resume and matched, so the page shows the score before and after. The second is
    created from scratch for a job title."""
    from . import builder
    from .models import Draft

    first = Draft(user_id=me.id, mode="improve", resume_id=resumes[0].id, job_id=jobs[1].id, target_title=jobs[1].title,
                  sample=True, created_at=moment - timedelta(hours=20), updated_at=moment)
    s.add(first)
    s.flush()
    for round_ in (1, 2):
        first.source, first.status = builder.build_source(s, first), "queued"
        builder._work(s, app, first, client())
        if round_ == 1:
            answers = {"Attention to Detail": ("answered", "Attention to detail is part of my work: at Lakbay Travel I "
                                                           "checked every booking in the tracker against the receipts "
                                                           "before the end of each week."),
                       "Logistics": ("no", None)}
            # New dicts in a new list: SQLAlchemy only saves a JSON column when it gets a new value.
            first.questions = [dict(q, status=answers[q["skill"]][0], answer=answers[q["skill"]][1])
                               if q["skill"] in answers else dict(q) for q in first.questions]
    first.contact = {"name": "Bea Santos", "email": "bea.santos@example.com", "place": "Pasig City"}
    saved = builder.save_document(s, me, first, moment)
    run = runs.new_run(s, app, me, "read", moment, document_id=saved.id, sample=True)
    extract.read(s, app, run, client())  # sample documents count as read, so read this one on purpose
    for resume, field in ((resumes[0], "before_match_id"), (saved, "after_match_id")):
        found = match.find(s, me, resume.id, jobs[1].id)
        if found is None:
            found = Match(user_id=me.id, resume_id=resume.id, job_id=jobs[1].id, status="queued", sample=True,
                          created_at=moment)
            s.add(found)
            s.flush()
            match._work(s, app, found, client())
        setattr(first, field, found.id)
    s.commit()

    second = Draft(user_id=me.id, mode="create", target_title="Operations Coordinator", sample=True,
                   created_at=moment - timedelta(hours=3), updated_at=moment, answers={
                       "about": ["Organized person who keeps bookings, records and schedules in order."],
                       "work": [{"title": "Operations Assistant", "organization": "Lakbay Travel", "start": "2022-06",
                                 "end": "2024-02", "duties": ["Kept the bookings tracker in Excel",
                                                              "Answered customer emails and chat messages during peak season",
                                                              "Trained two new assistants on the bookings tracker"]}],
                       "education": [{"degree": "BS Statistics", "school": "Polytechnic University of the Philippines",
                                      "year": "2022"}],
                       "projects": [], "skills": "Excel, Google Sheets, customer service",
                       "certifications": [], "languages": "English, Filipino"})
    s.add(second)
    s.flush()
    second.source, second.status = builder.build_source(s, second), "queued"
    builder._work(s, app, second, client())
    s.commit()


def _save(s, me, role, spec, moment):
    parsed = parsing.parse_text(spec["text"], role)
    document = documents.save(s, me, role, parsed, title=spec["title"], company=spec.get("company"),
                              location=spec.get("location"), source_kind=spec["source_kind"],
                              source_name=spec.get("source_name"), sample=True)
    document.created_at = moment - timedelta(days=spec["days"])
    return document


def _api_key(s, me, moment):
    """A sample key row, so Settings shows what an API key looks like. Nobody knows the key."""
    key = "swak_" + secrets.token_urlsafe(24)
    s.add(ApiKey(user_id=me.id, name="Hire Wire tracker", prefix=key[:11],
                 key_hash=hashlib.sha256(key.encode()).hexdigest(),
                 created_at=moment - timedelta(days=3), last_used_at=moment - timedelta(hours=2)))


def _lab_runs(s, me, moment):
    """Two sample test-set runs: v1 (the plain reader) and v2 (with the hand-written judgements)."""
    for version, answer, days in (("v1", practice_only, 6), ("v2", sample_answer, 2)):
        results = []
        for case in evals.CASES:
            began = time.perf_counter()
            result = evals.score(case, evals.run_case(client(answer), runs.current_model(s), version, case))
            result["seconds"] = round(time.perf_counter() - began, 2)
            results.append(result)
        at = moment - timedelta(days=days)
        s.add(EvalRun(user_id=me.id, prompt_version=version, model=runs.current_model(s), sample=True, status="done",
                      results=results, summary=evals.summary(results), created_at=at, started_at=at,
                      finished_at=at + timedelta(minutes=3)))


def practice_only(messages, shape):
    return practice.answer(shape, messages)
