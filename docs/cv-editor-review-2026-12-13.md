# JobPilot CV review, 13 December 2026

The CV generator uses one selected resume per vacancy. The same content selection applies to the web app, Telegram and application documents. Search ranking and the stored source profiles are unchanged.

## How the editor works

1. Extract role terms, their priority and versions. Skip company background and benefits. Treat example cloud providers introduced by “such as” as alternatives. Prefer the first stated provider in these examples.
2. Choose relevant work within each employer. The writer receives only achievements selected for the document and gets a short list of relevant tools per task. A second pass can repair a rejected achievement within the existing time budget. When the model is unavailable the editor still runs.
3. Preserve the selected resume’s dates, product associations and numbers. Check model output for changed metrics, copied vacancy passages, changed employers and known technical contradictions. The owner's standing declaration covers skills missing from the short resume. Placement of these tools in a particular task is inferred from its wording.
4. Write the target role and a short overview of relevant product work. Leave implementation details and results in Experience. Omit duplicate sentences and counts that simply repeat named features.
5. Group vacancy terms and related source skills by category. Combine related names such as CSS-in-JS (Emotion). Render a selectable, single-column PDF. Try a compact layout if a short final page would contain only a few lines. Trim lower-priority detail from oversized documents while retaining employers and role terms.

## Seven checks

| Check | Signals |
| --- | --- |
| Vacancy fit | Role, primary stack, coverage across Experience and Technical Skills |
| ATS compatibility | Extracted PDF text, headings and role keywords |
| Technical specificity | Actions, mechanisms, outcomes and specific tool contradictions |
| Natural English | Punctuation, repeated words, hedging and sentence length |
| Persuasiveness | Employment context, actions and observable results |
| Originality | Filler, repeated sentences, lists of tools and verbatim vacancy passages |
| Readability and structure | Skill categories, section order, length and rendered pages |

These are heuristic checks. They do not measure interview probability, independently verify employment or reproduce an employer's ATS. Review individual technologies and outcomes in the preview. Downloading uses the reviewed edits and document digest without another model call.

## Reproduction

Run the comparison on the three local resume texts with the same three synthetic vacancy descriptions. This exercises the deterministic editor without model inference. Only aggregate values appear in the [comparison](cv-editor-evaluation-2026-12-13.json).

```text
python scripts/evaluate_cv_editor.py --baseline-ref 8bf1725da5cff75593a0ddb62be5acd8481403ff --output data/cv-editor-evaluation.json
```

The comparison loads the previous editor, role extraction and PDF renderer from Git. Source selection and the new scoring rubric are shared by both runs. For public-interface verification the test suite checks preview, authorization, resume isolation, document digest and download.
