"""The deterministic core.

Everything that decides anything lives here. Each detector is a comparison
between two records — the same comparison a support analyst makes by hand —
expressed as ordinary Python so it produces the same answer every run and can
be unit-tested.

The language model never computes the confidence score or the resolve/escalate
decision. It calls `diagnose_dispute`, gets a verdict, and explains it. The one
influence it has is `concern`, which can force a human review but can never
wave anything through — the ratchet only turns one way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from data.provider import DisputeDataProvider
from data.records import Evidence, Row, payload

# Auto-resolution is capped on remedies that move money. Explaining a bill or
# reconnecting a line that we wrongly suspended costs nothing and can't be the
# wrong call; issuing money is different.
MONEY_REMEDIES = {"refund", "apply_credit"}
AUTO_RESOLVE_MIN_CONFIDENCE = 0.80
AUTO_RESOLVE_MAX_AMOUNT = 25.00


@dataclass
class Finding:
    detector: str
    title: str
    summary: str
    confidence: float
    remedy: str
    evidence: list[Evidence] = field(default_factory=list)
    amount_at_stake: float | None = None
    cannot_verify: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "detector": self.detector,
            "title": self.title,
            "summary": self.summary,
            "confidence": round(self.confidence, 2),
            "remedy": self.remedy,
            "amountAtStake": self.amount_at_stake,
            "cannotVerify": self.cannot_verify,
            "evidence": [e.as_dict() for e in self.evidence],
        }


def _d(value: Any) -> str:
    """Normalise a timestamp or date to YYYY-MM-DD for comparison."""
    return str(value or "")[:10]


def _dt(value: Any) -> datetime | None:
    raw = str(value or "")
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        pass
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _money(x: Any) -> float:
    return round(float(x or 0.0), 2)


# Payment status is not one vocabulary. Fixtures use SUCCESS / FAILED; the live
# tables store the raw gateway response ("Approved 100", "Declined 841 Error
# validating card/account number range"). Interpretation lives here rather than
# in the data layer on purpose: the row keeps its real value, so evidence cites
# what is actually stored and never a label this code invented.
def _is_payment(row: Row) -> bool:
    """A payment attempt, as opposed to an invoice/charge line."""
    return bool(str(row.get("paymentStatus") or "").strip())


def _is_success(row: Row) -> bool:
    s = str(row.get("paymentStatus") or "").strip().upper()
    return s.startswith("APPROVED") or s == "SUCCESS"


def _is_failure(row: Row) -> bool:
    s = str(row.get("paymentStatus") or "").strip().upper()
    return s.startswith("DECLINED") or s in {"FAILED", "FAILURE", "ERROR"}


# ---------------------------------------------------------------------------
# Detector 1 — paid, but the line was never switched back on
# ---------------------------------------------------------------------------
def detect_paid_but_suspended(cust: Row, ledger: list[Row]) -> Finding | None:
    if str(cust.get("statusLabel", "")).upper() != "SUSPENDED":
        return None
    suspended_on = _d(cust.get("lastSuspendedDate"))
    if not suspended_on:
        return None
    if cust.get("lastReconnectedDate"):
        return None  # reconnection did run; nothing contradictory

    paid_after = [
        r for r in ledger
        if _is_success(r) and _d(r.get("createdDate")) > suspended_on
    ]
    if not paid_after:
        return None

    latest = max(paid_after, key=lambda r: str(r.get("createdDate")))
    paid_on = _d(latest.get("createdDate"))
    amount = _money(latest.get("amount"))
    gap = (date.fromisoformat(paid_on) - date.fromisoformat(suspended_on)).days

    return Finding(
        detector="paid_but_suspended",
        title="Payment succeeded after suspension; the line was never reconnected",
        summary=(
            f"A payment of ${amount:.2f} succeeded on {paid_on} "
            f"(transaction {latest.get('transactionId')}). The account was suspended on "
            f"{suspended_on}, {gap} day(s) earlier, and no reconnection has been recorded — "
            f"lastReconnectedDate is empty. The payment is not missing; the restoration step "
            f"did not run."
        ),
        confidence=0.91,
        remedy="reconnect",
        amount_at_stake=amount,
        evidence=(
            cust.cite("statusLabel", "lastSuspendedDate", "lastReconnectedDate")
            + latest.cite("amount", "paymentStatus", "createdDate", "transactionId")
        ),
    )


# ---------------------------------------------------------------------------
# Detector 2 — the same charge, twice
# ---------------------------------------------------------------------------
def detect_duplicate_charge(ledger: list[Row]) -> Finding | None:
    charges = [r for r in ledger if _is_success(r)]
    buckets: dict[tuple[float, str], list[Row]] = {}
    for r in charges:
        buckets.setdefault((_money(r.get("amount")), str(r.get("category"))), []).append(r)

    for (amount, category), rows in buckets.items():
        if len(rows) < 2:
            continue
        rows = sorted(rows, key=lambda r: str(r.get("createdDate")))
        for a, b in zip(rows, rows[1:]):
            ta, tb = _dt(a.get("createdDate")), _dt(b.get("createdDate"))
            if not ta or not tb:
                continue
            delta = tb - ta
            if delta > timedelta(hours=24):
                continue
            if a.get("transactionId") == b.get("transactionId"):
                continue  # same transaction reported twice, not a double charge

            minutes = delta.total_seconds() / 60
            # Minutes apart is close to conclusive; same-day is strong but a
            # legitimate repeat purchase is at least conceivable.
            confidence = 0.93 if minutes <= 15 else 0.85
            window = f"{minutes:.0f} minute(s)" if minutes < 90 else f"{minutes/60:.1f} hour(s)"

            return Finding(
                detector="duplicate_charge",
                title=f"Two identical {category} charges {window} apart",
                summary=(
                    f"${amount:.2f} was charged twice under category {category}: "
                    f"{a.get('transactionId')} at {a.get('createdDate')} and "
                    f"{b.get('transactionId')} at {b.get('createdDate')} — {window} apart, "
                    f"with distinct transaction ids. One charge appears to be a duplicate."
                ),
                confidence=confidence,
                remedy="refund",
                amount_at_stake=amount,
                evidence=(
                    a.cite("amount", "category", "createdDate", "transactionId")
                    + b.cite("amount", "category", "createdDate", "transactionId")
                ),
            )
    return None


# ---------------------------------------------------------------------------
# Detector 3 — a credit that exists but was never used
# ---------------------------------------------------------------------------
def detect_credit_not_applied(cust: Row, bill: Row | None, credits: list[Row]) -> Finding | None:
    if bill is None:
        return None
    if _money(bill.get("totalAppliedAdjustedCredit")) > 0 or _money(bill.get("planCouponDiscount")) > 0:
        return None  # something was applied; not this contradiction

    bill_date = _d(bill.get("billDate"))
    eligible = [
        c for c in credits
        if c.get("isValid") and not c.get("applied") and _d(c.get("startDate")) <= bill_date
    ]
    if not eligible:
        return None

    credit = max(eligible, key=lambda c: _money(c.get("creditAmount")))
    amount = _money(credit.get("creditAmount"))

    return Finding(
        detector="credit_not_applied",
        title="A valid credit was never applied to the bill",
        summary=(
            f"A credit of ${amount:.2f} ({credit.get('description')}) has been valid since "
            f"{_d(credit.get('startDate'))} and is still unapplied. The bill dated {bill_date} "
            f"charges ${_money(bill.get('billAmount')):.2f} with no credit and no coupon discount "
            f"applied. The customer was billed as though the credit did not exist."
        ),
        confidence=0.86,
        remedy="apply_credit",
        amount_at_stake=amount,
        evidence=(
            credit.cite("creditAmount", "isValid", "applied", "startDate", "description")
            + bill.cite("billDate", "billAmount", "totalAppliedAdjustedCredit", "planCouponDiscount")
        ),
    )


# ---------------------------------------------------------------------------
# Detector 4 — the bill is higher, and here is exactly why
# ---------------------------------------------------------------------------
def detect_bill_increase(bill: Row | None, ledger: list[Row]) -> Finding | None:
    if bill is None:
        return None
    carried = _money(bill.get("previousDueAmount"))
    if carried <= 0:
        return None

    plan = _money(bill.get("planCost"))
    addl = _money(bill.get("totalAddLineCost"))
    tax = _money(bill.get("totalTaxAmount"))
    billed = _money(bill.get("billAmount"))
    computed = round(plan + addl + carried + tax, 2)
    if abs(computed - billed) >= 0.01:
        return None  # doesn't reconcile — don't claim to explain it

    failed = [r for r in ledger if _is_failure(r)]
    if failed:
        dates = ", ".join(_d(r.get("createdDate")) for r in failed)
        cause = (
            f" The carried balance is there because {len(failed)} earlier payment(s) failed "
            f"({dates})."
        )
    else:
        cause = " The carried balance is from an earlier bill that was not paid in full."

    return Finding(
        detector="bill_increase_explained",
        title="The bill is this month's charge plus an unpaid balance carried forward",
        summary=(
            f"The ${billed:.2f} bill breaks down as ${plan:.2f} plan"
            + (f" + ${addl:.2f} add-on lines" if addl else "")
            + f" + ${carried:.2f} carried forward from a previous unpaid bill"
            + (f" + ${tax:.2f} tax" if tax else "")
            + f" = ${computed:.2f}. Nothing was charged twice and the rate did not change."
            + cause
        ),
        confidence=0.90,
        remedy="explain",
        amount_at_stake=None,  # explaining moves no money
        evidence=(
            bill.cite("billAmount", "planCost", "totalAddLineCost", "previousDueAmount", "totalTaxAmount")
            + [e for r in failed[:3] for e in r.cite("amount", "paymentStatus", "createdDate")]
        ),
    )


# ---------------------------------------------------------------------------
# Detector 5 — the customer's claim does not match our records
# ---------------------------------------------------------------------------
def detect_claim_mismatch(
    ledger: list[Row],
    claimed_charge_count: int | None,
    claimed_amount: float | None,
) -> Finding | None:
    if claimed_charge_count is None or claimed_amount is None:
        return None

    target = _money(claimed_amount)
    matching = [
        r for r in ledger
        if _money(r.get("amount")) == target and _is_success(r)
    ]
    found = len(matching)
    if found >= claimed_charge_count:
        return None  # our records account for the claim; another detector handles it

    ids = ", ".join(str(r.get("transactionId")) for r in matching) or "none"
    return Finding(
        detector="claim_exceeds_our_records",
        title="The customer reports more charges than our records contain",
        summary=(
            f"The customer reports {claimed_charge_count} charge(s) of ${target:.2f}. "
            f"Our ledger contains {found} (transaction id: {ids}). The difference of "
            f"{claimed_charge_count - found} charge(s) does not exist in our records at all. "
            f"That charge, if it was taken, would only be visible in the payment gateway — "
            f"which this system cannot read. It may also be a pending authorisation that never "
            f"settled. This cannot be confirmed or denied from our data."
        ),
        confidence=0.40,
        remedy="human_review",
        amount_at_stake=target * (claimed_charge_count - found),
        cannot_verify=(
            "The deciding record lives in the payment gateway (e.g. IPpay), which this server "
            "has no access to. Confirming or refuting the extra charge requires someone to open "
            "the gateway's transaction log."
        ),
        evidence=[e for r in matching for e in r.cite("amount", "paymentStatus", "createdDate", "transactionId")],
    )


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------
def decide(primary: Finding | None, concern: str | None) -> dict[str, Any]:
    if primary is None:
        return {
            "action": "escalate",
            "reason": "No detector matched. The dispute does not fit a known pattern, so it needs a human.",
            "confidence": 0.0,
        }

    confidence = primary.confidence
    reasons: list[str] = []

    # The one-way lock: a concern can only ever reduce certainty.
    if concern:
        confidence = min(confidence, 0.50)
        reasons.append(f"A concern was raised, which caps confidence at 0.50: {concern}")

    if primary.cannot_verify:
        return {
            "action": "escalate",
            "reason": primary.cannot_verify,
            "confidence": round(confidence, 2),
            "handoffNotes": primary.summary,
        }

    if confidence < AUTO_RESOLVE_MIN_CONFIDENCE:
        reasons.append(
            f"Confidence {confidence:.2f} is below the {AUTO_RESOLVE_MIN_CONFIDENCE:.2f} bar for acting without review."
        )

    if primary.remedy in MONEY_REMEDIES and (primary.amount_at_stake or 0) > AUTO_RESOLVE_MAX_AMOUNT:
        reasons.append(
            f"The remedy moves ${primary.amount_at_stake:.2f}, above the "
            f"${AUTO_RESOLVE_MAX_AMOUNT:.2f} cap for automatic action."
        )

    if reasons:
        return {
            "action": "escalate",
            "reason": " ".join(reasons),
            "confidence": round(confidence, 2),
            "handoffNotes": primary.summary,
        }

    return {
        "action": "auto_resolve",
        "reason": (
            f"Confidence {confidence:.2f} meets the {AUTO_RESOLVE_MIN_CONFIDENCE:.2f} bar, the finding is "
            f"fully supported by the evidence, and the remedy ({primary.remedy}) is within policy."
        ),
        "confidence": round(confidence, 2),
        "recommendedRemedy": primary.remedy,
    }


def diagnose(
    provider: DisputeDataProvider,
    identifier: str,
    claimed_amount: float | None = None,
    claimed_charge_count: int | None = None,
    concern: str | None = None,
) -> dict[str, Any]:
    cust = provider.get_customer(identifier)
    if cust is None:
        return payload(
            {"found": False, "identifier": identifier,
             "message": "No customer matches that identifier. Call list_demo_customers to see what is available."},
            [],
        )

    window_end = date.today()
    window_start = window_end - timedelta(days=365)
    ledger = provider.list_ledger(cust.key, window_start, window_end)
    bill = provider.get_bill(cust.key)
    credits = provider.list_credits(cust.key)

    findings = [
        f for f in (
            detect_claim_mismatch(ledger, claimed_charge_count, claimed_amount),
            detect_paid_but_suspended(cust, ledger),
            detect_duplicate_charge(ledger),
            detect_credit_not_applied(cust, bill, credits),
            detect_bill_increase(bill, ledger),
        )
        if f is not None
    ]

    # An unverifiable finding outranks a confident one: if part of the dispute
    # is outside our data, that fact governs the whole answer.
    unverifiable = [f for f in findings if f.cannot_verify]
    primary = (
        unverifiable[0] if unverifiable
        else max(findings, key=lambda f: f.confidence) if findings
        else None
    )

    decision = decide(primary, concern)

    return payload(
        {
            "customerId": cust.key,
            "found": True,
            "primaryFinding": primary.as_dict() if primary else None,
            "otherFindings": [f.as_dict() for f in findings if f is not primary],
            "decision": decision,
            "confidenceIsAuthoritative": (
                "This score is derived from deterministic rules over the evidence below. "
                "Do not recompute or revise it — report it as given."
            ),
        },
        primary.evidence if primary else [],
    )
