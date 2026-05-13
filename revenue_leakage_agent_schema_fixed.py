
from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4


# ------------------------------------------------------------
# Utilities
# ------------------------------------------------------------


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y/%m"):
        try:
            parsed = datetime.strptime(value, fmt)
            if fmt in ("%Y-%m", "%Y/%m"):
                return date(parsed.year, parsed.month, 1)
            return parsed.date()
        except ValueError:
            continue
    return None


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _quarter_start(d: date) -> date:
    month = ((d.month - 1) // 3) * 3 + 1
    return date(d.year, month, 1)


def _year_start(d: date) -> date:
    return date(d.year, 1, 1)


def _add_months(d: date, months: int) -> date:
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    return date(year, month, 1)


def _currency_symbol(ccy: Optional[str]) -> str:
    return {"USD": "$", "EUR": "€", "GBP": "£"}.get((ccy or "").upper(), "")


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------
# Domain models
# ------------------------------------------------------------


@dataclass
class Evidence:
    source: str
    record_id: str
    detail: str


@dataclass
class Finding:
    finding_id: str
    plan_id: str
    finding_type: str
    severity: str
    expected_amount: float
    actual_amount: float
    delta_amount: float
    currency: str
    period: str
    rationale: str
    evidence: List[Evidence] = field(default_factory=list)


@dataclass
class ActionDraft:
    draft_id: str
    action_type: str
    target_id: str
    amount: Optional[float]
    currency: Optional[str]
    reason: str
    payload: Dict[str, Any] = field(default_factory=dict)
    status: str = "proposed"


@dataclass
class AgentState:
    active_plan_id: Optional[str] = None
    active_customer_name: Optional[str] = None
    findings: List[Finding] = field(default_factory=list)
    pending_action: Optional[ActionDraft] = None
    awaiting_approval: bool = False
    last_answer: Optional[str] = None
    conversation_log: List[Dict[str, str]] = field(default_factory=list)


# ------------------------------------------------------------
# Data access and tools
# ------------------------------------------------------------


class SandboxRepository:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.audit_log_path = self.root / "audit_log.json"
        self.applied_actions_path = self.root / "applied_actions.json"
        self.make_goods_path = self.root / "make_good_invoices.json"
        self.credit_memos_path = self.root / "issued_credit_memos.json"
        self.plan_amendments_path = self.root / "plan_amendments.json"
        self._ensure_files()

    def _ensure_files(self) -> None:
        for path in [
            self.audit_log_path,
            self.applied_actions_path,
            self.make_goods_path,
            self.credit_memos_path,
            self.plan_amendments_path,
        ]:
            if not path.exists():
                path.write_text("[]\n", encoding="utf-8")

    def _read(self, path: Path) -> List[Dict[str, Any]]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, path: Path, payload: List[Dict[str, Any]]) -> None:
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def apply(self, draft: ActionDraft) -> Dict[str, Any]:
        action_id = f"ACT-{uuid4().hex[:8].upper()}"
        now = datetime.utcnow().isoformat() + "Z"
        record = {
            "action_id": action_id,
            "timestamp": now,
            "draft": asdict(draft),
            "status": "applied",
        }

        applied_actions = self._read(self.applied_actions_path)
        applied_actions.append(record)
        self._write(self.applied_actions_path, applied_actions)

        if draft.action_type == "make_good_invoice":
            items = self._read(self.make_goods_path)
            items.append(
                {
                    "invoice_id": f"INV-MG-{len(items) + 1:03d}",
                    "plan_id": draft.target_id,
                    "amount": draft.amount,
                    "currency": draft.currency,
                    "reason": draft.reason,
                    "payload": draft.payload,
                    "status": "drafted_in_sandbox",
                }
            )
            self._write(self.make_goods_path, items)
        elif draft.action_type == "credit_memo":
            items = self._read(self.credit_memos_path)
            items.append(
                {
                    "credit_memo_id": f"CM-SBX-{len(items) + 1:03d}",
                    "invoice_id": draft.target_id,
                    "amount": draft.amount,
                    "currency": draft.currency,
                    "reason": draft.reason,
                    "payload": draft.payload,
                    "status": "drafted_in_sandbox",
                }
            )
            self._write(self.credit_memos_path, items)
        elif draft.action_type == "plan_amendment":
            items = self._read(self.plan_amendments_path)
            items.append(
                {
                    "amendment_id": f"PA-{len(items) + 1:03d}",
                    "plan_id": draft.target_id,
                    "change_set": draft.payload,
                    "reason": draft.reason,
                    "status": "drafted_in_sandbox",
                }
            )
            self._write(self.plan_amendments_path, items)

        audit_log = self._read(self.audit_log_path)
        audit_log.append(
            {
                "action_id": action_id,
                "timestamp": now,
                "event": "apply",
                "summary": f"Applied {draft.action_type} for {draft.target_id}",
            }
        )
        self._write(self.audit_log_path, audit_log)
        return record

    def rollback(self, action_id: str) -> Dict[str, Any]:
        applied_actions = self._read(self.applied_actions_path)
        match = None
        for item in reversed(applied_actions):
            if item["action_id"] == action_id:
                match = item
                break
        if not match:
            raise ValueError(f"Action {action_id} not found.")
        if match["status"] == "rolled_back":
            raise ValueError(f"Action {action_id} is already rolled back.")

        match["status"] = "rolled_back"
        self._write(self.applied_actions_path, applied_actions)

        audit_log = self._read(self.audit_log_path)
        audit_log.append(
            {
                "action_id": action_id,
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "event": "rollback",
                "summary": f"Rolled back action {action_id}",
            }
        )
        self._write(self.audit_log_path, audit_log)
        return match


class BillingRepository:
    def __init__(self, data_dir: Path, sandbox_dir: Path) -> None:
        self.data_dir = data_dir
        self.sandbox = SandboxRepository(sandbox_dir)

        self.billing_plans = self._load_json("billing_plans.json")
        self.invoices = self._load_json("invoices.json")
        self.credit_memos = self._load_json("credit_memos.json")
        self.exchange_rates = self._load_json("exchange_rates.json")

        self.plan_index = {str(plan.get("plan_id")): plan for plan in self.billing_plans if plan.get("plan_id")}
        self.invoice_index = {str(inv.get("invoice_id")): inv for inv in self.invoices if inv.get("invoice_id")}

        self.snapshot_end = self._compute_snapshot_end()
        self.plan_supersession = self._build_supersession_map()

    def _load_json(self, filename: str) -> List[Dict[str, Any]]:
        path = self.data_dir / filename
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _compute_snapshot_end(self) -> date:
        candidates: List[date] = []
        for inv in self.invoices:
            d = _parse_date(inv.get("issue_date"))
            if d:
                candidates.append(d)
        for plan in self.billing_plans:
            d = _parse_date(plan.get("start_date"))
            if d:
                candidates.append(d)
        return max(candidates) if candidates else date.today()

    def _build_supersession_map(self) -> Dict[str, date]:
        supersession: Dict[str, date] = {}
        for plan in self.billing_plans:
            amended = plan.get("amends")
            amended_start = _parse_date(plan.get("start_date"))
            if amended and amended_start:
                supersession[str(amended)] = amended_start - timedelta(days=1)
        return supersession

    def plan_end_date(self, plan: Dict[str, Any]) -> date:
        explicit = _parse_date(plan.get("end_date"))
        if explicit:
            return min(explicit, self.snapshot_end)
        plan_id = str(plan.get("plan_id") or "")
        if plan_id in self.plan_supersession:
            return min(self.plan_supersession[plan_id], self.snapshot_end)
        cadence = str(plan.get("cadence") or "").lower()
        start = _parse_date(plan.get("start_date")) or self.snapshot_end
        if cadence == "monthly":
            derived = _add_months(_month_start(start), 11)
        elif cadence == "quarterly":
            derived = _add_months(_month_start(start), 9)
        elif cadence == "annual":
            derived = _add_months(_month_start(start), 11)
        else:
            derived = self.snapshot_end
        return min(derived, self.snapshot_end)

    def expected_period_amount(self, plan: Dict[str, Any]) -> float:
        total = _safe_float(plan.get("total_value"))
        cadence = str(plan.get("cadence") or "").lower()
        if cadence == "monthly":
            return round(total / 12.0, 2)
        if cadence == "quarterly":
            return round(total / 4.0, 2)
        if cadence == "annual":
            return round(total, 2)
        return round(total, 2)

    def load_plan(self, plan_id: str) -> Optional[Dict[str, Any]]:
        return self.plan_index.get(plan_id)

    def query_invoices(
        self,
        plan_id: Optional[str] = None,
        customer_name: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        include_orphans_for_customer: bool = False,
    ) -> List[Dict[str, Any]]:
        start = _parse_date(start_date)
        end = _parse_date(end_date)
        out: List[Dict[str, Any]] = []
        for inv in self.invoices:
            inv_plan_id = str(inv.get("plan_id") or "")
            inv_customer = str(inv.get("customer_name") or "")
            issued = _parse_date(inv.get("issue_date"))

            if plan_id and inv_plan_id != plan_id:
                if not (include_orphans_for_customer and not inv_plan_id and customer_name and inv_customer == customer_name):
                    continue
            elif customer_name and inv_customer != customer_name:
                continue

            if start and issued and issued < start:
                continue
            if end and issued and issued > end:
                continue

            out.append(inv)
        return out

    def query_credit_memos(self, invoice_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if not invoice_id:
            return list(self.credit_memos)
        return [cm for cm in self.credit_memos if str(cm.get("invoice_id") or "") == invoice_id]

    def fx_convert(self, amount: float, from_ccy: str, to_ccy: str, on_date: Optional[str] = None) -> float:
        from_ccy = (from_ccy or "USD").upper()
        to_ccy = (to_ccy or "USD").upper()
        if from_ccy == to_ccy:
            return round(float(amount), 2)

        rate_date = None
        if on_date:
            parsed = _parse_date(on_date)
            rate_date = parsed.isoformat() if parsed else None

        for row in self.exchange_rates:
            row_date = str(row.get("date") or "")
            if rate_date and row_date != rate_date:
                continue
            if str(row.get("from_currency") or "").upper() == from_ccy and str(row.get("to_currency") or "").upper() == to_ccy:
                return round(float(amount) * float(row.get("rate", 1.0)), 2)

        # Fallback via USD if no direct rate is found.
        if from_ccy != "USD":
            usd_amount = self.fx_convert(amount, from_ccy, "USD", on_date)
        else:
            usd_amount = amount
        if to_ccy != "USD":
            return self.fx_convert(usd_amount, "USD", to_ccy, on_date)
        return round(float(amount), 2)

    def propose_make_good_invoice(
        self, plan_id: str, amount: float, currency: str, reason: str, payload: Dict[str, Any]
    ) -> ActionDraft:
        return ActionDraft(
            draft_id=f"DR-{uuid4().hex[:8].upper()}",
            action_type="make_good_invoice",
            target_id=plan_id,
            amount=round(amount, 2),
            currency=currency,
            reason=reason,
            payload=payload,
        )

    def propose_credit_memo(
        self, invoice_id: str, amount: float, currency: str, reason: str, payload: Dict[str, Any]
    ) -> ActionDraft:
        return ActionDraft(
            draft_id=f"DR-{uuid4().hex[:8].upper()}",
            action_type="credit_memo",
            target_id=invoice_id,
            amount=round(amount, 2),
            currency=currency,
            reason=reason,
            payload=payload,
        )

    def propose_plan_amendment(self, plan_id: str, change_set: Dict[str, Any], reason: str) -> ActionDraft:
        return ActionDraft(
            draft_id=f"DR-{uuid4().hex[:8].upper()}",
            action_type="plan_amendment",
            target_id=plan_id,
            amount=None,
            currency=None,
            reason=reason,
            payload=change_set,
        )

    def apply(self, action_draft: ActionDraft) -> Dict[str, Any]:
        return self.sandbox.apply(action_draft)

    def rollback(self, action_id: str) -> Dict[str, Any]:
        return self.sandbox.rollback(action_id)


# ------------------------------------------------------------
# Investigation engine
# ------------------------------------------------------------


class RevenueLeakageEngine:
    def __init__(self, repo: BillingRepository) -> None:
        self.repo = repo

    def investigate_plan(self, plan_id: str) -> Tuple[Optional[Dict[str, Any]], List[Finding]]:
        plan = self.repo.load_plan(plan_id)
        if not plan:
            return None, []

        plan_currency = str(plan.get("currency") or "USD").upper()
        cadence = str(plan.get("cadence") or "").lower()
        customer_name = str(plan.get("customer_name") or "")
        start = _parse_date(plan.get("start_date")) or self.repo.snapshot_end
        end = self.repo.plan_end_date(plan)
        expected_amount = self.repo.expected_period_amount(plan)

        plan_invoices = self.repo.query_invoices(
            plan_id=plan_id,
            customer_name=customer_name,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
        )
        findings: List[Finding] = []

        if cadence == "monthly":
            periods = self._expected_periods(start, end, 1)
            findings.extend(self._check_recurring(plan, periods, expected_amount, plan_currency, plan_invoices, 1))
        elif cadence == "quarterly":
            periods = self._expected_periods(start, end, 3)
            findings.extend(self._check_recurring(plan, periods, expected_amount, plan_currency, plan_invoices, 3))
        else:
            findings.extend(self._check_annual_or_contract(plan, expected_amount, plan_currency, plan_invoices))

        findings.extend(self._check_orphan_customer_invoices(plan, plan_currency))
        findings.extend(self._check_possible_plan_mismatch(plan, expected_amount, plan_currency, plan_invoices))
        return plan, findings

    def _expected_periods(self, start: date, end: date, cadence_months: int) -> List[date]:
        periods: List[date] = []
        cursor = _month_start(start)
        while cursor <= _month_start(end):
            periods.append(cursor)
            cursor = _add_months(cursor, cadence_months)
        return periods

    def _invoice_belongs_to_period(self, invoice_date: date, period_start: date, cadence_months: int) -> bool:
        period_end = _add_months(period_start, cadence_months)
        return period_start <= _month_start(invoice_date) < period_end

    def _net_invoice_amount(self, inv: Dict[str, Any], plan_currency: str) -> Tuple[float, List[Evidence]]:
        invoice_id = str(inv.get("invoice_id") or "UNKNOWN")
        inv_amount = _safe_float(inv.get("amount_invoiced"))
        inv_ccy = str(inv.get("currency") or plan_currency).upper()
        inv_date = str(inv.get("issue_date") or "")
        converted = self.repo.fx_convert(inv_amount, inv_ccy, plan_currency, inv_date)

        credit_evidence: List[Evidence] = []
        credits_total = 0.0
        for cm in self.repo.query_credit_memos(invoice_id=invoice_id):
            cm_amount = _safe_float(cm.get("amount"))
            cm_ccy = str(cm.get("currency") or inv_ccy).upper()
            cm_date = str(cm.get("issue_date") or inv_date)
            converted_credit = self.repo.fx_convert(cm_amount, cm_ccy, plan_currency, cm_date)
            credits_total += converted_credit
            credit_evidence.append(
                Evidence(
                    "credit_memos.json",
                    str(cm.get("memo_id") or "UNKNOWN"),
                    f"Credit memo {cm_amount:.2f} {cm_ccy} -> {converted_credit:.2f} {plan_currency}.",
                )
            )

        net = round(converted - credits_total, 2)
        evidence = [
            Evidence(
                "invoices.json",
                invoice_id,
                f"Invoice {inv_amount:.2f} {inv_ccy} on {inv_date} -> {converted:.2f} {plan_currency}; "
                f"credits total {credits_total:.2f} {plan_currency}; net {net:.2f} {plan_currency}.",
            )
        ] + credit_evidence
        return net, evidence

    def _check_recurring(
        self,
        plan: Dict[str, Any],
        periods: List[date],
        expected_amount: float,
        plan_currency: str,
        invoices: List[Dict[str, Any]],
        cadence_months: int,
    ) -> List[Finding]:
        findings: List[Finding] = []
        plan_id = str(plan.get("plan_id"))
        customer_name = str(plan.get("customer_name") or "")
        for period_start in periods:
            period_key = period_start.strftime("%Y-%m")
            matching: List[Dict[str, Any]] = []
            for inv in invoices:
                inv_date = _parse_date(inv.get("issue_date"))
                if inv_date and self._invoice_belongs_to_period(inv_date, period_start, cadence_months):
                    matching.append(inv)

            if not matching:
                findings.append(
                    Finding(
                        finding_id=f"F-{uuid4().hex[:8].upper()}",
                        plan_id=plan_id,
                        finding_type="missing_invoice",
                        severity="high",
                        expected_amount=expected_amount,
                        actual_amount=0.0,
                        delta_amount=expected_amount,
                        currency=plan_currency,
                        period=period_key,
                        rationale=f"No invoice found for active {str(plan.get('cadence')).lower()} billing period {period_key}.",
                        evidence=[
                            Evidence(
                                "billing_plans.json",
                                plan_id,
                                f"Plan for {customer_name} expects {expected_amount:.2f} {plan_currency} each {str(plan.get('cadence')).lower()} period.",
                            ),
                            Evidence("invoices.json", "none", f"No linked invoice found for period {period_key}."),
                        ],
                    )
                )
                continue

            actual = 0.0
            evidence = [
                Evidence("billing_plans.json", plan_id, f"Expected period amount is {expected_amount:.2f} {plan_currency}.")
            ]
            last_invoice_id = "UNKNOWN"
            for inv in matching:
                net, inv_evidence = self._net_invoice_amount(inv, plan_currency)
                actual += net
                evidence.extend(inv_evidence)
                last_invoice_id = str(inv.get("invoice_id") or last_invoice_id)

            actual = round(actual, 2)
            delta = round(expected_amount - actual, 2)
            if delta > 0.01:
                findings.append(
                    Finding(
                        finding_id=f"F-{uuid4().hex[:8].upper()}",
                        plan_id=plan_id,
                        finding_type="underbilled",
                        severity="high" if delta / max(expected_amount, 1.0) > 0.2 else "medium",
                        expected_amount=expected_amount,
                        actual_amount=actual,
                        delta_amount=delta,
                        currency=plan_currency,
                        period=period_key,
                        rationale=f"Net invoiced amount for {period_key} is below the expected plan amount.",
                        evidence=evidence,
                    )
                )
            elif delta < -0.01:
                findings.append(
                    Finding(
                        finding_id=f"F-{uuid4().hex[:8].upper()}",
                        plan_id=plan_id,
                        finding_type="overbilled",
                        severity="high" if abs(delta) / max(expected_amount, 1.0) > 0.2 else "medium",
                        expected_amount=expected_amount,
                        actual_amount=actual,
                        delta_amount=abs(delta),
                        currency=plan_currency,
                        period=period_key,
                        rationale=f"Net invoiced amount for {period_key} is above the expected plan amount.",
                        evidence=evidence
                        + [Evidence("invoices.json", last_invoice_id, "Candidate invoice for credit memo remediation.")],
                    )
                )
        return findings

    def _check_annual_or_contract(
        self,
        plan: Dict[str, Any],
        expected_amount: float,
        plan_currency: str,
        invoices: List[Dict[str, Any]],
    ) -> List[Finding]:
        plan_id = str(plan.get("plan_id"))
        if not invoices:
            return [
                Finding(
                    finding_id=f"F-{uuid4().hex[:8].upper()}",
                    plan_id=plan_id,
                    finding_type="missing_invoice",
                    severity="high",
                    expected_amount=expected_amount,
                    actual_amount=0.0,
                    delta_amount=expected_amount,
                    currency=plan_currency,
                    period=str(plan.get("cadence") or "contract"),
                    rationale="No invoice found for the active annual/contract plan.",
                    evidence=[Evidence("billing_plans.json", plan_id, f"Expected charge is {expected_amount:.2f} {plan_currency}.")],
                )
            ]

        actual = 0.0
        evidence = [Evidence("billing_plans.json", plan_id, f"Expected annual/contract amount is {expected_amount:.2f} {plan_currency}.")]
        last_invoice_id = "UNKNOWN"
        for inv in invoices:
            net, inv_evidence = self._net_invoice_amount(inv, plan_currency)
            actual += net
            evidence.extend(inv_evidence)
            last_invoice_id = str(inv.get("invoice_id") or last_invoice_id)
        actual = round(actual, 2)
        delta = round(expected_amount - actual, 2)
        if abs(delta) <= 0.01:
            return []
        finding_type = "underbilled" if delta > 0 else "overbilled"
        extra = [Evidence("invoices.json", last_invoice_id, "Candidate invoice for credit memo remediation.")] if delta < 0 else []
        return [
            Finding(
                finding_id=f"F-{uuid4().hex[:8].upper()}",
                plan_id=plan_id,
                finding_type=finding_type,
                severity="high" if abs(delta) / max(expected_amount, 1.0) > 0.1 else "medium",
                expected_amount=expected_amount,
                actual_amount=actual,
                delta_amount=abs(delta),
                currency=plan_currency,
                period=str(plan.get("cadence") or "contract"),
                rationale="Net billed amount differs from the expected annual/contract plan amount.",
                evidence=evidence + extra,
            )
        ]

    def _check_orphan_customer_invoices(self, plan: Dict[str, Any], plan_currency: str) -> List[Finding]:
        customer_name = str(plan.get("customer_name") or "")
        plan_id = str(plan.get("plan_id"))
        plan_start = _parse_date(plan.get("start_date")) or self.repo.snapshot_end
        plan_end = self.repo.plan_end_date(plan)

        orphans = self.repo.query_invoices(
            customer_name=customer_name,
            start_date=plan_start.isoformat(),
            end_date=plan_end.isoformat(),
            include_orphans_for_customer=True,
        )
        findings: List[Finding] = []
        for inv in orphans:
            if str(inv.get("plan_id") or ""):
                continue
            invoice_id = str(inv.get("invoice_id") or "UNKNOWN")
            amount = _safe_float(inv.get("amount_invoiced"))
            currency = str(inv.get("currency") or plan_currency).upper()
            amount_in_plan_ccy = self.repo.fx_convert(amount, currency, plan_currency, str(inv.get("issue_date") or ""))
            findings.append(
                Finding(
                    finding_id=f"F-{uuid4().hex[:8].upper()}",
                    plan_id=plan_id,
                    finding_type="orphan_invoice",
                    severity="medium",
                    expected_amount=0.0,
                    actual_amount=round(amount_in_plan_ccy, 2),
                    delta_amount=round(amount_in_plan_ccy, 2),
                    currency=plan_currency,
                    period=str(inv.get("issue_date") or "unknown"),
                    rationale="Found a customer invoice with no contract reference. It may need manual relinking or a plan amendment.",
                    evidence=[
                        Evidence("invoices.json", invoice_id, f"Invoice has blank plan_id and amount {amount:.2f} {currency}."),
                        Evidence("billing_plans.json", plan_id, f"Invoice belongs to customer {customer_name}, so it is relevant to this account review."),
                    ],
                )
            )
        return findings

    def _check_possible_plan_mismatch(
        self,
        plan: Dict[str, Any],
        expected_amount: float,
        plan_currency: str,
        invoices: List[Dict[str, Any]],
    ) -> List[Finding]:
        if len(invoices) < 2:
            return []
        actuals: List[float] = []
        evidence: List[Evidence] = [Evidence("billing_plans.json", str(plan.get("plan_id")), f"Expected amount is {expected_amount:.2f} {plan_currency}.")]
        for inv in invoices:
            amount = _safe_float(inv.get("amount_invoiced"))
            currency = str(inv.get("currency") or plan_currency).upper()
            converted = self.repo.fx_convert(amount, currency, plan_currency, str(inv.get("issue_date") or ""))
            actuals.append(converted)
            evidence.append(Evidence("invoices.json", str(inv.get("invoice_id") or "UNKNOWN"), f"Observed invoice amount is {converted:.2f} {plan_currency}."))
        avg_amount = sum(actuals) / len(actuals)
        if expected_amount > 0 and abs(avg_amount - expected_amount) / expected_amount > 0.25:
            return [
                Finding(
                    finding_id=f"F-{uuid4().hex[:8].upper()}",
                    plan_id=str(plan.get("plan_id")),
                    finding_type="possible_plan_mismatch",
                    severity="medium",
                    expected_amount=expected_amount,
                    actual_amount=round(avg_amount, 2),
                    delta_amount=round(abs(expected_amount - avg_amount), 2),
                    currency=plan_currency,
                    period="ongoing",
                    rationale="Observed billing pattern differs materially from the plan amount. This may indicate the contract terms changed and a plan amendment is needed.",
                    evidence=evidence,
                )
            ]
        return []


# ------------------------------------------------------------
# Conversational agent
# ------------------------------------------------------------


class RevenueLeakageAgent:
    def __init__(self, repo: BillingRepository) -> None:
        self.repo = repo
        self.engine = RevenueLeakageEngine(repo)
        self.state = AgentState()

    def respond(self, user_message: str) -> str:
        self.state.conversation_log.append({"role": "user", "content": user_message})
        text = user_message.strip()
        lowered = text.lower()

        if self._is_help(lowered):
            answer = self._help_text()
        elif self._is_approval(lowered):
            answer = self._approve_pending_action()
        elif "rollback" in lowered:
            answer = self._handle_rollback(text)
        elif any(x in lowered for x in ["check", "investigate", "review", "leakage", "anomal", "inspect"]):
            answer = self._handle_investigation(text)
        elif any(x in lowered for x in ["what is a credit memo", "define credit memo", "credit memo meaning"]):
            answer = self._handle_key_concept("credit_memo")
        elif any(x in lowered for x in ["what is a make-good", "what is a make good", "define make-good", "define make good"]):
            answer = self._handle_key_concept("make_good_invoice")
        elif any(x in lowered for x in ["what is a plan amendment", "define plan amendment"]):
            answer = self._handle_key_concept("plan_amendment")
        elif any(x in lowered for x in ["key concepts", "revenue leakage logic"]):
            answer = self._handle_key_concepts_summary()
        elif any(x in lowered for x in ["currency", "what currency", "which currency"]):
            answer = self._handle_currency_question()
        elif any(x in lowered for x in ["why", "evidence", "calculation", "explain"]):
            answer = self._handle_explain(text)
        elif any(x in lowered for x in ["make-good", "make good", "credit memo", "plan amendment", "propose", "fix"]):
            answer = self._handle_proposal(text)
        elif any(x in lowered for x in ["other months", "other periods", "rest of the months", "rest of the periods"]):
            answer = self._handle_other_periods()
        else:
            answer = self._fallback_answer(text)

        self.state.last_answer = answer
        self.state.conversation_log.append({"role": "assistant", "content": answer})
        return answer

    def _extract_plan_id(self, text: str) -> Optional[str]:
        m = re.search(r"\b([A-Z]-\d+(?:-[A-Z0-9]+)?)\b", text)
        if m and m.group(1) in self.repo.plan_index:
            return m.group(1)
        for pid in self.repo.plan_index:
            if pid.lower() in text.lower():
                return pid
        return self.state.active_plan_id

    def _extract_invoice_id(self, text: str) -> Optional[str]:
        m = re.search(r"\b(I-\d+)\b", text)
        return m.group(1) if m else None

    def _is_help(self, lowered: str) -> bool:
        return lowered in {"help", "?", "what can you do"}

    def _is_approval(self, lowered: str) -> bool:
        return self.state.awaiting_approval and bool(re.search(r"\b(yes|approve|apply it|go ahead|confirm)\b", lowered))

    def _help_text(self) -> str:
        return (
            "Try messages like: 'Investigate plan C-1001', 'Why is this anomalous?', "
            "'Propose a make-good invoice', 'Apply it', 'What is a credit memo?', or 'Rollback ACT-XXXX'."
        )

    def _handle_key_concept(self, concept: str) -> str:
        if concept == "credit_memo":
            return "A credit memo is a negative billing adjustment used to reduce what the customer owes after overbilling or a pricing error."
        if concept == "make_good_invoice":
            return "A make-good invoice is a new invoice used to recover missed or underbilled revenue for a plan period that should have been billed."
        return "A plan amendment updates the contract or billing plan itself when the agreement changes, for example a new price, cadence, or entitlement package."

    def _handle_key_concepts_summary(self) -> str:
        return (
            "The core remediation logic is: use a make-good invoice for missed or underbilled revenue, "
            "use a credit memo for overbilling, and use a plan amendment when the contract terms or plan setup itself needs to change."
        )

    def _handle_investigation(self, text: str) -> str:
        plan_id = self._extract_plan_id(text)
        if not plan_id:
            return "I could not find a plan id in your message. Ask me to investigate a specific plan like C-1001."
        self.state.active_plan_id = plan_id
        plan, findings = self.engine.investigate_plan(plan_id)
        self.state.findings = findings
        if not plan:
            return f"I could not find plan {plan_id}."
        self.state.active_customer_name = str(plan.get("customer_name") or "") or None

        if not findings:
            expected = self.repo.expected_period_amount(plan)
            cadence = str(plan.get("cadence") or "").lower()
            currency = str(plan.get("currency") or "USD").upper()
            return (
                f"I checked plan {plan_id}. I did not find a clear leakage issue. "
                f"Expected {cadence} amount is {expected:.2f} {currency}, and the available invoices reconcile to the plan."
            )

        lines = [f"I investigated plan {plan_id} and found {len(findings)} potential issue(s):"]
        for idx, f in enumerate(findings[:8], start=1):
            lines.append(
                f"{idx}. {f.finding_type.replace('_', ' ')} for {f.period}: expected {f.expected_amount:.2f} {f.currency}, "
                f"actual {f.actual_amount:.2f} {f.currency}, delta {f.delta_amount:.2f} {f.currency}."
            )
        lines.append("Ask me 'why' to see evidence, or ask me to propose a corrective action.")
        return "\n".join(lines)

    def _handle_currency_question(self) -> str:
        if not self.state.active_plan_id:
            return "I do not have an active plan in context yet. Ask me to investigate a plan first."
        plan = self.repo.load_plan(self.state.active_plan_id)
        if not plan:
            return f"I could not reload plan {self.state.active_plan_id}."
        currency = str(plan.get("currency") or "USD").upper()
        expected = self.repo.expected_period_amount(plan)
        cadence = str(plan.get("cadence") or "").lower()
        return f"Plan {self.state.active_plan_id} is in {currency}. The expected {cadence} amount is {expected:.2f} {currency}."

    def _handle_explain(self, text: str) -> str:
        if not self.state.findings:
            return "I do not have current findings to explain. Ask me to investigate a plan first."
        target = self.state.findings[0]
        m = re.search(r"(F-[A-Za-z0-9]+)", text)
        if m:
            for finding in self.state.findings:
                if finding.finding_id == m.group(1):
                    target = finding
                    break
        lines = [
            f"Finding {target.finding_id}: {target.finding_type.replace('_', ' ')} in period {target.period}.",
            f"Expected {target.expected_amount:.2f} {target.currency}; actual {target.actual_amount:.2f} {target.currency}; delta {target.delta_amount:.2f} {target.currency}.",
            target.rationale,
            "Evidence:",
        ]
        for ev in target.evidence:
            lines.append(f"- {ev.source} / {ev.record_id}: {ev.detail}")
        return "\n".join(lines)

    def _handle_proposal(self, text: str) -> str:
        if not self.state.active_plan_id:
            return "I need a plan in context first. Ask me to investigate a plan, then I can propose a corrective action."
        if not self.state.findings:
            _, findings = self.engine.investigate_plan(self.state.active_plan_id)
            self.state.findings = findings
        if not self.state.findings:
            return "I do not have any findings that require remediation."

        requested = None
        lowered = text.lower()
        if "credit memo" in lowered:
            requested = "credit_memo"
        elif "make-good" in lowered or "make good" in lowered:
            requested = "make_good_invoice"
        elif "plan amendment" in lowered or "amendment" in lowered:
            requested = "plan_amendment"

        finding = self._pick_finding_for_action(requested)
        if not finding:
            return "I could not map your request to one of the current findings."

        draft = self._build_draft(finding, requested)
        self.state.pending_action = draft
        self.state.awaiting_approval = True

        if draft.action_type == "plan_amendment":
            return (
                f"I propose a plan amendment for {draft.target_id}. Reason: {draft.reason}. "
                f"Change set: {json.dumps(draft.payload)}\nReply 'yes' to apply it to the sandbox."
            )
        symbol = _currency_symbol(draft.currency)
        return (
            f"I propose a {draft.action_type.replace('_', ' ')} for {draft.target_id}: "
            f"{symbol}{(draft.amount or 0):.2f} {(draft.currency or '')}. Reason: {draft.reason}.\n"
            f"Reply 'yes' to apply it to the sandbox."
        )

    def _pick_finding_for_action(self, requested: Optional[str]) -> Optional[Finding]:
        if requested == "credit_memo":
            for finding in self.state.findings:
                if finding.finding_type == "overbilled":
                    return finding
        elif requested == "make_good_invoice":
            for finding in self.state.findings:
                if finding.finding_type in {"missing_invoice", "underbilled"}:
                    return finding
        elif requested == "plan_amendment":
            for finding in self.state.findings:
                if finding.finding_type in {"possible_plan_mismatch", "orphan_invoice"}:
                    return finding

        for finding in self.state.findings:
            if finding.finding_type in {"missing_invoice", "underbilled"}:
                return finding
        for finding in self.state.findings:
            if finding.finding_type == "overbilled":
                return finding
        for finding in self.state.findings:
            if finding.finding_type in {"possible_plan_mismatch", "orphan_invoice"}:
                return finding
        return None

    def _build_draft(self, finding: Finding, requested: Optional[str]) -> ActionDraft:
        action_type = requested
        if not action_type:
            if finding.finding_type in {"missing_invoice", "underbilled"}:
                action_type = "make_good_invoice"
            elif finding.finding_type == "overbilled":
                action_type = "credit_memo"
            else:
                action_type = "plan_amendment"

        if action_type == "make_good_invoice":
            return self.repo.propose_make_good_invoice(
                plan_id=finding.plan_id,
                amount=finding.delta_amount,
                currency=finding.currency,
                reason=f"Recover missed revenue for {finding.period}: {finding.rationale}",
                payload={"finding_id": finding.finding_id, "period": finding.period},
            )

        if action_type == "credit_memo":
            invoice_id = next(
                (ev.record_id for ev in finding.evidence if ev.source == "invoices.json" and ev.record_id not in {"none", "multiple"}),
                "UNKNOWN",
            )
            return self.repo.propose_credit_memo(
                invoice_id=invoice_id,
                amount=finding.delta_amount,
                currency=finding.currency,
                reason=f"Correct overbilling for {finding.period}: {finding.rationale}",
                payload={"finding_id": finding.finding_id, "period": finding.period},
            )

        if finding.finding_type == "orphan_invoice":
            return self.repo.propose_plan_amendment(
                plan_id=finding.plan_id,
                change_set={
                    "review_orphan_invoice": True,
                    "recommended_linking_action": "attach orphan invoice to correct contract or create explicit amendment",
                    "evidence_period": finding.period,
                },
                reason=f"Resolve orphan invoice linked to customer on finding {finding.finding_id}.",
            )

        return self.repo.propose_plan_amendment(
            plan_id=finding.plan_id,
            change_set={
                "recommended_period_amount": finding.actual_amount,
                "current_period_amount": finding.expected_amount,
                "basis": "observed billing pattern differs from plan amount",
            },
            reason=f"Align the plan with observed billing pattern. Finding {finding.finding_id}.",
        )

    def _approve_pending_action(self) -> str:
        if not self.state.pending_action:
            return "There is no pending action to approve."
        applied = self.repo.apply(self.state.pending_action)
        action_id = applied["action_id"]
        action_type = self.state.pending_action.action_type.replace("_", " ")
        self.state.awaiting_approval = False
        self.state.pending_action.status = "applied"
        self.state.pending_action = None
        return f"Applied {action_type} to the sandbox. Action id: {action_id}."

    def _handle_rollback(self, text: str) -> str:
        m = re.search(r"\b(ACT-[A-Za-z0-9]+)\b", text)
        if not m:
            return "Please provide an action id to roll back, for example 'Rollback ACT-1234ABCD'."
        action_id = m.group(1)
        try:
            self.repo.rollback(action_id)
            return f"Rolled back action {action_id}."
        except ValueError as exc:
            return str(exc)

    def _handle_other_periods(self) -> str:
        if not self.state.active_plan_id:
            return "I do not have a plan in context yet."
        _, findings = self.engine.investigate_plan(self.state.active_plan_id)
        if not findings:
            return f"I checked the other periods for {self.state.active_plan_id}. They look correct with the available data."
        lines = [f"For plan {self.state.active_plan_id}, here is the status by finding:"]
        for finding in findings:
            lines.append(
                f"- {finding.period}: {finding.finding_type.replace('_', ' ')}; expected {finding.expected_amount:.2f} "
                f"{finding.currency}, actual {finding.actual_amount:.2f} {finding.currency}."
            )
        return "\n".join(lines)

    def _fallback_answer(self, text: str) -> str:
        if self.state.active_plan_id:
            return (
                f"I still have plan {self.state.active_plan_id} in context. You can ask me to explain the findings, "
                f"propose a make-good invoice, create a credit memo, suggest a plan amendment, or apply the pending action."
            )
        return "I can investigate a plan, explain evidence, propose a corrective action, apply it with approval, or roll it back."


# ------------------------------------------------------------
# CLI
# ------------------------------------------------------------


def build_agent(data_dir: str, sandbox_dir: str, mode: str = "classic"):
    repo = BillingRepository(Path(data_dir), Path(sandbox_dir))
    base_agent = RevenueLeakageAgent(repo)
    if mode == "langgraph":
        try:
            from langgraph_agent import LangGraphRevenueLeakageAgent
        except ImportError as exc:
            raise RuntimeError(
                "LangGraph mode requires the langgraph and langchain-openai packages to be installed."
            ) from exc

        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("LangGraph mode requires OPENAI_API_KEY to be set.")

        return LangGraphRevenueLeakageAgent(base_agent)
    return base_agent


def run_cli(args: argparse.Namespace) -> None:
    agent = build_agent(args.data_dir, args.sandbox_dir, mode=args.agent_mode)
    if args.message:
        print(agent.respond(args.message))
        return

    print("Revenue Leakage Agent. Type 'help' for examples. Ctrl+C to exit.")
    while True:
        try:
            user_message = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break
        if not user_message:
            continue
        print(f"\nAgent: {agent.respond(user_message)}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Revenue Leakage Agent prototype")
    parser.add_argument("--data-dir", default=str(Path.cwd() / "data"), help="Directory containing billing_plans.json, invoices.json, credit_memos.json, and exchange_rates.json")
    parser.add_argument("--sandbox-dir", default=str(Path.cwd() / "sandbox"), help="Directory for writable sandbox JSON files")
    parser.add_argument("--message", default=None, help="Single-turn message for quick testing")
    parser.add_argument(
        "--agent-mode",
        default=os.getenv("AGENT_MODE", "classic"),
        choices=["classic", "langgraph"],
        help="Run the deterministic classic agent or the LangGraph/OpenAI-routed agent.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    run_cli(parse_args())
