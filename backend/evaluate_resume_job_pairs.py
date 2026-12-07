"""Evaluate locally labeled resume-job relevance pairs with three matching methods."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_INPUT = ROOT / "backend" / "resume_job_pairs.csv"
DEFAULT_OUTPUT = ROOT / "backend" / "evaluation_results" / "resume_job_pairs_metrics.csv"
K = 3


def _dcg(values: list[int]) -> float:
    return sum((2**grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(values))


def _metrics(groups: dict[str, list[dict]], score_key: str) -> dict[str, float | int]:
    precisions, recalls, ndcgs = [], [], []
    for pairs in groups.values():
        ranked = sorted(pairs, key=lambda row: row[score_key], reverse=True)
        top = ranked[:K]
        relevant = sum(row["relevance"] > 0 for row in pairs)
        found = sum(row["relevance"] > 0 for row in top)
        precisions.append(found / min(K, len(pairs)))
        recalls.append(found / relevant if relevant else 0.0)
        ideal = sorted((row["relevance"] for row in pairs), reverse=True)[:K]
        dcg = _dcg([row["relevance"] for row in top])
        idcg = _dcg(ideal)
        ndcgs.append(dcg / idcg if idcg else 0.0)
    return {"precision_at_3": sum(precisions) / len(precisions),
            "recall_at_3": sum(recalls) / len(recalls),
            "ndcg_at_3": sum(ndcgs) / len(ndcgs), "resume_groups": len(groups)}


def evaluate(input_csv: Path = DEFAULT_INPUT, output_csv: Path = DEFAULT_OUTPUT) -> list[dict]:
    from backend.app import main as pathway
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    import numpy as np

    if not input_csv.is_file():
        raise FileNotFoundError("Create backend/resume_job_pairs.csv from the template and label its rows first.")
    with input_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    required = {"resume_id", "job_id", "resume_text", "job_title", "job_description", "job_skills", "relevance"}
    if not rows or not required.issubset(rows[0]):
        raise ValueError("Pair CSV must contain every column from resume_job_pairs_template.csv.")
    data = []
    for row in rows:
        resume_id, job_id = row["resume_id"].strip(), row["job_id"].strip()
        resume_text = row["resume_text"].strip()
        if not resume_id or not job_id or not resume_text:
            raise ValueError("resume_id, job_id, and resume_text are required for every row.")
        try:
            relevance = int(row["relevance"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Relevance must be a non-negative integer (0 irrelevant, higher is more relevant).") from exc
        if relevance < 0:
            raise ValueError("Relevance must not be negative.")
        skills = [item.strip() for item in re.split(r"[;,|]", row["job_skills"] or "") if item.strip()]
        data.append({**row, "resume_id": resume_id, "job_id": job_id, "resume_text": resume_text,
                     "relevance": relevance, "skills": skills})
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in data:
        groups[row["resume_id"]].append(row)
    if not any(row["relevance"] > 0 for row in data):
        raise ValueError("At least one job must have relevance greater than zero.")

    # TF-IDF corpus is formed per resume query so job scores compare only to that resume.
    for group in groups.values():
        resume = group[0]["resume_text"]
        corpus = [resume] + [" ".join((row["job_title"], row["job_description"], " ".join(row["skills"]))) for row in group]
        try:
            matrix = TfidfVectorizer(ngram_range=(1, 2), stop_words="english").fit_transform(corpus)
            for i, row in enumerate(group, 1):
                row["tfidf_cosine"] = float(cosine_similarity(matrix[0], matrix[i])[0][0])
        except ValueError:
            for row in group:
                row["tfidf_cosine"] = 0.0
        for row in group:
            resume_skills = pathway.extract_skills(resume)
            normalized_resume = {pathway.canonical_skill(skill).casefold() for skill in resume_skills}
            normalized_job = {pathway.canonical_skill(skill).casefold() for skill in row["skills"]}
            row["keyword_overlap"] = len(normalized_resume & normalized_job) / max(1, len(normalized_job))
            job = {"title": row["job_title"], "description": row["job_description"], "skills": row["skills"]}
            row["pathway_match"] = pathway.compute_match(resume, resume_skills, job)["score"] / 100

    pathway.load_nlp_models()
    if pathway._model is None or not pathway._sentence_transformer_ready:
        raise RuntimeError("Cached Sentence-BERT is unavailable; pair evaluation stopped without fallback.")
    pair_texts = []
    offsets = []
    for group in groups.values():
        for row in group:
            offsets.append(row)
            pair_texts.extend([row["resume_text"][:5000],
                               " ".join((row["job_title"], row["job_description"], " ".join(row["skills"])))[:5000]])
    vectors = pathway._model.encode(pair_texts, convert_to_numpy=True, normalize_embeddings=True,
                                    show_progress_bar=False, batch_size=32)
    if len(vectors) != 2 * len(offsets) or not np.isfinite(vectors).all():
        raise RuntimeError("Sentence-BERT returned invalid vectors; refusing an alternative method.")
    for i, row in enumerate(offsets):
        row["sentence_bert_cosine"] = float(np.dot(vectors[2*i], vectors[2*i+1]))

    methods = ["keyword_overlap", "tfidf_cosine", "sentence_bert_cosine", "pathway_match"]
    results = [{"method": method, **_metrics(groups, method)} for method in methods]
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print("Aggregate metrics only; resume text and identifiers are not written to the report.")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        results = evaluate(args.input.resolve(), args.output.resolve())
    except Exception as exc:
        print(f"Pair evaluation stopped ({type(exc).__name__}); no resume content was printed.", file=sys.stderr)
        return 1
    for row in results:
        print(json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
