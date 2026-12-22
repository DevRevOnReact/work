"""Clause-level checks for generated English experience and replacements."""

import re

from .cv_focus import sentences
from .cv_review import _bindings, _mechanisms, _tools, trim_model_filler, weak_sentence
from .cv_role import VOCABULARY
from .cv_technology import references

_FILLER = re.compile(
    r"\b(?:seamlessly|successfully|efficiently|effectively|proactively|expertly|meticulously|"
    r"state-of-the-art|cutting-edge|world-class|best-in-class|industry-leading|game-changing|"
    r"revolutionary|innovative|seamless|(?:highly )?scalable and robust|robust and scalable|"
    r"highly scalable|robust(?! (?:regression|statistics|estimation|optimization|control)\b))\s+|"
    r"\b(?:robust|scalable|powerful|advanced|modern)\s+(?=(?:and )?(?:web |software |technical )?"
    r"(?:solutions?|applications?|platforms?|systems?|frameworks?|tools?|features?|technologies|architecture)\b)",
    re.IGNORECASE,
)
_VAGUE = re.compile(
    r"(?:,?\s+(?:in order to |to |thereby |which |and )?|^(?:this |this (?:approach|solution|change) )?)"
    r"(?:significantly |dramatically |greatly )?"
    r"(?:improv(?:e[ds]?|ing)|enhanc(?:e[ds]?|ing)|optimiz(?:e[ds]?|ing)|boost(?:s|ed|ing)?) "
    r"(?:the |overall |application |system )?(?:performance|efficiency|user experience|scalability|"
    r"maintainability|productivity|reliability)[.!]?$",
    re.IGNORECASE,
)


def clean_case(text: str) -> str:
    """Remove empty praise without cutting a measured outcome or an implementation detail."""
    result = []
    for line in sentences(trim_model_filler(text)):
        line = _FILLER.sub("", line)
        line = re.sub(r"\ban (?=[bcdfgjklmnpqrstvwxyz][a-z])", "a ", line)
        line = re.sub(r"\b(?:leveraged|utilized)\b", "used", line, flags=re.IGNORECASE)
        line = re.sub(r"\bin order to\b", "to", line, flags=re.IGNORECASE)
        line = _VAGUE.sub("", line).strip(" ,")
        if line:
            if line[-1] not in ".!?":
                line += "."
            result.append(re.sub(r"^[a-z]+\b", lambda m: m[0].capitalize(), line))
    return " ".join(result)


# Reject only direct attribution, including a second sentence referring to the first.
# Bound the connector so an independent implementation can supply its own cause.
def _rule(tool: str, effect: str) -> re.Pattern[str]:
    link = (
        r"(?:\(\))?(?:\s+(?:alone|automatically|directly|itself|to|for|by|thereby|which|that)){0,3}\s+"
        r"|(?:\(\))?(?:(?!\b(?:and|while|but|then|through|via|using|with|by)\b)[^.,;:]){0,52}"
        r"(?:,\s*(?:thereby |which )?|\. (?:This |It )|\s+to\s+)(?:automatically |directly )?"
    )
    return re.compile(
        rf"\b(?:{tool})\b(?:{link})(?:{effect})\b(?! (?:using|with|via|through) )|"
        rf"\b(?:{effect})\b (?:with|using|via|through|by using) (?:a |the )?(?:{tool})\b",
        re.IGNORECASE,
    )


_BOUNDARIES = (
    # https://react.dev/reference/react/useMemo
    # https://react.dev/reference/react/useDeferredValue
    (
        _rule(
            r"(?:React )?(?:useMemo|useCallback|useDeferredValue|useTransition|memoization)",
            r"(?:prevent|reduc|eliminat|deduplicat|throttl|debounc|cancel|abort|cach)\w* "
            r"(?:the |extra |duplicate |redundant |in-flight |pending |stale |unnecessary )*"
            r"(?:network |HTTP |API |server )?(?:calls?|requests?|responses?|traffic)",
        ),
        "Укажите, какой механизм управляет запросами. Эти хуки управляют вычислениями или рендерингом.",
    ),
    # https://react.dev/reference/react/lazy
    (
        _rule(
            r"(?:React\.lazy|(?:route[- ]level )?code splitting)",
            r"(?:improv|reduc|optimiz|accelerat|speed)\w* (?:backend |server |database |SQL )"
            r"(?:execution|latency|processing|CPU|response times?|performance|queries)",
        ),
        "Разделение кода откладывает загрузку JavaScript. Укажите отдельное изменение на сервере.",
    ),
    # https://react.dev/reference/react/Suspense
    (
        _rule(
            r"(?:React )?Suspense(?: boundaries)?",
            r"(?:fetch\w* (?:API )?data|(?:detect|track|wait)\w* (?:for )?(?:requests? in )?useEffect)",
        ),
        "Опишите источник данных и запасной интерфейс Suspense. Граница сама не загружает данные.",
    ),
    # https://www.typescriptlang.org/docs/handbook/2/basic-types.html#erased-types
    (
        _rule(
            r"TypeScript(?:'s)?(?: (?:types?|interfaces?|annotations?|generics?))?",
            r"(?:validat|sanitiz|reject|pars)\w* "
            r"(?:(?!(?:using|with|via|by|and|while|through)\b)[a-z-]+ ){0,4}"
            r"(?:responses?|payloads?|inputs?|data|requests?)",
        ),
        "Уточните проверку входных данных во время выполнения. Типы TypeScript проверяются при компиляции.",
    ),
    # https://kubernetes.io/docs/concepts/workloads/pods/probes/
    (
        _rule(
            r"(?:Kubernetes )?readiness probes?",
            r"restart\w* (?:unhealthy |failed |stalled )?(?:pods?|containers?)",
        ),
        "Readiness определяет готовность принимать трафик. Для перезапуска контейнера укажите проверку liveness.",
    ),
    # https://redis.io/docs/latest/commands/expire/
    (
        _rule(
            r"(?:Redis )?(?:TTLs?|expir(?:y|ation))",
            r"(?:refresh|reload|update|synchroniz)\w* (?:cached |the |stale )*(?:data|values?|records?|entries)",
        ),
        "TTL задаёт срок хранения ключа. Укажите, какой код заново загружает данные.",
    ),
    # https://www.postgresql.org/docs/current/libpq-exec.html#LIBPQ-PQEXECPARAMS
    (
        _rule(
            r"(?:SQL )?(?:parameter binding|parameterized (?:SQL |database )?(?:queries|statements)|prepared statements)",
            r"(?:grant\w* (?:row|user) access|enforc\w* (?:row.level security|permissions?|authorization)|"
            r"prevent\w* (?:unauthorized access|XSS|CSRF))",
        ),
        "Параметры отделяют значения от текста SQL. Опишите отдельную проверку прав доступа.",
    ),
    # https://docs.pydantic.dev/latest/concepts/models/
    # https://github.com/pgvector/pgvector#querying
    (
        _rule(
            r"(?:pgvector|Pydantic(?: (?:models?|schemas?))?)",
            r"(?:generat|creat|comput)\w* (?:text |vector |document )?embeddings?",
        ),
        "Укажите модель эмбеддингов. pgvector хранит и ищет векторы, Pydantic проверяет структуру данных.",
    ),
)

_ALIASES = re.compile(
    r"(?<!\w)(?:"
    + "|".join(
        map(re.escape, sorted({a for names in VOCABULARY.values() for a in names}, key=len, reverse=True))
    )
    + r")(?!\w)(?: v?\d+(?:\.\d+)*)?",
    re.IGNORECASE,
)
_BARE = re.compile(
    r"(?:(?:built|developed|used|implemented|worked|integrated|applied|adopted|created|delivered|"
    r"with|using|on|in|and|for|via|the|a|an|to|software|web|modern|application|applications|"
    r"platform|solution|dashboards?|components?|features?|product|projects?|services?|stack|technologies|tools|skills|UI)\b|[\s,./&+:-])+",
    re.IGNORECASE,
)


def problems(text: str, *, source: str = "") -> list[str]:
    """Pass source only when replacing that line, never to constrain an independent new case."""
    if not text.strip():
        return ["Опишите конкретное изменение и результат."]
    findings = [hint for rule, hint in _BOUNDARIES if rule.search(text)]
    if any(weak_sentence(line) for line in sentences(text)) or (
        _tools(text) and _BARE.fullmatch(_ALIASES.sub(" ", text))
    ):
        findings.append(
            "Уточните, что именно реализовано и как это работает. Перечня технологий недостаточно."
        )
    # A technical proposal can describe observable behavior. Adoption, revenue,
    # and similar business results require evidence from the original line.
    outcome = (
        r"\b(?:boost|improv|increas|driv|rais|reduc|grew|drove)\w* (?:overall |user |customer |sales )?"
        r"(conversion|revenue|retention|sales|satisfaction|engagement|churn|profits?)\b"
    )
    if set(re.findall(outcome, text.casefold())) - set(re.findall(outcome, source.casefold())):
        findings.append("Укажите наблюдаемое поведение системы. Для бизнес-результата нужен исходный факт.")
    if source and source != text:
        measurement = r"\d+(?:[.,]\d+)?\s*(?:%|(?:ms|s|seconds?|hours?|MB|KB|x)\b)"
        if set(re.findall(measurement, source)) - set(re.findall(measurement, text)):
            findings.append("Сохраните исходную метрику и единицы измерения.")
        if _tools(source) - _tools(text):
            findings.append("В правке пропущена технология исходной реализации.")
        if re.search(measurement, source):
            for direction in (
                r"\b(?:cut|reduc\w*|decreas\w*|lower\w*|shorten\w*)\b",
                r"\b(?:increas\w*|grew|rais\w*|boost\w*)\b",
            ):
                if re.search(direction, source, re.IGNORECASE) and not re.search(
                    direction, text, re.IGNORECASE
                ):
                    findings.append("Сохраните направление изменения исходной метрики.")
        lost = _mechanisms(source) - _mechanisms(text)
        lost.update(
            {ref.feature for ref in references(source) if ref.feature}
            - {ref.feature for ref in references(text)}
        )
        if lost:
            findings.append("Сохраните механизм исходного достижения: " + ", ".join(sorted(lost)) + ".")
        previous = _bindings(source)
        if any(
            previous.get(key) and tools.isdisjoint(previous[key]) for key, tools in _bindings(text).items()
        ):
            findings.append("Сохраните связь каждой операции с исходной технологией.")
    return findings


STYLE = (
    "Vary openings and sentence structure across bullets. Prefer one precise sentence. "
    "Add a second only for a distinct constraint, failure mode or verified outcome. "
    "Name the component that acts. Avoid generic 'The system' or 'The interface' follow-ups, "
    "obvious UI narration and promotional adjectives. Do not repeat a workflow in different words. "
)

_METRIC = re.compile(
    r"^(Reduced|Increased|Improved|Cut|Lowered) ([^,;.!?]+?) by "
    r"(\d+(?:[.,]\d+)?(?:[-–]\d+(?:[.,]\d+)?)?%) (?:through|with|via) "
    r"([a-z][^;!?]{2,95})\.$"
)
_RESULT = {"Reduced": "reducing", "Cut": "cutting", "Lowered": "lowering",
           "Improved": "improving", "Increased": "increasing"}
_COMPONENT = re.compile(
    r"\b(agent|worker|scheduler|parser|classifier|dashboard|editor|service|pipeline|gateway|handler|validator)\b"
)
_UI_TAIL = re.compile(
    r" before (?:presenting|displaying|showing) (?:them|it|the results) "
    r"(?:in|on) the (?:user interface|UI)\.$"
)


def concise_case(text: str) -> str:
    """Replace generic narration only when the acting component is unambiguous."""
    parts = sentences(text)
    if not parts:
        return text
    parts[0] = re.sub(r"\bintelligent (?=[a-z-]+ (?:discovery|search|recommendations?)\b)", "", parts[0])
    subject = re.split(r"\s+(?:for|with|using|to|in|on|via|through)\s+", parts[0], 1)[0]
    components = _COMPONENT.findall(subject)
    for i in range(1, len(parts)):
        line = parts[i]
        if line.startswith("The system ") and len(components) == 1:
            line = "The " + components[0] + line[len("The system"):]
        if re.match(r"^The \w+ (?:retrieves|fetches|loads|collects) ", line):
            line = _UI_TAIL.sub(" for display.", line)
        line = re.sub(r"^The (?:interface|UI) (?:displays|shows) ([^.!?]+) while requests run\.$",
                      r"Users see \1 during requests.", line)
        parts[i] = line
    return " ".join(dict.fromkeys(parts))


def vary_opening(text: str, recent: list[str]) -> str:
    """Restructure repeated openings without creating new causal links."""
    verb, _, rest = text.partition(" ")
    if not any(line.startswith(verb + " ") for line in recent[-3:]):
        return text
    candidate = text
    metric = _METRIC.fullmatch(text)
    if metric and len(sentences(text)) == 1 and not re.search(r"\b(?:which|that|while|because)\b", metric[4]):
        candidate = f"Used {metric[4]}, {_RESULT[verb]} {metric[2]} by {metric[3]}."
    elif verb in {"Built", "Developed", "Created"} and re.fullmatch(
        r"^(?:an? |the )?(?:[\w.+-]+ ){0,4}(?:APIs?|endpoints?|components?|services?|dashboards?|tools?|pipelines?|applications?|interfaces?)", re.split(r"\s+(?:for|with|using|to|in|on|via|through)\s+", rest, 1)[0].rstrip(".")
    ):
        for alternative in ("Built", "Developed", "Created"):
            if not any(line.startswith(alternative + " ") for line in recent[-3:]):
                candidate = f"{alternative} {rest}"
                break
    if candidate == text or problems(candidate, source=text) or _tools(candidate) != _tools(text):
        return text
    return candidate
