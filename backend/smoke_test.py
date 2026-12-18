"""Repeatable end-to-end smoke check for the local FastAPI backend."""
import json
import os
import subprocess
import sys
import tempfile
import uuid
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path
from fastapi import HTTPException, Request, Response

from docx import Document

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.main import (LoginInput, compute_match, connect, evaluate_government_eligibility,
                              evaluate_private_seniority, extract_education_section, extract_experience,
                              extract_skills, check_tailored_rewrite, hash_password, jwt_secret_is_strong, login, login_rate_key, make_token, utcnow,
                              resume_score_components, fix_mojibake, parse_jobicy, parse_remoteok, store_feed,
                              check_cover_letter, prose_skills)
from backend.app import llm

BASE = os.getenv("PATHWAY_API_BASE", "http://127.0.0.1:8000/api").rstrip("/")
RUN = uuid.uuid4().hex[:10]
candidate_email = f"candidate-{RUN}@example.test"
recruiter_email = f"recruiter-{RUN}@example.test"
rate_test_email = f"rate-account-{RUN}@example.test"
admin_email = f"admin-{RUN}@example.test"
admin_id = str(uuid.uuid4())
created_job = None
extra_created_jobs = []


def request(path, method="GET", payload=None, token=None, body=None, content_type=None, expected=200, cookie=None, base=BASE):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if cookie:
        headers["Cookie"] = cookie
    if payload is not None:
        body = json.dumps(payload).encode()
        content_type = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    try:
        # Local Ollama can need up to the configured 120-second model timeout.
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=150) as response:
            raw = response.read()
            code = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        code = exc.code
    assert code == expected, f"{method} {path}: expected {expected}, got {code}: {raw[:500]!r}"
    return json.loads(raw) if raw else None


def direct_login_status(client_ip, email):
    """Call the route with an isolated client IP, without proxy/network effects."""
    scope = {"type":"http", "http_version":"1.1", "method":"POST", "scheme":"http",
             "path":"/api/auth/login", "raw_path":b"/api/auth/login", "query_string":b"",
             "headers":[], "client":(client_ip, 12345), "server":("testserver", 8000)}
    try:
        login(LoginInput(email=email, password="wrong-password"), Response(), Request(scope))
    except HTTPException as exc:
        return exc.status_code
    return 200


def main():
    global created_job
    with connect() as db:
        db.execute("INSERT INTO users(id,email,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                   (admin_id, admin_email, "Smoke Admin", "admin", hash_password("Smoke-Admin-Password-123!"), utcnow().isoformat()))
    admin_token = make_token(admin_id, "admin")
    prod_env = os.environ.copy()
    prod_env.update({"APP_ENV":"production", "JWT_SECRET":"weak-for-smoke-test", "DATABASE_PATH":str(Path(tempfile.gettempdir()) / f"pathway-prod-guard-{RUN}.db")})
    prod_env.pop("ENVIRONMENT", None)
    prod_check = subprocess.run([sys.executable, "-c", "import backend.app.main"], cwd=Path(__file__).resolve().parents[1],
                                env=prod_env, capture_output=True, text=True, timeout=20)
    assert prod_check.returncode != 0 and "requires a strong JWT_SECRET" in prod_check.stderr
    fallback = compute_match(
        "Experienced accounts assistant reconciles vendor invoices and prepares monthly reports using Excel.",
        [],
        {"title":"Accounts assistant","description":"Reconcile vendor invoices and prepare monthly reports with spreadsheets.","skills":[]},
    )
    assert fallback["method"] == "tfidf_cosine_fallback" and fallback["score"] > 0
    assert "TF-IDF cosine" in fallback["explanation"]
    assert jwt_secret_is_strong("aB3!xY9#uP4$kR7%" * 2)
    assert not jwt_secret_is_strong("short")
    assert extract_education_section("Experience\nBachelor of Commerce\nEducation\nBachelor of Commerce, 2023\nSkills\nExcel") == "Bachelor of Commerce, 2023"
    variants=extract_skills("Node NodeJS Node.js ReactJS Postgre SQL Python")
    assert "Node.js" in variants and "React" in variants and "Python" in variants
    filtered_review=llm._normalize_llm_review({
        "mistakes":[{"original":"Recieved","fix":"Received","reason":"Spelling"},
                    {"original":"words not present","fix":"new words","reason":"Hallucinated"},
                    {"original":"project work","fix":"project work","reason":"No-op"},
                    {"original":"service reporting improved","fix":"service reporting improved!","reason":"Cosmetic"}],
        "missing_keywords":["Legal","Node.js"],
    },resume_text="Recieved customer calls and improved service.",target_keywords=["Node.js"])
    assert len(filtered_review["mistakes"])==1 and filtered_review["mistakes"][0]["original"]=="Recieved"
    assert filtered_review["missing_keywords"]==["Node.js"]
    score_details=resume_score_components("Summary\nData analyst.\nExperience\nBuilt Python reports.\nEducation\nB.Com\nSkills\nPython\nuser@example.test\nImproved reporting by 30%",["Python"],["Python","SQL"])
    assert 0<=score_details["score"]<=100 and len(score_details["score_breakdown"])==7
    assert sum(c["max_points"] for c in score_details["score_breakdown"])==100
    assert sum(c["points"] for c in score_details["score_breakdown"])==score_details["score"]
    assert llm.resume_review_system_prompt().count("Example ")==6
    # Live job boards: parse saved-shape payloads offline, then check upsert + retirement.
    remoteok=parse_remoteok([{"legal":"terms"},{"id":"r1","position":"Backend Developer \u00e2\u0080\u0093 Python","company":"Acme","location":"",
        "tags":["python","django"],"description":"<p>Build APIs with Django and PostgreSQL.</p>","url":"https://remoteok.com/remote-jobs/r1",
        "date":"2026-12-15T05:40:20+00:00","salary_min":90000,"salary_max":120000}])
    assert len(remoteok)==1 and remoteok[0]["title"]=="Backend Developer \u2013 Python" and remoteok[0]["location"]=="Remote"
    assert "Django" in remoteok[0]["skills"] and remoteok[0]["salary"]=="$90,000\u2013$120,000 a year"
    jobicy=parse_jobicy({"jobs":[{"id":11,"jobTitle":"Data Analyst","companyName":"Beta","jobGeo":"India,  APAC","jobLevel":"Entry-Level, Junior",
        "jobType":["Full-Time"],"jobDescription":"<p>SQL and Excel reporting.</p>","url":"https://jobicy.com/jobs/11","pubDate":"2026-12-16T02:56:09+00:00",
        "expiryDate":"2027-01-16T23:59:59+00:00"},{"id":12}]})
    assert len(jobicy)==1 and jobicy[0]["location"]=="Remote (India, APAC)" and jobicy[0]["country"]=="India"
    assert jobicy[0]["experience_level"]=="Entry" and jobicy[0]["employment_type"]=="Full-Time" and "SQL" in jobicy[0]["skills"]
    assert fix_mojibake("Caf\u00e9 S\u00e3o Paulo")=="Caf\u00e9 S\u00e3o Paulo"
    feed_source=f"smoke-feed-{RUN}"
    store_feed(feed_source,"Smoke board",remoteok+jobicy)
    store_feed(feed_source,"Smoke board",jobicy)
    with connect() as db:
        states={r["source_id"]:r["active"] for r in db.execute("SELECT source_id,active FROM jobs WHERE source=?",(feed_source,))}
        db.execute("DELETE FROM jobs WHERE source=?",(feed_source,)); db.execute("DELETE FROM source_sync WHERE source=?",(feed_source,))
    assert states=={"r1":0,"11":1}, states
    original_ollama_url=llm.OLLAMA_URL
    llm.OLLAMA_URL="https://example.invalid"
    try:
        assert not llm.health()["reachable"]
        try:
            llm.ollama_review("synthetic private text",skills=[])
            raise AssertionError("Remote Ollama URL was not blocked")
        except RuntimeError as exc:
            assert "local Ollama" in str(exc)
    finally:
        llm.OLLAMA_URL=original_ollama_url
    unavailable = compute_match("", [], {"title":"","description":"","skills":[]})
    assert unavailable["method"] == "text_similarity_unavailable" and "not enough readable text" in unavailable["explanation"]
    health = request("/health")
    assert health["status"] == "ok" and "database_path" not in health and "database" not in health
    assert all(isinstance(health["nlp"].get(key), bool) for key in ("spacy_ready", "sentence_transformer_ready", "tfidf_fallback_ready"))
    candidate = request("/auth/register", "POST", {"email":candidate_email,"password":"Candidate-Strong-123!","full_name":"Alex Candidate","role":"candidate"}, expected=201)
    recruiter = request("/auth/register", "POST", {"email":recruiter_email,"password":"Recruiter-Strong-123!","full_name":"Riley Recruiter","role":"recruiter"}, expected=201)
    ct, rt = candidate["access_token"], recruiter["access_token"]
    assert recruiter["user"]["approved"] is False
    request(f"/admin/users/{recruiter['user']['id']}/approval", "PATCH", {"approved":True}, token=admin_token)
    login_req = urllib.request.Request(BASE + "/auth/login", data=json.dumps({"email":candidate_email,"password":"Candidate-Strong-123!"}).encode(), headers={"Content-Type":"application/json"}, method="POST")
    with urllib.request.urlopen(login_req, timeout=30) as login_response:
        set_cookie = login_response.headers.get("Set-Cookie", "")
    assert "pathway_session=" in set_cookie and "httponly" in set_cookie.lower()
    assert request("/auth/me", cookie=set_cookie.split(";", 1)[0])["user"]["id"] == candidate["user"]["id"]
    assert candidate["user"]["role"] == "candidate"
    assert request("/auth/login", "POST", {"email":candidate_email,"password":"incorrect-password"}, expected=401)["detail"] == "Email or password is incorrect"
    # Exercise both throttles with isolated synthetic IP addresses so this
    # smoke test cannot lock out a developer's normal localhost sign-in.
    for _ in range(10):
        assert direct_login_status("198.51.100.42", rate_test_email) == 401
    assert direct_login_status("198.51.100.42", rate_test_email) == 429
    for attempt in range(30):
        assert direct_login_status("198.51.100.43", f"rate-ip-{RUN}-{attempt}@example.test") == 401
    assert direct_login_status("198.51.100.43", f"rate-ip-final-{RUN}@example.test") == 429
    job = request("/jobs", "POST", {"title":"Python Data Analyst","company":"Smoke Check Co","location":"Remote","country":"Worldwide","employment_type":"Full-time","salary":"$90,000","description":"Analyze operational data and build clear reports with Python, SQL, and communication skills.","skills":["Python","SQL","Data Analysis"]}, token=rt, expected=201)
    created_job = job["id"]
    request("/jobs", "POST", {"title":"Unauthorized role","company":"Nope"}, token=ct, expected=403)
    assert request("/admin/metrics",token=admin_token)["users_total"]>=3
    assert any(item["id"]==candidate["user"]["id"] for item in request("/admin/users",token=admin_token))
    assert any(item["id"]==created_job for item in request("/admin/jobs",token=admin_token))
    request("/admin/metrics",token=rt,expected=403)
    request(f"/admin/users/{admin_id}","PATCH",{"active":False},token=admin_token,expected=400)

    doc = Document()
    doc.add_heading("Alex Candidate", 0)
    doc.add_paragraph("alex.candidate@example.test | +1 212 555 0188 | New York")
    doc.add_heading("Professional Summary", level=1)
    doc.add_paragraph("Data analyst with Python, SQL, and communication experience. Recieved the the monthly report and improved reporting time by 30%.")
    doc.add_heading("Work Experience", level=1)
    doc.add_paragraph("Data Analyst, Example Company, 2020-2025. Built Python and SQL reports, improving the team workflow by 30%.")
    doc.add_heading("Education", level=1)
    doc.add_paragraph("Bachelor of Science, 2020.")
    doc_buffer = BytesIO()
    doc.save(doc_buffer)
    boundary = "----PathwaySmoke" + RUN
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"resume.docx\"\r\nContent-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n".encode(),
        doc_buffer.getvalue(),
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    resume = request("/resumes", "POST", token=ct, body=b"".join(parts), content_type=f"multipart/form-data; boundary={boundary}", expected=201)
    assert "Python" in resume["skills"] and "SQL" in resume["skills"]
    assert resume["entities"]["education"] == ["Bachelor of Science, 2020."]
    assert not any("bachelor" in organization.lower() for organization in resume["entities"]["organizations"])
    parsed = request("/resumes/latest/parsed", "PATCH", {
        "skills":["Python","SQL","Data Analysis","Excel"],
        "organizations":["Example Company"],
        "education":["Bachelor of Science, 2020."],
        "dates":["2020-2025"],
        "qualification":"Bachelor of Science",
    }, token=ct)
    assert parsed["qualification"]["user_confirmed"] is True
    latest = request("/resumes/latest", token=ct)
    assert latest["skills"] == ["Python","SQL","Data Analysis","Excel"]
    assert 0 <= latest["strength_score"] <= 100 and len(latest["score_breakdown"]) == 7
    assert sum(c["points"] for c in latest["score_breakdown"]) == latest["score"]
    assert latest["entities"]["organizations"] == ["Example Company"]
    llm_health = request("/llm/health")
    review = request("/resume/review", "POST", {"target_job_id":created_job}, token=ct)
    assert 0 <= review["score"] <= 100 and review["review_source"] in {"ollama","rules"}, review
    assert isinstance(review["checks"],list) and isinstance(review["mistakes"],list), review
    if health["nlp"].get("language_tool_ready"):
        assert review["mistakes"] and review["mistakes"][0]["source"] == "LanguageTool", review["mistakes"]
    assert len(review["score_breakdown"]) == 7
    assert sum(c["points"] for c in review["score_breakdown"]) == review["score"]
    no_target_review=request("/resume/review","POST",{"target_job_id":None},token=ct)
    assert no_target_review["missing_keywords"] == [] and "Select a vacancy" in no_target_review["keyword_message"]
    assistant=request("/assistant","POST",{"message":"Which listed skill gap should I practice first?","target_job_id":created_job,"history":[]},token=ct)
    assert isinstance(assistant["answer"],str) and assistant["answer"].strip() and len(assistant["answer"])<=2000
    roadmap=request("/roadmap","POST",{"target_job_id":created_job},token=ct)
    assert roadmap["source"] in {"ollama","local-template"} and isinstance(roadmap["weeks"],list) and roadmap["weeks"]
    assert all(week["resources"] and all(resource["url"].startswith("https://") for resource in week["resources"]) for week in roadmap["weeks"])
    request("/assistant","POST",{"message":"Test","history":[]},token=rt,expected=403)
    request("/roadmap","POST",{"target_job_id":created_job},token=rt,expected=403)
    if llm_health["reachable"] and llm_health["model_installed"]:
        assert review["review_source"] == "ollama", review
    match = request(f"/jobs/{created_job}/match", token=ct)
    assert match["score"] > 0 and "missing_skills" in match
    tailored = request("/resume/tailor", "POST", {"job_id": created_job}, token=ct)
    assert tailored["score"] == match["score"] and tailored["checklist"] and tailored["ai_status"] == "not_requested", tailored
    pasted = request("/resume/tailor", "POST", {"title": "Django Developer", "description": "Build Django and PostgreSQL services for our clinic booking product."}, token=ct)
    assert "Django" in [item["skill"] for item in pasted["missing_skills"]] and pasted["projected_score"] > pasted["score"], pasted
    request("/resume/tailor", "POST", {"description": "too short"}, token=ct, expected=422)
    request("/resume/tailor", "POST", {"job_id": created_job}, token=rt, expected=403)
    # Application kit: a fact-only cover letter, and interview questions tied to resume lines.
    letter = request("/resume/cover-letter", "POST", {"job_id": created_job}, token=ct)
    assert letter["letter"] == letter["draft"] and letter["ai_status"] == "not_requested", letter
    assert "Kind regards" in letter["letter"] and all(s in letter["letter"] for s in letter["facts_used"]["skills"]), letter
    request("/resume/cover-letter", "POST", {"job_id": created_job}, token=rt, expected=403)
    prep = request("/resume/interview-prep", "POST", {"job_id": created_job}, token=ct)
    groups = {q["group"] for q in prep["questions"]}
    assert {"About you", "Behaviour", "Your questions"} <= groups and all(q["tip"] for q in prep["questions"]), prep
    if prep["matched_skills"]:
        assert "Skills you have" in groups, prep
    request("/resume/interview-prep", "POST", {"description": "too short"}, token=ct, expected=422)
    # The letter fact-check: no new tools or numbers, soft skills are fine, "express" is not Express.js.
    draft = "Dear team,\n\nI built Django apps.\n\nKind regards,\nAsha Rao"
    body = "Dear team, I would like to express my interest in this role. " + "I built Django apps with care and good communication. " * 12 + "Kind regards, Asha Rao"
    assert check_cover_letter(body, draft, "Built Django apps", ["Django"], "Asha Rao") == "", check_cover_letter(body, draft, "Built Django apps", ["Django"], "Asha Rao")
    assert "Kubernetes" in check_cover_letter(body + " I also ran Kubernetes.", draft, "Built Django apps", ["Django"], "Asha Rao")
    assert "numbers" in check_cover_letter(body + " I served 500 users.", draft, "Built Django apps", ["Django"], "Asha Rao")
    assert prose_skills("we go further and express ideas in Python") == {"Python"}
    assert "Physical Fitness" not in extract_skills("Running Docker containers and running tests in CI")
    demand = request("/insights/skill-demand?limit=10", token=ct)
    assert {"jobs_with_skills", "skills", "top_missing", "has_resume"} <= set(demand) and demand["has_resume"], demand
    assert all(item["kind"] in {"technical", "general"} and "have" in item for item in demand["skills"]), demand
    # The fact-check that guards AI rewrites: nothing new may be added to a resume line.
    line = "Built Django apps for an e-commerce startup."
    assert check_tailored_rewrite(line, "Built Python (Django) apps for an e-commerce startup.", line, ["Django"], "Python developer") == ""
    assert "not on the resume" in check_tailored_rewrite(line, "Built Django and React apps for an e-commerce startup.", line, ["Django"])
    assert "numbers" in check_tailored_rewrite(line, "Built 12 Django apps for an e-commerce startup.", line, ["Django"])
    assert check_tailored_rewrite(line, "Delivered [number] Django apps used by an e-commerce startup.", line, ["Django"]) == ""
    assert check_tailored_rewrite(line, line, line, ["Django"]) == "no real change"
    assert "job ad" in check_tailored_rewrite(line, "Built Django apps for an e-commerce startup and mentored interns.", line, ["Django"], "Mentored interns daily")
    application = request(f"/jobs/{created_job}/applications", "POST", {}, token=ct, expected=201)
    request(f"/jobs/{created_job}/applications", "POST", {}, token=ct, expected=409)
    ranked = request(f"/recruiter/jobs/{created_job}/applicants", token=rt)
    assert len(ranked) == 1 and ranked[0]["candidate_email"] == candidate_email and ranked[0]["match"]["score"] > 0
    request(f"/applications/{application['id']}", "PATCH", {"status":"interview","shortlisted":True}, token=rt)
    apps = request("/applications", token=ct)
    assert apps[0]["status"] == "interview" and apps[0]["shortlisted"]
    request(f"/saved-jobs/{created_job}", "PUT", token=ct, expected=204)
    assert any(j["id"] == created_job for j in request("/saved-jobs", token=ct))
    request(f"/saved-jobs/{created_job}", "DELETE", token=ct, expected=204)
    assert request("/jobs", token=None)["total"] >= 1
    live=request("/jobs/live?since=2000-01-01T00:00:00Z", token=None)
    assert {"auto_sync","refresh_minutes","sources","new_since","server_time"} <= set(live) and live["new_since"] >= 1
    assert {"arbeitnow","remoteok","jobicy"} <= {s["id"] for s in live["sources"]}
    request(f"/admin/jobs/{created_job}","DELETE",token=admin_token)
    admin_job_rows=request("/admin/jobs",token=admin_token)
    assert next(item for item in admin_job_rows if item["id"]==created_job)["admin_removed"]
    exp_parsed = extract_experience("Work Experience\nSoftware Intern 2023-2024\n1 year of experience in Python.")
    assert exp_parsed["years"] == 1.0 and exp_parsed["seniority_level"] == "Entry"
    senior_fit = evaluate_private_seniority(1.0, {"title": "Managing Director", "experience_level": "MD / CEO"})
    assert senior_fit["suitable"] is False and senior_fit["status"] == "needs_more_experience"
    # "Eligible" requires every recorded check to pass, so the notice must carry qualification,
    # age limits with a cut-off date, and categories. Assert on status; labels are display text.
    gov_notice = {"minimum_qualification": "Graduate", "verified": True, "min_age": 21, "max_age": 30,
                  "age_cutoff_date": "2026-08-01", "eligible_categories": ["General", "OBC"],
                  "category_age_relaxations": {"OBC": 3}}
    gov_ok = evaluate_government_eligibility("Graduate", gov_notice, candidate_age=25,
                                             candidate_category="General", candidate_age_as_of_date="2026-08-01")
    assert gov_ok["status"] == "eligible", gov_ok
    gov_relaxed = evaluate_government_eligibility("Graduate", gov_notice, candidate_age=32,
                                                  candidate_category="OBC", candidate_age_as_of_date="2026-08-01")
    assert gov_relaxed["status"] == "eligible", gov_relaxed  # 30 + 3-year OBC relaxation
    gov_too_old = evaluate_government_eligibility("Graduate", gov_notice, candidate_age=32,
                                                  candidate_category="General", candidate_age_as_of_date="2026-08-01")
    assert gov_too_old["status"] == "not_eligible" and gov_too_old["checks"]["age"]["status"] == "not_eligible"
    gov_partial = evaluate_government_eligibility("Graduate", {"minimum_qualification": "Graduate", "verified": True})
    assert gov_partial["status"] == "check_notice" and gov_partial["checks"]["qualification"]["status"] == "pass"
    gov_unverified = evaluate_government_eligibility("Graduate", {**gov_notice, "verified": False}, candidate_age=25,
                                                     candidate_category="General", candidate_age_as_of_date="2026-08-01")
    assert gov_unverified["status"] == "check_notice" and "not been verified" in gov_unverified["reason"]
    gov_below = evaluate_government_eligibility("10th / SSLC", {"minimum_qualification": "Graduate", "verified": True})
    assert gov_below["status"] == "not_eligible"
    request(f"/admin/jobs/{created_job}","PATCH",{"active":True},token=admin_token)
    md_job = request("/jobs", "POST", {"title": "Managing Director (Analytics)", "company": "Smoke Exec Co", "experience_level": "MD / CEO", "skills": ["Python", "SQL", "Data Analysis"]}, token=rt, expected=201)
    extra_created_jobs.append(md_job["id"])
    request("/profile", "PATCH", {"email": candidate_email, "full_name": "Alex Candidate", "skills": ["Python", "SQL", "Data Analysis", "Excel"], "experience": "1 year", "experience_years": 1.0, "qualification": "Graduate"}, token=ct)
    matched_lists = request("/resumes/latest/matched-jobs?limit=60", token=ct)
    assert len(matched_lists["private_jobs"]) >= 40 and len(matched_lists["government_jobs"]) >= 40
    assert len(matched_lists["score_breakdown"]) == 7
    assert len(matched_lists["prioritized_suggestions"]) >= 1
    assert matched_lists["govt_section_notice"] == "A match score is not proof of eligibility. The official notification decides the rules."
    md_entry = next((j for j in matched_lists["private_jobs"] if j["id"] == md_job["id"]), None)
    assert md_entry is not None and md_entry["seniority"]["suitable"] is False
    assert all(j["eligibility"]["status"] != "eligible" for j in matched_lists["government_jobs"] if not j["verified"])
    request("/profile", "PATCH", {"email": candidate_email, "full_name": "Alex Candidate", "skills": ["Python", "SQL", "Data Analysis", "Excel"], "experience": "1 year", "experience_years": 1.0, "qualification": "10th / SSLC"}, token=ct)
    matched_lists_sslc = request("/resumes/latest/matched-jobs?limit=60", token=ct)
    grad_govt = next((j for j in matched_lists_sslc["government_jobs"] if j["minimum_qualification"] == "Graduate"), None)
    assert grad_govt is not None and grad_govt["eligibility"]["status"] == "not_eligible", grad_govt and grad_govt["eligibility"]
    assert request("/jobs",token=None)["total"]>=1
    request(f"/admin/users/{candidate['user']['id']}","PATCH",{"active":False},token=admin_token)
    request("/auth/me",token=ct,expected=401)
    request(f"/admin/users/{candidate['user']['id']}","PATCH",{"active":True},token=admin_token)
    print(f"Backend smoke check passed: auth, admin metrics/moderation, role access, DOCX parsing, editable parsed fields, resume review ({review['review_source']}, score {review['score']}/100), match, tailor-resume (+ rewrite fact-check), cover letter + interview prep, skills in demand, live job boards (parse + retire + status), two job lists (seniority + gov eligibility), applications, recruiter ranking, and saved jobs.")


try:
    main()
finally:
    with connect() as db:
        all_test_jobs = [j for j in [created_job, *extra_created_jobs] if j]
        if all_test_jobs:
            rows = db.execute("SELECT stored_path FROM resumes WHERE user_id IN (SELECT id FROM users WHERE email IN (?,?))", (candidate_email,recruiter_email)).fetchall()
            paths = [r[0] for r in rows]
            for jid in all_test_jobs:
                db.execute("DELETE FROM applications WHERE job_id=?", (jid,))
                db.execute("DELETE FROM saved_jobs WHERE job_id=?", (jid,))
                db.execute("DELETE FROM jobs WHERE id=?", (jid,))
            db.execute("DELETE FROM applications WHERE candidate_id IN (SELECT id FROM users WHERE email IN (?,?))", (candidate_email,recruiter_email))
            db.execute("DELETE FROM saved_jobs WHERE user_id IN (SELECT id FROM users WHERE email IN (?,?))", (candidate_email,recruiter_email))
        else:
            paths = []
        db.execute("DELETE FROM resumes WHERE user_id IN (SELECT id FROM users WHERE email IN (?,?))", (candidate_email,recruiter_email))
        db.execute("DELETE FROM users WHERE email IN (?,?,?)", (candidate_email,recruiter_email,admin_email))
        ip_test_keys = [login_rate_key("ip", "198.51.100.42"), login_rate_key("ip", "198.51.100.43")]
        account_test_keys = [login_rate_key("account", rate_test_email)]
        account_test_keys.extend(login_rate_key("account", f"rate-ip-{RUN}-{attempt}@example.test") for attempt in range(30))
        account_test_keys.append(login_rate_key("account", f"rate-ip-final-{RUN}@example.test"))
        db.execute("DELETE FROM login_attempts WHERE ip_key IN (?,?) OR account_key IN (%s)" % ",".join("?" for _ in account_test_keys),
                   (*ip_test_keys, *account_test_keys))
    for path in paths:
        from pathlib import Path
        Path(path).unlink(missing_ok=True)
