"""Deterministic review logic. The LLM Validator may raise objections, but code decides which ones count.

policy_check()       - checks that need no LLM: required / unneeded delivered filter, revenue from the wrong table
verify_rejection()   - accepts a Validator rejection only if the cited rule can be verified from the SQL / result
"""
from __future__ import annotations

import re

_DELIVERED_TRIGGER = re.compile(
    r"\b(revenue|sales|delivery time|delivery days|days to deliver|late|delayed?|delivered|estimated delivery)\b", re.I)
_STATUS_COMPARE = re.compile(r"\b(cancel\w*|shipped|processing|unavailable|invoiced|approved|created|status|versus|vs)\b", re.I)
_STATUS_WORDS = re.compile(
    r"\b(revenue|sales|deliver\w*|late|delay\w*|cancel\w*|status|shipped|approved|processing|unavailable|invoiced|created|on[- ]time)\b", re.I)
_DELIVERED_FILTER = re.compile(r"order_status\s*(=|in|like)\s*\(?\s*'delivered'", re.I)
_ANY_STATUS = re.compile(r"order_status", re.I)
_PAYMENT_WORDS = re.compile(r"payment|paid|installment|credit|boleto|voucher|debit", re.I)
_REVENUE = re.compile(r"\b(revenue|sales)\b", re.I)


def needs_delivered_filter(question: str, sql: str) -> bool:
    return bool(_DELIVERED_TRIGGER.search(question or "") and not _STATUS_COMPARE.search(question or "")
                and not _DELIVERED_FILTER.search(sql or ""))


def policy_check(question: str, sql: str, tables: list[str]) -> str:
    """Return a precise instruction for the Analyst when a definition is violated, else ''."""
    q, s = question or "", sql or ""
    if _REVENUE.search(q) and "order_payments" in tables and not _PAYMENT_WORDS.search(q):
        return ("Revenue and sales must be computed from order_items.price (joined to orders), never from order_payments. "
                "Rewrite the query without order_payments.")
    if needs_delivered_filter(q, s):
        return ("This question concerns revenue, sales, delivery time or delivered orders, so the query must filter "
                "orders.order_status = 'delivered'. Add that filter.")
    if _ANY_STATUS.search(s) and not _STATUS_WORDS.search(q):
        return ("The question does not ask about order status, revenue or delivery, so do NOT filter or group by order_status. "
                "Remove the order_status condition and use all orders.")
    return ""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def verify_rejection(obj: dict, question: str, sql: str, tables: list[str], result_empty: bool,
                     result_all_null: bool, analysis_done: bool, other_used: bool) -> tuple[bool, str, bool]:
    """Return (accepted, reason, used_other_slot). Unverifiable objections are ignored (at most one 'OTHER' is honoured)."""
    rule = str(obj.get("rule", "") or "").upper().strip()
    feedback = str(obj.get("feedback", "") or "")
    low = feedback.lower()
    q = question or ""
    if analysis_done and re.search(r"percentile|correlat|moving average|growth|pivot|median", low):
        return False, "objection about an analysis step that the tool already performed", False
    if rule == "FANOUT":
        ok = "order_items" in tables and ("order_payments" in tables or "order_reviews" in tables)
        return ok, "verified fan-out join" if ok else "no order_items x payments/reviews join in the SQL", False
    if rule == "MISSING_DELIVERED_FILTER":
        ok = needs_delivered_filter(q, sql)
        return ok, "delivered filter required and missing" if ok else "delivered filter not required for this question", False
    if rule == "WRONG_SORT_OR_LIMIT":
        s = _norm(sql)
        wants_n = re.search(r"\b(top|first|bottom)\s*\d+|\b\d+\s+(best|worst|highest|lowest|most|least)\b", q, re.I)
        wants_rank = re.search(r"\b(highest|lowest|most|least|best|worst|top|rank\w*)\b", q, re.I)
        ok = bool((wants_n and " limit " not in f" {s} ") or (wants_rank and "order by" not in s and "rank(" not in s))
        return ok, "sort/limit missing" if ok else "sort/limit present or not requested", False
    if rule == "EMPTY_OR_IMPLAUSIBLE":
        ok = result_all_null or (result_empty and not re.search(r"\b(19|20)\d{2}\b", q))
        return ok, "empty/null result" if ok else "empty result is plausible for this question", False
    # OTHER / unknown: honoured once, and only if it quotes a real fragment of the SQL
    evidence = _norm(str(obj.get("evidence", "") or ""))
    if not other_used and len(evidence) >= 8 and evidence in _norm(sql):
        return True, "unclassified objection with verbatim SQL evidence (honoured once)", True
    return False, "objection not verifiable (no matching rule or evidence)", False
