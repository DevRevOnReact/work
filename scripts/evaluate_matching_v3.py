"""Paired v2/v3 evaluation on identical vacancies. No external requests or messages."""
import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from jobpilot.domain import JobInput, Profile
from jobpilot.matching import evaluate_match
from jobpilot.matching_legacy import evaluate_match as legacy_match
from jobpilot.resumes import parse_resume
from jobpilot.score_rules import ranking_key
from evaluate_quality import JOBS, ROLES, metrics


def measure(resume_dir: Path | None = None) -> dict:
    at = datetime.now(UTC)
    profiles, documents = [], []
    files = ["Danil_Reviakin_Frontend.pdf", "Danil_Reviakin_Full_Stack.pdf", "Danil_Reviakin_Applied_AI.pdf"]
    for index, filename in enumerate(files):
        path = resume_dir / filename if resume_dir else None
        if path and path.is_file():
            data = path.read_bytes()
            parsed = parse_resume(data, filename)
            text, facts = parsed.text, parsed.facts
        else:
            title, body = ROLES[[0, 2, 1][index]]
            text = f"{title}\nSkills\n{body}\nExperience\nBuilt {body}.\n5 years of software engineering experience.\nEnglish B2"
            parsed = parse_resume(text.encode(), filename.replace(".pdf", ".txt"))
            data, facts = text.encode(), parsed.facts
        profile = Profile.model_validate({**facts, "active_resume_id": f"evaluation-{index}", "resume_filename": filename,
                                         "resume_text": text, "location": "Batumi, Georgia"})
        profiles.append(profile)
        documents.append({"filename": filename, "sha256": hashlib.sha256(data).hexdigest(),
            "actual_pdf": bool(path and path.is_file()), "experience": facts.get("evidence", {}).get("experience"),
            "skill_evidence_count": sum(len(e) for e in facts.get("evidence", {}).get("skills", {}).values()),
            "languages": facts.get("languages", {})})
    extras = [
        ("Company age", "Senior Frontend Engineer", "Company with 20 years of experience. Requirements: React and TypeScript. 5 years in software engineering. Responsibilities: Build forms and API integrations. English B2."),
        ("Technology tenure", "Full Stack Engineer", "Requirements: React and Python. 5 years in software engineering, 2 years with Python. Responsibilities: Build forms and API integrations. English B2."),
        ("Preferred Rust", "Frontend Engineer", "Requirements: React and TypeScript. Responsibilities: Build forms and API integrations. Rust preferred. English B2."),
        ("Descriptive fluency", "Frontend Engineer", "Requirements: React and TypeScript. Responsibilities: Build forms and API integrations. Fluent English required."),
        ("Unknown Europe", "Frontend Engineer", "Requirements: React and TypeScript. Responsibilities: Build forms and API integrations. English B2."),
        ("Explicit US only", "Frontend Engineer", "Requirements: React and TypeScript. Must reside in the United States. Responsibilities: Build forms and API integrations. English B2."),
        ("Applied LLM", "Software Engineer", "Requirements: Python, React, FastAPI. Responsibilities: Build LLM API integrations with structured outputs and RAG. English B2."),
        ("Model training", "ML Engineer", "Requirements: Python. 5 years in machine learning. Responsibilities: Training neural models and fine-tuning models. English B2."),
        ("Sparse announcement", "Engineer", "React"),
    ]
    jobs = [JobInput(provider="manual", external_id=str(i), canonical_url=f"https://example.invalid/evaluation/{i}",
        company="Evaluation fixture", title=title, description=desc, description_complete=True,
        location="Remote Worldwide", published_at=at - timedelta(days=1), verified_at=at,
        verification_status="source_confirmed") for i, (title, desc, _) in enumerate(JOBS)]
    for name, title, desc in extras:
        jobs.append(JobInput(provider="manual", external_id=name, canonical_url=f"https://example.invalid/evaluation/{len(jobs)}",
            company="Evaluation fixture", title=title, description=desc, description_complete=name != "Sparse announcement",
            location="Remote Europe" if name == "Unknown Europe" else "Remote Worldwide",
            published_at=at - timedelta(days=1), verified_at=at, verification_status="source_confirmed"))
    comparisons = []
    for profile in profiles:
        old, new = [legacy_match(j, profile, at) for j in jobs], [evaluate_match(j, profile, at) for j in jobs]
        old_order = sorted(range(len(jobs)), key=lambda i: (not old[i]["recommendable"], -old[i]["score"], i))
        new_order = sorted(range(len(jobs)), key=lambda i: ranking_key({**jobs[i].model_dump(), "explanation": new[i]}))
        rows = []
        for i, vacancy in enumerate(jobs):
            before, after = old[i], new[i]
            old_category = "excluded" if not before["recommendable"] else "priority" if before["score"] >= 80 else "promising" if before["score"] >= 60 else "low"
            rows.append({"case": extras[i - len(JOBS)][0] if i >= len(JOBS) else "existing_fixture",
                "title": vacancy.title, "description": vacancy.description, "location": vacancy.location,
                "old": {"score": before["score"], "category": old_category, "blockers": before["blockers"], "rank": old_order.index(i) + 1},
                "new": {"score_min": after["score_min"], "score_max": after["score_max"], "category": after["category"],
                    "rank": new_order.index(i) + 1, "reason": after["category_reason"], "major_gaps": after["major_gaps"],
                    "unknowns": after["uncertainties"], "criteria": after["criteria"]},
                "category_changed": old_category != after["category"]})
        # Existing labels cover their original synthetic profiles only; actual PDFs need owner labels.
        comparisons.append({"resume": profile.resume_filename, "category_changes": sum(r["category_changed"] for r in rows),
            "former_exclusions_now_visible": sum(r["old"]["category"] == "excluded" and r["new"]["category"] != "excluded" for r in rows),
            "rows": rows, "old_top3": [jobs[i].title for i in old_order[:3]], "new_top3": [jobs[i].title for i in new_order[:3]]})
    gold_metrics = []
    for pindex, (title, body) in enumerate(ROLES):
        p = Profile(active_resume_id="gold", resume_text=title + "\nBuilt " + body + ".", location="Georgia")
        before, after = [legacy_match(j, p, at) for j in jobs[:len(JOBS)]], [evaluate_match(j, p, at) for j in jobs[:len(JOBS)]]
        old_order = sorted([i for i, r in enumerate(before) if r["recommendable"]], key=lambda i: -before[i]["score"])
        new_order = sorted([i for i, r in enumerate(after) if r["category"] != "excluded"], key=lambda i: ranking_key(after[i]))
        grades = [r[pindex] for _, _, r in JOBS]
        gold_metrics.append({"resume": title, "old": metrics(old_order, grades), "new": metrics(new_order, grades),
            "new_irrelevant_in_top3": [JOBS[i][0] for i in new_order[:3] if grades[i] == 0]})
    return {"evaluated_at": at.isoformat(), "old_version": "matching-v2.4", "new_version": "matching-v3.0",
        "method": "Paired deterministic replay of identical vacancy texts, dates and candidate documents. Existing hand-labelled fixtures are reported separately from actual PDFs.",
        "external_requests": 0, "external_messages": 0, "llm_calls": 0,
        "limitations": ["Synthetic relevance labels are not production accuracy estimates.", "Actual PDF comparisons require owner relevance labels before precision/recall claims.", "Interview conversion needs recorded real application outcomes."],
        "documents": documents, "gold_fixture_metrics": gold_metrics, "comparisons": comparisons}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume-dir", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-private-evidence", action="store_true", help="Only use with a private output outside Git")
    args = parser.parse_args()
    report = measure(args.resume_dir)
    if not args.include_private_evidence:
        def public_evidence(value):
            if isinstance(value, list):
                return [public_evidence(item) for item in value]
            if isinstance(value, dict):
                private = "source_hash" in value or ("start" in value and "context" in value)
                return {key: public_evidence(item) for key, item in value.items()
                        if not (private and key in {"quote", "task", "project_or_employer", "context"})}
            return value
        report = public_evidence(report)
        report["privacy"] = "Original resume quotations and employer contexts are omitted from the publishable comparison; verified hashes, line references and numerical results are retained."
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "documents": len(report["documents"]), "vacancies_per_resume": len(report["comparisons"][0]["rows"]),
        "category_changes": sum(c["category_changes"] for c in report["comparisons"])}, ensure_ascii=True))
