# CV writing research and learning plan

Current CV generation follows the owner's subsequent standing declaration of role experience: see [Application-specific CV adaptation](cv-role-adaptation.md). The source-only gates and trial results below document the original baseline; they do not restrict inclusion of omitted role technologies in the current CV workflow.

Research date: 11 December 2026. Scope: the owner's independent Frontend, Full Stack and Applied AI resumes. Generated application materials remain English; the application interface remains Russian.

## Method and limits

Selected primary university career guidance, public computer-science samples and a software-engineering recruiter guide. Compared advice on evidence, role relevance, accomplishment structure and readability. These sources do **not** establish a universal “best CV” or prove that a particular example caused a hire. Student samples inform layout, not seniority. No private candidate resumes were scraped, copied or added as candidate facts. The runtime's three short style examples are original, fictional examples, clearly marked as such.

| Source | Finding used | Change in JobPilot |
|---|---|---|
| [Harvard career guide](https://careerservices.fas.harvard.edu/resources/create-a-strong-resume/) | Specific, active, fact-based writing; tailoring and readable chronology | Preserve employers/dates; prioritise evidenced achievements relevant to the vacancy |
| [MIT career toolkit](https://capd.mit.edu/resources/career-toolkit-crafting-an-effective-resume/) | Project, action and result; explain contribution | Achievement sentences connect the actual product/task, implementation and supported outcome |
| [CMU CS guides and samples](https://www.cmu.edu/career/students-and-alumni/resource-library/resumes-and-cover-letters/index.html) | Targeted technical evidence and readable examples | Conventional Experience and Technical Skills sections; no invented case appendix |
| [Stanford public examples](https://careered.stanford.edu/sites/g/files/sbiybj22801/files/media/file/resume_and_cover_letter_examples.pdf) | Relevant, verifiable accomplishments | Do not replace missing outcomes with invented numbers or scale |
| [The Muse software-engineer guide](https://www.themuse.com/advice/how-to-write-software-engineer-resume-example) | Tailor the account of work to the role; show relevant technical breadth | Direction-specific focus, supported terms and product context, rather than keyword stuffing |
| [UC Davis accomplishment guidance](https://hr.ucdavis.edu/departments/learning/toolkits/career-dev/action/accomplish-guidelines) | Action, project and supported result | Clear achievement verbs; keep the original result and measurement |

## Three independent directions

| Resume | Focus when supported by that resume | Boundary |
|---|---|---|
| Frontend | User journeys, React/TypeScript interfaces, request/render state, component reuse | Backend/AI tools from another variant cannot be added to its employment bullets |
| Full Stack | Product delivery across interfaces, typed APIs, persistence, access, payments and recovery | Each implementation remains with the source employer and product |
| Applied AI | Production AI features, retrieval, evaluation, review of ambiguous outputs and failure handling | A model, technique or evaluation result must be present in that source fact |

Creativity means stronger structure, more precise phrasing and choosing the most relevant actual work. It does not establish that the candidate worked on the target employer's product or used tools listed only in the job description. A standalone project without an explicit employer is excluded from the final CV and flagged in the preview until the source or owner confirms the association. Owner confirmations use authenticated `PUT /resumes/{id}/project-employer`, require the current source SHA and an existing project and employer in that resume, and are recorded in the audit log. They are retained per artifact, survive reactivation and are never shared with other variants or set through a generic profile save. Conflicts with an explicit source employer are rejected.

## Runtime architecture

```mermaid
flowchart TD
    A[Saved vacancy and selected resume ID] --> B[Verify selected source SHA]
    B --> C[Parse source achievements and exact employer headers]
    C --> D[Rank actual achievements against vacancy requirements]
    D --> E[Select up to two achievements across relevant companies]
    E --> F[Direction-specific research guidance and style example]
    F --> G[Private VPS Ollama: Qwen3.5 9B]
    G --> H[Validate source IDs, employer, numbers and units, tools and names]
    H --> I[Replace original bullets within Experience]
    H -->|Rejected or unavailable| J[Retain original factual bullets and show note]
    I --> K[Deterministic PDF preview and SHA]
    J --> K
    K --> L[Download reviewed edits with matching SHA; no second inference]
```

The source identifier includes the selected resume ID, full source text and line position. Cache identity also includes the vacancy, model and research-library version. The three profiles and their caches cannot exchange source identifiers. No Selected Projects, Delivery approach or invented implementation-plan section is rendered. Explicitly attributed source projects can become bullets under their original employer. Dates, companies, roles and links remain source based.

The model produces at most two concise rewrites (550 output-token budget per call, one shared 115-second deadline). A rejected achievement can be repaired once using only its own source fact and the validation reason; accepted wording is retained. A timeout or exhausted budget does not start another inference. Partial results preserve the other original bullets and get a short cache lifetime. Validation logs contain reason labels, never source or generated text. Quality remains the priority; there is no forced weaker model. Cache reuse avoids another inference on the same inputs. A deterministic download reuses the reviewed wording. A rejected rewrite leaves a usable factual CV with an explicit note. Rules catch important failure classes but are not a general mathematical proof of semantic truth; review remains useful.

## Model and training feasibility

The deployed CV generator is **local to the VPS**, Qwen3.5 9B Q4_K_M served by private Ollama. The general reply assistant has a separate configured model. Verified VPS resources: 8 CPU cores, 16 GB RAM, no NVIDIA GPU; inference uses CPU. Research guidance and examples change the request context, **not model weights**.

[Unsloth's Qwen3.5 guide](https://unsloth.ai/docs/models/qwen3.5/fine-tune) reports about 22 GB GPU memory for 9B bf16 LoRA, requires Transformers v5 and advises against 4-bit QLoRA for this family. A 24 GB GPU is the starting hardware recommendation for that recipe, not a guarantee for every context length or batch. The current VPS cannot safely run that recommended training job alongside production. [Ollama imports](https://docs.ollama.com/import) trained artifacts; it does not fine-tune the served GGUF in place.

No weights were trained in this release. No external GPU was rented and no private resumes were sent to a training service. Replacing the model with an untested adapter or training on three resumes alone would not establish improvement.

## Concrete path to weight training

1. Collect human-reviewed source/rewrite pairs per direction. Each JSONL record contains `approved: true`, `reviewer`, `profile`, `vacancy`, `edits`. The profile must identify the selected resume; edits contain the same source IDs and employer headers used by the preview. Do not automatically label model outputs as approved.
2. Run `python scripts/prepare_cv_learning.py --approved-jsonl <private-file>`. It validates provenance and factual guards before writing anything, excludes contact fields from model messages, deduplicates resume/vacancy pairs and holds out whole vacancies across all variants. Output stays in ignored `data/cv-learning`, with separate train/eval files for each direction and a manifest. It never uploads or trains anything. The initial 50 train / 10 held-out examples per direction is an engineering gate for an experiment, not a scientifically established sample-size requirement. Source diversity and manual review still matter; many paraphrases of the same few facts are insufficient evidence.
3. Run `python scripts/prepare_cv_learning.py --preflight` on the intended training machine. Current VPS reports no GPU and `weights_trained: false`.
4. On an isolated authorised GPU host, follow the current [official bf16 LoRA recipe](https://unsloth.ai/docs/models/qwen3.5/fine-tune): Hugging Face Qwen3.5 9B weights, Transformers v5, unquantized bf16 base, LoRA r16/alpha16, gradient checkpointing, context 2048 initially, microbatch 1. Pin and record the actual package versions and model revision in that environment. Use [TRL SFTTrainer](https://huggingface.co/docs/trl/sft_trainer) with the model's chat template, train only locally, disable reporting and hub pushes. These are starting settings requiring GPU validation, not a tested training run in this release.
5. Compare baseline and adapter on the **same unseen vacancies**, separately for all three directions. Human-score relevance, clarity, product specificity and faithfulness. Require zero critical new claims, unchanged metrics/employers/dates/links, no cross-variant leakage, no new section, no worse factuality, measured latency and genuine stylistic improvement. Synthetic adversarial tests supplement this review; they do not replace it or measure hiring success.
6. Export the accepted adapter/merged model using the official export recipe, quantize for CPU inference, import under a **new** Ollama model name, rerun evaluation against that exact GGUF, then change only the CV model configuration. Preserve the current model for rollback. Never promote solely on training loss.

The production image includes both preparation and evaluation scripts. On the VPS use `docker exec jobpilot-vps-app-1 python scripts/prepare_cv_learning.py --preflight` or `docker exec jobpilot-vps-app-1 python scripts/evaluate_cv_experience.py`. Approved dataset output under `/app/data/cv-learning` remains in the existing private persistent data volume.

## Verification

Automated checks cover per-variant identifiers, exact employer replacement, source wrapping, altered numbers/units, new tools and names, unsupported leadership, hedging, target-employer fabrication, stale/corrupt caches, legacy proposal rejection, PDF byte identity, access control and web/mobile/Telegram UI download behavior. `scripts/evaluate_cv_experience.py` evaluates the actual three private sources on the VPS and prints aggregates only; it does not change candidate facts, apply for jobs or send messages.

Measured isolated VPS trial against one stored vacancy per direction (same 9B model; CPU; sequential calls):

| Direction | Generation + PDF | Accepted rewrites / employers | PDF pages | Separate case section |
|---|---:|---:|---:|---|
| Frontend | 42.01 s | 2 / 2 | 1 | Absent |
| Full Stack | 42.55 s | 2 / 2 | 1 | Absent |
| Applied AI | 44.43 s | 2 / 2 | 1 | Absent |

All three passed the factual guards without fallback. This is a three-case integration check, not a latency percentile, a hiring-success estimate or proof that every possible model response is correct. In the initial trial Applied AI had one source project without an explicit employer and it was flagged. The owner subsequently confirmed the employer of that project. The confirmation stays in private, source-bound Applied AI metadata, allowing its actual description to appear as an ordinary achievement under the confirmed employer, without a separate project title or heading.
