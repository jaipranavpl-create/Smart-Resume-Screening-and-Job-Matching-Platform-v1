# Pathway Full Kaggle Resume Dataset Evaluation

## Parsing

- Labeled rows loaded: 2484
- Parsing successes: 2483/2484 (99.96%)
- Failure types count failed CSV/PDF extraction attempts, not personal content. CSV text is tried first; PDF is used when CSV text is missing or unreadable.
- Sentence-BERT: `configured cached model`; readiness required; offline mode enabled; no fallback accepted.

## Copyable summary table

| Evaluation | Groups | Top-1 accuracy | Top-3 accuracy | Macro F1 |
| --- | ---: | ---: | ---: | ---: |
| Original categories | 24 | 0.7284 | 0.8732 | 0.6899 |
| Merged categories | 7 | 0.7223 | 0.9256 | 0.6712 |

## Original categories

## 24 original categories

- Top-1 accuracy: 0.7284
- Top-3 accuracy: 0.8732
- Macro F1: 0.6899
- Stratified split: 1986 train / 497 test (80/20), fixed seed 42

### Per-category metrics

| Category | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| ACCOUNTANT | 0.7778 | 0.875 | 0.8235 | 24 |
| ADVOCATE | 0.7083 | 0.7083 | 0.7083 | 24 |
| AGRICULTURE | 0.6429 | 0.6923 | 0.6667 | 13 |
| APPAREL | 0.625 | 0.2632 | 0.3704 | 19 |
| ARTS | 0.5714 | 0.1905 | 0.2857 | 21 |
| AUTOMOBILE | 0.3333 | 0.4286 | 0.375 | 7 |
| AVIATION | 0.8 | 0.6667 | 0.7273 | 24 |
| BANKING | 0.7 | 0.6087 | 0.6512 | 23 |
| BPO | 0.2857 | 0.5 | 0.3636 | 4 |
| BUSINESS-DEVELOPMENT | 0.8 | 0.8333 | 0.8163 | 24 |
| CHEF | 0.9524 | 0.8333 | 0.8889 | 24 |
| CONSTRUCTION | 0.8095 | 0.7727 | 0.7907 | 22 |
| CONSULTANT | 0.7368 | 0.6087 | 0.6667 | 23 |
| DESIGNER | 0.8333 | 0.9524 | 0.8889 | 21 |
| DIGITAL-MEDIA | 0.7222 | 0.6842 | 0.7027 | 19 |
| ENGINEERING | 0.913 | 0.875 | 0.8936 | 24 |
| FINANCE | 0.8077 | 0.875 | 0.84 | 24 |
| FITNESS | 0.7059 | 0.5217 | 0.6 | 23 |
| HEALTHCARE | 0.5517 | 0.6957 | 0.6154 | 23 |
| HR | 0.84 | 0.9545 | 0.8936 | 22 |
| INFORMATION-TECHNOLOGY | 0.6667 | 0.9167 | 0.7719 | 24 |
| PUBLIC-RELATIONS | 0.6667 | 0.6364 | 0.6512 | 22 |
| SALES | 0.7586 | 0.9565 | 0.8462 | 23 |
| TEACHER | 0.6 | 0.9 | 0.72 | 20 |

### Confusion matrix

Rows are actual categories and columns are predicted categories.

| Actual / Predicted | ACCOUNTANT | ADVOCATE | AGRICULTURE | APPAREL | ARTS | AUTOMOBILE | AVIATION | BANKING | BPO | BUSINESS-DEVELOPMENT | CHEF | CONSTRUCTION | CONSULTANT | DESIGNER | DIGITAL-MEDIA | ENGINEERING | FINANCE | FITNESS | HEALTHCARE | HR | INFORMATION-TECHNOLOGY | PUBLIC-RELATIONS | SALES | TEACHER |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ACCOUNTANT | 21 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| ADVOCATE | 0 | 17 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 4 | 1 | 0 | 0 | 0 | 0 |
| AGRICULTURE | 0 | 1 | 9 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| APPAREL | 0 | 1 | 1 | 5 | 0 | 0 | 0 | 1 | 0 | 2 | 0 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 4 | 1 |
| ARTS | 0 | 0 | 1 | 0 | 4 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 8 |
| AUTOMOBILE | 0 | 2 | 0 | 0 | 0 | 3 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| AVIATION | 0 | 0 | 1 | 1 | 0 | 1 | 16 | 0 | 0 | 1 | 0 | 1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| BANKING | 1 | 1 | 1 | 0 | 0 | 1 | 1 | 14 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| BPO | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| BUSINESS-DEVELOPMENT | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 20 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| CHEF | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 20 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| CONSTRUCTION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 17 | 0 | 1 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 0 | 0 | 0 |
| CONSULTANT | 2 | 0 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 14 | 0 | 1 | 0 | 1 | 0 | 1 | 0 | 2 | 0 | 0 | 0 |
| DESIGNER | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 20 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| DIGITAL-MEDIA | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 13 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 |
| ENGINEERING | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 21 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| FINANCE | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| FITNESS | 1 | 0 | 0 | 0 | 1 | 0 | 1 | 0 | 2 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 12 | 3 | 0 | 0 | 1 | 0 | 1 |
| HEALTHCARE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 1 | 16 | 2 | 1 | 0 | 0 | 1 |
| HR | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 0 | 0 | 0 | 0 |
| INFORMATION-TECHNOLOGY | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 0 | 0 | 0 |
| PUBLIC-RELATIONS | 0 | 0 | 0 | 1 | 0 | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 14 | 0 | 0 |
| SALES | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 0 |
| TEACHER | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 18 |

### Most confused pairs

| Category A | Category B | Confusions |
| --- | --- | --- |
| ARTS | TEACHER | 8 |
| DIGITAL-MEDIA | PUBLIC-RELATIONS | 4 |
| FITNESS | HEALTHCARE | 4 |
| APPAREL | SALES | 4 |
| ADVOCATE | HEALTHCARE | 4 |


## Broader categories

The editable mapping is `backend/evaluation_category_groups.json`.

## 7 merged groups

- Top-1 accuracy: 0.7223
- Top-3 accuracy: 0.9256
- Macro F1: 0.6712
- Stratified split: 1986 train / 497 test (80/20), fixed seed 42

### Per-category metrics

| Category | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| Agriculture | 0.4286 | 0.6923 | 0.5294 | 13 |
| Creative & Media | 0.5926 | 0.5926 | 0.5926 | 81 |
| Engineering & Operations | 0.82 | 0.781 | 0.8 | 105 |
| Finance & Business | 0.8867 | 0.7228 | 0.7964 | 184 |
| Health & Fitness | 0.6071 | 0.7391 | 0.6667 | 46 |
| IT & Education | 0.6545 | 0.8182 | 0.7273 | 44 |
| Legal | 0.5 | 0.7083 | 0.5862 | 24 |

### Confusion matrix

Rows are actual categories and columns are predicted categories.

| Actual / Predicted | Agriculture | Creative & Media | Engineering & Operations | Finance & Business | Health & Fitness | IT & Education | Legal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Agriculture | 9 | 0 | 0 | 3 | 1 | 0 | 0 |
| Creative & Media | 6 | 48 | 9 | 7 | 2 | 7 | 2 |
| Engineering & Operations | 2 | 3 | 82 | 3 | 6 | 5 | 4 |
| Finance & Business | 1 | 26 | 6 | 133 | 8 | 4 | 6 |
| Health & Fitness | 1 | 1 | 3 | 1 | 34 | 3 | 3 |
| IT & Education | 1 | 2 | 0 | 1 | 2 | 36 | 2 |
| Legal | 1 | 1 | 0 | 2 | 3 | 0 | 17 |

### Most confused pairs

| Category A | Category B | Confusions |
| --- | --- | --- |
| Creative & Media | Finance & Business | 33 |
| Creative & Media | Engineering & Operations | 12 |
| Finance & Business | Health & Fitness | 9 |
| Engineering & Operations | Health & Fitness | 9 |
| Engineering & Operations | Finance & Business | 9 |


## Parsing failure types

| Failure type | Count |
| --- | --- |
| PDF-HTTPException | 1 |
| NoReadableSource | 1 |

## Local anonymized artifacts

- `manual_skill_audit.csv`: extracted skills for 30 shuffled resumes, for manual precision/recall review.
- `resume_reviews.csv`: local Ollama review attempts for 10 resumes after contact/header redaction; score is computed in Pathway. The model status column records malformed/unavailable responses without printing resume content.
- `classification_predictions.csv` and `broad_classification_predictions.csv`: anonymous held-out labels only.
- No source file paths, resume text, email, phone, or names are written. All model calls use the local Sentence-BERT cache and loopback Ollama.

Category classification measures the Kaggle dataset's resume-category labels, not resume-job fit, hiring outcomes, or qualification eligibility.
