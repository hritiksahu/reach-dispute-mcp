#!/usr/bin/env python3
"""Reach billing-dispute MCP server.

Read-only tools over the REACH billing system of record. Every tool returns
its answer together with the exact rows it read, so a support agent can check
any claim in one click rather than trusting a summary.

Run:
    REACH_DATA_SOURCE=fixtures .venv/bin/python server.py
"""

from __future__ import annotations

import os
import sys

# Allow running as a bare script from any cwd (Claude Desktop launches it by path).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from data.provider import load_provider  # noqa: E402
from tools import diagnose as diagnose_impl  # noqa: E402
from tools import read_tools  # noqa: E402

# Advertised on every tool. `read_only_hint` is machine-readable: the host can
# see these tools never mutate, rather than taking a README's word for it.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

INSTRUCTIONS = """\
Read-only access to REACH billing data for diagnosing customer billing disputes.

Use the five read tools to gather facts, then call `diagnose_dispute` to get a
verdict. Do not compute the confidence score or the resolve/escalate decision
yourself — `diagnose_dispute` derives both from deterministic rules. Your job is
to explain its finding in plain language and cite the evidence it returns.

Every tool returns {data, evidence}. The evidence entries are the actual rows
read, as {table, key, field, value}. Only state facts backed by an evidence
entry; if something is not in the evidence, say you could not verify it.
"""

mcp = MCPServer(
    name="reach-dispute",
    version="0.1.0",
    instructions=INSTRUCTIONS,
)

_provider = load_provider()


@mcp.tool(
    name="list_demo_customers",
    description=(
        "List the customers available in the current data source, with the dispute "
        "scenario each one represents. Call this first if you do not have a customer "
        "identifier. Only meaningful when running on seeded fixture data."
    ),
    annotations=READ_ONLY,
)
def list_demo_customers() -> dict:
    return read_tools.list_demo_customers(_provider)


@mcp.tool(
    name="get_customer_snapshot",
    description=(
        "Look up one customer by customer id, mobile number, or email. Returns identity, "
        "current service status, plan, activation date, and the suspend / reconnect / "
        "disconnect dates. Call this first for any dispute — the service-state dates are "
        "what most contradictions are measured against."
    ),
    annotations=READ_ONLY,
)
def get_customer_snapshot(identifier: str) -> dict:
    """
    Args:
        identifier: Customer id (e.g. CUS-4471), mobile number, or email address.
    """
    return read_tools.get_customer_snapshot(_provider, identifier)


@mcp.tool(
    name="list_ledger_transactions",
    description=(
        "List money that actually moved on the account — charges, payments and refunds — "
        "with amount, category, payment status, timestamp and gateway transaction id. "
        "This is the record of what happened, as opposed to what was billed. Use it to "
        "check whether a payment landed, whether a charge repeated, or whether a refund "
        "was issued. Defaults to the last 180 days."
    ),
    annotations=READ_ONLY,
)
def list_ledger_transactions(
    identifier: str, from_date: str | None = None, to_date: str | None = None
) -> dict:
    """
    Args:
        identifier: Customer id, mobile number, or email address.
        from_date: Start of the window, YYYY-MM-DD. Defaults to 180 days before to_date.
        to_date: End of the window, YYYY-MM-DD. Defaults to today.
    """
    return read_tools.list_ledger_transactions(_provider, identifier, from_date, to_date)


@mcp.tool(
    name="get_bill_breakdown",
    description=(
        "Get one bill broken into its parts: plan cost, add-on lines, amount carried "
        "forward from an unpaid previous bill, coupon discount, credit applied, and tax. "
        "Also returns a composition showing how those add up to the billed total and "
        "whether they reconcile. Use this when a customer says a bill is higher than "
        "expected. Returns the latest bill unless a bill_id is given."
    ),
    annotations=READ_ONLY,
)
def get_bill_breakdown(identifier: str, bill_id: str | None = None) -> dict:
    """
    Args:
        identifier: Customer id, mobile number, or email address.
        bill_id: Specific bill to fetch. Omit for the most recent bill.
    """
    return read_tools.get_bill_breakdown(_provider, identifier, bill_id)


@mcp.tool(
    name="list_invoices",
    description=(
        "List invoices issued to the customer with amount, amount still due, paid flag, "
        "and refund state including the refund transaction id. Use this to answer "
        "'where is my refund' and to tell an unpaid invoice apart from a failed payment. "
        "Defaults to the last 180 days."
    ),
    annotations=READ_ONLY,
)
def list_invoices(
    identifier: str, from_date: str | None = None, to_date: str | None = None
) -> dict:
    """
    Args:
        identifier: Customer id, mobile number, or email address.
        from_date: Start of the window, YYYY-MM-DD. Defaults to 180 days before to_date.
        to_date: End of the window, YYYY-MM-DD. Defaults to today.
    """
    return read_tools.list_invoices(_provider, identifier, from_date, to_date)


@mcp.tool(
    name="get_device_payment_plan",
    description=(
        "Get the customer's device instalment plan if they have one: monthly EMI amount, "
        "tenure, instalments remaining, total paid, and next EMI. Use this to rule a "
        "device instalment in or out as the cause of a bill increase. Returns hasPlan=false "
        "when the account has no plan, which is itself a useful answer."
    ),
    annotations=READ_ONLY,
)
def get_device_payment_plan(identifier: str) -> dict:
    """
    Args:
        identifier: Customer id, mobile number, or email address.
    """
    return read_tools.get_device_payment_plan(_provider, identifier)


@mcp.tool(
    name="diagnose_dispute",
    description=(
        "Diagnose a billing dispute and get a verdict. Runs deterministic rules over the "
        "customer's records to find the contradiction behind the complaint, then returns the "
        "finding, the evidence for it, a confidence score, and an auto-resolve or escalate "
        "decision.\n\n"
        "Call this after gathering context with the read tools. The confidence score and the "
        "decision are computed here from fixed rules — do not calculate your own, and do not "
        "revise the one returned. Your job is to explain the finding in plain language and "
        "cite its evidence.\n\n"
        "If the customer claims a specific number of charges of a specific amount (for example "
        "'you charged me twice for $10.50'), pass claimed_charge_count and claimed_amount. That "
        "lets the rules compare the claim against our records and detect when the deciding fact "
        "sits outside our data — in which case it will escalate rather than contradict the "
        "customer.\n\n"
        "Use `concern` only to flag something that makes the finding look less safe. It can "
        "lower confidence and force a human review; it can never raise confidence."
    ),
    annotations=READ_ONLY,
)
def diagnose_dispute(
    identifier: str,
    claimed_amount: float | None = None,
    claimed_charge_count: int | None = None,
    concern: str | None = None,
) -> dict:
    """
    Args:
        identifier: Customer id, mobile number, or email address.
        claimed_amount: Amount the customer says they were charged, if they named one.
        claimed_charge_count: How many times they say that amount was charged.
        concern: Something that makes this finding look less safe than the rules suggest.
            Caps confidence at 0.50 and forces escalation. Cannot increase confidence.
    """
    return diagnose_impl.diagnose(
        _provider, identifier, claimed_amount, claimed_charge_count, concern
    )


if __name__ == "__main__":
    # stderr, never stdout — stdout is the MCP transport.
    print(
        f"reach-dispute MCP server starting (data source: "
        f"{getattr(_provider, 'name', type(_provider).__name__)})",
        file=sys.stderr,
    )
    mcp.run(transport="stdio")
