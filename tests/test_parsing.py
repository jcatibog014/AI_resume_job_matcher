"""Document parsing: files and pasted text become clean, numbered lines with sections, and personal details are hidden."""
import pytest

from swak import parsing

from .samples import JOB, RESUME, make_docx, make_pdf


def texts(parsed):
    return [line.text for line in parsed.lines]


def test_a_pasted_resume_gets_sections_and_numbers():
    parsed = parsing.parse_text(RESUME, "resume")
    assert [line.n for line in parsed.lines] == list(range(1, len(parsed.lines) + 1))
    assert parsed.sections == ["top", "summary", "experience", "education", "skills"]
    by_text = {line.text: line for line in parsed.lines}
    assert by_text["SKILLS"].heading and by_text["SKILLS"].section == "skills"
    assert by_text["SQL, Python, pandas, Excel, Power BI, Tableau, Git"].section == "skills"
    # Bullets lose their dot and become their own lines.
    assert "Built weekly sales dashboards in Power BI for the sales and finance teams" in by_text


def test_personal_details_are_hidden_before_anything_is_saved():
    parsed = parsing.parse_text(RESUME, "resume")
    joined = "\n".join(texts(parsed))
    for secret in ("maria.santos@example.com", "917 123 4567", "linkedin.com/in", "MARIA L. SANTOS"):
        assert secret not in joined
    assert texts(parsed)[0] == "[name]"
    assert "[email]" in joined and "[phone]" in joined and "[profile link]" in joined
    assert parsed.hidden == {"email": 1, "phone number": 1, "profile link": 1, "name": 1}
    # Years and date ranges are not phone numbers.
    assert "Jan 2023 - Present" in joined and "2021" in joined


def test_a_street_address_at_the_top_of_a_resume_is_hidden():
    text = "Juan dela Cruz\nBlk 4 Lot 12 Mabuhay Subd., Cainta, Rizal\n" + RESUME.split("\n", 3)[3]
    parsed = parsing.parse_text(text, "resume")
    assert texts(parsed)[:2] == ["[name]", "[address]"]
    assert parsed.hidden["address"] == 1


def test_a_job_pasted_from_linkedin():
    parsed = parsing.parse_text(JOB, "job")
    assert parsed.sections == ["about", "responsibilities", "requirements", "nice_to_have"]
    requirement = next(line for line in parsed.lines if line.text == "Strong SQL and Python")
    assert requirement.section == "requirements"
    nice = next(line for line in parsed.lines if line.text.startswith("Experience with dbt"))
    assert nice.section == "nice_to_have"
    assert parsed.hidden == {}  # a job post keeps its words (only emails, phones and links would go)


def test_wrapped_lines_and_broken_words_are_joined():
    text = ("EXPERIENCE\nBuilt automated data pipe-\nlines for the finance\nteam in Python.\n"
            "• Second bullet stays apart\n" + "word " * 40)
    lines = texts(parsing.parse_text(text, "resume"))
    assert "Built automated data pipelines for the finance team in Python." in lines
    assert "Second bullet stays apart" in lines[2]


def test_inline_bullets_are_split():
    text = "SKILLS\n• Python • SQL • Tableau\nWords" + " and more" * 20
    assert texts(parsing.parse_text(text, "resume"))[1:4] == ["Python", "SQL", "Tableau"]


def test_a_pdf_with_two_pages_drops_the_repeated_header_and_page_numbers():
    page_one = ["Maria Santos - Resume", "EXPERIENCE", "Data Analyst at Kape Cloud from 2023 until now",
                "Built dashboards in Power BI for the sales team", "Page 1 of 2"]
    page_two = ["Maria Santos - Resume", "SKILLS", "SQL, Python, Excel, Power BI, Tableau and Git",
                "Communication and presenting to managers", "Page 2 of 2"]
    parsed = parsing.parse_upload("resume.pdf", make_pdf([page_one, page_two]), "resume")
    assert parsed.kind == "pdf"
    lines = texts(parsed)
    assert "Maria Santos - Resume" not in lines and not any(line.startswith("Page ") for line in lines)
    assert "SQL, Python, Excel, Power BI, Tableau and Git" in lines
    assert parsed.sections == ["experience", "skills"]


def test_a_two_column_pdf_is_read_one_column_at_a_time():
    # Words placed in two columns (a common resume layout). pypdf reads them in the order they
    # were written, so the left column comes first, as one piece, and the right one after it.
    left = [(50, 760, "SKILLS"), (50, 744, "Python and SQL every day"), (50, 728, "Power BI dashboards for sales")]
    right = [(320, 760, "EDUCATION"), (320, 744, "BS Statistics, UP Diliman"), (320, 728, "Graduated in 2021 with honors")]
    filler = [(50, 600 - 14 * i, f"Worked on reports and data cleaning for the team, week {i}.") for i in range(4)]
    parsed = parsing.parse_upload("two-columns.pdf", make_pdf([left + right + filler]), "resume")
    lines = texts(parsed)
    assert lines.index("Python and SQL every day") < lines.index("EDUCATION")
    assert parsing.section_of_heading("EDUCATION", "resume") == "education"


def test_a_scanned_pdf_says_so():
    with pytest.raises(parsing.ParseProblem, match="scan"):
        parsing.parse_upload("scan.pdf", make_pdf([[]]), "resume")


def test_a_word_file_with_a_table_keeps_every_cell():
    data = make_docx(["Juan dela Cruz", "WORK EXPERIENCE"],
                     table=[["Jan 2022 - Present", "Marketing Associate, Sari-Sari Store Co."],
                            ["Jun 2020 - Dec 2021", "Social media intern, Lakbay Travel"],
                            ["Duties", "Planned posts, wrote captions, answered messages and made monthly reports for the owner"]])
    more = make_docx(["SKILLS", "Canva, Meta Ads, Google Analytics, copywriting and email campaigns for clients",
                      "Writing posts, planning content calendars, reading the numbers each week and reporting them",
                      "Filipino and English, spoken and written"])
    parsed = parsing.parse_upload("resume.docx", data, "resume")
    lines = texts(parsed)
    assert lines[0] == "[name]"
    assert "Marketing Associate, Sari-Sari Store Co." in lines and "Jan 2022 - Present" in lines
    assert parsing.parse_upload("more.docx", more, "resume").sections == ["skills"]


@pytest.mark.parametrize("filename, data, words", [
    ("resume.doc", b"old", "Old Word files"),
    ("photo.png", b"\x89PNG", r"PDF, Word \(\.docx\) and \.txt"),
    ("resume.txt", b"", "empty"),
    ("resume.txt", b"a\x00b", "isn't plain text"),
    ("resume.pdf", b"%PDF-1.4 broken", "couldn't be read"),
    ("resume.docx", b"not a zip", "couldn't be read"),
])
def test_files_that_cannot_be_read_get_a_plain_message(filename, data, words):
    with pytest.raises(parsing.ParseProblem, match=words):
        parsing.parse_upload(filename, data, "resume")


def test_too_short_or_too_long():
    with pytest.raises(parsing.ParseProblem, match="too short to be a resume"):
        parsing.parse_text("Python, SQL", "resume")
    with pytest.raises(parsing.ParseProblem, match="too short to be a job description"):
        parsing.parse_text("Data analyst wanted", "job")
    with pytest.raises(parsing.ParseProblem, match="too long"):
        parsing.parse_text("word " * 30_000, "resume")


def test_text_files_in_old_windows_letters_still_read():
    data = ("Café manager with ten years of hands-on experience. Café manager with ten years of work in food and drinks, staff training, ordering, "
            "budgets, and customer service for busy branches in Makati and Taguig every day.").encode("cp1252")
    assert "Café" in parsing.parse_upload("cv.txt", data, "resume").lines[0].text


def test_what_claude_reads_has_the_number_and_section_on_each_line():
    parsed = parsing.parse_text(JOB, "job")
    text = parsing.numbered(parsed.lines)
    assert "] (Requirements) Strong SQL and Python" in text
    assert text.splitlines()[0].startswith("[1] (About the Job) ")
