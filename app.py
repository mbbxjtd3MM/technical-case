from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st

from revenue_leakage_agent_schema_fixed import build_agent


st.set_page_config(page_title="Revenue Leakage Agent", layout="wide")


def build_or_reload_agent() -> None:
    data_dir = st.session_state.get("data_dir", "./data")
    sandbox_dir = st.session_state.get("sandbox_dir", "./sandbox")
    agent_mode = st.session_state.get("agent_mode", os.getenv("AGENT_MODE", "classic"))
    st.session_state.agent = build_agent(data_dir, sandbox_dir, mode=agent_mode)


def ensure_state() -> None:
    st.session_state.setdefault("data_dir", "./data")
    st.session_state.setdefault("sandbox_dir", "./sandbox")
    st.session_state.setdefault("agent_mode", os.getenv("AGENT_MODE", "classic"))
    st.session_state.setdefault("messages", [])
    if "agent" not in st.session_state:
        build_or_reload_agent()


def reset_conversation() -> None:
    build_or_reload_agent()
    st.session_state.messages = []


def read_json_if_exists(path: Path):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            return {"error": str(exc)}
    return []


ensure_state()

st.title("Revenue Leakage Agent")

with st.sidebar:
    st.text_input("Data directory", key="data_dir")
    st.text_input("Sandbox directory", key="sandbox_dir")
    st.selectbox("Agent mode", ["classic", "langgraph"], key="agent_mode")
    if st.session_state.agent_mode == "langgraph":
        st.caption("Requires OPENAI_API_KEY. Optional: OPENAI_MODEL, AGENT_MODE=langgraph")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Reset conversation"):
            reset_conversation()
            st.rerun()
    with col2:
        if st.button("Reload agent"):
            build_or_reload_agent()
            st.rerun()

    st.markdown("### Suggested prompts")
    suggestions = [
        "Investigate plan C-1001",
        "Investigate plan C-1007-A1",
        "Investigate plan C-1010",
        "Why?",
        "Propose a make-good invoice",
        "Propose a plan amendment",
        "What is a credit memo?",
    ]
    for prompt in suggestions:
        if st.button(prompt, key=f"btn_{prompt}"):
            st.session_state.messages.append({"role": "user", "content": prompt})
            reply = st.session_state.agent.respond(prompt)
            st.session_state.messages.append({"role": "assistant", "content": reply})
            st.rerun()

    sandbox_dir = Path(st.session_state.get("sandbox_dir", "./sandbox"))
    with st.expander("Sandbox files", expanded=False):
        for name in [
            "audit_log.json",
            "applied_actions.json",
            "make_good_invoices.json",
            "issued_credit_memos.json",
            "plan_amendments.json",
        ]:
            st.markdown(f"**{name}**")
            st.json(read_json_if_exists(sandbox_dir / name))

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

user_input = st.chat_input("Ask the agent to investigate a plan or explain a finding")
if user_input:
    st.session_state.messages.append({"role": "user", "content": user_input})
    reply = st.session_state.agent.respond(user_input)
    st.session_state.messages.append({"role": "assistant", "content": reply})
    st.rerun()
