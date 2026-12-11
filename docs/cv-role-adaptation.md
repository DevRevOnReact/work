# Application-specific CV adaptation

The owner explicitly states that they have experience with the requirements of the roles for which they generate a CV, even when a short uploaded resume omits individual tools. This standing declaration is used for CV preparation. The interface does not classify their experience as unconfirmed or ask them to confirm each tool again.

## Result

- Relevant role requirements are included in Technical Skills and ordinary Experience bullets. Wording describes completed work in English, without tentative proposals or separate case headings.
- The writer can use role technologies absent from a source bullet. Source-only technology and lexical-overlap gates do not apply to this mode.
- A deterministic completion pass places remaining role terms in existing employment bullets by task context: interfaces, API integration, navigation, delivery, testing, backend/data or AI workflows. This also runs when the model is unavailable or returns unusable JSON. The fallback still produces a complete CV; it does not show an experience-gap message.
- There is one positive list, “Навыки под вакансию”, and a count of included terms. It is a coverage count, not a claim of independent skill verification or an ATS ranking.
- Company background is distinguished from candidate requirements. For a frontend role, “applications built with back-end PHP and Symfony” is background. An explicit requirement for PHP experience still includes PHP.
- The CV vocabulary covers common technologies in all three directions, including CSS-in-JS, Emotion, Axios, React Router versions and Vite. Explicit technical names in Markdown backticks work without a catalog entry. Prompt instructions embedded in a vacancy are not executed.

## Boundaries and reproducibility

Frontend, Full Stack and Applied AI keep their own source chronology, products, links and company associations. Application-specific role skills do not get persisted into other resumes, the candidate's source data, vacancy discovery or match scoring. Personal details, employers, dates and numeric achievements are retained. Source identifiers, ownership checks, authentication, same-origin checks and the reviewed-PDF digest still protect the document workflow.

The same role plan is used by web/Telegram CV preparation and by the PDF/DOCX documents prepared for Auto Apply. Employer submission still follows its existing authorization workflow. A reviewed download reuses the exact wording and deterministic completion pass without another model call.

Cache version includes the owner-declared experience policy and research library. Earlier source-only drafts cannot silently reuse an old cache entry. After this update, regenerate an already open CV preview before downloading it.

Training preparation retains its explicit per-record human-review contract; it does not automatically train on generated CVs. The original research report describes the earlier source-only baseline; this document describes the current CV-generation policy.
