# UI quick start

## Run the backend in CLI mode

```bash
python revenue_leakage_agent_schema_fixed.py --data-dir ./data --sandbox-dir ./sandbox
```

## Run the Streamlit demo UI

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Suggested demo flow

1. Investigate plan C-1001
2. Why?
3. Propose a make-good invoice
4. Yes
5. Investigate plan C-1010
6. Propose a make-good invoice
7. Yes
8. Rollback ACT-... from the latest applied action
