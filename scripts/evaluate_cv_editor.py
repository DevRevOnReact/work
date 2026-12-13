"""Reproducible, aggregate-only editorial comparison on three private local resume texts."""
import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
CASES=[
    ("Frontend","Frontend Developer","Requirements:\nReact and TypeScript required. Build responsive interfaces with CSS-in-JS (Emotion). Integrate RESTful APIs using Axios. Git and Vite workflow. React Router v7 navigation."),
    ("Full_Stack","Full Stack Python Developer","Requirements:\nPython FastAPI PostgreSQL and React TypeScript required. Build typed API integrations, payment workflows, reporting, filtering and role-based access. Docker and Redis preferred."),
    ("Applied_AI","Applied AI Engineer","Requirements:\nPython and LLM integration required. Build RAG retrieval with pgvector and structured outputs using Pydantic. Handle document imports with validation and retries. PostgreSQL, OCR and Elasticsearch preferred."),
]


def baseline(ref):
    command = ["git","-c","safe.directory="+ROOT.as_posix()]
    has_editor = subprocess.run(command+["cat-file","-e",ref+":backend/jobpilot/cv_editor.py"],
                                cwd=ROOT,capture_output=True).returncode == 0
    modules = ["cv_role","cv_pdf"] + (["cv_editor"] if has_editor else [])
    for name in modules:
        code=subprocess.check_output(["git","-c","safe.directory="+ROOT.as_posix(),"show",ref+":backend/jobpilot/"+name+".py"],cwd=ROOT,text=True,encoding="utf-8")
        for module in modules:
            code=code.replace(f"from .{module} import",f"from .{module}_baseline import")
        path=ROOT/".test-tmp"/(name+"_baseline.py")
        path.parent.mkdir(exist_ok=True)
        path.write_text(code,encoding="utf-8")
        spec=importlib.util.spec_from_file_location("jobpilot."+name+"_baseline",path)
        mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
    return sys.modules["jobpilot.cv_role_baseline"],sys.modules["jobpilot.cv_pdf_baseline"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir",type=Path,default=ROOT/"data/scoring-audit")
    parser.add_argument("--baseline-ref")
    parser.add_argument("--output",type=Path,default=ROOT/"data/cv-editor-evaluation.json")
    args=parser.parse_args()
    from jobpilot.cv_pdf import prepare_pdf
    from jobpilot.cv_editor import scorecard
    from jobpilot.cv_role import role_plan
    from jobpilot.domain import Profile,JobInput
    oldrole,oldpdf=baseline(args.baseline_ref) if args.baseline_ref else (None,None)
    results=[]
    for direction,title,description in CASES:
        profile=Profile(active_resume_id=direction,resume_text=(args.source_dir/("resume-"+direction+".txt")).read_text(encoding="utf-8"))
        vacancy=JobInput(provider="manual",external_id=direction,canonical_url="https://example.invalid/"+direction,
                        title=title,description=description,company="Fixture",location="Remote")
        _,selection,_=prepare_pdf(profile,vacancy,role_plan(profile,vacancy),[])
        quality=selection["quality"]
        result={"direction":direction,"pages":quality["pages"],"words":quality["words"],
                "reviewed_bullets":quality["reviewed_bullets"], "review_issues":quality["bullet_issues"],
                "skills_only_terms":quality["skills_only_terms"], "experience_terms":quality["experience_terms"],
                "after":{r["key"]:r["score"] for r in quality["criteria"]}}
        if oldrole:
            plan=oldrole.role_plan(profile,vacancy)
            if hasattr(oldpdf,"prepare_pdf"):
                blocks,_,content=oldpdf.prepare_pdf(profile,vacancy,plan,[])
            else:
                blocks,_=oldpdf.cv_document(profile,vacancy,plan,[])
                content=oldpdf.render_pdf(blocks)
            before=scorecard(blocks,vacancy,content)
            result["before"]={r["key"]:r["score"] for r in before["criteria"]}
            result["before_skills_only_terms"]=before["skills_only_terms"]
        results.append(result);print(json.dumps(result),flush=True)
    report={"method":"Same rule-based editorial rubric before/after; three private source resumes and synthetic role briefs. No inference, employer ATS decision or hiring-success measurement.",
            "baseline_ref":args.baseline_ref,"cases":results}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if any(min(row["after"].values())<9 or row["pages"]>2 for row in results):
        raise SystemExit("An editorial target was not met; inspect the aggregate report")


if __name__=="__main__":main()
