# Architecture

## Runtime

Next.js provides the UI and same-origin backend proxy. FastAPI owns PostgreSQL (Docker) or SQLite (native local development). One API process starts `SearchRuntime`, which holds a single search executor thread and checks due three-hour searches every 30 seconds. No Redis, Celery or browser imports are required by the default search runtime.

Searches are claimed with a conditional database UPDATE before entering the queue, so duplicate manual/scheduled requests cannot queue the same search twice. Queue/running state and results live in `saved_searches`; process restart marks interrupted local work as failed while preserving the last results. A running search fetches feeds with concurrency three and an eight-minute I/O bound. A five-minute in-process cache is bounded to 256 feeds or 30,000 jobs and shares successful feeds across resume searches. It is only an optimization, not the source of truth.

`schedule.py` supplies the same three-hour UTC slots to the embedded scheduler, GitHub Actions runner and optional Celery scheduler. A failed run does not loop within its slot. Initial discovery uses 30 days and subsequent successful searches use an overlapping seven-day window. Unknown publication dates and older open listings have separate archive pools. Updated/discovered/verified timestamps never substitute for publication. Progress commits independently from feed loading and results. Failed runs retain previous results with an explicit UI label. Multiple Uvicorn processes must not own the embedded runtime; use one API process as configured. SQLite remains a local development database.

## Evidence and scoring v3

The active matcher performs zero LLM calls. `matching_legacy.py` and `legacy_rules.py` freeze v2.4 for paired evaluation only. Recruiter reply generation remains a separate existing assistant integration.

```mermaid
flowchart TD
    matrix[Editable direction / title-skill query / geography matrix] --> feeds[Public ATS feeds and bounded Himalayas queries]
    feeds --> records[Normalized vacancy records: separate publication, update, discovery and verification dates]
    resume[Verified original resume bytes] --> evidence[Quoted skill/task evidence and union of dated employment intervals]
    records --> titlegate[Title family must match the selected resume headline]
    resume --> titlegate
    titlegate --> requirements[Quoted structured requirements: required / preferred / unclear]
    requirements --> constraints[Compatible / incompatible / unknown constraints]
    evidence --> score[Ten criteria: each 0-10, including uncertainty bounds]
    constraints --> score
    score --> selection[Whole-resume assessment, category and deterministic ranking]
    selection --> storage[PostgreSQL assessments, immutable change audit and outcomes]
    storage --> web[Web / Telegram mini app / review archive]
    storage --> outbox[Deduplicated existing notification outbox]
```

`score_rules.py` defines ten equal maxima, evidence strengths (performed task 1.0, Skills 0.8, mention 0.6), a two-point per-year experience deficit, priority lower bound 80, promising lower bound 70, and a minimum description length of 40 words. Unknown criteria retain explicit lower/upper bounds, never an automatic midpoint. Absent skill evidence contributes zero confirmed skill match. Each structured requirement has one assigned criterion ID. Role alignment is scored within its own ten points; there are no ranking bonuses or feedback deductions outside the criteria.

Matcher v3.1 adds a separate title admission rule in `title_match.py`. The selected resume headline and filename establish role families; description keywords cannot turn Country Manager, support, mobile, sales or another unrelated title into a software match. Alias titles and closely related full-stack/frontend/backend roles remain supported. Unknown or mismatched titles are excluded from recommendations while their assessment stays in the archive. Top and every vacancy-review notification require a confirmed lower score of at least 70; a 69–99 interval fails. The same rule guards queue creation, review delivery, application approval notifications and legacy job alerts. A stale title is classified again at dispatch. Version refresh reuses verified resume records, including hidden hyperlink provenance, and rescoring retains source and outcome history.

Matcher v3.2 keeps the ten-criterion arithmetic but adds an independent recommendation gate: confirmed role score >= 7, stack >= 4, at least 75% coverage of the extracted implementation-language/framework groups, responsibilities >= 6 with at least one documented project-task passage, and no missing explicit mandatory implementation group or unsupported specialist platform. Explicit specialist role titles take precedence over incidental description keywords. Auxiliary-tool gaps remain visible in the score rather than automatically eliminating a matching implementation stack. Staff/principal roles require corresponding grade evidence. Data/analytics/scientist titles are distinct from AI/ML engineering. Remote format, geography and timezone must be confirmed before recommendations; legal/contract details may still be explicit clarification items. Unsupported-language descriptions cannot establish absence of mandatory conditions. Excluded/unconfirmed assessments remain in the archive, and automatic applications retain their existing approval/submission boundaries.

The 2026-12-08 operational investigation observed 198 completed runs and 2,830 first-discovered records over eight days: scheduling was active, but recommendation quality and source handling failed. A read-only server comparison used 1,525 existing records, followed by a four-query/one-page Himalayas probe (43 distinct open feed entries). These are diagnostic samples, not an estimate of real-world precision or recall. Corrected behavior has synthetic regressions for unrelated data/scientist roles, missing core stacks, generic software titles hiding NetSuite, unsupported geography/grade/language, partial rate-limited feeds, and confirmed undated listings.

Revision v3.2.1 also distinguishes ongoing engineering contracts from output-paid AI-training/coding-task gigs when the selected resume explicitly seeks a long-term contract. Building real AI products and evaluating their reliability remain valid work; an AI mention alone never triggers this exclusion. Revalidation covers existing top cards as well as archived feed records so legacy Himalayas publication snapshots can be corrected from the current detail response.

Revision v3.2.2 treats a generic software title with a Python/React implementation stack as full-stack even when its title mentions AI-assisted coding. Development tooling does not by itself establish an Applied AI profession or give the AI search an unjustified role bonus.

Task extraction treats both "API" and "APIs" as the same capability. The plural must retain its original project-task evidence instead of lowering the candidate's responsibility score.

Closed-source state suppresses a top card even when an older snapshot has no source-revision marker. Every Himalayas card requires a successful open-detail check, including legacy cards with an old publication timestamp; an old timestamp cannot bypass verification.

Revision v3.2.3 explicitly classifies Agentic Software Engineer and Agent Systems/Platform Engineer as Applied AI professions. React/TypeScript requirements cannot make these titles a Frontend profession; they are assessed in the AI resume's independent search.

Himalayas `pubDate` remains an update timestamp, never a publication date. A detail-verified, unexpired match with unknown publication can enter the top using its immutable first-discovery date for the 30-day selection/notification window; the API and UI still expose `published_at=null` and explicitly label publication as unknown. Candidates below a confirmed 70 are not detail-checked for top admission. The source query defaults focus on the candidate country (which also includes worldwide matches), use simpler role queries and `ai_training=hide`. This follows the [official API semantics](https://himalayas.app/api). Arbeitnow preserves completed pages after HTTP 429, reports incomplete coverage and shares a one-hour disk cache across resume searches; it does not retry rate limits early. GetYourGuide's retired Greenhouse board is retained disabled and replaced by its current Ashby board without re-enabling an explicitly disabled replacement.

The ten parameters, in tie-break priority, are availability, role direction, core stack, main tasks, grade/experience, product/domain, responsibility, production practices, English/communication, and other mandatory conditions. Lower bounds determine ranking. Upper bounds never promote sparse advertisements. Missing core work remains a visible major gap. Short/incomplete descriptions cannot assert absence of other requirements. An explicit full description with no other mandatory conditions receives 10 for criterion ten, with the reason preserved.

Only an explicit mandatory working condition, confirmed contradictory candidate evidence, and a retained source quotation can produce an automatic incompatibility. Missing skills, years, optional technologies and uncertain English do not exclude a vacancy. Remote Europe and unqualified country labels retain uncertainty; structured country restrictions and explicit residency prohibitions are evaluated separately. Unspecified B2B support remains a critical unknown when the candidate prefers B2B. Salary is compared only when the owner supplies an expectation; missing or incomparable salary passes with a note.

`candidate_evidence.py` records file/hash/line/quote, task versus Skills evidence, employer/project context and date precision. It unions overlapping employment periods. Technology tenure is sourced only from explicit technology-duration evidence. Directional tenure is a lower bound from attributable roles, never a copy of total software tenure. Conflicting explicit tenure and listed dates retain both values. Current employment uses runtime time. Facts about citizenship and work authorization are never derived from a resume address.

`vacancy_records` retains the normalized source snapshot and first discovery. `search_assessments` retains per-search, whole-resume decisions, including exclusions, unknown dates and reserves. `/searches/{id}/assessments` pages the archive and `/searches/{id}/reevaluate` replays it without source requests or messages. Meaningful source changes enter immutable `audit` history. Listings missing from a complete primary ATS feed are retained as no longer listed; incomplete feeds cannot establish closure. Original resumes, application attempts and existing audit records remain intact.

Deduplication prefers authoritative ATS identity and canonical/application links. Distinct authoritative IDs survive identical company/title text and generic shared apply forms. Cross-provider mirrors require a shared specific target or matching company/title/location with strong content similarity. A winning card retains one complete resume assessment. Notification URL history is preserved by migration 0017; meaningful updates have their own idempotency key.

### Reproducible scoring table

| Criterion (maximum 10 each) | Rule |
| --- | --- |
| Availability | 10 if stated conditions are compatible; 0 for evidenced incompatibility. Unresolved conditions retain a range; compatible conditions determine its lower bound. |
| Role | 10 for the matching primary direction, 7 for an adjacent supported direction, 0 for unsupported main work. An unclear role retains 0–10. Content and explicit management/non-software roles are considered. |
| Mandatory stack | Rounded mean over required/unclear technology groups: task evidence 1.0, Skills 0.8, mention 0.6, absent 0. OR groups need one alternative. Preferred skills can add one point only when core is at least 8 and no core group is missing; cap remains 10. |
| Main tasks | Rounded mean of evidence strengths for extracted task groups. Production and ownership groups are assigned to their own criteria. |
| Seniority/tenure | Each attributable duration starts at 10 and loses 2 per missing year, bounded at 0. The most restrictive applicable requirement determines the criterion. Unknown technology/directional years retain an interval; general software years are not substituted. |
| Product/domain | Rounded proportion of extracted product/domain signals present in the resume. |
| Ownership | Rounded evidence-strength coverage of explicit ownership, review and mentoring tasks. |
| Production | Rounded evidence-strength coverage of explicit operational tasks and production tools. |
| English/communication | Explicit CEFR minimum starts at 10 and loses 3 per level of confirmed deficit. Descriptive fluency without a precise mapping remains unknown. |
| Other | Additional mandatory conditions only. A degree needs evidence or a stated accepted equivalent. Unresolved conditions retain ranges. No additional mandatory condition in a full description gives 10 with an explanation. |

An absent requirement in a partial description remains unknown. Stack and main responsibilities need affirmative information even in an otherwise full description. Final totals sum the ten lower and upper bounds. Category comes first, then lower total, then the ten criteria in their stated order; no score adjustment occurs outside the criteria. `score_rules.py`, `matching_v3.py` and `requirements.py` are the change points for future corrections.

## Search controls and verification

Scoring commits batches of 200 observations and retains a maximum of 500 full cards in each search snapshot; all assessments remain available through archive pagination. Resume and repeated requirement extraction are cached with bounded caches. Archive replays over 500 observations return HTTP 202 and use the existing search executor, with pollable progress and notifications disabled. Source I/O is not performed by replay. Pending application preparation refreshes the latest retained source; its revision is bound into the approval fingerprint and checked again before submission. Autonomous submission requires a priority assessment.

`/search-policy` stores the editable matrix and defaults in candidate settings. Frontend, full-stack and Applied AI are primary directions. An automatically created Python backend direction is initially disabled and can be enabled or edited. Defaults are 30 source pages, five pages per query and 36 HTTP attempts per source. Himalayas requests are spaced six seconds apart. Empty/repeated pages terminate pagination; a reached budget explicitly marks incomplete coverage. All queries receive a first pass before deeper pages. Existing explicit user filters remain effective; known generated title/skill filters are upgraded to content-based selection.

Authoritative ATS feed presence supplies a timestamped source check. Himalayas detail checks have a separate eight-request/60-second bound and preserve failed/budget/closed statuses. Unknown publication dates remain separate, including Himalayas `pubDate`, which represents an update. Top includes current categorized matches with affirmative role/core evidence and may include uncertainties. Its maximum publication window is 30 days, while repeat searches place older entries into reserve. Favorites retain their history and never authorize automatic submission.

`recruitment_outcomes` links an owner-recorded application/recruiter reply/interview/rejection/offer to the vacancy, search direction through its assessment, exact resume, optional existing application and immutable scoring snapshot. It is outcome recording, not a conversion prediction.

CI runs migrations, backend behavior and types, existing application/browser safety tests, frontend production build and browser fixtures. `evaluate_matching_v3.py` performs paired replay on identical data. Actual PDF comparisons and small labelled synthetic fixtures are reported separately. No interview uplift is asserted without real recorded outcomes. LinkedIn remains a verified-import queue; automatic LinkedIn discovery needs a separate supported integration and is identified in diagnostics.

Company discovery returns HTTP 202 from `/companies/discover/start` and runs a bounded background task. `company_discoveries` stores the region, progress and result; `/companies/discoveries` restores the visible state after navigation/reload and marks jobs older than five minutes as interrupted. The worldwide mode connects curated IT boards; country mode inspects public GitHub profiles, with at most three concurrent profile requests and a three-minute deadline. Existing synchronous `/companies/discover` clients remain compatible. Official referral evidence, catalog membership and self-reported profiles have separate signal kinds.

## Regional top and application answer packets

`vacancy_regions.py` assigns display groups EMEA, EUROPE, USA, CANADA, ASIA and OTHER from structured country restrictions, listing location and conservative known-city mappings. A multi-region listing can occupy several groups. Worldwide and unestablished geography remain OTHER. Region selection does not change scoring or work-eligibility decisions. The top endpoint calculates group counts after whole-resume deduplication and before pagination; provider and favorite filters remain effective. Web and the authenticated Telegram mini-app share the same classification.

The “Prepare message” link passes a saved vacancy reference and selected-resume hint, not a truncated browser description. The assistant resolves the complete server snapshot and queues a durable `application` request. Greenhouse fields come from its [public Job Board API](https://docs.greenhouse.io/job-board#retrieve-a-job); Ashby and Lever use an isolated anonymous browser to inspect currently visible public form fields. Only fixed ATS destinations and known public read queries are allowed. Uploads, submissions, arbitrary writes, third-party tracking and WebSockets are blocked; no candidate facts, files or credentials are put into that browser. Radio/checkbox groups remain one question with their actual options. Hidden infrastructure fields are omitted. Conditional, protected or unavailable questions are explicitly identified as incomplete coverage; additional questions can be pasted by the owner.

`application_assistant.py` uses one intact verified resume for the packet. Unknown legal status, consent, compensation, dates, personal anecdotes and incompatible choices require owner input. Professional questions receive one English answer each, in bounded structured model batches with exact question-ID validation. `reply_grounding.py` separates supported personal history from motivation and proposed technical solutions. Answers use the vacancy's tasks and priorities and may apply professional knowledge beyond the CV; past achievements, tenure, employers and candidate links still require evidence. Proposed solutions are labelled as approaches. Partial results and lease heartbeats are committed between batches, and a profile change invalidates the packet. New request IDs never reuse previous answers or send conversation history to the model; the same request ID remains idempotent. JSON storage in existing `reply_drafts` requires no new migration and keeps the existing retention/deletion rules. Existing clients still receive the single professional opening through `variants`.

Personal-claim checks normalize numeric quantities written as words, validate duration units, and retain employer context separately from the original quoted passage. An employer named in an experience answer scopes the following personal claims, including references such as "this project involved": tasks from another employer cannot supply its evidence. A single-project question cannot combine cited facts from different employers even when the answer omits their names. Personal expertise in accessibility/WCAG also requires evidence. Approach answers retain complete future-facing sentences and discard personal-history sentences, possessive history references and unsupported links; they carry no resume-evidence claims. An unavailable clean proposal uses a labelled future-action fallback. Generic motivation/project fallbacks retrieve a vacancy-relevant example and connect it to the role's priorities. These deterministic checks reduce factual errors; they are not a semantic entailment guarantee, and the UI asks the owner to review the cited personal experience before sending.

The UI shows separate editable question cards, evidence, copy-one/copy-all actions, the actual source description, explicit missing-answer states and a selected-resume download. Reload restores the current request instead of creating a new generation. Web and Telegram request `current_only=true`: only the requested/current packet is selected from the database, and the seven-day history list is absent. The legacy history API stays compatible for older installed clients; retained rows are never generation context. User edits are local drafts; they do not silently become permanent profile declarations.

Application generation first publishes copyable English source drafts for supported professional questions, while the local model improves their wording. A model timeout, malformed packet, unknown reference or unsupported claim retains the cited source draft instead of replacing it with an empty card. Unrelated facts never substitute for missing evidence, and legal/compensation declarations retain their explicit-input policy. The model uses four-question batches, short local question/fact aliases and an inline JSON schema repeated in the prompt, following [Ollama's structured-output guidance](https://docs.ollama.com/capabilities/structured-outputs). References are mapped back to server-owned IDs and validated; model failure logs contain categories, not private prompts. The UI provides an explicit retry for completed/failed preparations, preserving the previous history. A packet with no confirmed employer questions is labelled as a vacancy reply rather than suggesting a questionnaire was found.

Resume parser version 5 preserves exact web links separately from the employment/skill text in `resume_links`. It reads visible URLs, PDF URI annotations, linked DOCX relationships in the body/headers/footers, and Word hyperlink field codes. It does not visit targets or execute document actions. Only HTTP(S) addresses without credentials/control characters are accepted. Personal GitHub profiles, repositories, LinkedIn profiles, personal sites and other source links remain distinct; missing or conflicting addresses require owner input. The selected intact resume owns these fields: shared profile settings and another CV cannot supply replacements. Application cards, recruiter replies and the form answer engine return exact source URLs with citations without an LLM call, and generated URLs without cited resume evidence are rejected. Startup refreshes extraction from verified originals; client profile saves cannot overwrite link provenance.

### Local model evaluation, 30 November 2026

The VPS has eight AMD EPYC-Genoa vCPUs and 15.62 GiB RAM with no compute GPU. Three synthetic application tasks were run per model in an isolated internal-network container limited to three CPUs and 8 GiB RAM, using Ollama 0.40.18, a 4096-token context, at most 230 output tokens and temperature 0.2. Models were unloaded between cases; filesystem caching was uncontrolled. No candidate data or notification was used. Raw answers, token counts, acceptance failures and method details are in [the benchmark receipt](local-model-benchmark-20261130.json).

| Local model | Mean wall time | Output tokens/s | Loaded memory reported by Ollama | Accepted drafts |
| --- | ---: | ---: | ---: | ---: |
| Gemma3 4B | 18.75 s | 11.07 | 2.69 GiB | 0/3 |
| Qwen3.5 4B Q4_K_M | 20.26 s | 9.90 | 2.93 GiB | 3/3 |
| Qwen3 8B Q4_K_M | 32.65 s | 5.77 | 5.54 GiB | 2/3 |

Acceptance checks cover JSON, English, separate evidence IDs and supported past claims. This is a small task-specific test, not a general intelligence benchmark, and loaded model size is not peak RSS. Qwen3.5 4B is selected for this deployment through `ASSISTANT_MODEL_NAME=qwen3.5:4b-q4_K_M`; thinking is disabled for concise drafts. It fits the existing six-GiB model-container limit and three-CPU budget. Gemma remains installed as a fallback. Model weights come from the [official Qwen3.5 Ollama package](https://ollama.com/library/qwen3.5:4b-q4_K_M); generation stays on the VPS. The setup seed accepts the configured model name for reproducible installation.

## Modules

- `api.py`: application assembly, lifespan and health checks.
- `profile_api.py`, `resume_api.py`, `source_api.py`, `job_api.py`, `history_api.py`: focused route groups; existing history remains available.
- `http.py`: shared HTTP serialization and optional server authentication, without circular API imports.
- `resumes.py`: document parsing, per-document provenance, activation and rescoring. Shared preferences survive upload/activation.
- `search_setup.py`: idempotent setup of missing searches, including recovery of older stored resume text when its file hash matches. Existing searches are never overwritten.
- `searches.py`: validated filters, explicit any/all matching, workplace classification, resume-specific scoring and result sorting. Cheap filters run before scoring.
- `search_runner.py`: bounded public feed fetches, cache, source errors and durable result writes.
- `search_runtime.py`: local queue and three-hour scheduling, separate from HTTP handlers.
- `schedule.py`, `progress.py`: shared schedule slots and bounded activity snapshots.
- `company_discovery.py`: durable background discovery and user-visible failure recovery.
- `companies.py`: employer identity normalization, scoped evidence, starter catalog and bounded public-profile discovery.
- `company_api.py`: directory search, manual addition, evidence filters, discovery limits and errors.
- `workers.py`: optional legacy Celery adapter; it delegates saved searches to the same runner.

Frontend `app/page.tsx` composes a workspace. `components/` contains separate search editor, filters, results, progress, companies, contacts, resumes and sources views. `hooks/` owns queries, action state and directory discovery/search state. `lib/` owns API requests, DTO types and filter metadata. Search-list polling excludes full job descriptions, polls every two seconds while busy and every 15 seconds while idle to detect scheduled starts. Only the selected search fetches full results. Company discovery polls its durable state and invalidates the directory at completion. Regions come from the API to keep backend validation and UI options in sync. Results are rendered 20 at a time.

## Persistence and safety boundaries

Candidate JSON retains shared preferences and per-resume extracted facts. Saved searches reference the exact resume. Employer evidence has a kind, source URL, check date, scope note and confidence (`official` or `self_reported`). Existing boards and manually reviewed referral contacts appear in the company directory without being deleted or reclassified as verified evidence.

Low-scoring legacy jobs remain available for reevaluation after resume changes. Filtering does not drop audit triggers or erase job/application history. The legacy submission readiness threshold and durable submit-intent boundary remain in place. Default search workflows never submit applications.

The default development stack has no browser login. Compose publishes only the web port on loopback; native servers also bind to loopback. Same-origin checks still reject cross-origin mutations, and the proxy preserves path/body limits. Optional server authentication is isolated in `http.py`. Uploaded files retain random storage names, size limits and SHA-256 integrity checks.

## Resource configuration

Default Docker services: database, API, web. The production image uses a pinned runtime-only dependency lock; browser binaries and Celery dependencies are optional. PostgreSQL shared buffers, connection count and work memory are bounded; service memory/CPU ceilings are explicit. No old database or artifact volume is removed. Upgrade with `docker compose up -d --build --remove-orphans` to stop old idle services too. Image/build-cache cleanup is deliberately separate from changing the running app.
