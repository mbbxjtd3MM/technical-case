# Minimal UI spec for Codex

Build a small chat-first UI for the revenue leakage agent.

## Goal
Create a minimal Streamlit app that wraps the backend agent in `revenue_leakage_agent_schema_fixed.py` and demonstrates the challenge flow:
1. investigate a plan
2. explain findings
3. propose a corrective action
4. ask for approval
5. apply to sandbox
6. rollback by action id

## Constraints
- Keep it small and demo-friendly.
- Do not redesign the backend logic unless needed for import/runtime stability.
- The app must work even without any LLM API key. The backend agent already supports deterministic investigation.
- Optional: support an OpenAI-compatible endpoint later, but do not make the app depend on it.

## Expected files
- `app.py`
- `requirements.txt`
- optional `README_UI.md`

## App behavior
### Main layout
- Title: `Revenue Leakage Agent`
- Left sidebar:
  - text input for data directory (default `./data`)
  - text input for sandbox directory (default `./sandbox`)
  - button: `Reset conversation`
  - button: `Reload agent`
  - expandable section showing latest sandbox files:
    - `audit_log.json`
    - `applied_actions.json`
    - `make_good_invoices.json`
    - `issued_credit_memos.json`
    - `plan_amendments.json`

### Main panel
- chat history using `st.chat_message`
- chat input using `st.chat_input`
- user message is sent to `agent.respond(message)`
- append both user and assistant messages to session state
- show assistant response as plain markdown

## Session state
Maintain:
- `agent`
- `messages`
- `data_dir`
- `sandbox_dir`

## Import path
Import:
```python
from revenue_leakage_agent_schema_fixed import build_agent
```

Initialize with:
```python
agent = build_agent(data_dir, sandbox_dir)
```

## Demo conversation to support
1. `Investigate plan C-1001`
2. `Why?`
3. `Propose a make-good invoice`
4. `Yes`
5. `Investigate plan C-1010`
6. `Propose a make-good invoice`
7. `Yes`
8. `Rollback ACT-...`

## Nice-to-have
- A small “Suggested prompts” section with buttons:
  - Investigate plan C-1001
  - Investigate plan C-1007-A1
  - Investigate plan C-1010
  - Why?
  - Propose a make-good invoice
  - Propose a plan amendment

## Acceptance criteria
- Running `streamlit run app.py` opens the UI
- The chat can drive the backend through the full investigation/proposal/apply flow
- Sandbox files visibly update after approval
- No external API is required for the core demo
