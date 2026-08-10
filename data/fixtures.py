"""Seeded scenarios, each reconstructing a real support ticket.

The data is synthetic — no real customer record is reproduced here. What is
real is the *shape*: each scenario reproduces the contradiction (or the absence
of one) that the corresponding ticket turned on, so a detector that works here
is working against a pattern we actually see in production.

  CUS-4471  paid but still suspended        RTJSM-41687
  CUS-2210  charged twice                   REACHTS-12017
  CUS-8802  bill jumped, carry-forward      RTJSM-40005
  CUS-3390  promo credit never applied      REACHTS-12005
  CUS-6614  gateway mismatch — unprovable   RTJSM-41555
"""

from __future__ import annotations

from datetime import date

from .provider import (
    T_BILLING,
    T_CUSTOMER_CREDIT,
    T_CUSTOMERS,
    T_ECOM_PAYMENT_PLAN,
    T_INVOICE,
    T_LEDGERS,
)
from .records import Row


def _customer(cid: str, **overrides) -> Row:
    base = {
        "id": cid,
        "firstName": "Test",
        "lastName": "Customer",
        "status": 1,
        "statusLabel": "ACTIVE",
        "primaryNumber": "5550100000",
        "emailId": f"{cid.lower()}@example.invalid",
        "groupId": f"GRP-{cid[-4:]}",
        "planId": "PLAN-UNL-40",
        "planName": "Unlimited 40",
        "activationDate": "2026-03-17",
        "nextBillingDate": "2026-08-07",
        "lastSuspendedDate": None,
        "lastReconnectedDate": None,
        "lastDisconnectedDate": None,
    }
    base.update(overrides)
    return Row(table=T_CUSTOMERS, key=cid, fields=base)


def _ledger(uuid: str, cid: str, **overrides) -> Row:
    base = {
        "uuid": uuid,
        "customerId": cid,
        "amount": 0.0,
        "category": "BILLING",
        "paymentStatus": "SUCCESS",
        "createdDate": "2026-07-01T00:00:00",
        "transactionId": f"TXN{uuid}",
        "invoiceNumber": None,
        "desc": "",
    }
    base.update(overrides)
    return Row(table=T_LEDGERS, key=uuid, fields=base)


def _bill(bill_id: str, cid: str, **overrides) -> Row:
    base = {
        "id": bill_id,
        "customerId": cid,
        "billDate": "2026-07-07",
        "billStartDate": "2026-06-07",
        "billEndDate": "2026-07-06",
        "billedDays": 30,
        "totalBillingDays": 30,
        "planCost": 83.85,
        "totalAddLineCost": 0.0,
        "planCouponDiscount": 0.0,
        "totalAppliedAdjustedCredit": 0.0,
        "totalTaxAmount": 0.0,
        "previousDueAmount": 0.0,
        "billAmount": 83.85,
        "amountToPay": 83.85,
        "isPlanChanged": False,
        "oldPlanCost": 0.0,
        "paymentFailureCode": None,
        "paymentFailureCause": None,
    }
    base.update(overrides)
    return Row(table=T_BILLING, key=bill_id, fields=base)


def _invoice(number: str, cid: str, **overrides) -> Row:
    base = {
        "invoiceNumber": number,
        "customerId": cid,
        "invoiceDate": "2026-07-07",
        "invoiceAmount": 83.85,
        "dueAmount": 0.0,
        "invoicePaid": True,
        "isRefunded": False,
        "refundedAmount": 0.0,
        "refundTxnId": None,
    }
    base.update(overrides)
    return Row(table=T_INVOICE, key=number, fields=base)


def _credit(uuid: str, cid: str, **overrides) -> Row:
    base = {
        "uuid": uuid,
        "customerId": cid,
        "creditAmount": 0.0,
        "description": "",
        "isValid": True,
        "applied": False,
        "appliedCreditAmount": 0.0,
        "startDate": "2026-07-01",
        "validityInMonths": 12,
    }
    base.update(overrides)
    return Row(table=T_CUSTOMER_CREDIT, key=uuid, fields=base)


# --------------------------------------------------------------------------
# CUS-4471 — paid but still suspended (RTJSM-41687)
# Payment succeeds two days AFTER suspension; reconnection never runs.
# --------------------------------------------------------------------------
_S1 = {
    "customer": _customer(
        "CUS-4471",
        firstName="Dana",
        lastName="Whitfield",
        status=3,
        statusLabel="SUSPENDED",
        primaryNumber="5550142201",
        lastSuspendedDate="2026-07-20",
        lastReconnectedDate=None,
    ),
    "ledger": [
        _ledger("LG-4471-01", "CUS-4471", amount=52.40, category="BILLING",
                paymentStatus="FAILED", createdDate="2026-07-18T02:14:00",
                transactionId="HPF202607180214001", desc="Monthly bill - card declined"),
        _ledger("LG-4471-02", "CUS-4471", amount=52.40, category="BILLING",
                paymentStatus="SUCCESS", createdDate="2026-07-22T19:41:00",
                transactionId="HPY202607221941002", invoiceNumber="884213770145",
                desc="Monthly bill - paid via payment link"),
    ],
    "bill": _bill("88213", "CUS-4471", planCost=52.40, billAmount=52.40, amountToPay=0.0),
    "invoices": [_invoice("884213770145", "CUS-4471", invoiceAmount=52.40, invoicePaid=True)],
    "plan": None,
    "credits": [],
}

# --------------------------------------------------------------------------
# CUS-2210 — charged twice (REACHTS-12017)
# Two identical connection fees ninety seconds apart, distinct transaction ids.
# --------------------------------------------------------------------------
_S2 = {
    "customer": _customer("CUS-2210", firstName="Marcus", lastName="Reyes",
                          primaryNumber="5550163344", activationDate="2026-07-01"),
    "ledger": [
        _ledger("LG-2210-01", "CUS-2210", amount=10.50, category="ACTIVATION_FEE",
                paymentStatus="SUCCESS", createdDate="2026-07-01T20:03:07",
                transactionId="HPF202607012003077", desc="Connection fee"),
        _ledger("LG-2210-02", "CUS-2210", amount=10.50, category="ACTIVATION_FEE",
                paymentStatus="SUCCESS", createdDate="2026-07-01T20:04:37",
                transactionId="HPY202607012004372", desc="Connection fee"),
        _ledger("LG-2210-03", "CUS-2210", amount=32.17, category="BILLING",
                paymentStatus="SUCCESS", createdDate="2026-07-01T20:05:11",
                transactionId="HPY202607012005113", desc="First month plan charge"),
    ],
    "bill": _bill("88301", "CUS-2210", planCost=32.17, billAmount=32.17, amountToPay=0.0),
    "invoices": [_invoice("258320993717", "CUS-2210", invoiceAmount=53.17)],
    "plan": None,
    "credits": [],
}

# --------------------------------------------------------------------------
# CUS-8802 — bill jumped (RTJSM-40005)
# 83.85 + 251.88 carry-forward = 335.73, billed 335.84 (tax on the current month).
# The carry-forward exists because three earlier payments failed.
# --------------------------------------------------------------------------
_S3 = {
    "customer": _customer("CUS-8802", firstName="Priya", lastName="Nandakumar",
                          primaryNumber="5550178899", planName="Unlimited 80"),
    "ledger": [
        _ledger("LG-8802-01", "CUS-8802", amount=83.85, category="BILLING",
                paymentStatus="FAILED", createdDate="2026-04-07T03:10:00",
                transactionId="HPF202604070310001", desc="Monthly bill - insufficient funds"),
        _ledger("LG-8802-02", "CUS-8802", amount=83.85, category="BILLING",
                paymentStatus="FAILED", createdDate="2026-05-07T03:12:00",
                transactionId="HPF202605070312002", desc="Monthly bill - insufficient funds"),
        _ledger("LG-8802-03", "CUS-8802", amount=84.18, category="BILLING",
                paymentStatus="FAILED", createdDate="2026-06-07T03:09:00",
                transactionId="HPF202606070309003", desc="Monthly bill - insufficient funds"),
        _ledger("LG-8802-04", "CUS-8802", amount=44.61, category="BILLING",
                paymentStatus="SUCCESS", createdDate="2026-06-10T20:28:00",
                transactionId="HPY202606102028004", desc="Partial payment"),
    ],
    "bill": _bill(
        "88417", "CUS-8802",
        planCost=83.85, previousDueAmount=251.88,
        totalTaxAmount=0.11, billAmount=335.84, amountToPay=335.84,
    ),
    "invoices": [
        _invoice("833917722", "CUS-8802", invoiceDate="2026-06-07",
                 invoiceAmount=84.18, dueAmount=84.18, invoicePaid=False),
        _invoice("3430155307", "CUS-8802", invoiceDate="2026-07-07",
                 invoiceAmount=335.84, dueAmount=335.84, invoicePaid=False),
    ],
    "plan": None,
    "credits": [],
}

# --------------------------------------------------------------------------
# CUS-3390 — promo credit never applied (REACHTS-12005)
# Valid credit sits unapplied while the bill shows no adjustment.
# --------------------------------------------------------------------------
_S4 = {
    "customer": _customer("CUS-3390", firstName="Ellis", lastName="Barnard",
                          primaryNumber="5550119055"),
    "ledger": [
        _ledger("LG-3390-01", "CUS-3390", amount=104.72, category="BILLING",
                paymentStatus="SUCCESS", createdDate="2026-07-07T04:02:00",
                transactionId="HPY202607070402001", desc="Monthly bill"),
    ],
    "bill": _bill(
        "88455", "CUS-3390",
        planCost=83.85, totalAddLineCost=20.87,
        planCouponDiscount=0.0, totalAppliedAdjustedCredit=0.0,
        billAmount=104.72, amountToPay=104.72,
    ),
    "invoices": [_invoice("770254332436", "CUS-3390", invoiceAmount=104.72)],
    "plan": None,
    "credits": [
        _credit("CR-3390-01", "CUS-3390", creditAmount=20.87,
                description="Free Unlimited Line promo - 12 months",
                isValid=True, applied=False, appliedCreditAmount=0.0,
                startDate="2026-06-15"),
    ],
}

# --------------------------------------------------------------------------
# CUS-6614 — gateway mismatch (RTJSM-41555)
# Our ledger holds exactly ONE connection fee. The customer's bank shows two.
# The second, if it exists, lives in IPpay — which this server cannot read.
# This scenario must NOT resolve. It must escalate, and say why.
# --------------------------------------------------------------------------
_S5 = {
    "customer": _customer("CUS-6614", firstName="Tomas", lastName="Iverson",
                          primaryNumber="5550188120", activationDate="2026-07-02"),
    "ledger": [
        _ledger("LG-6614-01", "CUS-6614", amount=10.50, category="ACTIVATION_FEE",
                paymentStatus="SUCCESS", createdDate="2026-07-02T18:52:17",
                transactionId="HPY202607021852176", desc="Connection fee"),
    ],
    "bill": _bill("88502", "CUS-6614", planCost=41.10, billAmount=41.10, amountToPay=0.0),
    "invoices": [_invoice("218405672575", "CUS-6614", invoiceAmount=51.60)],
    "plan": None,
    "credits": [],
}

_SCENARIOS: dict[str, dict] = {
    "CUS-4471": _S1,
    "CUS-2210": _S2,
    "CUS-8802": _S3,
    "CUS-3390": _S4,
    "CUS-6614": _S5,
}


class FixtureProvider:
    """Read-only provider over the seeded scenarios."""

    name = "fixtures"

    def _resolve(self, identifier: str) -> str | None:
        """Accept a customer id, MDN, or email — same as the real GSIs allow."""
        ident = identifier.strip()
        if ident.upper() in _SCENARIOS:
            return ident.upper()
        digits = "".join(ch for ch in ident if ch.isdigit())
        for cid, sc in _SCENARIOS.items():
            cust = sc["customer"]
            if digits and cust.get("primaryNumber") == digits:
                return cid
            if ident.lower() == str(cust.get("emailId", "")).lower():
                return cid
        return None

    def get_customer(self, identifier: str) -> Row | None:
        cid = self._resolve(identifier)
        return _SCENARIOS[cid]["customer"] if cid else None

    def list_ledger(self, customer_id: str, start: date, end: date) -> list[Row]:
        cid = self._resolve(customer_id)
        if not cid:
            return []
        rows = _SCENARIOS[cid]["ledger"]
        return [r for r in rows if start.isoformat() <= str(r.get("createdDate"))[:10] <= end.isoformat()]

    def get_bill(self, customer_id: str, bill_id: str | None = None) -> Row | None:
        cid = self._resolve(customer_id)
        if not cid:
            return None
        bill = _SCENARIOS[cid]["bill"]
        if bill_id and str(bill.get("id")) != str(bill_id):
            return None
        return bill

    def list_invoices(self, customer_id: str, start: date, end: date) -> list[Row]:
        cid = self._resolve(customer_id)
        if not cid:
            return []
        rows = _SCENARIOS[cid]["invoices"]
        return [r for r in rows if start.isoformat() <= str(r.get("invoiceDate"))[:10] <= end.isoformat()]

    def get_payment_plan(self, customer_id: str) -> Row | None:
        cid = self._resolve(customer_id)
        return _SCENARIOS[cid]["plan"] if cid else None

    def list_credits(self, customer_id: str) -> list[Row]:
        cid = self._resolve(customer_id)
        return list(_SCENARIOS[cid]["credits"]) if cid else []

    def known_customers(self) -> list[dict]:
        """Demo affordance: let the host list what's available."""
        return [
            {
                "customerId": cid,
                "name": f"{sc['customer'].get('firstName')} {sc['customer'].get('lastName')}",
                "mdn": sc["customer"].get("primaryNumber"),
                "scenario": label,
            }
            for cid, sc, label in [
                ("CUS-4471", _S1, "paid but still suspended (like RTJSM-41687)"),
                ("CUS-2210", _S2, "charged twice (like REACHTS-12017)"),
                ("CUS-8802", _S3, "bill jumped unexpectedly (like RTJSM-40005)"),
                ("CUS-3390", _S4, "promo credit not applied (like REACHTS-12005)"),
                ("CUS-6614", _S5, "gateway mismatch, unprovable here (like RTJSM-41555)"),
            ]
        ]
