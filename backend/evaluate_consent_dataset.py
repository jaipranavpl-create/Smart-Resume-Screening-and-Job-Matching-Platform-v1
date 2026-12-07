"""Evaluate rankings against a reviewed and consented JSONL resume/job set."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import Any

from backend.app.main import compute_match, extract_skills


def dcg(relevances: list[int]) -> float:
    import math
    return sum((2**rel-1)/math.log2(index+2) for index,rel in enumerate(relevances))


def evaluate(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not 30 <= len(records) <= 50:
        raise ValueError(f"Expected 30–50 resume records; received {len(records)}.")
    precision: list[float] = []
    recall: list[float] = []
    ndcg: list[float] = []
    extraction: list[float] = []
    pair_count = 0
    for index, record in enumerate(records, start=1):
        if record.get("consent") is not True:
            raise ValueError(f"Record {index} is missing consent=true; no resumes were evaluated.")
        text = str(record.get("resume_text") or "")
        jobs = record.get("jobs")
        if len(text.strip()) < 40 or not isinstance(jobs, list) or len(jobs) < 2:
            raise ValueError(f"Record {index} must include readable resume_text and at least two jobs.")
        if not any(job.get("relevant") is True for job in jobs):
            raise ValueError(f"Record {index} needs at least one job labeled relevant=true.")
        pair_count += len(jobs)
        skills = extract_skills(text)
        ranked = []
        for job in jobs:
            required = {str(skill).casefold() for skill in job.get("skills", [])}
            match = compute_match(text, skills, job)
            ranked.append((match["score"], int(job.get("relevant") is True)))
        ranked.sort(key=lambda row: row[0], reverse=True)
        top = ranked[:3]
        precision.append(sum(rel for _,rel in top)/max(len(top),1))
        relevant_total=sum(rel for _,rel in ranked)
        recall.append(sum(rel for _,rel in top)/max(relevant_total,1))
        ideal=sorted((rel for _,rel in ranked),reverse=True)[:5]
        actual=[rel for _,rel in ranked[:5]]
        ndcg.append(dcg(actual)/max(dcg(ideal),1e-9))
        skill_truth={str(skill).casefold() for job in jobs for skill in job.get("skills", [])
                     if str(skill).casefold() in text.casefold()}
        predicted={skill.casefold() for skill in skills}
        extraction.append(len(skill_truth & predicted)/max(len(skill_truth),1))
    return {
        "dataset":"reviewed consented records; report only aggregate metrics",
        "resume_count":len(records),
        "job_description_count":sum(len(record["jobs"]) for record in records),
        "resume_job_pairs":pair_count,
        "skill_extraction_recall":round(mean(extraction),4),
        "precision_at_3":round(mean(precision),4),
        "recall_at_3":round(mean(recall),4),
        "ndcg_at_5":round(mean(ndcg),4),
        "note":"Review label quality, job/resume balance, and model/fallback method before interpreting these values.",
    }


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path,help="JSONL file with 30–50 consented resume records")
    args=parser.parse_args()
    records=[]
    with args.dataset.open(encoding="utf-8") as stream:
        for line_number,line in enumerate(stream,1):
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise SystemExit(f"Invalid JSON on line {line_number}: {exc.msg}") from exc
    try:
        print(json.dumps(evaluate(records),indent=2))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
