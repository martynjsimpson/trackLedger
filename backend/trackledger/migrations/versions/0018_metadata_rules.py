"""Saved rules, searches by hand and how a match compares (release 0.5.5).

Upgrading changes no answer, proposal or approval: no rule exists yet.
Downgrading drops the rules; proposals that rested on them go at the next
simulation, and their approvals with them.
"""

import re
import unicodedata
from uuid import UUID

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql


revision = "0018"
down_revision = "0017"

_BATCH = 1000


def _key(name: str, target: str, **given: object) -> sa.Column[object]:
    key = sa.ForeignKey(target, ondelete="CASCADE")
    return sa.Column(name, sa.Uuid, key, nullable=False, **given)  # type: ignore[arg-type]


def _at(name: str, *, nullable: bool = False) -> sa.Column[object]:
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    op.create_table(
        "metadata_rule",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("rule_key", sa.Uuid, nullable=False),
        _key("library_id", "library.id"),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("folder", sa.Text, nullable=True),
        sa.Column("settings", postgresql.JSONB, nullable=False),
        _at("decided_at"),
        _at("revoked_at", nullable=True),
        sa.Column("revoke_reason", sa.String(32), nullable=True),
        _at("last_changed_at", nullable=True),
        _check("metadata_rule", "name_is_not_blank", "btrim(name) <> ''"),
        _check(
            "metadata_rule",
            "kind_is_known",
            "kind IN ('accept_album', 'accept_match', 'keep_value')",
        ),
        _check(
            "metadata_rule",
            "revoke_reason_is_known",
            "revoke_reason IN ('owner_revoked', 'replaced')",
        ),
        _check(
            "metadata_rule",
            "revocation_paired",
            "(revoked_at IS NULL) = (revoke_reason IS NULL)",
        ),
    )
    active = sa.text("revoked_at IS NULL")
    op.create_index(
        "uq_metadata_rule_key_active",
        "metadata_rule",
        ["rule_key"],
        unique=True,
        postgresql_where=active,
    )
    op.create_index(
        "uq_metadata_rule_name_active",
        "metadata_rule",
        ["library_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=active,
    )
    op.create_index("ix_metadata_rule_library_id", "metadata_rule", ["library_id"])

    op.create_table(
        "metadata_rule_answer",
        _key("file_id", "file.id", primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        _key("library_id", "library.id"),
        _key("rule_id", "metadata_rule.id"),
        _key("revision_id", "file_revision.id"),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("recording_id", sa.Uuid, nullable=False),
        sa.Column("release_id", sa.Uuid, nullable=True),
        sa.Column("fields", postgresql.JSONB, nullable=False),
        sa.Column("snapshot", postgresql.JSONB, nullable=False),
        _at("created_at"),
        _check("metadata_rule_answer", "kind_is_known", "kind IN ('album', 'match')"),
    )
    for column in ("library_id", "rule_id", "revision_id"):
        op.create_index(f"ix_metadata_rule_answer_{column}", "metadata_rule_answer", [column])

    op.create_table(
        "metadata_manual_search",
        sa.Column("id", sa.Uuid, primary_key=True),
        _key("library_id", "library.id"),
        _key("file_id", "file.id"),
        sa.Column("revision_id", sa.Uuid, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("artist", sa.Text, nullable=True),
        sa.Column("title", sa.Text, nullable=True),
        sa.Column("recording_id", sa.Uuid, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column(
            "candidates", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        _at("requested_at"),
        _at("answered_at", nullable=True),
        _check("metadata_manual_search", "kind_is_known", "kind IN ('recording', 'words')"),
        _check(
            "metadata_manual_search",
            "status_is_known",
            "status IN ('done', 'failed', 'stopped', 'waiting')",
        ),
    )
    op.create_index(
        "uq_metadata_manual_search_waiting",
        "metadata_manual_search",
        ["file_id"],
        unique=True,
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index(
        "ix_metadata_manual_search_library_id", "metadata_manual_search", ["library_id", "status"]
    )
    op.create_index(
        "ix_metadata_manual_search_file_id",
        "metadata_manual_search",
        ["file_id", "requested_at"],
    )

    op.add_column("metadata_candidate", sa.Column("compared", postgresql.JSONB, nullable=True))
    op.add_column(
        "metadata_accept_preview_item", sa.Column("strength", sa.String(8), nullable=True)
    )
    op.add_column(
        "metadata_accept_preview_item",
        sa.Column("offered", postgresql.JSONB, nullable=True),
    )
    op.add_column(
        "metadata_accept_preview_item",
        sa.Column("left_out", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    # SQL written without a database cannot read the rows; a later lookup fills them.
    if not context.is_offline_mode():
        _fill_compared()


def _normalised(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", stripped).split()).casefold()


def _letter_marks(value: str) -> list[str]:
    kept: list[str] = []
    base = ""
    for char in unicodedata.normalize("NFKD", value):
        if not unicodedata.combining(char):
            base = char
        elif not unicodedata.name(base or " ", "").startswith("LATIN"):
            kept.append(base.casefold() + char)
    return kept


def _compared(present: str | None, offered: str) -> str:
    """How a lookup compares a tag, as it did when this was written."""
    value = (present or "").strip()
    if not value:
        return "blank"
    if value == offered:
        return "same"
    form = _normalised(value)
    same = form == _normalised(offered) and _letter_marks(value) == _letter_marks(offered)
    return "spelling" if form and same else "different"


def _fill_compared() -> None:
    connection = op.get_bind()
    select = sa.text(
        "SELECT c.id, c.title, c.artist_credit, r.observed_artist, r.observed_title "
        "FROM metadata_candidate c JOIN metadata_result r ON r.file_id = c.file_id "
        "WHERE c.verdict = 'holds_up' AND c.id > :after ORDER BY c.id LIMIT :batch"
    )
    update = sa.text(
        "UPDATE metadata_candidate SET compared = :compared WHERE id = :id"
    ).bindparams(sa.bindparam("compared", type_=postgresql.JSONB))
    after = UUID(int=0)
    while rows := connection.execute(select, {"after": after, "batch": _BATCH}).all():
        connection.execute(
            update,
            [
                {
                    "id": row.id,
                    "compared": {
                        "artist": _compared(
                            row.observed_artist,
                            "".join(p["name"] + p["joinphrase"] for p in row.artist_credit),
                        ),
                        "title": _compared(row.observed_title, row.title or ""),
                    },
                }
                for row in rows
            ],
        )
        after = rows[-1].id


def downgrade() -> None:
    op.drop_column("metadata_accept_preview_item", "left_out")
    op.drop_column("metadata_accept_preview_item", "offered")
    op.drop_column("metadata_accept_preview_item", "strength")
    op.drop_column("metadata_candidate", "compared")
    op.drop_table("metadata_manual_search")
    op.drop_table("metadata_rule_answer")
    op.drop_table("metadata_rule")
