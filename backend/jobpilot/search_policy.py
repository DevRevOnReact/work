"""Editable discovery matrix and bounded source budgets, stored in candidate settings."""
from typing import Any

from pydantic import BaseModel, Field, field_validator
from .domain import Profile


class SearchPolicy(BaseModel):
    initial_days: int = Field(default=30, ge=1, le=365)
    repeat_days: int = Field(default=7, ge=1, le=90)
    source_page_budget: int = Field(default=30, ge=1, le=150)
    per_query_pages: int = Field(default=5, ge=1, le=30)
    source_request_budget: int = Field(default=36, ge=1, le=150)
    adjacent_backend_enabled: bool = False
    geography: list[str] = Field(default_factory=lambda: ["georgia"], max_length=10)
    queries: dict[str, list[str]] = Field(default_factory=lambda: {
        "frontend": ["frontend", "front-end", "react", "next.js", "product engineer react"],
        "fullstack": ["full stack", "fullstack", "full-stack", "python react", "fastapi"],
        "applied_ai": ["applied ai engineer", "ai software engineer", "ai product engineer", "llm engineer", "RAG python", "software engineer llm api"],
        "backend": ["python backend", "backend developer fastapi", "python engineer api"],
    })

    @field_validator("queries")
    @classmethod
    def bounded_queries(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        if set(value) - {"frontend", "fullstack", "applied_ai", "backend"}:
            raise ValueError("Unsupported direction")
        if any(len(rows) > 30 or any(len(q) > 150 for q in rows) for rows in value.values()):
            raise ValueError("Use up to 30 short queries per direction")
        return {key: list(dict.fromkeys(q.strip() for q in rows if q.strip())) for key, rows in value.items()}

    @field_validator("geography")
    @classmethod
    def bounded_geography(cls, value: list[str]) -> list[str]:
        if any(len(country) > 80 for country in value):
            raise ValueError("Country name is too long")
        return list(dict.fromkeys(country.strip().casefold() for country in value))

    def plan(self, direction: str = "") -> list[dict[str, str]]:
        directions = [direction] if direction in self.queries else ["frontend", "fullstack", "applied_ai"]
        if not direction and self.adjacent_backend_enabled:
            directions.append("backend")
        # Round-robin avoids spending the full budget on the first direction/geography.
        rows = []
        for index in range(max((len(self.queries.get(d, [])) for d in directions), default=0)):
            for d in directions:
                queries = self.queries.get(d, [])
                if index < len(queries):
                    for country in self.geography or [""]:
                        rows.append({"direction": d, "query": queries[index][:150], "country": country[:80]})
        return rows

    def plan_for_profile(self, profile: Profile, direction: str = "") -> list[dict[str, str]]:
        from .matching_v3 import infer_direction
        from .candidate_evidence import extract_evidence
        direction = direction or infer_direction(profile)
        base = self.plan(direction)
        skills = extract_evidence(profile.resume_text, profile.resume_filename or "")["skills"]
        stacks = {
            "frontend": ["Vue", "React", "Next.js", "PixiJS", "WebGL", "TypeScript", "Angular"],
            "fullstack": ["Python", "React", "Vue", "FastAPI", "Next.js", "Node.js", "Django"],
            "applied_ai": ["RAG", "LLM", "Python", "PyTorch", "TensorFlow"],
            "backend": ["Python", "FastAPI", "Django", "Node.js", "Go", "Java", "Rust"],
        }
        suffix = {"frontend": "developer", "fullstack": "full stack", "applied_ai": "engineer", "backend": "backend"}
        derived = [{"direction": direction, "query": f"{skill} {suffix[direction]}", "country": country}
                   for skill in stacks.get(direction, []) if skill in skills
                   for country in self.geography or [""]]
        # Interleave general role names and this CV's stack before pagination.
        rows = []
        seen = set()
        for index in range(max(len(base), len(derived))):
            for group in (base, derived):
                if index < len(group):
                    row = group[index]
                    key = row["query"].casefold(), row["country"]
                    if key not in seen:
                        seen.add(key)
                        rows.append(row)
        return rows


def policy_for(facts: dict[str, Any]) -> SearchPolicy:
    return SearchPolicy.model_validate(facts.get("search_policy") or {})
