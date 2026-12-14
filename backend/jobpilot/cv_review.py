"""Technical interview checks shared by model edits, imported bullets and final CVs."""
import re

from .cv_focus import sentences
from .cv_role import VOCABULARY
from .domain import _detected

# Preserve operations, not just the nouns used in an achievement. For example, a cache,
# in-flight deduplication and cancelling obsolete requests solve different problems.
_MECHANISMS = {
    "caching": r"cach\w*|memoiz\w*",
    "deduplication": r"dedup\w*|coalesc\w*|merg\w* (?:identical|duplicate) requests",
    "cancellation": r"cancel\w*|abort\w*",
    "code splitting": r"code[- ]splitting|split\w* (?:the )?(?:bundle|code)",
    "rendering": r"(?:re[- ]?)?render\w*",
    "draft version": r"(?:draft|document|revision)[- ]versions?|version(?:ing| checks?| IDs?)?|revision IDs?",
    "undo": r"undo\w*|revert\w*",
    "validation": r"validat\w*|schema checks?",
    "retries": r"retr(?:y\w*|ies|ied)",
    "callbacks": r"callbacks?",
    "idempotency": r"idempoten\w*",
    "access control": r"role[- ]based|RBAC|permission checks?|access control",
    "authorization": r"authori[sz]\w*",
    "parameter binding": r"parameteri[sz]\w*|bound parameters?|prepared statements?",
    "pagination": r"paginat\w*",
    "sorting": r"sort(?:ing|ed)?",
    "filtering": r"filter(?:s|ing|ed)?",
    "request tracing": r"trace IDs?|tracing|request IDs?",
    "static generation": r"static (?:site )?generation|SSG",
    "retrieval": r"retriev\w*",
    "exact matching": r"exact (?:SKU )?match\w*",
    "ranking": r"rank(?:ed|ing|s)?",
    "row identity": r"row (?:IDs?|identifiers?)",
    "transactions": r"transactions?|transactional",
    "database indexes": r"index(?:es|ed|ing)?",
    "queues": r"queu(?:e|es|ed|ing)",
    "streaming": r"stream(?:ing|ed|s)?",
    "operator approval": r"operator[- ]approved|approved by (?:an? |the )?operator|operator approval",
    "duplicate-free recovery": r"without (?:duplicates|duplicating (?:records|rows))|without creating duplicates",
    "stale response protection": r"(?:late|stale|outdated) responses? from overwriting|ignore[ds]? (?:late|stale) responses?",
}
_PATTERNS = {key: re.compile(r"\b(?:" + value + r")\b", re.I) for key, value in _MECHANISMS.items()}

# Only flag direct claims about an operation. An Axios request and React Query cache
# can quite legitimately appear in the same sentence.
_WRONG_OPERATION = re.compile(
    r"\b(?:JavaScript|TypeScript)(?:'s)? (?:native |built.in )?use(?:Memo|Effect|Callback|State|Ref)\b|"
    r"\bDocker health checks?[^.]{0,100}(?:restart|replace)\w*|"
    r"\bcode splitting\b[^.]{0,160}\b(?:data subsets?|database (?:rows?|quer\w*)|API responses?|query results?)\b|"
    r"\bmemoization\b[^.]{0,95}\b(?:allow\w*|permit\w*|enabl\w*) (?:concurrent )?network requests\b|"
    r"\bisolate rendering logic from (?:browser )?chunk requests\b|"
    r"\bnamed volumes?[^.]{0,70}managed by (?:Docker )?host directories|"
    r"\b(?:Docker[^.]{0,30}health checks?|health checks? (?:in|within) Docker)[^.]{0,85}(?:rout\w* traffic|load balanc\w*)|"
    r"\b(?:compile|compiling|compiled) (?:Python )?(?:CRM )?(?:reports?|dashboards?)\b[^.]{0,60}runtime artifacts|"
    r"\bbind mounts?[^.]{0,75}(?:remote|external) hosts?|"
    r"\bDocker volumes? (?:to )?mount\w* host director\w*|"
    r"\b(?:Docker |Compose )?networks? [^.]{0,70}\benable health checks|"
    r"\bReact (?:components? )?(?:into|to) Python bytecode\b|\bReact (?:on|in) (?:a )?WSGI\b|"
    r"\bReact (?:served|serves?|to serve) (?:static )?JSON\b|"
    r"\bregistr(?:y|ies)\s+(?:such as|like|on|including)\s+(?:AWS |Amazon )?EC2\b|"
    r"\bEC2 (?:image |container |Docker )?registry\b|"
    r"\bDocker volumes?[^.]{0,75}(?:guarantee|ensur)\w* (?:data integrity|consistency)\b|"
    r"\bTypeScript (?:types?|interfaces?)[^.]{0,30}validat\w* [^.]{0,16}(?:at runtime|runtime data)\b|"
    r"Redis Pub/Sub[^.]{0,65}\b(?:replay\w*|acknowledg\w*|redeliver\w*|durab\w*)\b|"
    r"\b(?:trained|fine-tuned)\s+(?:an? |the )?(?:pgvector|Elasticsearch|Pydantic|RAG)\s+model\b|"
    r"\b(?:styled|rendered)\s+(?:the )?(?:CSS|layouts?|components?)\s+(?:with|using)\s+(?:Axios|PostgreSQL|Git)\b|"
    r"\b(?:encrypted|hashed)\s+(?:the )?(?:passwords?|tokens?)\s+(?:with|using)\s+Base64\b|"
    r"\b(?:Axios|React Router|Git|Vite|CSS|TypeScript|Pydantic)(?:'s)? (?:built-in |native )?"
    r"(?:request |response |API )?(?:caching|deduplication|cache|idempotency)\b|"
    r"\b(?:cached|deduplicated) (?:API |HTTP |duplicate )?(?:requests|responses|queries) "
    r"(?:using|with|through) (?:Axios|Git|CSS|React Router|TypeScript|Vite)\b(?![- ](?:cache|interceptor|plugin))|"
    r"\b(?:cached|indexed) (?:SQL |database )?queries (?:using|with|in) (?:Pydantic|Axios|CSS)\b|"
    r"\b(?:routed|navigated) (?:between )?(?:pages|screens|routes) (?:using|with) (?:Axios|Emotion|Vite)\b|"
    r"\b(?:Axios|Git|Vite|React Router) (?:to )?(?:cache[sd]?|deduplicate[sd]?) (?:API |HTTP )?(?:requests|responses)\b|"
    r"\b(?:stored|persisted|indexed) [^.]{0,45} (?:in|using|with) (?:Pydantic|Axios|React Router|TypeScript)\b|"
    r"\b(?:Pydantic|Axios|TypeScript) (?:to )?(?:index|store|persist)(?:d|s|ed)? (?:embeddings|vectors|database rows)\b|"
    r"\b(?:pgvector|Redis|Elasticsearch) (?:to )?validate[sd]? (?:model |structured |JSON )?(?:outputs|payloads|responses)\b|"
    r"\b(?:validated|parsed) (?:JSON |API )?(?:payloads|responses|requests) (?:using|with) (?:pgvector|Git|CSS)\b",
    re.I,
)
_BASIC = re.compile(
    r"^(?:used|applied|implemented|utilized|leveraged|worked with|practiced|demonstrated|wrote|adopted) "
    r"(?:basic |modern |standard )?(?:(?:ES6\+?|JavaScript|TypeScript|Python|PHP|Java) )?"
    r"(?:OOP|object[- ]oriented programming|ES6\+?|language features|syntax|(?:arrow )?functions?|"
    r"loops?|classes|variables|generics|inheritance|encapsulation|async/await|promises|"
    r"array methods|destructuring|template literals|types|hooks|React Hooks|state management)(?!\w)",
    re.I,
)
_GENERIC = re.compile(
    r"^(?:used .{1,60} for the (?:application|service|client|UI)|"
    r"implemented product functionality with .+|built AI product integrations with .+|"
    r"implemented service and data workflows using .+|handled API integration for the client|"
    r"implemented \d+ workflow controls:.*|(?:tech stack|technologies|tools|skills):.+|"
    r"(?:used|worked with|leveraged|applied) (?:[A-Za-z0-9.+#/-]+(?:, | and ))*[A-Za-z0-9.+#/-]+)"
    r"[.!]?$", re.I,
)


def technical_error(text: str) -> bool:
    return bool(_WRONG_OPERATION.search(text))


def weak_sentence(part: str) -> bool:
    """A language feature alone isn't a result. Keep specific implementation decisions."""
    if _GENERIC.fullmatch(part):
        return True
    if not _BASIC.match(part):
        return False
    return not re.search(r"\b(?:prevent\w*|reduc\w*|eliminat\w*|enforc\w*|reject\w*|avoid\w*|"
                         r"protect\w*|ensur\w*|validat\w*|cancel\w*|so that|without|instead of|"
                         r"to (?:model|keep|handle|isolate|share|track|separate|synchronize|sync|persist))\b|\d+%", part, re.I)


def interview_issues(text: str) -> set[str]:
    issues = set()
    if technical_error(text):
        issues.add("incorrect tool/operation")
    if any(weak_sentence(s) for s in sentences(text)):
        issues.add("standalone language feature or generic tool list")
    if re.search(r"\b(?:with [\w.+#-]+ with|using [\w.+#-]+ using)\b|\b(\w+)\s+\1\b", text, re.I):
        issues.add("repeated phrase")
    return issues


def _mechanisms(text: str) -> set[str]:
    return {key for key, pattern in _PATTERNS.items() if pattern.search(text)}


def _tools(text: str) -> set[str]:
    # React Query and TanStack Query are the same library. The first spelling
    # alone does not establish a separate React implementation.
    text = re.sub(r"\bReact Query\b", "TanStack Query", text, flags=re.I)
    return _detected(text, VOCABULARY)


def _bindings(text: str) -> dict[str, set[str]]:
    """Map individual mechanisms to tools within their own clauses."""
    bindings: dict[str, set[str]] = {}
    for part in sentences(text):
        for clause in re.split(r";\s*|,?\s+(?:and|while|then)\s+(?=[A-Z]|[a-z]+ed\b)", part):
            tools = _tools(clause)
            if tools:
                for mechanism in _mechanisms(clause):
                    bindings.setdefault(mechanism, set()).update(tools)
    return bindings


_EMPTY_TAIL = re.compile(
    r"(?<=\w) (?:to|in order to) (?:optimize performance|improve (?:efficiency|team consistency)"
    r"|(?:serve|meet|address) (?:data access|business|operational|user) needs"
    r"|enhance user experience|ensure scalability)(?: for internal users)?(?=\.|$)", re.I)


def trim_model_filler(text: str) -> str:
    return _EMPTY_TAIL.sub("", text)


def review_rewrite(source: str, edit: str) -> None:
    issues = interview_issues(edit)
    if issues:
        raise ValueError("Revise the achievement: " + ", ".join(sorted(issues)))
    if source == edit:
        return
    if len(sentences(source)) > len(sentences(edit)) and re.search(
        r"\b(?:so(?: that)?|thereby|which (?:led to|allowed|ensured|enabled)|resulting in|leading to|because)\b",
        edit, re.I
    ):
        raise ValueError("Keep independent actions in separate sentences. Do not invent cause and effect.")
    if re.search(r"\b(?:increased|grew|raised|boosted)\b", source, re.I) and re.search(
            r"\b(?:cut|reduced|decreased|lowered)\b", edit, re.I) and not re.search(
            r"\b(?:cut|reduced|decreased|lowered)\b", source, re.I):
        raise ValueError("Preserve the direction of the original result")
    if (re.match(r"^(Built|Created|Implemented|Developed)\b", source)
            and re.match(r"^(Used|Ran|Classified|Converted|Matched|Operated)\b", edit)):
        raise ValueError("Keep ownership of the implementation, not just its use")
    if _tools(source) != _tools(edit):
        missing, extra = _tools(source) - _tools(edit), _tools(edit) - _tools(source)
        raise ValueError("Keep the original task's technologies. " +
                         ("Restore " + ", ".join(sorted(missing)) + ". " if missing else "") +
                         ("Remove " + ", ".join(sorted(extra)) + "." if extra else ""))
    old, new = _mechanisms(source), _mechanisms(edit)
    if old != new:
        raise ValueError("Keep the original engineering mechanisms. " +
                         ("Restore " + ", ".join(sorted(old-new)) + ". " if old-new else "") +
                         ("Remove " + ", ".join(sorted(new-old)) + "." if new-old else ""))
    original_bindings = _bindings(source)
    for mechanism, tools in _bindings(edit).items():
        if mechanism in original_bindings and not tools <= original_bindings[mechanism]:
            raise ValueError("Keep each mechanism with its own tool: " + mechanism)
    # Swapping tools between two operations can preserve both keyword sets.
    source_sentences = sentences(source)
    for sentence in sentences(edit):
        if not any(_tools(sentence) <= _tools(part) and _mechanisms(sentence) <= _mechanisms(part)
                   for part in source_sentences):
            raise ValueError("Keep each operation attached to its original tool and task")
    if len(sentences(edit)) > max(2, len(source_sentences)) or len(edit.split()) > max(48, len(source.split()) + 5):
        raise ValueError("Keep the description concise and omit secondary tool lists")
