from __future__ import annotations

import base64
import hashlib
import hmac
import html
import io
import json
import math
import os
import re
import secrets
import sqlite3
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Iterator

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv
    _project_root = Path(__file__).resolve().parents[2]
    load_dotenv(_project_root / "backend" / ".env")
    load_dotenv(_project_root / ".env")
except ImportError:
    pass

from . import job_sources, llm

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "data" / "pathway.db"))).resolve()
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(ROOT / "data" / "uploads"))).resolve()
APP_ENV = os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "development")).strip().lower()
JWT_SECRET = os.getenv("JWT_SECRET", "development-only-change-this-secret-before-deploying")


def jwt_secret_is_strong(value: str) -> bool:
    return len(value.encode("utf-8")) >= 32 and len(set(value)) >= 16 and value not in {
        "development-only-change-this-secret-before-deploying", "replace-with-a-long-random-secret", "changeme",
    }


if APP_ENV in {"prod", "production"}:
    if not jwt_secret_is_strong(JWT_SECRET):
        raise RuntimeError("Production startup requires a strong JWT_SECRET (at least 32 bytes with sufficient character variety).")
    if not os.getenv("DATABASE_PATH") or not os.getenv("UPLOAD_DIR"):
        raise RuntimeError("Production startup requires DATABASE_PATH and UPLOAD_DIR on persistent storage.")

COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "1" if APP_ENV in {"prod", "production"} else "0").lower() in {"1", "true", "yes"}
COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "none" if APP_ENV in {"prod", "production"} else "lax").strip().lower()
if COOKIE_SAMESITE not in {"lax", "strict", "none"}:
    raise RuntimeError("SESSION_COOKIE_SAMESITE must be lax, strict, or none.")
if COOKIE_SAMESITE == "none" and not COOKIE_SECURE:
    raise RuntimeError("SameSite=None cookies require SESSION_COOKIE_SECURE=1.")
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip()
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").lower() in {"1", "true", "yes"}
PUBLIC_APP_URL = os.getenv("PUBLIC_APP_URL", "http://localhost:5173").rstrip("/")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
TOKEN_MINUTES = 60
MAX_RESUME_BYTES = 5 * 1024 * 1024
def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


# Live job boards are re-fetched in the background every LIVE_JOBS_REFRESH_MINUTES.
# A manual "Refresh live jobs" click skips any board fetched in the last few minutes,
# so repeated clicks do not hammer the providers.
LIVE_JOBS_AUTO_SYNC = os.getenv("LIVE_JOBS_AUTO_SYNC", "1").strip().lower() not in {"0", "false", "no", "off"}
LIVE_JOBS_REFRESH_MINUTES = _env_int("LIVE_JOBS_REFRESH_MINUTES", 30, 10, 24 * 60)
JOB_SYNC_SECONDS = LIVE_JOBS_REFRESH_MINUTES * 60
MANUAL_SYNC_MIN_SECONDS = 5 * 60
LOGIN_RATE_WINDOW_MINUTES = 15
LOGIN_MAX_FAILURES_PER_IP = 30
LOGIN_MAX_FAILURES_PER_ACCOUNT = 10
SKILLS = [
    "Python", "JavaScript", "TypeScript", "React", "SQL", "PostgreSQL", "MongoDB", "FastAPI",
    "Java", "C++", "C#", "Node.js", "HTML", "CSS", "AWS", "Azure", "GCP", "Docker", "Kubernetes",
    "Git", "Machine Learning", "Deep Learning", "Data Analysis", "Pandas", "TensorFlow", "PyTorch",
    "Figma", "Prototyping", "Design Systems", "User Research", "Usability Testing", "Product Strategy",
    "Project Management", "Agile", "Communication", "Leadership", "Data Visualization", "Excel", "Power BI",
    "Sales", "Marketing", "Customer Service", "Writing", "Research", "Cybersecurity", "Networking",
    "Accounting", "Human Resources", "Teaching", "Public Speaking", "Problem Solving", "Stakeholder Management",
    "Bookkeeping", "Ledger Management", "Accounts Payable", "Accounts Receivable", "Tally", "Tally Prime",
    "GST", "Taxation", "Income Tax", "TDS", "MS Word", "MS Office", "Typing", "Data Entry", "Billing",
    "Invoicing", "Point of Sale", "Customer Handling", "Customer Care", "Recruitment", "Candidate Sourcing",
    "SEO", "Social Media Marketing", "Content Writing", "Copywriting", "Tutoring", "Lesson Planning",
    "Electrical Wiring", "Troubleshooting", "AutoCAD", "PPE", "CNC", "Lathe Operation", "Milling",
    "Site Supervision", "Patient Care", "First Aid", "Driving Licence", "Physical Fitness", "NCC",
    "Quantitative Aptitude", "Arithmetic", "Local Language", "Malayalam", "Tamil", "Hindi", "Kannada",
    "Telugu", "Logical Reasoning", "General Awareness", "Current Affairs", "Statistics", "HubSpot", "Salesforce",
]
SKILLS.extend([
    # Programming languages
    "Go", "Rust", "Ruby", "PHP", "Swift", "Kotlin", "Scala", "Dart", "Perl", "MATLAB",
    "PowerShell", "Bash", "Objective-C", "R Programming",
    # Frameworks and UI tools
    "Next.js", "Vue.js", "Angular", "Svelte", "Express.js", "NestJS", "Django", "Flask",
    "Spring Boot", ".NET", "ASP.NET", "Laravel", "Ruby on Rails", "Redux", "Tailwind CSS",
    "Bootstrap", "jQuery", "React Native", "Flutter", "Android Development", "iOS Development",
    # Databases, cloud, infrastructure, and developer tools
    "MySQL", "SQLite", "MariaDB", "Redis", "Elasticsearch", "Cassandra", "DynamoDB", "BigQuery",
    "Snowflake", "Amazon Redshift", "Apache Kafka", "RabbitMQ", "Terraform", "Ansible", "Jenkins",
    "GitHub Actions", "GitLab CI", "Linux", "Nginx", "Apache Airflow", "Databricks", "Jupyter",
    # Data, AI, analytics, and testing
    "Natural Language Processing", "Generative AI", "Large Language Models", "Computer Vision",
    "Scikit-learn", "Hugging Face", "LangChain", "Vector Databases", "ETL", "Data Engineering",
    "Tableau", "Looker", "Power BI", "Selenium", "Playwright", "Cypress", "Jest", "Unit Testing",
    "CI/CD", "MLOps", "A/B Testing", "Google Analytics",
    # Additional business and people skills
    "Teamwork", "Collaboration", "Time Management", "Adaptability", "Critical Thinking",
    "Attention to Detail", "Negotiation", "Conflict Resolution", "Mentoring", "Decision Making",
    "Presentation Skills", "Written Communication", "Verbal Communication", "Customer Success",
    "Organization", "Creativity", "Empathy", "Planning", "Problem Solving", "Work Ethic",
    "Maintenance", "Inventory", "Editing", "System Architecture", "Documentation", "REST APIs",
])
SKILL_ALIASES = {
    "bookkeeping": "Bookkeeping", "accounts payable": "Accounts Payable", "accounts receivable": "Accounts Receivable",
    "tally erp": "Tally", "tally prime": "Tally Prime", "goods and services tax": "GST",
    "income tax": "Income Tax", "spreadsheet": "Excel", "microsoft excel": "Excel", "microsoft word": "MS Word",
    "microsoft office": "MS Office", "typist": "Typing", "wpm": "Typing", "data-entry": "Data Entry",
    "invoicing": "Billing", "pos": "Point of Sale", "customer service": "Customer Service",
    "customer support": "Customer Service", "customer care": "Customer Care", "customer handling": "Customer Handling",
    "recruiting": "Recruitment", "sourcing candidates": "Candidate Sourcing", "search engine optimization": "SEO",
    "instagram marketing": "Social Media Marketing", "social media": "Social Media Marketing", "copywriting": "Copywriting",
    "teaching": "Teaching", "tutoring": "Tutoring", "lesson plan": "Lesson Planning", "wiring": "Electrical Wiring",
    "house wiring": "Electrical Wiring", "repair": "Troubleshooting", "maintenance": "Maintenance",
    "ppe": "PPE", "cnc": "CNC", "site supervisor": "Site Supervision", "nursing": "Patient Care",
    "icu": "Patient Care", "first aid": "First Aid", "driving license": "Driving Licence",
    "light motor vehicle": "Driving Licence", "long distance running": "Physical Fitness",
    "running race": "Physical Fitness", "sports": "Physical Fitness",
    "basic maths": "Quantitative Aptitude", "mathematics": "Quantitative Aptitude", "quantitative": "Quantitative Aptitude",
    "arithmetic": "Arithmetic", "aptitude": "Logical Reasoning", "reasoning": "Logical Reasoning",
    "general knowledge": "General Awareness", "current affairs": "Current Affairs", "js": "JavaScript",
    "reactjs": "React", "github": "Git", "ml": "Machine Learning",
    "scikit-learn": "Machine Learning", "nlp": "Machine Learning", "statistical": "Statistics",
}
SKILL_ALIASES.update({
    "node": "Node.js", "nodejs": "Node.js", "node js": "Node.js",
    "nextjs": "Next.js", "next js": "Next.js", "vuejs": "Vue.js", "vue js": "Vue.js",
    "express": "Express.js", "expressjs": "Express.js", "express js": "Express.js",
    "nest.js": "NestJS", "react native": "React Native", "tailwind": "Tailwind CSS",
    "dotnet": ".NET", "dot net": ".NET", "asp dot net": "ASP.NET",
    "ruby on rails": "Ruby on Rails", "ror": "Ruby on Rails",
    "postgres": "PostgreSQL", "postgresql database": "PostgreSQL", "postgre sql": "PostgreSQL",
    "mysql database": "MySQL", "mariadb database": "MariaDB",
    "amazon web services": "AWS", "google cloud platform": "GCP", "google cloud": "GCP",
    "microsoft azure": "Azure", "amazon redshift": "Amazon Redshift", "redshift": "Amazon Redshift",
    "k8s": "Kubernetes", "kubernetes administration": "Kubernetes",
    "github actions workflow": "GitHub Actions", "gitlab ci/cd": "GitLab CI",
    "natural language processing": "Natural Language Processing", "nlp": "Natural Language Processing",
    "generative ai": "Generative AI", "large language model": "Large Language Models",
    "llm": "Large Language Models", "llms": "Large Language Models",
    "computer vision": "Computer Vision", "sklearn": "Scikit-learn", "scikit learn": "Scikit-learn",
    "huggingface": "Hugging Face", "hugging face": "Hugging Face", "lang chain": "LangChain",
    "vector database": "Vector Databases", "vector db": "Vector Databases",
    "continuous integration": "CI/CD", "continuous delivery": "CI/CD", "continuous deployment": "CI/CD",
    "a/b testing": "A/B Testing", "ab testing": "A/B Testing", "google analytics 4": "Google Analytics",
    "team player": "Teamwork", "team working": "Teamwork", "collaborative": "Collaboration",
    "time management": "Time Management", "critical thinking": "Critical Thinking",
    "attention to detail": "Attention to Detail", "decision-making": "Decision Making",
    "presentation": "Presentation Skills", "communication skills": "Communication",
    "verbal communication": "Verbal Communication", "written communication": "Written Communication",
    "customer success": "Customer Success", "organization skills": "Organization",
    "organizational skills": "Organization", "problem-solving": "Problem Solving",
    "r language": "R Programming", "programming in r": "R Programming",
    "rest api": "REST APIs", "restful api": "REST APIs", "restful apis": "REST APIs",
})


def canonical_skill(skill: str) -> str:
    key = skill.strip().casefold()
    return SKILL_ALIASES.get(key, next((s for s in SKILLS if s.casefold() == key), skill.strip().title()))


# A skill on the left is evidence of every skill on its right: a Django developer writes Python,
# a PostgreSQL user writes SQL. Implied skills count toward a match, and the match explains which
# resume skill implied them. Keep entries to implications a recruiter would accept without argument.
SKILL_IMPLIES: dict[str, tuple[str, ...]] = {
    # Python ecosystem
    "Django": ("Python",), "Flask": ("Python",), "FastAPI": ("Python",), "Pandas": ("Python",),
    "Scikit-learn": ("Python", "Machine Learning"), "PyTorch": ("Python", "Deep Learning"),
    "TensorFlow": ("Python", "Deep Learning"), "Jupyter": ("Python",), "LangChain": ("Python",),
    "Deep Learning": ("Machine Learning",),
    # JavaScript / TypeScript ecosystem
    "TypeScript": ("JavaScript",), "React": ("JavaScript",), "Next.js": ("React", "JavaScript"),
    "Vue.js": ("JavaScript",), "Angular": ("TypeScript", "JavaScript"), "Svelte": ("JavaScript",),
    "Node.js": ("JavaScript",), "Express.js": ("Node.js", "JavaScript"), "NestJS": ("Node.js", "TypeScript"),
    "React Native": ("React", "JavaScript"), "Redux": ("React", "JavaScript"), "jQuery": ("JavaScript",),
    "Tailwind CSS": ("CSS",), "Bootstrap": ("CSS", "HTML"),
    # JVM, .NET, others
    "Spring Boot": ("Java",), "Kotlin": ("Java",), "ASP.NET": (".NET", "C#"), "Laravel": ("PHP",),
    "Ruby on Rails": ("Ruby",), "Flutter": ("Dart",),
    # Databases
    "PostgreSQL": ("SQL",), "MySQL": ("SQL",), "SQLite": ("SQL",), "MariaDB": ("SQL",),
    "BigQuery": ("SQL",), "Snowflake": ("SQL",), "Amazon Redshift": ("SQL",),
    # Infrastructure
    "Kubernetes": ("Docker",), "GitHub Actions": ("CI/CD", "Git"), "GitLab CI": ("CI/CD", "Git"),
    "Jenkins": ("CI/CD",), "Tally Prime": ("Tally",),
}


def expand_skills(skills: list[str]) -> tuple[set[str], dict[str, str]]:
    """Return casefolded canonical skills plus implied ones, and {implied: source} for explanations."""
    have = {canonical_skill(s).casefold() for s in skills}
    implied_by: dict[str, str] = {}
    queue = [canonical_skill(s) for s in skills]
    while queue:  # follow chains such as Next.js -> React -> JavaScript
        source = queue.pop()
        for target in SKILL_IMPLIES.get(source, ()):
            key = target.casefold()
            if key not in have:
                have.add(key)
                implied_by[target] = implied_by.get(source, source)
                queue.append(target)
    return have, implied_by


QUALIFICATION_PATTERNS = [
    ("Postgraduate", r"\b(?:mba|m\.?\s?tech|m\.?\s?e\b|m\.?\s?com|m\.?\s?sc|mca|master(?:'s)?(?:\s+degree)?|post[- ]graduate)\b"),
    ("Graduate", r"\b(?:b\.?\s?tech|b\.?\s?e\b|b\.?\s?com|b\.?\s?sc|bca|bba|b\.?\s?a\.?|bachelor(?:'s)?(?:\s+degree)?|degree)\b"),
    ("ITI / Diploma", r"\b(?:iti|i\.t\.i\.?|diploma|polytechnic)\b"),
    ("12th / Higher Secondary", r"\b(?:plus\s?(?:two|2)|\+2|higher secondary|12th|xii|hsc)\b"),
    ("10th / SSLC", r"\b(?:sslc|10th|matriculation)\b"),
]
QUALIFICATION_RANKS = {
    "10th / SSLC": 1,
    "12th / Higher Secondary": 2,
    "ITI / Diploma": 3,
    "Graduate": 4,
    "Postgraduate": 5,
}
ELIGIBILITY_CATEGORIES = ["General", "OBC", "SC", "ST", "EWS"]
SENIORITY_LADDER = [
    {"key": "Entry", "label": "Entry", "range": "0-2 yrs", "min_years": 0.0, "max_years": 2.0},
    {"key": "Executive", "label": "Executive", "range": "2-5 yrs", "min_years": 2.0, "max_years": 5.0},
    {"key": "Team Lead", "label": "Team Lead", "range": "5-8 yrs", "min_years": 5.0, "max_years": 8.0},
    {"key": "Manager", "label": "Manager", "range": "8-12 yrs", "min_years": 8.0, "max_years": 12.0},
    {"key": "Senior Mgr / GM", "label": "Senior Mgr / GM", "range": "12-18 yrs", "min_years": 12.0, "max_years": 18.0},
    {"key": "MD / CEO", "label": "MD / CEO", "range": "18+ yrs", "min_years": 18.0, "max_years": None},
]


def qualification_rank(value: str) -> int:
    text = (value or "").strip()
    if not text or text.lower() in {"any", "not detected", "none"}:
        return 0
    if text in QUALIFICATION_RANKS:
        return QUALIFICATION_RANKS[text]
    detected = detect_qualification(text)
    return QUALIFICATION_RANKS.get(detected.get("label", ""), 0)


def parse_experience_years(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return max(0.0, min(60.0, float(value)))
    text = str(value).strip().lower()
    if not text:
        return None
    if "fresher" in text or "entry" in text:
        return 0.0
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:\+|plus)?\s*(?:years?|yrs?)?", text)
    if match:
        return max(0.0, min(60.0, float(match.group(1))))
    return None


def seniority_band_for_years(years: float | None) -> dict[str, Any]:
    if years is None:
        return {"key": "Unspecified", "label": "Experience not set", "range": "Not detected", "min_years": None, "max_years": None}
    for band in SENIORITY_LADDER:
        upper = band["max_years"]
        if upper is None or years < upper:
            return band
    return SENIORITY_LADDER[-1]


def extract_experience(text: str) -> dict[str, Any]:
    explicit_matches = []
    for match in re.finditer(r"\b(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp|work)\b", text, re.I):
        explicit_matches.append((float(match.group(1)), match.group(0)))
    for match in re.finditer(r"\b(?:experience|work history)\s*[:\-]?\s*(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b", text, re.I):
        explicit_matches.append((float(match.group(1)), match.group(0)))
    if explicit_matches:
        years, detected_text = max(explicit_matches, key=lambda item: item[0])
        years = round(min(45.0, years), 1)
        band = seniority_band_for_years(years)
        return {"years": years, "seniority_level": band["key"], "label": f"{band['key']} ({band['range']})", "detected_text": detected_text}
    if re.search(r"\b(fresher|recent graduate|entry[- ]level|no experience)\b", text, re.I):
        band = SENIORITY_LADDER[0]
        return {"years": 0.0, "seniority_level": band["key"], "label": f"{band['key']} ({band['range']})", "detected_text": "Fresher / entry-level"}
    current_year = utcnow().year
    ranges = re.findall(r"\b((?:19|20)\d{2})\s*(?:-|–|to)\s*((?:19|20)\d{2}|present|current|now)\b", text, re.I)
    if ranges:
        starts = [int(start) for start, _ in ranges if 1970 <= int(start) <= current_year]
        ends = [current_year if end.lower() in {"present", "current", "now"} else int(end) for _, end in ranges if end.lower() in {"present", "current", "now"} or (end.isdigit() and 1970 <= int(end) <= current_year + 1)]
        if starts and ends and max(ends) >= min(starts):
            years = round(min(45.0, max(0.5, float(max(ends) - min(starts)))), 1)
            band = seniority_band_for_years(years)
            return {"years": years, "seniority_level": band["key"], "label": f"{band['key']} ({band['range']})", "detected_text": f"{min(starts)}-{max(ends)}"}
    return {"years": None, "seniority_level": "Unspecified", "label": "Not detected", "detected_text": ""}


def detect_qualification(text: str) -> dict[str, Any]:
    for label, pattern in QUALIFICATION_PATTERNS:
        match = re.search(pattern, text, re.I)
        if match:
            return {"label": label, "detected_text": match.group(0), "needs_confirmation": True}
    return {"label": "Not detected", "detected_text": "", "needs_confirmation": True}
GOVERNMENT_SOURCES = [
    {"name": "National Career Service (NCS)", "url": "https://www.ncs.gov.in/", "scope": "India: central, state, private and international listings", "kind": "official portal"},
    {"name": "UPSC Recruitment Advertisements", "url": "https://www.upsc.gov.in/recruitment/recruitment-advertisement", "scope": "India: Union Public Service Commission", "kind": "official notices"},
    {"name": "Staff Selection Commission (SSC)", "url": "https://ssc.gov.in/home/notice-board", "scope": "India: central government examinations and notices", "kind": "official notices"},
    {"name": "Indian Railways Recruitment Boards", "url": "https://indianrailways.gov.in/railwayboard/", "scope": "India: railway recruitment links and notices", "kind": "official portal"},
    {"name": "ISRO Careers", "url": "https://www.isro.gov.in/Careers.html", "scope": "India: space research and engineering roles", "kind": "official careers"},
    {"name": "DRDO Careers", "url": "https://drdo.gov.in/drdo/careers", "scope": "India: defence research and technical roles", "kind": "official careers"},
    {"name": "IBPS", "url": "https://www.ibps.in/", "scope": "India: public-sector banking recruitment", "kind": "official portal"},
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize_db() -> None:
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            full_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('candidate','recruiter','admin')),
            password_hash TEXT NOT NULL, headline TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '',
            skills_json TEXT NOT NULL DEFAULT '[]', experience TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1, token_version INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL,
            title TEXT NOT NULL, company TEXT NOT NULL, location TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT '',
            employment_type TEXT NOT NULL DEFAULT '', salary TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
            skills_json TEXT NOT NULL DEFAULT '[]', apply_url TEXT NOT NULL DEFAULT '', posted_at TEXT NOT NULL DEFAULT '',
            source_credit TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT, experience_level TEXT NOT NULL DEFAULT '', work_mode TEXT NOT NULL DEFAULT '',
            is_government INTEGER NOT NULL DEFAULT 0, admin_removed INTEGER NOT NULL DEFAULT 0,
            owner_id TEXT REFERENCES users(id), created_at TEXT NOT NULL,
            UNIQUE(source, source_id)
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_active_posted ON jobs(active, posted_at DESC);
        CREATE TABLE IF NOT EXISTS resumes (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            filename TEXT NOT NULL, stored_path TEXT NOT NULL, extracted_text TEXT NOT NULL,
            skills_json TEXT NOT NULL, entities_json TEXT NOT NULL, score INTEGER NOT NULL,
            suggestions_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_resumes_user ON resumes(user_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), candidate_id TEXT NOT NULL REFERENCES users(id),
            resume_id TEXT REFERENCES resumes(id), status TEXT NOT NULL DEFAULT 'applied',
            shortlisted INTEGER NOT NULL DEFAULT 0, cover_note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
            UNIQUE(job_id, candidate_id)
        );
        CREATE INDEX IF NOT EXISTS idx_app_job ON applications(job_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS saved_jobs (
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL, PRIMARY KEY(user_id,job_id)
        );
        CREATE TABLE IF NOT EXISTS source_sync (
            source TEXT PRIMARY KEY, synced_at TEXT NOT NULL, jobs_seen INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE, expires_at TEXT NOT NULL, used_at TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            id TEXT PRIMARY KEY, ip_key TEXT NOT NULL, account_key TEXT NOT NULL, attempted_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_login_ip_time ON login_attempts(ip_key,attempted_at);
        CREATE INDEX IF NOT EXISTS idx_login_account_time ON login_attempts(account_key,attempted_at);
        CREATE TABLE IF NOT EXISTS application_status_history (
            id TEXT PRIMARY KEY, application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
            actor_id TEXT NOT NULL REFERENCES users(id), old_status TEXT NOT NULL, new_status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS application_notes (
            id TEXT PRIMARY KEY, application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
            author_id TEXT NOT NULL REFERENCES users(id), body TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        user_columns={r["name"] for r in db.execute("PRAGMA table_info(users)").fetchall()}
        for column, declaration in {
            "skills_json": "TEXT NOT NULL DEFAULT '[]'",
            "experience": "TEXT NOT NULL DEFAULT ''",
            "token_version": "INTEGER NOT NULL DEFAULT 0",
            "active": "INTEGER NOT NULL DEFAULT 1",
            "experience_years": "REAL",
            "qualification": "TEXT NOT NULL DEFAULT ''",
            "age": "INTEGER",
            "age_as_of_date": "TEXT NOT NULL DEFAULT ''",
            "category": "TEXT NOT NULL DEFAULT ''",
            "auth_provider": "TEXT NOT NULL DEFAULT 'password'",
            "google_sub": "TEXT NOT NULL DEFAULT ''",
            # Existing accounts stay approved; new recruiter sign-ups are inserted with approved=0.
            "approved": "INTEGER NOT NULL DEFAULT 1",
        }.items():
            if column not in user_columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {column} {declaration}")
        job_columns={r["name"] for r in db.execute("PRAGMA table_info(jobs)").fetchall()}
        for column, declaration in {
            "expires_at": "TEXT",
            "experience_level": "TEXT NOT NULL DEFAULT ''",
            "work_mode": "TEXT NOT NULL DEFAULT ''",
            "is_government": "INTEGER NOT NULL DEFAULT 0",
            "admin_removed": "INTEGER NOT NULL DEFAULT 0",
            "required_qualification": "TEXT NOT NULL DEFAULT ''",
            "min_age": "INTEGER",
            "max_age": "INTEGER",
            "eligible_categories_json": "TEXT NOT NULL DEFAULT '[]'",
            "age_cutoff_date": "TEXT NOT NULL DEFAULT ''",
            "category_age_relaxations_json": "TEXT NOT NULL DEFAULT '{}'",
            "verified": "INTEGER NOT NULL DEFAULT 0",
            "last_verified_date": "TEXT NOT NULL DEFAULT ''",
            "min_experience_years": "REAL",
            "max_experience_years": "REAL",
        }.items():
            if column not in job_columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {column} {declaration}")
        for job in db.execute("SELECT id,posted_at FROM jobs WHERE source IN ('arbeitnow','arbeitnow_uk')").fetchall():
            posted = normalize_provider_date(job["posted_at"])
            if posted and posted != job["posted_at"]:
                db.execute("UPDATE jobs SET posted_at=?,expires_at=? WHERE id=?", (posted, expiration_from(posted), job["id"]))
        for job in db.execute("SELECT id,description FROM jobs WHERE source IN ('arbeitnow','arbeitnow_uk') AND (description LIKE '%<%' OR description LIKE '%&lt;%')").fetchall():
            clean_description = html_text(job["description"])
            if clean_description != job["description"]:
                db.execute("UPDATE jobs SET description=? WHERE id=?", (clean_description, job["id"]))
        for job in db.execute("SELECT id,posted_at,created_at FROM jobs WHERE expires_at IS NULL").fetchall():
            base_date=job["posted_at"] or job["created_at"]
            if base_date:
                db.execute("UPDATE jobs SET expires_at=? WHERE id=?",(expiration_from(base_date),job["id"]))
        db.execute("""INSERT INTO application_status_history(id,application_id,actor_id,old_status,new_status,created_at)
            SELECT 'initial:'||a.id,a.id,a.candidate_id,'',a.status,a.created_at FROM applications a
            WHERE NOT EXISTS(SELECT 1 FROM application_status_history h WHERE h.application_id=a.id)""")
        seed_default_notifications(db)
    bootstrap_admin()


SEEDED_GOVERNMENT_NOTIFICATIONS = [
    {
        "source_id": "gov-ssc-je-it",
        "title": "Junior Engineer (IT)",
        "company": "Staff Selection Commission (SSC)",
        "location": "New Delhi, India",
        "country": "India",
        "employment_type": "Full-time",
        "salary": "INR ₹44,900 - ₹1,42,400 / mo",
        "description": "Central government technical post for software systems, database maintenance, and IT infrastructure support. Check official SSC notice for exact vacancy details and deadlines.",
        "skills": ["Python", "SQL", "Networking", "Linux", "Git"],
        "apply_url": "https://ssc.gov.in/home/notice-board",
        "experience_level": "Entry",
        "work_mode": "On-site",
        "required_qualification": "Graduate",
        "min_age": 18,
        "max_age": 30,
        "eligible_categories": ["General", "OBC", "SC", "ST", "EWS"],
    },
    {
        "source_id": "gov-nic-asst-prog",
        "title": "Assistant Programmer",
        "company": "National Informatics Centre (NIC)",
        "location": "Bengaluru, India",
        "country": "India",
        "employment_type": "Full-time",
        "salary": "INR ₹56,100 - ₹1,77,500 / mo",
        "description": "Public-sector software engineering role building digital government applications using Python, JavaScript, React, and PostgreSQL.",
        "skills": ["Python", "JavaScript", "React", "PostgreSQL", "SQL"],
        "apply_url": "https://www.ncs.gov.in/",
        "experience_level": "Entry",
        "work_mode": "On-site",
        "required_qualification": "Graduate",
        "min_age": 21,
        "max_age": 30,
        "eligible_categories": ["General", "OBC", "SC", "ST", "EWS"],
    },
    {
        "source_id": "gov-isro-tech-asst",
        "title": "Technical Assistant",
        "company": "ISRO Recruitment Board",
        "location": "Thiruvananthapuram, India",
        "country": "India",
        "employment_type": "Full-time",
        "salary": "INR ₹44,900 - ₹1,42,400 / mo",
        "description": "Technical support, instrumentation, data analysis, and software tooling for space research engineering teams.",
        "skills": ["Python", "Data Analysis", "Linux", "Troubleshooting", "SQL"],
        "apply_url": "https://www.isro.gov.in/Careers.html",
        "experience_level": "Entry",
        "work_mode": "On-site",
        "required_qualification": "ITI / Diploma",
        "min_age": 18,
        "max_age": 35,
        "eligible_categories": ["General", "OBC", "SC", "ST", "EWS"],
    },
    {
        "source_id": "gov-upsc-section-officer",
        "title": "Section Officer (Data & Policy)",
        "company": "Union Public Service Commission (UPSC)",
        "location": "New Delhi, India",
        "country": "India",
        "employment_type": "Full-time",
        "salary": "INR ₹47,600 - ₹1,51,100 / mo",
        "description": "Administrative and analytical officer coordinating public-sector reporting, audits, and policy research.",
        "skills": ["Data Analysis", "Excel", "Research", "Communication", "SQL"],
        "apply_url": "https://www.upsc.gov.in/recruitment/recruitment-advertisement",
        "experience_level": "Executive",
        "work_mode": "On-site",
        "required_qualification": "Postgraduate",
        "min_age": 21,
        "max_age": 32,
        "eligible_categories": ["General", "OBC", "SC", "ST", "EWS"],
    },
    {
        "source_id": "gov-ibps-it-officer",
        "title": "Specialist IT Officer",
        "company": "IBPS Public Sector Banking",
        "location": "Mumbai, India",
        "country": "India",
        "employment_type": "Full-time",
        "salary": "INR ₹48,480 - ₹85,920 / mo",
        "description": "Public-sector banking IT specialist managing database security, networking, SQL reporting, and enterprise applications.",
        "skills": ["SQL", "Cybersecurity", "Networking", "Java", "Python"],
        "apply_url": "https://www.ibps.in/",
        "experience_level": "Entry",
        "work_mode": "On-site",
        "required_qualification": "Graduate",
        "min_age": 20,
        "max_age": 30,
        "eligible_categories": ["General", "OBC", "SC", "ST", "EWS"],
    },
]


def seed_default_notifications(db: sqlite3.Connection) -> None:
    already_seeded = db.execute("SELECT 1 FROM source_sync WHERE source='seed_gov_v1'").fetchone()
    if already_seeded:
        return
    now = utcnow()
    posted = now.isoformat()
    expires = (now + timedelta(days=90)).isoformat()
    for item in SEEDED_GOVERNMENT_NOTIFICATIONS:
        job_id = f"gov:{item['source_id']}"
        db.execute(
            """INSERT OR IGNORE INTO jobs(
                id,source,source_id,title,company,location,country,employment_type,salary,description,
                skills_json,apply_url,posted_at,source_credit,active,admin_removed,created_at,expires_at,
                experience_level,work_mode,is_government,required_qualification,min_age,max_age,eligible_categories_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?,?,?,?,1,?,?,?,?)""",
            (
                job_id, "admin_gov", item["source_id"], item["title"], item["company"], item["location"],
                item["country"], item["employment_type"], item["salary"], item["description"],
                json.dumps(item["skills"]), item["apply_url"], posted, "Admin government notification",
                posted, expires, item["experience_level"], item["work_mode"],
                item["required_qualification"], item["min_age"], item["max_age"],
                json.dumps(item["eligible_categories"]),
            ),
        )
    db.execute(
        "INSERT OR REPLACE INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES('seed_gov_v1',?,?,'')",
        (posted, len(SEEDED_GOVERNMENT_NOTIFICATIONS)),
    )


def bootstrap_admin() -> None:
    email = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or len(password) < 12:
        return
    with connect() as db:
        exists = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not exists:
            db.execute("INSERT INTO users(id,email,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                       (str(uuid.uuid4()), email, "Pathway Admin", "admin", hash_password(password), utcnow().isoformat()))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt, expected = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.urlsafe_b64decode(salt), int(rounds))
        return hmac.compare_digest(base64.urlsafe_b64encode(actual).decode(), expected)
    except (ValueError, TypeError):
        return False


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(user_id: str, role: str) -> str:
    header = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    with connect() as db:
        row=db.execute("SELECT token_version FROM users WHERE id=?", (user_id,)).fetchone()
    version=int(row["token_version"]) if row else 0
    payload = b64url(json.dumps({"sub": user_id, "role": role, "ver":version,"exp": int((utcnow()+timedelta(minutes=TOKEN_MINUTES)).timestamp())}, separators=(",", ":")).encode())
    sig = b64url(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_token(token: str) -> dict[str, Any]:
    try:
        header, payload, signature = token.split(".")
        expected = b64url(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if int(claims.get("exp", 0)) < int(utcnow().timestamp()):
            raise ValueError("expired")
        return claims
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc


def public_user(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
        "headline": row["headline"],
        "location": row["location"],
        "skills": json.loads(row["skills_json"] or "[]"),
        "experience": row["experience"],
        "experience_years": row["experience_years"] if "experience_years" in keys else None,
        "qualification": row["qualification"] if "qualification" in keys else "",
        "age": row["age"] if "age" in keys else None,
        "age_as_of_date": row["age_as_of_date"] if "age_as_of_date" in keys else "",
        "category": row["category"] if "category" in keys else "",
        "auth_provider": (row["auth_provider"] if "auth_provider" in keys and row["auth_provider"] else "password"),
        "has_password": bool(row["password_hash"]) if "password_hash" in keys else True,
        "approved": bool(row["approved"]) if "approved" in keys else True,
    }


security = HTTPBearer(auto_error=False)


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> dict[str, Any]:
    token = credentials.credentials if credentials else request.cookies.get("pathway_session")
    if token is None:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    claims = decode_token(token)
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE id=? AND active=1", (claims.get("sub"),)).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Account no longer exists")
    if int(claims.get("ver",0)) != int(row["token_version"]):
        raise HTTPException(status_code=401, detail="This session was signed out after a password change")
    return public_user(row)


RECRUITER_PENDING_MESSAGE = "Your recruiter account is waiting for administrator approval"


def require_roles(*roles: str):
    def check(user: dict = Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="Your account role cannot perform this action")
        if user["role"] == "recruiter" and not user.get("approved", True):
            raise HTTPException(status_code=403, detail=RECRUITER_PENDING_MESSAGE)
        return user
    return check


class RegisterInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    role: str = Field(pattern="^(candidate|recruiter)$")


class LoginInput(BaseModel):
    email: str
    password: str


class GoogleTokenLoginInput(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096)
    role: str = Field(default="candidate", pattern="^(candidate|recruiter)$")


class PasswordResetRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class PasswordResetComplete(BaseModel):
    token: str = Field(min_length=20, max_length=300)
    password: str = Field(min_length=12, max_length=128)


class ProfileInput(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    full_name: str = Field(min_length=2, max_length=120)
    headline: str = Field(default="", max_length=250)
    location: str = Field(default="", max_length=150)
    skills: list[str] = Field(default_factory=list, max_length=80)
    experience: str = Field(default="", max_length=80)
    experience_years: float | None = Field(default=None, ge=0, le=60)
    qualification: str = Field(default="", max_length=120)
    age: int | None = Field(default=None, ge=14, le=100)
    age_as_of_date: str = Field(default="", max_length=10)
    category: str = Field(default="", max_length=40)


class JobInput(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    company: str = Field(min_length=1, max_length=180)
    location: str = Field(default="", max_length=180)
    country: str = Field(default="", max_length=100)
    employment_type: str = Field(default="Full-time", max_length=60)
    salary: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=12000)
    skills: list[str] = Field(default_factory=list, max_length=50)
    apply_url: str = Field(default="", max_length=2000)
    experience_level: str = Field(default="", max_length=40)
    work_mode: str = Field(default="", max_length=40)
    is_government: bool = False
    expires_at: str = Field(default="", max_length=40)
    required_qualification: str = Field(default="", max_length=120)
    min_age: int | None = Field(default=None, ge=14, le=80)
    max_age: int | None = Field(default=None, ge=14, le=80)
    eligible_categories: list[str] = Field(default_factory=list, max_length=12)
    age_cutoff_date: str = Field(default="", max_length=10)
    category_age_relaxations: dict[str, int] = Field(default_factory=dict)
    verified: bool = False
    last_verified_date: str = Field(default="", max_length=10)
    min_experience_years: float | None = Field(default=None, ge=0, le=50)
    max_experience_years: float | None = Field(default=None, ge=0, le=50)


class StatusInput(BaseModel):
    status: str | None = Field(default=None, pattern="^(applied|review|interview|offer|rejected)$")
    shortlisted: bool | None = None


class AdminUserActiveInput(BaseModel):
    active: bool


class AdminRecruiterApprovalInput(BaseModel):
    approved: bool


class AdminJobActiveInput(BaseModel):
    active: bool


class ApplicationNoteInput(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class ApplyInput(BaseModel):
    cover_note: str = Field(default="", max_length=4000)


class ParsedResumeUpdate(BaseModel):
    skills: list[str] = Field(default_factory=list, max_length=80)
    organizations: list[str] = Field(default_factory=list, max_length=30)
    education: list[str] = Field(default_factory=list, max_length=20)
    dates: list[str] = Field(default_factory=list, max_length=30)
    qualification: str = Field(default="", max_length=200)
    experience_years: float | None = Field(default=None, ge=0, le=60)


class ResumeReviewInput(BaseModel):
    target_job_id: str | None = Field(default=None, max_length=200)


class TailorInput(BaseModel):
    # Either a Pathway job id, or a job typed or pasted by the candidate (title/description/skills).
    job_id: str | None = Field(default=None, max_length=200)
    title: str = Field(default="", max_length=250)
    company: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=8000)
    skills: list[str] = Field(default_factory=list, max_length=60)
    use_ai: bool = False
    external_ai_consent: bool = False


class AssistantHistoryMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=2000)


class AssistantInput(BaseModel):
    message: str = Field(min_length=1, max_length=1200)
    target_job_id: str | None = Field(default=None, max_length=200)
    history: list[AssistantHistoryMessage] = Field(default_factory=list, max_length=10)


class RoadmapInput(BaseModel):
    target_job_id: str = Field(min_length=1, max_length=200)


def extract_resume(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data), strict=False)
        if len(reader.pages) > 60:
            raise HTTPException(413, "Resume PDF is limited to 60 pages")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif ext == ".docx":
        from docx import Document
        doc = Document(io.BytesIO(data))
        text = "\n".join(p.text for p in doc.paragraphs)
        for table in doc.tables:
            text += "\n" + "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)
    elif ext == ".txt":
        text = data.decode("utf-8", errors="replace")
    else:
        raise HTTPException(415, "Upload a PDF, DOCX, or TXT resume")
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 40:
        raise HTTPException(422, "Could not extract readable text. Scanned PDFs require OCR; upload a text-based PDF or DOCX.")
    return text[:200_000]


def extract_skills(text: str) -> list[str]:
    lower = text.lower()
    found = []
    terms = [(skill, skill) for skill in SKILLS]
    terms.extend((alias, canonical_skill(alias)) for alias in SKILL_ALIASES)
    for term, canonical in terms:
        pattern = r"(?<![a-z0-9+#])" + re.escape(term.lower()) + r"(?![a-z0-9+#])"
        if re.search(pattern, lower) and canonical not in found:
            found.append(canonical)
    return found


def extract_entities(text: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {"organizations": [], "education": [], "dates": []}
    education_section = extract_education_section(text)
    degree_entity = re.compile(r"(?i)\b(?:bachelor(?:'s)?|master(?:'s)?|b\.?\s?(?:com|sc|tech|a)|m\.?\s?(?:com|sc|tech)|mba|mca|diploma|iti|sslc|ph\.?d)\b")
    try:
        doc = _spacy_nlp(text[:100_000]) if _spacy_nlp is not None else None
        if doc is None:
            raise RuntimeError("spaCy model is unavailable")
        result["organizations"] = list(dict.fromkeys(e.text for e in doc.ents if e.label_ == "ORG" and not degree_entity.search(e.text)))[:30]
        result["dates"] = list(dict.fromkeys(e.text for e in doc.ents if e.label_ == "DATE"))[:30]
    except Exception:
        result["dates"] = list(dict.fromkeys(re.findall(r"\b(?:19|20)\d{2}\b", text)))[:30]
    result["education"] = [line[:250] for line in education_section.splitlines() if line.strip()][:20]
    return result


EDUCATION_HEADINGS = {"education", "qualifications", "academic background", "academics", "educational background"}
OTHER_RESUME_HEADINGS = {
    "summary", "profile", "objective", "work experience", "professional experience", "employment", "experience",
    "skills", "technical skills", "projects", "certifications", "certificates", "achievements", "awards",
    "languages", "references", "contact", "contact details", "personal details",
}


def extract_education_section(text: str) -> str:
    lines = text.splitlines()
    collected: list[str] = []
    in_education = False
    education_heading = re.compile(r"^\s*(education|qualifications|academic background|academics|educational background)\s*(?:[:\-]\s*(.*))?$", re.I)
    for line in lines:
        value = line.strip()
        if not value:
            continue
        header = education_heading.match(value)
        normalized = value.casefold().strip(" :\t-")
        if header:
            in_education = True
            if header.group(2):
                collected.append(header.group(2).strip())
            continue
        if in_education and normalized in OTHER_RESUME_HEADINGS:
            break
        if in_education:
            collected.append(value)
    return "\n".join(collected)


def resume_advice(text: str, skills: list[str], quality: dict[str, Any] | None = None) -> tuple[int, list[str]]:
    quality = quality or resume_score_components(text, skills)
    advice = [f"[{item['priority']}] {item['problem']} {item['fix']}" for item in quality.get("prioritized_suggestions", [])]
    if not advice:
        advice = [item["suggestion"] for item in quality["checks"] if not item["passed"]]
    return quality["score"], list(dict.fromkeys(advice))[:20]


def resume_sections(text: str) -> list[dict[str, Any]]:
    checks = [
        ("Contact details", r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
        ("Professional summary", r"\b(summary|profile|objective)\b"),
        ("Work experience", r"\b(experience|employment|work history|projects?)\b"),
        ("Education", r"\b(education|university|college|degree|sslc|diploma|hsc|12th|10th)\b"),
        ("Skills", r"\b(skills|technologies|competencies|expertise)\b"),
    ]
    return [{"name": name, "present": bool(re.search(pattern, text, re.I))} for name, pattern in checks]


SCORE_MAX_POINTS = {
    "contact_details": 10,
    "required_sections": 15,
    "skills_coverage": 25,
    "experience_projects": 20,
    "quantified_achievements": 10,
    "ats_formatting": 10,
    "language_grammar": 10,
}
SCORE_FORMULA = (
    "Sum of 7 components (100 points total): Contact & basic details (10), "
    "Required sections present (15), Skills coverage (25), Experience & projects (20), "
    "Quantified achievements (10), ATS formatting (10), Language & grammar (10)."
)


def _skill_learn_hints_map() -> dict[str, str]:
    return {
        "python": "Build a small automation or API script in Python and list it under Projects.",
        "sql": "Complete SQLBolt interactive exercises and mention queries/joins you wrote in a project.",
        "fastapi": "Build a 2-endpoint REST API with FastAPI and link the repository in Projects.",
        "react": "Create a small responsive React component/app and cite it in your project bullets.",
        "javascript": "Practice DOM/async tasks on MDN and highlight a working frontend project.",
        "excel": "Highlight pivot tables, VLOOKUP/XLOOKUP, or reporting templates you built in Excel.",
        "power bi": "Build a 1-page sample dashboard from a public CSV and mention it under Projects.",
        "data analysis": "Clean and summarize a real dataset (Pandas/Excel) and state the insight found.",
        "tally prime": "List GST billing, voucher entry, or bank reconciliation work done in Tally Prime.",
        "gst": "Mention GSTR-1/3B preparation or invoicing compliance tasks you assisted with.",
        "accounting": "Show ledger reconciliation, trial balance, or accounts payable/receivable experience.",
        "quantitative aptitude": "Practice timed arithmetic & DI sets and highlight numerical accuracy or exam prep.",
        "logical reasoning": "Include analytical problem-solving examples or puzzle/testing projects.",
        "general awareness": "Stay current with national affairs and list relevant quiz, research, or exam prep.",
        "current affairs": "Summarize policy/sector awareness if applying for public-service or analyst roles.",
        "typing": "Include your verified WPM speed (e.g., 35+ WPM) in your Skills section.",
        "data entry": "State accuracy rate and volume (e.g., 200+ records/day with 99% accuracy).",
        "communication": "Show presentations, client calls, documentation, or cross-team coordination.",
        "leadership": "Note team size mentored, student club led, or project ownership taken.",
        "autocad": "Include 2D/3D CAD drafting coursework or floor-plan/part drawings in Projects.",
        "cnc": "Specify machine types operated (turning/milling), tolerances held, and safety compliance.",
        "patient care": "List clinical rotation hours, ward support, or patient-vitals documentation.",
        "teaching": "Cite subjects taught, batch sizes, or lesson plans prepared.",
        "seo": "Show keyword audits, meta optimization, or organic traffic gains from a blog/site.",
        "git": "Host your projects on GitHub/GitLab with clean commits and link your profile.",
    }


def skill_learn_hint(skill: str) -> str:
    canonical = canonical_skill(skill)
    hints = _skill_learn_hints_map()
    if canonical.casefold() in hints:
        return hints[canonical.casefold()]
    resources = learning_resource_index().get(canonical.casefold(), [])
    if resources:
        return f"Learn via {resources[0]['title']} and add a short project bullet demonstrating {canonical}."
    return f"Practice {canonical} in a small hands-on task or course and add concrete evidence under Projects or Experience."


def generate_prioritized_suggestions(
    text: str,
    skills: list[str],
    breakdown: list[dict[str, Any]],
    grammar_issues: list[dict[str, str]],
    target_skills: list[str] | None = None,
) -> list[dict[str, str]]:
    suggestions: list[dict[str, str]] = []
    sections = resume_sections(text)
    missing_sections = [s["name"] for s in sections if not s["present"]]
    has_email = bool(re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", text))
    has_phone = bool(re.search(r"(?:\+?\d[\d\s().-]{7,}\d)", text))

    if not has_email or not has_phone:
        missing_parts = [p for p, ok in (("email address", has_email), ("phone number", has_phone)) if not ok]
        suggestions.append({
            "priority": "High",
            "category": "Contact details",
            "problem": f"Missing {' and '.join(missing_parts)} in the resume header.",
            "why_it_matters": "Recruiters and ATS parsers cannot contact you or associate your profile without clear contact details.",
            "fix": "Place your full name, city, phone number, and professional email on the top two lines in plain text.",
            "example": "Alex Morgan | Bengaluru, India | +91 98765 43210 | alex.morgan@email.com",
        })

    for sec in missing_sections:
        if sec == "Contact details":
            continue
        prio = "High" if sec in {"Work experience", "Education", "Skills"} else "Medium"
        example_map = {
            "Work experience": "Work Experience — Operations Intern, ABC Logistics (Jun 2024 – Dec 2024): Tracked 120+ daily dispatches in Excel.",
            "Education": "Education — B.Com, University of Calicut (2021 – 2024) | 12th HSE (2021).",
            "Skills": "Skills — Core: Python, SQL, Excel, Data Analysis | Tools: Git, Power BI.",
            "Professional summary": "Summary — Detail-oriented B.Com graduate skilled in Tally Prime, GST filing, and Excel reporting.",
        }
        suggestions.append({
            "priority": prio,
            "category": "Missing sections",
            "problem": f"No clearly labeled '{sec}' section was detected.",
            "why_it_matters": "ATS software and hiring managers scan standard headings first to verify qualifications and fit.",
            "fix": f"Add a standalone '{sec}' heading with concise, reverse-chronological entries.",
            "example": example_map.get(sec, f"{sec} — Add concise, verifiable details under this heading."),
        })

    weak_bullet_match = re.search(
        r"(?im)^.*?\b(responsible for|worked on|duties included|helped with|assisted in|tasked with)\b[^\n]{0,120}",
        text,
    )
    if weak_bullet_match:
        found_line = weak_bullet_match.group(0).strip()[:120]
        suggestions.append({
            "priority": "High",
            "category": "Weak bullet points",
            "problem": f"Passive or duty-focused phrasing found: \"{found_line}\".",
            "why_it_matters": "Duty-based phrasing describes a job description rather than what you actually built, solved, or improved.",
            "fix": "Start bullets with a strong action verb (Built, Automated, Managed, Reduced) and add scope or results.",
            "example": "Replace 'Responsible for monthly reports' with: 'Automated monthly Excel & SQL sales reports, cutting prep time by 30%.'",
        })
    elif not re.search(r"\b(achieved|built|created|delivered|developed|designed|grew|improved|increased|launched|led|managed|optimized|reduced|resolved|saved|streamlined|trained)\b", text, re.I):
        suggestions.append({
            "priority": "Medium",
            "category": "Weak bullet points",
            "problem": "Experience and project descriptions lack strong action verbs.",
            "why_it_matters": "Action verbs signal ownership and make contributions stand out in 6-second recruiter scans.",
            "fix": "Rewrite each bullet to begin with a specific past-tense action verb.",
            "example": "Built a customer-support ticket tracker in Python and SQL used by a 5-person team.",
        })

    has_metric = bool(re.search(r"(?:\b\d+(?:\.\d+)?\s?(?:%|percent|users?|customers?|clients?|employees?|people|teams?|hours?|days?|weeks?|months?|years?|projects?|orders?|records?|lakhs?|crores?|\$|₹|€|£)|(?:\$|₹|€|£)\s?\d[\d,.]*)", text, re.I))
    if not has_metric:
        suggestions.append({
            "priority": "Medium",
            "category": "Quantified achievements",
            "problem": "No measurable outcomes (percentages, counts, savings, or volumes) were detected.",
            "why_it_matters": "Numbers prove impact and distinguish top candidates from peers with identical skills.",
            "fix": "Add truthful scale, volume, time saved, or accuracy metrics to at least 2–3 bullets.",
            "example": "Reconciled 150+ vendor invoices per month in Tally Prime with zero audit discrepancies.",
        })

    normalized_resume = {canonical_skill(s).casefold() for s in skills}
    if target_skills:
        missing_target = [canonical_skill(s) for s in target_skills if canonical_skill(s).casefold() not in normalized_resume]
        if missing_target:
            top_missing = missing_target[:5]
            suggestions.append({
                "priority": "High",
                "category": "Missing keywords",
                "problem": f"Missing {len(missing_target)} keyword(s) listed in the target role: {', '.join(top_missing)}.",
                "why_it_matters": "Applicant tracking systems and recruiters filter resumes by role-specific skills and tools.",
                "fix": "Only if you genuinely have experience with them, mirror these exact skill names in your Skills list and bullets.",
                "example": f"Skills: {', '.join((skills[:4] + top_missing[:2])[:6])} — plus a project bullet showing {top_missing[0]}.",
            })
    elif len(skills) < 5:
        suggestions.append({
            "priority": "High",
            "category": "Missing keywords",
            "problem": f"Only {len(skills)} recognizable skill keyword(s) were detected.",
            "why_it_matters": "Too few explicit skill keywords reduce match percentages across both private and government job lists.",
            "fix": "Add a dedicated Skills section listing your real technical, domain, and tool keywords (aim for 6–12 relevant skills).",
            "example": "Technical & Domain Skills: Python, SQL, Excel, Data Analysis, Communication, Problem Solving.",
        })

    nonempty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    long_lines = sum(len(line) > 180 for line in nonempty_lines)
    table_markers = sum(line.count("|") >= 3 for line in nonempty_lines)
    if len(text.strip()) < 300:
        suggestions.append({
            "priority": "High",
            "category": "Formatting",
            "problem": "Extracted resume text is very short (under 300 characters).",
            "why_it_matters": "Very sparse text or image-heavy layouts leave ATS parsers with little to match.",
            "fix": "Ensure your resume uses selectable text (not embedded images) and includes clear bullets for education, skills, and work/projects.",
            "example": "Use a clean single-column Word/Google Docs export to PDF with 1–2 pages of structured bullets.",
        })
    if table_markers:
        suggestions.append({
            "priority": "Medium",
            "category": "Formatting",
            "problem": "Multi-column table layout markers ('|') were detected in extracted text.",
            "why_it_matters": "Complex tables and multi-column sidebars often scramble reading order in older ATS parsers.",
            "fix": "Convert tables into standard single-column sections with left-aligned headings and bullet points.",
            "example": "Use 'Skills: Python, SQL, Git' on one line instead of a 3-column skill table.",
        })
    if nonempty_lines and long_lines / len(nonempty_lines) > 0.25:
        suggestions.append({
            "priority": "Low",
            "category": "Formatting",
            "problem": "Many lines are unusually long paragraphs (over 180 characters).",
            "why_it_matters": "Dense blocks of prose are hard for recruiters to skim quickly.",
            "fix": "Break long paragraphs into crisp 1–2 line bullet points.",
            "example": "• Built REST endpoints in FastAPI serving 5,000+ daily requests.\n• Reduced query latency by 40% via SQL indexing.",
        })

    for issue in grammar_issues[:4]:
        suggestions.append({
            "priority": "Medium" if issue.get("source") in {"LanguageTool", "Pathway local fallback"} else "Low",
            "category": "Grammar and spelling",
            "problem": f"Possible issue: \"{issue['original']}\" ({issue.get('reason', 'Spelling or grammar')}).",
            "why_it_matters": "Typos and repeated words lower perceived attention to detail in screening.",
            "fix": f"Replace \"{issue['original']}\" with \"{issue['fix']}\".",
            "example": f"Correction: \"{issue['original']}\" → \"{issue['fix']}\"",
        })

    if not suggestions:
        suggestions.append({
            "priority": "Low",
            "category": "Missing keywords",
            "problem": "No major structural or grammar issues detected.",
            "why_it_matters": "Tailoring your summary and top bullets to each specific vacancy boosts shortlist rates further.",
            "fix": "Mirror the exact terminology of your chosen role in your top 3 bullets.",
            "example": "Summary: Tailored to [Target Role] with verified experience in [Top 2 Job Skills].",
        })

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    suggestions.sort(key=lambda item: priority_rank.get(item["priority"], 2))
    return suggestions[:20]


def resume_score_components(text: str, skills: list[str], target_skills: list[str] | None = None,
                            grammar_issues: list[dict[str, str]] | None = None) -> dict[str, Any]:
    grammar_issues = llm.grammar_check(text) if grammar_issues is None else grammar_issues
    sections = resume_sections(text)

    # 1. Contact and basic details (10)
    has_email = bool(re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", text))
    has_phone = bool(re.search(r"(?:\+?\d[\d\s().-]{7,}\d)", text))
    has_location_or_link = bool(re.search(r"(?:linkedin\.com|github\.com|india|bengaluru|mumbai|delhi|chennai|hyderabad|pune|kochi|kolkata|new york|london|\b\d{6}\b)", text, re.I))
    contact_points = (5 if has_email else 0) + (3 if has_phone else 0) + (2 if has_location_or_link else 0)
    if contact_points == 10:
        contact_reason = "Email, phone, and location/profile link detected."
    else:
        missing_c = [lbl for lbl, ok in (("email", has_email), ("phone", has_phone), ("location/link", has_location_or_link)) if not ok]
        contact_reason = f"Missing {', '.join(missing_c)} in header ({contact_points}/10)."

    # 2. Required sections present (15)
    present_count = sum(item["present"] for item in sections)
    section_points = min(15, present_count * 3)
    if present_count == len(sections):
        section_reason = f"All {len(sections)} core sections detected."
    else:
        missing_sec = [item["name"] for item in sections if not item["present"]]
        section_reason = f"{present_count} of {len(sections)} core sections found (missing: {', '.join(missing_sec)})."

    # 3. Skills coverage (25)
    normalized_resume = {canonical_skill(skill).casefold() for skill in skills}
    normalized_target = list(dict.fromkeys(canonical_skill(skill) for skill in (target_skills or []) if skill.strip()))
    breadth_pts = min(10, round(len(normalized_resume) * 1.25))
    if normalized_target:
        matched = sum(skill.casefold() in normalized_resume for skill in normalized_target)
        target_pts = round(15 * matched / len(normalized_target))
        skills_points = min(25, breadth_pts + target_pts)
        skills_reason = f"{len(normalized_resume)} skills parsed; matched {matched} of {len(normalized_target)} target role skills."
    else:
        if len(normalized_resume) >= 10:
            skills_points = 25
        elif len(normalized_resume) >= 6:
            skills_points = 20
        elif len(normalized_resume) >= 3:
            skills_points = 15
        elif len(normalized_resume) >= 1:
            skills_points = 8
        else:
            skills_points = 0
        skills_reason = f"{len(normalized_resume)} relevant skill(s) detected from resume text."

    # 4. Experience and projects (20)
    has_exp_heading = bool(re.search(r"\b(work experience|professional experience|experience|employment|projects?|internship)\b", text, re.I))
    has_dates = bool(re.search(r"\b(?:19|20)\d{2}\b", text))
    action_lines = len(re.findall(r"(?im)^.*?\b(achieved|built|created|delivered|developed|designed|grew|improved|increased|launched|led|managed|optimized|reduced|resolved|saved|streamlined|trained|worked)\b", text))
    exp_points = (8 if has_exp_heading else 0) + (6 if has_dates else 0) + min(6, action_lines * 2)
    exp_points = min(20, exp_points)
    if exp_points >= 16:
        exp_reason = "Clear experience/projects section with dates and descriptive work lines."
    else:
        exp_notes = []
        if not has_exp_heading:
            exp_notes.append("add Experience/Projects heading")
        if not has_dates:
            exp_notes.append("add dates/years")
        if action_lines < 3:
            exp_notes.append("add more descriptive project/work bullets")
        exp_reason = "To strengthen experience: " + ", ".join(exp_notes) + "."

    # 5. Quantified achievements (10)
    action_verb = bool(re.search(r"\b(achieved|built|created|delivered|developed|designed|grew|improved|increased|launched|led|managed|reduced|saved|streamlined|trained)\b", text, re.I))
    measurable = bool(re.search(r"(?:\b\d+(?:\.\d+)?\s?(?:%|percent|users?|customers?|clients?|employees?|people|teams?|hours?|days?|weeks?|months?|years?|projects?|orders?|records?|\$|₹|€|£)|(?:\$|₹|€|£)\s?\d[\d,.]*)", text, re.I))
    achievement_points = (4 if action_verb else 0) + (6 if measurable else 0)
    if achievement_points == 10:
        achievement_reason = "Strong action verbs and measurable numeric outcomes detected."
    elif action_verb:
        achievement_reason = "Action verbs found, but measurable numbers/percentages are missing."
    elif measurable:
        achievement_reason = "Metrics found; start bullets with stronger action verbs."
    else:
        achievement_reason = "Add action verbs and measurable results (%, counts, or time saved)."

    # 6. ATS formatting (10)
    nonempty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    long_lines = sum(len(line) > 180 for line in nonempty_lines)
    table_markers = sum(line.count("|") >= 3 for line in nonempty_lines)
    ats_points = 10
    ats_notes = []
    if len(text.strip()) < 300:
        ats_points -= 3
        ats_notes.append("extracted text is very short")
    if nonempty_lines and long_lines / len(nonempty_lines) > 0.25:
        ats_points -= 3
        ats_notes.append("many lines exceed 180 chars")
    if table_markers:
        ats_points -= 2
        ats_notes.append("table-like '|' formatting detected")
    if not has_email:
        ats_points -= 2
        ats_notes.append("email missing in text")
    ats_points = max(0, ats_points)
    ats_reason = "Clean readable text structure and standard single-column formatting." if not ats_notes else "ATS risk: " + "; ".join(ats_notes) + "."

    # 7. Language and grammar (10)
    grammar_points = max(0, 10 - len(grammar_issues) * 2)
    engine_note = "LanguageTool" if llm.language_tool_ready() else "local grammar checks"
    if not grammar_issues:
        grammar_reason = f"No spelling or grammar errors flagged ({engine_note})."
    else:
        grammar_reason = f"{len(grammar_issues)} spelling/grammar issue(s) flagged ({engine_note})."

    score_breakdown = [
        {"key": "contact_details", "name": "Contact and basic details", "points": contact_points, "max_points": SCORE_MAX_POINTS["contact_details"], "reason": contact_reason},
        {"key": "required_sections", "name": "Required sections present", "points": section_points, "max_points": SCORE_MAX_POINTS["required_sections"], "reason": section_reason},
        {"key": "skills_coverage", "name": "Skills coverage", "points": skills_points, "max_points": SCORE_MAX_POINTS["skills_coverage"], "reason": skills_reason},
        {"key": "experience_projects", "name": "Experience and projects", "points": exp_points, "max_points": SCORE_MAX_POINTS["experience_projects"], "reason": exp_reason},
        {"key": "quantified_achievements", "name": "Quantified achievements", "points": achievement_points, "max_points": SCORE_MAX_POINTS["quantified_achievements"], "reason": achievement_reason},
        {"key": "ats_formatting", "name": "ATS formatting", "points": ats_points, "max_points": SCORE_MAX_POINTS["ats_formatting"], "reason": ats_reason},
        {"key": "language_grammar", "name": "Language and grammar", "points": grammar_points, "max_points": SCORE_MAX_POINTS["language_grammar"], "reason": grammar_reason},
    ]
    score = sum(item["points"] for item in score_breakdown)

    components = [
        {
            "key": item["key"],
            "name": item["name"],
            "points": item["points"],
            "max_points": item["max_points"],
            "reason": item["reason"],
            "weight": item["max_points"],
            "score": round(100 * item["points"] / max(item["max_points"], 1)),
            "available": True,
            "details": item["reason"],
        }
        for item in score_breakdown
    ]
    checks = [
        {
            "name": item["name"],
            "passed": item["points"] >= round(0.75 * item["max_points"]),
            "suggestion": item["reason"],
            "score": round(100 * item["points"] / max(item["max_points"], 1)),
            "weight": item["max_points"],
            "available": True,
        }
        for item in score_breakdown
    ]
    if not all(section["present"] for section in sections):
        for section in sections:
            if not section["present"]:
                checks.append({
                    "name": f"Section: {section['name']}",
                    "passed": False,
                    "suggestion": f"Add a clearly labeled {section['name']} section.",
                    "score": None,
                    "weight": 0,
                    "available": True,
                })

    prioritized = generate_prioritized_suggestions(text, skills, score_breakdown, grammar_issues, target_skills=target_skills)
    return {
        "score": score,
        "max_score": 100,
        "score_label": "Pathway resume quality",
        "score_breakdown": score_breakdown,
        "score_components": components,
        "score_formula": SCORE_FORMULA,
        "checks": checks,
        "grammar_issues": grammar_issues,
        "sections": sections,
        "prioritized_suggestions": prioritized,
    }


_model = None
_spacy_nlp = None
_spacy_ready = False
_sentence_transformer_ready = False
_nlp_models_initialized = False
_model_lock = Lock()


def load_nlp_models() -> None:
    """Load each optional NLP model at startup and cache it for request handlers."""
    global _model, _spacy_nlp, _spacy_ready, _sentence_transformer_ready, _nlp_models_initialized
    with _model_lock:
        if _nlp_models_initialized:
            return
        try:
            import spacy
            _spacy_nlp = spacy.load(os.getenv("SPACY_MODEL", "en_core_web_sm"))
            _spacy_ready = True
        except Exception:
            _spacy_nlp = None
            _spacy_ready = False

        model_name = os.getenv("SENTENCE_TRANSFORMER_MODEL", "sentence-transformers/all-MiniLM-L6-v2").strip()
        if model_name.lower() not in {"", "disabled", "off"}:
            try:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(model_name)
                _sentence_transformer_ready = True
            except Exception:
                _model = None
                _sentence_transformer_ready = False
        _nlp_models_initialized = True


def semantic_similarity(resume_text: str, job_text: str) -> tuple[float | None, str]:
    scores = batch_semantic_similarities(resume_text, [job_text])
    return (scores[0], "sentence_transformer") if scores and scores[0] is not None else (None, "skill_overlap_fallback")


def batch_semantic_similarities(resume_text: str, job_texts: list[str]) -> list[float | None]:
    model_name = os.getenv("SENTENCE_TRANSFORMER_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    if not job_texts or model_name.strip().lower() in {"", "disabled", "off"}:
        return [None] * len(job_texts)
    if not _sentence_transformer_ready or _model is None:
        return [None] * len(job_texts)
    try:
        from sentence_transformers import util
        inputs = [resume_text[:5000]] + [text[:5000] for text in job_texts]
        embeddings = _model.encode(inputs, convert_to_tensor=True, normalize_embeddings=True)
        sims = util.cos_sim(embeddings[0], embeddings[1:])[0]
        return [float(value.item()) for value in sims]
    except Exception:
        return [None] * len(job_texts)


def tfidf_cosine_similarity(first: str, second: str) -> float | None:
    """Return standard-library TF-IDF cosine similarity, or None for empty text."""
    documents = [re.findall(r"[a-z0-9]+(?:[+#][a-z0-9]+)*", value.casefold()) for value in (first, second)]
    if not any(documents):
        return None
    counts = [dict() for _ in documents]
    for index, tokens in enumerate(documents):
        for token in tokens:
            counts[index][token] = counts[index].get(token, 0) + 1
    vocabulary = set(counts[0]) | set(counts[1])
    weighted = [dict() for _ in documents]
    for token in vocabulary:
        document_frequency = sum(token in doc for doc in counts)
        inverse_frequency = math.log(3 / (1 + document_frequency)) + 1
        for index in range(2):
            frequency = counts[index].get(token, 0)
            if frequency:
                weighted[index][token] = (1 + math.log(frequency)) * inverse_frequency
    dot = sum(weighted[0].get(token, 0) * weighted[1].get(token, 0) for token in vocabulary)
    norm_first = math.sqrt(sum(value * value for value in weighted[0].values()))
    norm_second = math.sqrt(sum(value * value for value in weighted[1].values()))
    if not norm_first or not norm_second:
        return None
    return max(0.0, min(1.0, dot / (norm_first * norm_second)))


def compute_match(resume_text: str, resume_skills: list[str], job: dict[str, Any],
                  precomputed_semantic: float | None = None, use_precomputed: bool = False) -> dict[str, Any]:
    job_skills = job.get("skills", [])
    norm_resume, implied_by = expand_skills(resume_skills)
    canonical_jobs = {s: canonical_skill(s) for s in job_skills}
    norm_job = {skill.casefold() for skill in canonical_jobs.values()}
    common = norm_resume & norm_job
    missing = [s for s in job_skills if canonical_skill(s).casefold() not in norm_resume]
    overlap = len(common) / max(len(norm_job), 1)
    if use_precomputed:
        semantic = precomputed_semantic
        method = "sentence_transformer" if semantic is not None else "skill_overlap_fallback"
    else:
        semantic, method = semantic_similarity(resume_text, f"{job.get('title','')}\n{job.get('description','')}\n{' '.join(job_skills)}")
    text_similarity = semantic
    if semantic is not None:
        semantic_score = max(0, min(100, round(max(0, semantic) * 100)))
        score = round(max(0, min(100, 0.55 * overlap * 100 + 0.45 * semantic_score))) if job_skills else semantic_score
    else:
        semantic_score = None
        if job_skills:
            score = round(100 * overlap)
            method = "skill_overlap_fallback"
        else:
            text_similarity = tfidf_cosine_similarity(resume_text, f"{job.get('title','')}\n{job.get('description','')}")
            method = "tfidf_cosine_fallback" if text_similarity is not None else "text_similarity_unavailable"
            score = round(100 * text_similarity) if text_similarity is not None else 0
    total = len(norm_job)
    if job_skills and semantic is not None:
        explanation = f"{len(common)} of {total} listed skills matched. The score combines skill overlap (55%) and Sentence-BERT similarity (45%)."
    elif job_skills:
        explanation = f"{len(common)} of {total} listed skills matched. Text-model similarity was unavailable, so the score uses skill overlap only."
    elif semantic is not None:
        explanation = f"No structured skills were listed; the score uses Sentence-BERT text similarity ({semantic_score}%)."
    elif text_similarity is not None:
        explanation = f"No structured skills were listed; the score uses TF-IDF cosine text similarity ({score}%)."
    else:
        explanation = "No structured skills were listed and there was not enough readable text to calculate a similarity score."
    matched = sorted({canonical_skill(s) for s in job_skills if canonical_skill(s).casefold() in common})
    implied = {skill: implied_by[skill] for skill in matched if skill in implied_by}
    if implied:
        explanation += " Counted from related experience: " + ", ".join(f"{k} (via {v})" for k, v in implied.items()) + "."
    return {"score": score, "matched_skills": matched, "implied_skills": implied, "missing_skills": missing, "method": method,
            "skill_overlap": round(overlap * 100), "semantic_similarity": semantic_score,
            "text_similarity": round(text_similarity * 100) if text_similarity is not None else None,
            "explanation": explanation}


def row_job(row: sqlite3.Row) -> dict[str, Any]:
    job = dict(row)
    job["skills"] = json.loads(job.pop("skills_json", "[]"))
    job["eligible_categories"] = json.loads(job.pop("eligible_categories_json", "[]") or "[]")
    job["category_age_relaxations"] = json.loads(job.pop("category_age_relaxations_json", "{}") or "{}")
    job["active"] = bool(job.get("active"))
    job["is_government"] = bool(job.get("is_government"))
    job["verified"] = bool(job.get("verified"))
    if job["is_government"]:
        job["listing_kind"] = "official_notice" if job["verified"] else ("recurring_exam_reference" if str(job.get("id", "")).startswith("gov:gov-") else "unverified_notification")
    else:
        job["listing_kind"] = "job"
    return job


def infer_seniority_band(title: str, experience_level: str = "", description: str = "",
                         min_exp_years: float | None = None, max_exp_years: float | None = None) -> dict[str, Any]:
    if min_exp_years is not None:
        band = seniority_band_for_years(min_exp_years)
        return {
            "key": experience_level or band["key"],
            "min_years": float(min_exp_years),
            "max_years": float(max_exp_years) if max_exp_years is not None else band["max_years"],
            "range": band["range"],
        }
    level = (experience_level or "").strip()
    for band in SENIORITY_LADDER:
        if level.lower() == band["key"].lower():
            return dict(band)
    text = f"{title} {description[:800]}".lower()
    if re.search(r"\b(managing director|chief executive|ceo|cfo|cto|coo|md\b|president)\b", text):
        return dict(SENIORITY_LADDER[5])
    if re.search(r"\b(general manager|senior manager|senior mgr|\bgm\b|vice president|\bvp\b|director|head of)\b", text):
        return dict(SENIORITY_LADDER[4])
    if re.search(r"\b(manager|engineering manager|product manager|project manager)\b", text) or level.lower() == "senior":
        return dict(SENIORITY_LADDER[3])
    if re.search(r"\b(team lead|tech lead|lead\b|principal|staff)\b", text):
        return dict(SENIORITY_LADDER[2])
    if level.lower() in {"mid-level", "mid", "executive"} or re.search(r"\b(executive|associate|specialist|analyst|engineer|developer)\b", text):
        if re.search(r"\b(intern|internship|fresher|entry[- ]level|junior|trainee|graduate)\b", text) or level.lower() == "entry":
            return dict(SENIORITY_LADDER[0])
        return dict(SENIORITY_LADDER[1])
    if re.search(r"\b(intern|internship|fresher|entry[- ]level|junior|trainee|graduate)\b", text) or level.lower() == "entry":
        return dict(SENIORITY_LADDER[0])
    return dict(SENIORITY_LADDER[1])


def evaluate_private_seniority(candidate_years: float | None, job: dict[str, Any]) -> dict[str, Any]:
    band = infer_seniority_band(
        job.get("title", ""),
        job.get("experience_level", ""),
        job.get("description", ""),
        job.get("min_experience_years"),
        job.get("max_experience_years"),
    )
    min_req = float(band["min_years"] or 0.0)
    if candidate_years is None:
        return {
            "suitable": True,
            "status": "unknown",
            "band": band["key"],
            "range": band["range"],
            "min_years": min_req,
            "max_years": band["max_years"],
            "candidate_years": None,
            "note": f"Requires {band['key']} ({band['range']}). Add years of experience to verify.",
        }
    gap = min_req - float(candidate_years)
    if gap >= 3.0:
        return {
            "suitable": False,
            "status": "needs_more_experience",
            "band": band["key"],
            "range": band["range"],
            "min_years": min_req,
            "max_years": band["max_years"],
            "candidate_years": candidate_years,
            "note": f"{band['key']} needs more senior experience ({band['range']} required)",
        }
    if gap > 0:
        return {
            "suitable": True,
            "status": "stretch",
            "band": band["key"],
            "range": band["range"],
            "min_years": min_req,
            "max_years": band["max_years"],
            "candidate_years": candidate_years,
            "note": f"Stretch role · {band['key']} ({band['range']})",
        }
    return {
        "suitable": True,
        "status": "suitable",
        "band": band["key"],
        "range": band["range"],
        "min_years": min_req,
        "max_years": band["max_years"],
        "candidate_years": candidate_years,
        "note": f"Fits {band['key']} ({band['range']})",
    }


def evaluate_government_eligibility(
    candidate_qualification: str,
    job: dict[str, Any],
    candidate_years: float | None = None,
    candidate_age: int | None = None,
    candidate_category: str = "",
    candidate_age_as_of_date: str = "",
) -> dict[str, Any]:
    req_qual = (job.get("minimum_qualification") or job.get("required_qualification") or "").strip()
    verified = bool(job.get("verified", False))
    cand_rank = qualification_rank(candidate_qualification)
    req_rank = qualification_rank(req_qual)
    checks: dict[str, dict[str, str]] = {}

    if not req_qual:
        checks["qualification"] = {"status": "not_specified", "message": "No minimum qualification was recorded."}
    elif req_rank == 0:
        checks["qualification"] = {"status": "check_notice", "message": f"Confirm the qualification rule ({req_qual}) in the official notice."}
    elif cand_rank == 0:
        checks["qualification"] = {"status": "check_profile", "message": f"Add a confirmed qualification to compare with the {req_qual} minimum."}
    elif cand_rank < req_rank:
        checks["qualification"] = {"status": "not_eligible", "message": f"The estimated qualification ({candidate_qualification}) is below the {req_qual} minimum."}
    else:
        checks["qualification"] = {"status": "pass", "message": f"Qualification meets the listed {req_qual} minimum."}

    min_experience = job.get("min_experience_years")
    max_experience = job.get("max_experience_years")
    experience_note = (job.get("experience_required") or job.get("experience_level") or "").strip()
    if min_experience is not None or max_experience is not None:
        if candidate_years is None:
            checks["experience"] = {"status": "check_profile", "message": "Add your years of experience to compare with the listed requirement."}
        elif min_experience is not None and candidate_years < float(min_experience):
            checks["experience"] = {"status": "not_eligible", "message": f"The listed minimum is {float(min_experience):g} years of experience."}
        elif max_experience is not None and candidate_years > float(max_experience):
            checks["experience"] = {"status": "not_eligible", "message": f"The listed maximum is {float(max_experience):g} years of experience."}
        else:
            checks["experience"] = {"status": "pass", "message": "Experience meets the recorded range."}
    elif experience_note:
        checks["experience"] = {"status": "check_notice", "message": f"Experience is listed as {experience_note}; confirm the exact rule in the notice."}
    else:
        checks["experience"] = {"status": "not_specified", "message": "No experience requirement was recorded."}

    min_age = job.get("min_age")
    max_age = job.get("max_age")
    age_note = (job.get("age_limit_note") or "").strip()
    if min_age is not None or max_age is not None:
        cutoff = (job.get("age_cutoff_date") or "").strip()
        try:
            if cutoff:
                date.fromisoformat(cutoff)
        except ValueError:
            cutoff = ""
        if not cutoff:
            checks["age"] = {"status": "check_notice", "message": "The notice age cut-off date was not recorded; check the official notice."}
        elif candidate_age is None or candidate_age_as_of_date != cutoff:
            checks["age"] = {"status": "check_profile", "message": f"Enter your age specifically as of {cutoff} to compare with the notice limit."}
        else:
            relaxations = job.get("category_age_relaxations") or {}
            extra = int(relaxations.get((candidate_category or "").strip(), 0) or 0)
            effective_max = int(max_age) + extra if max_age is not None else None
            if min_age is not None and candidate_age < int(min_age):
                checks["age"] = {"status": "not_eligible", "message": f"Age {candidate_age} on {cutoff} is below the listed minimum of {int(min_age)}."}
            elif effective_max is not None and candidate_age > effective_max:
                checks["age"] = {"status": "not_eligible", "message": f"Age {candidate_age} on {cutoff} is above the listed maximum of {effective_max} for this category."}
            else:
                checks["age"] = {"status": "pass", "message": f"Age is within the recorded limit as of {cutoff}."}
    elif age_note:
        checks["age"] = {"status": "check_notice", "message": "The notice has age rules that are not entered as structured limits."}
    else:
        checks["age"] = {"status": "check_notice", "message": "Age limits were not recorded; check the official notice."}

    eligible_categories = [str(value).strip() for value in (job.get("eligible_categories") or []) if str(value).strip()]
    category = (candidate_category or "").strip()
    if eligible_categories:
        allowed = {value.casefold() for value in eligible_categories}
        if not category:
            checks["category"] = {"status": "check_profile", "message": "Add your category to compare with the listed categories."}
        elif category.casefold() not in allowed:
            checks["category"] = {"status": "not_eligible", "message": f"The listed categories are {', '.join(eligible_categories)}."}
        else:
            checks["category"] = {"status": "pass", "message": "Category is included in the listed categories."}
    else:
        checks["category"] = {"status": "check_notice", "message": "Eligible categories were not recorded; check the official notice."}

    failed = [check["message"] for check in checks.values() if check["status"] == "not_eligible"]
    pending = [check["message"] for check in checks.values() if check["status"] in {"check_profile", "check_notice"}]
    if failed:
        status, label, reason = "not_eligible", "Not eligible by listed criteria", " ".join(failed)
    elif pending or not verified:
        status, label = "check_notice", "Add details / check official notice"
        reason = " ".join(pending) if pending else "Recorded criteria appear to pass; confirm the official notice."
        if not verified:
            reason += " This listing has not been verified by an administrator."
    else:
        status, label, reason = "eligible", "Eligible by listed criteria", "All recorded qualification, experience, age, and category checks pass."

    details = [f"{name.title()}: {check['message']}" for name, check in checks.items()]
    return {
        "status": status,
        "label": label,
        "reason": reason,
        "verified": verified,
        "checks": checks,
        "not_checked_note": "Eligibility checks: " + " ".join(details) + " Confirm attempts, domicile, category relaxations, physical standards, and any other rules in the official notice.",
        "official_notice_warning": "A match score is not proof of eligibility. Confirm every rule in the official notification.",
    }


def fetch_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "PathwayJobMatcher/1.0 (job feed attribution enabled)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as response:
        if response.status != 200:
            raise RuntimeError(f"Provider returned HTTP {response.status}")
        return json.loads(response.read(8_000_000).decode("utf-8"))


def infer_country(location: str, remote_worldwide: bool = False) -> str:
    if remote_worldwide or "worldwide" in location.lower():
        return "Worldwide"
    known = ["India", "United States", "USA", "Canada", "United Kingdom", "UK", "Germany", "France", "Australia", "Singapore", "Netherlands"]
    for country in known:
        if country.lower() in location.lower():
            return "United States" if country == "USA" else "United Kingdom" if country == "UK" else country
    return ""


def html_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def infer_experience(title: str, description: str = "") -> str:
    value = f"{title} {description[:1500]}".lower()
    if re.search(r"\b(intern|internship|graduate|entry.level|junior|new grad)\b", value):
        return "Entry"
    if re.search(r"\b(senior|staff|principal|director|head of|vice president|vp|chief)\b", value):
        return "Senior"
    return "Mid-level"


def normalize_provider_date(value: Any) -> str:
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"\d{9,16}", str(value).strip()):
            timestamp = float(value)
            if abs(timestamp) >= 100_000_000_000:
                timestamp /= 1000
            return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OSError, OverflowError):
        return ""


def expiration_from(posted_at: str, explicit: str = "") -> str:
    value = explicit or posted_at
    try:
        if explicit and re.fullmatch(r"\d{4}-\d{2}-\d{2}", explicit):
            value = explicit + "T23:59:59+00:00"
        parsed_value = normalize_provider_date(value)
        if not parsed_value:
            raise ValueError("Invalid provider date")
        parsed = datetime.fromisoformat(parsed_value)
        if explicit:
            return parsed.astimezone(timezone.utc).isoformat()
        return (parsed.astimezone(timezone.utc) + timedelta(days=45)).isoformat()
    except (ValueError, AttributeError):
        return (utcnow() + timedelta(days=45)).isoformat()


def fetch_job_pages(base: str, page_limit: int = 10) -> tuple[list[dict[str, Any]], bool]:
    items: list[dict[str, Any]] = []
    url = base
    visited: set[str] = set()
    complete = False
    for _ in range(page_limit):
        if url in visited:
            break
        visited.add(url)
        payload = fetch_json(url)
        page_items = payload.get("data", []) if isinstance(payload, dict) else []
        items.extend(x for x in page_items if isinstance(x, dict))
        links = payload.get("links", {}) if isinstance(payload, dict) else {}
        meta = payload.get("meta", {}) if isinstance(payload, dict) else {}
        next_url = links.get("next") if isinstance(links, dict) else None
        current = meta.get("current_page") if isinstance(meta, dict) else None
        last = meta.get("last_page") if isinstance(meta, dict) else None
        if next_url:
            url = urllib.parse.urljoin(url, str(next_url))
            continue
        if current is not None and last is not None and int(current) < int(last):
            parts = urllib.parse.urlsplit(base)
            query = urllib.parse.parse_qs(parts.query)
            query["page"] = [str(int(current) + 1)]
            url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query, doseq=True), parts.fragment))
            continue
        complete = True
        break
    return items, complete


def store_provider_job(db: sqlite3.Connection, source: str, source_id: str, title: str, company: str,
                       location: str, country: str, employment_type: str, salary: str, description: str,
                       skills: list[str], apply_url: str, posted_at: str, credit: str,
                       work_mode: str = "", experience_level: str = "", is_government: bool = False,
                       expires_at: str = "") -> bool:
    job_id = f"{source}:{source_id}"
    cur = db.execute("""INSERT INTO jobs(id,source,source_id,title,company,location,country,employment_type,salary,
        description,skills_json,apply_url,posted_at,source_credit,active,admin_removed,created_at,expires_at,experience_level,work_mode,is_government)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?,?,?,?,?) ON CONFLICT(source,source_id) DO UPDATE SET
        title=excluded.title,company=excluded.company,location=excluded.location,country=excluded.country,
        employment_type=excluded.employment_type,salary=excluded.salary,description=excluded.description,
        skills_json=excluded.skills_json,apply_url=excluded.apply_url,posted_at=excluded.posted_at,
        source_credit=excluded.source_credit,active=CASE WHEN jobs.admin_removed=1 THEN 0 ELSE 1 END,expires_at=excluded.expires_at,
        experience_level=excluded.experience_level,work_mode=excluded.work_mode,is_government=excluded.is_government""",
        (job_id,source,source_id,title,company,location,country,employment_type,salary,description,
         json.dumps(skills),apply_url,posted_at,credit,utcnow().isoformat(),expires_at,experience_level,work_mode,int(is_government)))
    return cur.rowcount > 0


def sync_arbeitnow(base: str = "https://www.arbeitnow.com/api/job-board-api", source: str = "arbeitnow") -> int:
    items, complete = fetch_job_pages(base)
    count = 0
    with connect() as db:
        db.execute("CREATE TEMP TABLE seen_provider_jobs (source_id TEXT PRIMARY KEY)")
        for item in items[:5000]:
            loc = item.get("location") or "Europe"
            tags = item.get("tags") or []
            source_id = str(item.get("slug") or item.get("url") or item.get("title"))
            posted = normalize_provider_date(item.get("created_at"))
            role_type = item.get("job_types") or item.get("job_type") or []
            if isinstance(role_type, list):
                role_type = ", ".join(str(x) for x in role_type)
            remote = bool(item.get("remote"))
            if source_id:
                db.execute("INSERT OR IGNORE INTO seen_provider_jobs(source_id) VALUES(?)", (source_id,))
            if store_provider_job(db,source,source_id,item.get("title") or "Untitled",item.get("company_name") or "Unknown",
                loc,infer_country(loc),str(role_type),str(item.get("salary") or ""),html_text(item.get("description") or ""),tags,
                item.get("url") or "",posted,"Arbeitnow public job-board API", "Remote" if remote else "Unspecified",
                infer_experience(item.get("title") or "",html_text(item.get("description") or "")),False,expiration_from(posted,str(item.get("expires_at") or ""))):
                count += 1
        if complete and items:
            db.execute("UPDATE jobs SET active=0 WHERE source=? AND source_id NOT IN (SELECT source_id FROM seen_provider_jobs)",(source,))
        db.execute("INSERT INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES(?,?,?, '') ON CONFLICT(source) DO UPDATE SET synced_at=excluded.synced_at,jobs_seen=excluded.jobs_seen,last_error=''", (source,utcnow().isoformat(),len(items)))
    return count


def greenhouse_boards() -> list[tuple[str, str]]:
    """Configured public Greenhouse boards, formatted as Company:board-token."""
    boards = []
    for entry in os.getenv("GREENHOUSE_BOARDS", "").split(","):
        name, separator, token = entry.strip().partition(":")
        if separator and name.strip() and re.fullmatch(r"[A-Za-z0-9_-]+", token.strip()):
            boards.append((name.strip(), token.strip()))
    return boards


def sync_greenhouse(company: str, board_token: str) -> int:
    payload = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(board_token, safe='')}/jobs?content=true")
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    source = f"greenhouse:{board_token}"
    count = 0
    with connect() as db:
        db.execute("CREATE TEMP TABLE seen_greenhouse_jobs (source_id TEXT PRIMARY KEY)")
        for item in items[:500]:
            location = (item.get("location") or {}).get("name") or "Not specified"
            description = html_text(item.get("content") or "")
            departments = item.get("departments") or []
            category_skills = extract_skills(" ".join([item.get("title") or "", description]))
            source_id=str(item.get("id") or item.get("absolute_url"))
            db.execute("INSERT OR IGNORE INTO seen_greenhouse_jobs(source_id) VALUES(?)",(source_id,))
            posted = str(item.get("updated_at") or item.get("created_at") or "")
            if store_provider_job(db, source, source_id, item.get("title") or "Untitled",
                company, location, infer_country(location), ", ".join(d.get("name", "") for d in departments if d.get("name")), "",
                description, category_skills, item.get("absolute_url") or "", posted, "Greenhouse public job board",
                "Remote" if "remote" in location.lower() else "Unspecified", infer_experience(item.get("title") or "",description),False,expiration_from(posted,str(item.get("expires_at") or ""))):
                count += 1
        if items and len(items)<=500:
            db.execute("UPDATE jobs SET active=0 WHERE source=? AND source_id NOT IN (SELECT source_id FROM seen_greenhouse_jobs)",(source,))
        db.execute("INSERT INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES(?,?,?, '') ON CONFLICT(source) DO UPDATE SET synced_at=excluded.synced_at,jobs_seen=excluded.jobs_seen,last_error=''", (source,utcnow().isoformat(),count))
    return count


def fix_mojibake(value: str) -> str:
    """Undo UTF-8 text that a provider decoded as Latin-1 (e.g. 'â\\x80\\x93' -> '–')."""
    if not value or not re.search(r"[Â-ô][\u0080-¿‘-›€]", value):
        return value
    for codec in ("latin-1", "cp1252"):
        try:
            return value.encode(codec).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return value


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str) and value.strip():
        return [x.strip() for x in value.split(",") if x.strip()]
    return []


def _salary_range(low: Any, high: Any, currency: str = "USD", period: str = "year") -> str:
    def number(value: Any) -> int:
        try:
            return int(float(value or 0))
        except (TypeError, ValueError):
            return 0
    low_n, high_n = number(low), number(high)
    if low_n <= 0 and high_n <= 0:
        return ""
    symbol = "$" if currency.upper() in {"", "USD"} else "€" if currency.upper() == "EUR" else "£" if currency.upper() == "GBP" else currency.upper() + " "
    amounts = f"{symbol}{low_n:,}" + (f"–{symbol}{high_n:,}" if high_n > low_n else "")
    return f"{amounts} a {period.lower().replace('yearly','year').replace('monthly','month').replace('hourly','hour')}"


def parse_remoteok(payload: Any) -> list[dict[str, Any]]:
    """Remote OK returns a list whose first element is its legal notice."""
    jobs = []
    for item in payload if isinstance(payload, list) else []:
        if not isinstance(item, dict) or not item.get("id") or not (item.get("position") or item.get("title")):
            continue
        title = fix_mojibake(str(item.get("position") or item.get("title")))
        description = html_text(fix_mojibake(str(item.get("description") or "")))
        location = fix_mojibake(str(item.get("location") or "")).strip() or "Remote"
        tags = _as_list(item.get("tags"))
        jobs.append({
            "source_id": str(item["id"]), "title": title, "company": fix_mojibake(str(item.get("company") or "Unknown")),
            "location": location, "country": infer_country(location, remote_worldwide=location.lower() in {"remote", "worldwide", "anywhere"}),
            "employment_type": "", "salary": _salary_range(item.get("salary_min"), item.get("salary_max")),
            "description": description, "skills": extract_skills(" ".join([title, description, " ".join(tags)])),
            # Remote OK's terms ask for a followed link back to its own listing page.
            "apply_url": str(item.get("url") or item.get("apply_url") or ""),
            "posted_at": normalize_provider_date(item.get("date") or item.get("epoch")),
            "work_mode": "Remote", "experience_level": infer_experience(title, description), "expires_at": "",
        })
    return jobs


JOBICY_LEVELS = {"entry-level": "Entry", "junior": "Entry", "midweight": "Mid-level", "senior": "Senior", "director": "Senior", "executive": "Senior"}


def parse_jobicy(payload: Any) -> list[dict[str, Any]]:
    jobs = []
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    for item in items:
        if not isinstance(item, dict) or not item.get("id") or not item.get("jobTitle"):
            continue
        title = html.unescape(str(item["jobTitle"]))
        description = html_text(str(item.get("jobDescription") or item.get("jobExcerpt") or ""))
        geo = re.sub(r"\s*,\s*", ", ", str(item.get("jobGeo") or "")).strip()
        location = "Remote (worldwide)" if geo.lower() in {"", "anywhere", "worldwide"} else f"Remote ({geo})"
        level_text = str(item.get("jobLevel") or "").lower()
        level = next((label for key, label in JOBICY_LEVELS.items() if key in level_text), "") or infer_experience(title, description)
        posted = normalize_provider_date(item.get("pubDate"))
        jobs.append({
            "source_id": str(item["id"]), "title": title, "company": html.unescape(str(item.get("companyName") or "Unknown")),
            "location": location, "country": infer_country(geo, remote_worldwide=location == "Remote (worldwide)"),
            "employment_type": ", ".join(_as_list(item.get("jobType"))),
            "salary": _salary_range(item.get("salaryMin"), item.get("salaryMax"), str(item.get("salaryCurrency") or "USD"), str(item.get("salaryPeriod") or "year")),
            "description": description,
            "skills": extract_skills(" ".join([title, description, " ".join(_as_list(item.get("jobIndustry")))])),
            "apply_url": str(item.get("url") or ""), "posted_at": posted, "work_mode": "Remote",
            "experience_level": level, "expires_at": expiration_from(posted, str(item.get("expiryDate") or "")),
        })
    return jobs


def store_feed(source: str, credit: str, jobs: list[dict[str, Any]], complete: bool = True) -> int:
    """Upsert a provider's current listings and retire the ones it no longer returns."""
    count = 0
    with connect() as db:
        seen = [job["source_id"] for job in jobs]
        for job in jobs:
            if store_provider_job(db, source, job["source_id"], job["title"][:300], job["company"][:200], job["location"][:200],
                                  job["country"], job["employment_type"][:120], job["salary"][:120], job["description"][:20000],
                                  job["skills"][:40], job["apply_url"], job["posted_at"], credit, job["work_mode"],
                                  job["experience_level"], False, job["expires_at"] or expiration_from(job["posted_at"])):
                count += 1
        if complete and seen:
            marks = ",".join("?" * len(seen))
            db.execute(f"UPDATE jobs SET active=0 WHERE source=? AND active=1 AND source_id NOT IN ({marks})", (source, *seen))
        db.execute("INSERT INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES(?,?,?, '') ON CONFLICT(source) DO UPDATE SET synced_at=excluded.synced_at,jobs_seen=excluded.jobs_seen,last_error=''", (source, utcnow().isoformat(), len(jobs)))
    return count


def sync_remoteok() -> int:
    return store_feed("remoteok", "Remote OK (remoteok.com)", parse_remoteok(fetch_json("https://remoteok.com/api")))


def sync_jobicy() -> int:
    return store_feed("jobicy", "Jobicy (jobicy.com)", parse_jobicy(fetch_json("https://jobicy.com/api/jobs?count=100")))


def live_providers() -> list[dict[str, Any]]:
    """Every public job board Pathway refreshes, in the order they are fetched."""
    providers = [
        {"id": "arbeitnow", "name": "Arbeitnow", "coverage": "Europe-focused, includes remote positions", "run": sync_arbeitnow},
        {"id": "arbeitnow_uk", "name": "Arbeitnow UK", "coverage": "United Kingdom",
         "run": lambda: sync_arbeitnow("https://www.arbeitnow.co.uk/api/job-board-api", "arbeitnow_uk")},
        {"id": "remoteok", "name": "Remote OK", "coverage": "Remote roles worldwide, mostly tech", "run": sync_remoteok},
        {"id": "jobicy", "name": "Jobicy", "coverage": "Remote roles worldwide, all fields", "run": sync_jobicy},
    ]
    providers.extend({"id": f"greenhouse:{token}", "name": f"{company} (Greenhouse)", "coverage": "Public vacancies on this configured employer board",
                      "run": lambda company=company, token=token: sync_greenhouse(company, token)} for company, token in greenhouse_boards())
    return providers


_live_sync_lock = Lock()
_live_stop = Event()
_live_state: dict[str, Any] = {"running": False, "last_run_at": "", "last_new_jobs": 0, "failed_at": {}}
LIVE_RETRY_AFTER_ERROR_SECONDS = 10 * 60


def run_live_sync(min_age_seconds: int) -> list[dict[str, Any]]:
    """Fetch every board not refreshed in the last min_age_seconds. Only one run at a time."""
    if not _live_sync_lock.acquire(blocking=False):
        return [{"source": "all", "status": "busy", "jobs": 0}]
    results: list[dict[str, Any]] = []
    started = utcnow()
    _live_state["running"] = True
    try:
        with connect() as db:
            synced = {r["source"]: r["synced_at"] for r in db.execute("SELECT source,synced_at FROM source_sync").fetchall()}
        for provider in live_providers():
            name = provider["id"]
            last = synced.get(name)
            if last and (started - datetime.fromisoformat(last)).total_seconds() < min_age_seconds:
                results.append({"source": name, "status": "cached", "jobs": 0, "synced_at": last}); continue
            failed = _live_state["failed_at"].get(name)
            if failed and (started - failed).total_seconds() < min(min_age_seconds, LIVE_RETRY_AFTER_ERROR_SECONDS):
                results.append({"source": name, "status": "error", "message": "Waiting before retrying this board", "jobs": 0}); continue
            try:
                count = provider["run"]()
                _live_state["failed_at"].pop(name, None)
                results.append({"source": name, "status": "ok", "jobs": count})
            except Exception as exc:  # a broken provider must not stop the others or kill the scheduler
                _live_state["failed_at"][name] = utcnow()
                with connect() as db:
                    db.execute("INSERT INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES(?,?,0,?) ON CONFLICT(source) DO UPDATE SET last_error=excluded.last_error",
                               (name, "1970-01-01T00:00:00+00:00", str(exc)[:400]))
                results.append({"source": name, "status": "error", "message": str(exc)[:200], "jobs": 0})
        if any(r["status"] == "ok" for r in results):
            with connect() as db:
                _live_state["last_new_jobs"] = db.execute("SELECT COUNT(*) FROM jobs WHERE created_at>=?", (started.isoformat(),)).fetchone()[0]
            _live_state["last_run_at"] = utcnow().isoformat()
    finally:
        _live_state["running"] = False
        _live_sync_lock.release()
    return results


def next_live_sync_at() -> str:
    if not LIVE_JOBS_AUTO_SYNC:
        return ""
    with connect() as db:
        synced = {r["source"]: r["synced_at"] for r in db.execute("SELECT source,synced_at FROM source_sync").fetchall()}
    due = []
    for provider in live_providers():
        last = synced.get(provider["id"])
        due.append(datetime.fromisoformat(last) + timedelta(seconds=JOB_SYNC_SECONDS) if last else utcnow())
    return max(min(due), utcnow()).isoformat() if due else ""


def _live_sync_loop() -> None:
    if _live_stop.wait(3):  # let the API finish starting first
        return
    while True:
        try:
            run_live_sync(JOB_SYNC_SECONDS)
        except Exception as exc:  # keep the scheduler alive whatever happens
            print(f"[live jobs] sync failed: {exc}")
        try:
            skill_demand_counts("")  # keep the all-jobs count warm; it takes a few seconds to build
        except Exception as exc:
            print(f"[live jobs] skill demand failed: {exc}")
        if _live_stop.wait(60):
            return


initialize_db()
app = FastAPI(title="Pathway Resume & Job Matching API", version="1.0.0", description="Secure accounts, job aggregation, resume screening, and recruiter application workflows.")
origins = [x.strip().rstrip("/") for x in os.getenv("FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["GET","POST","PUT","PATCH","DELETE"], allow_headers=["Authorization","Content-Type"])


@app.on_event("startup")
def initialize_nlp_models() -> None:
    load_nlp_models()
    llm.load_language_tool()


@app.on_event("startup")
def start_live_job_sync() -> None:
    if LIVE_JOBS_AUTO_SYNC:
        _live_stop.clear()
        Thread(target=_live_sync_loop, name="pathway-live-jobs", daemon=True).start()


@app.on_event("shutdown")
def close_local_language_tool() -> None:
    _live_stop.set()
    llm.close_language_tool()


@app.get("/api/health")
def health():
    return {"status": "ok", "nlp": {
        "spacy_ready": _spacy_ready,
        "sentence_transformer_ready": _sentence_transformer_ready,
        "tfidf_fallback_ready": True,
        "language_tool_ready": llm.language_tool_ready(),
    }}


@app.get("/api/llm/health")
def llm_health():
    return llm.health()


@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterInput, response: Response):
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Enter a valid email address")
    if payload.role not in {"candidate", "recruiter"}:
        raise HTTPException(422, "Choose candidate or recruiter")
    user_id = str(uuid.uuid4())
    try:
        with connect() as db:
            db.execute("INSERT INTO users(id,email,full_name,role,password_hash,approved,created_at) VALUES(?,?,?,?,?,?,?)",
                       (user_id,email,payload.full_name.strip(),payload.role,hash_password(payload.password),
                        0 if payload.role=="recruiter" else 1,utcnow().isoformat()))
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists") from exc
    user = public_user(row)
    token=make_token(user_id,payload.role)
    response.set_cookie("pathway_session",token,max_age=TOKEN_MINUTES*60,httponly=True,secure=COOKIE_SECURE,samesite=COOKIE_SAMESITE,path="/")
    return {"access_token": token, "token_type":"bearer", "expires_in":TOKEN_MINUTES*60, "user":user}


def login_rate_key(kind: str, value: str) -> str:
    return hmac.new(JWT_SECRET.encode(), f"{kind}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()
@app.post("/api/auth/login")
def login(payload: LoginInput, response: Response, request: Request):
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    ip_key = login_rate_key("ip", client_ip)
    account_key = login_rate_key("account", email)
    since = (utcnow() - timedelta(minutes=LOGIN_RATE_WINDOW_MINUTES)).isoformat()
    stale_before = (utcnow() - timedelta(hours=24)).isoformat()
    blocked = False
    row = None
    valid = False
    google_only = False
    with connect() as db:
        db.execute("DELETE FROM login_attempts WHERE attempted_at<?", (stale_before,))
        ip_failures = db.execute("SELECT COUNT(*) FROM login_attempts WHERE ip_key=? AND attempted_at>=?", (ip_key,since)).fetchone()[0]
        account_failures = db.execute("SELECT COUNT(*) FROM login_attempts WHERE account_key=? AND attempted_at>=?", (account_key,since)).fetchone()[0]
        blocked = ip_failures >= LOGIN_MAX_FAILURES_PER_IP or account_failures >= LOGIN_MAX_FAILURES_PER_ACCOUNT
        if not blocked:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            google_only = bool(row and row["active"] and not (row["password_hash"] or ""))
            valid = bool(row and row["active"] and not google_only and verify_password(payload.password,row["password_hash"]))
            if valid:
                db.execute("DELETE FROM login_attempts WHERE account_key=?", (account_key,))
            else:
                db.execute("INSERT INTO login_attempts(id,ip_key,account_key,attempted_at) VALUES(?,?,?,?)",
                    (str(uuid.uuid4()),ip_key,account_key,utcnow().isoformat()))
    if blocked:
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.", headers={"Retry-After": str(LOGIN_RATE_WINDOW_MINUTES * 60)})
    if google_only:
        raise HTTPException(401, "This account signs in with Google. Use Continue with Google, or Forgot password to set a password.")
    if not valid:
        raise HTTPException(401, "Email or password is incorrect")
    token=make_token(row["id"],row["role"])
    set_session_cookie(response, token)
    return {"access_token":token,"token_type":"bearer","expires_in":TOKEN_MINUTES*60,"user":public_user(row)}


def deliver_password_reset(email: str, token: str) -> None:
    message=EmailMessage()
    message["Subject"]="Reset your Pathway password"
    message["From"]=SMTP_FROM
    message["To"]=email
    link=f"{PUBLIC_APP_URL}/?resetToken={urllib.parse.quote(token)}"
    message.set_content(f"Use this link to reset your Pathway password. It expires in 30 minutes and works once:\n\n{link}\n\nIf you did not request this, ignore this email.")
    with smtplib.SMTP(SMTP_HOST,SMTP_PORT,timeout=15) as smtp:
        if SMTP_STARTTLS:
            smtp.starttls()
        if SMTP_USERNAME:
            smtp.login(SMTP_USERNAME,SMTP_PASSWORD)
        smtp.send_message(message)


@app.post("/api/auth/password-reset/request")
def request_password_reset(payload: PasswordResetRequest):
    generic={"message":"If an account exists for that email and password recovery is configured, a reset link will arrive shortly."}
    email=payload.email.strip().lower()
    with connect() as db:
        user=db.execute("SELECT id,email FROM users WHERE email=? COLLATE NOCASE",(email,)).fetchone()
        if not user or not SMTP_HOST or not SMTP_FROM:
            return generic
        since=(utcnow()-timedelta(minutes=15)).isoformat()
        recent=db.execute("SELECT COUNT(*) FROM password_reset_tokens WHERE user_id=? AND created_at>=?",(user["id"],since)).fetchone()[0]
        if recent>=3:
            return generic
        token=secrets.token_urlsafe(32)
        token_hash=hashlib.sha256(token.encode()).hexdigest()
        db.execute("INSERT INTO password_reset_tokens(id,user_id,token_hash,expires_at,created_at) VALUES(?,?,?,?,?)",
            (str(uuid.uuid4()),user["id"],token_hash,(utcnow()+timedelta(minutes=30)).isoformat(),utcnow().isoformat()))
    try:
        deliver_password_reset(user["email"],token)
    except (OSError,smtplib.SMTPException) as exc:
        with connect() as db:
            db.execute("UPDATE password_reset_tokens SET used_at=? WHERE token_hash=?",(utcnow().isoformat(),token_hash))
        print(f"Password recovery email delivery failed: {type(exc).__name__}")
    return generic


@app.post("/api/auth/password-reset/complete")
def complete_password_reset(payload: PasswordResetComplete):
    token_hash=hashlib.sha256(payload.token.encode()).hexdigest()
    now=utcnow().isoformat()
    with connect() as db:
        row=db.execute("SELECT id,user_id FROM password_reset_tokens WHERE token_hash=? AND used_at IS NULL AND expires_at>?",(token_hash,now)).fetchone()
        if not row:
            raise HTTPException(400,"This reset link is invalid, expired, or already used. Request a new one.")
        db.execute("UPDATE users SET password_hash=?,token_version=token_version+1 WHERE id=?",(hash_password(payload.password),row["user_id"]))
        db.execute("UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",(now,row["user_id"]))
    return {"message":"Password updated. Sign in with your new password."}


OAUTH_STATE_COOKIE = "pathway_oauth_state"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie("pathway_session", token, max_age=TOKEN_MINUTES * 60, httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, path="/")


def google_oauth_config() -> dict[str, str]:
    app_url = (os.getenv("PUBLIC_APP_URL", "") or PUBLIC_APP_URL).rstrip("/")
    client_id = (os.getenv("GOOGLE_CLIENT_ID", "") or GOOGLE_CLIENT_ID).strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET", "") or GOOGLE_CLIENT_SECRET).strip()
    redirect_uri = (os.getenv("GOOGLE_REDIRECT_URI", "") or GOOGLE_REDIRECT_URI).strip() or f"{app_url}/api/auth/google/callback"
    return {
        "app_url": app_url,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
    }


def sign_oauth_state(payload: dict[str, Any]) -> str:
    encoded = b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = b64url(hmac.new(JWT_SECRET.encode(), encoded.encode(), hashlib.sha256).digest())
    return f"{encoded}.{sig}"


def verify_oauth_state(token: str) -> dict[str, Any]:
    encoded, signature = token.split(".", 1)
    expected = b64url(hmac.new(JWT_SECRET.encode(), encoded.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        raise ValueError("Invalid OAuth state signature")
    claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    if int(claims.get("exp", 0)) < int(utcnow().timestamp()):
        raise ValueError("OAuth sign-in timed out")
    return claims


def exchange_google_code(code: str, code_verifier: str, client_id: str, client_secret: str, redirect_uri: str) -> dict[str, Any]:
    body = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
    ).encode("utf-8")
    token_req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(token_req, timeout=12) as resp:
        tokens = json.loads(resp.read().decode("utf-8"))
    access_token = str(tokens.get("access_token") or "").strip()
    if not access_token:
        raise ValueError("Google did not return an access token")
    info_req = urllib.request.Request(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    with urllib.request.urlopen(info_req, timeout=12) as resp:
        userinfo = json.loads(resp.read().decode("utf-8"))
    return userinfo


def verify_google_id_token(id_token: str, client_id: str) -> dict[str, Any]:
    url = f"https://oauth2.googleapis.com/tokeninfo?id_token={urllib.parse.quote(id_token)}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=12) as resp:
        info = json.loads(resp.read().decode("utf-8"))
    if str(info.get("aud") or "").strip() != client_id:
        raise ValueError("Google token audience mismatch")
    if str(info.get("iss") or "").strip() not in {"accounts.google.com", "https://accounts.google.com"}:
        raise ValueError("Google token issuer mismatch")
    return info


def upsert_google_user(sub: str, email: str, full_name: str, role: str) -> sqlite3.Row:
    clean_sub = str(sub or "").strip()
    clean_email = str(email or "").strip().lower()
    if not clean_sub or not clean_email:
        raise HTTPException(400, "Google account details are incomplete")
    safe_role = role if role in {"candidate", "recruiter"} else "candidate"
    display_name = (full_name or "").strip() or clean_email.split("@")[0]
    with connect() as db:
        by_sub = db.execute("SELECT * FROM users WHERE google_sub=?", (clean_sub,)).fetchone()
        if by_sub:
            if not by_sub["active"]:
                raise HTTPException(403, "This account has been deactivated")
            return by_sub
        by_email = db.execute("SELECT * FROM users WHERE email=? COLLATE NOCASE", (clean_email,)).fetchone()
        if by_email:
            if not by_email["active"]:
                raise HTTPException(403, "This account has been deactivated")
            existing_sub = str(by_email["google_sub"] or "").strip()
            if existing_sub and existing_sub != clean_sub:
                raise HTTPException(409, "This email is already linked to a different Google account")
            provider = "google+password" if (by_email["password_hash"] or "") else "google"
            next_name = (by_email["full_name"] or "").strip() or display_name
            db.execute(
                "UPDATE users SET google_sub=?, auth_provider=?, full_name=? WHERE id=?",
                (clean_sub, provider, next_name, by_email["id"]),
            )
            return db.execute("SELECT * FROM users WHERE id=?", (by_email["id"],)).fetchone()
        user_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO users(id,email,full_name,role,password_hash,auth_provider,google_sub,approved,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (user_id, clean_email, display_name, safe_role, "", "google", clean_sub,
             0 if safe_role == "recruiter" else 1, utcnow().isoformat()),
        )
        return db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


@app.get("/api/auth/providers")
def auth_providers():
    cfg = google_oauth_config()
    enabled = bool(cfg["client_id"] and cfg["client_secret"])
    return {
        "password": True,
        "google": {
            "enabled": enabled,
            "client_id": cfg["client_id"] or None,
            "redirect_uri": cfg["redirect_uri"],
            "setup_hint": "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env to enable Google Sign-In.",
        },
    }


@app.get("/api/auth/google/start")
def google_auth_start(role: str = Query(default="candidate")):
    if role not in {"candidate", "recruiter"}:
        raise HTTPException(422, "Choose candidate or recruiter")
    cfg = google_oauth_config()
    if not (cfg["client_id"] and cfg["client_secret"]):
        raise HTTPException(503, "Google Sign-In is not configured on this server yet. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env.")
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = b64url(hashlib.sha256(verifier.encode("utf-8")).digest())
    signed_state = sign_oauth_state(
        {
            "state": state,
            "verifier": verifier,
            "role": role,
            "exp": int((utcnow() + timedelta(minutes=10)).timestamp()),
        }
    )
    params = urllib.parse.urlencode(
        {
            "client_id": cfg["client_id"],
            "redirect_uri": cfg["redirect_uri"],
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    response = RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=302)
    response.set_cookie(OAUTH_STATE_COOKIE, signed_state, max_age=600, httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, path="/")
    return response


@app.get("/api/auth/google/callback")
def google_auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    cfg = google_oauth_config()
    app_url = cfg["app_url"]

    def fail_redirect(message: str) -> RedirectResponse:
        resp = RedirectResponse(f"{app_url}/?authError={urllib.parse.quote(message)}", status_code=302)
        resp.delete_cookie(OAUTH_STATE_COOKIE, path="/", httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)
        return resp

    if error:
        return fail_redirect("Google sign-in was cancelled or denied.")
    if not code or not state:
        return fail_redirect("Google sign-in returned an incomplete response.")
    cookie_token = request.cookies.get(OAUTH_STATE_COOKIE, "")
    if not cookie_token:
        return fail_redirect("Your sign-in session expired. Please try Continue with Google again.")
    try:
        claims = verify_oauth_state(cookie_token)
    except Exception:
        return fail_redirect("Could not verify Google sign-in state. Please try again.")
    if not hmac.compare_digest(str(claims.get("state") or ""), state):
        return fail_redirect("Google sign-in state did not match. Please try again.")
    if not (cfg["client_id"] and cfg["client_secret"]):
        return fail_redirect("Google Sign-In is not configured on this server.")
    try:
        userinfo = exchange_google_code(code, str(claims.get("verifier") or ""), cfg["client_id"], cfg["client_secret"], cfg["redirect_uri"])
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError):
        return fail_redirect("Could not verify your Google account. Please try again.")
    if userinfo.get("email_verified") not in {True, "true", "True"}:
        return fail_redirect("Please verify your email address with Google before signing in.")
    try:
        user_row = upsert_google_user(
            str(userinfo.get("sub") or ""),
            str(userinfo.get("email") or ""),
            str(userinfo.get("name") or ""),
            str(claims.get("role") or "candidate"),
        )
    except HTTPException as exc:
        return fail_redirect(str(exc.detail))
    token = make_token(user_row["id"], user_row["role"])
    response = RedirectResponse(f"{app_url}/?oauth=google", status_code=302)
    set_session_cookie(response, token)
    response.delete_cookie(OAUTH_STATE_COOKIE, path="/", httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)
    return response


@app.post("/api/auth/google")
def google_token_login(payload: GoogleTokenLoginInput, response: Response):
    cfg = google_oauth_config()
    if not cfg["client_id"]:
        raise HTTPException(503, "Google Sign-In is not configured on this server yet.")
    try:
        info = verify_google_id_token(payload.id_token, cfg["client_id"])
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(401, "Could not verify Google ID token") from exc
    if info.get("email_verified") not in {True, "true", "True"}:
        raise HTTPException(403, "Verify your email with Google before signing in")
    user_row = upsert_google_user(
        str(info.get("sub") or ""),
        str(info.get("email") or ""),
        str(info.get("name") or ""),
        payload.role,
    )
    token = make_token(user_row["id"], user_row["role"])
    set_session_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "expires_in": TOKEN_MINUTES * 60, "user": public_user(user_row)}


@app.post("/api/auth/logout",status_code=204)
def logout(response: Response):
    response.delete_cookie("pathway_session",path="/",httponly=True,secure=COOKIE_SECURE,samesite=COOKIE_SAMESITE)
    response.delete_cookie(OAUTH_STATE_COOKIE,path="/",httponly=True,secure=COOKIE_SECURE,samesite=COOKIE_SAMESITE)


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {"user":user}


@app.patch("/api/profile")
def update_profile(payload: ProfileInput, user: dict = Depends(current_user)):
    email=payload.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email): raise HTTPException(422,"Enter a valid email address")
    if payload.age_as_of_date:
        try:
            date.fromisoformat(payload.age_as_of_date)
        except ValueError as exc:
            raise HTTPException(422, "Age reference date must use YYYY-MM-DD format") from exc
    exp_years = payload.experience_years if payload.experience_years is not None else parse_experience_years(payload.experience)
    with connect() as db:
        try:
            db.execute(
                "UPDATE users SET email=?,full_name=?,headline=?,location=?,skills_json=?,experience=?,experience_years=?,qualification=?,age=?,age_as_of_date=?,category=? WHERE id=?",
                (email,payload.full_name.strip(),payload.headline.strip(),payload.location.strip(),json.dumps(payload.skills),payload.experience.strip(),exp_years,payload.qualification.strip(),payload.age,payload.age_as_of_date,payload.category.strip(),user["id"])
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409,"That email address is already in use") from exc
        row = db.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
    return {"user":public_user(row)}


@app.get("/api/config/seniority")
def get_seniority_config():
    return {"seniority_ladder": SENIORITY_LADDER, "qualifications": list(QUALIFICATION_RANKS.keys()), "categories": ELIGIBILITY_CATEGORIES}


@app.get("/api/jobs/sources")
def list_sources():
    with connect() as db:
        syncs = {r["source"]: dict(r) for r in db.execute("SELECT * FROM source_sync").fetchall()}
    live_apis = []
    for provider in live_providers():
        row = syncs.get(provider["id"], {})
        synced = row.get("synced_at", "")
        live_apis.append({"id": provider["id"], "name": provider["name"], "coverage": provider["coverage"],
                          "status": synced if synced and not synced.startswith("1970") else "not synced",
                          "jobs_seen": row.get("jobs_seen", 0), "last_error": row.get("last_error", ""), "attribution_required": True,
                          "notice": "Public API; each listing links back to the board it came from."})
    return {"live_apis": live_apis, "auto_sync": LIVE_JOBS_AUTO_SYNC, "refresh_minutes": LIVE_JOBS_REFRESH_MINUTES,
            "india_official_portals": GOVERNMENT_SOURCES,
            "india_feed_notice": "Official portals are linked directly because no open, documented, consolidated vacancy API was verified. Listings and deadlines must be checked at the issuing authority."}


@app.get("/api/jobs/live")
def live_status(since: str = Query(default="", max_length=40)):
    """Cheap status call the job feed polls to know when new listings have arrived."""
    now = utcnow().isoformat()
    since_value = normalize_provider_date(since) if since.strip() else ""
    provider_ids = [p["id"] for p in live_providers()]
    with connect() as db:
        syncs = {r["source"]: dict(r) for r in db.execute("SELECT * FROM source_sync").fetchall()}
        counts = {r["source"]: r["n"] for r in db.execute(
            "SELECT source, COUNT(*) AS n FROM jobs WHERE active=1 AND (expires_at IS NULL OR expires_at > ?) GROUP BY source", (now,)).fetchall()}
        total = sum(counts.values())
        new_since = db.execute("SELECT COUNT(*) FROM jobs WHERE active=1 AND (expires_at IS NULL OR expires_at > ?) AND created_at > ?",
                               (now, since_value)).fetchone()[0] if since_value else 0
    synced_times = [syncs[p]["synced_at"] for p in provider_ids if p in syncs and not syncs[p]["synced_at"].startswith("1970")]
    return {
        "auto_sync": LIVE_JOBS_AUTO_SYNC, "refresh_minutes": LIVE_JOBS_REFRESH_MINUTES, "running": _live_state["running"],
        "last_synced_at": max(synced_times) if synced_times else "", "next_sync_at": next_live_sync_at(),
        "total_active": total, "new_since": new_since, "server_time": now,
        "sources": [{"id": p["id"], "name": p["name"], "active_jobs": counts.get(p["id"], 0),
                     "synced_at": "" if syncs.get(p["id"], {}).get("synced_at", "").startswith("1970") else syncs.get(p["id"], {}).get("synced_at", ""),
                     "last_error": syncs.get(p["id"], {}).get("last_error", "")} for p in live_providers()],
    }


@app.post("/api/jobs/sync")
def sync_jobs(user: dict = Depends(current_user)):
    return {"providers": run_live_sync(MANUAL_SYNC_MIN_SECONDS)}


@app.get("/api/jobs")
def get_jobs(q: str = Query(default="",max_length=160), country: str = Query(default="",max_length=100), source: str = Query(default="",max_length=50),
             employment_type: str = Query(default="",max_length=60), experience_level: str = Query(default="",max_length=40),
             work_mode: str = Query(default="",max_length=40), government_india: bool = False,
             sector: str = Query(default="",max_length=20),
             salary_listed: bool = False, limit: int = Query(default=50,ge=1,le=100), offset: int = Query(default=0,ge=0)):
    clauses=["active=1", "(expires_at IS NULL OR expires_at > ?)"]; args: list[Any]=[utcnow().isoformat()]
    if q.strip():
        term=f"%{q.strip()}%"; clauses.append("(title LIKE ? OR company LIKE ? OR location LIKE ? OR description LIKE ? OR skills_json LIKE ?)"); args.extend([term]*5)
    if country.strip(): clauses.append("(country LIKE ? OR location LIKE ?)"); args.extend([f"%{country.strip()}%"]*2)
    if source.strip(): clauses.append("source=?"); args.append(source)
    if employment_type.strip(): clauses.append("employment_type LIKE ?"); args.append(f"%{employment_type.strip()}%")
    if experience_level.strip(): clauses.append("experience_level=?"); args.append(experience_level.strip())
    if work_mode.strip(): clauses.append("work_mode LIKE ?"); args.append(f"%{work_mode.strip()}%")
    if government_india: clauses.append("(is_government=1 AND (country='India' OR location LIKE '%India%'))")
    if sector.strip().lower() == "private": clauses.append("is_government=0")
    elif sector.strip().lower() == "government": clauses.append("is_government=1")
    if salary_listed: clauses.append("TRIM(salary) != ''")
    sql="SELECT * FROM jobs WHERE "+" AND ".join(clauses)+" ORDER BY (CASE WHEN source IN ('user','admin_gov') THEN 0 ELSE 1 END), posted_at DESC, created_at DESC LIMIT ? OFFSET ?"
    args.extend([limit,offset])
    with connect() as db:
        db.execute("UPDATE jobs SET active=0 WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=?",(utcnow().isoformat(),))
        rows=db.execute(sql,args).fetchall(); count=db.execute("SELECT COUNT(*) FROM jobs WHERE "+" AND ".join(clauses),args[:-2]).fetchone()[0]
        syncs={r["source"]:r["synced_at"] for r in db.execute("SELECT source,synced_at FROM source_sync").fetchall()}
    return {"items":[row_job(r) for r in rows],"total":count,"limit":limit,"offset":offset,"synced_at":syncs}


def validate_government_criteria(payload: JobInput) -> None:
    if payload.age_cutoff_date:
        try:
            date.fromisoformat(payload.age_cutoff_date)
        except ValueError as exc:
            raise HTTPException(422, "Age cut-off date must use YYYY-MM-DD format") from exc
    if payload.last_verified_date:
        try:
            date.fromisoformat(payload.last_verified_date)
        except ValueError as exc:
            raise HTTPException(422, "Verification date must use YYYY-MM-DD format") from exc
    if payload.verified and (not payload.is_government or not payload.apply_url.strip() or not payload.last_verified_date):
        raise HTTPException(422, "A verified government notice needs its official URL and the date it was checked")
    if payload.is_government:
        for category, years in payload.category_age_relaxations.items():
            if category not in ELIGIBILITY_CATEGORIES or years < 0 or years > 20:
                raise HTTPException(422, "Category age relaxations must use a listed category and be between 0 and 20 years")


def job_expiry(payload: JobInput, posted: str) -> str:
    return expiration_from(posted, payload.expires_at)


@app.post("/api/jobs", status_code=201)
def create_job(payload: JobInput, user: dict = Depends(require_roles("recruiter","admin"))):
    validate_government_criteria(payload)
    if payload.is_government and payload.min_age is not None and payload.max_age is not None and payload.min_age > payload.max_age:
        raise HTTPException(422, "Minimum age cannot exceed maximum age")
    is_admin_gov = bool(payload.is_government and user["role"] == "admin")
    source = "admin_gov" if is_admin_gov else "user"
    job_id = f"{'gov' if is_admin_gov else 'user'}:{uuid.uuid4()}"
    credit = "Admin government notification" if is_admin_gov else "Pathway recruiter listing"
    posted = utcnow().isoformat()
    country = payload.country or ("India" if payload.is_government else "")
    with connect() as db:
        db.execute(
            """INSERT INTO jobs(
                id,source,source_id,title,company,location,country,employment_type,salary,description,
                skills_json,apply_url,posted_at,source_credit,owner_id,created_at,expires_at,
                experience_level,work_mode,is_government,required_qualification,min_age,max_age,
                eligible_categories_json,min_experience_years,max_experience_years,age_cutoff_date,category_age_relaxations_json,verified,last_verified_date
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, source, job_id, payload.title, payload.company, payload.location, country,
                payload.employment_type, payload.salary, payload.description, json.dumps(payload.skills),
                payload.apply_url, posted, credit, user["id"], posted, job_expiry(payload, posted),
                payload.experience_level, payload.work_mode, int(payload.is_government),
                payload.required_qualification.strip(), payload.min_age, payload.max_age,
                json.dumps([c.strip() for c in payload.eligible_categories if c.strip()]),
                payload.min_experience_years, payload.max_experience_years, payload.age_cutoff_date,
                json.dumps(payload.category_age_relaxations), int(payload.verified), payload.last_verified_date,
            ),
        )
        row=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    return row_job(row)


@app.patch("/api/jobs/{job_id}")
def edit_job(job_id: str, payload: JobInput, user: dict = Depends(require_roles("recruiter","admin"))):
    validate_government_criteria(payload)
    if payload.is_government and payload.min_age is not None and payload.max_age is not None and payload.min_age > payload.max_age:
        raise HTTPException(422, "Minimum age cannot exceed maximum age")
    with connect() as db:
        row=db.execute("SELECT * FROM jobs WHERE id=? AND active=1",(job_id,)).fetchone()
        if not row: raise HTTPException(404,"Open job not found")
        if user["role"]!="admin" and row["owner_id"]!=user["id"]: raise HTTPException(403,"You can only edit your own jobs")
        expires = job_expiry(payload,row["posted_at"] or utcnow().isoformat()) if payload.expires_at else row["expires_at"]
        country = payload.country or ("India" if payload.is_government else row["country"])
        db.execute(
            """UPDATE jobs SET title=?,company=?,location=?,country=?,employment_type=?,salary=?,description=?,
               skills_json=?,apply_url=?,expires_at=?,experience_level=?,work_mode=?,is_government=?,
               required_qualification=?,min_age=?,max_age=?,eligible_categories_json=?,
               min_experience_years=?,max_experience_years=?,age_cutoff_date=?,category_age_relaxations_json=?,verified=?,last_verified_date=? WHERE id=?""",
            (
                payload.title, payload.company, payload.location, country, payload.employment_type,
                payload.salary, payload.description, json.dumps(payload.skills), payload.apply_url, expires,
                payload.experience_level, payload.work_mode, int(payload.is_government),
                payload.required_qualification.strip(), payload.min_age, payload.max_age,
                json.dumps([c.strip() for c in payload.eligible_categories if c.strip()]),
                payload.min_experience_years, payload.max_experience_years, payload.age_cutoff_date,
                json.dumps(payload.category_age_relaxations), int(payload.verified), payload.last_verified_date, job_id,
            ),
        )
        updated=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    return row_job(updated)


@app.delete("/api/jobs/{job_id}", status_code=204)
def close_job(job_id: str, user: dict = Depends(require_roles("recruiter","admin"))):
    with connect() as db:
        row=db.execute("SELECT owner_id FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not row: raise HTTPException(404,"Job not found")
        if user["role"]!="admin" and row["owner_id"]!=user["id"]: raise HTTPException(403,"You can only close your own jobs")
        db.execute("UPDATE jobs SET active=0 WHERE id=?",(job_id,))


@app.post("/api/resumes", status_code=201)
async def upload_resume(file: UploadFile = File(...), user: dict = Depends(require_roles("candidate"))):
    data=await file.read(MAX_RESUME_BYTES+1)
    if len(data)>MAX_RESUME_BYTES: raise HTTPException(413,"Resume file must be 5 MB or smaller")
    filename=Path(file.filename or "resume").name
    text=extract_resume(filename,data)
    skills=extract_skills(text); entities=extract_entities(text); qualification=detect_qualification(text); entities["qualification"]=qualification
    experience_info=extract_experience(text); entities["experience"]=experience_info
    score_details=resume_score_components(text,skills); score,suggestions=resume_advice(text,skills,score_details)
    resume_id=str(uuid.uuid4()); ext=Path(filename).suffix.lower(); UPLOAD_DIR.mkdir(parents=True,exist_ok=True); stored=UPLOAD_DIR/f"{resume_id}{ext}"
    stored.write_bytes(data)
    try:
        with connect() as db:
            db.execute("INSERT INTO resumes(id,user_id,filename,stored_path,extracted_text,skills_json,entities_json,score,suggestions_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (resume_id,user["id"],filename,str(stored),text,json.dumps(skills),json.dumps(entities),score,json.dumps(suggestions),utcnow().isoformat()))
            if experience_info.get("years") is not None and user.get("experience_years") is None:
                db.execute("UPDATE users SET experience_years=?,experience=? WHERE id=?",(experience_info["years"],experience_info["label"],user["id"]))
            if qualification.get("label") and qualification["label"] != "Not detected" and not user.get("qualification"):
                db.execute("UPDATE users SET qualification=? WHERE id=?",(qualification["label"],user["id"]))
    except Exception:
        stored.unlink(missing_ok=True); raise
    return {
        "id": resume_id,
        "filename": filename,
        "skills": skills,
        "detected_skills": skills,
        "entities": entities,
        "qualification": qualification,
        "highest_qualification": qualification.get("label", "Not detected"),
        "experience": experience_info,
        "sections": score_details["sections"],
        "score": score,
        "strength_score": score,
        "score_breakdown": score_details["score_breakdown"],
        "score_components": score_details["score_components"],
        "score_formula": score_details["score_formula"],
        "prioritized_suggestions": score_details["prioritized_suggestions"],
        "suggestions": suggestions,
        "extracted_text": text,
        "extracted_characters": len(text),
        "created_at": utcnow().isoformat(),
    }


@app.get("/api/resumes/latest")
def latest_resume(user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        row=db.execute("SELECT * FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()
    if not row: raise HTTPException(404,"Upload a resume to get started")
    entities=json.loads(row["entities_json"])
    qualification=entities.get("qualification") or detect_qualification(row["extracted_text"])
    experience_info=entities.get("experience") or extract_experience(row["extracted_text"])
    skills=json.loads(row["skills_json"]); score_details=resume_score_components(row["extracted_text"],skills)
    return {
        "id": row["id"],
        "filename": row["filename"],
        "skills": skills,
        "detected_skills": skills,
        "entities": entities,
        "qualification": qualification,
        "highest_qualification": qualification.get("label", "Not detected"),
        "experience": experience_info,
        "sections": score_details["sections"],
        "score": score_details["score"],
        "strength_score": score_details["score"],
        "score_breakdown": score_details["score_breakdown"],
        "score_components": score_details["score_components"],
        "score_formula": score_details["score_formula"],
        "prioritized_suggestions": score_details["prioritized_suggestions"],
        "suggestions": json.loads(row["suggestions_json"]),
        "extracted_text": row["extracted_text"],
        "created_at": row["created_at"],
    }


@app.post("/api/resume/review")
def review_resume(payload: ResumeReviewInput, user: dict = Depends(require_roles("candidate"))):
    if llm.requires_external_consent() and not payload.external_ai_consent:
        raise HTTPException(428, "Confirm before sending resume text to NVIDIA hosted AI.")
    with connect() as db:
        resume=fetch_latest_resume(db,user["id"])
        target_row=None
        if payload.target_job_id:
            target_row=db.execute("SELECT * FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",
                (payload.target_job_id,utcnow().isoformat())).fetchone()
            if not target_row:
                raise HTTPException(404,"Selected target job is no longer available")

    resume_text=resume["extracted_text"]
    skills=json.loads(resume["skills_json"] or "[]")
    target_job=row_job(target_row) if target_row else {}
    # Keyword suggestions come only from the selected job's explicit skill list.
    target_keywords=target_job.get("skills", [])
    rules=llm.rule_based_review(resume_text,skills,target_keywords)
    grammar_issues=llm.grammar_check(resume_text)
    score_details=resume_score_components(resume_text,skills,target_keywords,grammar_issues)
    try:
        feedback=llm.resume_review(resume_text,skills=skills,
            target_title=target_job.get("title", ""),target_description=target_job.get("description", ""),
            target_keywords=target_keywords)
        review_source=llm.AI_PROVIDER
        message=f"AI feedback was generated by {llm.AI_PROVIDER}. The review score is calculated by Pathway's rules."
    except Exception as exc:
        print(f"Local resume review unavailable: {type(exc).__name__}")
        feedback={"mistakes":[],"strengths":[],"missing_keywords":[],"improved_summary":""}
        review_source="rules"
        message=f"AI service is unavailable or timed out ({type(exc).__name__}). Showing rule-based results only."

    mistakes=[{"original":item["original"],"fix":item["fix"],"reason":item["reason"],"source":item["source"]}
              for item in grammar_issues]
    for item in rules["mistakes"]:
        original=item.get("mistake","")
        if original and original in resume_text and llm._meaningfully_different(original,item.get("fix","")):
            mistakes.append({"original":original,"fix":item["fix"],"reason":item["reason"],"source":"Pathway local check"})
    mistakes.extend(feedback["mistakes"])
    seen_mistakes=set()
    unique_mistakes=[]
    for mistake in mistakes:
        key=(mistake["original"].casefold(),mistake["fix"].casefold())
        if key not in seen_mistakes:
            seen_mistakes.add(key)
            unique_mistakes.append(mistake)
    strengths=list(dict.fromkeys([*feedback["strengths"],*rules["strengths"]]))
    allowed={item.casefold():item for item in target_keywords}
    missing_keywords=list(dict.fromkeys(allowed[key.casefold()] for key in [*feedback["missing_keywords"],*rules["missing_keywords"]] if key.casefold() in allowed))
    keyword_message="Select a vacancy to see keywords from that job's listed skills." if not target_job else "Only listed skills from the selected vacancy are shown."
    return {"resume_id":resume["id"],"target_job_id":payload.target_job_id,"score":score_details["score"],
        "score_label":score_details["score_label"],"score_breakdown":score_details["score_breakdown"],"score_components":score_details["score_components"],"score_formula":score_details["score_formula"],"prioritized_suggestions":score_details["prioritized_suggestions"],"checks":score_details["checks"],"mistakes":unique_mistakes[:20],
        "strengths":strengths[:15],"missing_keywords":missing_keywords[:20],
        "improved_summary":feedback["improved_summary"],"review_source":review_source,
        "fallback":review_source!="ollama","message":message,"keyword_message":keyword_message}


@app.patch("/api/resumes/latest/parsed")
def update_parsed_resume(payload: ParsedResumeUpdate, user: dict = Depends(require_roles("candidate"))):
    normalize_list=lambda values: list(dict.fromkeys(value.strip()[:250] for value in values if value.strip()))
    skills=list(dict.fromkeys(canonical_skill(value) for value in payload.skills if value.strip()))
    entities={
        "organizations": normalize_list(payload.organizations),
        "education": normalize_list(payload.education),
        "dates": normalize_list(payload.dates),
    }
    qualification_text=payload.qualification.strip()[:200]
    qualification={"label":qualification_text or "Not detected","detected_text":qualification_text,"needs_confirmation":False,"user_confirmed":True}
    entities["qualification"]=qualification
    with connect() as db:
        row=db.execute("SELECT id,extracted_text,entities_json FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()
        if not row: raise HTTPException(404,"Upload a resume before editing parsed details")
        prev_entities = json.loads(row["entities_json"] or "{}")
        if payload.experience_years is not None:
            band = seniority_band_for_years(payload.experience_years)
            experience_info = {"years": payload.experience_years, "seniority_level": band["key"], "label": f"{band['key']} ({band['range']})", "detected_text": "User confirmed", "user_confirmed": True}
        else:
            experience_info = prev_entities.get("experience") or extract_experience(row["extracted_text"])
        entities["experience"] = experience_info
        score_details=resume_score_components(row["extracted_text"],skills)
        _,suggestions=resume_advice(row["extracted_text"],skills,score_details)
        db.execute("UPDATE resumes SET skills_json=?,entities_json=?,score=?,suggestions_json=? WHERE id=? AND user_id=?",
            (json.dumps(skills),json.dumps(entities),score_details["score"],json.dumps(suggestions),row["id"],user["id"]))
        if payload.experience_years is not None:
            db.execute("UPDATE users SET experience_years=?,experience=? WHERE id=?", (payload.experience_years, experience_info["label"], user["id"]))
        if qualification_text:
            db.execute("UPDATE users SET qualification=? WHERE id=?", (qualification_text, user["id"]))
    return {"skills":skills,"detected_skills":skills,"entities":entities,"qualification":qualification,"highest_qualification":qualification.get("label","Not detected"),"experience":experience_info,"score":score_details["score"],"strength_score":score_details["score"],"score_breakdown":score_details["score_breakdown"],"score_components":score_details["score_components"],"prioritized_suggestions":score_details["prioritized_suggestions"],"suggestions":suggestions}


def _template_from_db_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "role": job.get("title", ""),
        "organisation": job.get("company", ""),
        "sector": "govt" if job.get("is_government") else "private",
        "source_name": job.get("source_credit") or job.get("source") or "Pathway",
        "source_url": job.get("apply_url") or "",
        "location": job.get("location") or job.get("country") or "Unspecified",
        "required_skills": list(job.get("skills") or []),
        "preferred_skills": [],
        "minimum_qualification": job.get("required_qualification") or "",
        "qualification_notes": "",
        "experience_required": job.get("experience_level") or "",
        "min_age": job.get("min_age"),
        "max_age": job.get("max_age"),
        "age_cutoff_date": job.get("age_cutoff_date") or "",
        "category_age_relaxations": job.get("category_age_relaxations") or {},
        "listing_kind": job.get("listing_kind") or ("official_notice" if job.get("verified") else ("recurring_exam_reference" if str(job.get("id", "")).startswith("gov:gov-") else "unverified_notification" if job.get("is_government") else "job")),
        "eligible_categories": list(job.get("eligible_categories") or []),
        "age_limit_note": "See official notification" if job.get("is_government") and job.get("min_age") is None and job.get("max_age") is None else "",
        "salary_note": job.get("salary") or "Varies by employer",
        "how_to_apply": "Apply via source link or Pathway application.",
        "last_verified_date": job.get("last_verified_date") or "",
        "verified": bool(job.get("verified")),
        "experience_level": job.get("experience_level") or "",
        "min_experience_years": job.get("min_experience_years"),
        "max_experience_years": job.get("max_experience_years"),
        "description": job.get("description") or "",
        "source": job.get("source") or "user",
        "verified": bool(job.get("verified")),
    }


def compute_template_skill_fit(
    resume_text: str,
    resume_skills: list[str],
    item: dict[str, Any],
    precomputed_semantic: float | None = None,
    use_precomputed: bool = False,
) -> dict[str, Any]:
    req_skills = list(item.get("required_skills") or [])
    pref_skills = list(item.get("preferred_skills") or [])
    all_skills = list(dict.fromkeys([*req_skills, *pref_skills]))
    norm_resume, _implied_by = expand_skills(resume_skills)

    matched_req = [canonical_skill(s) for s in req_skills if canonical_skill(s).casefold() in norm_resume]
    matched_pref = [canonical_skill(s) for s in pref_skills if canonical_skill(s).casefold() in norm_resume]
    matched = list(dict.fromkeys([*matched_req, *matched_pref]))
    missing = [canonical_skill(s) for s in all_skills if canonical_skill(s).casefold() not in norm_resume]

    req_ratio = len(matched_req) / max(len(req_skills), 1)
    pref_ratio = (len(matched_pref) / len(pref_skills)) if pref_skills else req_ratio
    weighted_overlap = (0.8 * req_ratio + 0.2 * pref_ratio) if all_skills else 0.0

    job_proxy = {
        "title": item.get("role", ""),
        "description": " ".join([
            item.get("role", ""),
            item.get("organisation", ""),
            item.get("qualification_notes", ""),
            item.get("description", ""),
        ]),
        "skills": all_skills,
    }
    base_match = compute_match(
        resume_text,
        resume_skills,
        job_proxy,
        precomputed_semantic=precomputed_semantic,
        use_precomputed=use_precomputed,
    )
    sem = base_match.get("semantic_similarity")
    if all_skills and sem is not None:
        skill_fit_percent = round(max(0, min(100, 0.65 * (weighted_overlap * 100) + 0.35 * sem)))
    elif all_skills:
        skill_fit_percent = round(max(0, min(100, weighted_overlap * 100)))
    else:
        skill_fit_percent = int(base_match.get("score", 0))

    missing_skill_hints = [{"skill": skill, "hint": skill_learn_hint(skill)} for skill in missing]
    return {
        "skill_fit_percent": skill_fit_percent,
        "matched_skills": matched,
        "missing_skills": missing,
        "missing_skill_hints": missing_skill_hints,
        "method": base_match["method"],
        "explanation": base_match["explanation"],
    }


@app.get("/api/resumes/latest/matched-jobs")
def matched_job_lists(limit: int = Query(default=100, ge=5, le=200), user: dict = Depends(require_roles("candidate"))):
    now = utcnow().isoformat()
    with connect() as db:
        resume = fetch_latest_resume(db, user["id"])
        user_row = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        db_private_rows = db.execute(
            """SELECT * FROM jobs WHERE active=1 AND is_government=0 AND source='user' AND (expires_at IS NULL OR expires_at>?)
               ORDER BY posted_at DESC, created_at DESC LIMIT 20""",
            (now,),
        ).fetchall()
        db_gov_rows = db.execute(
            """SELECT * FROM jobs WHERE active=1 AND is_government=1 AND source IN ('user','admin_gov') AND (expires_at IS NULL OR expires_at>?)
               ORDER BY posted_at DESC, created_at DESC LIMIT 20""",
            (now,),
        ).fetchall()

    profile_user = public_user(user_row) if user_row else user
    resume_text = resume["extracted_text"] or ""
    resume_skills = list(dict.fromkeys([*(json.loads(resume["skills_json"] or "[]")), *(profile_user.get("skills") or [])]))
    entities = json.loads(resume["entities_json"] or "{}")
    parsed_exp = entities.get("experience") or extract_experience(resume_text)
    cand_years = profile_user.get("experience_years")
    if cand_years is None:
        cand_years = parsed_exp.get("years")
    if cand_years is None:
        cand_years = parse_experience_years(profile_user.get("experience", ""))
    cand_band = seniority_band_for_years(cand_years)

    parsed_qual = (entities.get("qualification") or detect_qualification(resume_text)).get("label", "")
    cand_qual = (profile_user.get("qualification") or "").strip()
    if not cand_qual and parsed_qual and parsed_qual != "Not detected":
        cand_qual = parsed_qual

    score_details = resume_score_components(resume_text, resume_skills)
    registry = job_sources.default_job_registry()
    template_bundles = registry.load_all()
    private_pool = [_template_from_db_job(row_job(r)) for r in db_private_rows] + template_bundles["private"]
    gov_pool = [_template_from_db_job(row_job(r)) for r in db_gov_rows] + template_bundles["govt"]
    all_items = [*private_pool[:limit], *gov_pool[:limit]]

    job_texts = [
        f"{item.get('role','')}\n{item.get('organisation','')}\n{item.get('qualification_notes','')}\n{' '.join(item.get('required_skills',[]) + item.get('preferred_skills',[]))}"
        for item in all_items
    ]
    sims = batch_semantic_similarities(resume_text, job_texts)

    private_items: list[dict[str, Any]] = []
    gov_items: list[dict[str, Any]] = []
    for item, sim in zip(all_items, sims):
        fit = compute_template_skill_fit(resume_text, resume_skills, item, precomputed_semantic=sim, use_precomputed=True)
        enriched = {
            **item,
            "title": item["role"],
            "company": item["organisation"],
            "source": item.get("source_name") or item.get("source") or "Official portal",
            "apply_url": item.get("source_url", ""),
            "skills": list(dict.fromkeys([*(item.get("required_skills") or []), *(item.get("preferred_skills") or [])])),
            "skill_fit_percent": fit["skill_fit_percent"],
            "matched_skills": fit["matched_skills"],
            "missing_skills": fit["missing_skills"],
            "missing_skill_hints": fit["missing_skill_hints"],
            "match": {
                "score": fit["skill_fit_percent"],
                "matched_skills": fit["matched_skills"],
                "missing_skills": fit["missing_skills"],
                "missing_skill_hints": fit["missing_skill_hints"],
                "method": fit["method"],
                "explanation": fit["explanation"],
            },
        }
        if item.get("sector") == "govt":
            eligibility = evaluate_government_eligibility(cand_qual, item, cand_years, profile_user.get("age"), profile_user.get("category", ""), profile_user.get("age_as_of_date", ""))
            enriched["eligibility"] = eligibility
            gov_items.append(enriched)
        else:
            seniority = evaluate_private_seniority(cand_years, {
                "title": item.get("role", ""),
                "experience_level": item.get("experience_required", ""),
                "description": item.get("qualification_notes", ""),
                "min_experience_years": item.get("min_experience_years"),
                "max_experience_years": item.get("max_experience_years"),
            })
            enriched["seniority"] = seniority
            private_items.append(enriched)

    private_items.sort(key=lambda entry: (-entry["skill_fit_percent"], 0 if entry["seniority"]["suitable"] else 1))
    gov_items.sort(key=lambda entry: (-entry["skill_fit_percent"], 0 if entry["eligibility"]["status"] == "eligible" else 1))

    return {
        "resume_id": resume["id"],
        "filename": resume["filename"],
        "score": score_details["score"],
        "score_breakdown": score_details["score_breakdown"],
        "score_formula": score_details["score_formula"],
        "highest_qualification": cand_qual or "Not detected",
        "detected_skills": resume_skills,
        "prioritized_suggestions": score_details["prioritized_suggestions"],
        "govt_section_notice": "A match score is not proof of eligibility. The official notification decides the rules.",
        "profile": {
            "skills": resume_skills,
            "experience_years": cand_years,
            "experience_label": profile_user.get("experience") or parsed_exp.get("label") or "Not detected",
            "seniority_band": cand_band,
            "qualification": cand_qual or "Not detected",
            "age": profile_user.get("age"),
            "category": profile_user.get("category") or "",
        },
        "seniority_ladder": SENIORITY_LADDER,
        "private_jobs": private_items,
        "government_jobs": gov_items,
    }


@app.delete("/api/resumes/latest",status_code=204)
def delete_latest_resume(user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        row=db.execute("SELECT id,stored_path FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()
        if not row: raise HTTPException(404,"No resume is stored for this account")
        db.execute("UPDATE applications SET resume_id=NULL WHERE resume_id=?",(row["id"],))
        db.execute("DELETE FROM resumes WHERE id=? AND user_id=?",(row["id"],user["id"]))
    stored=Path(row["stored_path"]).resolve()
    if stored.parent==UPLOAD_DIR.resolve(): stored.unlink(missing_ok=True)


@app.delete("/api/resumes",status_code=204)
def delete_all_resumes(user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        rows=db.execute("SELECT id,stored_path FROM resumes WHERE user_id=?",(user["id"],)).fetchall()
        ids=[row["id"] for row in rows]
        if ids:
            db.executemany("UPDATE applications SET resume_id=NULL WHERE resume_id=?",[(resume_id,) for resume_id in ids])
            db.execute("DELETE FROM resumes WHERE user_id=?",(user["id"],))
    root=UPLOAD_DIR.resolve()
    for row in rows:
        stored=Path(row["stored_path"]).resolve()
        if stored.parent==root: stored.unlink(missing_ok=True)


def fetch_latest_resume(db: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    row=db.execute("SELECT * FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user_id,)).fetchone()
    if not row: raise HTTPException(409,"Upload a resume before requesting job-fit analysis")
    return row


@app.get("/api/jobs/{job_id}/match")
def match_job(job_id: str, user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        jobrow=db.execute("SELECT * FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",(job_id,utcnow().isoformat())).fetchone()
        if not jobrow: raise HTTPException(404,"Job not found")
        resume=fetch_latest_resume(db,user["id"])
        user_row=db.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
    job=row_job(jobrow); result=compute_match(resume["extracted_text"],json.loads(resume["skills_json"]),job)
    profile_user=public_user(user_row) if user_row else user
    entities=json.loads(resume["entities_json"] or "{}")
    cand_years=profile_user.get("experience_years")
    if cand_years is None:
        cand_years=(entities.get("experience") or extract_experience(resume["extracted_text"])).get("years")
    if job.get("is_government"):
        qual=profile_user.get("qualification") or (entities.get("qualification") or detect_qualification(resume["extracted_text"])).get("label","")
        if qual=="Not detected": qual=""
        result["eligibility"]=evaluate_government_eligibility(qual, job, cand_years, profile_user.get("age"), profile_user.get("category", ""), profile_user.get("age_as_of_date", ""))
    else:
        result["seniority"]=evaluate_private_seniority(cand_years, job)
    result.update({"job_id":job_id,"resume_id":resume["id"]})
    return result


def resume_lines(text: str) -> list[str]:
    """Split resume text into bullet-sized lines worth tailoring (skips headings and contact rows)."""
    pieces = re.split(r"[\r\n]+|\s[•▪●◦·]\s|(?<=[.!?])\s+(?=[A-Z])", text or "")
    lines, seen = [], set()
    for piece in pieces:
        line = re.sub(r"^[\s\-*•▪●◦·]+", "", piece).strip()
        words = len(line.split())
        if words < 6 or words > 60 or "@" in line or line.casefold() in seen:
            continue
        if re.match(r"^(skills|tools|technologies|languages)\s*:", line, re.I):
            continue  # skill lists are handled by the keyword steps, not rewritten
        seen.add(line.casefold())
        lines.append(line)
    return lines[:80]


TAILOR_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
TAILOR_SAFE_SWAPS = {"worked on"}


def check_tailored_rewrite(original: str, rewrite: str, resume_text: str, resume_skills: list[str],
                           job_text: str = "") -> str:
    """Return why an AI rewrite must be rejected, or "" when it only uses facts from the resume.
    Fact checks run first, so a one-word fabrication is reported as such, not as "no real change"."""
    # A rewrite may name only skills from its own line, or what those imply (Django -> Python).
    # Borrowing skills from elsewhere on the resume misattributes work, so it is rejected too.
    allowed, _ = expand_skills(extract_skills(original))
    on_resume, _ = expand_skills(resume_skills)
    invented = [s for s in extract_skills(rewrite) if canonical_skill(s).casefold() not in allowed]
    if invented:
        elsewhere = all(canonical_skill(s).casefold() in on_resume for s in invented)
        return ("moves skills from another line: " if elsewhere else "adds skills not on the resume: ") + ", ".join(invented)
    words = lambda value: {w for w in re.findall(r"[a-z][a-z0-9+#-]{3,}", value.casefold())}
    kept = words(original) & words(rewrite)
    if len(kept) < 0.4 * max(1, len(words(original))):
        return "drops most of the original line"
    # Small models paste duties from the job ad into the resume ("sourced candidates on LinkedIn").
    implied_words = words(" ".join(allowed))  # naming Python for a Django line is allowed
    copied = sorted((words(rewrite) - words(resume_text) - implied_words) & words(job_text))
    if copied:
        return "copies claims from the job ad: " + ", ".join(copied[:5])
    known_numbers = set(TAILOR_NUMBER.findall(resume_text))
    without_placeholders = re.sub(r"\[[^\]]{0,24}\]", "", rewrite)
    new_numbers = [n for n in TAILOR_NUMBER.findall(without_placeholders) if n not in known_numbers]
    if new_numbers:
        return "adds numbers not on the resume: " + ", ".join(new_numbers)
    if not llm._meaningfully_different(original, rewrite):
        return "no real change"
    return ""


def tailor_resume_analysis(resume_text: str, resume_skills: list[str], job: dict[str, Any]) -> dict[str, Any]:
    """Explain, step by step, how to aim this resume at one job without inventing anything."""
    job_text = f"{job.get('title','')}\n{job.get('description','')}\n{' '.join(job.get('skills', []))}"
    match = compute_match(resume_text, resume_skills, job)
    semantic = match["semantic_similarity"] / 100 if match["semantic_similarity"] is not None else None

    # 1. Skills the resume only shows indirectly: a Django developer who never writes "Python".
    name_explicitly = [{"skill": skill, "via": via} for skill, via in match["implied_skills"].items()]
    # 2. Listed skills that are missing, and what the score would be if the candidate truly has them.
    missing = [{"skill": canonical_skill(s), "hint": skill_learn_hint(s)} for s in match["missing_skills"]]
    projected = None
    if missing:
        projected = compute_match(resume_text, [*resume_skills, *match["missing_skills"]], job,
                                  precomputed_semantic=semantic, use_precomputed=True)["score"]
    # 3. Skills the ad mentions in its text but not in its skill list.
    have, _ = expand_skills(resume_skills)
    listed = {canonical_skill(s).casefold() for s in job.get("skills", [])}
    from_description = [s for s in extract_skills(f"{job.get('title','')} {job.get('description','')}")
                        if s.casefold() not in listed and s.casefold() not in have][:8]
    # 4. The resume lines closest to the job, which belong near the top.
    lines = resume_lines(resume_text)
    if lines:
        sims = batch_semantic_similarities(job_text, lines)
        if any(value is None for value in sims):
            sims = [tfidf_cosine_similarity(job_text, line) or 0.0 for line in lines]
    else:
        sims = []
    ranked = sorted(zip(lines, sims), key=lambda pair: -pair[1])
    lead_with = [{"line": line, "relevance": max(0, min(100, round(score * 100)))} for line, score in ranked[:3]]
    weak = []
    for line, _score in ranked[:6]:
        for item in llm.weak_phrasing(line):
            weak.append({"line": line, "phrase": item["mistake"], "fix": item["fix"], "reason": item["reason"]})
    # Rewrites that need no AI and cannot add facts: name the implied skill next to the tool that
    # proves it, and swap vague openers for stronger verbs.
    quick_rewrites: dict[str, dict[str, Any]] = {}
    for item in name_explicitly:
        pattern = re.compile(r"(?<![\w.+#])" + re.escape(item["via"]) + r"(?![\w+#])", re.I)
        for line, _score in ranked:
            if pattern.search(line) and item["skill"].casefold() not in line.casefold():
                current = quick_rewrites.get(line, {"original": line, "rewrite": line, "why": []})
                current["rewrite"] = pattern.sub(lambda m: f"{item['skill']} ({m.group(0)})", current["rewrite"], count=1)
                current["why"].append(f"names {item['skill']}, which this job lists")
                quick_rewrites[line] = current
                break
    for item in weak:
        # Only swaps that stay grammatical in any sentence ("Worked on X" -> "Built X"). "Helped the
        # team move ..." -> "Supported the team move ..." does not, so those are listed for the
        # candidate to reword instead.
        if item["phrase"].casefold() not in TAILOR_SAFE_SWAPS:
            continue
        current = quick_rewrites.get(item["line"], {"original": item["line"], "rewrite": item["line"], "why": []})
        current["rewrite"] = re.sub(re.escape(item["phrase"]), item["fix"], current["rewrite"], count=1)
        current["why"].append(f"replaces the vague \"{item['phrase']}\"")
        quick_rewrites[item["line"]] = current
    sentence = lambda parts: (lambda s: s[:1].upper() + s[1:] + ".")("; ".join(parts))
    quick = [{"original": r["original"], "rewrite": r["rewrite"],
              "why": sentence(r["why"])} for r in quick_rewrites.values()
             if r["rewrite"] != r["original"]][:4]
    title = job.get("title") or "this role"
    checklist = []
    if name_explicitly:
        checklist.append(f"Name {', '.join(i['skill'] for i in name_explicitly)} in your skills section. You show "
                         f"{'it' if len(name_explicitly) == 1 else 'them'} through other tools, but screeners search for the exact word.")
    if missing:
        checklist.append(f"If you have used {', '.join(i['skill'] for i in missing[:4])}, add {'it' if len(missing) == 1 else 'them'} with a line "
                         f"showing where. If not, don't add {'it' if len(missing) == 1 else 'them'}; the learning tips below show how to build {'it' if len(missing) == 1 else 'them'}.")
    if lead_with:
        checklist.append(f"Move your most relevant experience for {title} near the top (suggested lines below).")
    if weak:
        checklist.append("Replace vague openers such as \"" + weak[0]["phrase"] + "\" with what you built or achieved.")
    if not job.get("skills"):
        checklist.append("This job lists no skills, so match the wording of its description where it truthfully fits your work.")
    if not checklist:
        checklist.append(f"Your resume already covers what {title} asks for. Add measurable results to your top lines.")
    return {"score": match["score"], "projected_score": projected, "method": match["method"],
            "skill_overlap": match["skill_overlap"], "semantic_similarity": match["semantic_similarity"],
            "matched_skills": match["matched_skills"], "name_explicitly": name_explicitly,
            "missing_skills": missing, "description_skills": from_description, "lead_with": lead_with,
            "weak_phrasing": weak[:4], "quick_rewrites": quick, "checklist": checklist, "explanation": match["explanation"],
            "lines": [line for line, _ in ranked[:6]]}


def resume_and_job(payload: "TailorInput", user: dict) -> tuple[sqlite3.Row, dict[str, Any]]:
    """The candidate's latest resume and the job they picked: a Pathway job id, or a job the client sends."""
    with connect() as db:
        resume = fetch_latest_resume(db, user["id"])
        row = None
        if payload.job_id:
            row = db.execute("SELECT * FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",
                             (payload.job_id, utcnow().isoformat())).fetchone()
    if row:
        return resume, row_job(row)
    # Jobs on the Job matches page come from bundled listings, not the database, so the
    # client sends them; candidates can also paste any job ad.
    job = {"id": payload.job_id or "", "title": payload.title.strip(), "company": payload.company.strip(),
           "description": payload.description.strip(),
           "skills": list(dict.fromkeys(s.strip()[:80] for s in payload.skills if s.strip()))}
    if not job["title"] and len(job["description"]) < 40:
        raise HTTPException(422, "Give the job a title, or paste at least a few lines of its description")
    if not job["skills"]:
        job["skills"] = extract_skills(f"{job['title']} {job['description']}")
    return resume, job


@app.post("/api/resume/tailor")
def tailor_resume(payload: TailorInput, user: dict = Depends(require_roles("candidate"))):
    """Show how to aim the latest resume at one job; optional AI rewrites are fact-checked before return."""
    resume, job = resume_and_job(payload, user)
    resume_text = resume["extracted_text"] or ""
    skills = json.loads(resume["skills_json"] or "[]")
    result = tailor_resume_analysis(resume_text, skills, job)
    lines = result.pop("lines")
    result.update({"job": {"id": job.get("id", ""), "title": job.get("title", ""), "company": job.get("company", "")},
                   "rewrites": [], "rejected_rewrites": 0, "ai_status": "not_requested", "ai_message": ""})
    if not payload.use_ai:
        return result
    if llm.requires_external_consent() and not payload.external_ai_consent:
        raise HTTPException(428, "Confirm before sending resume text to NVIDIA hosted AI.")
    if not lines:
        result.update(ai_status="nothing_to_rewrite", ai_message="No experience lines were found to rewrite.")
        return result
    try:
        proposals = llm.tailor_rewrites(lines, job_title=job.get("title", ""), job_description=job.get("description", ""),
                                        job_skills=job.get("skills", []), resume_skills=skills)
    except Exception as exc:
        print(f"Tailor rewrites unavailable: {type(exc).__name__}")
        result.update(ai_status="unavailable", ai_message=f"The AI model did not respond ({type(exc).__name__}). The steps above still apply.")
        return result
    kept, rejected, used = [], 0, set()
    for item in proposals:
        original = lines[item["index"]]
        problem = check_tailored_rewrite(original, item["rewrite"], resume_text, skills,
                                         f"{job.get('title','')} {job.get('description','')}")
        if problem or original in used:
            rejected += 1
            continue
        used.add(original)
        # Small models describe their own edits unreliably ("Added Docker" when Docker was already
        # there), so a placeholder gets a fixed instruction instead of the model's reason.
        why = ("Replace the bracketed part with a true figure, or delete it." if re.search(r"\[[^\]]+\]", item["rewrite"])
               else item["why"] or "Reworded for this job using only facts from your line.")
        kept.append({"original": original, "rewrite": item["rewrite"], "why": why})
    result.update(rewrites=kept[:3], rejected_rewrites=rejected, ai_status="ok",
                  ai_message=(f"Pathway removed {rejected} AI suggestion{'s' if rejected != 1 else ''} that added facts "
                              "not on your resume, moved facts between lines, or changed nothing." if rejected else ""))
    if not kept:
        result["ai_message"] = (result["ai_message"] + " " if result["ai_message"] else "") + "No safe rewrites this time; try again or edit the lines yourself."
    return result


# ---------- Application kit: cover letter and interview prep ----------

def _join_words(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _as_sentence(line: str) -> str:
    line = line.strip().rstrip(";,")
    return line if line.endswith((".", "!", "?")) else line + "."


ACTION_START = re.compile(r"^(?:[A-Z][a-z]+ed|Built|Led|Wrote|Ran|Made|Won|Taught|Drove|Sold|Grew|Set up|Cut|Kept|Shipped)\b")


def evidence_lines(analysis: dict[str, Any], limit: int = 3) -> list[str]:
    """The closest resume lines to the job, preferring ones that describe work ("Built ...") over summaries."""
    ranked = [item["line"] for item in analysis["lead_with"]] + [l for l in analysis["lines"] if l not in
                                                                    {i["line"] for i in analysis["lead_with"]}]
    work = [line for line in ranked if ACTION_START.match(line)]
    return (work + [line for line in ranked if line not in work])[:limit]


def draft_cover_letter(name: str, job: dict[str, Any], analysis: dict[str, Any], resume_skills: list[str]) -> str:
    """A cover letter built only from facts on the resume: matched skills, years and the closest lines."""
    title = job.get("title") or "this"
    company = job.get("company") or ""
    matched = analysis["matched_skills"][:4]
    shown = matched or resume_skills[:4]
    opening = f"I would like to apply for the {title} role" + (f" at {company}." if company else ".")
    if matched:
        opening += f" My resume shows hands-on work with {_join_words(shown)}, which this role asks for."
    elif shown:
        opening += f" My skills include {_join_words(shown)}."
    lines = evidence_lines(analysis)
    body = ""
    if lines:
        body = "Some of my work that fits this role:\n" + "\n".join(f"- {_as_sentence(line)}" for line in lines)
    closing = (f"I would welcome the chance to talk about how this experience could help {company or 'your team'}. "
               "Thank you for considering my application.")
    greeting = f"Dear {company} hiring team," if company else "Dear Hiring Manager,"
    parts = [greeting, opening, body, closing, f"Kind regards,\n{name}"]
    return "\n\n".join(p for p in parts if p)


# Words a letter may use about how someone works without claiming a tool or qualification.
LETTER_SOFT_SKILLS = {"writing", "problem solving", "communication", "teamwork", "collaboration", "leadership",
                      "time management", "attention to detail", "adaptability", "critical thinking", "ownership",
                      "mentoring", "presentation", "organisation", "organization", "planning"}


def check_cover_letter(letter: str, draft: str, resume_text: str, resume_skills: list[str], name: str) -> str:
    """Return why an AI-polished letter must be rejected, or "" when it only uses facts from the resume."""
    allowed, _ = expand_skills([*resume_skills, *extract_skills(draft)])
    invented = [s for s in sorted(prose_skills(letter)) if canonical_skill(s).casefold() not in allowed
                and canonical_skill(s).casefold() not in LETTER_SOFT_SKILLS]
    if invented:
        return "it added skills that are not on your resume: " + ", ".join(invented[:4])
    known = set(TAILOR_NUMBER.findall(resume_text)) | set(TAILOR_NUMBER.findall(draft))
    new_numbers = [n for n in TAILOR_NUMBER.findall(letter) if n not in known]
    if new_numbers:
        return "it added numbers that are not on your resume: " + ", ".join(new_numbers[:4])
    if re.search(r"\[[^\]]*\]", letter):
        return "it left placeholders to fill in"
    if name and name.split()[0].casefold() not in letter.casefold():
        return "it dropped your name"
    words = len(letter.split())
    if words < 90 or words > 420:
        return f"it was {'too short' if words < 90 else 'too long'} ({words} words)"
    return ""


@app.post("/api/resume/cover-letter")
def cover_letter(payload: TailorInput, user: dict = Depends(require_roles("candidate"))):
    """Draft a cover letter for one job from resume facts; optional AI polish is fact-checked before return."""
    resume, job = resume_and_job(payload, user)
    resume_text = resume["extracted_text"] or ""
    skills = json.loads(resume["skills_json"] or "[]")
    analysis = tailor_resume_analysis(resume_text, skills, job)
    name = (user.get("full_name") or "").strip() or "Your name"
    draft = draft_cover_letter(name, job, analysis, skills)
    result = {"job": {"id": job.get("id", ""), "title": job.get("title", ""), "company": job.get("company", "")},
              "letter": draft, "draft": draft, "score": analysis["score"],
              "facts_used": {"skills": analysis["matched_skills"][:4], "lines": evidence_lines(analysis)},
              "ai_status": "not_requested", "ai_message": ""}
    if not payload.use_ai:
        return result
    if llm.requires_external_consent() and not payload.external_ai_consent:
        raise HTTPException(428, "Confirm before sending resume text to NVIDIA hosted AI.")
    try:
        polished = llm.polish_cover_letter(draft, name=name, job_title=job.get("title", ""), company=job.get("company", ""),
                                           job_description=job.get("description", ""), resume_skills=skills,
                                           lines=analysis["lines"])
    except Exception as exc:
        print(f"Cover letter AI unavailable: {type(exc).__name__}")
        result.update(ai_status="unavailable", ai_message=f"The AI model did not respond ({type(exc).__name__}). The draft above only uses facts from your resume.")
        return result
    problem = check_cover_letter(polished, draft, resume_text, skills, name)
    if problem:
        result.update(ai_status="rejected", ai_message=f"Pathway kept the plain draft because {problem}. Try again or edit the draft yourself.")
        return result
    result.update(letter=polished, ai_status="ok",
                  ai_message="AI reworded the draft. Pathway checked it adds no skills or numbers that are not on your resume.")
    return result


EXAM_TOPICS = {"quantitative aptitude", "logical reasoning", "general awareness", "current affairs", "arithmetic",
               "english", "physical fitness", "typing", "general knowledge", "hindi"}


def _line_showing(skill: str, lines: list[str]) -> str:
    """The resume line that best evidences a skill, by name or through a tool that implies it."""
    key = canonical_skill(skill).casefold()
    for line in lines:
        if re.search(r"(?<![\w.+#])" + re.escape(skill) + r"(?![\w+#])", line, re.I):
            return line
    for line in lines:
        shown, _ = expand_skills(extract_skills(line))
        if key in shown:
            return line
    return ""


def interview_questions(job: dict[str, Any], analysis: dict[str, Any], resume_text: str) -> list[dict[str, str]]:
    """Likely interview questions for one job, each with a tip grounded in the candidate's own resume."""
    title = job.get("title") or "this role"
    company = job.get("company") or "this employer"
    lines = evidence_lines(analysis, limit=12) + resume_lines(resume_text)
    lead = lines[0] if lines else ""
    questions = [
        {"group": "About you", "question": "Walk me through your background.",
         "tip": ("Keep it to two minutes and finish on why this role is the next step. Start from your closest work: "
                 f"\u201c{lead}\u201d" if lead else "Keep it to two minutes: what you studied, what you've built, and why this role is the next step.")},
        {"group": "About you", "question": f"Why do you want to work as {title} at {company}?",
         "tip": "Name one thing from the job ad that matches work you've done, and one thing you want to learn there."},
    ]
    exam = [s for s in job.get("skills", []) if canonical_skill(s).casefold() in EXAM_TOPICS]
    matched = [s for s in analysis["matched_skills"] if s.casefold() not in EXAM_TOPICS]
    for skill in matched[:4]:
        evidence = _line_showing(skill, lines)
        questions.append({"group": "Skills you have", "question": f"Tell me about a time you used {skill}.",
                          "tip": (f"Base your story on this resume line: \u201c{evidence}\u201d " if evidence else
                                  f"Your resume lists {skill} but no example; prepare one. ") +
                                 "Say the problem, what you did, and the result."})
    for item in analysis["missing_skills"][:3]:
        if item["skill"].casefold() in EXAM_TOPICS:
            continue
        questions.append({"group": "Gaps to prepare for", "question": f"This role uses {item['skill']}. How would you get up to speed?",
                          "tip": f"Be honest that it's new to you, then name a related tool you know and a plan. {item['hint']}"})
    for skill in exam[:4]:
        questions.append({"group": "Exam topics", "question": f"Prepare for the {canonical_skill(skill)} section.",
                          "tip": skill_learn_hint(skill)})
    questions += [
        {"group": "Behaviour", "question": "Tell me about a problem you solved that others found hard.",
         "tip": "Use the STAR order: situation, task, what you did, result. Pick a different example from your skills answers."},
        {"group": "Behaviour", "question": "Describe a time you disagreed with a teammate or manager.",
         "tip": "Show you listened, explained your view with facts, and agreed on a way forward. End with what you learned."},
        {"group": "Your questions", "question": "Do you have any questions for us?",
         "tip": "Always ask one or two, such as: what would success look like in the first three months, and how does the team review work?"},
    ]
    return questions


@app.post("/api/resume/interview-prep")
def interview_prep(payload: TailorInput, user: dict = Depends(require_roles("candidate"))):
    """Likely questions for one job, with tips that point back to the candidate's own resume lines."""
    resume, job = resume_and_job(payload, user)
    resume_text = resume["extracted_text"] or ""
    skills = json.loads(resume["skills_json"] or "[]")
    analysis = tailor_resume_analysis(resume_text, skills, job)
    return {"job": {"id": job.get("id", ""), "title": job.get("title", ""), "company": job.get("company", "")},
            "score": analysis["score"], "matched_skills": analysis["matched_skills"],
            "missing_skills": [i["skill"] for i in analysis["missing_skills"]],
            "questions": interview_questions(job, analysis, resume_text)}


# ---------- Skills in demand across live jobs ----------

_skill_demand_cache: dict[str, tuple[str, dict[str, Any]]] = {}
SKILL_DEMAND_CACHE_SECONDS = 10 * 60
# Job boards tag listings with departments and work modes ("Sales", "Remote"); these are not skills.
DEMAND_IGNORED_TAGS = {"remote", "engineering", "software development", "software engineering", "backend", "frontend",
                       "full stack", "management", "design", "finance", "operations", "support", "business", "it",
                       "other", "admin", "senior", "junior", "lead", "manager", "executive"}
# Skill aliases that are also everyday English words ("we go further", "express interest", "quantitative
# research"); in free text they say nothing about skills.
AMBIGUOUS_PROSE_TERMS = {"go", "express", "sports", "quantitative", "reasoning", "mathematics", "aptitude", "running",
                         "spring", "swift", "rust", "r", "c", "presentation", "repair", "wiring", "pos"}
# Skills about how someone works or which field they work in, rather than a tool or method.
GENERAL_SKILLS = {"sales", "marketing", "collaboration", "leadership", "communication", "research", "planning",
                  "documentation", "customer success", "organization", "problem solving", "recruitment", "networking",
                  "writing", "creativity", "decision making", "mentoring", "teamwork", "customer service", "negotiation",
                  "attention to detail", "presentation skills", "stakeholder management", "empathy", "verbal communication",
                  "time management", "adaptability", "critical thinking", "customer care", "customer handling",
                  "conflict resolution", "copywriting", "inventory", "physical fitness", "maintenance", "troubleshooting",
                  "teaching", "tutoring", "candidate sourcing", "product strategy", "business development", "accounting"}


@lru_cache(maxsize=1)
def _prose_skill_matcher() -> tuple[re.Pattern[str], dict[str, str]]:
    terms: dict[str, str] = {}
    for skill in SKILLS:
        terms[skill.lower()] = skill
    for alias in SKILL_ALIASES:
        terms.setdefault(alias.lower(), canonical_skill(alias))
    for word in AMBIGUOUS_PROSE_TERMS:
        terms.pop(word, None)
    alternation = "|".join(sorted(map(re.escape, terms), key=len, reverse=True))
    return re.compile(r"(?<![a-z0-9+#])(" + alternation + r")(?![a-z0-9+#])"), terms


def prose_skills(text: str) -> set[str]:
    """Skills named in free text such as a job description or letter. One combined pattern, so it is fast
    enough for thousands of jobs, and it skips aliases that are also everyday words."""
    pattern, terms = _prose_skill_matcher()
    return {terms[m] for m in pattern.findall((text or "").lower())}


@lru_cache(maxsize=1)
def skill_vocabulary() -> frozenset[str]:
    """Every skill name Pathway recognises, case-folded."""
    return frozenset({s.casefold() for s in SKILLS} | {canonical_skill(a).casefold() for a in SKILL_ALIASES})


def skill_demand_counts(role: str = "") -> dict[str, Any]:
    """How many active jobs ask for each skill, optionally only jobs whose title contains `role`."""
    key = role.casefold()
    cached = _skill_demand_cache.get(key)
    now = utcnow()
    if cached and (now - datetime.fromisoformat(cached[0])).total_seconds() < SKILL_DEMAND_CACHE_SECONDS:
        return cached[1]
    sql = "SELECT title, description, skills_json FROM jobs WHERE active=1 AND (expires_at IS NULL OR expires_at>?)"
    params: list[Any] = [now.isoformat()]
    if key:
        sql += " AND title LIKE ? ESCAPE '\\'"
        params.append("%" + re.sub(r"([%_\\])", r"\\\1", role) + "%")
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    total = 0
    with connect() as db:
        vocab = skill_vocabulary()
        for title, description, raw in db.execute(sql, params):
            try:
                tags = json.loads(raw or "[]")
            except ValueError:
                tags = []
            # Job boards store department tags, so skills come from the ad's text; tags count only
            # when they name a real skill (government notices list exam topics this way).
            seen = prose_skills(f"{title}\n{(description or '')[:4000]}")
            seen |= {c for c in (canonical_skill(t) for t in tags if isinstance(t, str) and t.strip())
                     if c.casefold() in vocab and c.casefold() not in DEMAND_IGNORED_TAGS}
            if not seen:
                continue
            total += 1
            for skill in seen:
                counts[skill.casefold()] = counts.get(skill.casefold(), 0) + 1
                labels.setdefault(skill.casefold(), skill)
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:120]
    value = {"jobs_with_skills": total, "computed_at": now.isoformat(),
             "skills": [{"skill": labels[k], "jobs": n} for k, n in top]}
    if len(_skill_demand_cache) > 50:
        _skill_demand_cache.clear()
    _skill_demand_cache[key] = (now.isoformat(), value)
    return value


@app.get("/api/insights/skill-demand")
def skill_demand(role: str = Query(default="", max_length=80), limit: int = Query(default=20, ge=5, le=40),
                 user: dict = Depends(current_user)):
    """The skills live jobs ask for most, marked against the signed-in candidate's latest resume."""
    data = skill_demand_counts(role.strip())
    have: set[str] = set()
    if user["role"] == "candidate":
        with connect() as db:
            row = db.execute("SELECT skills_json FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
                             (user["id"],)).fetchone()
        if row:
            have, _ = expand_skills(json.loads(row["skills_json"] or "[]"))
    total = max(data["jobs_with_skills"], 1)
    kind_of = lambda skill: "general" if skill.casefold() in GENERAL_SKILLS else "technical"
    items = [{**item, "share": round(100 * item["jobs"] / total, 1), "have": item["skill"].casefold() in have,
              "kind": kind_of(item["skill"])} for item in data["skills"]]
    items = ([i for i in items if i["kind"] == "technical"][:limit] + [i for i in items if i["kind"] == "general"][:limit])
    missing = [{"skill": i["skill"], "jobs": i["jobs"], "hint": skill_learn_hint(i["skill"])}
               for i in items if not i["have"] and i["kind"] == "technical"][:5]
    return {"role": role.strip(), "jobs_with_skills": data["jobs_with_skills"], "computed_at": data["computed_at"],
            "has_resume": bool(have), "skills": items, "top_missing": missing}

@app.post("/api/jobs/{job_id}/applications", status_code=201)
def apply_to_job(job_id: str, payload: ApplyInput, user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        job=db.execute("SELECT id FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",(job_id,utcnow().isoformat())).fetchone()
        if not job: raise HTTPException(404,"Job not found")
        resume=fetch_latest_resume(db,user["id"])
        app_id=str(uuid.uuid4())
        created=utcnow().isoformat()
        try:
            db.execute("INSERT INTO applications(id,job_id,candidate_id,resume_id,cover_note,created_at) VALUES(?,?,?,?,?,?)",(app_id,job_id,user["id"],resume["id"],payload.cover_note,created))
            db.execute("INSERT INTO application_status_history(id,application_id,actor_id,old_status,new_status,created_at) VALUES(?,?,?,?,?,?)",(str(uuid.uuid4()),app_id,user["id"],"", "applied",created))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409,"You already applied to this job") from exc
    return {"id":app_id,"job_id":job_id,"status":"applied","created_at":utcnow().isoformat()}


@app.get("/api/applications")
def my_applications(user: dict = Depends(current_user)):
    with connect() as db:
        if user["role"]=="candidate":
            rows=db.execute("SELECT a.*,j.title,j.company,j.location,j.apply_url,j.source FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.candidate_id=? ORDER BY a.created_at DESC",(user["id"],)).fetchall()
        elif user["role"]=="recruiter" and not user.get("approved", True):
            rows=[]  # pending recruiters see no applicant data until an admin approves them
        elif user["role"]=="recruiter":
            rows=db.execute("SELECT a.*,j.title,j.company,j.source,u.full_name candidate_name,u.email candidate_email FROM applications a JOIN jobs j ON j.id=a.job_id JOIN users u ON u.id=a.candidate_id WHERE j.owner_id=? ORDER BY a.created_at DESC",(user["id"],)).fetchall()
        else:
            rows=db.execute("SELECT a.*,j.title,j.company,j.source,u.full_name candidate_name,u.email candidate_email FROM applications a JOIN jobs j ON j.id=a.job_id JOIN users u ON u.id=a.candidate_id ORDER BY a.created_at DESC LIMIT 500").fetchall()
    return [dict(r) | {"shortlisted":bool(r["shortlisted"])} for r in rows]


@app.get("/api/recruiter/jobs/{job_id}/applicants")
def ranked_applicants(job_id: str, user: dict = Depends(require_roles("recruiter","admin"))):
    with connect() as db:
        jobrow=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not jobrow: raise HTTPException(404,"Job not found")
        if user["role"]!="admin" and jobrow["owner_id"]!=user["id"]: raise HTTPException(403,"This role does not belong to your account")
        rows=db.execute("SELECT a.*,u.full_name candidate_name,u.email candidate_email,r.extracted_text,r.skills_json FROM applications a JOIN users u ON u.id=a.candidate_id LEFT JOIN resumes r ON r.id=a.resume_id WHERE a.job_id=?",(job_id,)).fetchall()
    job=row_job(jobrow); applicants=[]
    for row in rows:
        score=compute_match(row["extracted_text"] or "",json.loads(row["skills_json"] or "[]"),job) if row["resume_id"] else {"score":0,"matched_skills":[],"missing_skills":job["skills"],"method":"no_resume"}
        item=dict(row); item.pop("extracted_text",None); item.pop("skills_json",None); item["shortlisted"]=bool(item["shortlisted"]); item["match"]=score
        applicants.append(item)
    return sorted(applicants,key=lambda a:(a["shortlisted"],a["match"]["score"]),reverse=True)


@app.patch("/api/applications/{application_id}")
def change_application(application_id: str, payload: StatusInput, user: dict = Depends(require_roles("recruiter","admin"))):
    with connect() as db:
        row=db.execute("SELECT a.id,a.status,a.shortlisted,j.owner_id FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.id=?",(application_id,)).fetchone()
        if not row: raise HTTPException(404,"Application not found")
        if user["role"]!="admin" and row["owner_id"]!=user["id"]: raise HTTPException(403,"You cannot update this applicant")
        next_status=payload.status or row["status"]
        next_shortlisted=payload.shortlisted if payload.shortlisted is not None else bool(row["shortlisted"])
        if payload.status is None and payload.shortlisted is None: raise HTTPException(422,"Provide a status or shortlist update")
        db.execute("UPDATE applications SET status=?,shortlisted=? WHERE id=?",(next_status,int(next_shortlisted),application_id))
        if next_status!=row["status"]:
            db.execute("INSERT INTO application_status_history(id,application_id,actor_id,old_status,new_status,created_at) VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()),application_id,user["id"],row["status"],next_status,utcnow().isoformat()))
    return {"id":application_id,"status":next_status,"shortlisted":next_shortlisted}


def recruiter_application_access(db: sqlite3.Connection, application_id: str, user: dict, allow_candidate: bool = False) -> sqlite3.Row:
    row=db.execute("SELECT a.id,a.candidate_id,j.owner_id FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.id=?",(application_id,)).fetchone()
    if not row: raise HTTPException(404,"Application not found")
    if user["role"]=="admin": return row
    if user["role"]=="recruiter" and not user.get("approved", True): raise HTTPException(403,RECRUITER_PENDING_MESSAGE)
    if user["role"]=="recruiter" and row["owner_id"]==user["id"]: return row
    if allow_candidate and user["role"]=="candidate" and row["candidate_id"]==user["id"]: return row
    raise HTTPException(403,"You cannot view this application")


@app.get("/api/applications/{application_id}/history")
def application_history(application_id: str, user: dict = Depends(current_user)):
    with connect() as db:
        recruiter_application_access(db,application_id,user,allow_candidate=True)
        rows=db.execute("SELECT h.old_status,h.new_status,h.created_at,u.full_name actor_name FROM application_status_history h JOIN users u ON u.id=h.actor_id WHERE h.application_id=? ORDER BY h.created_at",(application_id,)).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/applications/{application_id}/notes")
def application_notes(application_id: str, user: dict = Depends(require_roles("recruiter","admin"))):
    with connect() as db:
        recruiter_application_access(db,application_id,user)
        rows=db.execute("SELECT n.id,n.body,n.created_at,u.full_name author_name FROM application_notes n JOIN users u ON u.id=n.author_id WHERE n.application_id=? ORDER BY n.created_at DESC",(application_id,)).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/applications/{application_id}/notes",status_code=201)
def add_application_note(application_id: str,payload: ApplicationNoteInput,user: dict = Depends(require_roles("recruiter","admin"))):
    note_id=str(uuid.uuid4()); body=payload.body.strip()
    if not body: raise HTTPException(422,"Note cannot be blank")
    created=utcnow().isoformat()
    with connect() as db:
        recruiter_application_access(db,application_id,user)
        db.execute("INSERT INTO application_notes(id,application_id,author_id,body,created_at) VALUES(?,?,?,?,?)",(note_id,application_id,user["id"],body,created))
    return {"id":note_id,"body":body,"created_at":created,"author_name":user["full_name"]}


@app.get("/api/saved-jobs")
def get_saved_jobs(user: dict = Depends(current_user)):
    with connect() as db:
        rows=db.execute("SELECT j.* FROM saved_jobs s JOIN jobs j ON j.id=s.job_id WHERE s.user_id=? AND j.active=1 ORDER BY s.created_at DESC",(user["id"],)).fetchall()
    return [row_job(r) for r in rows]


@app.put("/api/saved-jobs/{job_id}", status_code=204)
def save_job(job_id: str, user: dict = Depends(current_user)):
    with connect() as db:
        if not db.execute("SELECT id FROM jobs WHERE id=? AND active=1",(job_id,)).fetchone():
            raise HTTPException(404,"Job not found")
        db.execute("INSERT OR IGNORE INTO saved_jobs(user_id,job_id,created_at) VALUES(?,?,?)",(user["id"],job_id,utcnow().isoformat()))


@app.delete("/api/saved-jobs/{job_id}", status_code=204)
def unsave_job(job_id: str, user: dict = Depends(current_user)):
    with connect() as db:
        db.execute("DELETE FROM saved_jobs WHERE user_id=? AND job_id=?",(user["id"],job_id))


@app.get("/api/admin/metrics")
def admin_metrics(user: dict = Depends(require_roles("admin"))):
    with connect() as db:
        counts={"users_total":db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                "users_active":db.execute("SELECT COUNT(*) FROM users WHERE active=1").fetchone()[0],
                "candidates":db.execute("SELECT COUNT(*) FROM users WHERE role='candidate'").fetchone()[0],
                "recruiters":db.execute("SELECT COUNT(*) FROM users WHERE role='recruiter'").fetchone()[0],
                "recruiters_pending":db.execute("SELECT COUNT(*) FROM users WHERE role='recruiter' AND approved=0").fetchone()[0],
                "admins":db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0],
                "jobs_total":db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
                "jobs_active":db.execute("SELECT COUNT(*) FROM jobs WHERE active=1").fetchone()[0],
                "applications":db.execute("SELECT COUNT(*) FROM applications").fetchone()[0],
                "resumes":db.execute("SELECT COUNT(*) FROM resumes").fetchone()[0]}
        match_rows=db.execute("""SELECT a.resume_id,r.extracted_text AS resume_text,r.skills_json AS resume_skills,j.*
            FROM applications a JOIN jobs j ON j.id=a.job_id
            LEFT JOIN resumes r ON r.id=a.resume_id
            WHERE r.id IS NOT NULL ORDER BY a.created_at DESC LIMIT 500""").fetchall()
    scores=[]
    for row in match_rows:
        scores.append(compute_match(row["resume_text"] or "",json.loads(row["resume_skills"] or "[]"),row_job(row))["score"])
    counts["average_match_score"]=round(sum(scores)/len(scores),2) if scores else None
    counts["scored_applications"]=len(scores)
    return counts


@app.get("/api/admin/users")
def admin_users(limit: int = Query(200, ge=1, le=500), user: dict = Depends(require_roles("admin"))):
    with connect() as db:
        rows=db.execute("SELECT id,email,full_name,role,active,approved,created_at FROM users ORDER BY (CASE WHEN role='recruiter' AND approved=0 THEN 0 ELSE 1 END), created_at DESC LIMIT ?",(limit,)).fetchall()
    return [{**dict(row),"active":bool(row["active"]),"approved":bool(row["approved"])} for row in rows]


@app.patch("/api/admin/users/{user_id}/approval")
def set_recruiter_approval(user_id: str, payload: AdminRecruiterApprovalInput,
                           user: dict = Depends(require_roles("admin"))):
    """Approve a recruiter, or revoke approval and take their open listings offline."""
    with connect() as db:
        target=db.execute("SELECT id,role FROM users WHERE id=?",(user_id,)).fetchone()
        if not target:
            raise HTTPException(404,"User not found")
        if target["role"]!="recruiter":
            raise HTTPException(400,"Only recruiter accounts need approval")
        db.execute("UPDATE users SET approved=? WHERE id=?",(int(payload.approved),user_id))
        if not payload.approved:
            db.execute("UPDATE jobs SET active=0 WHERE owner_id=? AND active=1",(user_id,))
    return {"id":user_id,"approved":payload.approved,
            "message":"Recruiter approved." if payload.approved else "Recruiter approval revoked and their listings closed."}


@app.patch("/api/admin/users/{user_id}")
def set_admin_user_active(user_id: str, payload: AdminUserActiveInput,
                          user: dict = Depends(require_roles("admin"))):
    if user_id==user["id"] and not payload.active:
        raise HTTPException(400,"You cannot deactivate your own administrator account")
    with connect() as db:
        target=db.execute("SELECT id,role,active FROM users WHERE id=?",(user_id,)).fetchone()
        if not target:
            raise HTTPException(404,"User not found")
        if not payload.active and target["role"]=="admin":
            active_admins=db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]
            if active_admins<=1:
                raise HTTPException(409,"The last active administrator cannot be deactivated")
        increment=0 if payload.active or not target["active"] else 1
        db.execute("UPDATE users SET active=?,token_version=token_version+? WHERE id=?",
                   (int(payload.active),increment,user_id))
    return {"id":user_id,"active":payload.active,"message":"User access updated."}


@app.get("/api/admin/jobs")
def admin_jobs(limit: int = Query(200, ge=1, le=500), user: dict = Depends(require_roles("admin"))):
    with connect() as db:
        rows=db.execute("SELECT * FROM jobs ORDER BY (CASE WHEN is_government=1 THEN 0 ELSE 1 END), created_at DESC LIMIT ?",(limit,)).fetchall()
    items = []
    for row in rows:
        item = row_job(row)
        item["admin_removed"] = bool(item.get("admin_removed"))
        items.append(item)
    return items


@app.delete("/api/admin/jobs/{job_id}")
def remove_admin_job(job_id: str, user: dict = Depends(require_roles("admin"))):
    with connect() as db:
        row=db.execute("SELECT id FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Job not found")
        # Soft removal preserves application/history foreign keys and keeps the
        # role hidden even if a public feed refresh sees it again.
        db.execute("UPDATE jobs SET active=0,admin_removed=1 WHERE id=?",(job_id,))
    return {"id":job_id,"active":False,"message":"Job removed from the active feed."}


@app.patch("/api/admin/jobs/{job_id}")
def set_admin_job_active(job_id: str, payload: AdminJobActiveInput,
                         user: dict = Depends(require_roles("admin"))):
    with connect() as db:
        row=db.execute("SELECT id FROM jobs WHERE id=?",(job_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Job not found")
        db.execute("UPDATE jobs SET active=?,admin_removed=? WHERE id=?",
                   (int(payload.active),int(not payload.active),job_id))
    return {"id":job_id,"active":payload.active}


@app.post("/api/assistant")
def career_assistant(payload: AssistantInput, user: dict = Depends(require_roles("candidate"))):
    if llm.requires_external_consent() and not payload.external_ai_consent:
        raise HTTPException(428, "Confirm before sending resume context and your question to NVIDIA hosted AI.")
    with connect() as db:
        resume=fetch_latest_resume(db,user["id"])
        target_row=None
        if payload.target_job_id:
            target_row=db.execute("SELECT * FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",
                (payload.target_job_id,utcnow().isoformat())).fetchone()
            if not target_row:
                raise HTTPException(404,"Selected target job is no longer available")
    skills=json.loads(resume["skills_json"] or "[]")
    target_job=row_job(target_row) if target_row else None
    match=compute_match(resume["extracted_text"],skills,target_job) if target_job else None
    entities=json.loads(resume["entities_json"] or "{}")
    context={"resume_text":resume["extracted_text"][:8000], "parsed_skills":skills[:80],
        "qualification":entities.get("qualification",{}),
        "target_job":({"title":target_job["title"],"company":target_job["company"],"skills":target_job.get("skills",[])} if target_job else None),
        "matched_skills":match["matched_skills"] if match else [],
        "skill_gaps":match["missing_skills"] if match else [],
        "match_score":match["score"] if match else None}
    history=[item.model_dump() for item in payload.history[-10:]]
    try:
        answer=llm.chat_answer(context,history,payload.message.strip())
    except Exception as exc:
        print(f"Local career assistant unavailable: {type(exc).__name__}")
        raise HTTPException(503,f"Career assistant is unavailable ({type(exc).__name__}). Check the configured AI provider and try again.") from exc
    return {"answer":answer,"target_job_id":payload.target_job_id,"model":llm.NVIDIA_MODEL if llm.AI_PROVIDER == "nvidia" else llm.OLLAMA_MODEL}


@lru_cache(maxsize=1)
def learning_resource_index() -> dict[str, list[dict[str, str]]]:
    path=Path(__file__).resolve().parent / "resources" / "learning_resources.json"
    payload=json.loads(path.read_text(encoding="utf-8"))
    return {str(skill).casefold(): resources for skill,resources in payload.items() if isinstance(resources,list)}


@app.post("/api/roadmap")
def career_roadmap(payload: RoadmapInput, user: dict = Depends(require_roles("candidate"))):
    if llm.requires_external_consent() and not payload.external_ai_consent:
        raise HTTPException(428, "Confirm before sending resume context and job-match details to NVIDIA hosted AI.")
    with connect() as db:
        resume=fetch_latest_resume(db,user["id"])
        job_row=db.execute("SELECT * FROM jobs WHERE id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)",
            (payload.target_job_id,utcnow().isoformat())).fetchone()
        if not job_row:
            raise HTTPException(404,"Selected target job is no longer available")
    job=row_job(job_row)
    skills=json.loads(resume["skills_json"] or "[]")
    match=compute_match(resume["extracted_text"],skills,job)
    gaps=list(dict.fromkeys(canonical_skill(skill) for skill in match["missing_skills"]))[:6]
    resource_index=learning_resource_index()
    general=resource_index.get("general",[])
    resources_by_skill={}
    rag_resources=[]
    for skill in gaps:
        found=resource_index.get(skill.casefold(),general)
        resources_by_skill[skill]=found
        rag_resources.extend({"for_skill":skill,**resource} for resource in found)
    if not gaps:
        resources_by_skill["portfolio"]=general
        rag_resources=[{"for_skill":"portfolio/interview practice",**resource} for resource in general]
    context={"target_role":job["title"],"skill_gaps":gaps,"already_matched_skills":match["matched_skills"],
             "match_score":match["score"]}
    source=llm.AI_PROVIDER
    message=("This AI-generated plan uses the target role's skill gaps and locally stored learning resources." if llm.AI_PROVIDER == "nvidia" else "This week-by-week plan uses the target role's skill gaps and Pathway's locally stored free learning resources.")
    try:
        raw=llm.roadmap(context,rag_resources)
    except Exception as exc:
        print(f"Local roadmap model unavailable: {type(exc).__name__}")
        raw={"weeks":[]}
        source="local-template"
        message="The AI provider is unavailable; this plan uses the same skill gaps and local free resources with a simple weekly template."

    allowed_skills=gaps if gaps else ["portfolio/interview practice"]
    cleaned=[]
    raw_weeks=raw.get("weeks",[]) if isinstance(raw,dict) else []
    for index,skill in enumerate(allowed_skills,1):
        candidate=next((step for step in raw_weeks if isinstance(step,dict) and step.get("skill")==skill),None)
        allowed_resources=resources_by_skill.get(skill,general)
        allowed_ids={resource["id"] for resource in allowed_resources}
        ids=candidate.get("resource_ids",[]) if candidate else []
        ids=[value for value in ids if isinstance(value,str) and value in allowed_ids]
        goal=candidate.get("goal") if candidate and isinstance(candidate.get("goal"),str) else "Build practical familiarity with this skill."
        tasks=candidate.get("tasks",[]) if candidate else []
        tasks=[task.strip()[:240] for task in tasks if isinstance(task,str) and task.strip()][:4] if isinstance(tasks,list) else []
        if not tasks:
            tasks=[f"Work through the free resource for {skill}.",f"Practice {skill} in a small task related to {job['title']}.","Write down one result or question to review next week."]
        if not ids:
            ids=[allowed_resources[0]["id"]] if allowed_resources else []
        resource_map={resource["id"]:resource for resource in allowed_resources}
        cleaned.append({"week":index,"skill":skill,"goal":goal[:240],"tasks":tasks,
                        "resources":[resource_map[resource_id] for resource_id in ids[:3] if resource_id in resource_map]})
    return {"target_job_id":payload.target_job_id,"target_title":job["title"],"match_score":match["score"],
            "skill_gaps":gaps,"weeks":cleaned,"source":source,"message":message}
