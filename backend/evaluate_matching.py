"""Measure how well Pathway ranks jobs for a resume, and which parts of the matcher help.

Runs every resume in evaluation_data/match_benchmark.json against every job, ranks the jobs
with several scoring methods, and compares the rankings with hand-assigned relevance labels.

    .venv\\Scripts\\python.exe backend\\evaluate_matching.py

Writes backend/MATCHING_EVALUATION.md. The benchmark is fictional, so the report may include
resume snippets. The real database is never touched: the backend is imported with a temporary
DATABASE_PATH.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_BENCHMARK = HERE / "evaluation_data" / "match_benchmark.json"
DEFAULT_REPORT = HERE / "MATCHING_EVALUATION.md"
K = 3
SWEEP = [round(i * 0.05, 2) for i in range(21)]


# ---------------------------------------------------------------- ranking metrics
def tie_break(resume_id: str, job_id: str) -> str:
    """Neutral, deterministic order for equal scores (not job order, which could favour J01)."""
    return hashlib.md5(f"{resume_id}:{job_id}".encode()).hexdigest()


def rank(resume_id: str, scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda job_id: (-scores[job_id], tie_break(resume_id, job_id)))


def dcg(grades: list[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def group_metrics(resume_id: str, scores: dict[str, float], labels: dict[str, int]) -> dict[str, float]:
    ranked = rank(resume_id, scores)
    grades = [labels.get(job_id, 0) for job_id in ranked]
    relevant = sum(g > 0 for g in grades)
    ideal = sorted(grades, reverse=True)
    first_hit = next((i for i, g in enumerate(grades) if g > 0), None)
    pos = [scores[j] for j in scores if labels.get(j, 0) > 0]
    neg = [scores[j] for j in scores if labels.get(j, 0) == 0]
    pairs = [(1.0 if p > n else 0.5 if p == n else 0.0) for p in pos for n in neg]
    return {
        "top1": 1.0 if grades[0] > 0 else 0.0,
        "recall3": sum(g > 0 for g in grades[:K]) / min(K, relevant),
        "ndcg3": dcg(grades[:K]) / dcg(ideal[:K]),
        "mrr": 1.0 / (first_hit + 1) if first_hit is not None else 0.0,
        "auc": sum(pairs) / len(pairs),
    }


METRIC_NAMES = {"top1": "Top-1 hit", "recall3": "Recall@3", "ndcg3": "nDCG@3", "mrr": "MRR", "auc": "Pairwise AUC"}


def mean_metrics(per_resume: dict[str, dict[str, float]]) -> dict[str, float]:
    keys = next(iter(per_resume.values())).keys()
    return {k: sum(m[k] for m in per_resume.values()) / len(per_resume) for k in keys}


def bootstrap_ci(values: list[float], rounds: int = 2000, seed: int = 7) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choice(values) for _ in range(n)) / n for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


# ---------------------------------------------------------------- scoring
def build_scores(benchmark: dict, pathway) -> tuple[dict[str, dict[str, dict[str, float]]], dict]:
    """Return {method: {resume_id: {job_id: score}}} plus per-pair components for the sweep."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    jobs, resumes = benchmark["jobs"], benchmark["resumes"]
    job_text = {j["id"]: f"{j['title']}\n{j['description']}\n{' '.join(j['skills'])}" for j in jobs}

    pathway.load_nlp_models()
    if pathway._model is None or not pathway._sentence_transformer_ready:
        raise RuntimeError("Sentence-BERT is not available; install requirements-nlp.txt and run the app once to cache it.")
    vectors = pathway._model.encode([r["text"] for r in resumes] + [job_text[j["id"]] for j in jobs],
                                    convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False)
    r_vec = {r["id"]: vectors[i] for i, r in enumerate(resumes)}
    j_vec = {j["id"]: vectors[len(resumes) + i] for i, j in enumerate(jobs)}

    # Corpus-wide TF-IDF: the standard keyword-search baseline.
    corpus = [r["text"] for r in resumes] + [job_text[j["id"]] for j in jobs]
    tfidf = TfidfVectorizer(ngram_range=(1, 2), stop_words="english", sublinear_tf=True).fit_transform(corpus)
    sim = cosine_similarity(tfidf[: len(resumes)], tfidf[len(resumes):])

    methods: dict[str, dict[str, dict[str, float]]] = {name: {} for name in (
        "tfidf", "exact_overlap", "implied_overlap", "sbert", "pathway_no_implication",
        "pathway_feed", "pathway_matches_page")}
    components: dict[str, dict[str, tuple[float, float]]] = {}
    for ri, resume in enumerate(resumes):
        rid, text = resume["id"], resume["text"]
        skills = pathway.extract_skills(text)  # same extractor the upload endpoint uses
        exact = {pathway.canonical_skill(s).casefold() for s in skills}
        expanded, _ = pathway.expand_skills(skills)
        for name in methods:
            methods[name][rid] = {}
        components[rid] = {}
        for ji, job in enumerate(jobs):
            jid = job["id"]
            wanted = {pathway.canonical_skill(s).casefold() for s in job["skills"]}
            exact_ov = len(exact & wanted) / len(wanted)
            implied_ov = len(expanded & wanted) / len(wanted)
            sbert = float(r_vec[rid] @ j_vec[jid])
            components[rid][jid] = (implied_ov, max(0.0, sbert))
            methods["tfidf"][rid][jid] = float(sim[ri, ji])
            methods["exact_overlap"][rid][jid] = exact_ov
            methods["implied_overlap"][rid][jid] = implied_ov
            methods["sbert"][rid][jid] = sbert
            methods["pathway_no_implication"][rid][jid] = 0.55 * exact_ov + 0.45 * max(0.0, sbert)
            # The two production code paths, called exactly as the app calls them.
            feed_job = {"title": job["title"], "description": job["description"], "skills": job["skills"]}
            methods["pathway_feed"][rid][jid] = pathway.compute_match(
                text, skills, feed_job, precomputed_semantic=sbert, use_precomputed=True)["score"]
            template = {"role": job["title"], "organisation": "", "description": job["description"],
                        "required_skills": job["skills"], "preferred_skills": []}
            methods["pathway_matches_page"][rid][jid] = pathway.compute_template_skill_fit(
                text, skills, template, precomputed_semantic=sbert, use_precomputed=True)["skill_fit_percent"]
    return methods, {"components": components, "skills": {
        r["id"]: pathway.extract_skills(r["text"]) for r in resumes}}


def weighted(components: dict[str, dict[str, tuple[float, float]]], w: float, rids=None):
    return {rid: {jid: w * ov + (1 - w) * sb for jid, (ov, sb) in jobs.items()}
            for rid, jobs in components.items() if rids is None or rid in rids}


def evaluate_method(scores, labels) -> dict[str, dict[str, float]]:
    return {rid: group_metrics(rid, scores[rid], labels.get(rid, {})) for rid in scores}


# ---------------------------------------------------------------- report
METHOD_ROWS = [
    ("tfidf", "TF-IDF cosine (keyword-search baseline)"),
    ("exact_overlap", "Skill overlap, exact names only"),
    ("implied_overlap", "Skill overlap + skill implication"),
    ("sbert", "Sentence-BERT similarity only"),
    ("pathway_no_implication", "Pathway blend 55/45, without implication"),
    ("pathway_feed", "**Pathway as shipped: job feed (55/45)**"),
    ("pathway_matches_page", "**Pathway as shipped: Job matches page (65/35)**"),
]


def fmt(x: float) -> str:
    return f"{x:.3f}"


def write_report(benchmark, methods, extra, path: Path) -> dict:
    labels = benchmark["labels"]
    per_method = {name: evaluate_method(methods[name], labels) for name in methods}
    summary = {name: mean_metrics(per_method[name]) for name in per_method}
    sweep = {w: mean_metrics(evaluate_method(weighted(extra["components"], w), labels)) for w in SWEEP}
    best_w = max(SWEEP, key=lambda w: (round(sweep[w]["ndcg3"], 6), round(sweep[w]["mrr"], 6), -abs(w - 0.55)))

    # Leave-one-resume-out: pick the weight on 25 resumes, test on the held-out one.
    rids = sorted(extra["components"])
    loo = {}
    for held in rids:
        train = set(rids) - {held}
        w_star = max(SWEEP, key=lambda w: (mean_metrics(evaluate_method(weighted(extra["components"], w, train), labels))["ndcg3"], -abs(w - 0.55)))
        loo[held] = group_metrics(held, weighted(extra["components"], w_star, {held})[held], labels.get(held, {}))
    loo_mean = mean_metrics(loo)

    n_pairs = len(benchmark["resumes"]) * len(benchmark["jobs"])
    graded = sum(len(v) for v in labels.values())
    lines = [
        "# Matching evaluation",
        "",
        "How well does Pathway put the right jobs at the top for a resume, and which parts of the matcher earn their place?",
        "",
        f"Generated by `backend/evaluate_matching.py` from `backend/evaluation_data/match_benchmark.json`. Re-run it after changing the matcher or the labels.",
        "",
        "## Benchmark",
        "",
        f"- {len(benchmark['resumes'])} fictional resumes x {len(benchmark['jobs'])} jobs = {n_pairs} resume-job pairs.",
        f"- {graded} pairs labelled relevant (2 = strong fit, 1 = partial fit); every other pair counts as 0.",
        "- Labels were set by judging role fit before any scores were computed.",
        "- Some resumes are deliberately hard: frameworks named without their language (Django, Flask and FastAPI but never \"Python\"), and work described only in plain sentences with almost no skill keywords.",
        "",
        "For each resume, every method ranks all 14 jobs. Each metric is averaged over the resumes:",
        "",
        "| Metric | Meaning |",
        "| --- | --- |",
        "| Top-1 hit | Is the first job suggested a relevant one? |",
        "| Recall@3 | Share of the relevant jobs that appear in the top 3 |",
        "| nDCG@3 | Quality of the top 3, rewarding strong fits ranked above partial fits (1.0 = perfect) |",
        "| MRR | 1 / position of the first relevant job (1.0 = always first) |",
        "| Pairwise AUC | Chance that a random relevant job scores above a random irrelevant one |",
        "",
        "## Results",
        "",
        "| Method | " + " | ".join(METRIC_NAMES.values()) + " |",
        "| --- | " + " | ".join("---:" for _ in METRIC_NAMES) + " |",
    ]
    for key, label in METHOD_ROWS:
        lines.append(f"| {label} | " + " | ".join(fmt(summary[key][m]) for m in METRIC_NAMES) + " |")

    ci = {key: bootstrap_ci([m["ndcg3"] for m in per_method[key].values()]) for key, _ in METHOD_ROWS}
    lines += ["", "95% bootstrap confidence intervals for nDCG@3 (resampling resumes; with 26 resumes the intervals are wide, so small gaps are not significant):", ""]
    lines += [f"- {label.strip('*')}: {fmt(ci[key][0])} to {fmt(ci[key][1])}" for key, label in METHOD_ROWS]

    lines += ["", "## Choosing the skill/semantic weighting", "",
              "Score = w x skill overlap (with implication) + (1 - w) x Sentence-BERT similarity. w = 0 is Sentence-BERT alone; w = 1 is skill overlap alone.", "",
              "| w (skill share) | nDCG@3 | MRR | Top-1 hit | Pairwise AUC |", "| ---: | ---: | ---: | ---: | ---: |"]
    for w in SWEEP:
        if w in (0.55, 0.65) or abs(w * 10 - round(w * 10)) < 1e-9:
            mark = " (job feed)" if w == 0.55 else " (Job matches page)" if w == 0.65 else ""
            mark += " **best**" if w == best_w else ""
            s = sweep[w]
            lines.append(f"| {w:.2f}{mark} | {fmt(s['ndcg3'])} | {fmt(s['mrr'])} | {fmt(s['top1'])} | {fmt(s['auc'])} |")
    if best_w not in (0.55, 0.65) and abs(best_w * 10 - round(best_w * 10)) >= 1e-9:
        s = sweep[best_w]
        lines.append(f"| {best_w:.2f} **best** | {fmt(s['ndcg3'])} | {fmt(s['mrr'])} | {fmt(s['top1'])} | {fmt(s['auc'])} |")
    lines += ["", f"Best weight on this benchmark: w = {best_w:.2f} (nDCG@3 {fmt(sweep[best_w]['ndcg3'])}).",
              "",
              f"Picking the weight on the same data it is scored on flatters the result. As an honest check, the weight was chosen on 25 resumes and tested on the 26th, for each resume in turn (leave-one-out): nDCG@3 {fmt(loo_mean['ndcg3'])}, MRR {fmt(loo_mean['mrr'])}, Top-1 hit {fmt(loo_mean['top1'])}."]

    # Error analysis on the shipped feed scorer.
    jobs = {j["id"]: j["title"] for j in benchmark["jobs"]}
    notes = {r["id"]: r["note"] for r in benchmark["resumes"]}
    lines += ["", "## Per-resume results (job feed scorer)", "",
              "Top 3 jobs for each resume. The number in brackets is the hand label: 2 = strong fit, 1 = partial, 0 = not a fit.", "",
              "| Resume | What it tests | Top 3 suggested jobs | nDCG@3 |", "| --- | --- | --- | ---: |"]
    for rid in sorted(methods["pathway_feed"]):
        top = rank(rid, methods["pathway_feed"][rid])[:K]
        shown = "; ".join(f"{jobs[j]} [{labels.get(rid, {}).get(j, 0)}]" for j in top)
        lines.append(f"| {rid} | {notes[rid]} | {shown} | {fmt(per_method['pathway_feed'][rid]['ndcg3'])} |")
    misses = [rid for rid in sorted(per_method["pathway_feed"]) if per_method["pathway_feed"][rid]["top1"] == 0]
    lines += ["", f"Resumes whose top suggestion was not relevant: {', '.join(misses) if misses else 'none'}."]

    lines += ["", "## Limits", "",
              "- 26 resumes is enough to compare methods and catch regressions, not to claim real-world accuracy. Differences inside the confidence intervals above should not be over-read.",
              "- The labels are one person's judgement. A stronger study would have two or three people label independently and report how often they agree.",
              "- All resumes are English and mostly tech roles; government-job eligibility rules are evaluated separately by `backend/smoke_test.py`.",
              ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return {"summary": summary, "best_w": best_w, "sweep": sweep, "loo": loo_mean, "misses": misses}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    scratch = tempfile.mkdtemp(prefix="pathway-eval-")
    os.environ["DATABASE_PATH"] = str(Path(scratch) / "eval.db")  # never touch the real database
    os.environ["UPLOAD_DIR"] = str(Path(scratch) / "uploads")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from backend.app import main as pathway

    benchmark = json.loads(args.benchmark.read_text(encoding="utf-8"))
    job_ids = {j["id"] for j in benchmark["jobs"]}
    for rid, row in benchmark["labels"].items():
        if not set(row) <= job_ids or not any(v > 0 for v in row.values()):
            raise ValueError(f"Labels for {rid} must name known jobs and include at least one relevant job.")
    methods, extra = build_scores(benchmark, pathway)
    result = write_report(benchmark, methods, extra, args.report)
    width = max(len(label.strip("*")) for _, label in METHOD_ROWS)
    print(f"{'Method':<{width}}  " + "  ".join(f"{n:>12}" for n in METRIC_NAMES.values()))
    for key, label in METHOD_ROWS:
        print(f"{label.strip('*'):<{width}}  " + "  ".join(f"{result['summary'][key][m]:>12.3f}" for m in METRIC_NAMES))
    print(f"\nBest skill weight w={result['best_w']:.2f}; leave-one-out nDCG@3={result['loo']['ndcg3']:.3f}")
    print(f"Top-1 misses (job feed): {', '.join(result['misses']) or 'none'}")
    print(f"Report written to {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
