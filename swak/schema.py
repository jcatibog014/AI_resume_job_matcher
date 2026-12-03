"""The shapes Claude's answers must have, written as Pydantic models. The structured extraction lesson.

Each class does two jobs, and they are the first two of our three layers of checking:

1. **The API's layer (structured outputs).** llm.py sends
   `anthropic.transform_schema(TheClass)` as `output_config.format`, so Claude
   can only write JSON with these fields and these types: every field
   present, a category is one of six words, no extra fields.
2. **Our layer (Pydantic).** Some rules the API can't enforce in its JSON
   schema: lengths, number ranges, date formats, "not blank", "starts before
   it ends". transform_schema moves those into the field descriptions (so
   Claude still reads them), and `validate()` below checks them here, in
   Python. A broken rule becomes a Problem that the repair turn sends back.

The third layer, that every skill really comes from THIS document, is in
checks.py: that needs the document's lines, and a schema can't know them.

The answers:
- ResumeProfile: what a resume shows (skills, jobs held, schooling)
- JobProfile: what a job asks for (skills, each a must-have or a nice-to-have)
- MatchJudgement (stage 4): for each job skill the code couldn't match, have / related / missing
"""
import json
import re
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

NAME_MAX = 60
QUOTE_MAX = 200
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
Category = Literal["hard", "tool", "soft", "language", "certification", "domain"]
CATEGORY_HELP = ("hard = a know-how like SQL or accounting; tool = a product or app like Excel or Figma; "
                 "soft = a people or work skill like communication; language = a spoken language; "
                 "certification = a named certificate or licence; domain = knowledge of a field like banking or logistics.")


def _not_blank(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("must not be empty")
    return value


class Evidence(BaseModel):
    """Where in the document a skill or fact comes from."""
    model_config = ConfigDict(extra="forbid")

    line: int = Field(ge=1, description="The number in [brackets] at the start of the line this comes from.")
    quote: str = Field(min_length=1, max_length=QUOTE_MAX,
                       description="Words copied exactly, letter for letter, from that one line: 1 to 20 words. Never reworded.")

    _clean = field_validator("quote")(_not_blank)


EvidenceList = Annotated[list[Evidence], Field(min_length=1, max_length=3,
                                                description="1 to 3 places in the document that show this.")]
SkillName = Annotated[str, Field(min_length=1, max_length=NAME_MAX,
                                 description="The skill's usual short name, like 'SQL', 'Power BI', 'Stakeholder management'.")]


# ---------- Reading a resume ----------

class ResumeSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: SkillName
    category: Category = Field(description=CATEGORY_HELP)
    evidence: EvidenceList
    _clean = field_validator("name")(_not_blank)


class Role(BaseModel):
    """One job the person held (or an internship)."""
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=100, description="The job title, as written.")
    organization: str | None = Field(max_length=100, description="The company or organisation, or null if not given.")
    start: str = Field(description="When it started, as YYYY-MM. Use -01 when only the year is given.")
    end: str | None = Field(description="When it ended, as YYYY-MM, or null if it is the current job ('Present').")
    evidence: Annotated[list[Evidence], Field(min_length=1, max_length=2,
                                              description="The line(s) with this job's title and dates.")]

    _clean = field_validator("title")(_not_blank)

    @field_validator("start", "end")
    @classmethod
    def is_a_month(cls, value):
        if value is not None and not MONTH.match(value):
            raise ValueError("must be a month written as YYYY-MM, like 2023-01")
        return value

    @model_validator(mode="after")
    def starts_before_it_ends(self):
        if self.end is not None and self.end < self.start:
            raise ValueError(f"ends ({self.end}) before it starts ({self.start})")
        return self


class Education(BaseModel):
    model_config = ConfigDict(extra="forbid")
    degree: str = Field(min_length=1, max_length=120, description="The degree or course, like 'BS Statistics'.")
    school: str | None = Field(max_length=120, description="The school, or null if not given.")
    year: int | None = Field(ge=1950, le=2100, description="The year it ended (or will end), or null.")
    evidence: Annotated[list[Evidence], Field(min_length=1, max_length=2)]


class ResumeProfile(BaseModel):
    """Everything Claude reads out of one resume."""
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(min_length=1, max_length=160,
                          description="Who this person is as a worker, in one short line, like 'Data analyst with 3 years in retail'.")
    skills: list[ResumeSkill] = Field(max_length=60, description=(
        "Every skill the resume shows: listed ones AND ones its work lines clearly show "
        "('built dashboards in Power BI' shows Power BI). One entry per skill."))
    roles: list[Role] = Field(max_length=15, description="Every job or internship, newest first.")
    education: list[Education] = Field(max_length=6)

    _clean = field_validator("headline")(_not_blank)


# ---------- Reading a job ----------

class JobSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: SkillName
    category: Category = Field(description=CATEGORY_HELP)
    importance: Literal["must", "nice"] = Field(description=(
        "must = required (listed under requirements or qualifications, or said to be needed); "
        "nice = a plus, preferred or bonus."))
    evidence: EvidenceList
    _clean = field_validator("name")(_not_blank)


class JobProfile(BaseModel):
    """Everything Claude reads out of one job post."""
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120, description="The job title.")
    company: str | None = Field(max_length=120, description="The company hiring, or null if the post doesn't say.")
    location: str | None = Field(max_length=120, description="Where the job is (a city, 'Remote', 'Hybrid, Makati'), or null.")
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "unknown"] = Field(
        description="The level, from the title and the years asked for. unknown if the post gives no clue.")
    min_years: int | None = Field(ge=0, le=30, description="The fewest years of experience asked for ('2+ years' = 2), or null.")
    skills: list[JobSkill] = Field(max_length=40, description=(
        "Every skill the job asks for, each once. Skills named only in 'about the company' text don't count."))

    _clean = field_validator("title")(_not_blank)


# ---------- Judging a match ----------

class Judgement(BaseModel):
    """How the resume fits one skill the job asks for."""
    model_config = ConfigDict(extra="forbid")
    skill: str = Field(min_length=1, max_length=NAME_MAX, description="The skill's name exactly as it is listed to you.")
    fit: Literal["have", "related", "missing"] = Field(description=(
        "have = the resume shows this skill (by another name, or a clear example of doing it); "
        "related = the resume shows something close that would transfer quickly (MySQL for PostgreSQL); "
        "missing = the resume doesn't show it."))
    resume_evidence: list[Evidence] = Field(max_length=3, description=(
        "1 to 3 RESUME lines that show it, for have and related. An empty list for missing."))
    reason: str = Field(min_length=1, max_length=240, description=(
        "One short sentence to the job seeker saying why, naming the resume's words: "
        "'Your report automation in Python shows scripting.'"))

    _clean = field_validator("skill", "reason")(_not_blank)


class MatchJudgement(BaseModel):
    """Claude's judgement of every job skill the code couldn't match by name."""
    model_config = ConfigDict(extra="forbid")
    judgements: list[Judgement] = Field(max_length=40, description="One per listed skill, in the same order.")


# ---------- Closing the gaps ----------

class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80, description="The page's name, like 'SQLBolt lessons'.")
    url: str = Field(min_length=8, max_length=300, description="Its full https:// address. Only sites from the allowed list.")


class GapTip(BaseModel):
    """What to do about one missing or related skill."""
    model_config = ConfigDict(extra="forbid")
    skill: str = Field(min_length=1, max_length=NAME_MAX, description="The skill's name exactly as it is listed to you.")
    kind: Literal["show", "learn"] = Field(description=(
        "show = the resume may already hide this skill: suggest a better wording of one of its lines; "
        "learn = the person needs to build it: give steps."))
    rewrite_line: int | None = Field(description="show: the number of the RESUME line to reword. learn: null.")
    rewrite: str | None = Field(max_length=300, description=(
        "show: that line reworded so the skill can be seen, using ONLY facts already in the resume. learn: null."))
    steps: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=4, description=(
        "learn: 1 to 4 short, concrete steps, in order. show: an empty list."))
    project: str | None = Field(max_length=240, description="learn: one small project that would prove the skill on a resume, or null.")
    time_needed: str | None = Field(max_length=60, description="learn: about how long, like 'about 2 weeks of evenings', or null.")
    resources: list[Resource] = Field(max_length=2, description="0 to 2 free places to learn it, only from the allowed sites.")

    _clean = field_validator("skill")(_not_blank)


class GapAdvice(BaseModel):
    """Claude's advice for every gap in one match."""
    model_config = ConfigDict(extra="forbid")
    tips: list[GapTip] = Field(max_length=20, description="One per listed skill, in the same order.")


# ---------- Building a resume ----------

Sources = Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=3, description=(
    "The numbers of the SOURCE lines this is based on (1 to 3). Every fact in it must be on those lines."))]


class DraftBullet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=240, description=(
        "One resume bullet, starting with a verb: what the person did and, if the source says it, the result."))
    sources: Sources

    _clean = field_validator("text")(_not_blank)


class DraftRole(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=100, description="The job title exactly as the source writes it.")
    organization: str | None = Field(max_length=100, description="The employer as the source writes it, or null.")
    start: str = Field(description="When it started, YYYY-MM, from the source.")
    end: str | None = Field(description="When it ended, YYYY-MM, or null for a current job.")
    sources: Sources
    bullets: list[DraftBullet] = Field(min_length=1, max_length=6, description="2 to 5 bullets, the most relevant first.")

    _clean = field_validator("title")(_not_blank)

    @field_validator("start", "end")
    @classmethod
    def is_a_month(cls, value):
        if value is not None and not MONTH.match(value):
            raise ValueError("must be a month written as YYYY-MM, like 2023-01")
        return value

    @model_validator(mode="after")
    def starts_before_it_ends(self):
        if self.end is not None and self.end < self.start:
            raise ValueError(f"ends ({self.end}) before it starts ({self.start})")
        return self


class DraftSchool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    degree: str = Field(min_length=1, max_length=120, description="The degree or course as the source writes it.")
    school: str | None = Field(max_length=120)
    year: int | None = Field(ge=1950, le=2100)
    sources: Sources


class DraftProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100, description="The project's name as the source writes it.")
    bullets: list[DraftBullet] = Field(min_length=1, max_length=4)


class GapQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill: str = Field(min_length=1, max_length=NAME_MAX, description="A skill the target job asks for that the source doesn't show.")
    question: str = Field(min_length=1, max_length=200, description=(
        "One friendly question to the person, asking if they have it and how they used it."))


class ResumeDraft(BaseModel):
    """A resume written ONLY from the source lines, aimed at the target position."""
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(min_length=1, max_length=120, description="The person's target title and level, like 'Data Analyst'.")
    summary: str = Field(min_length=1, max_length=600, description="2 or 3 sentences for the target job, using only facts from the source.")
    summary_sources: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=6)]
    skills: list[Annotated[str, Field(min_length=1, max_length=NAME_MAX)]] = Field(max_length=20, description=(
        "Skills the source shows, the ones the target job asks for first."))
    experience: list[DraftRole] = Field(max_length=8, description="Every job in the source, newest first.")
    education: list[DraftSchool] = Field(max_length=4)
    certifications: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(max_length=6)
    projects: list[DraftProject] = Field(max_length=4)
    languages: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(max_length=6)
    questions: list[GapQuestion] = Field(max_length=6, description=(
        "Questions about the target job's important skills that the source doesn't show (none if it shows them all)."))

    _clean = field_validator("headline", "summary")(_not_blank)


# ---------- Checking an answer ----------

SINGULAR = {"experience": "job", "bullets": "bullet", "skills": "skill", "education": "school", "projects": "project",
            "certifications": "certificate", "languages": "language", "questions": "question", "roles": "job",
            "tips": "tip", "judgements": "judgement", "evidence": "quote", "steps": "step"}
PLAIN_MESSAGES = [
    (re.compile(r"^String should have at most (\d+) characters?$"), r"is longer than \1 characters"),
    (re.compile(r"^String should have at least 1 character$"), "is empty"),
    (re.compile(r"^List should have at most (\d+) items?.*$"), r"has more than \1 items"),
    (re.compile(r"^List should have at least 1 item.*$"), "is empty"),
    (re.compile(r"^Field required$"), "is missing"),
]


def plain(problem):
    """A Problem in words a person can read: "experience.0.bullets.1.text: String should have at most 240
    characters" -> "job 1, bullet 2 is longer than 240 characters"."""
    parts, where = problem.path.split(".") if problem.path else [], []
    for i, part in enumerate(parts):
        if part.isdigit():
            continue
        if i + 1 < len(parts) and parts[i + 1].isdigit():
            where.append(f"{SINGULAR.get(part, part)} {int(parts[i + 1]) + 1}")
        elif i == len(parts) - 1 and where:
            continue  # "...bullets.1.text": the bullet is enough
        else:
            where.append(part.replace("_", " "))
    message = problem.message
    for pattern, words in PLAIN_MESSAGES:
        if pattern.match(message):
            message = pattern.sub(words, message)
            break
    else:
        message = ": " + message if where else message
    return (", ".join(where) + (" " if not message.startswith(":") else "") + message) if where else message


@dataclass
class Problem:
    """One thing wrong with an answer: which layer found it, where, and what."""
    layer: str      # "schema" (not JSON / wrong shape), "rules" (Pydantic), "grounding" (checks.py)
    path: str       # "skills.2.evidence.0.quote", or "" for the whole answer
    message: str

    def __str__(self):
        return f"{self.path}: {self.message}" if self.path else self.message


SHAPE_ERRORS = ("missing", "extra_forbidden", "model_type", "list_type", "string_type", "int_type", "int_parsing",
                "literal_error", "dict_type", "json_invalid")


def path_of(location):
    return ".".join(str(part) for part in location)


def validate(text, shape):
    """Claude's text -> (an instance of `shape`, []) or (None, [Problem, ...])."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        return None, [Problem("schema", "", f"the answer is not valid JSON ({error})")]
    try:
        return shape.model_validate(data), []
    except ValidationError as error:
        problems = []
        for issue in error.errors(include_url=False):
            # A wrong type or a missing field is the API's layer failing (it shouldn't, with
            # structured outputs on); a broken length, range or date is our rules' layer.
            layer = "schema" if issue["type"] in SHAPE_ERRORS else "rules"
            problems.append(Problem(layer, path_of(issue["loc"]), issue["msg"].removeprefix("Value error, ")))
        return None, problems
