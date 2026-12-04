# Swak

**See how well your resume fits the job.**

*"Swak na swak"* is Filipino for "it fits perfectly".

Swak is a website. You give it your resume and a job post. Swak reads both, finds the skills, and shows you:

- the skills you **have** (green pieces),
- the skills that are **related** (amber pieces),
- the skills that are **missing** (empty pieces),
- a **score** from 0 to 100 that you can check line by line.

Every skill shows the line it came from, in your resume and in the job post. Nothing is shown without proof.

![The match page](docs/screenshots/match.png)

## What Swak Can Do

### Read Your Resume

Upload a PDF or Word file, or paste the text. Swak reads it into numbered lines and finds the parts (Experience, Skills, Education...). Before it saves anything, it **hides your name, email, phone number, address and profile links**. Claude never sees them.

Then Claude finds your skills. Each skill has a line number. Click it to see the line. Swak works out your years of work from the dates of your jobs. Swak does this itself, not Claude.

![A resume, read](docs/screenshots/resume.png)

### Read the Job

Swak reads the job post the same way, and sorts the skills into **must-haves** and **nice to have**.

![A job, read](docs/screenshots/job.png)

### Match and Explain

Swak's code matches the skills it is sure about (the same name, like "Postgres" and "PostgreSQL"). Claude judges the rest, with the line that shows it and one short reason. Then Swak works out the score with a simple formula:

| | Points |
|---|---|
| A must-have skill | 2 |
| A nice-to-have skill | 1 |
| You have it | all the points |
| Related | half the points |
| Missing | no points |
| Each year of work you are short | minus 4 (at most minus 10) |

Claude never writes the score. **Why This Score** shows every row, so you can add it up yourself.

![Why this score](docs/screenshots/why-score.png)

Click a "Job" or "Resume" line on any piece, and Swak opens that line and lights it up:

![The proof of a skill](docs/screenshots/proof.png)

### Check and Change

Is a fit wrong? Click **Change**. Is it right? Click **Right**. Do you have a skill your resume doesn't show? Click **I have this**. It counts, but Swak tells you to add it to your resume. The score changes at once.

![I have this](docs/screenshots/your-word.png)

### Close the Gaps

For each missing skill, Swak gives a tip: how to **show** it (a better way to write one of your own lines, only if it is true) or how to **learn** it (steps, a small project, how long it takes, and a free place to learn).

![Close the gaps](docs/screenshots/gaps.png)

### Resume Builder

Swak can also **write your resume** for the job you want. Open **Resumes** and press **Resume Builder**:

- **Improve for a job:** pick one of your resumes and a saved job (or just type a job title, like "Data Analyst"). Claude writes a new version for that job. Your original stays as it is.
- **Create from scratch:** no resume yet? Answer a short form about your jobs, schooling and skills, and Claude writes your first resume.

Claude may only use **your own facts**. Every bullet shows the line it came from, and Swak's code checks that no new number, skill, job title, company, school or year was added. Does the job ask for a skill your resume doesn't show? Swak **asks you**: "Do you have Tableau? Tell where you used it." Your answer becomes a fact, and Claude writes the resume again with it.

![The Resume Builder](docs/screenshots/builder.png)

Change anything you like. Then **save it as a new resume**: Swak matches your old and your new resume with the job, and shows the score **before and after**. Download it as a **Word** file, or print it as a **PDF**. Your name and contact details are only used for the download. Claude never sees them.

![A resume draft, with the score before and after](docs/screenshots/draft.png)

![The resume, ready to print](docs/screenshots/draft-print.png)

![Create a resume from scratch](docs/screenshots/builder-create.png)

### One Resume, Many Jobs

Choose a resume, and Swak ranks all your saved jobs. A real score shows for jobs you matched. A quick guess (with ~) shows for the others.

![Jobs ranked for a resume](docs/screenshots/jobs.png)

**Compare** puts two jobs side by side, skill by skill:

![Compare two jobs](docs/screenshots/compare.png)

## LinkedIn, JobStreet and Other Job Sites

**Can Swak connect to LinkedIn or JobStreet?** Not directly. LinkedIn's job API is only for its partners, and its rules don't allow robots to copy its pages. JobStreet's API is for employers who post jobs. So Swak gives you four other ways to bring jobs in:

1. **Paste** the job post, or upload it.
2. **Import from a link.** Many job sites (JobStreet, Kalibrr, company career pages) put the job's details inside the page. Swak reads them. LinkedIn usually says no, because you must be logged in.
3. **The Send to Swak button.** Put it in your browser's bookmarks once. When you read a job on LinkedIn or JobStreet, click it. The job opens in Swak, and you check it and press Save. It is like copy and paste: it only reads the page you are looking at.
4. **Discover Jobs.** This is the second tab of Jobs. Swak searches free job sites (Remotive, and Jooble with a free key) and gives every result a quick fit.

![Add a job](docs/screenshots/add-job.png)

![The Send to Swak button](docs/screenshots/send-to-swak.png)

![Discover Jobs](docs/screenshots/find.png)

## The Swak API

Your other apps can use Swak too. Go to **Settings > Developer** and make a key. Send a resume and a job, and you get back the score and every skill with its proof, as JSON. The guide on the same page has steps you can open one by one.

![The Swak API](docs/screenshots/api.png)

## The Quality Lab

How good is Claude's work? The Quality Lab is a tool for the person who runs Swak, so only the **admin** sees it, in **Settings > Quality Lab**. Job seekers and the demo don't see it. It shows every run: how many tries, which problems the checks found, and what it cost. The **Test Set** has 8 resume and job pairs with known right answers. Run it to compare two prompts or two models.

![The test set](docs/screenshots/lab-tests.png)

![Every run](docs/screenshots/lab-runs.png)

![The problems the checks found](docs/screenshots/lab-problems.png)

## How Swak Checks Claude

Every answer from Claude goes through **three checks**:

1. **The shape.** The answer must be JSON in the right shape. The Claude API makes sure of this ("structured outputs").
2. **The rules.** Lengths, dates and numbers must make sense. Pydantic checks this.
3. **The proof.** Every quote must really be on its line. Swak's own code checks this.

If something is wrong, Swak tells Claude what is wrong and asks again (at most 3 tries). If a doubt is still there after that, Swak shows it to you with a "Check this" note.

## Try It

Open the site and click **Try the demo**. You are Bea Santos, a junior data analyst. Her resumes and saved jobs are already matched. The demo is yours for 24 hours.

![The login page](docs/screenshots/login.png)

![Home](docs/screenshots/home.png)

Settings has one page for each part: Account (your name, password, recovery code, log out, and at the bottom, delete your account), Preferences (time zone and dark mode), Send to Swak, Developer (the API) and Plan and Usage (your Claude turns for today). Your older matches are in **Match history** on Home.

![Settings](docs/screenshots/settings.png)

It works on phones too, and it has a dark mode (in Settings). On a phone:

- Four tabs sit at the bottom of the screen and are always there: **Home, Resumes, Jobs and Profile**. Profile (your letter) opens Settings. Its menu is one row: slide it sideways to see the rest.
- Lists like Jobs and Match History show each row as a small card.
- On a long match page, the buttons under the score jump to the skills, Close the Gaps and Why This Score.
- Menus like "Change" open at the bottom of the screen, near your thumb. Tap the dark part of the page to close them.

![On a phone](docs/screenshots/phone-match.png)

![Jobs on a phone](docs/screenshots/phone-jobs.png)

![The Change menu on a phone](docs/screenshots/phone-change.png)

![Profile and Settings on a phone](docs/screenshots/phone-profile.png)

![Dark mode](docs/screenshots/match-dark.png)

## Tools

| What | Tool | Why |
|---|---|---|
| Language | Python 3.13 | The whole app |
| Web framework | Flask | The pages and the API |
| AI | Claude Opus 5.5 (Anthropic API, `anthropic` SDK) | Reads documents, judges skills, writes tips and resumes |
| Answer shapes | Pydantic | Checks Claude's answers |
| PDF files | pypdf | Reads text from PDF resumes |
| Word files | python-docx | Reads .docx resumes, writes the Resume Builder's download |
| Job pages | Requests, Beautiful Soup | Imports a job from its link |
| Database | SQLite (on your PC), PostgreSQL on Neon (live) | Keeps accounts, documents and matches |
| Database code | SQLAlchemy, Alembic | Tables and their changes |
| Pages | HTML, CSS, a little JavaScript | Every page also works without JavaScript |
| Fonts | Fredoka, Nunito | Round and friendly |
| Hosting | Render | Runs the website |
| Checks | The tests (202 of them), pytest | They never call Claude or the internet |

## Run It on Your PC

```
cd C:\Users\USER\Documents\Workspace\AI_resume_job_matcher
```

```
.venv\Scripts\flask --app swak upgrade-db
```

```
.venv\Scripts\flask --app swak run --debug --port 5017
```

Open http://127.0.0.1:5017. Without an `ANTHROPIC_API_KEY` in `.env`, Swak runs in **practice mode**: free, with simple answers made from the documents' own words. To put Swak on the internet, read `docs/DEPLOY.md`.
