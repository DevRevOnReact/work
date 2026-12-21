"""Prioritized skills from the role and the selected resume, grouped for a one-column CV."""
import re

from .cv_role import VOCABULARY, role_terms, term_present
from .domain import JobInput, Profile, _detected

CATEGORIES = {
    "Frontend": {"React", "React Native", "Next.js", "TypeScript", "JavaScript", "Vue", "Angular", "RxJS", "NgRx",
                 "React Router", "Redux", "Zustand", "TanStack Query", "React Hook Form", "Microfrontends", "Nuxt",
                 "Recoil", "Jotai", "Astro", "PixiJS", "WebGL", "GSAP", "SSR", "SSG", "Strapi", "Feature-Sliced Design",
                 "React Hooks", "State management", "ES6+"},
    "UI & styling": {"HTML", "CSS", "CSS-in-JS", "Emotion", "Sass", "Less", "Tailwind", "styled-components",
                     "Responsive Design", "Accessibility", "WCAG", "Semantic HTML", "Chakra UI", "Material UI",
                     "Ant Design", "Figma", "Storybook", "SEO", "Web performance"},
    "Backend": {"Python", "Flask", "FastAPI", "Django", "Pydantic", "Node.js", "Express", "NestJS", "Bun", "Deno",
                "PHP", "Symfony", "Laravel", "Java", "Spring", "Go", "Rust", "C#", ".NET", "C++", "Rails", "Ruby",
                "Scala", "Kotlin", "Celery", "RabbitMQ", "Kafka", "Zod", "asyncio", "OOP"},
    "APIs & integration": {"API Integration", "REST", "GraphQL", "Axios", "WebSockets", "OpenAPI", "tRPC", "Stripe", "OAuth"},
    "Model providers": {"OpenAI", "Anthropic", "OpenRouter", "Grok", "Gemini"},
    "Observability": {"ELK", "Loki", "Prometheus", "Grafana", "Sentry", "Request tracing"},
    "Data & search": {"SQL", "PostgreSQL", "MySQL", "Redis", "MongoDB", "SQLAlchemy", "Prisma", "Drizzle", "pgvector",
                      "BM25", "Elasticsearch", "Pandas", "NumPy", "Qdrant", "Chroma", "FAISS"},
    "AI & ML": {"RAG", "LLM", "LLM API", "Structured outputs", "OCR", "CatBoost", "LangChain", "LlamaIndex",
                "Tool calling", "LLM evaluation", "Prompt injection", "MCP",
                "PyTorch", "TensorFlow", "MLflow", "Transformers", "Hugging Face", "R"},
    "Testing": {"Jest", "Vitest", "Testing Library", "Playwright", "Cypress", "Selenium"},
    "Delivery & tooling": {"Git", "GitHub", "GitLab", "CI/CD", "Docker", "Containerized Development", "Kubernetes",
                           "AWS", "GCP", "Azure", "Terraform", "Vite", "Babel", "Webpack", "npm", "pnpm", "Yarn",
                           "OpenStack", "GrowthBook", "ESLint", "Prettier", "Linux", "Code review"},
}
CATEGORY = {skill: name for name, skills in CATEGORIES.items() for skill in skills}
SOURCE = {**VOCABULARY, **{key: (key.casefold(),) for key in CATEGORY if key not in VOCABULARY}}
# A compound name already carries its shorter label. Keep distinct versioned requirements.
COMPOUNDS = {"CSS": "CSS-in-JS", "LLM": "LLM API", "HTML": "Semantic HTML"}
DISPLAY = {"REST": "REST APIs", "LLM API": "LLM APIs", "API Integration": "API integration",
           "Responsive Design": "Responsive design", "Containerized Development": "Containerized development"}


def grouped_skills(profile: Profile, vacancy: JobInput, experience: str) -> list[str]:
    terms = role_terms(vacancy)
    labels = {term.skill: term.term for term in terms}
    source = "\n".join(profile.skills)
    in_skills = False
    from .cv_pdf import HEADINGS
    for line in profile.resume_text.splitlines():
        section = HEADINGS.get(line.strip().rstrip(":").casefold())
        if section:
            in_skills = section == "Technical Skills"
        elif in_skills and not re.search(r"\b(?:no experience|never used|not familiar)\b", line, re.I):
            source += "\n" + line.split("|")[-1]
    known = _detected(source, SOURCE)
    used = _detected(experience, SOURCE)
    related = {CATEGORY.get(skill, "") for skill in labels}
    title = vacancy.title.casefold()
    if re.search(r"front[ -]?end|\bui\b|react", title):
        related.update(("Frontend", "UI & styling", "Testing", "APIs & integration"))
    if re.search(r"back[ -]?end|full[ -]?stack|python|platform", title):
        related.update(("Backend", "Data & search", "APIs & integration", "Delivery & tooling"))
    if re.search(r"full[ -]?stack", title):
        related.add("Frontend")
    if re.search(r"\b(?:ai|ml|llm)\b|machine learning", title):
        related.update(("AI & ML", "Backend", "Data & search"))
    # Keep complementary skills used in selected work first. Never import another profile.
    extras = [s for s in SOURCE if s in known and s not in labels and s not in {"Git", "npm", "Yarn", "ESLint", "Prettier"} and
              (CATEGORY.get(s) in related or (s in used and not related) or (not labels and not related))]
    extras.sort(key=lambda s: (s not in used, s not in {"Python", "React", "TypeScript", "JavaScript"},
                               source.casefold().find(s.casefold())))
    for skill in extras[:max(4, 12-len(labels))]:
        labels[skill] = skill
    groups: dict[str, list[str]] = {}
    for skill, label in labels.items():
        if label == skill and COMPOUNDS.get(skill) in labels:
            continue
        if skill == "React" and label == "React" and "React Native" in labels and not re.search(
                r"\bReact\b(?! Native)", vacancy.description + " " + experience, re.I):
            continue
        display = DISPLAY.get(label, label)
        if skill == "TanStack Query" and label == skill and "react query" in source.lower():
            display = "React Query" if skill not in {t.skill for t in terms} else "TanStack Query"
        if skill == "Emotion" and labels.get("CSS-in-JS") == "CSS-in-JS" and label == skill:
            continue
        if skill == "CSS-in-JS" and labels.get("Emotion") == "Emotion" and label == skill:
            display = "CSS-in-JS (Emotion)"
        if skill == "ES6+" and "JavaScript" in labels:
            continue
        if skill == "JavaScript" and "ES6+" in labels:
            display += " (ES6+)"
        if skill == "API Integration" and labels.get("REST") == "REST":
            continue
        if skill == "REST" and labels.get("API Integration") == "API Integration" and label == skill:
            display = "REST API integration"
        groups.setdefault(CATEGORY.get(skill, "Tools"), []).append(display)
    rows = [f"{name} | {', '.join(items)}" for name, items in groups.items()]
    if len(groups) == 1:
        rows = [", ".join(next(iter(groups.values())))]
    # Preserve role versions or aliases even if a compound spelling cannot stand in for both.
    for term in terms:
        if not term_present(term, "\n".join(rows)):
            rows.append(term.term)
    return rows
