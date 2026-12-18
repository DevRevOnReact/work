"""First stable versions of selected APIs, with sources for offline CV research.

Dates use UTC package publication for Vue and TypeScript, final release dates
from Python PEPs and project changelogs for Angular and Node. Experimental
implementations, third-party polyfills and backports are outside this catalog.
"""

# The last pattern looks for an implementation detail beyond the API name.
Feature = tuple[str, str, str, str]


def _release(tech: str, version: str, released: str, url: str, *features: Feature) -> dict:
    return {"tech": tech, "version": version, "released": released, "url": url, "features": list(features)}


RELEASES: list[dict] = [
    # UTC publication dates from github.com/vuejs/core/releases and registry.npmjs.org/vue.
    # The announcement's draft date sometimes predates the published package.
    _release(
        "Vue", "3.0", "2020-09-18", "https://github.com/vuejs/core/releases/tag/v3.0.0",
        ("Vue Teleport", r"\bVue(?:\.js)?(?: [v\d.]+)? Teleport\b",
         "Mount template content in another DOM target while keeping the component hierarchy.",
         r"\b(?:DOM|mount\w*|portal|target node|outside the component)\b"),
    ),
    _release(
        "Vue", "3.2", "2021-08-09", "https://blog.vuejs.org/posts/vue-3-2",
        ("Vue script setup", r"\b(?:Vue(?:\.js)? (?:SFC )?script setup|script setup (?:syntax|with Vue|in Vue|macros?|blocks?))\b|<script setup>",
         "Compile top-level bindings of a single-file component for direct use in its template.",
         r"\b(?:top-level|bindings?|template|compiler|SFC)\b"),
    ),
    _release(
        "Vue", "3.3", "2023-05-11", "https://blog.vuejs.org/posts/vue-3-3",
        ("defineSlots", r"\bdefineSlots\b",
         "Type-check slot names and props in component templates at compile time.",
         r"\b(?:slot (?:names?|props?)|typed slots?|type[- ]check\w*|compile[- ]time)\b"),
    ),
    _release(
        "Vue", "3.4", "2023-12-29", "https://blog.vuejs.org/posts/vue-3-4",
        ("defineModel", r"\bdefineModel\b",
         "Bind a component's v-model prop and emit updates via the returned ref.",
         r"\b(?:v-model|two-way|modelValue|update event|emit\w*|bound prop)\b"),
    ),
    _release(
        "Vue", "3.5", "2024-09-03", "https://blog.vuejs.org/posts/vue-3-5",
        ("onWatcherCleanup", r"\bonWatcherCleanup\b",
         "Register cleanup synchronously in the watcher to cancel stale work on invalidation.",
         r"\b(?:abort\w*|cancel\w*|dispos\w*|unsubscrib\w*|invalidat\w*)\b"),
        ("useTemplateRef", r"\buseTemplateRef\b",
         "Resolve template refs by string key to access mounted elements or child components.",
         r"\b(?:string (?:keys?|IDs?)|ref attributes?|DOM|elements?|child components?)\b"),
    ),
    # Dates/stability from github.com/angular/angular/blob/main/CHANGELOG.md.
    _release(
        "Angular", "17", "2023-11-08", "https://github.com/angular/angular/releases/tag/17.0.0",
        ("Angular Signals", r"\bAngular(?: v?\d+)? (?:core )?signals?\b",
         "Track reads of reactive state to update dependent templates or derived values.",
         r"\b(?:computed|dependen\w*|deriv\w*|track\w*|reactive state|template reads?)\b"),
    ),
    _release(
        "Angular", "18", "2024-05-22", "https://github.com/angular/angular/releases/tag/18.0.0",
        ("RedirectCommand", r"\bRedirectCommand\b",
         "Return a redirect from a route guard to navigate to another route.",
         r"\b(?:route guards?|guards?|CanActivate|CanMatch|UrlTree)\b"),
        ("deferrable views", r"\bdeferrable views?\b|\bAngular(?: v?\d+)? @defer\b|@defer blocks?\b",
         "Load a template's standalone dependencies on a trigger such as viewport entry or idle.",
         r"\b(?:idle|trigger\w*|viewport|on interaction|on hover|dynamic imports?)\b"),
    ),
    _release(
        "Angular", "19", "2024-11-19", "https://github.com/angular/angular/releases/tag/19.0.0",
        ("Angular signal inputs", r"\b(?:Angular (?:signal[- ]based |signal )inputs?|InputSignal)\b",
         "Read the latest parent binding as a read-only signal in a template or computation.",
         r"\b(?:parent|bindings?|read[- ]only|computed|template)\b"),
    ),
    _release(
        "Angular", "20", "2025-05-28", "https://github.com/angular/angular/releases/tag/20.0.0",
        ("toSignal", r"\btoSignal\b",
         "Subscribe to an Observable and read its latest emitted value through a signal.",
         r"\b(?:Observable\w*|subscri\w*|emissions?|latest (?:emitted )?value)\b"),
    ),
    # The first stable npm releases are 4.9.3, 5.0.2, 5.2.2 and 5.4.2 respectively.
    # See registry.npmjs.org/typescript and microsoft/TypeScript-Website release notes.
    _release(
        "TypeScript", "4.9", "2022-11-15",
        "https://www.typescriptlang.org/docs/handbook/release-notes/typescript-4-9.html",
        ("satisfies operator", r"\b(?:satisfies operator|(?:TypeScript|TS)(?: v?[\d.]+)? satisfies)\b",
         "Check assignability to a type at compile time while retaining the expression's inferred type.",
         r"\b(?:infer\w*|assignab\w*|literal types?|widen\w*|compile[- ]time)\b"),
    ),
    _release(
        "TypeScript", "5.0", "2023-03-16",
        "https://www.typescriptlang.org/docs/handbook/release-notes/typescript-5-0.html",
        ("const type parameters", r"\bconst type parameters?\b",
         "Infer narrow literal types from inline arguments passed to generic functions.",
         r"\b(?:infer\w*|literal types?|widen\w*|narrow\w*|readonly tuples?)\b"),
    ),
    _release(
        "TypeScript", "5.2", "2023-08-24",
        "https://www.typescriptlang.org/docs/handbook/release-notes/typescript-5-2.html",
        ("await using declarations", r"\b(?:await using declarations?|(?:TypeScript|TS)(?: v?[\d.]+)? Symbol\.(?:asyncDispose|dispose))\b",
         "Dispose of resources on scope exit, awaiting asynchronous cleanup with await using.",
         r"\b(?:scope|cleanup|releas\w*|clos\w*|disposal)\b"),
    ),
    _release(
        "TypeScript", "5.4", "2024-03-06",
        "https://www.typescriptlang.org/docs/handbook/release-notes/typescript-5-4.html",
        ("NoInfer", r"\bNoInfer\b",
         "Exclude an argument as an inference source while checking it against the inferred type.",
         r"\b(?:inference|infer(?:red|ring)?|widen\w*|type candidates?)\b"),
    ),
    # Final release schedules: PEP 619, 664, 693 and 719 (https://peps.python.org/).
    _release(
        "Python", "3.10", "2021-10-04", "https://docs.python.org/3/whatsnew/3.10.html",
        ("Python structural pattern matching",
         r"\bPython(?: v?[\d.]+)? (?:structural pattern matching|match[- /]case)\b",
         "Match a value against structural patterns and bind parts of the input in case branches.",
         r"\b(?:guards?|case branches|destructur\w*|captur\w*|bindings?|unpack\w*|mapping patterns?)\b"),
    ),
    _release(
        "Python", "3.11", "2022-10-24", "https://docs.python.org/3/whatsnew/3.11.html",
        ("asyncio.TaskGroup", r"\b(?:asyncio[. ]|Python(?: v?[\d.]+)? )TaskGroup\b",
         "Run concurrent coroutines in an async context that awaits child tasks on exit.",
         r"\b(?:await\w*|child tasks?|cancel\w*|async context|context manager|coroutines?)\b"),
        ("asyncio.timeout", r"\basyncio\.timeout\b",
         "Bound asynchronous work with a timeout context that cancels the task at the deadline.",
         r"\b(?:deadlines?|cancel\w*|TimeoutError|context manager|time limit)\b"),
    ),
    _release(
        "Python", "3.12", "2023-10-02", "https://docs.python.org/3/whatsnew/3.12.html",
        ("itertools.batched", r"\bitertools\.batched\b",
         "Consume an iterable lazily in bounded tuples, allowing a shorter last batch.",
         r"\b(?:laz\w*|iterabl\w*|tuples?|chunks?|bounded|last batch)\b"),
    ),
    _release(
        "Python", "3.13", "2024-10-07", "https://docs.python.org/3/whatsnew/3.13.html",
        ("asyncio.Queue.shutdown", r"\basyncio\.Queue\.shutdown\b",
         "Stop accepting puts and let consumers drain queued items during graceful shutdown.",
         r"\b(?:drain\w*|puts?|producers?|blocked callers|QueueShutDown)\b"),
    ),
    _release(
        "Node.js", "20", "2023-04-18", "https://nodejs.org/en/blog/release/v20.0.0",
        ("node:test", r"\bnode:test\b",
         "Run test cases with the built-in runner and check outcomes with assertions.",
         r"\b(?:assert\w*|subtests?|fixtures?|test suites?|test cases?)\b|--test\b"),
    ),
]
