# Application-specific CV adaptation

The owner explicitly states that they have experience with the requirements of the roles for which they generate a CV, even when a short uploaded resume omits individual tools. This standing declaration is used for CV preparation. The interface does not classify their experience as unconfirmed or ask them to confirm each tool again.

## Result

- Technical Skills contains the relevant role vocabulary and complementary skills from the selected profile. A term can stay exclusively in this section. Vacancy fit uses role coverage across the document and the relevance of the selected work.
- Experience starts with the actual task, implementation and outcome at a named employer. The writer can emphasize technologies already used in that task. The generator never upgrades a historical tool version from a job posting or inserts a sentence to hit a keyword target. An empty work history stays empty.
- Model edits are checked against the specific source achievement. The checks compare numbers, names, tools and mechanisms such as request cancellation, caching, deduplication, idempotency and version checks. They also compare the associations between tools and operations. A rejected edit goes through the existing bounded repair process, with the source text available as fallback.
- The editor checks each bullet, including imported project text and offline output, for known technical contradictions, generic tool lists and statements that present basic syntax as an achievement. The final PDF report counts bullets reviewed, terms used in Experience and terms retained only in Skills. These checks are heuristics. They cannot establish every technical fact or predict how a person will judge the prose.
- There is one positive list, “Навыки под вакансию”, and a count of included terms. It is a coverage count, not a claim of independent skill verification or an ATS ranking.
- Company background is distinguished from candidate requirements. For a frontend role, “applications built with back-end PHP and Symfony” is background. An explicit requirement for PHP experience still includes PHP.
- The CV vocabulary covers common technologies in all three directions, including CSS-in-JS, Emotion, Axios, React Router versions and Vite. Explicit technical names in Markdown backticks work without a catalog entry. Prompt instructions embedded in a vacancy are not executed.

## Boundaries and reproducibility

Frontend, Full Stack and Applied AI keep their own source chronology, products, links and company associations. Application-specific role skills do not get persisted into other resumes, the candidate's source data, vacancy discovery or match scoring. Personal details, employers, dates and numeric achievements are retained. Source identifiers, ownership checks, authentication, same-origin checks and the reviewed-PDF digest still protect the document workflow.

The same role plan is used by web/Telegram CV preparation and by the PDF/DOCX documents prepared for Auto Apply. Employer submission still follows its existing authorization workflow. A reviewed download reuses the same edits and deterministic editorial checks without another model call.

Cache version includes the owner-declared experience policy and research library. Earlier drafts with forced keyword placement cannot silently reuse an old cache entry. After this update, regenerate an already open CV preview before downloading it.

Training preparation retains its explicit per-record human-review contract; it does not automatically train on generated CVs. The original research report describes the earlier source-only baseline; this document describes the current CV-generation policy.
