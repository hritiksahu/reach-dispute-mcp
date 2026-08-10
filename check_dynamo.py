#!/usr/bin/env python3
"""Check the dev-database path — credentials, tables, indexes.

Run this the moment the AWS keys are refreshed. It reports which layer is
broken rather than surfacing a raw botocore traceback, and it reads no
customer data unless you pass an identifier.

    .venv/bin/python check_dynamo.py
    .venv/bin/python check_dynamo.py CUS-12345     # also fetch one customer
"""

from __future__ import annotations

import json
import os
import sys

os.environ.setdefault("REACH_DATA_SOURCE", "dev")


def main() -> int:
    print("=== read-only guard ===")
    from data.dynamo import _ReadOnlyClient

    class _Fake:
        def get_item(self, **kw):
            return {}

        def put_item(self, **kw):
            return {}

    guard = _ReadOnlyClient(_Fake())
    guard.get_item()
    print("  PASS  get_item is allowed")
    try:
        guard.put_item(Item={})
        print("  FAIL  put_item was NOT blocked")
        return 1
    except PermissionError as exc:
        print(f"  PASS  put_item blocked — {exc}")

    print("\n=== connectivity ===")
    try:
        from data.dynamo import DynamoProvider

        provider = DynamoProvider()
    except Exception as exc:
        print(f"  FAIL  could not construct provider: {type(exc).__name__}: {exc}")
        return 1

    report = provider.connectivity_report()
    ident = report.get("identity", {})
    if "error" in ident:
        print(f"  FAIL  credentials: {ident['error']}")
        print("\n  The AWS keys are not valid. Refresh the static keys under")
        print("  'reach-platform-account' (or run `aws sso login`), then re-run.")
        return 1

    print(f"  PASS  authenticated as {ident['arn']}")
    # The expected account id is supplied by the environment, not hardcoded, so
    # this file carries no infrastructure identifiers.
    expected = os.environ.get("REACH_DEV_ACCOUNT_ID")
    if expected:
        print(f"        account {ident['account']}  (expecting {expected})")
        if ident["account"] != expected:
            print("  WARN  this is NOT the expected account — stop and check the profile.")
    else:
        print(f"        account {ident['account']}")
        print("        set REACH_DEV_ACCOUNT_ID to have this asserted automatically")

    print(f"\n=== tables (prefix: {report['prefix']}) ===")
    bad = 0
    for name, info in report.get("tables", {}).items():
        if info.get("reachable"):
            print(f"  PASS  {name:<20} ~{info.get('itemCount')} items")
            if info.get("indexes"):
                print(f"        indexes: {', '.join(info['indexes'])}")
        else:
            bad += 1
            print(f"  FAIL  {name:<20} {info.get('error')}")

    if bad:
        print(f"\n  {bad} table(s) unreachable. If the names are wrong, set REACH_TABLE_PREFIX")
        print("  (dev tables are sometimes prefixed, e.g. 'dev-').")
        return 1

    if len(sys.argv) > 1:
        ident_arg = sys.argv[1]
        print(f"\n=== fetching {ident_arg} ===")
        cust = provider.get_customer(ident_arg)
        if cust is None:
            print("  no customer matched that identifier")
        else:
            print(f"  found {cust.key} in {cust.table}, {len(cust.fields)} attributes")
            preview = {k: cust.get(k) for k in
                       ("id", "statusLabel", "status", "lastSuspendedDate", "lastReconnectedDate")
                       if k in cust.fields}
            print("  " + json.dumps(preview, default=str))

    print("\ndev path is live")
    return 0


if __name__ == "__main__":
    sys.exit(main())
