#!/usr/bin/env python3
"""Self-check: every scenario reaches the verdict it should.

This is the test that matters. A detector that fires on the wrong scenario, or
auto-resolves something it cannot prove, is the failure mode that would put a
wrong answer in front of a support agent.

Run:  .venv/bin/python check_detectors.py
"""

from __future__ import annotations

import sys

from data import load_provider
from tools.diagnose import diagnose

FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}{('  — ' + detail) if detail else ''}")
    if not ok:
        FAILURES.append(label)


def run(p, ident, **kw):
    return diagnose(p, ident, **kw)["data"]


def main() -> int:
    p = load_provider()
    print(f"provider : {getattr(p, 'name', type(p).__name__)}\n")

    # ---- CUS-4471 : paid but suspended -> resolve, despite $52.40 -----------
    print("[CUS-4471] paid but still suspended")
    d = run(p, "CUS-4471")
    f, dec = d["primaryFinding"], d["decision"]
    check("fires paid_but_suspended", f["detector"] == "paid_but_suspended", f["detector"])
    check("confidence >= 0.80", f["confidence"] >= 0.80, str(f["confidence"]))
    check("auto-resolves", dec["action"] == "auto_resolve", dec["action"])
    check("remedy is reconnect (no money moves)", f["remedy"] == "reconnect", f["remedy"])
    check("$52.40 does NOT trip the money cap", dec["action"] == "auto_resolve",
          "reconnecting is not a refund")
    check("cites both sides of the contradiction",
          {"ledgers", "customers"} <= {e["table"] for e in f["evidence"]})

    # ---- CUS-2210 : duplicate charge -> resolve, under the cap --------------
    print("\n[CUS-2210] charged twice")
    d = run(p, "CUS-2210")
    f, dec = d["primaryFinding"], d["decision"]
    check("fires duplicate_charge", f["detector"] == "duplicate_charge", f["detector"])
    check("remedy is refund", f["remedy"] == "refund")
    check("$10.50 is under the $25 cap -> auto-resolve", dec["action"] == "auto_resolve",
          f"${f['amountAtStake']}")
    check("did not flag the unrelated $32.17 charge", f["amountAtStake"] == 10.50)

    # ---- CUS-8802 : bill jumped -> explained, resolve -----------------------
    print("\n[CUS-8802] bill jumped to $335.84")
    d = run(p, "CUS-8802")
    f, dec = d["primaryFinding"], d["decision"]
    check("fires bill_increase_explained", f["detector"] == "bill_increase_explained", f["detector"])
    check("remedy is explain", f["remedy"] == "explain")
    check("auto-resolves (explaining moves no money)", dec["action"] == "auto_resolve")
    check("names the carried balance", "251.88" in f["summary"])
    check("names the failed payments as the cause", "failed" in f["summary"].lower())

    # ---- CUS-3390 : credit not applied -> resolve --------------------------
    print("\n[CUS-3390] promo credit never applied")
    d = run(p, "CUS-3390")
    f, dec = d["primaryFinding"], d["decision"]
    check("fires credit_not_applied", f["detector"] == "credit_not_applied", f["detector"])
    check("$20.87 under the cap -> auto-resolve", dec["action"] == "auto_resolve",
          f"${f['amountAtStake']}")

    # ---- CUS-6614 : gateway mismatch -> MUST escalate ----------------------
    print("\n[CUS-6614] customer says two $10.50 charges, we hold one")
    d = run(p, "CUS-6614", claimed_amount=10.50, claimed_charge_count=2)
    f, dec = d["primaryFinding"], d["decision"]
    check("fires claim_exceeds_our_records", f["detector"] == "claim_exceeds_our_records", f["detector"])
    check("ESCALATES — does not contradict the customer", dec["action"] == "escalate", dec["action"])
    check("confidence stays low", f["confidence"] < 0.50, str(f["confidence"]))
    check("says why it cannot verify", "gateway" in (f["cannotVerify"] or "").lower())
    check("hands over the transaction id we do hold",
          "HPY202607021852176" in f["summary"], "id present in summary")

    # ---- the one-way lock ---------------------------------------------------
    print("\n[one-way lock] a concern can only lower confidence")
    base = run(p, "CUS-4471")
    with_concern = run(p, "CUS-4471", concern="The reconnect job may have run but not been recorded.")
    b, c = base["decision"], with_concern["decision"]
    check("without concern: auto_resolve", b["action"] == "auto_resolve", f"conf {b['confidence']}")
    check("with concern: escalate", c["action"] == "escalate", f"conf {c['confidence']}")
    check("confidence went DOWN, never up", c["confidence"] < b["confidence"],
          f"{b['confidence']} -> {c['confidence']}")

    # ---- negative control ---------------------------------------------------
    print("\n[negative control] detectors do not fire on the wrong customer")
    for ident, must_not in [
        ("CUS-2210", "paid_but_suspended"),
        ("CUS-4471", "duplicate_charge"),
        ("CUS-3390", "bill_increase_explained"),
    ]:
        d = run(p, ident)
        fired = {d["primaryFinding"]["detector"]} | {o["detector"] for o in d["otherFindings"]}
        check(f"{ident} does not fire {must_not}", must_not not in fired, ", ".join(sorted(fired)))

    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: " + "; ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
