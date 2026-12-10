# Job Radar

A daily job scanner built around **my** profile: a backend / distributed-systems engineer
(Java, Kafka, Spring Boot, AWS) with data, platform and agentic-AI experience, targeting junior
to staff SWE roles anywhere in the US.

Goal: **interviews this month.** A year of data (≈1,100 applications, ≈2% interview rate, half of
interviews from recruiter inbound) says more volume isn't the lever. Conversion is. So Job Radar ranks for:

- **Warm leads first.** Companies where you've interviewed or done an OA (`history.private.yaml`, plus
  interview emails Gmail sync detects) are never hidden and get +15.
- **Freshness.** Applications in the first day get read: < 24 h +12, < 3 days +6, > 30 days −10.
- **Fit over count.** The queue only takes roles ≥ 65% match. `today.csv` is the top 25, each with a
  ready-to-send referral note (≤ 300 chars, fits a LinkedIn connection request).
- **New companies.** Each company once (applied in the last ~6 months → hidden until Jan 31).

Every run it:

1. **Reads Gmail** (headers only) for application confirmations and rejections, whichever tool
   sent the application, and adds those companies to the applied list (`data/applied_companies.json`).
2. **Scans every open role**, not just today's postings, on ~40 configured boards plus everything
   `radar discover` found among ~500 candidate companies (`boards/candidates.yaml`). Roles drop off when they close.
3. **Keeps my role families** (SWE / backend / platform / distributed / data / AI-ML / full-stack, junior to staff, US only)
   and **filters out** clearance, citizenship-only, low-salary and 10+-year roles.
4. **One application per company.** Once a company is on the applied list, all its other roles are
   hidden until 2027-01-31 (`one_per_company` in config). Name variants count as the same company
   (Amazon / AWS / Amazon.com Services LLC; Facebook / Meta).
5. **Scores every role against my 5 resumes** and ranks them by priority (match, +10 preferred company, −12 for no
   visa sponsorship, level fit, freshness). `radar explain <id>` shows the math.
6. **Writes the queue**: `site/queue.csv` has the single best role at each company not yet applied to,
   best first. `site/applied_companies.txt` is the blocklist. Point any auto-apply tool at these two files.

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
./setup_mac.sh               # venv, Gmail app password → Keychain, gmail-sync, discover, first run, 8 AM cron
python -m radar top          # best role at each company you haven't applied to
python -m radar serve        # http://localhost:8765 ("One per company" view is on by default)
python -m radar companies    # who you've applied to (and from where); --add / --remove to correct it
python -m radar discover     # re-probe boards/candidates.yaml after adding companies to it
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
