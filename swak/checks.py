"""Layer 3: does everything Claude says really come from THIS document? (Grounding and business rules.)

The schema (layers 1 and 2, schema.py) can say "a quote is a string of 1 to
200 characters". Only code that has the document can say "that quote is on
line 12". These checks need the lines, so they run after Pydantic:

- **Quotes:** each evidence quote must be on its line, compared after
  normalising (case, spaces, curly quotes, punctuation at the ends). A quote
  that is on exactly one OTHER line is moved there quietly (that is certain);
  one that isn't in the document at all is a problem ("copy the exact words").
- **Lines:** each evidence line must exist.
- **Dates (resumes):** a job can't start or end after the day the resume was read.
- **Must or nice (jobs):** a skill whose every quote sits under "Nice to have"
  is a nice-to-have, whatever the answer said. Fixed quietly.
- **Nothing found:** an answer with no skills, for a document that names
  skills the catalog knows, is a problem.

Certain fixes are made here without asking Claude again (a repair turn would
cost money for nothing). Everything else is a Problem for the repair turn; a
problem still there after the last try becomes the item's flag.
"""
from datetime import date

from . import skills_catalog
from .schema import Problem


# ---------- Comparing words ----------

def normal(text):
    """Text for comparing: lowercase, straight quotes, one space, no punctuation at the ends."""
    text = (text or "").lower()
    for curly, straight in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("…", "..."), ("–", "-"), ("—", "-")):
        text = text.replace(curly, straight)
    text = " ".join(text.split())
    return text.strip(" .,;:!?\"'()-")


def quote_on(quote, line_text):
    return bool(normal(quote)) and normal(quote) in normal(line_text)


def where_is(quote, lines):
    """The numbers of the lines that have this quote."""
    return [line.n for line in lines if quote_on(quote, line.text)]


def check_evidence(evidence, lines, path, found, key):
    """One list of Evidence: fix what is certain, report what isn't. Fills found[key + (j,)]."""
    problems = []
    by_n = {line.n: line for line in lines}
    for j, item in enumerate(evidence):
        line = by_n.get(item.line)
        if line is not None and quote_on(item.quote, line.text):
            found[key + (j,)] = True
            continue
        places = where_is(item.quote, lines)
        if len(places) == 1:
            item.line = places[0]  # the right words, the wrong number: certain, so fix it
            found[key + (j,)] = True
            continue
        found[key + (j,)] = False
        if line is None:
            problems.append(Problem("grounding", f"{path}.{j}.line",
                                    f"there is no line {item.line}; the document has lines 1 to {len(lines)}"))
        elif places:
            problems.append(Problem("grounding", f"{path}.{j}.quote",
                                    f"\"{item.quote}\" is not on line {item.line}; it is on lines {', '.join(map(str, places[:5]))}"))
        else:
            problems.append(Problem("grounding", f"{path}.{j}.quote",
                                    f"\"{item.quote}\" is not in the document; copy the exact words from line {item.line}"))
    return problems


def catalog_names(lines, sections=None):
    """The catalog skills a document names (in the given sections only, if any)."""
    names = []
    for line in lines:
        if sections and line.section not in sections:
            continue
        for name, _ in skills_catalog.find_in(line.text):
            if name not in names:
                names.append(name)
    return names


# ---------- Reading a resume ----------

def month_of(day):
    return f"{day.year:04d}-{day.month:02d}"


def review_resume(profile, lines, read_on, found):
    """Layer 3 for a ResumeProfile. `read_on` is the date it is read (no job ends after it)."""
    problems = []
    for i, skill in enumerate(profile.skills):
        problems += check_evidence(skill.evidence, lines, f"skills.{i}.evidence", found, ("skills", i))
    for i, role in enumerate(profile.roles):
        problems += check_evidence(role.evidence, lines, f"roles.{i}.evidence", found, ("roles", i))
        today = month_of(read_on)
        if role.start > today:
            problems.append(Problem("rules", f"roles.{i}.start", f"starts in the future ({role.start}); today is {today}"))
        if role.end is not None and role.end > today:
            problems.append(Problem("rules", f"roles.{i}.end", f"ends in the future ({role.end}); use null for a current job"))
    for i, school in enumerate(profile.education):
        problems += check_evidence(school.evidence, lines, f"education.{i}.evidence", found, ("education", i))
    if not profile.skills:
        named = catalog_names(lines)
        if named:
            problems.append(Problem("grounding", "skills", "no skills were found, but the resume names "
                                    + ", ".join(named[:6])))
    return problems


# ---------- Reading a job ----------

def review_job(profile, lines, found):
    """Layer 3 for a JobProfile."""
    problems = []
    by_n = {line.n: line for line in lines}
    for i, skill in enumerate(profile.skills):
        problems += check_evidence(skill.evidence, lines, f"skills.{i}.evidence", found, ("skills", i))
        sections = {by_n[e.line].section for e in skill.evidence if e.line in by_n}
        if sections == {"nice_to_have"} and skill.importance == "must":
            skill.importance = "nice"  # every quote sits under "Nice to have": certain, so fix it
    if not profile.skills:
        named = catalog_names(lines, {"requirements", "nice_to_have", "responsibilities"})
        if named:
            problems.append(Problem("grounding", "skills", "no skills were found, but the job asks for "
                                    + ", ".join(named[:6])))
    return problems


# ---------- Years of experience, by code ----------

def months_between(start, end):
    """'2021-06' to '2022-12' -> 19 months (both months counted)."""
    (y1, m1), (y2, m2) = (map(int, start.split("-")), map(int, end.split("-")))
    return max(0, (y2 - y1) * 12 + (m2 - m1) + 1)


def experience_months(roles, read_on):
    """Months of work from the roles' dates. Jobs that overlap are counted once: two part-time
    jobs in the same year are one year of experience, not two. Internships count too."""
    if isinstance(read_on, date):
        read_on = month_of(read_on)
    spans = sorted((role["start"], role["end"] or read_on) for role in roles if role.get("start"))
    total, current = 0, None
    for start, end in spans:
        if end < start:
            continue
        if current and start <= current[1]:
            current = (current[0], max(current[1], end))
        else:
            if current:
                total += months_between(*current)
            current = (start, end)
    if current:
        total += months_between(*current)
    return total


# ---------- Judging a match ----------

def review_judgement(answer, asked, resume_lines, found):
    """Layer 3 for a MatchJudgement: every listed skill judged once, and the resume quotes real."""
    problems = []
    wanted = {skills_catalog.key(name): name for name in asked}
    seen = set()
    for i, entry in enumerate(answer.judgements):
        key = skills_catalog.key(entry.skill)
        if key not in wanted:
            problems.append(Problem("grounding", f"judgements.{i}.skill",
                                    f"\"{entry.skill}\" isn't one of the listed skills; use the names exactly as listed"))
            continue
        if key in seen:
            problems.append(Problem("rules", f"judgements.{i}.skill", f"{entry.skill} is judged twice; judge each skill once"))
            continue
        seen.add(key)
        if entry.fit in ("have", "related") and not entry.resume_evidence:
            problems.append(Problem("rules", f"judgements.{i}.resume_evidence",
                                    f"{entry.fit} needs the resume line that shows it"))
        if entry.fit == "missing" and entry.resume_evidence:
            problems.append(Problem("rules", f"judgements.{i}.resume_evidence",
                                    "a missing skill has no resume lines; if a line shows something close, it is related"))
        problems += check_evidence(entry.resume_evidence, resume_lines, f"judgements.{i}.resume_evidence", found,
                                   ("judgements", i))
    left_out = [name for key, name in wanted.items() if key not in seen]
    if left_out:
        problems.append(Problem("grounding", "judgements", "these skills weren't judged: " + ", ".join(left_out)))
    return problems
