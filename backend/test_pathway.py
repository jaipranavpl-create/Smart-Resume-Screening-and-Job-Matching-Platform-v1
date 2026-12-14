"""Unit tests for Pathway score breakdown, prioritized suggestions, job loaders, Google OAuth, and government eligibility."""
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("SENTENCE_TRANSFORMER_MODEL", "disabled")

from fastapi.testclient import TestClient

import backend.app.main as pathway_main
from backend.app.job_sources import JobSourceAdapter, JobSourceRegistry, REQUIRED_JOB_FIELDS, default_job_registry
from backend.app.main import (
    app,
    compute_template_skill_fit,
    evaluate_government_eligibility,
    resume_score_components,
)


class CustomMockAdapter(JobSourceAdapter):
    name = "Mock Custom Feed"
    sector = "private"

    def load(self):
        return [{
            "id": "mock-custom-1",
            "role": "Custom Adapter Role",
            "organisation": "Mock Org",
            "sector": "private",
            "source_name": "Mock Feed",
            "source_url": "https://example.org",
            "location": "Remote",
            "required_skills": ["Python"],
            "preferred_skills": [],
            "minimum_qualification": "Graduate",
            "qualification_notes": "",
            "experience_required": "Entry (0-2 yrs)",
            "age_limit_note": "",
            "salary_note": "",
            "how_to_apply": "",
            "last_verified_date": "",
            "verified": False,
        }]


class PathwayUnitTests(unittest.TestCase):
    def test_job_templates_counts_schema_and_unverified(self):
        bundles = default_job_registry().load_all()
        self.assertGreaterEqual(len(bundles["private"]), 40)
        self.assertGreaterEqual(len(bundles["govt"]), 40)

        for sector_key, items in bundles.items():
            for item in items:
                for field in REQUIRED_JOB_FIELDS:
                    self.assertIn(field, item, f"Missing {field} in {item.get('id')}")
                self.assertEqual(item["sector"], sector_key)
                self.assertIs(item["verified"], False, f"Template {item['id']} must have verified=False")
                self.assertTrue(item["source_url"].startswith("https://"))

    def test_pluggable_job_source_registry(self):
        registry = JobSourceRegistry()
        registry.register(CustomMockAdapter())
        loaded = registry.load_sector("private")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["id"], "mock-custom-1")

    def test_score_breakdown_totals_and_reasons(self):
        expected_max = {
            "Contact and basic details": 10,
            "Required sections present": 15,
            "Skills coverage": 25,
            "Experience and projects": 20,
            "Quantified achievements": 10,
            "ATS formatting": 10,
            "Language and grammar": 10,
        }
        strong_resume = """Alex Morgan | Bengaluru, India | +91 98765 43210 | alex.morgan@example.com
Summary
Software engineer with 3 years of experience building scalable APIs.
Work Experience
Built Python and FastAPI microservices (2022 - 2025), reducing response latency by 40% across 5 teams.
Led SQL query optimization and React dashboard delivery for 10,000+ users.
Education
Bachelor of Technology in Computer Science, 2022
Skills
Python, FastAPI, SQL, PostgreSQL, React, JavaScript, Git, Docker, AWS, Linux
"""
        weak_resume = "Responsible for working on tasks | col1 | col2 | col3"

        for text, skills in (
            (strong_resume, ["Python", "FastAPI", "SQL", "PostgreSQL", "React", "JavaScript", "Git", "Docker", "AWS", "Linux"]),
            (weak_resume, []),
        ):
            result = resume_score_components(text, skills)
            breakdown = result["score_breakdown"]
            self.assertEqual(len(breakdown), 7)
            self.assertEqual(sum(c["max_points"] for c in breakdown), 100)
            self.assertEqual(sum(c["points"] for c in breakdown), result["score"])
            self.assertGreaterEqual(result["score"], 0)
            self.assertLessEqual(result["score"], 100)
            for comp in breakdown:
                self.assertIn(comp["name"], expected_max)
                self.assertEqual(comp["max_points"], expected_max[comp["name"]])
                self.assertGreaterEqual(comp["points"], 0)
                self.assertLessEqual(comp["points"], comp["max_points"])
                self.assertTrue(comp["reason"].strip())

        strong_score = resume_score_components(
            strong_resume,
            ["Python", "FastAPI", "SQL", "PostgreSQL", "React", "JavaScript", "Git", "Docker", "AWS", "Linux"],
        )["score"]
        weak_score = resume_score_components(weak_resume, [])["score"]
        self.assertGreater(strong_score, weak_score)

    def test_prioritized_suggestions_structure_and_order(self):
        res = resume_score_components("Responsible for reports | a | b | c", ["Excel"])
        suggestions = res["prioritized_suggestions"]
        self.assertGreaterEqual(len(suggestions), 3)
        rank = {"High": 0, "Medium": 1, "Low": 2}
        ranks = [rank[s["priority"]] for s in suggestions]
        self.assertEqual(ranks, sorted(ranks))
        for item in suggestions:
            self.assertIn(item["priority"], ("High", "Medium", "Low"))
            self.assertTrue(item["problem"])
            self.assertTrue(item["why_it_matters"])
            self.assertTrue(item["fix"])
            self.assertTrue(item["example"])

    def test_govt_eligibility_labels_and_never_eligible_when_unverified(self):
        govt_jobs = default_job_registry().load_sector("govt")
        for qual in ("10th / SSLC", "12th / Higher Secondary", "ITI / Diploma", "Graduate", "Postgraduate", "Not detected", ""):
            for job in govt_jobs:
                res = evaluate_government_eligibility(qual, job)
                self.assertNotEqual(
                    res["label"],
                    "Eligible",
                    f"Unverified job {job['id']} must never be Eligible (got {res})",
                )
                self.assertIn(res["label"], ("Add details / check official notice", "Not eligible by listed criteria"))
                self.assertIn("attempts, domicile, category relaxations", res["not_checked_note"])
                self.assertEqual(
                    res["official_notice_warning"],
                    "A match score is not proof of eligibility. The official notification decides the rules.",
                )

        # Clearly below minimum -> Not eligible
        grad_job = {"minimum_qualification": "Graduate", "verified": True}
        below = evaluate_government_eligibility("10th / SSLC", grad_job)
        self.assertEqual(below["label"], "Not eligible by listed criteria")

        # Unknown qualification -> Check official notice (even if verified=True)
        unknown = evaluate_government_eligibility("Not detected", grad_job)
        self.assertEqual(unknown["label"], "Add details / check official notice")

        # Meets minimum AND verified=True -> Eligible
        verified_ok = evaluate_government_eligibility("Graduate", grad_job)
        self.assertEqual(verified_ok["label"], "Add details / check official notice")

        # Meets minimum AND verified=False -> Check official notice
        unverified_ok = evaluate_government_eligibility("Postgraduate", {"minimum_qualification": "Graduate", "verified": False})
        self.assertEqual(unverified_ok["label"], "Add details / check official notice")

    def test_missing_skill_hints_returned(self):
        job = default_job_registry().load_sector("private")[0]
        fit = compute_template_skill_fit("Python experience", ["Python"], job)
        self.assertIn("Python", fit["matched_skills"])
        self.assertEqual(len(fit["missing_skills"]), len(fit["missing_skill_hints"]))
        for hint_row in fit["missing_skill_hints"]:
            self.assertTrue(hint_row["skill"])
            self.assertTrue(hint_row["hint"])

    def test_cors_allows_localhost_5173(self):
        cors_mw = next((m for m in app.user_middleware if "CORSMiddleware" in str(m.cls)), None)
        self.assertIsNotNone(cors_mw)
        origins = cors_mw.kwargs.get("allow_origins", [])
        self.assertIn("http://localhost:5173", origins)
        self.assertIn("http://127.0.0.1:5173", origins)


class GoogleAuthFlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = pathway_main.DB_PATH
        pathway_main.DB_PATH = Path(self._tmp.name) / "test_pathway.db"
        pathway_main.initialize_db()
        self.client = TestClient(app)

    def tearDown(self):
        pathway_main.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def test_providers_and_unconfigured_start(self):
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""}, clear=False):
            with patch.object(pathway_main, "GOOGLE_CLIENT_ID", ""), patch.object(pathway_main, "GOOGLE_CLIENT_SECRET", ""):
                res = self.client.get("/api/auth/providers")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertTrue(data["password"])
                self.assertFalse(data["google"]["enabled"])
                self.assertNotIn("client_secret", data["google"])

                start = self.client.get("/api/auth/google/start", follow_redirects=False)
                self.assertEqual(start.status_code, 503)

    def test_google_start_pkce_state_and_role_guard(self):
        env = {"GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=False):
            providers = self.client.get("/api/auth/providers").json()
            self.assertTrue(providers["google"]["enabled"])

            bad_role = self.client.get("/api/auth/google/start?role=admin", follow_redirects=False)
            self.assertEqual(bad_role.status_code, 422)

            start = self.client.get("/api/auth/google/start?role=recruiter", follow_redirects=False)
            self.assertEqual(start.status_code, 302)
            loc = start.headers["location"]
            self.assertTrue(loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
            self.assertEqual(qs["code_challenge_method"], ["S256"])
            self.assertTrue(qs["code_challenge"][0])
            self.assertTrue(qs["state"][0])
            self.assertIn(pathway_main.OAUTH_STATE_COOKIE, start.cookies)

    def test_google_callback_state_mismatch_redirects_error(self):
        env = {"GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=False):
            self.client.get("/api/auth/google/start", follow_redirects=False)
            cb = self.client.get("/api/auth/google/callback?code=abc&state=wrong-state", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            self.assertIn("authError=", cb.headers["location"])
            self.assertNotIn("pathway_session", cb.cookies)

    def test_google_callback_signup_passwordless_guard_and_logout(self):
        env = {"GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=False):
            start = self.client.get("/api/auth/google/start?role=recruiter", follow_redirects=False)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["location"]).query)["state"][0]

            mocked_user = {
                "sub": "google-sub-123",
                "email": "priya.nair@example.com",
                "email_verified": True,
                "name": "Priya Nair",
            }
            with patch.object(pathway_main, "exchange_google_code", return_value=mocked_user):
                cb = self.client.get(f"/api/auth/google/callback?code=auth-code-1&state={state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            self.assertTrue(cb.headers["location"].endswith("/?oauth=google"))
            self.assertIn("pathway_session", cb.cookies)

            me = self.client.get("/api/auth/me")
            self.assertEqual(me.status_code, 200)
            user = me.json()["user"]
            self.assertEqual(user["email"], "priya.nair@example.com")
            self.assertEqual(user["role"], "recruiter")
            self.assertEqual(user["auth_provider"], "google")
            self.assertFalse(user["has_password"])

            # Password login on a Google-only account is rejected with guidance
            pw_attempt = self.client.post(
                "/api/auth/login",
                json={"email": "priya.nair@example.com", "password": "SomeLongPassword123"},
            )
            self.assertEqual(pw_attempt.status_code, 401)
            self.assertIn("Google", pw_attempt.json()["detail"])

            # Logout clears session cookie
            out = self.client.post("/api/auth/logout")
            self.assertEqual(out.status_code, 204)
            me_after = self.client.get("/api/auth/me")
            self.assertEqual(me_after.status_code, 401)

    def test_google_links_existing_password_account_when_verified(self):
        reg = self.client.post(
            "/api/auth/register",
            json={
                "email": "arjun@example.com",
                "password": "StrongPassword123!",
                "full_name": "Arjun Mehta",
                "role": "candidate",
            },
        )
        self.assertEqual(reg.status_code, 201)
        self.client.post("/api/auth/logout")

        env = {"GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=False):
            start = self.client.get("/api/auth/google/start?role=candidate", follow_redirects=False)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["location"]).query)["state"][0]
            with patch.object(
                pathway_main,
                "exchange_google_code",
                return_value={"sub": "google-sub-999", "email": "arjun@example.com", "email_verified": True, "name": "Arjun Mehta"},
            ):
                cb = self.client.get(f"/api/auth/google/callback?code=c&state={state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 302)
            me = self.client.get("/api/auth/me").json()["user"]
            self.assertEqual(me["auth_provider"], "google+password")
            self.assertTrue(me["has_password"])


if __name__ == "__main__":
    unittest.main()
