# Put Swak on the Internet

Swak runs on **Render** (the web server) and **Neon** (the PostgreSQL database). Both have free plans. Claude needs an **Anthropic API key**, which is paid by use. You need about 30 minutes.

Never paste a password, an API key or a connection string into a chat, an issue or a commit. Keep them only in Render and on your PC.

## Part 1: The Claude API Key

1. Go to https://platform.claude.com and log in.
2. Open **Billing** and add a little credit (for example $5). One match with Claude Opus 5.5 costs about 5 to 15 cents (reading the resume and the job, and judging the skills).
3. Open **API keys** and click **Create key**. Name it `swak`. Copy the key (it starts with `sk-ant-`). You see it only once.
4. On your PC, make a file called `.env` in the project folder (copy `.env.example`) and put the key after `ANTHROPIC_API_KEY=`. Git never uploads `.env`.

Try it on your PC first. It makes ONE real match of a test case (a few cents) and prints what happened. Press Enter after each line:

```
cd C:\Users\USER\Documents\Workspace\AI_resume_job_matcher
```

```
.venv\Scripts\flask --app swak try-claude --case data
```

You should see the calls, the tokens, the cost, the score and each skill's fit, and "Passed the test case."

## Part 2: The Database (Neon)

1. Go to https://neon.tech and log in.
2. Click **New Project**. Name: `swak`. Region: **AWS Asia Pacific (Singapore)** (close to Render's Singapore servers).
3. Open **Connection Details**. Choose **Pooled connection**. Copy the connection string. It starts with `postgresql://`.

## Part 3: The Web Server (Render)

1. Go to https://render.com and log in with GitHub.
2. Click **New** and then **Blueprint**.
3. Choose the repo **jcatibog014/AI_resume_job_matcher**. Render reads `render.yaml`.
4. Render asks for the values marked "sync: false":
   - `DATABASE_URL`: paste Neon's connection string from Part 2.
   - `ANTHROPIC_API_KEY`: paste your key from Part 1.
   - `JOOBLE_API_KEY`: optional. Ask for a free key at https://jooble.org/api/about and paste it, or leave it empty.
   - `BASE_URL`: leave empty for now.
5. Click **Apply**. Render builds the app and makes the tables by itself (`upgrade-db`).
6. When it says **Live**, copy the site's address (like `https://swak-xxxx.onrender.com`).
7. In Render, open the service, then **Environment**. Set `BASE_URL` to that address. Save. Render restarts the app. (The Send to Swak button and the API guide use this address.)

The limits are in **Environment** too: `DAILY_CAP_CENTS` (the most the whole site may spend on Claude in one day; 100 = $1), `USER_MATCHES_PER_DAY` (5) and `DEMO_MATCHES_PER_DAY` (2).

## Part 4: Your Admin Login

Anyone can sign up on the site. The **admin** (you) also sees the Admin page and the Quality Lab. Make your login from your PC, on Neon's database. Press Enter after each line:

```
cd C:\Users\USER\Documents\Workspace\AI_resume_job_matcher
```

```
$env:DATABASE_URL = "paste Neon's connection string here"
```

```
.venv\Scripts\flask --app swak create-owner yourname
```

It asks for a password (twice), then shows your recovery code: write it down. If you already signed up on the site, the same command makes that account the admin. Then close this PowerShell window, so the connection string isn't kept.

## Part 5: Try It

1. Open the address and log in.
2. Add your resume (a PDF or Word file), add a job, and click **Match a resume**. It takes about a minute.
3. In **Settings**, drag the **Send to Swak** button to your bookmarks bar. Open a job on LinkedIn or JobStreet and click it.
4. Log out (in Settings) and click **Try the demo** to see what visitors see.

The free plan sleeps after 15 minutes without visitors. The first visit after that takes about a minute.

Remember: Render's free plan has 750 hours a month for all your Render apps together.
