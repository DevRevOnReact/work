"""Read-only production evaluation. Print aggregates, never private resume text."""
import argparse
import importlib.util
import json
import sys
from io import BytesIO
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def load_preview(folder):
    for name in ["cv_experience", "cv_pdf"]:
        spec = importlib.util.spec_from_file_location("jobpilot." + name, folder / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview-module-folder", type=Path)
    parser.add_argument("--no-model",action="store_true")
    args = parser.parse_args()
    if args.preview_module_folder:
        load_preview(args.preview_module_folder)
    from pypdf import PdfReader
    from sqlalchemy import select
    from jobpilot import cv_experience
    from jobpilot.cv_pdf import prepare_pdf
    from jobpilot.cv_role import role_plan
    from jobpilot.db import SessionLocal
    from jobpilot.domain import JobInput, Profile
    from jobpilot.models import Candidate, SavedSearch
    from jobpilot.tailoring import ats_plan, resume_contexts
    original_validate = cv_experience.validate_edits
    errors = []
    def validate(*values,**kwargs):
        try:
            original_validate(*values,**kwargs)
        except ValueError as exc:
            errors.append(str(exc))
            raise
    cv_experience.validate_edits = validate
    reports = []
    with SessionLocal() as db:
        candidate = db.get(Candidate,1)
        contexts = resume_contexts(db,Profile.model_validate(candidate.facts if candidate else {}))
        for resume,profile in contexts:
            rows = [item for search in db.scalars(select(SavedSearch).where(SavedSearch.resume_id==resume.id))
                    for item in (search.results or []) if item.get("description")]
            if not rows:
                continue
            row = next((r for r in rows if "motu" in r.get("company", "").lower()),rows[0])
            vacancy = JobInput.model_validate(row)
            before = len(errors);start=monotonic()
            edits,note=([],"") if args.no_model else cv_experience.suggest_experience(profile,vacancy)
            blocks,selection,content=prepare_pdf(profile,vacancy,role_plan(profile,vacancy),[e.model_dump() for e in edits])
            pdf=PdfReader(BytesIO(content))
            text="\n".join(b.text for b in blocks)
            report={"direction":cv_experience.direction_for(profile),"seconds":round(monotonic()-start,2),
                "source_facts":len(cv_experience.experience_facts(profile)),"adapted_achievements":len(edits),
                "employers_adapted":len({e.employer for e in edits}),"fallback":bool(note),
                "validation_errors":errors[before:],"pages":len(pdf.pages),"words":selection["words"],
                "separate_cases_absent":not any(h in text for h in ["Selected Projects","Delivery approach","Additional experience"]),
                "unassigned_source_projects":sum(p["target"].startswith("Unassigned:") for p in selection["project_placements"]),
                "quality":{r["key"]:r["score"] for r in selection["quality"]["criteria"]}}
            reports.append(report)
            print(json.dumps(report),flush=True)
        db.rollback()
    if len(reports)!=3 or any(r["fallback"] or not r["separate_cases_absent"] for r in reports):
        raise SystemExit("CV evaluation did not pass all three directions")


if __name__=="__main__":
    main()
