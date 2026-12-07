# Local resume dataset evaluation

Place the Kaggle download under `D:/Pro1/data/resume-dataset/` and extract it
there. The folder should contain the Kaggle CSV (`Resume.csv`) and, optionally,
the PDF folders. The dataset directory and generated results are git-ignored.

From `D:/Pro1` in PowerShell:

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
.\.venv\Scripts\python.exe backend\evaluate_resume_dataset.py
```

Options:

```powershell
.\.venv\Scripts\python.exe backend\evaluate_resume_dataset.py --sample-size 100 --seed 42
```

The script samples evenly across category labels, uses Pathway's PDF/text and
skill extraction, evaluates cached Sentence-BERT embeddings with logistic
regression on an 80/20 split, exports a 30-resume skill audit, and runs the
deterministic (non-Ollama) review on up to 10 successfully parsed resumes.
Transformers/Hugging Face offline mode is enforced by the script itself; no
external API is called. A missing cached Sentence-BERT model stops the run
instead of downloading it.

Artifacts are written to `backend/evaluation_results/resume-dataset/`. They
contain synthetic sample IDs and aggregate/category metrics, but no resume text,
source filenames, or personal identifiers. Review suggestions come from the
local deterministic rules. CSV category labels are treated only as resume
category labels, not job-fit truth labels.
