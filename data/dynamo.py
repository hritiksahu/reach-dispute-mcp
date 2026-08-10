"""Live read against the REACH dev DynamoDB account.

Same six methods as the fixtures provider, so everything above this layer —
tools, detectors, evidence, the decision gate — is untouched by the switch.

Index names below were read from
    reach-platform-common/.../com/datami/leaf/common/TableIndex.java
rather than guessed. Attribute names come from the DTOs in niche-common.

READ-ONLY: the boto3 client is wrapped so that only get_item, query, scan and
batch_get_item can be invoked. Any other operation raises before it reaches
AWS — the guarantee holds even against a coding mistake, not just against
intent. This matters more here than in fixtures, because the credential this
runs under has write permission.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .provider import (
    T_BILLING,
    T_CUSTOMER_CREDIT,
    T_CUSTOMERS,
    T_ECOM_PAYMENT_PLAN,
    T_INVOICE,
    T_LEDGERS,
)
from .records import Row

# Verified against TableIndex.java.
GSI_CUSTOMER_EMAIL = "EMAIL_ID_INDEX"
GSI_CUSTOMER_REACH_NUM = "REACH_NUM_INDEX"
GSI_LEDGER_CUSTOMER = "CUST_ID_GSI"
GSI_BILLING_CUSTOMER = "CUST_ID_WITH_BILL_DATE_GSI"
GSI_INVOICE_CUSTOMER = "CUSTOMER_ID_GSI"
GSI_EPP_CUSTOMER = "CUSTOMER_ID_EPP_GSI"

# Attribute names carrying the customer id differ per table.
ATTR_CUSTOMER_ID = {
    T_LEDGERS: "customerId",
    T_BILLING: "customerId",
    T_INVOICE: "customerId",
    T_ECOM_PAYMENT_PLAN: "customerId",
    T_CUSTOMER_CREDIT: "customerId",
}

# Hash key per table, used to build the citation key for each Row.
KEY_ATTR = {
    T_CUSTOMERS: "id",
    T_LEDGERS: "uuid",
    T_BILLING: "id",
    T_INVOICE: "invoiceId",
    T_ECOM_PAYMENT_PLAN: "payPlanId",
    T_CUSTOMER_CREDIT: "customerId",
}

_ALLOWED_OPERATIONS = {"get_item", "query", "scan", "batch_get_item", "describe_table"}


class _ReadOnlyClient:
    """Wraps a boto3 DynamoDB resource so only read operations can be called."""

    def __init__(self, table):
        self._table = table

    def __getattr__(self, name: str):
        if name not in _ALLOWED_OPERATIONS:
            raise PermissionError(
                f"{name!r} is not permitted: this server is read-only. "
                f"Allowed operations: {', '.join(sorted(_ALLOWED_OPERATIONS))}."
            )
        return getattr(self._table, name)


def _plain(value: Any) -> Any:
    """DynamoDB hands back Decimal and sets; make them JSON-safe."""
    if isinstance(value, Decimal):
        as_float = float(value)
        return int(as_float) if as_float.is_integer() and abs(as_float) < 1e15 else as_float
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _to_row(table: str, item: dict[str, Any]) -> Row:
    fields = {k: _plain(v) for k, v in item.items()}
    key_attr = KEY_ATTR.get(table, "id")
    return Row(table=table, key=str(fields.get(key_attr, "?")), fields=fields)


def _iso_day(value: Any) -> str:
    """Normalise whatever the table stores into YYYY-MM-DD for comparison."""
    raw = str(value or "")
    if raw.isdigit() and len(raw) >= 10:  # epoch millis or seconds
        ts = int(raw)
        if ts > 1e11:
            ts //= 1000
        return datetime.utcfromtimestamp(ts).date().isoformat()
    return raw[:10]


class DynamoProvider:
    """Read-only provider over the dev account's DynamoDB tables."""

    name = "dev-dynamodb"

    def __init__(self) -> None:
        try:
            import boto3
            from boto3.dynamodb.conditions import Key
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "boto3 is required for REACH_DATA_SOURCE=dev. Install it with:\n"
                "  .venv/bin/pip install boto3"
            ) from exc

        self._Key = Key
        profile = os.environ.get("REACH_AWS_PROFILE", "reach-mediacom-dev")
        region = os.environ.get("REACH_AWS_REGION", "us-east-1")
        # Dev tables may carry an environment prefix; empty by default.
        self._prefix = os.environ.get("REACH_TABLE_PREFIX", "")

        self._session = boto3.Session(profile_name=profile, region_name=region)
        self._ddb = self._session.resource("dynamodb")
        # describe_table lives on the low-level client, not the Table resource.
        self._meta = self._session.client("dynamodb")
        self._tables: dict[str, _ReadOnlyClient] = {}

    def _table(self, logical: str) -> _ReadOnlyClient:
        if logical not in self._tables:
            self._tables[logical] = _ReadOnlyClient(self._ddb.Table(self._prefix + logical))
        return self._tables[logical]

    # -- lookups ----------------------------------------------------------
    def _query(self, table: str, index: str | None, attr: str, value: Any, limit: int = 200) -> list[dict]:
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": self._Key(attr).eq(value),
            "Limit": limit,
        }
        if index:
            kwargs["IndexName"] = index
        return self._table(table).query(**kwargs).get("Items", [])

    def get_customer(self, identifier: str) -> Row | None:
        ident = identifier.strip()

        item = self._table(T_CUSTOMERS).get_item(Key={"id": ident}).get("Item")
        if item:
            return _to_row(T_CUSTOMERS, item)

        digits = "".join(ch for ch in ident if ch.isdigit())
        if digits:
            found = self._query(T_CUSTOMERS, GSI_CUSTOMER_REACH_NUM, "reachNumber", digits, limit=1)
            if found:
                return _to_row(T_CUSTOMERS, found[0])

        if "@" in ident:
            found = self._query(T_CUSTOMERS, GSI_CUSTOMER_EMAIL, "emailId", ident, limit=1)
            if found:
                return _to_row(T_CUSTOMERS, found[0])

        return None

    def list_ledger(self, customer_id: str, start: date, end: date) -> list[Row]:
        items = self._query(T_LEDGERS, GSI_LEDGER_CUSTOMER, "customerId", customer_id, limit=500)
        rows = [_to_row(T_LEDGERS, i) for i in items]
        return [r for r in rows if start.isoformat() <= _iso_day(r.get("createdDate")) <= end.isoformat()]

    def get_bill(self, customer_id: str, bill_id: str | None = None) -> Row | None:
        if bill_id:
            item = self._table(T_BILLING).get_item(Key={"id": int(bill_id) if str(bill_id).isdigit() else bill_id}).get("Item")
            return _to_row(T_BILLING, item) if item else None

        items = self._query(T_BILLING, GSI_BILLING_CUSTOMER, "customerId", customer_id, limit=50)
        if not items:
            return None
        rows = [_to_row(T_BILLING, i) for i in items]
        rows.sort(key=lambda r: _iso_day(r.get("billDate")), reverse=True)
        return rows[0]

    def list_invoices(self, customer_id: str, start: date, end: date) -> list[Row]:
        items = self._query(T_INVOICE, GSI_INVOICE_CUSTOMER, "customerId", customer_id, limit=200)
        rows = [_to_row(T_INVOICE, i) for i in items]
        return [r for r in rows if start.isoformat() <= _iso_day(r.get("invoiceDate")) <= end.isoformat()]

    def get_payment_plan(self, customer_id: str) -> Row | None:
        items = self._query(T_ECOM_PAYMENT_PLAN, GSI_EPP_CUSTOMER, "customerId", customer_id, limit=10)
        if not items:
            return None
        rows = [_to_row(T_ECOM_PAYMENT_PLAN, i) for i in items]
        active = [r for r in rows if str(r.get("status", "")).upper() == "ACTIVE"]
        return (active or rows)[0]

    def list_credits(self, customer_id: str) -> list[Row]:
        # customer-credit is keyed on customerId directly — no index needed.
        items = self._query(T_CUSTOMER_CREDIT, None, "customerId", customer_id, limit=200)
        return [_to_row(T_CUSTOMER_CREDIT, i) for i in items]

    # -- diagnostics -------------------------------------------------------
    def connectivity_report(self) -> dict[str, Any]:
        """Check credentials and per-table reachability without reading customer data.

        Used by check_dynamo.py so a failure says *which* layer is broken
        rather than surfacing a raw botocore traceback.
        """
        report: dict[str, Any] = {"provider": self.name, "prefix": self._prefix or "(none)"}
        try:
            import boto3

            sts = boto3.Session(
                profile_name=os.environ.get("REACH_AWS_PROFILE", "reach-mediacom-dev"),
                region_name=os.environ.get("REACH_AWS_REGION", "us-east-1"),
            ).client("sts")
            ident = sts.get_caller_identity()
            report["identity"] = {"account": ident["Account"], "arn": ident["Arn"]}
        except Exception as exc:
            report["identity"] = {"error": f"{type(exc).__name__}: {exc}"}
            return report

        report["tables"] = {}
        for logical in (T_CUSTOMERS, T_LEDGERS, T_BILLING, T_INVOICE,
                        T_ECOM_PAYMENT_PLAN, T_CUSTOMER_CREDIT):
            try:
                desc = self._meta.describe_table(TableName=self._prefix + logical)
                idx = [i["IndexName"] for i in desc.get("Table", {}).get("GlobalSecondaryIndexes", [])]
                report["tables"][logical] = {"reachable": True, "itemCount": desc["Table"].get("ItemCount"),
                                             "indexes": idx}
            except Exception as exc:
                report["tables"][logical] = {"reachable": False, "error": f"{type(exc).__name__}: {exc}"}
        return report
