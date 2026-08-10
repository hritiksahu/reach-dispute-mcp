"""Row and Evidence primitives.

The whole grounding guarantee rests on one idea: a caller can only cite a field
that exists on a row it actually fetched, and the cited value is read *from that
row* rather than passed in alongside it. That makes it structurally impossible
for the evidence to disagree with the data it claims to come from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Evidence:
    """A single citation: one field, on one row, in one table."""

    table: str
    key: str
    field: str
    value: Any

    def as_dict(self) -> dict[str, Any]:
        return {"table": self.table, "key": self.key, "field": self.field, "value": self.value}


@dataclass(frozen=True)
class Row:
    """One record from the system of record, tagged with where it came from.

    `table` and `key` are what make a row citable — a bare dict can't produce
    evidence because it doesn't know its own provenance.
    """

    table: str
    key: str
    fields: dict[str, Any] = field(default_factory=dict)

    def get(self, name: str, default: Any = None) -> Any:
        return self.fields.get(name, default)

    def cite(self, *names: str) -> list[Evidence]:
        """Build evidence for the named fields, reading values from this row.

        Raises on an unknown field rather than emitting a null citation — a
        detector referencing a field that isn't there is a bug we want loudly,
        not a quietly empty piece of evidence in front of a support agent.
        """
        out: list[Evidence] = []
        for name in names:
            if name not in self.fields:
                raise KeyError(f"cannot cite {self.table}.{name}: field not present on row {self.key}")
            out.append(Evidence(table=self.table, key=self.key, field=name, value=self.fields[name]))
        return out

    def as_dict(self) -> dict[str, Any]:
        return dict(self.fields)


def payload(data: Any, evidence: list[Evidence]) -> dict[str, Any]:
    """The shape every tool returns: the answer, plus where each part came from."""
    return {"data": data, "evidence": [e.as_dict() for e in evidence]}
