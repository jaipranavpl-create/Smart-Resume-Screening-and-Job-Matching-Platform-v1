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
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any, Iterator

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

try:
    from dotenv import load_dotenv
    _project_root = Path(__file__).resolve().parents[2]
    load_dotenv(_project_root / "backend" / ".env")
    load_dotenv(_project_root / ".env")
except ImportError:
    pass

from . import llm

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "data" / "pathway.db"))).resolve()
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(ROOT / "data" / "uploads"))).resolve()
APP_ENV = os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "development")).strip().lower()
JWT_SECRET = os.getenv("JWT_SECRET", "development-only-change-this-secret-before-deploying")


def jwt_secret_is_strong(value: str) -> bool:
    return len(value.encode("utf-8")) >= 32 and len(set(value)) >= 16 and value not in {
        "development-only-change-this-secret-before-deploying", "replace-with-a-long-random-secret", "changeme",
    }


if APP_ENV in {"prod", "production"} and not jwt_secret_is_strong(JWT_SECRET):
    raise RuntimeError("Production startup requires a strong JWT_SECRET (at least 32 bytes with sufficient character variety).")


COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0").lower() in {"1", "true", "yes"}
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip()
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").lower() in {"1", "true", "yes"}
PUBLIC_APP_URL = os.getenv("PUBLIC_APP_URL", "http://localhost:5173").rstrip("/")
TOKEN_MINUTES = 60
MAX_RESUME_BYTES = 5 * 1024 * 1024
JOB_SYNC_SECONDS = 6 * 60 * 60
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
    "light motor vehicle": "Driving Licence", "running": "Physical Fitness", "sports": "Physical Fitness",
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
})


def canonical_skill(skill: str) -> str:
    key = skill.strip().casefold()
    return SKILL_ALIASES.get(key, next((s for s in SKILLS if s.casefold() == key), skill.strip().title()))


QUALIFICATION_PATTERNS = [
    ("Postgraduate", r"\b(?:mba|m\.?\s?tech|m\.?\s?e\b|m\.?\s?com|m\.?\s?sc|mca|master(?:'s)?(?:\s+degree)?|post[- ]graduate)\b"),
    ("Graduate", r"\b(?:b\.?\s?tech|b\.?\s?e\b|b\.?\s?com|b\.?\s?sc|bca|bba|b\.?\s?a\.?|bachelor(?:'s)?(?:\s+degree)?|degree)\b"),
    ("ITI / Diploma", r"\b(?:iti|i\.t\.i\.?|diploma|polytechnic)\b"),
    ("12th / Higher Secondary", r"\b(?:plus\s?(?:two|2)|\+2|higher secondary|12th|xii|hsc)\b"),
    ("10th / SSLC", r"\b(?:sslc|10th|matriculation)\b"),
]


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
        if "skills_json" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN skills_json TEXT NOT NULL DEFAULT '[]'")
        if "experience" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN experience TEXT NOT NULL DEFAULT ''")
        if "token_version" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
        if "active" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        job_columns={r["name"] for r in db.execute("PRAGMA table_info(jobs)").fetchall()}
        for column, declaration in {
            "expires_at": "TEXT",
            "experience_level": "TEXT NOT NULL DEFAULT ''",
            "work_mode": "TEXT NOT NULL DEFAULT ''",
            "is_government": "INTEGER NOT NULL DEFAULT 0",
            "admin_removed": "INTEGER NOT NULL DEFAULT 0",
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
    bootstrap_admin()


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
    return {"id": row["id"], "email": row["email"], "full_name": row["full_name"], "role": row["role"], "headline": row["headline"], "location": row["location"], "skills": json.loads(row["skills_json"] or "[]"), "experience": row["experience"]}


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


def require_roles(*roles: str):
    def check(user: dict = Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="Your account role cannot perform this action")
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


class StatusInput(BaseModel):
    status: str | None = Field(default=None, pattern="^(applied|review|interview|offer|rejected)$")
    shortlisted: bool | None = None


class AdminUserActiveInput(BaseModel):
    active: bool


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


class ResumeReviewInput(BaseModel):
    target_job_id: str | None = Field(default=None, max_length=200)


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
    advice = [item["suggestion"] for item in quality["checks"] if not item["passed"]]
    advice.extend(issue["reason"] for issue in quality["grammar_issues"][:5])
    return quality["score"], list(dict.fromkeys(advice))[:20]


def resume_sections(text: str) -> list[dict[str, Any]]:
    checks = [
        ("Contact details", r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
        ("Professional summary", r"\b(summary|profile|objective)\b"),
        ("Work experience", r"\b(experience|employment|work history)\b"),
        ("Education", r"\b(education|university|college|degree)\b"),
        ("Skills", r"\b(skills|technologies|competencies)\b"),
    ]
    return [{"name": name, "present": bool(re.search(pattern, text, re.I))} for name, pattern in checks]


SCORE_WEIGHTS = {"sections": 20, "grammar_spelling": 25, "ats_formatting": 20,
                 "skill_match": 20, "quantified_achievements": 15}
SCORE_FORMULA = "Weighted mean of available components: sections 20%, grammar/spelling 25%, ATS formatting 20%, selected-job skill match 20%, quantified achievements 15%. Not-applicable components are excluded and remaining weights are renormalized."


def resume_score_components(text: str, skills: list[str], target_skills: list[str] | None = None,
                            grammar_issues: list[dict[str, str]] | None = None) -> dict[str, Any]:
    grammar_issues = llm.grammar_check(text) if grammar_issues is None else grammar_issues
    sections = resume_sections(text)
    section_score = round(100 * sum(item["present"] for item in sections) / max(len(sections), 1))

    nonempty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    long_lines = sum(len(line) > 180 for line in nonempty_lines)
    table_markers = sum(line.count("|") >= 3 for line in nonempty_lines)
    ats_score = 100
    ats_notes = []
    if len(text.strip()) < 300:
        ats_score -= 30
        ats_notes.append("Extracted text is very short.")
    if nonempty_lines and long_lines / len(nonempty_lines) > 0.25:
        ats_score -= 25
        ats_notes.append("Many lines are unusually long and may be hard for parsers to segment.")
    if table_markers:
        ats_score -= min(30, table_markers * 10)
        ats_notes.append("Table-like text was detected; use simple columns and headings.")
    if not re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", text):
        ats_score -= 20
        ats_notes.append("Contact email was not detected in extracted text.")
    ats_score = max(0, ats_score)

    action_verb = bool(re.search(r"\b(achieved|built|created|delivered|developed|grew|improved|increased|launched|led|managed|reduced|saved|streamlined|trained)\b", text, re.I))
    measurable = bool(re.search(r"(?:\b\d+(?:\.\d+)?\s?(?:%|percent|users?|customers?|clients?|employees?|people|teams?|hours?|days?|weeks?|months?|years?|projects?|orders?|\$|₹|€|£)|(?:\$|₹|€|£)\s?\d[\d,.]*)", text, re.I))
    achievement_score = (35 if action_verb else 0) + (65 if measurable else 0)

    normalized_resume = {canonical_skill(skill).casefold() for skill in skills}
    normalized_target = list(dict.fromkeys(canonical_skill(skill) for skill in (target_skills or []) if skill.strip()))
    matched = sum(skill.casefold() in normalized_resume for skill in normalized_target)
    skill_score = round(100 * matched / len(normalized_target)) if normalized_target else None

    grammar_score = max(0, 100 - min(100, len(grammar_issues) * 12))
    components = [
        {"key":"sections", "name":"Resume sections", "weight":SCORE_WEIGHTS["sections"], "score":section_score,
         "available":True, "details":f"{sum(x['present'] for x in sections)} of {len(sections)} standard sections detected."},
        {"key":"grammar_spelling", "name":"Grammar and spelling", "weight":SCORE_WEIGHTS["grammar_spelling"], "score":grammar_score,
         "available":True, "details":f"{len(grammar_issues)} issue(s); {('LanguageTool local engine' if llm.language_tool_ready() else 'limited local fallback checks')}.", "issue_count":len(grammar_issues)},
        {"key":"ats_formatting", "name":"ATS formatting", "weight":SCORE_WEIGHTS["ats_formatting"], "score":ats_score,
         "available":True, "details":" ".join(ats_notes) if ats_notes else "Readable extracted text, contact details, and simple line structure detected."},
        {"key":"skill_match", "name":"Selected-job skill match", "weight":SCORE_WEIGHTS["skill_match"], "score":skill_score,
         "available":skill_score is not None, "details":f"{matched} of {len(normalized_target)} listed job skills found." if normalized_target else "Select a vacancy to score role-specific skills."},
        {"key":"quantified_achievements", "name":"Quantified achievements", "weight":SCORE_WEIGHTS["quantified_achievements"], "score":achievement_score,
         "available":True, "details":"Action verbs and measurable results are checked separately."},
    ]
    denominator = sum(item["weight"] for item in components if item["available"])
    score = round(sum(item["score"] * item["weight"] for item in components if item["available"]) / max(denominator, 1))
    checks = [
        {"name":item["name"], "passed":bool(item["score"] is not None and item["score"] >= 80),
         "suggestion":item["details"], "score":item["score"], "weight":item["weight"], "available":item["available"]}
        for item in components
    ]
    if not all(section["present"] for section in sections):
        missing_sections = [section["name"] for section in sections if not section["present"]]
        for section in missing_sections:
            checks.append({"name":f"Section: {section}", "passed":False,
                           "suggestion":f"Add a clearly labeled {section} section.", "score":None, "weight":0, "available":True})
    return {"score":score, "score_label":"Pathway resume quality", "score_components":components,
            "score_formula":SCORE_FORMULA, "checks":checks, "grammar_issues":grammar_issues,
            "sections":sections}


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
    model_name = os.getenv("SENTENCE_TRANSFORMER_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    if model_name.strip().lower() in {"", "disabled", "off"}:
        return None, "skill_overlap_fallback"
    if not _sentence_transformer_ready or _model is None:
        return None, "skill_overlap_fallback"
    try:
        from sentence_transformers import util
        embeddings = _model.encode([resume_text[:5000], job_text[:5000]], convert_to_tensor=True, normalize_embeddings=True)
        return float(util.cos_sim(embeddings[0], embeddings[1]).item()), "sentence_transformer"
    except Exception:
        return None, "skill_overlap_fallback"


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


def compute_match(resume_text: str, resume_skills: list[str], job: dict[str, Any]) -> dict[str, Any]:
    job_skills = job.get("skills", [])
    norm_resume = {canonical_skill(s).casefold() for s in resume_skills}
    canonical_jobs = {s: canonical_skill(s) for s in job_skills}
    norm_job = {skill.casefold() for skill in canonical_jobs.values()}
    common = norm_resume & norm_job
    missing = [s for s in job_skills if canonical_skill(s).casefold() not in norm_resume]
    overlap = len(common) / max(len(norm_job), 1)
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
    return {"score": score, "matched_skills": matched, "missing_skills": missing, "method": method,
            "skill_overlap": round(overlap * 100), "semantic_similarity": semantic_score,
            "text_similarity": round(text_similarity * 100) if text_similarity is not None else None,
            "explanation": explanation}


def row_job(row: sqlite3.Row) -> dict[str, Any]:
    job = dict(row)
    job["skills"] = json.loads(job.pop("skills_json", "[]"))
    job["active"] = bool(job.get("active"))
    return job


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


initialize_db()
app = FastAPI(title="Pathway Resume & Job Matching API", version="1.0.0", description="Secure accounts, job aggregation, resume screening, and recruiter application workflows.")
origins = [x.strip() for x in os.getenv("FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["GET","POST","PATCH","DELETE"], allow_headers=["Authorization","Content-Type"])


@app.on_event("startup")
def initialize_nlp_models() -> None:
    load_nlp_models()
    llm.load_language_tool()


@app.on_event("shutdown")
def close_local_language_tool() -> None:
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
            db.execute("INSERT INTO users(id,email,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                       (user_id,email,payload.full_name.strip(),payload.role,hash_password(payload.password),utcnow().isoformat()))
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists") from exc
    user = public_user(row)
    token=make_token(user_id,payload.role)
    response.set_cookie("pathway_session",token,max_age=TOKEN_MINUTES*60,httponly=True,secure=COOKIE_SECURE,samesite="lax",path="/")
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
    with connect() as db:
        db.execute("DELETE FROM login_attempts WHERE attempted_at<?", (stale_before,))
        ip_failures = db.execute("SELECT COUNT(*) FROM login_attempts WHERE ip_key=? AND attempted_at>=?", (ip_key,since)).fetchone()[0]
        account_failures = db.execute("SELECT COUNT(*) FROM login_attempts WHERE account_key=? AND attempted_at>=?", (account_key,since)).fetchone()[0]
        blocked = ip_failures >= LOGIN_MAX_FAILURES_PER_IP or account_failures >= LOGIN_MAX_FAILURES_PER_ACCOUNT
        if not blocked:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            valid = bool(row and row["active"] and verify_password(payload.password,row["password_hash"]))
            if valid:
                db.execute("DELETE FROM login_attempts WHERE account_key=?", (account_key,))
            else:
                db.execute("INSERT INTO login_attempts(id,ip_key,account_key,attempted_at) VALUES(?,?,?,?)",
                    (str(uuid.uuid4()),ip_key,account_key,utcnow().isoformat()))
    if blocked:
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.", headers={"Retry-After": str(LOGIN_RATE_WINDOW_MINUTES * 60)})
    if not valid:
        raise HTTPException(401, "Email or password is incorrect")
    token=make_token(row["id"],row["role"])
    response.set_cookie("pathway_session",token,max_age=TOKEN_MINUTES*60,httponly=True,secure=COOKIE_SECURE,samesite="lax",path="/")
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


@app.post("/api/auth/logout",status_code=204)
def logout(response: Response):
    response.delete_cookie("pathway_session",path="/",httponly=True,secure=COOKIE_SECURE,samesite="lax")


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {"user":user}


@app.patch("/api/profile")
def update_profile(payload: ProfileInput, user: dict = Depends(current_user)):
    email=payload.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email): raise HTTPException(422,"Enter a valid email address")
    with connect() as db:
        try:
            db.execute("UPDATE users SET email=?,full_name=?,headline=?,location=?,skills_json=?,experience=? WHERE id=?",(email,payload.full_name.strip(),payload.headline.strip(),payload.location.strip(),json.dumps(payload.skills),payload.experience,user["id"]))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409,"That email address is already in use") from exc
        row = db.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
    return {"user":public_user(row)}


@app.get("/api/jobs/sources")
def list_sources():
    with connect() as db:
        syncs = {r["source"]:dict(r) for r in db.execute("SELECT * FROM source_sync").fetchall()}
    live_apis=[
        {"id":"arbeitnow","name":"Arbeitnow","coverage":"Europe-focused, includes remote positions","status":syncs.get("arbeitnow",{}).get("synced_at","not synced"),"jobs_seen":syncs.get("arbeitnow",{}).get("jobs_seen",0),"last_error":syncs.get("arbeitnow",{}).get("last_error",""),"attribution_required":True,"notice":"Public API; check provider terms before commercial use."},
        {"id":"arbeitnow_uk","name":"Arbeitnow UK","coverage":"United Kingdom","status":syncs.get("arbeitnow_uk",{}).get("synced_at","not synced"),"jobs_seen":syncs.get("arbeitnow_uk",{}).get("jobs_seen",0),"last_error":syncs.get("arbeitnow_uk",{}).get("last_error",""),"attribution_required":True,"notice":"Public API; check provider terms before commercial use."},
    ]
    live_apis.extend({"id":f"greenhouse:{token}","name":f"{company} (Greenhouse)","coverage":"Public vacancies on this configured employer board","status":syncs.get(f"greenhouse:{token}",{}).get("synced_at","not synced"),"jobs_seen":syncs.get(f"greenhouse:{token}",{}).get("jobs_seen",0),"last_error":syncs.get(f"greenhouse:{token}",{}).get("last_error",""),"attribution_required":True,"notice":"Employer board token configured by the site operator."} for company,token in greenhouse_boards())
    return {"live_apis":live_apis,"india_official_portals":GOVERNMENT_SOURCES,"india_feed_notice":"Official portals are linked directly because no open, documented, consolidated vacancy API was verified. Listings and deadlines must be checked at the issuing authority."}


@app.post("/api/jobs/sync")
def sync_jobs(user: dict = Depends(current_user)):
    results=[]
    providers=[("arbeitnow",sync_arbeitnow),("arbeitnow_uk",lambda:sync_arbeitnow("https://www.arbeitnow.co.uk/api/job-board-api","arbeitnow_uk"))]
    providers.extend((f"greenhouse:{token}",lambda company=company,token=token:sync_greenhouse(company,token)) for company,token in greenhouse_boards())
    for name,fn in providers:
        with connect() as db:
            row=db.execute("SELECT synced_at FROM source_sync WHERE source=?",(name,)).fetchone()
        if row:
            last=datetime.fromisoformat(row["synced_at"])
            if (utcnow()-last).total_seconds()<JOB_SYNC_SECONDS:
                results.append({"source":name,"status":"cached","jobs":0,"synced_at":row["synced_at"]}); continue
        try:
            count=fn(); results.append({"source":name,"status":"ok","jobs":count})
        except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError) as exc:
            with connect() as db:
                db.execute("INSERT INTO source_sync(source,synced_at,jobs_seen,last_error) VALUES(?,?,0,?) ON CONFLICT(source) DO UPDATE SET last_error=excluded.last_error",(name,utcnow().isoformat(),str(exc)[:400]))
            results.append({"source":name,"status":"error","message":str(exc)[:200]})
    return {"providers":results}


@app.get("/api/jobs")
def get_jobs(q: str = Query(default="",max_length=160), country: str = Query(default="",max_length=100), source: str = Query(default="",max_length=50),
             employment_type: str = Query(default="",max_length=60), experience_level: str = Query(default="",max_length=40),
             work_mode: str = Query(default="",max_length=40), government_india: bool = False,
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
    if salary_listed: clauses.append("TRIM(salary) != ''")
    sql="SELECT * FROM jobs WHERE "+" AND ".join(clauses)+" ORDER BY posted_at DESC, created_at DESC LIMIT ? OFFSET ?"
    args.extend([limit,offset])
    with connect() as db:
        db.execute("UPDATE jobs SET active=0 WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=?",(utcnow().isoformat(),))
        rows=db.execute(sql,args).fetchall(); count=db.execute("SELECT COUNT(*) FROM jobs WHERE "+" AND ".join(clauses),args[:-2]).fetchone()[0]
        syncs={r["source"]:r["synced_at"] for r in db.execute("SELECT source,synced_at FROM source_sync").fetchall()}
    return {"items":[row_job(r) for r in rows],"total":count,"limit":limit,"offset":offset,"synced_at":syncs}


def job_expiry(payload: JobInput, posted: str) -> str:
    return expiration_from(posted, payload.expires_at)


@app.post("/api/jobs", status_code=201)
def create_job(payload: JobInput, user: dict = Depends(require_roles("recruiter","admin"))):
    job_id=f"user:{uuid.uuid4()}"; source="user"
    posted=utcnow().isoformat()
    with connect() as db:
        db.execute("INSERT INTO jobs(id,source,source_id,title,company,location,country,employment_type,salary,description,skills_json,apply_url,posted_at,source_credit,owner_id,created_at,expires_at,experience_level,work_mode,is_government) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (job_id,source,job_id,payload.title,payload.company,payload.location,payload.country,payload.employment_type,payload.salary,payload.description,json.dumps(payload.skills),payload.apply_url,posted,"Pathway recruiter listing",user["id"],posted,job_expiry(payload,posted),payload.experience_level,payload.work_mode,int(payload.is_government)))
        row=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    return row_job(row)


@app.patch("/api/jobs/{job_id}")
def edit_job(job_id: str, payload: JobInput, user: dict = Depends(require_roles("recruiter","admin"))):
    with connect() as db:
        row=db.execute("SELECT * FROM jobs WHERE id=? AND active=1",(job_id,)).fetchone()
        if not row: raise HTTPException(404,"Open job not found")
        if user["role"]!="admin" and row["owner_id"]!=user["id"]: raise HTTPException(403,"You can only edit your own jobs")
        expires = job_expiry(payload,row["posted_at"] or utcnow().isoformat()) if payload.expires_at else row["expires_at"]
        db.execute("UPDATE jobs SET title=?,company=?,location=?,country=?,employment_type=?,salary=?,description=?,skills_json=?,apply_url=?,expires_at=?,experience_level=?,work_mode=?,is_government=? WHERE id=?",
          (payload.title,payload.company,payload.location,payload.country,payload.employment_type,payload.salary,payload.description,json.dumps(payload.skills),payload.apply_url,expires,payload.experience_level,payload.work_mode,int(payload.is_government),job_id))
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
    score_details=resume_score_components(text,skills); score,suggestions=resume_advice(text,skills,score_details)
    resume_id=str(uuid.uuid4()); ext=Path(filename).suffix.lower(); UPLOAD_DIR.mkdir(parents=True,exist_ok=True); stored=UPLOAD_DIR/f"{resume_id}{ext}"
    stored.write_bytes(data)
    try:
        with connect() as db:
            db.execute("INSERT INTO resumes(id,user_id,filename,stored_path,extracted_text,skills_json,entities_json,score,suggestions_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (resume_id,user["id"],filename,str(stored),text,json.dumps(skills),json.dumps(entities),score,json.dumps(suggestions),utcnow().isoformat()))
    except Exception:
        stored.unlink(missing_ok=True); raise
    return {"id":resume_id,"filename":filename,"skills":skills,"entities":entities,"qualification":qualification,"sections":score_details["sections"],"strength_score":score,"score_components":score_details["score_components"],"suggestions":suggestions,"extracted_text":text,"extracted_characters":len(text),"created_at":utcnow().isoformat()}


@app.get("/api/resumes/latest")
def latest_resume(user: dict = Depends(require_roles("candidate"))):
    with connect() as db:
        row=db.execute("SELECT * FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()
    if not row: raise HTTPException(404,"Upload a resume to get started")
    entities=json.loads(row["entities_json"])
    qualification=entities.get("qualification") or detect_qualification(row["extracted_text"])
    skills=json.loads(row["skills_json"]); score_details=resume_score_components(row["extracted_text"],skills)
    return {"id":row["id"],"filename":row["filename"],"skills":skills,"entities":entities,"qualification":qualification,"sections":score_details["sections"],"strength_score":score_details["score"],"score_components":score_details["score_components"],"suggestions":json.loads(row["suggestions_json"]),"extracted_text":row["extracted_text"],"created_at":row["created_at"]}


@app.post("/api/resume/review")
def review_resume(payload: ResumeReviewInput, user: dict = Depends(require_roles("candidate"))):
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
        feedback=llm.ollama_review(resume_text,skills=skills,
            target_title=target_job.get("title", ""),target_description=target_job.get("description", ""),
            target_keywords=target_keywords)
        review_source="ollama"
        message="AI feedback was generated by your configured local Ollama model. The review score is calculated by Pathway's rules."
    except Exception as exc:
        print(f"Local resume review unavailable: {type(exc).__name__}")
        feedback={"mistakes":[],"strengths":[],"missing_keywords":[],"improved_summary":""}
        review_source="rules"
        message=f"Ollama is unavailable or timed out ({type(exc).__name__}). Showing rule-based results only."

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
        "score_label":score_details["score_label"],"score_components":score_details["score_components"],"score_formula":score_details["score_formula"],"checks":score_details["checks"],"mistakes":unique_mistakes[:20],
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
        row=db.execute("SELECT id,extracted_text FROM resumes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",(user["id"],)).fetchone()
        if not row: raise HTTPException(404,"Upload a resume before editing parsed details")
        score_details=resume_score_components(row["extracted_text"],skills)
        _,suggestions=resume_advice(row["extracted_text"],skills,score_details)
        db.execute("UPDATE resumes SET skills_json=?,entities_json=?,score=?,suggestions_json=? WHERE id=? AND user_id=?",
            (json.dumps(skills),json.dumps(entities),score_details["score"],json.dumps(suggestions),row["id"],user["id"]))
    return {"skills":skills,"entities":entities,"qualification":qualification,"strength_score":score_details["score"],"score_components":score_details["score_components"],"suggestions":suggestions}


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
    job=row_job(jobrow); result=compute_match(resume["extracted_text"],json.loads(resume["skills_json"]),job)
    result.update({"job_id":job_id,"resume_id":resume["id"]})
    return result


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
        rows=db.execute("SELECT id,email,full_name,role,active,created_at FROM users ORDER BY created_at DESC LIMIT ?",(limit,)).fetchall()
    return [{**dict(row),"active":bool(row["active"])} for row in rows]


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
        rows=db.execute("SELECT id,title,company,source,active,admin_removed,posted_at,created_at FROM jobs ORDER BY created_at DESC LIMIT ?",(limit,)).fetchall()
    return [{**dict(row),"active":bool(row["active"]),"admin_removed":bool(row["admin_removed"])} for row in rows]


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
        answer=llm.ollama_chat_answer(context,history,payload.message.strip())
    except Exception as exc:
        print(f"Local career assistant unavailable: {type(exc).__name__}")
        raise HTTPException(503,"Career assistant is unavailable because local Ollama could not respond. Start Ollama and try again; resume data was not sent to an external service.") from exc
    return {"answer":answer,"target_job_id":payload.target_job_id,"model":llm.OLLAMA_MODEL}


@lru_cache(maxsize=1)
def learning_resource_index() -> dict[str, list[dict[str, str]]]:
    path=Path(__file__).resolve().parent / "resources" / "learning_resources.json"
    payload=json.loads(path.read_text(encoding="utf-8"))
    return {str(skill).casefold(): resources for skill,resources in payload.items() if isinstance(resources,list)}


@app.post("/api/roadmap")
def career_roadmap(payload: RoadmapInput, user: dict = Depends(require_roles("candidate"))):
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
    source="ollama"
    message="This week-by-week plan uses the target role's skill gaps and Pathway's locally stored free learning resources."
    try:
        raw=llm.ollama_roadmap(context,rag_resources)
    except Exception as exc:
        print(f"Local roadmap model unavailable: {type(exc).__name__}")
        raw={"weeks":[]}
        source="local-template"
        message="Ollama is unavailable; this plan uses the same skill gaps and local free resources with a simple weekly template."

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
