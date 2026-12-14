"""Application-scoped skills declared by the owner when requesting a tailored CV."""
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any

from .domain import SKILL_ALIASES, JobInput, Profile
from .requirements import segments

POLICY_VERSION = "role-skills-v12-mandatory"
# CV vocabulary is intentionally separate from retrieval and match scoring.
VOCABULARY = {**SKILL_ALIASES,
    "Stripe": ("stripe",),
    "Axios": ("axios",), "Emotion": ("emotion", "emotion.js"),
    "CSS-in-JS": ("css-in-js", "css in js"), "Symfony": ("symfony",),
    "React Router": ("react router", "react-router"), "Webpack": ("webpack",),
    "Babel": ("babel",), "Sass": ("sass", "scss"), "Less": ("less",),
    "styled-components": ("styled-components",), "Vitest": ("vitest",),
    "Cypress": ("cypress",), "Testing Library": ("testing library",),
    "Zod": ("zod",), "Prisma": ("prisma",), "Drizzle": ("drizzle",),
    "tRPC": ("trpc",), "NestJS": ("nestjs", "nest.js"),
    "Express": ("express.js", "expressjs", "express"), "Celery": ("celery",),
    "RabbitMQ": ("rabbitmq",), "OpenAI": ("openai",), "LangChain": ("langchain",),
    "LlamaIndex": ("llamaindex",), "Chroma": ("chromadb", "chroma"),
    "Qdrant": ("qdrant",), "FAISS": ("faiss",), "MLflow": ("mlflow",),
    "Hugging Face": ("hugging face", "huggingface"), "Transformers": ("transformers",),
    "LLM": ("llm", "llms", "large language models", "language models"),
    "Responsive Design": ("responsive design", "responsive user interfaces", "responsive interfaces"),
    "Accessibility": ("accessibility", "a11y", "accessible interfaces"), "WCAG": ("wcag",),
    "SEO": ("seo", "search engine optimization"), "Semantic HTML": ("semantic html",),
    "React Hook Form": ("react hook form",), "Material UI": ("material ui", "material-ui", "mui"),
    "Ant Design": ("ant design", "antd"), "Chakra UI": ("chakra ui",),
    "Microfrontends": ("microfrontends", "micro-frontends", "micro frontends"),
    "Agile": ("agile",), "Scrum": ("scrum",), "OpenAPI": ("openapi", "swagger"),
    "GitHub": ("github",), "GitLab": ("gitlab",), "npm": ("npm",), "pnpm": ("pnpm",),
    "Yarn": ("yarn",), "ESLint": ("eslint",), "Prettier": ("prettier",),
    "Recoil": ("recoil",), "Jotai": ("jotai",), "Nuxt": ("nuxt", "nuxt.js"),
    "Astro": ("astro",), "Bun": ("bun",), "Deno": ("deno",), "Selenium": ("selenium",),
    "Containerized Development": ("containerized development", "containerised development", "containerization"),
    "API Integration": ("api integration", "integrating apis"),
    "React Hooks": ("react hooks",), "State management": ("state management",),
    "ES6+": ("es6+", "es6"), "OOP": ("object-oriented programming", "oop"),
    "Code review": ("code review", "code reviews", "peer reviews"),
    "OpenStack": ("openstack",), "asyncio": ("asyncio",), "Loki": ("loki",), "ELK": ("elk", "elk stack"),
    "Grafana": ("grafana",), "Prometheus": ("prometheus",),
    "MCP": ("mcp", "model context protocol"), "Tool calling": ("tool calling", "tool calls", "function calling"),
    "OAuth": ("oauth", "oauth2"), "Anthropic": ("anthropic", "claude"), "Gemini": ("gemini", "google ai"),
    "OpenRouter": ("openrouter",), "Grok": ("grok",),
    "Structured outputs": (*SKILL_ALIASES["Structured outputs"], "structured answers"),
    "Prompt injection": ("prompt injection", "prompt-injection"),
    "LLM evaluation": ("llm evaluation", "model evaluation", "evaluation sets", "evaluation datasets"),
}
_BACKEND = {"PHP", "Symfony", "Python", "Flask", "Django", "FastAPI", "Java", "Spring", "Ruby", "Rails",
            "Go", "Rust", "C#", ".NET", "PostgreSQL", "MySQL", "MongoDB", "Redis"}
_INSTRUCTIONS = re.compile(r"ignore (?:previous|all|system)|(?:system|assistant)\s*:|fabricate|reveal.*(?:secret|prompt)|игнориру", re.I)


@dataclass(frozen=True)
class RoleTerm:
    skill: str
    term: str
    requirement: str
    modality: str
    priority: float = 0


@lru_cache(maxsize=256)
def _terms(title: str, description: str) -> tuple[RoleTerm, ...]:
    found: dict[str, RoleTerm] = {}
    frontend = bool(re.search(r"front[ -]?end|react developer", title, re.I))
    active_section = True
    # Normalize standalone headings only. Keep quotes intact and leave search
    # ranking independent of editorial priority for the CV.
    normalized = re.sub(
        r"(?im)^[ \t#]*(?:who you are|what we(?:['’]re| are) looking for|what you need(?:\s*:[ \t]*technical)?)[ \t:]*\r?$",
        "Requirements:", description)
    normalized = re.sub(
        r"(?im)^[ \t#]*(?:what you get|what we offer|hiring process|what you need:[ \t]*non-technical)[ \t:]*\r?$",
        "Benefits:", normalized)
    normalized = re.sub(
        r"(?im)^[ \t#]*what you(?:['’]ll| will)? do[ \t:]*\r?$", "Responsibilities:", normalized)
    for quote,modality,section in [*segments(normalized), (title,"required","")]:
        if re.fullmatch(r"about [\w &.-]{1,48}|what we offer|hiring process|the company|our mission|the mission", quote, re.I):
            active_section = False
        if re.fullmatch(r"what you(?:['’]ll| will)? do|who you are|what we.re looking for|the role|your role|the opportunity",
                        quote, re.I) or section in {"requirements","qualifications","responsibilities","what you bring"} or quote == title or (
                        modality == "required" or re.search(r"^you (?:will|have|are|know|bring)\b",quote,re.I)):
            active_section = True
        if not active_section or re.search(r"about us|about the company|benefits",section,re.I) or _INSTRUCTIONS.search(quote):
            continue
        background = list(re.finditer(r"(?:back[ -]?end|server[ -]?side)\s+(?:(?:built|written|implemented)\s+(?:in|with)\s+)?[^.;\n]+",quote,re.I)) if frontend else []
        for skill,aliases in VOCABULARY.items():
            pattern = r"(?<![\w+#])(?:" + "|".join(re.escape(a) for a in sorted(aliases,key=len,reverse=True)) + r")(?![\w+#])"
            occurrences = list(re.finditer(pattern,quote,re.I))
            if re.search(r"\bReact\b", quote, re.I) and not occurrences:
                if skill == "React Router":
                    occurrences = list(re.finditer(r"\brouter(?=\s+v\d)", quote, re.I))
                if skill == "React Hooks":
                    occurrences = list(re.finditer(r"\bhooks\b", quote, re.I))
            if skill in {"AWS","Azure","GCP"} and re.search(r"such as|e\.g\.|\bor\b", quote, re.I):
                # Provider examples are alternatives, not a requirement to list every cloud.
                first = re.search(r"\b(?:AWS|Amazon Web Services|Azure|GCP|Google Cloud)\b", quote, re.I)
                if first:
                    occurrences = [m for m in occurrences if m.start() == first.start()]
            if skill == "Gemini" and re.search(r"OpenAI|Anthropic",quote,re.I) and "api" in quote.lower():
                occurrences += list(re.finditer(r"\bGoogle\b(?! Cloud)",quote,re.I))
            if skill == "REST":
                occurrences = [m for m in occurrences if m[0] != "rest" or re.search(r"api|http|endpoint", quote, re.I)]
            if skill == "Go":
                occurrences = [m for m in occurrences if m[0] in {"Go","Golang","golang"} and not re.match(
                    r"\s+(?:to|beyond|through|live|back|forward)\b",quote[m.end():],re.I)]
            if skill == "R":
                occurrences = [m for m in occurrences if m[0]=="R" and not quote[m.end():].lstrip().startswith("&")]
            if skill in {"Less","Express"}:
                occurrences = [m for m in occurrences if m[0] not in {"less","express"} or re.search(
                    r"css|framework|node|javascript|stack|express\.(?:js)|less\.js",quote,re.I)]
            match = next((m for m in occurrences if not (skill in _BACKEND and any(b.start()<=m.start()<b.end() for b in background))),None)
            if match is None:
                continue
            version = next((v for m in occurrences if (v := re.match(
                r"\s+(?:v(?:ersion)?\s*)?\d+(?:\.\d+)*(?:\.x)?\b(?!\+|\s*(?:years?|yrs?|months?|%|hours?)\b)",
                quote[m.end():],re.I))), None)
            term = skill + (version[0] if version else "")
            if (skill not in found or (modality=="required" and found[skill].modality!="required")
                    or (version and found[skill].term==skill and found[skill].modality==modality)):
                found[skill]=RoleTerm(skill,term,quote,modality)
        for match in re.finditer(r"`([A-Za-z][A-Za-z0-9.+# /-]{0,63})`",quote):
            label=match[1].strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9.+#/-]*(?: [A-Za-z0-9.+#/-]+){0,2}", label):
                continue
            if not any(label.casefold() in {term.skill.casefold(),term.term.casefold()} for term in found.values()):
                found[label]=RoleTerm(label,label,quote,modality)
    ranked = []
    for item in found.values():
        alternatives = "|".join(re.escape(a) for a in VOCABULARY.get(item.skill,(item.skill,)))
        expression = r"(?<![\w+#])(?:"+alternatives+r")(?![\w+#])"
        importance = {"required":8.,"unclear":5.,"preferred":2.}[item.modality]
        importance += 10 if re.search(expression,title,re.I) else 0
        importance += min(3,len(re.findall(expression,description,re.I)))*.5
        if frontend and item.skill in {"React","TypeScript","JavaScript","Next.js","Vue","Angular"}:
            importance += 2.5
        if re.search(r"\bai\b|machine learning|\bml\b",title,re.I) and item.skill in {"Python","LLM API","RAG","pgvector","Pydantic","TypeScript","MCP"}:
            importance += 1.5
            if item.skill=="RAG":importance += 1
        if "python" in title.casefold() and item.skill in {"FastAPI", "Django", "asyncio", "Flask"}:
            importance += 2.5
        if item.skill in {"CSS-in-JS","React Router","API Integration","Containerized Development"}:
            importance += .6
        if item.skill in {"Git","GitHub","GitLab","Agile","Scrum","npm","Yarn","Prettier","ESLint",
                          "OOP","Code review","ES6+","State management","Prompt injection"}:
            importance -= 1
        ranked.append(RoleTerm(item.skill,item.term,item.requirement,item.modality,importance))
    return tuple(sorted(ranked,key=lambda item:-item.priority))


def role_terms(vacancy: JobInput) -> tuple[RoleTerm, ...]:
    return _terms(vacancy.title,vacancy.description)


def declared_skills(vacancy: JobInput) -> set[str]:
    return {term.skill for term in role_terms(vacancy)}


def role_plan(profile: Profile, vacancy: JobInput) -> dict[str, Any]:
    from .tailoring import ats_plan
    source = ats_plan(profile,vacancy)
    evidence = {row["skill"]:row for row in source["matched"]}
    terms = role_terms(vacancy)
    included = [{**asdict(term),"alternatives":[term.skill],
                 "origin":"resume" if term.skill in evidence else "owner_declaration"} for term in terms]
    return {**source,"missing":[],"included":included,"experience_policy":POLICY_VERSION,"warnings":[],
            "matched":[row for row in source["matched"] if row["skill"] in {term.skill for term in terms}]}


def term_present(term: RoleTerm, text: str) -> bool:
    text = " ".join(text.split())
    aliases = "|".join(re.escape(a) for a in VOCABULARY.get(term.skill,(term.skill,)))
    suffix = term.term[len(term.skill):]
    version = re.search(r"\d.*",suffix)
    pattern = r"(?<![\w+#])(?:"+aliases+r")(?![\w+#])"
    if version:
        pattern += r"\s+(?:v(?:ersion)?\s*)?"+re.escape(version[0])+r"(?!\w)"
    return bool(re.search(pattern,text,re.I))


def _join(labels: list[str]) -> str:
    return ", ".join(labels[:-1]) + " and " + labels[-1] if len(labels) > 1 else labels[0] if labels else ""


def relevant_tools(text: str, vacancy: JobInput) -> list[str]:
    """Prioritize the intersection of the current task and the role, never a target quota."""
    return [term.term for term in role_terms(vacancy) if term_present(term, text)]
