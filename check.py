#!/usr/bin/env python3
"""Self-check: prove the data layer works without needing an MCP client.

Run it any time:  .venv/bin/python check.py
"""

from __future__ import annotations

import sys
from datetime import date

from data import load_provider
from data.records import Row


def main() -> int:
    p = load_provider()
    print(f"provider           : {getattr(p, 'name', type(p).__name__)}")

    failures: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}{('  — ' + detail) if detail else ''}")
        if not ok:
            failures.append(label)

    print("\n[1] read-only contract")
    write_verbs = [m for m in dir(p) if any(
        m.startswith(v) for v in ("save", "put", "write", "delete", "update", "create", "insert")
    )]
    check("provider exposes no write methods", not write_verbs, ", ".join(write_verbs) or "none found")

    print("\n[2] scenarios load and are addressable")
    for row in p.known_customers():
        cid = row["customerId"]
        cust = p.get_customer(cid)
        by_mdn = p.get_customer(row["mdn"])
        ok = cust is not None and by_mdn is not None and by_mdn.key == cid
        check(f"{cid} — {row['scenario']}", ok)

    print("\n[3] evidence is generated from the row, not asserted alongside it")
    cust = p.get_customer("CUS-4471")
    assert cust is not None
    ev = cust.cite("status", "lastSuspendedDate")
    check("cite() returns one Evidence per field", len(ev) == 2)
    check("cited value matches the row", ev[0].value == cust.get("status"),
          f"{ev[0].value!r} == {cust.get('status')!r}")
    check("cited table/key point at the source", ev[0].table == "customers" and ev[0].key == "CUS-4471",
          f"{ev[0].table}/{ev[0].key}")

    try:
        cust.cite("fieldThatDoesNotExist")
        check("citing an absent field raises", False, "it did not raise")
    except KeyError:
        check("citing an absent field raises", True)

    print("\n[4] the five scenarios contain the contradiction each one needs")
    win = (date(2026, 1, 1), date(2026, 12, 31))

    c = p.get_customer("CUS-4471")
    led = p.list_ledger("CUS-4471", *win)
    paid_after = [r for r in led if r.get("paymentStatus") == "SUCCESS"
                  and str(r.get("createdDate"))[:10] > str(c.get("lastSuspendedDate"))]
    check("CUS-4471 payment lands after suspension, no reconnect",
          bool(paid_after) and c.get("lastReconnectedDate") is None,
          f"paid {str(paid_after[0].get('createdDate'))[:10]} > suspended {c.get('lastSuspendedDate')}")

    led = p.list_ledger("CUS-2210", *win)
    fees = [r for r in led if r.get("category") == "ACTIVATION_FEE"]
    check("CUS-2210 has two identical fees, distinct txn ids",
          len(fees) == 2
          and fees[0].get("amount") == fees[1].get("amount")
          and fees[0].get("transactionId") != fees[1].get("transactionId"),
          f"{len(fees)} x ${fees[0].get('amount') if fees else '?'}")

    b = p.get_bill("CUS-8802")
    total = round(b.get("planCost") + b.get("previousDueAmount") + b.get("totalTaxAmount"), 2)
    check("CUS-8802 bill decomposes exactly", total == b.get("billAmount"),
          f"{b.get('planCost')} + {b.get('previousDueAmount')} + {b.get('totalTaxAmount')} = {total}")

    creds = p.list_credits("CUS-3390")
    b = p.get_bill("CUS-3390")
    check("CUS-3390 has a valid unapplied credit while the bill adjusts nothing",
          bool(creds) and creds[0].get("isValid") and not creds[0].get("applied")
          and b.get("totalAppliedAdjustedCredit") == 0.0,
          f"${creds[0].get('creditAmount') if creds else '?'} unapplied")

    led = p.list_ledger("CUS-6614", *win)
    fees = [r for r in led if r.get("category") == "ACTIVATION_FEE"]
    check("CUS-6614 has exactly one fee — the second is unprovable here", len(fees) == 1,
          f"{len(fees)} in ledger; customer claims 2")

    print()
    if failures:
        print(f"{len(failures)} FAILED: " + "; ".join(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
