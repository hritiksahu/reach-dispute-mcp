"""The five read tools.

These are deliberately thin. They fetch rows and attach citations — no
judgement, no thresholds, no conclusions. Everything that decides anything
lives in tools/diagnose.py, so that the reasoning is in one testable place
rather than smeared across five fetchers.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from data.provider import DisputeDataProvider
from data.records import Evidence, payload

# Fields worth citing per table — the ones a support agent would actually
# check. Citing every column would bury the signal.
_CUSTOMER_FIELDS = [
    "id", "statusLabel", "planName", "activationDate",
    "lastSuspendedDate", "lastReconnectedDate", "lastDisconnectedDate", "nextBillingDate",
]
_LEDGER_FIELDS = ["amount", "category", "paymentStatus", "createdDate", "transactionId"]
_BILL_FIELDS = [
    "billDate", "billStartDate", "billEndDate", "billedDays", "totalBillingDays",
    "planCost", "totalAddLineCost", "planCouponDiscount", "totalAppliedAdjustedCredit",
    "totalTaxAmount", "previousDueAmount", "billAmount", "amountToPay",
    "isPlanChanged", "oldPlanCost", "paymentFailureCode",
]
_INVOICE_FIELDS = ["invoiceNumber", "invoiceDate", "invoiceAmount", "dueAmount",
                   "invoicePaid", "isRefunded", "refundedAmount", "refundTxnId"]
_PLAN_FIELDS = ["emiAmount", "emiTenure", "balanceEMI", "totalPaid", "nextEmiAmount", "status"]


def _parse_date(value: str | None, fallback: date) -> date:
    if not value:
        return fallback
    try:
        return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"date must be YYYY-MM-DD, got {value!r}") from exc


def _default_window(from_date: str | None, to_date: str | None) -> tuple[date, date]:
    """Default to the last 180 days — long enough to span a carry-forward chain."""
    end = _parse_date(to_date, date.today())
    start = _parse_date(from_date, end - timedelta(days=180))
    return start, end


def _not_found(identifier: str) -> dict[str, Any]:
    return payload(
        {
            "found": False,
            "identifier": identifier,
            "message": (
                "No customer matches that identifier in the current data source. "
                "Call list_demo_customers to see what is available."
            ),
        },
        [],
    )


def get_customer_snapshot(provider: DisputeDataProvider, identifier: str) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return _not_found(identifier)

    data = {k: cust.get(k) for k in _CUSTOMER_FIELDS}
    data["found"] = True
    return payload(data, cust.cite(*[f for f in _CUSTOMER_FIELDS if f in cust.fields]))


def list_ledger_transactions(
    provider: DisputeDataProvider,
    identifier: str,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return _not_found(identifier)

    start, end = _default_window(from_date, to_date)
    rows = provider.list_ledger(cust.key, start, end)
    rows = sorted(rows, key=lambda r: str(r.get("createdDate")))

    evidence: list[Evidence] = []
    entries = []
    for r in rows:
        entries.append({"uuid": r.key, **{k: r.get(k) for k in _LEDGER_FIELDS}, "desc": r.get("desc")})
        evidence.extend(r.cite(*[f for f in _LEDGER_FIELDS if f in r.fields]))

    return payload(
        {
            "customerId": cust.key,
            "window": {"from": start.isoformat(), "to": end.isoformat()},
            "count": len(entries),
            "transactions": entries,
        },
        evidence,
    )


def get_bill_breakdown(
    provider: DisputeDataProvider, identifier: str, bill_id: str | None = None
) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return _not_found(identifier)

    bill = provider.get_bill(cust.key, bill_id)
    if bill is None:
        return payload(
            {"found": False, "customerId": cust.key,
             "message": f"No bill found for {cust.key}" + (f" with id {bill_id}" if bill_id else "")},
            [],
        )

    data = {"billId": bill.key, **{k: bill.get(k) for k in _BILL_FIELDS}, "found": True}

    # Arithmetic, not judgement: show how the total is composed so the caller
    # doesn't have to add it up (and can see when it doesn't add up).
    components = {
        "planCost": bill.get("planCost", 0.0) or 0.0,
        "addLines": bill.get("totalAddLineCost", 0.0) or 0.0,
        "carriedForward": bill.get("previousDueAmount", 0.0) or 0.0,
        "tax": bill.get("totalTaxAmount", 0.0) or 0.0,
        "couponDiscount": -(bill.get("planCouponDiscount", 0.0) or 0.0),
        "creditApplied": -(bill.get("totalAppliedAdjustedCredit", 0.0) or 0.0),
    }
    computed = round(sum(components.values()), 2)
    data["composition"] = {
        "components": components,
        "computedTotal": computed,
        "billedTotal": bill.get("billAmount"),
        "reconciles": abs(computed - (bill.get("billAmount") or 0.0)) < 0.01,
    }

    return payload(data, bill.cite(*[f for f in _BILL_FIELDS if f in bill.fields]))


def list_invoices(
    provider: DisputeDataProvider,
    identifier: str,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return _not_found(identifier)

    start, end = _default_window(from_date, to_date)
    rows = provider.list_invoices(cust.key, start, end)
    rows = sorted(rows, key=lambda r: str(r.get("invoiceDate")))

    evidence: list[Evidence] = []
    entries = []
    for r in rows:
        entries.append({k: r.get(k) for k in _INVOICE_FIELDS})
        evidence.extend(r.cite(*[f for f in _INVOICE_FIELDS if f in r.fields]))

    return payload(
        {
            "customerId": cust.key,
            "window": {"from": start.isoformat(), "to": end.isoformat()},
            "count": len(entries),
            "invoices": entries,
        },
        evidence,
    )


def get_device_payment_plan(provider: DisputeDataProvider, identifier: str) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return _not_found(identifier)

    plan = provider.get_payment_plan(cust.key)
    if plan is None:
        return payload(
            {"hasPlan": False, "customerId": cust.key,
             "message": "No device instalment plan on this account — device EMI cannot explain a bill change here."},
            [],
        )

    return payload(
        {"hasPlan": True, "customerId": cust.key, "payPlanId": plan.key,
         **{k: plan.get(k) for k in _PLAN_FIELDS}},
        plan.cite(*[f for f in _PLAN_FIELDS if f in plan.fields]),
    )


def list_demo_customers(provider: DisputeDataProvider) -> dict[str, Any]:
    """Demo affordance — only meaningful for the fixtures provider."""
    known = getattr(provider, "known_customers", None)
    if known is None:
        return payload(
            {"available": False,
             "message": "Live data source — there is no fixed customer list. Look a customer up by id, MDN, or email."},
            [],
        )
    return payload({"available": True, "customers": known()}, [])
