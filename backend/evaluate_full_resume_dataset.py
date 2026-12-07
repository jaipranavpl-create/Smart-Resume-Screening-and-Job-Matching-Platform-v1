"""Evaluate Pathway on the full local Kaggle dataset, without exporting resume PII."""
from __future__ import annotations

import csv
import json
import os
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# Evaluation must not silently download model weights.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET = ROOT / "data" / "resume-dataset"
OUTPUT = ROOT / "backend" / "evaluation_results" / "resume-dataset"
GROUPS = ROOT / "backend" / "evaluation_category_groups.json"
SEED = 42


def _safe_exception(exc: Exception) -> str:
    return type(exc).__name__


def anonymize(text: str) -> str:
    """Keep resume content local and strip headers and direct contact identifiers."""
    lines = text.splitlines()
    heading = re.compile(r"^\s*(professional\s+)?(summary|profile|objective|experience|employment|work history|education|skills|projects|certifications)\s*:?\s*$", re.I)
    start = next((i for i, line in enumerate(lines) if heading.match(line.strip())), None)
    if start is not None:
        text = "\n".join(lines[start:])
    elif len(lines) > 4:
        text = "\n".join(lines[4:])
    else:
        text = " ".join(" ".join(lines).split()[4:])
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[EMAIL]", text)
    text = re.sub(r"https?://\S+|www\.\S+", "[LINK]", text, flags=re.I)
    text = re.sub(r"(?<!\w)\+?\d[\d() .-]{7,}\d(?!\w)", "[PHONE]", text)
    return text[:4500]


def _write_csv(path: Path, headers: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    cell = lambda value: str(value).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |",
                       *["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]])


def _evaluate_classifier(vectors: Any, labels: list[str], *, seed: int):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
    from sklearn.model_selection import train_test_split

    counts = Counter(labels)
    rare = [label for label, count in counts.items() if count < 2]
    if rare:
        raise ValueError(f"Stratified holdout needs two or more samples per class ({len(rare)} classes too small).")
    indices = list(range(len(labels)))
    train, test = train_test_split(indices, test_size=0.2, random_state=seed, stratify=labels)
    if vectors.shape[0] != len(labels) or not np.isfinite(vectors).all():
        raise RuntimeError("Sentence-BERT returned invalid embeddings; refusing a fallback evaluation.")
    classifier = LogisticRegression(max_iter=3000, class_weight="balanced", random_state=seed)
    classifier.fit(vectors[train], [labels[index] for index in train])
    probabilities = classifier.predict_proba(vectors[test])
    class_names = list(classifier.classes_)
    predictions = [class_names[int(i)] for i in probabilities.argmax(axis=1)]
    actual = [labels[index] for index in test]
    top_indices = np.argsort(probabilities, axis=1)[:, ::-1]
    top3 = [[class_names[int(i)] for i in row[:3]] for row in top_indices]
    ordered = sorted(set(labels), key=str.casefold)
    report = classification_report(actual, predictions, labels=ordered, output_dict=True, zero_division=0)
    matrix = confusion_matrix(actual, predictions, labels=ordered)
    rows = []
    for i, (index, truth, guess) in enumerate(zip(test, actual, predictions)):
        rows.append({"sample_id": f"holdout_{index + 1:04d}", "actual_category": truth,
                     "predicted_category": guess, "top3_categories": " | ".join(top3[i]),
                     "correct_top1": truth == guess, "correct_top3": truth in top3[i]})
    confusion_pairs = Counter()
    for truth, guess in zip(actual, predictions):
        if truth != guess:
            pair = tuple(sorted((truth, guess), key=str.casefold))
            confusion_pairs[pair] += 1
    per_category = [{"category": category, "precision": round(report[category]["precision"], 4),
                     "recall": round(report[category]["recall"], 4), "f1": round(report[category]["f1-score"], 4),
                     "support": int(report[category]["support"])} for category in ordered]
    metrics = {"top1_accuracy": float(accuracy_score(actual, predictions)),
               "top3_accuracy": sum(truth in row for truth, row in zip(actual, top3)) / len(actual),
               "macro_f1": float(f1_score(actual, predictions, labels=ordered, average="macro", zero_division=0)),
               "macro_precision": float(report["macro avg"]["precision"]),
               "macro_recall": float(report["macro avg"]["recall"]),
               "train": len(train), "test": len(test), "labels": ordered,
               "matrix": matrix.tolist(), "per_category": per_category,
               "confused_pairs": [{"category_a": a, "category_b": b, "count": n}
                                  for (a, b), n in confusion_pairs.most_common(5)], "predictions": rows}
    return metrics


def run(dataset: Path = DATASET, output: Path = OUTPUT, seed: int = SEED) -> dict[str, Any]:
    from backend.app import main as pathway
    from backend.app import llm

    if not dataset.is_dir():
        raise FileNotFoundError("Local resume-dataset directory does not exist.")
    records = pathway_dataset_records(dataset)
    print(f"Loaded {len(records)} local labeled rows.", flush=True)
    if not records:
        raise ValueError("No labeled resume rows were found in the local dataset CSV.")

    pathway.load_nlp_models()
    if pathway._model is None or not pathway._sentence_transformer_ready:
        raise RuntimeError("Sentence-BERT is not ready locally; evaluation stopped without downloading or fallback.")

    output.mkdir(parents=True, exist_ok=True)
    texts: list[str] = []
    labels: list[str] = []
    skills_by_record: list[list[str]] = []
    parse_rows: list[dict[str, Any]] = []
    failures: Counter[str] = Counter()
    successful_for_reviews: list[tuple[int, str, str, list[str]]] = []

    for index, record in enumerate(records, 1):
        parsed = ""
        source = "CSV text"
        failure_types: list[str] = []
        if record["text"]:
            try:
                parsed = pathway.extract_resume("resume.txt", record["text"].encode("utf-8"))
            except Exception as exc:
                failure_types.append("CSV-" + _safe_exception(exc))
                failures["CSV-" + _safe_exception(exc)] += 1
        if not parsed and record["pdf"]:
            try:
                file_path = Path(record["pdf"])
                parsed = pathway.extract_resume(file_path.name, file_path.read_bytes())
                source = "PDF"
            except Exception as exc:
                failure_types.append("PDF-" + _safe_exception(exc))
                failures["PDF-" + _safe_exception(exc)] += 1
        if not parsed:
            failures["NoReadableSource"] += 1
            failure_types.append("NoReadableSource")
        found_skills = pathway.extract_skills(parsed) if parsed else []
        skills_by_record.append(found_skills)
        parse_rows.append({"sample_id": f"resume_{index:04d}", "category": record["category"],
                           "parse_success": bool(parsed), "source": source if parsed else "",
                           "failure_types": ";".join(failure_types)})
        if parsed:
            texts.append(parsed)
            labels.append(record["category"])
            successful_for_reviews.append((index, record["category"], parsed, found_skills))
        if index % 250 == 0:
            print(f"Extracted {index}/{len(records)} rows.", flush=True)

    if len(texts) != len(records):
        # Keep the labeled classifier set explicit; extraction failures are excluded and counted.
        pass
    if len(set(labels)) < 2:
        raise ValueError("At least two categories parsed successfully; classifier cannot be trained.")

    print(f"Parsing complete: {sum(row['parse_success'] for row in parse_rows)}/{len(parse_rows)} readable.", flush=True)
    vectors = pathway._model.encode(texts, convert_to_numpy=True, show_progress_bar=False,
                                    batch_size=32, normalize_embeddings=True)
    if vectors.shape[0] != len(texts):
        raise RuntimeError("Sentence-BERT embedding count mismatch; refusing a fallback evaluation.")
    base = _evaluate_classifier(vectors, labels, seed=seed)
    category_map = json.loads(GROUPS.read_text(encoding="utf-8"))
    lookup = {category.casefold(): group for group, values in category_map.items() for category in values}
    unknown = sorted({label for label in labels if label.casefold() not in lookup})
    if unknown:
        raise ValueError(f"Edit evaluation_category_groups.json to map all {len(unknown)} dataset categories.")
    merged = [lookup[label.casefold()] for label in labels]
    if not 6 <= len(set(merged)) <= 8:
        raise ValueError("The broader category map must contain 6–8 populated groups.")
    broad = _evaluate_classifier(vectors, merged, seed=seed)
    print("Both stratified classifiers completed.", flush=True)

    # Hand-audit skills from 30 shuffled, anonymized row IDs.
    audit_indices = list(range(len(records)))
    random.Random(seed + 1).shuffle(audit_indices)
    skill_rows = [{"sample_id": f"resume_{i + 1:04d}", "category": records[i]["category"],
                   "extracted_skills": "; ".join(skills_by_record[i]), "skill_count": len(skills_by_record[i])}
                  for i in audit_indices[:min(30, len(records))]]
    _write_csv(output / "manual_skill_audit.csv", ["sample_id", "category", "extracted_skills", "skill_count"], skill_rows)
    _write_csv(output / "parsing_results.csv", ["sample_id", "category", "parse_success", "source", "failure_types"], parse_rows)
    _write_csv(output / "classification_predictions.csv",
               ["sample_id", "actual_category", "predicted_category", "top3_categories", "correct_top1", "correct_top3"],
               base["predictions"])
    _write_csv(output / "broad_classification_predictions.csv",
               ["sample_id", "actual_category", "predicted_category", "top3_categories", "correct_top1", "correct_top3"],
               broad["predictions"])

    # Require the configured Ollama model to be available on loopback. Never print resume text.
    ollama = llm.health()
    if not (ollama.get("reachable") and ollama.get("model_installed")):
        raise RuntimeError("Configured local Ollama/model is unavailable; review evaluation did not run.")
    reviews: list[dict[str, Any]] = []
    review_attempts = 0
    for index, category, raw_text, raw_skills in successful_for_reviews:
        if len(reviews) >= 10:
            break
        review_attempts += 1
        safe_text = anonymize(raw_text)
        safe_skills = pathway.extract_skills(safe_text)
        # The score and rules are computed locally; Ollama produces only feedback JSON.
        score = pathway.resume_score_components(safe_text, safe_skills, None)
        result = None
        failure = ""
        for attempt in range(2):
            try:
                result = llm.ollama_review(safe_text if attempt == 0 else safe_text[:2500],
                                           skills=safe_skills, target_keywords=[])
                break
            except Exception as exc:
                failure = _safe_exception(exc)
        mistakes = result.get("mistakes", []) if result else []
        suggestions = [f"{item.get('original','')} → {item.get('fix','')} ({item.get('reason','Writing suggestion')})"
                       for item in mistakes]
        if result:
            suggestions.extend(result.get("strengths", []))
        if result:
            reviews.append({"sample_id": f"resume_{index:04d}", "category": category,
                            "score": score["score"],
                            "mistakes": json.dumps(mistakes, ensure_ascii=False),
                            "suggestions": " || ".join(suggestions),
                            "review_model": llm.OLLAMA_MODEL,
                            "review_status": "completed"})
            print(f"Completed local Ollama reviews: {len(reviews)}/10.", flush=True)
        else:
            print(f"Skipped one malformed/unavailable model response ({review_attempts} attempts so far).", flush=True)
    if len(reviews) < 10:
        raise RuntimeError(f"Only {len(reviews)} of 10 required local Ollama reviews completed.")
    _write_csv(output / "resume_reviews.csv",
               ["sample_id", "category", "score", "mistakes", "suggestions", "review_model", "review_status"], reviews)

    def write_classifier_files(prefix: str, result: dict[str, Any]) -> list[str]:
        metrics = [{"category": row["category"], "precision": row["precision"], "recall": row["recall"],
                    "f1": row["f1"], "support": row["support"]} for row in result["per_category"]]
        matrix_rows = [[label, *result["matrix"][i]] for i, label in enumerate(result["labels"])]
        _write_csv(output / f"{prefix}_metrics.csv", ["category", "precision", "recall", "f1", "support"], metrics)
        _write_csv(output / f"{prefix}_confusion_matrix.csv", ["actual_category", *result["labels"]],
                   [{"actual_category": result["labels"][i], **dict(zip(result["labels"], result["matrix"][i]))}
                    for i in range(len(result["labels"]))])
        return ["| " + " | ".join(map(str, row)) + " |" for row in matrix_rows]

    write_classifier_files("classification", base)
    write_classifier_files("broad_classification", broad)
    parse_success = sum(row["parse_success"] for row in parse_rows)

    def section(title: str, result: dict[str, Any]) -> str:
        matrix = [[label, *result["matrix"][i]] for i, label in enumerate(result["labels"])]
        cats = [[row["category"], row["precision"], row["recall"], row["f1"], row["support"]]
                for row in result["per_category"]]
        confusion = [[x["category_a"], x["category_b"], x["count"]] for x in result["confused_pairs"]]
        pairs_table = _table(["Category A", "Category B", "Confusions"], confusion or [["None", "None", 0]])
        return f"""## {title}

- Top-1 accuracy: {result['top1_accuracy']:.4f}
- Top-3 accuracy: {result['top3_accuracy']:.4f}
- Macro F1: {result['macro_f1']:.4f}
- Stratified split: {result['train']} train / {result['test']} test (80/20), fixed seed {seed}

### Per-category metrics

{_table(['Category','Precision','Recall','F1','Support'], cats)}

### Confusion matrix

Rows are actual categories and columns are predicted categories.

{_table(['Actual / Predicted', *result['labels']], matrix)}

### Most confused pairs

{pairs_table}
"""

    failures = [[kind, count] for kind, count in Counter(failures).most_common(10)]
    report = f"""# Pathway Full Kaggle Resume Dataset Evaluation

## Parsing

- Labeled rows loaded: {len(records)}
- Parsing successes: {parse_success}/{len(records)} ({parse_success / len(records):.2%})
- Failure types count failed CSV/PDF extraction attempts, not personal content. CSV text is tried first; PDF is used when CSV text is missing or unreadable.
- Sentence-BERT: `{pathway.SENTENCE_TRANSFORMER_MODEL if hasattr(pathway, 'SENTENCE_TRANSFORMER_MODEL') else 'configured cached model'}`; readiness required; offline mode enabled; no fallback accepted.

## Copyable summary table

| Evaluation | Groups | Top-1 accuracy | Top-3 accuracy | Macro F1 |
| --- | ---: | ---: | ---: | ---: |
| Original categories | {len(base['labels'])} | {base['top1_accuracy']:.4f} | {base['top3_accuracy']:.4f} | {base['macro_f1']:.4f} |
| Merged categories | {len(broad['labels'])} | {broad['top1_accuracy']:.4f} | {broad['top3_accuracy']:.4f} | {broad['macro_f1']:.4f} |

## Original categories

{section('24 original categories', base)}

## Broader categories

The editable mapping is `backend/evaluation_category_groups.json`.

{section(f"{len(set(merged))} merged groups", broad)}

## Parsing failure types

{_table(['Failure type','Count'], failures or [['None',0]])}

## Local anonymized artifacts

- `manual_skill_audit.csv`: extracted skills for 30 shuffled resumes, for manual precision/recall review.
- `resume_reviews.csv`: 10 completed local Ollama reviews after contact/header redaction; score is computed in Pathway. Failed/malformed responses are skipped and replaced by later anonymous rows, without printing resume content.
- `classification_predictions.csv` and `broad_classification_predictions.csv`: anonymous held-out labels only.
- No source file paths, resume text, email, phone, or names are written. All model calls use the local Sentence-BERT cache and loopback Ollama.

Category classification measures the Kaggle dataset's resume-category labels, not resume-job fit, hiring outcomes, or qualification eligibility.
"""
    (output / "evaluation_report.md").write_text(report, encoding="utf-8")
    # Tracked report contains only aggregate metrics and methodology.
    (ROOT / "backend" / "evaluation_report.md").write_text(report, encoding="utf-8")
    return {"dataset_rows": len(records), "parsed": parse_success,
            "parse_rate": round(parse_success / len(records), 4),
            "top1_accuracy": round(base["top1_accuracy"], 4),
            "top3_accuracy": round(base["top3_accuracy"], 4),
            "macro_f1": round(base["macro_f1"], 4),
            "broad_top1_accuracy": round(broad["top1_accuracy"], 4),
            "broad_top3_accuracy": round(broad["top3_accuracy"], 4),
            "broad_macro_f1": round(broad["macro_f1"], 4), "reviewed": len(reviews),
            "output": str(output)}


def pathway_dataset_records(dataset: Path) -> list[dict[str, str]]:
    import html
    from collections import defaultdict
    csv_path = next((p for p in sorted(dataset.rglob("*.csv")) if _has_resume_headers(p)), None)
    if not csv_path:
        raise FileNotFoundError("No CSV with Category and resume text columns was found locally.")
    pdfs: dict[str, list[Path]] = defaultdict(list)
    for path in dataset.rglob("*.pdf"):
        pdfs[path.stem.casefold()].append(path)
    out = []
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            category = str(row.get("Category", row.get("category", ""))).strip()
            raw = str(row.get("Resume_str", row.get("resume_text", ""))).strip()
            if not raw:
                raw = str(row.get("Resume_html", row.get("resume_html", "")))
            raw = html.unescape(raw)
            raw = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
            raw = re.sub(r"(?i)<br\s*/?>|</(?:p|div|h[1-6]|li|tr)>|<(?:p|div|h[1-6]|li|tr)\b[^>]*>", "\n", raw)
            raw = re.sub(r"(?s)<[^>]+>", " ", raw)
            raw = re.sub(r"[ \t\f\v]+", " ", raw)
            raw = re.sub(r"\n\s*\n+", "\n", raw).strip()
            if not category:
                continue
            ident = str(row.get("ID", row.get("Resume_ID", row.get("filename", "")))).strip()
            matches = pdfs.get(Path(ident).stem.casefold(), []) if ident else []
            pdf = matches[0] if len(matches) == 1 else None
            if matches and len(matches) > 1:
                pdf = next((p for p in matches if category.casefold() in {part.casefold() for part in p.parts}), None)
            out.append({"category": category, "text": raw, "pdf": str(pdf) if pdf else ""})
    return out


def _has_resume_headers(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            headers = next(csv.reader(stream), [])
        folded = {x.strip().casefold() for x in headers}
        return "category" in folded and bool({"resume_str", "resume_text", "resume_html"} & folded)
    except (OSError, UnicodeError, csv.Error):
        return False


if __name__ == "__main__":
    try:
        result = run()
    except Exception as exc:
        print(f"Full local evaluation stopped ({type(exc).__name__}). No resume content was printed.", file=sys.stderr)
        raise SystemExit(1)
    for key, value in result.items():
        print(f"{key}: {value}")
