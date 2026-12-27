"""restrict the evidence equality index to grouped mechanisms, and bound its values

Revision ID: 0005
Revises: 0004

`ix_file_evidence_value` indexed `value` for every mechanism, but only
`payload` and `decoded` have a `GroupRelation` to group into. A fingerprint is
compared by alignment and coverage (ADR-0021), and its value is a ~10 KB
comma-separated vector, far past PostgreSQL's 2704-byte btree tuple limit, so
every track longer than about half a minute failed its batch insert with
`ProgramLimitExceeded` (ADR-0025).

This revision narrows the index predicate to `payload` and `decoded` and adds
`ck_file_evidence_grouped_value_fits_an_index`, so the next oversized indexed
value is a named violation on one row at write time. No data is touched: no
oversized row was ever stored, so nothing needs repair.

**The downgrade will fail on a populated database, by design.** It drops the
constraint and recreates the original unrestricted index, which cannot be
built once real fingerprint evidence exists, because the index cannot hold
that data. That is the whole finding. Deleting derived evidence to get past
the failure was considered and rejected: a migration that destroys data to
make itself succeed is worse than one that stops and explains. The deliberate
remedy, for a runbook, is to run `DELETE FROM file_evidence WHERE mechanism =
'fingerprint'` and then downgrade, with nothing else using the database: an
open transaction older than the DELETE keeps the rows visible to CREATE INDEX,
and it fails the same way. Against an empty schema, as in the
upgrade/downgrade/upgrade round trip, it succeeds.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

_OLD_PREDICATE = "status = 'ok'"
_NEW_PREDICATE = "status = 'ok' AND mechanism IN ('payload', 'decoded')"


def upgrade() -> None:
    op.drop_index(
        "ix_file_evidence_value",
        table_name="file_evidence",
        postgresql_where=sa.text(_OLD_PREDICATE),
    )
    op.create_index(
        "ix_file_evidence_value",
        "file_evidence",
        ["mechanism", "comparison_domain", "value"],
        unique=False,
        postgresql_where=sa.text(_NEW_PREDICATE),
    )
    op.create_check_constraint(
        op.f("ck_file_evidence_grouped_value_fits_an_index"),
        "file_evidence",
        "status <> 'ok' OR mechanism NOT IN ('payload', 'decoded') OR length(value) <= 128",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_file_evidence_grouped_value_fits_an_index"),
        "file_evidence",
        type_="check",
    )
    op.drop_index(
        "ix_file_evidence_value",
        table_name="file_evidence",
        postgresql_where=sa.text(_NEW_PREDICATE),
    )
    op.create_index(
        "ix_file_evidence_value",
        "file_evidence",
        ["mechanism", "comparison_domain", "value"],
        unique=False,
        postgresql_where=sa.text(_OLD_PREDICATE),
    )
