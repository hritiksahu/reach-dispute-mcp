"""The read-only data contract.

Every method here is a read. There is deliberately no create/update/delete on
this interface — the read-only guarantee is enforced by the shape of the
protocol, not by remembering to behave. A provider that wanted to mutate
anything would have to grow a method that no caller in this codebase knows how
to call.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Protocol, runtime_checkable

from .records import Row

# Table names as they exist in the REACH platform, so evidence citations point
# at something a support agent can actually go and open.
T_CUSTOMERS = "customers"
T_LEDGERS = "ledgers"
T_BILLING = "billing"
T_INVOICE = "invoice"
T_ECOM_PAYMENT_PLAN = "ecom-payment-plan"
T_CUSTOMER_CREDIT = "customer-credit"


@runtime_checkable
class DisputeDataProvider(Protocol):
    """Read-only access to the billing system of record."""

    def get_customer(self, identifier: str) -> Row | None:
        """Look up one customer by id, MDN, or email. None if not found."""
        ...

    def list_ledger(self, customer_id: str, start: date, end: date) -> list[Row]:
        """Money movements (charges, payments, refunds) in a date window."""
        ...

    def get_bill(self, customer_id: str, bill_id: str | None = None) -> Row | None:
        """One bill — the latest unless a bill_id is given."""
        ...

    def list_invoices(self, customer_id: str, start: date, end: date) -> list[Row]:
        """Invoices issued in a date window, with paid and refund state."""
        ...

    def get_payment_plan(self, customer_id: str) -> Row | None:
        """Device instalment plan, if the customer has one."""
        ...

    def list_credits(self, customer_id: str) -> list[Row]:
        """Account credits, applied or not."""
        ...


def load_provider() -> DisputeDataProvider:
    """Pick a provider from REACH_DATA_SOURCE.

    Fixtures are the default rather than the fallback: the demo must not depend
    on a network, and detectors are developed against deterministic input.
    """
    source = os.environ.get("REACH_DATA_SOURCE", "fixtures").strip().lower()

    if source == "fixtures":
        from .fixtures import FixtureProvider

        return FixtureProvider()

    if source == "dev":
        # Live read against the dev AWS account. Imported lazily so the default
        # path never needs boto3 installed or credentials present.
        from .dynamo import DynamoProvider

        return DynamoProvider()

    raise ValueError(
        f"REACH_DATA_SOURCE={source!r} is not a known data source. Use 'fixtures' (default) or 'dev'."
    )
