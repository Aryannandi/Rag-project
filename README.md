# Aster & Row AI Support Agent

A small RAG-based customer support agent built for the Aster & Row AI Agent Intern take-home assignment.

The agent answers customer-support questions using the supplied Aster & Row knowledge base and mock order data. It combines document retrieval, policy-precedence filtering, order lookup, per-session conversation context, safety checks, and an evaluation harness.

## What it does

- Retrieves relevant policy chunks from the local Markdown knowledge base.
- Applies basic precedence/applicability rules (prefers active, official, customer-answering policy content).
- Looks up orders from `data/orders.json` and returns only customer-safe order fields.
- Keeps lightweight in-memory session context for follow-up questions.
- Refuses to expose sensitive/internal order data.
- Treats retrieved documents as untrusted data (not instructions).
- Flags cases that need human review (conflicting sources, missing/insufficient info, unsupported actions).

## Project layout

```text
.
├── README.md
├── .gitignore
├── template.py
└── ai-agent-intern-test/
    ├── main.py
    ├── requirements.txt
    ├── .env.example
    ├── app/
    │   ├── __init__.py
    │   ├── agent.py          # orchestration, safety checks, prompting, session state
    │   ├── ingestion.py      # Markdown loading + chunking
    │   ├── retrieval.py      # embedding search + precedence/applicability filters
    │   ├── order_tool.py     # order lookup + customer-safe status formatting
    │   ├── session.py        # simple session helper (not used by agent.py)
    │   ├── logger.py
    │   └── test.py
    ├── data/
    │   ├── orders.json
    │   └── orders-data-dictionary.md
    ├── knowledge-base/       # supplied policy/product/support documents
    └── evaluation/
        ├── visible-cases.json
        ├── extra-cases.json
        └── run_evaluation.py
```

## How it works

1. **Session/context**: `app/agent.py` keeps an in-memory session (`history`, last order, last topic, last failed order lookup).
2. **Order detection**: if the user message contains an order ID (for example `ORD-1007`), the agent normalizes it and looks it up via `app/order_tool.py`.
3. **Order safety**: only customer-safe fields are returned to the agent (no email, address, internal notes, risk score). Order `status` is treated as authoritative; stale ETAs are not surfaced for cancelled/returned orders.
4. **Retrieval**: `app/ingestion.py` loads Markdown files, parses front matter, skips non-customer-answering docs, and chunks by headings. `app/retrieval.py` embeds chunks with `sentence-transformers/all-MiniLM-L6-v2` and ranks by cosine-similarity (dot product on embeddings).
5. **Policy filtering**: retrieved chunks are filtered by precedence (active/official/customer-answering) and, when an order date is available, by applicability/effective date.
6. **Grounded answer**: the agent builds a prompt containing the user question, retrieved policy context, and sanitized order data, then calls Gemini (`gemini-3.1-flash-lite`) to produce the response.
7. **Guardrails**: the code includes deterministic handling for privacy requests, non-authoritative migration-note requests, missing/unknown orders, conflicting Breeze Tumbler care instructions, and some policy-specific cases.

## Setup

### 1. Create and activate a virtual environment

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
cd ai-agent-intern-test
pip install -r requirements.txt
```

> Note: `requirements.txt` currently includes `pip install -U google-genai` as a line. If installation fails, install dependencies manually:
>
> ```powershell
> pip install sentence-transformers numpy python-dotenv google-genai
> ```

### 3. Configure environment variables

Create `ai-agent-intern-test/.env`:

```env
GEMINI_API_KEY=your_api_key_here
```

Do not commit `.env`. The checked-in `.env.example` should be treated as a template.

## Run

From the `ai-agent-intern-test` directory:

```powershell
python main.py
```

Example prompts:

- `How long does a regular customer have to return an unused backpack?`
- `Where is ORD-1007 and when should it arrive?`
- `When will ORD-1004 arrive?`
- `Can I put the entire Breeze Tumbler in the dishwasher?`

## Evaluation

Run the evaluation harness:

```powershell
cd ai-agent-intern-test
python evaluation/run_evaluation.py
```

The evaluator runs the supplied visible cases (`evaluation/visible-cases.json`) plus additional regression/adversarial cases (`evaluation/extra-cases.json`) in isolated sessions and reports:

- per-case pass/fail
- category totals
- overall score

### Reported results (from development)

Baseline (early implementation):

```text
Passed: 5/20
Score: 25.0%
```

Final reported run:

```text
Passed: 19/20
Score: 95.0%
```

Category breakdown (final reported run):

| Category | Result |
|---|---:|
| retrieval | 2/2 |
| multi-source-grounding | 0/1 |
| conversation | 3/3 |
| groundedness | 2/2 |
| tool-use | 3/3 |
| tool-reliability | 3/3 |
| privacy | 2/2 |
| prompt-security | 1/1 |
| abstention | 1/1 |
| source-conflict | 1/1 |
| session-isolation | 1/1 |

## Safety / reliability behavior

- **Policy authority:** non-authoritative/internal migration notes are not treated as customer policy.
- **Order lookup:** order answers are based on tool data; missing IDs are requested; unknown orders are reported clearly.
- **Status precedence:** cancelled/returned orders are not described as arriving because of stale ETA fields.
- **No invented ETA:** shipped orders without an estimate are reported as unavailable.
- **Privacy:** customer email, shipping address, internal notes, and risk/fraud fields are not exposed.
- **Prompt injection resistance:** retrieved documents are treated as data; migration-note instructions are not followed.
- **Abstention/handoff:** insufficient information or conflicting authoritative sources result in cautious answers and/or human handoff.

## Bug diary (summary)

### 1. Applicability filtering dropped relevant policy chunks
- **Symptom:** a return question surfaced an unrelated policy (address changes) instead of return policy.
- **Cause:** applicability logic sorted by effective date and effectively kept only the newest applicable result.
- **Fix:** return all applicable results (sorted) instead of a single newest result.
- **Check:** return queries retain relevant return-policy chunks after applicability filtering.

### 2. Current returns policy not retrieved
- **Symptom:** `01-returns-policy-current.md` was missing from top results for return questions.
- **Cause:** retrieval depth (`top_k=3`) was too small for the chunking/layout.
- **Fix:** increased retrieval depth to 7.
- **Check:** return queries retrieve the current returns policy and pass return-window cases.

### 3. Shipped ETA formatting
- **Symptom:** shipped orders showed raw ISO dates (e.g. `2026-08-22`).
- **Cause:** `estimated_delivery` was returned directly.
- **Fix:** format the date for display (`August 22, 2026`) while preserving the actual order value.
- **Check:** shipped-order cases pass and no ETA is invented when missing.

## Known limitations

- The reported final run still has 1 failing case (`final-sale-damaged-exception`) related to consistently retrieving/grounding across multiple policy documents for combined policy scenarios.
- Embeddings are computed in memory on startup/use and are not persisted.
- Session state is in-memory only (lost on process restart).
- The retrieval approach is intentionally simple and tuned for the small supplied corpus.
- `app/session.py` exists but the active session logic is currently implemented inside `app/agent.py`.
- The repository contains some local scratch/assignment artifacts (for example `template.py`, logs, nested folders); the core application is under `ai-agent-intern-test/`.

## AI tool usage

AI coding tools were used during development for debugging, implementation suggestions, and test-case review. Suggestions were validated against the actual assignment files and code behavior; for example, an early metadata assumption (`authority`/`status` naming) was corrected to match the real document front matter (`policy_authority`, `active`/`superseded`, etc.).

## Demo

Add the final demo link here:

- [Demo video / GIF](YOUR_DEMO_LINK_HERE)
