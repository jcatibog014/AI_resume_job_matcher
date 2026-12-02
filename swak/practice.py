"""Practice answers: what FakeClaude says when there is no API key (and in tests).

No AI here. Each answer is made from the document's own words and the skills
catalog, so it is simple but REAL: every skill points at a line that names it,
and the quotes are copied from the lines, so the checks pass. The whole app
can be tried for free this way, and every page says "practice mode".
"""
import re

from . import skills_catalog

LINE = re.compile(r"^\[(\d+)\] \(([^)]*)\) (.*)$")
MONTHS = {name: i for i, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
DATE = r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+)?((?:19|20)\d\d)"
RANGE = re.compile(DATE + r"\s*[-–—to]+\s*(?:" + DATE + r"|(present|now|current))", re.I)
DEGREE = re.compile(r"\b(BS|BA|BSc|AB|MBA|MS|MA|PhD|Bachelor|Master|Associate|Diploma)\b", re.I)
NICE_WORDS = re.compile(r"\b(a plus|plus|preferred|bonus|nice to have|good to have|advantage)\b", re.I)
YEARS = re.compile(r"(\d+)\s*\+?\s*(?:-\s*\d+\s*)?(?:years|yrs)", re.I)


def document_lines(messages):
    """[(n, section label, text)] from the <document> block of the first message."""
    first = messages[0]["content"]
    blocks = first if isinstance(first, list) else [{"type": "text", "text": first}]
    found = []
    for block in blocks:
        for row in block.get("text", "").splitlines():
            if match := LINE.match(row):
                found.append((int(match[1]), match[2], match[3]))
    return found


def catalog_skills(lines, sections=None, nice_sections=()):
    """Every catalog skill named on these lines, with the words as written for its quote."""
    skills = {}
    for n, section, text in lines:
        if sections is not None and section not in sections:
            continue
        for name, words in skills_catalog.find_in(text):
            entry = skills.setdefault(name, {"name": name, "category": skills_catalog.category(name) or "hard",
                                             "evidence": [], "nice": True})
            if len(entry["evidence"]) < 2:
                entry["evidence"].append({"line": n, "quote": words})
            if section not in nice_sections and not NICE_WORDS.search(text):
                entry["nice"] = False
    return list(skills.values())


def month(name, year, end=False):
    return f"{year}-{MONTHS.get((name or '').lower()[:3], 12 if end else 1):02d}"


def resume_answer(lines):
    skills = [{k: v for k, v in s.items() if k != "nice"} for s in catalog_skills(lines)]
    roles, schools = [], []
    for n, section, text in lines:
        found = RANGE.search(text)
        if found and section in ("Experience", "Top", "Volunteering", "Projects"):
            start = month(found[1], found[2])
            end = None if found[5] else month(found[3], found[4], end=True)
            head = text[:found.start()].strip(" |,-–")
            parts = re.split(r"\s*[|,]\s*|\s+at\s+", head)
            title = parts[0] or "Job"
            org = parts[1] if len(parts) > 1 and parts[1] else None
            if end is None or end >= start:
                roles.append({"title": title[:100], "organization": org and org[:100], "start": start, "end": end,
                              "evidence": [{"line": n, "quote": text[:found.end()].strip()[:190]}]})
        if section == "Education" and DEGREE.search(text):
            year = re.findall(r"\b((?:19|20)\d\d)\b", text)
            parts = [part.strip() for part in text.split(",")]
            schools.append({"degree": parts[0][:120], "school": parts[1][:120] if len(parts) > 1 else None,
                            "year": int(year[-1]) if year else None,
                            "evidence": [{"line": n, "quote": " ".join(text.split()[:20])}]})
    roles.sort(key=lambda role: role["start"], reverse=True)
    return {"headline": f"Practice reading: {len(skills)} skills from the catalog and {len(roles)} jobs, without Claude.",
            "skills": skills[:60], "roles": roles[:15], "education": schools[:6]}


SENIORITY = (("intern", "intern"), ("junior", "junior"), ("jr", "junior"), ("entry", "junior"), ("senior", "senior"),
             ("sr", "senior"), ("lead", "lead"), ("head", "lead"), ("principal", "lead"), ("manager", "lead"))


def job_answer(lines, messages):
    asked = {"Requirements", "Nice to Have", "Responsibilities"}
    sections_present = {section for _, section, _ in lines}
    skills = catalog_skills(lines, sections=asked if sections_present & asked else None,
                            nice_sections=("Nice to Have",))
    title = next((text for _, section, text in lines if len(text.split()) <= 10), "Untitled job")
    words = set(re.findall(r"[a-z]+", title.lower()))
    seniority = next((level for word, level in SENIORITY if word in words), "unknown")
    years = [int(found) for _, _, text in lines for found in YEARS.findall(text) if int(found) <= 30]
    return {"title": title[:120], "company": None, "location": None, "seniority": seniority,
            "min_years": min(years) if years else None,
            "skills": [{"name": s["name"], "category": s["category"], "importance": "nice" if s["nice"] else "must",
                        "evidence": s["evidence"]} for s in skills][:40]}


def answer(shape, messages):
    """The practice answer for this kind of question (the Pydantic class's name says which)."""
    lines = document_lines(messages)
    name = shape.__name__
    if name == "ResumeProfile":
        return resume_answer(lines)
    if name == "JobProfile":
        return job_answer(lines, messages)
    if name == "ResumeDraft":
        from . import practice_builder
        return practice_builder.answer(shape, messages)
    from . import practice_match
    return practice_match.answer(shape, messages)
