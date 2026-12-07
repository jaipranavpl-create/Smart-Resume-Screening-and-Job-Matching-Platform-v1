"""Deterministic, synthetic screening benchmark: 30 resumes × 10 descriptions."""
import json
import os
from statistics import mean

os.environ["SENTENCE_TRANSFORMER_MODEL"] = "disabled"

from backend.app.main import compute_match, extract_skills

FAMILIES = {
    "data": ["Python", "SQL", "Data Analysis", "Excel", "Power BI", "Pandas"],
    "frontend": ["JavaScript", "TypeScript", "React", "HTML", "CSS", "Git"],
    "design": ["Figma", "Prototyping", "Design Systems", "User Research", "Accessibility"],
    "project": ["Project Management", "Agile", "Communication", "Leadership", "Stakeholder Management"],
    "machine_learning": ["Python", "Machine Learning", "PyTorch", "Data Analysis", "Research"],
}
JOBS = [
    {"family":family,"title":f"{family.replace('_',' ').title()} Specialist {n+1}","skills":skills[:4+n%2],
     "description":f"This role requires {', '.join(skills)} and practical experience delivering results."}
    for family,skills in FAMILIES.items() for n in range(2)
]
RESUMES = []
for family,skills in FAMILIES.items():
    for n in range(6):
        selected=skills[:3+(n%3)]
        text=f"{family.replace('_',' ').title()} professional with experience in {', '.join(selected)}. "
        text+=f"In project {n+1}, improved team outcomes by {12+n}% using these skills."
        RESUMES.append({"id":f"resume-{len(RESUMES)+1:02d}","family":family,"text":text,"skills":extract_skills(text)})


def dcg(relevances):
    return sum((2**rel-1)/__import__("math").log2(i+2) for i,rel in enumerate(relevances))


def run():
    precisions=[]; recalls=[]; ndcgs=[]; extraction=[]
    for resume in RESUMES:
        ranked=[]
        for job in JOBS:
            result=compute_match(resume["text"],resume["skills"],job)
            relevant=int(job["family"]==resume["family"])
            ranked.append((result["score"],relevant,job["title"]))
        ranked.sort(reverse=True)
        top=ranked[:3]
        rels=[rel for _,rel,_ in top]
        total_relevant=sum(rel for _,rel,_ in ranked)
        precisions.append(sum(rels)/len(rels))
        recalls.append(sum(rels)/max(total_relevant,1))
        ideal=sorted((rel for _,rel,_ in ranked),reverse=True)[:5]
        actual=[rel for _,rel,_ in ranked[:5]]
        ndcgs.append(dcg(actual)/max(dcg(ideal),1e-9))
        truth={s.casefold() for s in FAMILIES[resume["family"]] if s.casefold() in resume["text"].casefold()}
        predicted={s.casefold() for s in resume["skills"]}
        extraction.append(len(truth&predicted)/max(len(truth),1))
    return {
        "dataset":"synthetic; not a hiring-accuracy claim",
        "resume_count":len(RESUMES),"job_description_count":len(JOBS),"resume_job_pairs":len(RESUMES)*len(JOBS),
        "skill_extraction_recall":round(mean(extraction),4),"precision_at_3":round(mean(precisions),4),
        "recall_at_3":round(mean(recalls),4),"ndcg_at_5":round(mean(ndcgs),4),
        "note":"Replace or supplement these generated examples with a reviewed, consented 30–50 resume/job benchmark before reporting project accuracy.",
    }


if __name__=="__main__":
    print(json.dumps(run(),indent=2))
