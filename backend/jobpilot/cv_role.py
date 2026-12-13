"""Application-scoped skills declared by the owner when requesting a tailored CV."""
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any

from .domain import SKILL_ALIASES, JobInput, Profile
from .requirements import segments

POLICY_VERSION = "owner-declared-role-experience-v3-context"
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
    for quote,modality,section in [*segments(description), (title,"required","")]:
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


# Prefer an actual implementation boundary over a generic occurrence of "built" or "API".
# The same placement rules guide model rewrites and the deterministic offline path.
_GROUPS = [
    ("state", {"State management", "React Hooks"}, r"editor|state|draft|form|undo|progress"),
    ("review", {"Code review"}, r"mentor\w*|review\w*|debugging|storybook|team"),
    ("providers", {"OpenAI", "Anthropic", "Gemini", "Grok", "OpenRouter"}, r"providers?|callbacks?|generation|models?"),
    ("tools", {"MCP", "Tool calling"}, r"assistant|tools?|actions?|status|operator"),
    ("eval", {"LLM evaluation", "Prompt injection"}, r"classifier|llm|assistant|evaluat\w*|review|prediction"),
    ("auth", {"OAuth"}, r"sign-in|authentication|signup|login|accounts?|session"),
    ("monitoring", {"Grafana", "Prometheus", "Loki", "ELK", "Sentry"}, r"trace|investigat\w*|fail\w*|monitor\w*|logs?"),
    ("cloud", {"AWS", "Azure", "GCP", "OpenStack", "Terraform"}, r"service|cluster|deploy\w*|server|jobs?|api|endpoints?"),
    ("async", {"asyncio", "RabbitMQ", "Celery", "Kafka"}, r"generation|jobs?|queues?|callbacks?|retries|workers?"),
    ("navigation", {"React Router"}, r"checkout|signup|navigation|routes?|editor|sign-in"),
    ("api", {"REST", "Axios", "GraphQL", "WebSockets", "TanStack Query", "API Integration", "tRPC", "OpenAPI"},
     r"requests?|api|endpoints?|integration|cache|caching|fetch"),
    ("style", {"CSS", "CSS-in-JS", "Emotion", "Sass", "Less", "styled-components", "Tailwind", "Responsive Design",
               "Accessibility", "WCAG", "HTML", "Semantic HTML", "Material UI", "Chakra UI", "Ant Design"},
     r"forms?|layouts?|interfaces?|tables?|components?|pages?|design|responsive"),
    ("ui", {"React", "TypeScript", "JavaScript", "ES6+", "Next.js", "Vue", "Angular", "Recoil", "Jotai", "Zustand",
            "Redux", "React Hook Form", "React Native", "SSR", "SSG", "Storybook", "Strapi"},
     r"react|components?|forms?|editor|interfaces?|render|pages?|frontend"),
    ("build", {"Vite", "Webpack", "Babel", "Git", "GitHub", "GitLab", "npm", "pnpm", "Yarn", "ESLint", "Prettier",
               "CI/CD", "Docker", "Containerized Development", "Kubernetes"},
     r"build|releases?|delivery|deployment|pipelines?|storybook|splitting|frontend|testing"),
    ("tests", {"Jest", "Vitest", "Cypress", "Testing Library", "Playwright", "Selenium"},
     r"forms?|interface|components?|regressions?|testing|validation|checkout"),
    ("contracts", {"Pydantic", "Structured outputs", "Zod"},
     r"typed|schema|contracts?|structured|validat\w*|output|classifier|mappings?|plans?"),
    ("retrieval", {"RAG", "pgvector", "BM25", "Elasticsearch", "Qdrant", "Chroma", "FAISS", "LlamaIndex"},
     r"retriev\w*|search|vectors?|pgvector|procedures?|documents?|embeddings?|bm25"),
    ("models", {"LLM", "LLM API", "LangChain", "Transformers", "Hugging Face", "OCR",
                "CatBoost", "PyTorch", "TensorFlow", "MLflow"},
     r"llm|generation|providers?|models?|classifier|predictions?|ocr|assistant"),
    ("cache", {"Redis"}, r"cach\w*|frequent reads|queries|repeated|session"),
    ("storage", {"SQL", "PostgreSQL", "SQLAlchemy", "MySQL", "MongoDB", "Prisma", "Drizzle"},
     r"sql|queries|reports?|reporting|database|persistence|storage|rows"),
    ("backend", {"Python", "PHP", "Symfony", "OOP", "Flask", "Django", "FastAPI", "Node.js",
                 "Go", "Java", "Spring", "NestJS", "Express", "Ruby", "Rails", "Rust", "C#", ".NET"},
     r"apis?|endpoints?|payment|jobs|access|fastapi|flask|server|workers?|services?"),
]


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


def _fit(text: str, pattern: str) -> int:
    return len(set(re.findall(r"\b(?:" + pattern + r")\b", text.casefold())))


def relevant_tools(text: str, vacancy: JobInput) -> list[str]:
    """Only invite the writer to use tools related to this source task."""
    fitting = {skill for _, skills, pattern in _GROUPS if _fit(text, pattern) for skill in skills}
    return [t.term for t in role_terms(vacancy) if t.skill in fitting or term_present(t, text)][:4]


def _integrate(text: str, kind: str, batch: list[RoleTerm]) -> str:
    original = text.rstrip()
    labels = {term.skill: term.term for term in batch}
    if "CSS-in-JS" in labels and labels.get("CSS") == "CSS":
        del labels["CSS"]
    if "LLM API" in labels and labels.get("LLM") == "LLM":
        del labels["LLM"]
    if "Emotion" in labels and "CSS-in-JS" in labels:
        labels["CSS-in-JS"] += " (" + labels.pop("Emotion") + ")"
    if "REST" in labels and labels["REST"] == "REST":
        labels["REST"] = "REST APIs"
    if labels.get("LLM API") == "LLM API":
        labels["LLM API"] = "LLM APIs"

    def add(sentence: str) -> str:
        if not original:
            return sentence + "."
        return original + ("" if original.endswith((".", "!", "?")) else ".") + " " + sentence + "."

    def subject(pattern: str, default: str) -> str:
        match = re.search(r"\b(?:" + pattern + r")\b", text, re.I)
        return match[0].lower() if match else default

    tools = _join(list(labels.values()))
    if kind == "state":
        target = subject(r"editor|draft|form|checkout", "UI")
        if "React Hooks" in labels:
            return add(f"Used React Hooks for {target} state management")
        return add(f"Separated {target} state management from rendering")
    if kind == "review":
        return add("Checked changes for regressions during code reviews")
    if kind == "providers":
        if "OpenRouter" in labels and len(labels) > 1:
            gateway = labels.pop("OpenRouter")
            return add(f"Integrated {_join(list(labels.values()))} models through {gateway}")
        return add("Integrated the " + tools + (" APIs" if len(labels) > 1 else " API"))
    if kind == "tools":
        if "MCP" in labels:
            return add("Exposed server actions through MCP for model tool calls" if "Tool calling" in labels else
                       "Exposed server actions through an MCP server")
        return add("Validated tool calls before running actions")
    if kind == "eval":
        if "Prompt injection" in labels:
            return add("Added prompt injection cases to LLM evaluation sets" if "LLM evaluation" in labels else
                       "Tested model responses against prompt injection attempts")
        return add("Compared model responses against LLM evaluation sets")
    if kind == "auth":
        return add(f"Handled sign-in through {tools}")
    if kind == "monitoring":
        logs = _join([v for k, v in labels.items() if k in {"Loki", "ELK", "Sentry"}])
        metrics = _join([v for k, v in labels.items() if k in {"Grafana", "Prometheus"}])
        if logs and metrics:
            if "Prometheus" in labels and "Grafana" in labels:
                return add(f"Correlated {logs} logs with Prometheus metrics in Grafana")
            return add(f"Traced failures using logs in {logs} and metrics from {metrics}")
        return add(f"Investigated errors with {logs}" if logs else f"Monitored service metrics with {metrics}")
    if kind == "cloud":
        return add("Provisioned compute resources using " + tools)
    if kind == "async":
        runtime = labels.pop("asyncio", None)
        if runtime and labels:
            return add("Processed queued jobs from " + _join(list(labels.values())) + " with asyncio workers")
        return add("Processed background jobs with " + tools)
    if kind == "style":
        responsive = labels.pop("Responsive Design", None)
        accessible = labels.pop("Accessibility", None)
        target = subject(r"tables|forms|components|pages|interfaces|layouts", "layouts")
        tools = _join(list(labels.values()))
        if responsive:
            if not accessible and re.search(r"\btables, forms, and filters\b", original):
                return re.sub(r"\btables, forms, and filters\b", "tables, forms, and filters with responsive design"
                              + (" in " + tools if tools else ""), original, count=1)
            line = "Built responsive interfaces" + (" for the " + target if target in {"tables", "forms"} else "")
        elif accessible:
            line = "Improved accessibility for the " + target
        else:
            line = "Styled the " + target
        if tools:
            line += " with " + tools
        if responsive and accessible:
            line += " and checked keyboard accessibility"
        return add(line)
    if kind == "api":
        integration = labels.pop("API Integration", None)
        if set(labels) == {"REST"} and not integration and re.search(r"\bFastAPI endpoints\b", original):
            return re.sub(r"\bFastAPI endpoints\b", "REST endpoints in FastAPI", original, count=1)
        if "Axios" in labels and "REST" in labels:
            client = labels.pop("Axios")
            rest = labels.pop("REST").removesuffix(" APIs")
            line = f"Used {client} for {rest} API integration" if integration else f"Sent {rest} API requests through {client}"
            return add(line + (" alongside " + _join(list(labels.values())) if labels else ""))
        tools = _join(list(labels.values()))
        if integration:
            return add("Handled API integration" + (" with " + tools if tools else " for the client"))
        return add("Connected the client to " + tools if tools == "REST APIs" else "Handled client requests with " + tools)
    if kind == "build":
        container = labels.pop("Containerized Development", None)
        git = labels.pop("Git", None)
        tools = _join(list(labels.values()))
        if tools:
            if set(labels) <= {"Vite", "Webpack", "Babel"}:
                line = "Configured " + tools + " builds"
            elif {"Docker", "Kubernetes"} <= labels.keys():
                line = f"Packaged the service with {labels.pop('Docker')} and deployed it to {labels.pop('Kubernetes')}"
                if labels:
                    line += " through " + _join(list(labels.values()))
            elif set(labels) == {"Docker"}:
                line = "Packaged the application in " + tools + " containers"
            else:
                line = "Configured builds with " + tools
            if git:
                line += " for each " + git + " branch"
        elif git:
            line = "Reviewed changes in Git"
        else:
            line = "Ran local builds"
        if container:
            line += " in a containerized development environment"
        return add(line)
    if kind == "navigation":
        target = subject(r"checkout|signup|editor|sign-in", "application")
        return add(f"Managed {target} routes with {tools}")
    if kind == "ui":
        if "ES6+" in labels and "JavaScript" in labels:
            labels["JavaScript"] += " (" + labels.pop("ES6+") + ")"
            tools = _join(list(labels.values()))
        if set(labels) <= {"TypeScript", "JavaScript"}:
            match = re.search(r"\b(React (?:song )?editor|reporting interfaces|user interfaces|React forms|"
                              r"filter components|shared components|React components|React sites)\b", original)
            if match:
                return original[:match.end()] + " in " + tools + original[match.end():]
        target = subject(r"editor|forms|pages|tables|dashboard|components|filters|interfaces", "UI")
        return add(f"Built the {target} with {tools}")
    if kind == "contracts":
        structured = labels.pop("Structured outputs", None)
        if structured and re.search(r"\bPydantic validates its output\b", original):
            return original.replace("Pydantic validates its output", "Pydantic validates its structured outputs")
        target = "structured outputs" if structured else subject(r"request contracts|requests|model output|inputs|responses", "request payloads")
        tools = _join(list(labels.values()))
        return add("Validated " + target + (" with " + tools if tools else " against the expected schema"))
    if kind == "retrieval":
        if "RAG" in labels:
            labels.pop("RAG")
            index = _join(list(labels.values()))
            if re.search(r"\bretrieves procedures\b", original, re.I) and not index:
                return re.sub(r"\bretrieves procedures\b", "retrieves procedures for RAG", original, count=1, flags=re.I)
            return add("Retrieved context for RAG" + (" using " + index if index else " from indexed documents"))
        return add("Indexed documents for search with " + tools)
    if kind == "models":
        target = subject(r"classifier|assistant|editor|import|model|generation jobs", "application")
        return add(f"Integrated {tools} into the {target}")
    if kind == "cache":
        if re.search(r"\bcached frequent reads\b", original, re.I):
            return re.sub(r"\bcached frequent reads\b", "cached frequent reads in " + tools, original, count=1, flags=re.I)
        return add("Cached repeated queries in " + tools)
    if kind == "backend":
        if "OOP" in labels:
            labels.pop("OOP")
            return add("Applied object-oriented programming to " + (_join(list(labels.values())) + " services" if labels else "the service layer"))
        if tools == "Python" and re.search(r"\b(FastAPI|Flask)\b", original):
            if re.search(r"\b(?:FastAPI|Flask),", original):
                return re.sub(r"\b(FastAPI|Flask),", r"Python, \1,", original, count=1)
            if "FastAPI endpoints" in original:
                return original.replace("FastAPI endpoints", "FastAPI endpoints in Python", 1)
            return re.sub(r"\b(FastAPI|Flask)\b", r"Python and \1", original, count=1)
        target = subject(r"reporting APIs|payment processing|endpoints|API handlers|backend services", "service layer")
        target = target.replace("apis", "APIs").replace("api ", "API ")
        return add(f"Implemented the {target} in {tools}")
    if kind == "storage":
        return add("Queried reporting data using " + tools)
    if kind == "tests":
        target = subject(r"forms|checkout|validation|sign-in|filters|components", "user flows")
        return add(f"Tested {target} with {tools}")
    target = subject(r"editor|dashboard|application|service|reporting|import|client|components", "application")
    return add(f"Used {tools} for the {target}")


def complete_experience(details: dict[int, str], vacancy: JobInput) -> dict[int, str]:
    """Anchor related tools to the same task and balance additions across competing tasks."""
    if not details:
        return {}
    output = dict(details)
    additions = dict.fromkeys(details, 0)
    terms = role_terms(vacancy)
    # Upgrade an existing named tool in its most recent task instead of adding
    # a second occurrence to an older, shorter bullet.
    for term in terms:
        if term.term != term.skill and not any(term_present(term, line) for line in output.values()):
            pattern = r"(?<![\w+#])" + re.escape(term.skill) + r"(?![\w+#]|\s+(?:v?\d|Query|Router|Native|Hooks))"
            index_match = next((i for i in output if re.search(pattern, output[i], re.I)), None)
            if index_match is not None:
                output[index_match] = re.sub(pattern, lambda _: term.term, output[index_match], count=1, flags=re.I)
    for kind, skills, pattern in [*_GROUPS, ("other", {t.skill for t in terms}, "application|product|client|service")]:
        group = [term for term in terms if term.skill in skills]
        while group:
            existing = "\n".join(output.values())
            group = [t for t in group if not term_present(t, existing)]
            if not group:
                break
            chunk, group = group[:4], group[4:]

            def score(i: int) -> tuple[float, int, int]:
                fit = _fit(details[i], pattern)
                if kind == "contracts" and any(t.skill == "Structured outputs" for t in chunk):
                    fit += 5 * bool(re.search(r"classifier|output|LLM|assistant|reporting plans", details[i], re.I))
                if kind in {"eval", "tools", "providers", "contracts"}:
                    fit -= 8 * bool(re.search(r"CatBoost|shipment prediction|checkpoints", details[i], re.I))
                if kind == "eval":
                    fit += 5 * bool(re.search(r"classifier|assistant|LLM", details[i], re.I))
                if kind == "navigation":
                    fit += 3 * bool(re.search(r"signup|checkout|editor", details[i], re.I))
                if kind == "retrieval" and any(t.skill == "RAG" for t in chunk):
                    fit += 6 * bool(re.search(r"pgvector|embedding|retriev|assistant", details[i], re.I))
                if kind == "backend" and any(t.skill == "Python" for t in chunk):
                    fit += 4 * bool(re.search(r"FastAPI|Flask|Django", details[i]))
                if kind == "build" and any(t.skill == "Vite" for t in chunk):
                    fit -= 4 * bool(re.search(r"Next\.js|Nuxt", details[i], re.I))
                if kind == "build" and any(t.skill in {"Docker","Kubernetes"} for t in chunk):
                    fit += 3 * bool(re.search(r"endpoints?|services?|APIs?", details[i], re.I))
                if kind == "backend" and any(t.skill == "PHP" for t in chunk):
                    fit += 5 * bool(re.search("reporting|logistics", details[i], re.I))
                if kind == "ui" and any(t.skill == "React" and t.term != "React" for t in chunk):
                    fit += 5 * bool(re.search(r"React\b", details[i]))
                return (min(7, fit) * 2 - 3 * additions[i] - max(0, len(output[i].split()) - 32) / 7, -i, -len(output[i]))

            index = max(details, key=score)
            output[index] = _integrate(output[index], kind, chunk)
            additions[index] += 1
    return output
