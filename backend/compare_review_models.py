"""Compare two installed local Ollama review models on the same resume file."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import llm
from backend.app.main import extract_resume, extract_skills


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resume", type=Path, help="Local PDF, DOCX, or TXT resume")
    parser.add_argument("--model-a", default="llama3.2:3b")
    parser.add_argument("--model-b", default="qwen2.5:3b")
    parser.add_argument("--job-title", default="")
    parser.add_argument("--job-skills", default="", help="Comma-separated explicit skills from the target job")
    args = parser.parse_args()

    host = (urlsplit(llm.OLLAMA_URL).hostname or "").casefold()
    if host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing to send resume data to a non-local Ollama URL.")
    if not args.resume.is_file():
        raise SystemExit("Resume file was not found.")
    text = extract_resume(args.resume.name, args.resume.read_bytes())
    skills = extract_skills(text)
    target_skills = [item.strip() for item in args.job_skills.split(",") if item.strip()]
    results = []
    for model_name in (args.model_a, args.model_b):
        llm.OLLAMA_MODEL = model_name
        status = llm.health()
        if not status["reachable"] or not status["model_installed"]:
            results.append({"model": model_name, "error": status["message"]})
            continue
        try:
            review = llm.ollama_review(text, skills=skills, target_title=args.job_title,
                                       target_keywords=target_skills)
            results.append({"model": model_name, **review})
        except Exception as exc:
            results.append({"model": model_name, "error": type(exc).__name__})
    print(json.dumps({"comparison": results}, ensure_ascii=False, indent=2))
    return int(any("error" in result for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
