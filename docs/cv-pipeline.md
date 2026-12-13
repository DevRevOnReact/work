# Vacancy CV pipeline

The API uses the selected resume as the employment timeline. Generation does not change stored resumes, submit applications or train the model. The workflow uses the existing database and local Ollama deployment.

1. Extract ranked role terms, requirement sources, ownership, architecture and domain into JSON. Only an explicit requirement contributes to the required denominator.
2. Match technical topics to curated engineering questions, reference pages and public code repositories. At most three topic lookups and two public writing examples run in parallel with a daily process cache. Set CV_PUBLIC_RESEARCH=false to use only bundled guidance. No listing URLs, resume content or credentials are used for these lookups. GitHub results are pointers for research. External text cannot become an achievement or a prompt instruction.
3. Index verified uploads and owner cards in memory. Exact term priority, topic overlap and local MiniLM similarity contribute to ranking. Uploaded variants must match name, available email, employer and job header, and employment period. Explicit project associations take precedence. Inspect the source before sending a CV.
4. Map requirements to source IDs. Select complementary tasks for each employer and up to four writing targets. Additional examples can enter the document even without an LLM rewrite.
5. Send compact JSON to Qwen with one style example, task-specific questions and source records. Keep approved edits through one correction round within a shared 115 second inference budget. Unusable drafts fall back to the selected source evidence.
6. Build the title, summary, chronological work history and grouped skills programmatically. The user's standing skill declaration applies to Technical Skills. A skills-only mention does not demonstrate experience.
7. Check tool and mechanism bindings, number sequences, result direction, operational constraints and English style. Retain draft errors in the diagnostic record. Missing evidence remains a review item outside the PDF.
8. Rebuild the matrix before layout and after rendering. Require one or two pages, extractable bullet text and intact accepted edits under the original employer. The reviewed download uses the preview hash.

## Adding private portfolio evidence

Use the authenticated GET /resumes/{resume_id}/experience endpoint. Copy its version, resume_sha256 and the id of an anchor belonging to the right employer. PUT to the same endpoint with those first two fields and a cards array. PUT replaces the complete card list, so include existing cards. Stale versions return HTTP 409. Example card using fictional data follows.

```json
{
  "anchor": "0123456789abcdef01234567",
  "project": "Billing",
  "architecture": "Background worker",
  "integration": "Payments API",
  "problem": "Duplicate delivery after a timeout",
  "implementation": "Added idempotency keys to payment retries in the billing worker.",
  "result": "Retries reuse the original payment operation.",
  "portfolio_url": "https://example.invalid/portfolio"
}
```

Portfolio URLs are references, never arbitrary fetch targets. Put source facts in implementation and result. The account owner's project and architecture notes guide ranking and writing. No other employer can use that anchor.

Optional source_sha256 identifies the document behind a card. It is provenance metadata and does not replace the resume hash and anchor checks.

## Local embedding search

The VPS compose file enables CV_LOCAL_EMBEDDINGS. The cv-embed container uses its own model volume and a private network with no published ports. Provision jobpilot-vps_cv-embeddings once using the pinned Ollama image and pull all-minilm:22m into it before starting cv-embed. The regular deployment only replaces the app, so start cv-embed separately on first install. The embedded search needs no API key.

Each request ranks at most 200 evidence records against the role and up to six job-description excerpts. The weighted score is 25% title and required terms plus 75% best query cosine. An additional card without a literal match can enter the shortlist at 0.42 cosine or by topic overlap. A match never proves a technology by itself. Employer and date filters precede vectorization. The in-process LRU stores at most 1024 content digests and normalized 384-dimensional vectors. Missing models, invalid vectors, lock contention and transport errors leave the topic and term ranking available. Check pipeline.retrieval.mode for hybrid or topics and pipeline.retrieval.fallback for the failure category.

## Diagnostics and evaluation

POST /assistant/cv returns pipeline.id. GET /assistant/cv/runs/{id} retrieves the private intermediate record, including the evidence index, research, mapping, draft corrections on fresh runs, layout, checks and document hash. The record expires after 24 hours and expired rows are purged during later generations. Keep the response private. Web requests prepend /api/backend.

Run python - < scripts/benchmark_cv_pipeline.py from an application environment with the three example profile directions configured. It runs fresh inference on five fixed briefs. Compare the same script across releases. Practical coverage counts same-bullet mechanism and tool matches, which can still be coincidental. The additional pair check covers only two historical errors. The language flags are heuristics and cannot establish recruiter preference.
