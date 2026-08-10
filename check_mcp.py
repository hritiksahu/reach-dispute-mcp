#!/usr/bin/env python3
"""Self-check: spawn server.py over stdio and drive it as a real MCP client.

This is the same transport and handshake Claude Desktop uses, so a pass here
means the server is genuinely wired — not just that the functions import.

Run:  .venv/bin/python check_mcp.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters, stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))


def _text(result) -> str:
    parts = []
    for block in getattr(result, "content", []) or []:
        parts.append(getattr(block, "text", "") or "")
    return "\n".join(parts)


async def main() -> int:
    params = StdioServerParameters(
        command=os.path.join(HERE, ".venv", "bin", "python"),
        args=[os.path.join(HERE, "server.py")],
        env={**os.environ, "REACH_DATA_SOURCE": "fixtures"},
    )

    failures: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}{('  — ' + detail) if detail else ''}")
        if not ok:
            failures.append(label)

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"connected to     : {init.server_info.name} v{init.server_info.version}")

            print("\n[1] tools are advertised")
            listed = await session.list_tools()
            names = [t.name for t in listed.tools]
            expected = {
                "list_demo_customers",
                "get_customer_snapshot",
                "list_ledger_transactions",
                "get_bill_breakdown",
                "list_invoices",
                "get_device_payment_plan",
            }
            check(f"{len(names)} tools registered", expected.issubset(set(names)), ", ".join(sorted(names)))

            print("\n[2] every tool declares itself read-only to the host")
            for t in listed.tools:
                ann = t.annotations
                ok = ann is not None and ann.read_only_hint is True and ann.destructive_hint is False
                check(f"{t.name}", ok)

            print("\n[3] tools return real data over the wire")

            r = await session.call_tool("list_demo_customers", {})
            body = json.loads(_text(r))
            check("list_demo_customers returns 5 scenarios",
                  len(body["data"]["customers"]) == 5)

            r = await session.call_tool("get_customer_snapshot", {"identifier": "CUS-4471"})
            body = json.loads(_text(r))
            check("get_customer_snapshot finds CUS-4471 and cites it",
                  body["data"]["statusLabel"] == "SUSPENDED" and len(body["evidence"]) > 0,
                  f"{body['data']['statusLabel']}, {len(body['evidence'])} citations")

            r = await session.call_tool("get_customer_snapshot", {"identifier": "5550142201"})
            body = json.loads(_text(r))
            check("lookup by mobile number resolves", body["data"].get("id") == "CUS-4471")

            r = await session.call_tool("list_ledger_transactions", {
                "identifier": "CUS-2210", "from_date": "2026-01-01", "to_date": "2026-12-31"})
            body = json.loads(_text(r))
            fees = [t for t in body["data"]["transactions"] if t["category"] == "ACTIVATION_FEE"]
            check("ledger shows CUS-2210's duplicate fee", len(fees) == 2,
                  f"{len(fees)} x ${fees[0]['amount'] if fees else '?'}")

            r = await session.call_tool("get_bill_breakdown", {"identifier": "CUS-8802"})
            body = json.loads(_text(r))
            comp = body["data"]["composition"]
            check("bill composition reconciles for CUS-8802", comp["reconciles"] is True,
                  f"computed {comp['computedTotal']} vs billed {comp['billedTotal']}")
            check("carry-forward is surfaced as its own component",
                  comp["components"]["carriedForward"] == 251.88)

            r = await session.call_tool("get_device_payment_plan", {"identifier": "CUS-8802"})
            body = json.loads(_text(r))
            check("no-plan is answered explicitly, not as an error",
                  body["data"]["hasPlan"] is False)

            r = await session.call_tool("get_customer_snapshot", {"identifier": "NOPE-0000"})
            body = json.loads(_text(r))
            check("unknown identifier answers cleanly", body["data"]["found"] is False)

            print("\n[4] evidence points at real tables")
            r = await session.call_tool("list_ledger_transactions", {"identifier": "CUS-4471"})
            body = json.loads(_text(r))
            tables = {e["table"] for e in body["evidence"]}
            check("ledger evidence cites the ledgers table", tables == {"ledgers"}, ", ".join(tables))
            sample = body["evidence"][0]
            check("evidence carries table/key/field/value",
                  all(k in sample for k in ("table", "key", "field", "value")),
                  json.dumps(sample))

    print()
    if failures:
        print(f"{len(failures)} FAILED: " + "; ".join(failures))
        return 1
    print("all checks passed — server is live over stdio")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
