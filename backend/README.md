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

## Security/configuration

Copy `backend/.env.example` to `.env`. For production, set `APP_ENV=production`, set `JWT_SECRET` to a randomly generated value of at least 32 bytes (for example, `python -c "import secrets; print(secrets.token_urlsafe(48))"`), and configure a bootstrap administrator email/password. Startup refuses the development fallback or weak secrets. Passwords are PBKDF2-HMAC-SHA256 hashed with per-user salts. Login failures are rate-limited per client IP and per account over a 15-minute window. Admins cannot be self-registered. Use HTTPS, a managed database, private object storage, and backups before public deployment.

Password recovery uses single-use, 30-minute hashed reset tokens and sends links through SMTP. Set `SMTP_HOST`, `SMTP_PORT`, optional credentials, `SMTP_FROM`, and `PUBLIC_APP_URL` in `.env`; reset requests return the same message whether or not an account exists. Without SMTP configured, recovery mail is disabled. A password reset invalidates existing sessions.

## Job data

`POST /api/jobs/sync` imports public listings from Arbeitnow and its UK feed. Listings show source and posting date, default to a 45-day expiry when the provider gives no closing date, and are deactivated when a complete provider refresh no longer includes them. Operator-configured Greenhouse public job boards can be added through `GREENHOUSE_BOARDS=Employer:board-token,Another Employer:board-token`; employers have separate board tokens, so this does not create a complete worldwide feed. Refreshes are cached for six hours and original apply links and provider attribution are retained. Confirm providers' commercial-use terms before public/commercial launch. Indian government portals are returned as direct official links in `GET /api/jobs/sources`; the pages are not scraped because a consolidated, documented public feed was not verified. Use the authority's own application page to apply and confirm deadlines there.

External provider availability depends on network access from the backend host. If a provider is unavailable, its source status records the error and manually posted employer listings continue to work.

## NLP

The core API works with deterministic skill-overlap and TF-IDF fallback matching and gives resume structure suggestions. For spaCy entities and Sentence-BERT semantic scoring, install `backend/requirements-nlp.txt`; set `SENTENCE_TRANSFORMER_MODEL` and install a spaCy model such as `en_core_web_sm`. Enabled models load once at API startup and readiness is reported by `/api/health`; ensure the Sentence-BERT model is cached or reachable before starting the service. Responses identify which match method was used. `python -m backend.benchmark` runs a synthetic 30-resume / 10-job repeatable evaluation; it is a code check, not evidence of hiring accuracy. Replace or supplement generated records with a reviewed, consented 30–50 resume/job dataset before reporting project evaluation results.

## Local Ollama resume review

Install and start Ollama, then ensure the configured model is present (`ollama list`). Set these values in `backend/.env` (the project-root `.env` is also supported):

```dotenv
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3.2:3b
LLM_TIMEOUT=120
```

Restart the FastAPI backend after changing configuration. `GET /api/llm/health` reports Ollama connectivity and whether the configured model is installed. Signed-in candidates can call `POST /api/resume/review` to review their latest uploaded resume; an optional `target_job_id` adds that vacancy's skills and description to the review. The score and rule checks are calculated in Pathway; Ollama supplies writing suggestions, strengths, missing target keywords, and a revised summary. When Ollama is unavailable or times out, the API returns the rule-based score and checks with a clear fallback message. The review text is sent to the configured Ollama service, which is local by default; review its configuration before using a remote Ollama URL. The first review may take up to the configured timeout while the model loads.

## Data and files

SQLite and uploaded resume files live under `backend/data` by default and are ignored by version control. Move to PostgreSQL and private object storage for multi-user hosting. Scanned image PDFs are rejected with an OCR explanation; only text-based PDF/DOCX/TXT is parsed in this iteration.

Candidates can delete every stored resume from Resume insights. The endpoint removes uploaded files, extracted resume rows, and detaches resumes from past applications. The local MVP does not encrypt SQLite or files at rest; do not store real resumes on a shared computer.

## Real-data evaluation

`python -m backend.evaluate_consent_dataset path\to\consented.jsonl` reports aggregate skill extraction recall, precision@3, recall@3, and NDCG@5. It requires 30–50 resume records, `consent: true` on each, readable `resume_text`, and at least two labeled jobs with one `relevant: true`. Each job uses `job_id`, `title`, `description`, `skills`, and `relevant`. Do not commit names, emails, phone numbers, or raw resumes; keep evaluation data private and report aggregates only. No real consented evaluation data is included in this repository, so project accuracy must not be claimed until a suitable dataset is supplied and reviewed.
