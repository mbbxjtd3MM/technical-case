from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Literal, Optional, TypedDict

from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from revenue_leakage_agent_schema_fixed import RevenueLeakageAgent


Intent = Literal[
    "help",
    "approve",
    "rollback",
    "investigate",
    "credit_memo_definition",
    "make_good_definition",
    "plan_amendment_definition",
    "key_concepts",
    "currency",
    "explain",
    "proposal",
    "other_periods",
    "fallback",
]


class GraphState(TypedDict, total=False):
    user_message: str
    route: Intent
    response: str


class LangGraphRevenueLeakageAgent:
    """LLM-routed wrapper around the existing deterministic agent."""

    def __init__(self, base_agent: RevenueLeakageAgent, model: Optional[str] = None) -> None:
        self.base_agent = base_agent
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.llm = ChatOpenAI(model=self.model, temperature=0)
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(GraphState)
        graph.add_node("classify", self._classify)
        graph.add_node("help", self._help)
        graph.add_node("approve", self._approve)
        graph.add_node("rollback", self._rollback)
        graph.add_node("investigate", self._investigate)
        graph.add_node("credit_memo_definition", self._credit_memo_definition)
        graph.add_node("make_good_definition", self._make_good_definition)
        graph.add_node("plan_amendment_definition", self._plan_amendment_definition)
        graph.add_node("key_concepts", self._key_concepts)
        graph.add_node("currency", self._currency)
        graph.add_node("explain", self._explain)
        graph.add_node("proposal", self._proposal)
        graph.add_node("other_periods", self._other_periods)
        graph.add_node("fallback", self._fallback)

        graph.add_edge(START, "classify")
        graph.add_conditional_edges("classify", self._route, {name: name for name in self._routes()})

        for name in self._routes():
            graph.add_edge(name, END)

        return graph.compile()

    def _routes(self):
        return [
            "help",
            "approve",
            "rollback",
            "investigate",
            "credit_memo_definition",
            "make_good_definition",
            "plan_amendment_definition",
            "key_concepts",
            "currency",
            "explain",
            "proposal",
            "other_periods",
            "fallback",
        ]

    def respond(self, user_message: str) -> str:
        self.base_agent.state.conversation_log.append({"role": "user", "content": user_message})
        result = self.graph.invoke({"user_message": user_message})
        answer = result["response"]
        self.base_agent.state.last_answer = answer
        self.base_agent.state.conversation_log.append({"role": "assistant", "content": answer})
        return answer

    def _classify(self, state: GraphState) -> GraphState:
        user_message = state["user_message"]
        lowered = user_message.strip().lower()

        # Fast path for explicit deterministic signals and approval state.
        if self.base_agent._is_help(lowered):
            return {"route": "help"}
        if self.base_agent._is_approval(lowered):
            return {"route": "approve"}
        if "rollback" in lowered:
            return {"route": "rollback"}

        prompt = (
            "Classify the user's intent for a revenue leakage assistant.\n"
            "Return JSON only with one key: route.\n"
            "Allowed routes: help, approve, rollback, investigate, credit_memo_definition, "
            "make_good_definition, plan_amendment_definition, key_concepts, currency, explain, "
            "proposal, other_periods, fallback.\n"
            "Definitions:\n"
            "- investigate: check/review/investigate a specific plan or anomalies\n"
            "- explain: ask why/evidence/calculation/explain a finding\n"
            "- proposal: propose/fix/make-good/credit memo/plan amendment\n"
            "- other_periods: ask about other months/periods/rest of months\n"
            "- currency: ask which currency or expected amount currency\n"
            "- help: help, ?, what can you do\n"
            "- approve: confirmation to apply a pending action\n"
            "- rollback: rollback an action id\n"
            "- credit_memo_definition: ask what a credit memo is\n"
            "- make_good_definition: ask what a make-good invoice is\n"
            "- plan_amendment_definition: ask what a plan amendment is\n"
            "- key_concepts: ask for key concepts or revenue leakage logic\n"
            "- fallback: anything else\n"
            f"User message: {user_message}"
        )

        route = "fallback"
        try:
            raw = self.llm.invoke(prompt).content
            if isinstance(raw, list):
                raw = "".join(getattr(part, "get", lambda _: "")("text") for part in raw)
            parsed = json.loads(self._extract_json(str(raw)))
            candidate = parsed.get("route", "fallback")
            if candidate in self._routes():
                route = candidate
        except Exception:
            route = self._heuristic_route(lowered)

        return {"route": route}

    def _route(self, state: GraphState) -> str:
        return state["route"]

    def _heuristic_route(self, lowered: str) -> Intent:
        if any(x in lowered for x in ["check", "investigate", "review", "leakage", "anomal", "inspect"]):
            return "investigate"
        if any(x in lowered for x in ["what is a credit memo", "define credit memo", "credit memo meaning"]):
            return "credit_memo_definition"
        if any(x in lowered for x in ["what is a make-good", "what is a make good", "define make-good", "define make good"]):
            return "make_good_definition"
        if any(x in lowered for x in ["what is a plan amendment", "define plan amendment"]):
            return "plan_amendment_definition"
        if any(x in lowered for x in ["key concepts", "revenue leakage logic"]):
            return "key_concepts"
        if any(x in lowered for x in ["currency", "what currency", "which currency"]):
            return "currency"
        if any(x in lowered for x in ["why", "evidence", "calculation", "explain"]):
            return "explain"
        if any(x in lowered for x in ["make-good", "make good", "credit memo", "plan amendment", "propose", "fix"]):
            return "proposal"
        if any(x in lowered for x in ["other months", "other periods", "rest of the months", "rest of the periods"]):
            return "other_periods"
        return "fallback"

    def _extract_json(self, text: str) -> str:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        return match.group(0) if match else '{"route":"fallback"}'

    def _help(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._help_text()}

    def _approve(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._approve_pending_action()}

    def _rollback(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_rollback(state["user_message"])}

    def _investigate(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_investigation(state["user_message"])}

    def _credit_memo_definition(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_key_concept("credit_memo")}

    def _make_good_definition(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_key_concept("make_good_invoice")}

    def _plan_amendment_definition(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_key_concept("plan_amendment")}

    def _key_concepts(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_key_concepts_summary()}

    def _currency(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_currency_question()}

    def _explain(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_explain(state["user_message"])}

    def _proposal(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_proposal(state["user_message"])}

    def _other_periods(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._handle_other_periods()}

    def _fallback(self, state: GraphState) -> GraphState:
        return {"response": self.base_agent._fallback_answer(state["user_message"])}
