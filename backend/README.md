# Pathway API

## Run locally

From the workspace root, create and activate a virtual environment, install the API dependencies, and run the server:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m uvicorn backend.app.main:app --reload --port 8000
```

The API health check is `http://localhost:8000/api/health`; interactive API docs are at `http://localhost:8000/docs`.

In a second terminal at the project root, install and run the React frontend:

```powershell
npm install
npm run dev -- --host 127.0.0.1
```

Open `http://localhost:5173`. Use `npm run build` to produce the frontend production build. The Vite development server proxies `/api` requests to FastAPI on port 8000. `npm run dev:api` starts that API with the project virtual environment when available on Windows or Unix.

## Security/configuration

Copy `backend/.env.example` to `.env`. For production, set `APP_ENV=production`, set `JWT_SECRET` to a randomly generated value of at least 32 bytes (for example, `python -c "import secrets; print(secrets.token_urlsafe(48))"`), and configure a bootstrap administrator email/password. Startup refuses the development fallback or weak secrets. Passwords are PBKDF2-HMAC-SHA256 hashed with per-user salts. Login failures are rate-limited per client IP and per account over a 15-minute window. Admins cannot be self-registered. Use HTTPS, a managed database, private object storage, and backups before public deployment.

For a separate production frontend and API, set `VITE_API_URL` at frontend build time to the API base (for example `https://api.example.com/api`), set `FRONTEND_ORIGINS` to the exact frontend origin, and use `SESSION_COOKIE_SECURE=1` with `SESSION_COOKIE_SAMESITE=none` when the sites are cross-site. Production startup requires `DATABASE_PATH` and `UPLOAD_DIR` to be explicitly configured on persistent storage. The backend currently uses SQLite, so run one API instance with a durable disk; multi-instance deployment needs a real PostgreSQL migration and private object-storage adapter, which this project does not yet include.

Password recovery uses single-use, 30-minute hashed reset tokens and sends links through SMTP. Set `SMTP_HOST`, `SMTP_PORT`, optional credentials, `SMTP_FROM`, and `PUBLIC_APP_URL` in `.env`; reset requests return the same message whether or not an account exists. Without SMTP configured, recovery mail is disabled. A password reset invalidates existing sessions.

## First administrator and admin dashboard

Create the first administrator from the project root after installing dependencies and configuring the local database:

```powershell
python -m backend.create_admin
```

The script asks for the email, display name, and a 16-character-minimum password using a hidden prompt. It stores only the existing PBKDF2 password hash and refuses to run if any administrator already exists. Do not put an admin password in a command argument or commit it to `.env`. Admin accounts cannot be registered through the public sign-up form. Sign in with the new account to see the Admin dashboard. It displays account/job/application counts and the average match score for applications that have a stored resume; administrators can deactivate accounts (which revokes active sessions) and soft-remove or restore jobs. Job removal preserves application history and survives public-feed refreshes.

## Job data

Live jobs come from public job boards: Arbeitnow (Europe), Arbeitnow UK, Remote OK and Jobicy (remote roles worldwide). The API fetches them in a background thread when it starts and again every `LIVE_JOBS_REFRESH_MINUTES` (default 30, minimum 10); set `LIVE_JOBS_AUTO_SYNC=0` to turn this off. `POST /api/jobs/sync` (the "Refresh live jobs" button) runs the same refresh on demand but skips boards fetched in the last 5 minutes, and a board that fails is retried after 10 minutes without stopping the others. `GET /api/jobs/live?since=<ISO time>` is a cheap status call: last sync time, per-board job counts and errors, and how many jobs arrived after `since`. The job feed polls it every minute and offers a "Show N new jobs" button. Listings keep their source credit and link back to the original posting, default to a 45-day expiry when the provider gives no closing date, and are deactivated when a complete provider refresh no longer includes them. Operator-configured Greenhouse public job boards can be added through `GREENHOUSE_BOARDS=Employer:board-token,Another Employer:board-token`; employers have separate board tokens, so this does not create a complete worldwide feed. Remotive was not added: its API terms forbid showing its jobs on sites that collect sign-ups. Confirm providers' commercial-use terms before public/commercial launch. Indian government portals are returned as direct official links in `GET /api/jobs/sources`; the pages are not scraped because a consolidated, documented public feed was not verified. Use the authority's own application page to apply and confirm deadlines there.

External provider availability depends on network access from the backend host. If a provider is unavailable, its source status records the error and manually posted employer listings continue to work.

## NLP

The core API works with deterministic skill-overlap and TF-IDF fallback matching and gives resume structure suggestions. For spaCy entities and Sentence-BERT semantic scoring, install `backend/requirements-nlp.txt`; set `SENTENCE_TRANSFORMER_MODEL` and install a spaCy model such as `en_core_web_sm`. Enabled models load once at API startup and readiness is reported by `/api/health`; ensure the Sentence-BERT model is cached or reachable before starting the service. Responses identify which match method was used. `python -m backend.benchmark` runs a synthetic 30-resume / 10-job repeatable evaluation; it is a code check, not evidence of hiring accuracy. Replace or supplement generated records with a reviewed, consented 30–50 resume/job dataset before reporting project evaluation results.

## Resume quality score

Pathway shows one 0–100 score, calculated in code as the weighted mean of the available components: resume sections 20%, grammar/spelling 25%, ATS formatting 20%, selected-job skill match 20%, and quantified achievements 15%. When no vacancy is selected, skill match is not applicable and the remaining weights are renormalized to 100%. The grammar component uses the local LanguageTool engine; if it cannot start, conservative built-in checks run and the component identifies that limited fallback. The ATS component checks extracted text structure, long lines, table-like content, and contact email; it is not a guarantee of any employer's ATS result.

`language-tool-python` starts a local LanguageTool process once during API startup. Pathway never uses the public LanguageTool API. The first run downloads the selected LanguageTool engine to the local cache. Set `LANGUAGETOOL_VERSION` to a Java-compatible version for your installed runtime.

## Optional NVIDIA hosted AI

The backend can use NVIDIA NIM through its OpenAI-compatible chat endpoint. Keep `NVIDIA_API_KEY` only in the private backend environment (for local use, `backend/.env`); never add it to React, a Vite `VITE_*` variable, Git, or a backup. Set `AI_PROVIDER=nvidia` and choose an available `NVIDIA_MODEL`; if a key is configured and `AI_PROVIDER` is unset, NVIDIA is selected automatically. Restart the API after changing configuration. The AI review, assistant, and roadmap ask before each remote call because resume text and related job context are sent to NVIDIA. The deterministic score and grammar checks remain in Pathway. Rotate any key pasted into chat or committed to source control before use.

## Local Ollama resume review

Install and start Ollama, then ensure the configured model is present (`ollama list`). Set these values in `backend/.env` (the project-root `.env` is also supported):

```dotenv
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:1.5b
LLM_TIMEOUT=120
```

Restart the FastAPI backend after changing configuration. The default `qwen2.5:1.5b` suits 8 GB laptops (a 3B model timed out on one). Larger choices include `llama3.2:3b`, `qwen2.5:3b`, `qwen2.5:7b`, and the custom `pathway-reviewer` model below. `GET /api/llm/health` reports Ollama connectivity and whether the configured model is installed. Ollama URLs are restricted to loopback hosts; Pathway refuses to send resume data to a remote Ollama endpoint. The score is calculated in Pathway. Ollama supplies evidence-based writing suggestions, strengths, selected-job skill keywords, and an optional revised summary. Every suggested original phrase must occur in the resume and the fix must differ meaningfully. If Ollama is unavailable, the local rule-based review remains available.

The review prompt is maintained in `backend/app/prompts/resume_review.txt`. To build the custom model from the matching Modelfile:

```powershell
ollama create pathway-reviewer -f backend\Modelfile
```

Then set `OLLAMA_MODEL=pathway-reviewer` in `backend/.env` and restart FastAPI. `backend/compare_review_models.py path\to\resume.pdf --model-a llama3.2:3b --model-b pathway-reviewer` compares two locally installed models on the same local resume. It refuses non-local Ollama URLs. Use PDF, DOCX, or TXT; output includes quoted feedback, so keep the terminal output private.

“Keywords to consider” only uses the selected vacancy's explicit skills. Without a selected vacancy, it asks the candidate to choose one and returns no keywords. Previously the page selected the first job automatically; a “Legal” chip could therefore come from that vacancy's structured skills, rather than from the resume. The page now requires an explicit selection and filters model output against that job's exact skills.

## Career assistant and roadmap

Candidates can use the AI Career Assistant page. `POST /api/assistant` uses the latest parsed resume, candidate skills, optional selected vacancy, and calculated skill gaps as context for a short Ollama chat answer. The browser keeps the visible conversation history in memory for the current page session and submits only the last 10 messages. If Ollama is unavailable, the endpoint returns a clear 503 response; the UI keeps the conversation and displays the error. Resume context is restricted to loopback Ollama by code.

The Career roadmap page requires an explicitly selected vacancy. `POST /api/roadmap` retrieves free learning resources from `backend/app/resources/learning_resources.json`, adds those resources and the selected role's skill gaps to the local Ollama prompt, and validates returned skill/resource IDs. If Ollama cannot respond, Pathway builds a simple weekly plan from the same local resources. Completed task checkboxes are saved in the browser profile's local storage.

## Tailor my resume to a job

Candidates open **Tailor resume** on a private-sector job (Job feed or Job matches), or **Tailor to any job ad** on Job matches to paste an ad from anywhere. `POST /api/resume/tailor` compares the latest resume with that job and returns, without any AI call: the match now and the match if the missing skills were added, skills the resume shows only indirectly (Django proves Python) to name explicitly, missing skills with learning tips, the resume lines closest to the job by Sentence-BERT, vague wording, and edits that cannot add facts (`Built Django apps` -> `Built Python (Django) apps`).

With `use_ai: true` the model also rewrites the most relevant lines (`app/prompts/tailor_resume.txt`). Small local models invent facts readily, so every rewrite is checked by `check_tailored_rewrite` and dropped if it names a skill that is not in its own line (or implied by it), adds a number that is not on the resume (placeholders such as `[X%]` are allowed), copies words from the job ad that are not on the resume, drops most of the original line, or changes nothing. In testing with `qwen2.5:1.5b`, most raw rewrites failed this check; the response reports how many were removed.

The button is labelled **Prepare to apply**, and the same dialog has two more tabs:

- **Cover letter**: `POST /api/resume/cover-letter` (same body as tailor) drafts a letter from resume facts only: the candidate's name, the job skills the resume shows, and up to three resume lines closest to the job, preferring lines that describe work (`Built ...`) over summaries. The letter is editable, can be copied or downloaded, and on jobs posted on Pathway it can be sent as the application's cover note. With `use_ai: true` the model rewrites it (`app/prompts/cover_letter.txt`); `check_cover_letter` keeps the plain draft if the rewrite names a tool or skill not on the resume (soft skills such as communication are allowed), adds a number, leaves placeholders, drops the candidate's name, or falls outside 90-420 words.
- **Interview prep**: `POST /api/resume/interview-prep` returns likely questions grouped as About you, Skills you have, Gaps to prepare for, Exam topics (government jobs), Behaviour and Your questions. Each tip points to the resume line that best shows the skill, or gives a learning plan for a missing one. No AI call.

## Skills employers ask for

`GET /api/insights/skill-demand?role=&limit=` counts how many active jobs ask for each skill, optionally only jobs whose title contains `role`, and marks the ones on the candidate's latest resume. Job boards tag listings with departments ("Sales", "Remote"), so skills are read from each ad's title and description with one combined pattern (`prose_skills`, about 4 seconds for 5,000 jobs) that skips aliases which are also everyday words ("go", "express"). Skills are split into technical and general (communication, sales). Results are cached for 10 minutes, and the background sync loop keeps the all-jobs count warm. Shown on **Resume insights**.

## Matching evaluation

```powershell
.\.venv\Scripts\python.exe backend\evaluate_matching.py
```

Ranks all 14 jobs for each of 26 fictional, hand-labelled resumes in `evaluation_data/match_benchmark.json` and writes `MATCHING_EVALUATION.md`: Top-1 hit, Recall@3, nDCG@3, MRR and pairwise AUC for TF-IDF, skill overlap with and without skill implication, Sentence-BERT alone, and both production scorers; bootstrap confidence intervals; a sweep of the skill/semantic weighting with a leave-one-out check; and the top 3 jobs per resume. It uses a temporary database and runs offline in about 20 seconds once the model is cached.

## Data and files

SQLite and uploaded resume files live under `backend/data` by default and are ignored by version control. Move to PostgreSQL and private object storage for multi-user hosting. Scanned image PDFs are rejected with an OCR explanation; only text-based PDF/DOCX/TXT is parsed in this iteration.

The Resume insights page asks for consent before upload and explains recruiter access when an application includes a resume. Age and category are only used for government eligibility checks and are not returned in recruiter applicant details. Candidates can delete every stored resume from Resume insights. The endpoint removes uploaded files, extracted resume rows, and detaches resumes from past applications. The local MVP does not encrypt SQLite or files at rest; do not store real resumes on a shared computer.

## Real-data evaluation

`python -m backend.evaluate_consent_dataset path\to\consented.jsonl` reports aggregate skill extraction recall, precision@3, recall@3, and NDCG@5. It requires 30–50 resume records, `consent: true` on each, readable `resume_text`, and at least two labeled jobs with one `relevant: true`. Each job uses `job_id`, `title`, `description`, `skills`, and `relevant`. Do not commit names, emails, phone numbers, or raw resumes; keep evaluation data private and report aggregates only. No real consented evaluation data is included in this repository, so project accuracy must not be claimed until a suitable dataset is supplied and reviewed.

### Full local Kaggle category evaluation

The full Kaggle dataset is expected under `data/resume-dataset/` and is ignored by Git. Install the optional NLP requirements and ensure the configured Sentence-BERT weights are already cached locally. Start local Ollama with the configured review model installed, then run from the project root:

```powershell
python -m backend.evaluate_full_resume_dataset
```

The script processes every labeled CSV row (Pathway text extraction on CSV text first, then the matching PDF if the text is missing or unreadable), requires Sentence-BERT readiness, and uses a fixed seed 42 stratified 80/20 split. It stops instead of downloading/falling back if embeddings are unavailable. Results include top-1/top-3 accuracy, macro F1, per-category metrics, confusion matrices and the five most confused pairs for the original classes and the 7 broader groups in `backend/evaluation_category_groups.json`. It exports a 30-resume skills audit. It runs local Ollama review on ten resumes after stripping the header/contact details; the CSV stores only scores, model feedback, anonymous row IDs and categories. The tracked aggregate-only summary is `backend/evaluation_report.md`; detailed per-row files stay under ignored `backend/evaluation_results/`.

These are resume-category classification results, not job-match accuracy or hiring outcomes. Inspect the 30-row skills audit manually to calculate extraction precision/recall; do not describe those values until the labels are reviewed.

### Labeled resume-job pairs

Copy `backend/resume_job_pairs_template.csv` to the ignored `backend/resume_job_pairs.csv`. Add one row per resume/job pair with a stable anonymous `resume_id`, a `job_id`, local resume text, job title/description, semicolon-separated job skills, and an integer relevance grade (`0` irrelevant, higher means more relevant). Do not add identifiable resumes to a shared repository. Run:

```powershell
python -m backend.evaluate_resume_job_pairs
```

The evaluator compares keyword overlap, TF-IDF cosine, Sentence-BERT cosine, and Pathway's hybrid score and writes aggregate precision@3, recall@3, and NDCG@3 by method. It keeps text in memory and writes no resume text or pair identifiers to metrics. Sentence-BERT must be cached and ready; the evaluator is offline and has no fallback.

### Local-only and known evaluation limits

Resume parsing, Sentence-BERT embeddings, LanguageTool, and Ollama review run on the project machine. When Ollama is selected, resume review/assistant calls are restricted to loopback Ollama; when NVIDIA is selected, the app requests explicit confirmation before sending resume context to the hosted provider; the Kaggle evaluator disables Hugging Face downloads. The Kaggle set is a category-labeled collection and may have duplicate/templated records, noisy labels, or personally identifying content. Aggregate classification is not evidence of candidate qualification, ATS performance, or job fit. The review sample strips likely header and direct contact fields, but inspect the generated anonymized suggestions before sharing them. Keep all raw data and detailed evaluation artifacts private.
