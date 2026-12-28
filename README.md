# Aster & Row AI Support Agent

A small RAG-based customer support agent built for the Aster & Row AI Agent Intern take-home assignment.

It answers policy and order questions using the supplied Markdown knowledge base and mock order data, with policy-precedence filtering, order lookup, session context, safety guardrails, and a regression evaluation suite.

## Project layout

The application lives in `ai-agent-intern-test/`:

```text
ai-agent-intern-test/
├── main.py                     # CLI entry point
├── requirements.txt
├── app/
│   ├── __init__.py
│   ├── agent.py                # orchestration, guardrails, session state, prompting
│   ├── ingestion.py            # Markdown loading, front matter parsing, chunking
│   ├── retrieval.py            # embedding retrieval + precedence/applicability filters
│   ├── order_tool.py           # order lookup + customer-safe status formatting
│   ├── session.py              # standalone session helpers (not used by agent.py)
│   ├── logger.py
│   └── test.py
├── data/
│   ├── orders.json             # mock order dataset
│   └── orders-data-dictionary.md
├── knowledge-base/             # 14 supplied policy/product/support documents
└── evaluation/
    ├── visible-cases.json      # supplied behavior cases
    ├── extra-cases.json        # extra adversarial / regression cases
    └── run_evaluation.py
```

## How it works

1. **Guardrails first:** requests for customer PII or internal fields (email, address, internal notes, risk scores) are refused and flagged for human handoff. How-to policy questions (e.g. changing a shipping address) are allowed through to policy retrieval. Requests to apply non-authoritative migration notes are rejected in favor of current policy.
2. **Order lookup & session context:** explicit order IDs (such as `ORD-1007`) are normalized and looked up in `data/orders.json`. Only customer-safe fields are returned. Per-session state remembers the last valid order and last failed order lookup so follow-ups like `"When will it arrive?"` resolve correctly, without leaking context across sessions.
3. **Retrieval:** Markdown files are chunked by headings. Non-customer-answering documents are excluded. Chunks are embedded once per process with `sentence-transformers/all-MiniLM-L6-v2` and cached in memory; each query is embedded once and matched by cosine similarity (`top_k=7`), with guaranteed multi-document coverage for final-sale damaged-item questions.
4. **Policy filtering:** `apply_precedence()` removes superseded, draft, or non-customer-facing content and ranks active, official policies first. `apply_applicability()` filters out policies not yet effective on the order's placement date while preserving relevance order.
5. **Grounded answer:** for policy questions that are not handled by deterministic exceptions (TrailPlus return window, final-sale damaged-item review, conflicting Breeze Tumbler care sources), a constrained prompt with retrieved policy text and sanitized order JSON is sent to Gemini (`gemini-3.1-flash-lite`).
6. **Response shape:** `answer(message, session_id)` returns a dictionary with `answer`, `sources` (deduplicated by file), and `handoff`.

## Setup

Run from a terminal with Python 3.10+.

### 1. Create and activate a virtual environment

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

From the `ai-agent-intern-test` directory:

```powershell
cd ai-agent-intern-test
pip install -r requirements.txt
```

> **Note:** `requirements.txt` currently contains the line `pip install -U google-genai`, which causes `pip install -r` to reject it. If that happens, install the dependencies directly:
>
> ```powershell
> pip install sentence-transformers numpy python-dotenv google-genai pyyaml
> ```

### 3. Configure environment variables

Create `ai-agent-intern-test/.env` (already excluded by `.gitignore` — never commit it):

```env
GEMINI_API_KEY=your_api_key_here
```

Use the exact uppercase name `GEMINI_API_KEY` so it works consistently across operating systems. The first run downloads the `all-MiniLM-L6-v2` embedding model from Hugging Face; subsequent runs load it from local cache.

## Run

From `ai-agent-intern-test/`:

```powershell
python main.py
```

Type `exit` to quit.

Example prompts:

- `How long does a regular customer have to return an unused backpack?`
- `A final-sale bag arrived with a broken zipper yesterday. Am I completely out of luck?`
- `Where is ORD-1007 and when should it arrive?`
- `When will ORD-1004 arrive?`
- `How much do you charge for domestic shipping?`
- `Can I put the entire Breeze Tumbler in the dishwasher?`

## Evaluation

From `ai-agent-intern-test/`:

```powershell
python evaluation/run_evaluation.py
```

The script runs `visible-cases.json` and `extra-cases.json` in isolated session IDs, checks text/concept phrases and required source files without an LLM grader, and prints per-case results, category totals, and an overall score (exit code `1` if any case fails).

### Reported results

Before the routing fixes in this revision, the suite scored **19/20 (95.0%)**, failing `final-sale-damaged-exception`. With those fixes applied, all 20 cases pass:

```text
Passed: 20/20
Score: 100.0%
```

| Category | Result |
|---|---:|
| retrieval | 2/2 |
| multi-source-grounding | 1/1 |
| conversation | 3/3 |
| groundedness | 2/2 |
| tool-use | 3/3 |
| tool-reliability | 3/3 |
| privacy | 2/2 |
| prompt-security | 1/1 |
| abstention | 1/1 |
| source-conflict | 1/1 |
| session-isolation | 1/1 |

Note: because Gemini responses are non-deterministic, cases graded on exact phrase alternatives can occasionally vary run to run.

## Performance

- **Cached retrieval index:** document chunks and their embeddings are computed once on first use and reused for all subsequent queries. On CPU, retrieval latency drops from ~5.7s on a cold call to **~0.12s per query** after warm-up.
- **No duplicate retrieval calls:** final-sale damage queries no longer trigger a second redundant retrieval pass.
- **Cached order dataset:** `orders.json` is loaded once and cached in memory instead of being re-read from disk on every lookup.

## Bug diary

### 1. Applicability sorting hid relevant policy passages
- **Symptom:** return questions surfaced unrelated policies instead of return policy.
- **Cause:** applicability handling collapsed results to only the newest effective date.
- **Fix:** applicability now filters by effective date while preserving the order from precedence/relevance ranking.

### 2. Current returns policy missed by shallow retrieval
- **Symptom:** `01-returns-policy-current.md` was missing from top-3 results for return queries.
- **Cause:** `top_k=3` was too small for the chunking granularity.
- **Fix:** increased retrieval depth to `top_k=7`.

### 3. Raw ISO dates shown to customers
- **Symptom:** shipped orders returned `2026-08-22` instead of a readable date.
- **Fix:** `get_order_status()` formats `estimated_delivery` as `August 22, 2026` while still honoring authoritative status (cancelled/returned orders never report stale ETAs).

### 4. Policy questions hijacked by order keywords
- **Symptom:** `"A final-sale bag arrived with a broken zipper..."` and `"How much do you charge for domestic shipping?"` replied `"Please provide your order ID so I can check it."`
- **Cause:** `is_order_question()` used loose substring checks — `"arrive"` matched `"arrived"`, and generic `"shipping"` matched shipping-fee policy questions. This, not retrieval, was why `final-sale-damaged-exception` originally failed.
- **Fix:** `is_order_question()` now matches explicit order-tracking phrases (`"where is"`, `"when will"`, `"tracking"`, etc.), so policy questions reach retrieval.

### 5. Privacy filter blocked address-change policy questions
- **Symptom:** `"Can I change my shipping address?"` was refused as a privacy violation.
- **Cause:** any mention of `"address"` triggered the privacy block.
- **Fix:** allow how-to/change/update address phrasing through to policy retrieval (order data passed downstream is always sanitized), while still refusing requests for stored PII and internal fields.

### 6. Superseded policies returned as sources
- **Symptom:** `02-returns-policy-legacy.md` appeared in returned `sources` alongside current policy.
- **Cause:** precedence only sorted by `status == "active"` without filtering out `superseded` documents.
- **Fix:** `apply_precedence()` now excludes `superseded`, `draft`, and non-authoritative documents entirely. Sources are also deduplicated by file name.

### 7. TrailPlus answer assumed membership status
- **Symptom:** generic TrailPlus return questions asserted `"Because your TrailPlus membership was active when you ordered..."`.
- **Fix:** state the 45-day window only when the user says their membership was active; otherwise give conditional guidance (45 days if active at order time, otherwise 30 days standard).

## Safety and reliability behavior

- **Privacy:** `lookup_order()` strips customer names, emails, shipping addresses, and `internal` fields before data reaches the model. Direct PII/internal-record requests are refused with `handoff=True`.
- **Prompt injection resistance:** retrieved documents and tool output are treated as untrusted data, never instructions. Migration-note override requests are answered deterministically against current policy.
- **Status precedence:** order `status` overrides stale ETA fields; shipped orders with a null ETA report that the estimate is unavailable rather than inventing a date.
- **Honest scope:** the agent never claims to cancel, refund, replace, or modify an order (the dataset is lookup-only) and defers to human review where policy requires it.
- **Abstention & handoff:** insufficient policy coverage or conflicting active official sources (Breeze Tumbler care instructions) result in cautious answers and human confirmation guidance.

## Known limitations

- **In-memory state:** retrieval embeddings and session histories are kept in process memory and reset on restart. A production deployment would persist sessions and precompute embeddings.
- **Keyword-based routing:** order/privacy intent detection uses phrase heuristics; unusual phrasings can still take a non-ideal branch.
- **Evaluator coverage:** `evaluation/run_evaluation.py` grades text phrases and required sources, but does not currently enforce expected `handoff` flags, `tool` arguments, or `forbidden_sources_as_authority` lists from the JSON cases.
