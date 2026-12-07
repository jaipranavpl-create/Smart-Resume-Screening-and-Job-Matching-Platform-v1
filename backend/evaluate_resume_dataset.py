"""Run a local, anonymized evaluation on the Kaggle Resume Dataset.

No resume text, names, emails, identifiers, or PDF content are written to output.
The script uses Pathway's extraction, skill, and deterministic review functions,
plus the already-cached Sentence-BERT model for category classification. Network
model downloads are disabled before imports; Ollama and other APIs are not used.
"""
from __future__ import annotations

import argparse
import csv
import html
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Keep Hugging Face/Transformers offline before importing model libraries.
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_DATASET = ROOT / "data" / "resume-dataset"
DEFAULT_OUTPUT = ROOT / "backend" / "evaluation_results" / "resume-dataset"


def _field(row: dict[str, Any], *names: str) -> str:
    lowered = {str(key).casefold(): value for key, value in row.items()}
    for name in names:
        value = lowered.get(name.casefold())
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _text_from_html(value: str) -> str:
    value = html.unescape(value)
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _find_csv(dataset_dir: Path) -> Path:
    candidates = sorted(dataset_dir.rglob("*.csv"))
    for path in candidates:
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                headers = next(csv.reader(stream), [])
            folded = {header.strip().casefold() for header in headers}
            if "category" in folded and ("resume_str" in folded or "resume_text" in folded):
                return path
        except (OSError, UnicodeError, csv.Error):
            continue
    raise FileNotFoundError(
        f"Could not find a CSV containing Category and Resume_str/Resume_text under {dataset_dir}."
    )


def _load_records(dataset_dir: Path) -> list[dict[str, str]]:
    csv_path = _find_csv(dataset_dir)
    pdf_by_stem: dict[str, list[Path]] = defaultdict(list)
    for pdf in dataset_dir.rglob("*.pdf"):
        pdf_by_stem[pdf.stem.casefold()].append(pdf)

    records: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            category = _field(row, "Category", "category")
            if not category:
                continue
            resume_id = _field(row, "ID", "Resume_ID", "filename", "File")
            source_text = _field(row, "Resume_str", "resume_text", "text")
            if not source_text:
                source_text = _text_from_html(_field(row, "Resume_html", "resume_html", "html"))
            if source_text:
                source_text = _text_from_html(source_text)

            pdf_path: Path | None = None
            if resume_id:
                matches = pdf_by_stem.get(Path(resume_id).stem.casefold(), [])
                if len(matches) == 1:
                    pdf_path = matches[0]
                elif len(matches) > 1:
                    category_matches = [p for p in matches if category.casefold() in {part.casefold() for part in p.parts}]
                    if category_matches:
                        pdf_path = category_matches[0]

            records.append({"category": category, "text": source_text,
                            "pdf_path": str(pdf_path) if pdf_path else ""})
    if not records:
        raise ValueError("The dataset CSV had no usable resume text or matching PDFs.")
    return records


def _balanced_sample(records: list[dict[str, str]], count: int, seed: int) -> list[dict[str, str]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for record in records:
        grouped[record["category"]].append(record)
    rng = random.Random(seed)
    for rows in grouped.values():
        rng.shuffle(rows)
    categories = sorted(grouped, key=str.casefold)
    rng.shuffle(categories)
    chosen: list[dict[str, str]] = []
    while len(chosen) < min(count, len(records)):
        made_progress = False
        for category in categories:
            if grouped[category] and len(chosen) < min(count, len(records)):
                chosen.append(grouped[category].pop())
                made_progress = True
        if not made_progress:
            break
    rng.shuffle(chosen)
    return chosen


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    def cell(value: Any) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")
    return "\n".join([
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *["| " + " | ".join(cell(value) for value in row) + " |" for row in rows],
    ])


def evaluate(dataset_dir: Path, output_dir: Path, sample_size: int = 100, seed: int = 42) -> dict[str, Any]:
    if sample_size < 2:
        raise ValueError("Sample size must be at least 2.")
    if not dataset_dir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {dataset_dir}")

    # Imports are delayed until offline mode is in force.
    from backend.app import main as pathway
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
    from sklearn.model_selection import train_test_split

    records = _balanced_sample(_load_records(dataset_dir), sample_size, seed)
    output_dir.mkdir(parents=True, exist_ok=True)
    parsed_texts: list[str] = []
    parsed_categories: list[str] = []
    parse_results: list[dict[str, Any]] = []
    extraction_attempt_failures: Counter[str] = Counter()
    all_skills: list[list[str]] = []
    review_rows: list[dict[str, Any]] = []

    for index, record in enumerate(records, start=1):
        text = ""
        source_kind = "CSV text"
        attempts: list[tuple[str, str]] = []
        if record["pdf_path"]:
            try:
                pdf_path = Path(record["pdf_path"])
                text = pathway.extract_resume(pdf_path.name, pdf_path.read_bytes())
                source_kind = "PDF"
            except Exception as exc:  # Store only exception type, never message/content.
                attempts.append(("PDF", type(exc).__name__))
                extraction_attempt_failures[type(exc).__name__] += 1
        if not text and record["text"]:
            try:
                text = pathway.extract_resume("resume.txt", record["text"].encode("utf-8"))
                source_kind = "CSV text"
            except Exception as exc:
                attempts.append(("CSV text", type(exc).__name__))
                extraction_attempt_failures[type(exc).__name__] += 1
        if not text and not attempts:
            attempts.append(("No source", "NoReadableSource"))
            extraction_attempt_failures["NoReadableSource"] += 1

        anon_id = f"resume_{index:03d}"
        succeeded = bool(text)
        skills = pathway.extract_skills(text) if succeeded else []
        all_skills.append(skills)
        parse_results.append({"sample_id": anon_id, "category": record["category"],
                              "success": succeeded, "source": source_kind if succeeded else "",
                              "failure_types": ";".join(kind for _, kind in attempts)})
        if succeeded:
            parsed_texts.append(text)
            parsed_categories.append(record["category"])

        # Deliberately use only deterministic local rules. No Ollama/API call.
        review = pathway.llm.rule_based_review(text, skills) if succeeded else None
        if review:
            suggestions = [check["suggestion"] for check in review["checks"] if not check["passed"]]
            review_rows.append({
                "sample_id": anon_id,
                "category": record["category"],
                "review_method": "Pathway deterministic rules (local)",
                "score": review["score"],
                "score_label": review["score_label"],
                "suggestions": " || ".join(suggestions),
            })

    # Export 30 shuffled samples without IDs, names, resume text, or file paths.
    audit_indices = list(range(len(records)))
    random.Random(seed + 1).shuffle(audit_indices)
    audit_indices = audit_indices[:min(30, len(records))]
    _write_csv(output_dir / "manual_skill_audit.csv",
               ["sample_id", "category", "extracted_skills", "skill_count"],
               [{"sample_id": f"resume_{i + 1:03d}", "category": records[i]["category"],
                 "extracted_skills": "; ".join(all_skills[i]), "skill_count": len(all_skills[i])}
                for i in audit_indices])

    _write_csv(output_dir / "parsing_results.csv",
               ["sample_id", "category", "success", "source", "failure_types"], parse_results)
    _write_csv(output_dir / "resume_reviews.csv",
               ["sample_id", "category", "review_method", "score", "score_label", "suggestions"], review_rows[:10])

    parse_success = sum(bool(row["success"]) for row in parse_results)
    parse_rate = parse_success / max(len(parse_results), 1)
    class_counts = Counter(parsed_categories)
    if len(class_counts) < 2:
        raise ValueError("At least two categories must have successfully parsed resumes to train a classifier.")
    too_small = [category for category, total in class_counts.items() if total < 2]
    if too_small:
        raise ValueError(
            "The parsed sample needs at least two resumes per represented category for an 80/20 split. "
            f"Increase --sample-size; {len(too_small)} categories currently have only one parsed sample."
        )

    pathway.load_nlp_models()
    model = pathway._model
    if model is None or not pathway._sentence_transformer_ready:
        raise RuntimeError(
            "Pathway's Sentence-BERT model is not cached/ready locally. Evaluation stopped without a network download."
        )
    # For small balanced samples, exact 80/20 holdout may have fewer test slots
    # than categories. Keep the split at 80/20, ensure all labels occur in train,
    # and clearly report categories with no test examples.
    labels = sorted(set(parsed_categories), key=str.casefold)
    test_count = max(1, round(len(parsed_texts) * 0.2))
    split = None
    for attempt_seed in range(seed, seed + 100):
        candidate = train_test_split(list(range(len(parsed_texts))), test_size=test_count,
                                     random_state=attempt_seed, stratify=None)
        train_indices, test_indices = candidate
        if set(parsed_categories[i] for i in train_indices) == set(labels):
            split = train_indices, test_indices
            break
    if split is None:
        raise ValueError("Could not form an 80/20 split with all categories represented in training.")
    train_indices, test_indices = split

    embeddings = model.encode(parsed_texts, convert_to_numpy=True, show_progress_bar=False)
    classifier = LogisticRegression(max_iter=2000, class_weight="balanced", random_state=seed)
    classifier.fit(embeddings[train_indices], [parsed_categories[i] for i in train_indices])
    predicted = classifier.predict(embeddings[test_indices]).tolist()
    actual = [parsed_categories[i] for i in test_indices]
    accuracy = float(accuracy_score(actual, predicted))
    report = classification_report(actual, predicted, labels=labels, output_dict=True, zero_division=0)
    matrix = confusion_matrix(actual, predicted, labels=labels)

    prediction_rows = [{"sample_id": f"parsed_{i + 1:03d}", "actual_category": y,
                        "predicted_category": pred, "correct": y == pred}
                       for i, y, pred in zip(test_indices, actual, predicted)]
    _write_csv(output_dir / "classification_predictions.csv",
               ["sample_id", "actual_category", "predicted_category", "correct"], prediction_rows)
    metric_rows = []
    for category in labels:
        values = report[category]
        metric_rows.append({"category": category, "precision": round(values["precision"], 4),
                            "recall": round(values["recall"], 4), "f1_score": round(values["f1-score"], 4),
                            "support": int(values["support"])})
    metric_rows.append({"category": "__overall__", "precision": round(report["macro avg"]["precision"], 4),
                        "recall": round(report["macro avg"]["recall"], 4),
                        "f1_score": round(report["macro avg"]["f1-score"], 4), "support": len(actual)})
    _write_csv(output_dir / "classification_metrics.csv",
               ["category", "precision", "recall", "f1_score", "support"], metric_rows)

    failures = extraction_attempt_failures.most_common(10)
    matrix_rows = [[category, *[int(value) for value in matrix[row_index]]]
                   for row_index, category in enumerate(labels)]
    per_category_rows = [[category, metric_rows[i]["precision"], metric_rows[i]["recall"],
                          metric_rows[i]["f1_score"], metric_rows[i]["support"]]
                         for i, category in enumerate(labels)]
    missing_test = [category for category in labels if report[category]["support"] == 0]
    report_md = f"""# Pathway Resume Dataset Evaluation

## Run summary

- Dataset rows considered: {len(_load_records(dataset_dir))}
- Balanced sample requested: {sample_size}; selected: {len(records)}
- Random seed: {seed}
- Parsing success: {parse_success}/{len(records)} ({parse_rate:.1%})
- Successful parses used for classification: {len(parsed_texts)}
- Classifier: cached Sentence-BERT embeddings + logistic regression
- Split: {len(train_indices)} train / {len(test_indices)} test ({len(train_indices) / len(parsed_texts):.1%}/{len(test_indices) / len(parsed_texts):.1%})
- Accuracy: {accuracy:.4f}
- Macro precision / recall / F1: {report['macro avg']['precision']:.4f} / {report['macro avg']['recall']:.4f} / {report['macro avg']['f1-score']:.4f}
- Reviews: {len(review_rows[:10])} resumes, deterministic Pathway rules only; no Ollama/API calls

The default 100-resume sample may have fewer test rows than categories. All categories are represented in training; categories with no held-out examples have no per-category test evidence: {', '.join(missing_test) if missing_test else 'none'}.
Scores are an experimental category-classification check, not resume/job matching accuracy. The dataset's category labels are not job-fit labels.

## Per-category classification report

{_markdown_table(['Category', 'Precision', 'Recall', 'F1', 'Test support'], per_category_rows)}

## Confusion matrix

Rows are actual categories; columns are predicted categories.

{_markdown_table(['Actual \\ Predicted', *labels], matrix_rows)}

## Parsing failures

These are exception types from failed PDF/text extraction attempts. A failed PDF followed by a successful CSV-text fallback still counts as a successful resume parse.

{_markdown_table(['Failure type', 'Count'], [[name, count] for name, count in failures] or [['None', 0]])}

## Local anonymized artifacts

- `parsing_results.csv`: per-sample extraction status and category, using generated sample IDs.
- `classification_predictions.csv` and `classification_metrics.csv`: held-out predictions and metrics.
- `manual_skill_audit.csv`: extracted skills for 30 randomly chosen resumes, with no resume text or source identifiers.
- `resume_reviews.csv`: first 10 successful rule-based reviews with scores and generic suggestions.

No resume text, personal identifiers, raw PDF contents, or source filenames are written to these artifacts. Network downloads were disabled; external APIs were not called.
"""
    (output_dir / "evaluation_report.md").write_text(report_md, encoding="utf-8")
    return {"sampled": len(records), "parsed": parse_success, "parse_rate": round(parse_rate, 4),
            "accuracy": round(accuracy, 4), "train": len(train_indices), "test": len(test_indices),
            "categories": len(labels), "output_dir": str(output_dir)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET,
                        help=f"Local Kaggle dataset folder (default: {DEFAULT_DATASET})")
    parser.add_argument("--sample-size", "-n", type=int, default=100,
                        help="Total resumes to sample evenly across categories (default: 100)")
    parser.add_argument("--seed", type=int, default=42, help="Reproducible sampling/split seed")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help=f"Directory for anonymized local artifacts (default: {DEFAULT_OUTPUT})")
    args = parser.parse_args()
    try:
        result = evaluate(args.dataset.resolve(), args.output.resolve(), args.sample_size, args.seed)
    except Exception as exc:
        # No exception messages from third-party parsers are printed; they can
        # contain file paths or snippets of private resume content.
        detail = f" missing module {exc.name}" if isinstance(exc, ModuleNotFoundError) else ""
        print(f"Evaluation stopped ({type(exc).__name__}{detail}). Check the local dataset path and model setup.",
              file=sys.stderr)
        return 1
    print("Evaluation complete (aggregate/anonymized summary):")
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
