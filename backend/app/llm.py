"""Local Ollama resume review and deterministic review checks."""
from __future__ import annotations

import json
import difflib
import ipaddress
import os
import re
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b").strip()
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "").strip()
AI_PROVIDER = os.getenv("AI_PROVIDER", "nvidia" if NVIDIA_API_KEY else "ollama").strip().lower()
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b").strip()
NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
if AI_PROVIDER not in {"ollama", "nvidia"}:
    raise RuntimeError("AI_PROVIDER must be either ollama or nvidia")
LLM_TIMEOUT = max(1, int(os.getenv("LLM_TIMEOUT", "120")))
HEALTH_TIMEOUT = min(5, LLM_TIMEOUT)
LANGUAGETOOL_VERSION = os.getenv("LANGUAGETOOL_VERSION", "6.4").strip()
_language_tool = None
_language_tool_attempted = False
_language_tool_ready = False


def load_language_tool() -> bool:
    """Start a local LanguageTool engine once; never use its public API."""
    global _language_tool, _language_tool_attempted, _language_tool_ready
    if _language_tool_attempted:
        return _language_tool_ready
    _language_tool_attempted = True
    try:
        import language_tool_python
        _language_tool = language_tool_python.LanguageTool(
            "en-US", language_tool_download_version=LANGUAGETOOL_VERSION)
        _language_tool_ready = True
    except Exception as exc:
        _language_tool = None
        _language_tool_ready = False
        print(f"Local LanguageTool unavailable: {type(exc).__name__}")
    return _language_tool_ready


def language_tool_ready() -> bool:
    return _language_tool_ready


# Offline spelling fallback: misspellings that show up often in resumes. Used only when
# LanguageTool is unavailable. Whole-word, case-insensitive matches.
COMMON_MISSPELLINGS = {
    "teh": "the", "recieve": "receive", "recieved": "received", "seperate": "separate",
    "occured": "occurred", "managment": "management", "manger": "manager",
    "experiance": "experience", "experince": "experience", "expereince": "experience",
    "acheive": "achieve", "acheived": "achieved", "acheivement": "achievement",
    "acheivements": "achievements", "responsable": "responsible", "responsiblity": "responsibility",
    "responsibilites": "responsibilities", "succesful": "successful", "successfull": "successful",
    "sucessful": "successful", "developement": "development", "enviroment": "environment",
    "knowlege": "knowledge", "proficent": "proficient", "profficient": "proficient",
    "comunication": "communication", "communcation": "communication", "colaborated": "collaborated",
    "collaberated": "collaborated", "maintainance": "maintenance", "maintenence": "maintenance",
    "implemention": "implementation", "analisys": "analysis", "analysys": "analysis",
    "databse": "database", "langauge": "language", "begining": "beginning", "commited": "committed",
    "excellant": "excellent", "independantly": "independently", "accomodate": "accommodate",
    "definately": "definitely", "goverment": "government", "untill": "until", "wich": "which",
    "proffesional": "professional", "profesional": "professional", "oppurtunity": "opportunity",
    "technicaly": "technically", "efficent": "efficient",
}

# Vague bullet openers and filler words. Reported as suggestions; they do not lower the score.
WEAK_PHRASES = (
    (r"\bworked on\b", "Built", "Weak opener: start with what you built or delivered."),
    (r"\bresponsible for\b", "Owned", "Weak opener: describe the result, not the duty."),
    (r"\bhelped(?: with)?\b", "Supported", "Vague: say what you did yourself and the outcome."),
    (r"\b(?:was )?involved in\b", "Delivered", "Vague: say what you did and the outcome."),
    (r"\bassisted(?: with| in)?\b", "Supported", "Vague: say what you supported and the result."),
    (r"\bduties included\b", "Delivered", "Duty list: lead with achievements instead."),
    (r"\b(?:stuff|things)\b", "the specific system or task", "Vague word: name the system, tool or task."),
)


def weak_phrasing(text: str) -> list[dict[str, str]]:
    """Find vague resume phrasing, with a stronger replacement for each."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for pattern, fix, reason in WEAK_PHRASES:
        for match in re.finditer(pattern, text, re.I):
            original = match.group(0)
            if original.casefold() in seen:
                continue
            seen.add(original.casefold())
            # Match the original's case so a mid-sentence fix stays lowercase.
            first = fix[:1].upper() if original[:1].isupper() else fix[:1].lower()
            better = fix if fix.startswith("the ") else first + fix[1:]
            found.append({"mistake": original, "fix": better, "reason": reason})
    return found[:8]


def grammar_check(text: str) -> list[dict[str, str]]:
    """Return local spelling/grammar matches, or conservative offline checks."""
    issues: list[dict[str, str]] = []
    if _language_tool_ready and _language_tool is not None:
        try:
            for match in _language_tool.check(text[:100_000])[:40]:
                offset = int(getattr(match, "offset", -1))
                length = int(getattr(match, "errorLength", 0))
                original = text[offset:offset + length] if offset >= 0 else ""
                replacements = getattr(match, "replacements", []) or []
                fix = str(replacements[0]) if replacements else ""
                if original and fix and original.casefold() != fix.casefold():
                    issues.append({"original": original, "fix": fix,
                                   "reason": str(getattr(match, "message", "Spelling or grammar"))[:240],
                                   "source": "LanguageTool"})
        except Exception:
            pass
    if not _language_tool_ready:
        for match in re.finditer(r"\b([A-Za-z]{2,})\s+\1\b", text, re.I):
            issues.append({"original": match.group(0), "fix": match.group(1),
                           "reason": "Repeated word", "source": "Pathway local fallback"})
        for wrong, right in COMMON_MISSPELLINGS.items():
            for match in re.finditer(rf"\b{wrong}\b", text, re.I):
                issues.append({"original": match.group(0), "fix": right,
                               "reason": "Common spelling error", "source": "Pathway local fallback"})
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for issue in issues:
        key = (issue["original"].casefold(), issue["fix"].casefold())
        if key not in seen:
            seen.add(key)
            deduped.append(issue)
    return deduped[:40]


@lru_cache(maxsize=1)
def resume_review_system_prompt() -> str:
    prompt_path = Path(__file__).resolve().parent / "prompts" / "resume_review.txt"
    return prompt_path.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def career_assistant_system_prompt() -> str:
    prompt_path = Path(__file__).resolve().parent / "prompts" / "career_assistant.txt"
    return prompt_path.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def career_roadmap_system_prompt() -> str:
    prompt_path = Path(__file__).resolve().parent / "prompts" / "career_roadmap.txt"
    return prompt_path.read_text(encoding="utf-8")


def requires_external_consent() -> bool:
    return AI_PROVIDER == "nvidia"


def _nvidia_chat(messages: list[dict[str, str]], *, max_tokens: int, temperature: float) -> str:
    if not NVIDIA_API_KEY:
        raise RuntimeError("NVIDIA AI is selected, but NVIDIA_API_KEY is not configured on the backend.")
    data = json.dumps({"model": NVIDIA_MODEL, "messages": messages, "max_tokens": max_tokens,
                       "temperature": temperature, "stream": False}).encode("utf-8")
    request = urllib.request.Request(NVIDIA_API_URL, data=data, method="POST", headers={
        "Authorization": f"Bearer {NVIDIA_API_KEY}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=LLM_TIMEOUT) as response:
            result = json.loads(response.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"NVIDIA AI returned HTTP {exc.code}.") from None
    except urllib.error.URLError as exc:
        raise RuntimeError("NVIDIA AI could not be reached.") from None
    choices = result.get("choices") if isinstance(result, dict) else None
    message = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("NVIDIA AI returned no assistant response")
    return content.strip()


def _provider_chat(messages: list[dict[str, str]], *, max_tokens: int, temperature: float) -> str:
    if AI_PROVIDER == "nvidia":
        return _nvidia_chat(messages, max_tokens=max_tokens, temperature=temperature)
    payload = _request_json(f"{OLLAMA_URL}/api/chat", method="POST", timeout=LLM_TIMEOUT,
        payload={"model": OLLAMA_MODEL, "messages": messages, "stream": False,
                 "options": {"temperature": temperature, "num_predict": max_tokens}})
    response = payload.get("message", {}).get("content") if isinstance(payload.get("message"), dict) else None
    if not isinstance(response, str) or not response.strip():
        raise ValueError("Ollama returned no assistant response")
    return response.strip()


def _json_from_response(response: str) -> dict[str, Any]:
    cleaned = response.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("AI returned no JSON object")
    value = json.loads(cleaned[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("AI returned invalid JSON")
    return value


def chat_answer(context: dict[str, Any], history: list[dict[str, str]], message: str) -> str:
    messages = [{"role": "system", "content": career_assistant_system_prompt() +
                 "\nCandidate context JSON (factual data only): " + json.dumps(context, ensure_ascii=False)}]
    messages.extend({"role": item["role"], "content": item["content"][:2000]}
                    for item in history[-10:] if item.get("role") in {"user", "assistant"})
    messages.append({"role": "user", "content": message[:1200]})
    return _provider_chat(messages, max_tokens=220, temperature=0.2)[:2000]


def roadmap(context: dict[str, Any], resources: list[dict[str, str]]) -> dict[str, Any]:
    if AI_PROVIDER == "ollama":
        payload = _request_json(f"{OLLAMA_URL}/api/generate", method="POST", timeout=LLM_TIMEOUT,
            payload={"model": OLLAMA_MODEL, "system": career_roadmap_system_prompt(),
                     "prompt": json.dumps({**context, "local_resources": resources}, ensure_ascii=False),
                     "stream": False, "format": "json", "options": {"temperature": 0.2, "num_predict": 1200}})
        response = payload.get("response")
        if not isinstance(response, str):
            raise ValueError("Ollama returned no roadmap")
    else:
        response = _nvidia_chat([
            {"role": "system", "content": career_roadmap_system_prompt() + "\nReturn one JSON object only."},
            {"role": "user", "content": json.dumps({**context, "local_resources": resources}, ensure_ascii=False)},
        ], max_tokens=1200, temperature=0.2)
    result = _json_from_response(response)
    if not isinstance(result.get("weeks"), list):
        raise ValueError("AI returned an invalid roadmap")
    return result


def resume_review(text: str, *, skills: list[str], target_title: str = "", target_description: str = "",
                  target_keywords: list[str] | None = None) -> dict[str, Any]:
    if AI_PROVIDER == "ollama":
        return ollama_review(text, skills=skills, target_title=target_title,
                             target_description=target_description, target_keywords=target_keywords)
    context = {"target_role": target_title[:250], "job_description": target_description[:5000],
               "job_skills": (target_keywords or [])[:80], "resume_skills": skills[:80],
               "resume_text": text[:12000]}
    response = _nvidia_chat([
        {"role": "system", "content": resume_review_system_prompt()},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ], max_tokens=1800, temperature=0.2)
    return _normalize_llm_review(_json_from_response(response), resume_text=text,
                                 target_keywords=target_keywords)


@lru_cache(maxsize=1)
def tailor_resume_system_prompt() -> str:
    return (Path(__file__).resolve().parent / "prompts" / "tailor_resume.txt").read_text(encoding="utf-8")


def tailor_rewrites(lines: list[str], *, job_title: str, job_description: str, job_skills: list[str],
                    resume_skills: list[str]) -> list[dict[str, Any]]:
    """Ask the model to rewrite resume lines for one job. Returns raw {index, rewrite, why} items;
    the caller must still check them against the resume, because small models invent facts."""
    context = {"job_title": job_title[:250], "job_description": job_description[:3000],
               "job_skills": job_skills[:40], "resume_skills": resume_skills[:60],
               "lines": [line[:400] for line in lines[:6]]}
    if AI_PROVIDER == "ollama":
        payload = _request_json(f"{OLLAMA_URL}/api/generate", method="POST", timeout=LLM_TIMEOUT,
            payload={"model": OLLAMA_MODEL, "system": tailor_resume_system_prompt(),
                     "prompt": json.dumps(context, ensure_ascii=False), "stream": False, "format": "json",
                     "options": {"temperature": 0.2, "num_predict": 700}})
        response = payload.get("response")
        if not isinstance(response, str):
            raise ValueError("Ollama returned no rewrites")
        value = json.loads(response)
    else:
        value = _json_from_response(_nvidia_chat([
            {"role": "system", "content": tailor_resume_system_prompt()},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ], max_tokens=700, temperature=0.2))
    items = value.get("rewrites") if isinstance(value, dict) else None
    if not isinstance(items, list):
        raise ValueError("AI returned no rewrites list")
    clean = []
    for item in items[:6]:
        if not isinstance(item, dict):
            continue
        index, rewrite = item.get("index"), item.get("rewrite")
        if isinstance(index, int) and 0 <= index < len(context["lines"]) and isinstance(rewrite, str) and rewrite.strip():
            why = item.get("why") if isinstance(item.get("why"), str) else ""
            clean.append({"index": index, "rewrite": rewrite.strip()[:400], "why": why.strip()[:160]})
    return clean


@lru_cache(maxsize=1)
def cover_letter_system_prompt() -> str:
    return (Path(__file__).resolve().parent / "prompts" / "cover_letter.txt").read_text(encoding="utf-8")


def polish_cover_letter(draft: str, *, name: str, job_title: str, company: str, job_description: str,
                        resume_skills: list[str], lines: list[str]) -> str:
    """Ask the model to improve a fact-only cover letter draft. The caller must check the result
    against the resume, because small models add skills and numbers that are not there."""
    context = {"job_title": job_title[:250], "company": company[:200], "job_description": job_description[:2500],
               "candidate_name": name[:120], "resume_skills": resume_skills[:60],
               "resume_lines": [line[:400] for line in lines[:5]], "draft": draft[:4000]}
    if AI_PROVIDER == "ollama":
        payload = _request_json(f"{OLLAMA_URL}/api/generate", method="POST", timeout=LLM_TIMEOUT,
            payload={"model": OLLAMA_MODEL, "system": cover_letter_system_prompt(),
                     "prompt": json.dumps(context, ensure_ascii=False), "stream": False, "format": "json",
                     "options": {"temperature": 0.3, "num_predict": 700}})
        response = payload.get("response")
        if not isinstance(response, str):
            raise ValueError("Ollama returned no letter")
        value = json.loads(response)
    else:
        value = _json_from_response(_nvidia_chat([
            {"role": "system", "content": cover_letter_system_prompt()},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ], max_tokens=700, temperature=0.3))
    letter = value.get("letter") if isinstance(value, dict) else None
    if not isinstance(letter, str) or not letter.strip():
        raise ValueError("AI returned no letter")
    return letter.strip()[:4000]


def _request_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
                  timeout: int = HEALTH_TIMEOUT) -> dict[str, Any]:
    _require_local_ollama(url)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method,
        headers={"Accept": "application/json", **({"Content-Type": "application/json"} if data else {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read(2_000_000).decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("Ollama returned an unexpected response")
    return result


def _require_local_ollama(url: str) -> None:
    host = (urlsplit(url).hostname or "").casefold()
    try:
        local = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if not local:
        raise RuntimeError("Pathway only sends resume data to a local Ollama service.")


def health() -> dict[str, Any]:
    if AI_PROVIDER == "nvidia":
        configured = bool(NVIDIA_API_KEY)
        return {"provider": "nvidia", "model": NVIDIA_MODEL, "remote": True,
                "configured": configured, "message": "NVIDIA API key is configured" if configured else "NVIDIA_API_KEY is not configured on the backend."}
    try:
        _require_local_ollama(OLLAMA_URL)
        payload = _request_json(f"{OLLAMA_URL}/api/tags")
        models = payload.get("models", [])
        installed = any(isinstance(model, dict) and model.get("name", "").split(":")[0] == OLLAMA_MODEL.split(":")[0]
                        and model.get("name", "") == OLLAMA_MODEL for model in models)
        return {"provider": "ollama", "model": OLLAMA_MODEL, "remote": False, "reachable": True, "model_installed": installed,
                "message": "Model is ready" if installed else f"Ollama is reachable, but {OLLAMA_MODEL} is not installed."}
    except Exception as exc:
        return {"provider": "ollama", "model": OLLAMA_MODEL, "remote": False, "reachable": False, "model_installed": False,
                "message": f"Ollama is unavailable ({type(exc).__name__}). Start Ollama and try again."}


def close_language_tool() -> None:
    global _language_tool, _language_tool_ready
    if _language_tool is not None:
        try:
            _language_tool.close()
        except Exception:
            pass
    _language_tool = None
    _language_tool_ready = False


def rule_based_review(text: str, skills: list[str], target_keywords: list[str] | None = None) -> dict[str, Any]:
    """Run reproducible format, content, and conservative writing checks."""
    checks = [
        ("Contact email", bool(re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", text)), 10,
         "Add a clear email address to your contact details."),
        ("Contact phone", bool(re.search(r"\+?\d[\d ()-]{7,}\d", text)), 8,
         "Add a phone number with country code to your contact details."),
        ("Professional summary", bool(re.search(r"\b(summary|profile|objective)\b", text, re.I)), 10,
         "Add a short summary tailored to the roles you want."),
        ("Work experience", bool(re.search(r"\b(experience|employment|work history)\b", text, re.I)), 14,
         "Add a clearly labeled experience section, or relevant projects if you are new to work."),
        ("Education", bool(re.search(r"\b(education|university|college|degree|sslc|diploma)\b", text, re.I)), 12,
         "List your education, qualification, institution, and dates."),
        ("Skills", bool(re.search(r"\b(skills|competencies|expertise|technologies)\b", text, re.I)) or bool(skills), 12,
         "Add a clearly labeled skills section with role-relevant skills."),
        ("Measurable results", bool(re.search(r"\b\d+\s?%|\b(?:increased|reduced|improved|saved|grew|delivered)\b", text, re.I)), 16,
         "Add specific outcomes or numbers where you can support them."),
        ("Readable length", len(text.strip()) >= 500, 8,
         "Add concise detail about relevant work, projects, education, and results."),
        ("Role keywords", not target_keywords or any(keyword.casefold() in text.casefold() for keyword in target_keywords), 10,
         "Review the target role's requirements and include relevant skills you can demonstrate."),
    ]
    checks_result = [{"name": name, "passed": passed, "weight": weight, "suggestion": suggestion}
                     for name, passed, weight, suggestion in checks]
    score = round(sum(weight for _, passed, weight, _ in checks if passed))
    mistakes: list[dict[str, str]] = []
    for match in re.finditer(r"\b([A-Za-z]{2,})\s+\1\b", text, re.I):
        mistakes.append({"mistake": match.group(0), "fix": match.group(1), "reason": "Repeated word"})
    first_person = re.search(r"(?m)^\s*(i\s+(?:am|have|worked|led|managed|built|created)\b)", text)
    if first_person:
        original = first_person.group(1)
        mistakes.append({"mistake": original, "fix": "I" + original[1:], "reason": "Capitalization"})
    mistakes.extend(weak_phrasing(text))
    references = re.search(r"references available upon request|references upon request", text, re.I)
    if references:
        mistakes.append({"mistake": references.group(0), "fix": "Remove this phrase and use the space for relevant achievements or skills.", "reason": "Low-value content"})
    missing = [keyword for keyword in (target_keywords or []) if keyword.casefold() not in text.casefold()]
    strengths = []
    if checks_result[0]["passed"]:
        strengths.append("Contact email is present.")
    if skills:
        strengths.append(f"The resume identifies {len(skills)} skills from Pathway's skill list.")
    if re.search(r"\b\d+\s?%|\b(?:increased|reduced|improved|saved|grew|delivered)\b", text, re.I):
        strengths.append("The resume includes at least one outcome or measurable result signal.")
    if not strengths:
        strengths.append("The resume text was readable and could be reviewed.")
    return {"score": score, "checks": checks_result, "mistakes": mistakes,
            "strengths": strengths, "missing_keywords": missing,
            "improved_summary": "", "score_label": "Rule-based resume review"}


def _clean_string_list(value: Any, *, limit: int = 12, item_length: int = 500) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip()[:item_length] for item in value if isinstance(item, str) and item.strip()][:limit]


def _meaningfully_different(original: str, fix: str) -> bool:
    original_normalized = re.sub(r"\W+", " ", original.casefold()).strip()
    fix_normalized = re.sub(r"\W+", " ", fix.casefold()).strip()
    if not fix_normalized or original_normalized == fix_normalized:
        return False
    similarity = difflib.SequenceMatcher(None, original_normalized, fix_normalized).ratio()
    # Allow short spelling corrections, but drop cosmetic/no-op edits and near
    # copies of longer sentence suggestions.
    return similarity < (0.94 if len(original_normalized) > 24 else 0.98)


def _normalize_llm_review(value: dict[str, Any], *, resume_text: str,
                          target_keywords: list[str] | None = None) -> dict[str, Any]:
    mistakes = []
    for item in value.get("mistakes", []) if isinstance(value.get("mistakes", []), list) else []:
        if not isinstance(item, dict):
            continue
        original = item.get("original") or item.get("mistake") or item.get("issue")
        fix = item.get("fix") or item.get("correction")
        if not isinstance(original, str) or not isinstance(fix, str):
            continue
        original, fix = original.strip(), fix.strip()
        if not original or not fix or original not in resume_text or not _meaningfully_different(original, fix):
            continue
        mistakes.append({"original": original[:500], "fix": fix[:500],
                         "reason": str(item.get("reason", "Writing suggestion"))[:240],
                         "source": "Ollama"})
    allowed_keywords = {keyword.casefold(): keyword for keyword in (target_keywords or [])}
    missing_keywords = []
    for keyword in _clean_string_list(value.get("missing_keywords"), limit=20, item_length=120):
        canonical = allowed_keywords.get(keyword.casefold())
        if canonical and canonical not in missing_keywords:
            missing_keywords.append(canonical)
    return {"mistakes": mistakes[:15],
            "strengths": _clean_string_list(value.get("strengths")),
            "missing_keywords": missing_keywords,
            "improved_summary": str(value.get("improved_summary", "")).strip()[:1200]}


def ollama_review(text: str, *, skills: list[str], target_title: str = "", target_description: str = "",
                  target_keywords: list[str] | None = None) -> dict[str, Any]:
    """Request structured writing feedback; never trust an LLM-provided score."""
    context = {"target_role": target_title[:250], "job_description": target_description[:5000],
               "job_skills": (target_keywords or [])[:80], "resume_skills": skills[:80],
               "resume_text": text[:12000]}
    payload = _request_json(f"{OLLAMA_URL}/api/generate", method="POST", timeout=LLM_TIMEOUT,
        payload={"model": OLLAMA_MODEL, "system": resume_review_system_prompt(),
                 "prompt": json.dumps(context, ensure_ascii=False), "stream": False, "format": "json",
                   "options": {"temperature": 0.2, "num_predict": 1800}})
    response = payload.get("response")
    if not isinstance(response, str):
        raise ValueError("Ollama returned no review content")
    return _normalize_llm_review(json.loads(response), resume_text=text,
                                 target_keywords=target_keywords)

