# Job Radar

A daily job scanner built around **my** profile: a backend / distributed-systems engineer
(Java, Kafka, Spring Boot, AWS) with data, platform and agentic-AI experience, targeting junior
to staff SWE roles anywhere in the US.

Every run it:

1. **Pulls the last 24 h of postings** from ~45 companies: my preferred list (Stripe, Databricks,
   Anthropic, Confluent, Okta, NVIDIA, Amazon), fintech (Robinhood, Adyen, Coinbase, Brex,
   Affirm, Chime, Plaid…), infra/data (Datadog, Cloudflare, MongoDB, Twilio…) and consumer companies
   at scale. It uses public JSON endpoints: Greenhouse, Lever, Ashby, Workday and amazon.jobs.
2. **Keeps my role families**: SWE / SDE, backend, full-stack, platform, infra, distributed systems,
   SRE, data engineering, and AI/ML engineering. It drops intern, principal and manager roles,
   hardware/embedded and mobile roles, and QA/sales/solutions roles.
3. **Filters out roles I can't take**: security clearance, US-citizens-only / ITAR / green-card-only,
   outside the US, listed max salary under $120K, or asking for more than 9 years.
4. **Scores every role against my 5 resumes** (the same tracks as my resume builder):
   `AI` (agentic/LLM) · `Dist` (distributed systems) · `Data` (data eng) · `Platform` · `FullStack`.
   A track's score is the % of the job's key skills that appear on that resume. The best track is the resume to send.
5. **Ranks by "Best for me"**: the match score, +10 for a preferred company, −12 if the posting says
   it won't sponsor (I'll need H-1B in ~2027), +4 if it says it will, a penalty for levels or experience
   outside my range, and a small boost for postings under 12 hours old.
6. **Builds the dashboard**, and through `serve`, **one-click tailored resumes** and **tracker logging**.

It never applies for me. I review each role and click Apply myself.

## Files that are me

| file | what |
|---|---|
| `profile.yaml` | my experience, projects, education, and the 5 resume tracks (skills line + bullets). This is the single source of truth for scoring **and** resume generation |
| `contact.private.yaml` | name / phone / email / links for resume headers. Git-ignored; see `contact.example.yaml` |
| `config.yaml` | companies, role regexes, filters, tracker path, roles already applied to (from Notion) |

When I add a skill or a bullet to `profile.yaml`, both the scores and the generated resumes pick it
up. After editing, run `python -m radar rescore`.

## Use

```bash
cd job-radar
pip install -r requirements.txt
cp contact.example.yaml contact.private.yaml   # fill in, once
python -m radar check        # which boards resolve (fix or remove slugs that fail)
python -m radar run          # fetch + score → site/index.html
python -m radar top          # morning shortlist in the terminal
python -m radar serve        # http://localhost:8765
```

On the `serve` dashboard:
- **Apply →** opens the posting, marks the role applied, and appends a row to
  `~/Claude/Projects/System/Job_Tracker.xlsx` (same columns as my job-scanner skill; duplicates are skipped).
- **Resume ↓** downloads a 1-page DOCX built from the best-fit track. The bullets and skill groups
  that mention the job's key skills move to the top. Nothing is added that isn't already in
  `profile.yaml`. A copy is saved to `~/Claude/Projects/System/Resumes/`.

Other commands: `resume <job-id>` (the same DOCX from the terminal), `applied <job-id> [--undo]`,
`rescore`, `demo` (sample data, no network).

## Every morning

On my Mac (recommended, since the tracker and resumes folder live there):

```cron
0 8 * * *  cd ~/code/chesspractice/job-radar && /usr/bin/python3 -m radar run >> data/cron.log 2>&1
```

There is also `.github/workflows/job-radar.yml`, which runs daily at 8 AM Pacific once this is merged to
`main`. It keeps history in the Actions cache (not in git) and uploads the dashboard as a run artifact.

## Privacy

This repo is public. `profile.yaml` contains resume content only (no phone, email or address).
Contact details, job data and generated resumes are git-ignored. To keep the profile off GitHub
too, make the repo private or move `profile.yaml` out and point `profile:` in `config.yaml` at it.

## Adding companies

| ATS | careers URL | `config.yaml` entry |
|---|---|---|
| Greenhouse | `job-boards.greenhouse.io/<board>` | `greenhouse: [{board: <board>, name: X}]` |
| Lever | `jobs.lever.co/<company>` | `lever: [{company: <company>}]` |
| Ashby | `jobs.ashbyhq.com/<org>` | `ashby: [{org: <org>}]` |
| Workday | `<tenant>.wd5.myworkdayjobs.com/<Site>` | `workday: [{url: <url>, search: "software engineer"}]` |
| Amazon | amazon.jobs | `amazon: [{query: "software development engineer"}]` |
| Google / Meta / Apple / Microsoft / Netflix | no public API | `apify: [{actor: ..., input: {...}}]` + `APIFY_TOKEN` |

## Tests

```bash
python -m unittest discover -s tests
```

The 34 tests run offline against fixture payloads. They include checks that my real profile routes
Kafka/microservices roles to the Dist resume, Spark/Airflow roles to Data, LLM/RAG roles to AI, and React roles to FullStack.
