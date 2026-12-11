"""Private training preparation rejects unreviewed or ungrounded examples."""
import importlib.util
import json
from pathlib import Path

import pytest

from test_cv_experience import edit_for, profile
from test_tailoring import job

spec=importlib.util.spec_from_file_location("cv_learning",Path(__file__).resolve().parents[2]/"scripts/prepare_cv_learning.py")
learning=importlib.util.module_from_spec(spec)
spec.loader.exec_module(learning)


def record(direction="frontend"):
    p=profile(direction).model_copy(update={"email":"private@example.invalid","phone":"555-secret"})
    return {"approved":True,"reviewer":"fixture-reviewer","profile":p.model_dump(),
            "vacancy":job().model_dump(mode="json"),"edits":[edit_for(p).model_dump()]}


def test_separate_directions_share_vacancy_holdout_and_contact_fields_are_excluded():
    rows=learning.approved_examples([record(d) for d in ["frontend","fullstack","applied_ai"]])
    assert {r[0] for r in rows}=={"frontend","fullstack","applied_ai"}
    assert len({r[1] for r in rows})==1 and len({r[2] for r in rows})==1
    assert "private@example.invalid" not in json.dumps(rows) and "555-secret" not in json.dumps(rows)
    for _,_,_,row in rows:
        answer=json.loads(row["messages"][-1]["content"])
        assert list(answer)==["achievement_1"]


@pytest.mark.parametrize("change", [{"approved":False},{"reviewer":""}])
def test_unapproved_outputs_cannot_become_training_examples(change):
    with pytest.raises(ValueError,match="approval"):
        learning.approved_examples([{**record(),**change}])


def test_cross_resume_fact_and_duplicate_vacancy_are_rejected():
    row=record();row["edits"]=record("fullstack")["edits"]
    with pytest.raises(ValueError,match="attribution"):
        learning.approved_examples([row])
    with pytest.raises(ValueError,match="Duplicate"):
        learning.approved_examples([record(),record()])
