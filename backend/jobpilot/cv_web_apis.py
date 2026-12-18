"""Stable framework support (not canaries). UTC dates from the package release index."""

from .cv_release_data import _release

_NEXT = "https://nextjs.org/docs/app/"
_REACT = "https://react.dev/reference/react/"
WEB_APIS = [
    _release(
        "Next.js", "13.4", "2023-05-04", "https://nextjs.org/blog/next-13-4",
        ("App Router", r"App Router",
         "Use file-based route segments with nested layouts, loading boundaries or Server Components.",
         r"\b(?:layout\w*|segments?|loading|nested|server components?|RSCs?|stream\w*|route handlers?)\b"),
        ("React Server Components", r"(?:React )?Server Components?|RSCs?",
         "Render on the server and pass serializable props to interactive client components. Keep reads on the server.",
         r"\b(?:server[- ]side|fetch\w*|quer\w*|render\w*|read\w*|client components?|serializ\w*|stream\w*)\b"),
    ),
    _release(
        "Next.js", "14", "2023-10-26", _NEXT + "api-reference/config/next-config-js/serverActions",
        ("Server Actions", r"Server Actions?",
         "Submit form data to a server mutation. Check authorization and validate input inside the action.",
         r"\b(?:mutat\w*|form\w*|submit\w*|authori[sz]\w*|validat\w*|writ\w*|persist\w*|updateTag)\b"),
    ),
    _release(
        "Next.js", "14", "2023-10-26", _NEXT + "api-reference/functions/unstable_cache",
        ("unstable_cache", r"unstable_cache", "Reuse the result of an async function across requests.",
         r"\b(?:reuse\w*|results?|quer\w*|requests?|expir\w*|invalidat\w*)\b"),
    ),
    _release(
        "Next.js", "16", "2025-10-22", _NEXT + "guides/upgrading/version-16",
        ("Cache Components", r"Cache ?Components",
         "Opt in via cacheComponents. Cache reusable output with 'use cache' and isolate request-time work behind Suspense.",
         r"\b(?:use cache|cache[ds]|caching|reus\w*|prerender\w*|static shell|Suspense|cacheLife|cacheTag)\b"),
        ("PPR", r"PPR|partial pre-?rendering",
         "Prerender the static shell and stream request-specific content through Suspense boundaries. No experimental_ppr.",
         r"(?=.*\b(?:shell|static|pre-?render\w*)\b)(?=.*\b(?:stream\w*|Suspense|request.time|dynamic)\b)"),
        ("use cache", r"""["']use cache["']|use cache (?:directive|boundary)""",
         "Cache function or component results by arguments. Read cookies and headers outside the cached scope.",
         r"\b(?:arguments?|keys?|reuse\w*|reusable|cached|results?|outputs?|cacheTag|cacheLife|static shell)\b"),
        ("cacheLife", r"cacheLife", "Set cache lifetimes with a profile or stale, revalidate and expire intervals.",
         r"\b(?:profile\w*|interval\w*|stale|revalidat\w*|expir\w*|lifetime\w*|TTL)\b"),
        ("cacheTag", r"cacheTag", "Label cached results so a later mutation can invalidate them by tag.",
         r"\b(?:label\w*|tagged|invalidat\w*|revalidateTag|updateTag|purge\w*)\b"),
        ("updateTag", r"updateTag", "Only inside a Server Action, expire tagged data immediately for read-your-own-writes.",
         r"(?=.*\bServer Actions?\b)(?=.*\b(?:expir\w*|immediate\w*|fresh|read.your\w*|invalidat\w*)\b)"),
        ("revalidateTag with max", r"""revalidateTag\s*\([^)]*,\s*["']max["']\s*\)""",
         "Mark entries stale and refresh in the background on the next visit.",
         r"\b(?:stale|background|next visit|SWR)\b"),
    ),
    _release(
        "React", "16.8", "2019-02-06", _REACT + "useMemo",
        ("useMemo", r"useMemo", "Reuse a calculated value until dependencies change during rendering.",
         r"\b(?:comput\w*|calculat\w*|deriv\w*|dependenc\w*|filter\w*|sort\w*|recomput\w*|expensive|memoiz\w*)\b"),
        ("useCallback", r"useCallback", "Keep a callback reference stable while dependencies are unchanged.",
         r"\b(?:identity|references?|stable|dependenc\w*|memoiz\w*)\b"),
    ),
    _release(
        "React", "16.8", "2019-02-06", _REACT + "useEffect",
        ("useEffect", r"useEffect", "Synchronize with an external system. Clean up subscriptions or cancel stale requests.",
         r"\b(?:synchron\w*|cleanup|clean\w* up|subscri\w*|unsubscrib\w*|fetch\w*|abort\w*|cancel\w*|disconnect\w*|timer\w*)\b"),
    ),
    _release(
        "React", "18", "2022-03-29", "https://react.dev/blog/2022/03/29/react-v18",
        ("transitions", r"useTransition|startTransition",
         "Schedule non-urgent rendering work so urgent input remains responsive.",
         r"\b(?:urgent|priorit\w*|responsive|interrupt\w*|pending|defer\w*|non.blocking)\b"),
        ("useDeferredValue", r"useDeferredValue", "Let rendering lag behind the latest input during a background update.",
         r"\b(?:background|responsive|input|defer\w*|render\w*)\b"),
        ("renderToPipeableStream", r"renderToPipeableStream", "Stream server HTML to a Node writable stream.",
         r"\b(?:HTML|writable|shell|pipe\w*|Suspense)\b"),
    ),
    _release(
        "React", "19", "2024-12-05", "https://react.dev/blog/2024/12/05/react-19",
        ("useOptimistic", r"useOptimistic", "Show pending state while a mutation runs and reconcile against its result.",
         r"\b(?:pending|rollback|rolled back|revert\w*|restor\w*|reconcil\w*|reject\w*|fail\w*|confirm\w*)\b"),
        ("useActionState", r"useActionState", "Expose an action's returned state, dispatch function and pending flag.",
         r"\b(?:pending|return\w*|dispatch\w*|errors?|previous state)\b"),
        ("useFormStatus", r"useFormStatus", "Track the parent form's pending submission from a child component.",
         r"\b(?:pending|submission|submit\w*|disabl\w*)\b"),
    ),
    _release(
        "React", "19.2", "2025-10-01", _REACT + "useEffectEvent",
        ("useEffectEvent", r"useEffectEvent", "Read the latest values from an Effect without resubscribing on each change.",
         r"\b(?:latest|current|resubscrib\w*|reconnect\w*|non.reactive)\b"),
    ),
]
