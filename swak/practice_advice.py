"""Practice gap advice (no API key): plain, safe tips made without AI.

A RELATED gap becomes a "show" tip on the resume line that shows the close
skill (from the match's own reason), reworded only by naming that line's own
skill. A MISSING gap becomes a "learn" tip with the same four honest steps and,
for skills in START_HERE, one free place to start. Every rule the real advice
must follow, this follows too, so the checks pass.
"""
import re

from . import skills_catalog
from .practice import LINE

GAP = re.compile(r"^\d+\. (.+?) \((must-have|nice-to-have), (missing|related)\)")
START_HERE = {
    "SQL": ("SQLBolt lessons", "https://sqlbolt.com/"),
    "Python": ("The Python tutorial", "https://docs.python.org/3/tutorial/"),
    "Excel": ("Excel training", "https://support.microsoft.com/en-us/excel"),
    "Power BI": ("Power BI learning paths", "https://learn.microsoft.com/en-us/training/powerplatform/power-bi"),
    "Tableau": ("Tableau free training videos", "https://www.tableau.com/learn/training"),
    "Git": ("Pro Git book", "https://git-scm.com/book/en/v2"),
    "A/B Testing": ("Kaggle Learn", "https://www.kaggle.com/learn"),
    "Machine Learning": ("Kaggle Learn", "https://www.kaggle.com/learn"),
    "dbt": ("dbt documentation", "https://docs.getdbt.com/"),
    "Airflow": ("Airflow tutorials", "https://airflow.apache.org/docs/"),
    "JavaScript": ("JavaScript guide", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide"),
    "Google Analytics": ("Google Analytics Academy", "https://skillshop.withgoogle.com/"),
}


def answer(shape, messages):
    first = messages[0]["content"]
    text = "\n".join(block.get("text", "") for block in first) if isinstance(first, list) else first
    resume = [(int(m[1]), m[3]) for row in text.splitlines() if (m := LINE.match(row))]
    gaps = [(m[1], m[3]) for row in text.splitlines() if (m := GAP.match(row))]
    tips = []
    for skill, kind in gaps:
        cousin_line = None
        if kind == "related":
            for n, line in resume:
                if any(skills_catalog.related(name, skill) for name, _ in skills_catalog.find_in(line)):
                    cousin_line = (n, line)
                    break
        if cousin_line:
            n, line = cousin_line
            tips.append({"skill": skill, "kind": "show", "rewrite_line": n,
                         "rewrite": f"{line.rstrip('.')}, work that carries over to {skill}",
                         "steps": [], "project": None, "time_needed": None, "resources": []})
            continue
        start = START_HERE.get(skills_catalog.canonical(skill))
        tips.append({"skill": skill, "kind": "learn", "rewrite_line": None, "rewrite": None,
                     "steps": [f"Read a beginner's guide to {skill} and note the words this job uses.",
                               f"Practise {skill} for 30 minutes a day on a small example.",
                               f"Use {skill} in one piece of real or practice work.",
                               "Add one line about it to your resume, saying what you did."],
                     "project": f"A small project that uses {skill}, shared as a link on your resume.",
                     "time_needed": "about 2 to 4 weeks of evenings",
                     "resources": [{"name": start[0], "url": start[1]}] if start else []})
    return {"tips": tips}
