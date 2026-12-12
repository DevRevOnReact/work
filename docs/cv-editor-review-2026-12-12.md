# CV editorial review - 12 December 2026

The owner-declared experience policy remains in effect. Role skills belong in ordinary commercial Experience bullets and Technical Skills, without experience-gap labels or repeated skill confirmation. Frontend, Full Stack and Applied AI remain independent source histories.

| Requirement | Previous behavior | Current behavior |
|---|---|---|
| Relevance order | Requirement modality followed by alphabetical skills | Title, mandatory requirements, repeated role needs and direction-specific core stack establish priority; relevant results precede weaker details within each employer |
| Summary | Selected original sentences or a copied employment bullet | New target-role Summary with priority technologies, product/task context and a relevant outcome or concrete commercial contribution |
| Experience keywords | Added sentences could become generic or long | Task-specific additions, bounded tool clusters, sentence cleanup and splitting; required terms retained after pruning |
| Technical Skills | Vacancy-specific list | Same full role coverage, ordered by importance instead of alphabetically |
| Technical detail and metrics | Existing achievements and numbers | Existing outcomes remain; named implementation controls can be counted to show scope; added scope numbers are allowed without replacing original outcomes |
| Natural English | Model prompt and source text | Active verbs, cleanup of corporate filler and tentative wording, duplicate removal and ASCII hyphens |
| Length and layout | General PDF rendering | Actual rendered-page count, compact readable layout when needed, removal of lower-value duplicate/detail bullets while retaining all employers and role coverage |
| Final review | No five-part report | Five scores and their concrete checks are returned with the reviewed PDF and displayed in web/Telegram previews |

## Five criteria

1. **Vacancy fit:** weighted requirements in Experience and Technical Skills, target role and primary stack in Summary, priority order.
2. **ATS compatibility:** selectable PDF text, standard one-column structure, extracted keyword coverage.
3. **Technical specificity:** concrete action statements, tools and quantified outcomes or implementation scope.
4. **Readability:** bounded bullet lengths, clear English, no tentative/corporate filler or long dashes.
5. **Structure and length:** actual PDF page count, word count and retained employer chronology.

These are reproducible editorial checks on the generated document. They do not measure a particular employer's ATS ranking, interview probability or independent verification of a career history. The target is at least 9/10 on each criterion for the three maintained resume directions; weak fixtures do not receive automatic tens.

## Evaluation method

The same current rubric is applied before and after the change. The baseline is Git revision `15c3c46c7930631123e3e7a61f3338a531ebdf5a`. Inputs are three private resume texts and three original synthetic role briefs, with no model inference, external submissions or messages. Only aggregate measurements are published in [the evaluation JSON](cv-editor-evaluation-2026-12-12.json).

Reproduce locally with:

```text
python scripts/evaluate_cv_editor.py --baseline-ref 15c3c46c7930631123e3e7a61f3338a531ebdf5a --output data/cv-editor-evaluation.json
```

On the VPS, `python scripts/evaluate_cv_experience.py --no-model` evaluates actual stored resume/job pairs and prints only aggregates. The regular mode additionally exercises the configured local CV model. Public HTTPS checks cover the final PDF digest, per-resume isolation, cache reuse, owner authentication and Telegram preview without sending messages.

No extra inference is required for Summary, editorial cleanup, PDF fitting or the five-part review. Existing review/download semantics remain: downloading the reviewed version does not generate new wording. Auto Apply's PDF and DOCX preparation share the same reviewed content selection; external employer submission keeps its existing authorization workflow.
