"""Editable discovery matrix and bounded source budgets, stored in candidate settings."""
from typing import Any

from pydantic import BaseModel, Field, field_validator


class SearchPolicy(BaseModel):
    initial_days: int = Field(default=30, ge=1, le=365)
    repeat_days: int = Field(default=7, ge=1, le=90)
    source_page_budget: int = Field(default=30, ge=1, le=150)
    per_query_pages: int = Field(default=5, ge=1, le=30)
    source_request_budget: int = Field(default=36, ge=1, le=150)
    adjacent_backend_enabled: bool = False
    geography: list[str] = Field(default_factory=lambda: ["", "georgia"], max_length=10)
    queries: dict[str, list[str]] = Field(default_factory=lambda: {
        "frontend": ["frontend react", "front-end typescript", "front end next.js", "product engineer react"],
        "fullstack": ["fullstack python", "full-stack react", "full stack fastapi", "software engineer python react"],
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


def policy_for(facts: dict[str, Any]) -> SearchPolicy:
    return SearchPolicy.model_validate(facts.get("search_policy") or {})
