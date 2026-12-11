"""Application-scoped skills declared by the owner when requesting a tailored CV."""
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any

from .domain import SKILL_ALIASES, JobInput, Profile
from .requirements import segments

POLICY_VERSION = "owner-declared-role-experience-v1"
# CV vocabulary is intentionally separate from retrieval and match scoring.
VOCABULARY = {**SKILL_ALIASES,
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
    "LLM": ("llm", "llms", "large language models"),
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


@lru_cache(maxsize=256)
def _terms(title: str, description: str) -> tuple[RoleTerm, ...]:
    found: dict[str, RoleTerm] = {}
    frontend = bool(re.search(r"front[ -]?end|react developer", title, re.I))
    for quote,modality,section in [*segments(description), (title,"required","")]:
        if re.search(r"about us|about the company|benefits",section,re.I) or _INSTRUCTIONS.search(quote):
            continue
        background = list(re.finditer(r"(?:back[ -]?end|server[ -]?side)\s+(?:(?:built|written|implemented)\s+(?:in|with)\s+)?[^.;\n]+",quote,re.I)) if frontend else []
        for skill,aliases in VOCABULARY.items():
            pattern = r"(?<![\w+#])(?:" + "|".join(re.escape(a) for a in sorted(aliases,key=len,reverse=True)) + r")(?![\w+#])"
            occurrences = list(re.finditer(pattern,quote,re.I))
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
            version = re.match(r"\s+(?:v(?:ersion)?\s*)?\d+(?:\.\d+)*(?:\.x)?\b",quote[match.end():],re.I)
            term = skill + (version[0] if version else "")
            if skill not in found or (modality=="required" and found[skill].modality!="required"):
                found[skill]=RoleTerm(skill,term,quote,modality)
        for match in re.finditer(r"`([A-Za-z][A-Za-z0-9.+# /-]{0,63})`",quote):
            label=match[1].strip()
            if not any(label.casefold() in {term.skill.casefold(),term.term.casefold()} for term in found.values()):
                found[label]=RoleTerm(label,label,quote,modality)
    return tuple(sorted(found.values(),key=lambda term:({"required":0,"unclear":1,"preferred":2}[term.modality],term.skill)))


def role_terms(vacancy: JobInput) -> tuple[RoleTerm, ...]:
    return _terms(vacancy.title,vacancy.description)


def declared_skills(vacancy: JobInput) -> set[str]:
    return {term.skill for term in role_terms(vacancy)}


def without_role_versions(text: str, vacancy: JobInput) -> str:
    for term in role_terms(vacancy):
        if term.term != term.skill:
            version = re.search(r"\d.*",term.term[len(term.skill):])
            assert version
            aliases = "|".join(re.escape(a) for a in VOCABULARY.get(term.skill,(term.skill,)))
            text = re.sub(r"(?<!\w)(?:"+aliases+r")\s+(?:v(?:ersion)?\s*)?"+re.escape(version[0])+r"(?!\w)",term.skill,text,flags=re.I)
    return text


def role_plan(profile: Profile, vacancy: JobInput) -> dict[str, Any]:
    from .tailoring import ats_plan
    source = ats_plan(profile,vacancy)
    evidence = {row["skill"]:row for row in source["matched"]}
    terms = role_terms(vacancy)
    included = [{**asdict(term),"alternatives":[term.skill],
                 "origin":"resume" if term.skill in evidence else "owner_declaration"} for term in terms]
    return {**source,"missing":[],"included":included,"experience_policy":POLICY_VERSION,"warnings":[],
            "matched":[row for row in source["matched"] if row["skill"] in {term.skill for term in terms}]}


_GROUPS = [
    ({"React Router"}, ("navigation","checkout","signup","routes","editor"), "Implemented application navigation with {}."),
    ({"REST","Axios","GraphQL","WebSockets","TanStack Query"}, ("api","request","data","integration","cache"), "Integrated application data flows using {}."),
    ({"CSS","CSS-in-JS","Emotion","Sass","Less","styled-components","Tailwind","Responsive Design","Accessibility","WCAG","HTML","Semantic HTML","Material UI","Chakra UI","Ant Design"},
     ("interface","components","ui","form","design","editor"), "Delivered product interfaces using {}."),
    ({"Vite","Webpack","Babel","Git","GitHub","GitLab","npm","pnpm","Yarn","ESLint","Prettier","CI/CD","Docker","Agile","Scrum"},
     ("delivery","components","features","workflow","deployment","storybook"), "Maintained development and delivery workflows with {}."),
    ({"Jest","Vitest","Cypress","Testing Library","Playwright"}, ("form","interface","component","ui","testing"), "Tested application behavior with {}."),
    ({"Python","PHP","Symfony","Flask","Django","FastAPI","SQL","PostgreSQL","SQLAlchemy","MySQL","MongoDB","Redis","Prisma","Drizzle","Celery","RabbitMQ","OpenAPI"},
     ("api","report","data","payment","jobs","access"), "Implemented service and data workflows using {}."),
    ({"LLM","LLM API","OpenAI","LangChain","LlamaIndex","RAG","pgvector","BM25","Elasticsearch","Qdrant","Chroma","FAISS","Transformers","Hugging Face","OCR","CatBoost","PyTorch","TensorFlow","MLflow"},
     ("llm","generation","retrieval","search","model","classifier","document"), "Delivered AI application workflows using {}."),
]


def term_present(term: RoleTerm, text: str) -> bool:
    aliases = "|".join(re.escape(a) for a in VOCABULARY.get(term.skill,(term.skill,)))
    suffix = term.term[len(term.skill):]
    version = re.search(r"\d.*",suffix)
    pattern = r"(?<![\w+#])(?:"+aliases+r")(?![\w+#])"
    if version:
        pattern += r"\s+(?:v(?:ersion)?\s*)?"+re.escape(version[0])+r"(?!\w)"
    return bool(re.search(pattern,text,re.I))


def complete_experience(details: dict[int,str], vacancy: JobInput) -> dict[int,str]:
    """Put all owner-declared role terms into existing employment bullets, including fallback PDFs."""
    if not details:
        return {}
    text = "\n".join(details.values())
    missing = [term for term in role_terms(vacancy) if not term_present(term,text)]
    output = dict(details)
    for skills,anchors,template in [*_GROUPS, ({term.skill for term in missing}, ("product","application","built","implemented"), "Delivered application features with {}.")]:
        batch = [term for term in missing if term.skill in skills]
        if not batch:
            continue
        index = max(details,key=lambda i: (sum(bool(re.search(r"\b"+re.escape(anchor),details[i],re.I)) for anchor in anchors),-len(output[i]),-i))
        prose = {"Responsive Design":"responsive design","Accessibility":"accessibility",
                 "Semantic HTML":"semantic HTML","Microfrontends":"microfrontends"}
        labels = [prose.get(term.term,term.term) for term in batch]
        tools = labels[0] if len(labels)==1 else ", ".join(labels[:-1])+" and "+labels[-1]
        output[index] = output[index].rstrip()+" "+template.format(tools)
        missing = [term for term in missing if term not in batch]
    return output
