"""Least-privilege database roles.

``TECHNICAL_ARCHITECTURE.md`` §3 requires separate roles from release 0.2, and
[ADR-0004](../../../docs/adr/0004-single-database-role-in-0-1.md) deferred them
from 0.1 on the understanding that 0.2 would deliver them. This is that work.

Three roles:

``owner``   the role in ``DB_USER``. Owns the schema, runs migrations, and is
            the only role with DDL. Also bootstraps the other two.
``api``     reads everything; enqueues and cancels jobs. No DDL.
``worker``  reads and writes catalogue and operational tables. No DDL.

**Why this runs here rather than in a migration.** Granting privileges needs
passwords, and a migration is permanent history — a password in one would be
committed forever. It also has to be re-runnable so credentials can be rotated,
which migrations are not. So it runs as an idempotent step of
``trackledger migrate``, after the schema is in place.

**It must upgrade an existing database without data loss.** The owner's NAS runs
release 0.1 with a single role and real data in it. This creates roles that do
not exist, updates passwords that do, and grants against whatever tables are
present. It never drops anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import text

from trackledger.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection, Engine

    from trackledger.config import Settings

__all__ = ["ensure_roles", "verify_role_privileges"]

_logger = get_logger(__name__)

#: Tables the API may write to, and the operations it may perform. Everything
#: else is read-only to it.
#:
#: The line this draws is between **observations** and **decisions**. The API
#: never writes catalogue data — files, revisions, tags, artwork, assets, or any
#: of release 0.3's derived evidence. Those are observations of the library, the
#: workers make them, and an API that could rewrite them could rewrite the
#: record of what is actually on disk.
#:
#: What the API does write is the owner's own decisions, because they arrive
#: from a click and have to be saved while the owner is still looking at the
#: page. A review decision is not an observation of anything; it is what the
#: owner wants. Routing it through the job queue would add seconds of latency to
#: a checkbox for no security benefit, since the API is the only thing an
#: authenticated owner can reach anyway.
#:
#: ``keeper_recommendation`` is included for one narrow case: confirming a pair
#: equivalent creates a review group of two, and the keeper question for it is
#: answered immediately rather than at the next analysis run.
_API_WRITE_GRANTS: dict[str, str] = {
    "recording_policy": "INSERT, UPDATE",
    "keeper_batch": "INSERT, UPDATE",
    "keeper_batch_item": "INSERT",
    "file_peaks": "INSERT, UPDATE",
    "job": "INSERT, UPDATE",
    "job_event": "INSERT",
    # Release 0.3 — the owner's review decisions.
    "review_decision": "INSERT, UPDATE",
    "pair_decision": "INSERT, UPDATE",
    "inheritance_suggestion": "UPDATE",
    "declined_value": "INSERT, UPDATE (revoked_at, revoke_reason)",
    "keeper_recommendation": "INSERT, UPDATE",
    # Release 0.4.1 — decisions about proposals. ``action`` itself stays
    # read-only here (ADR-0033).
    "action_decision": "INSERT, UPDATE",
    "decision_preview": "INSERT, UPDATE",
    "decision_preview_item": "INSERT, UPDATE",
    # Execution batches (ADR-0045). By column, so a batch cannot be inserted
    # already confirmed and its hash cannot be changed.
    "batch": (
        "INSERT (id, library_id, operation_count, manifest_hash), "
        "UPDATE (confirmed_at, confirmed_by, closed_at)"
    ),
    "batch_action": "INSERT",
    # The owner's naming template is a new rule-set version (ADR-0049), and a
    # path preview is stored once and never changed (ADR-0051).
    "policy": "INSERT",
    "path_preview": "INSERT",
    "path_preview_item": "INSERT",
    "path_preview_clash": "INSERT",
    # The owner turns providers on and off and chooses what to look up
    # (ADR-0055). Results are written by the worker.
    "provider_consent": "INSERT, UPDATE",
    "metadata_lookup_item": "INSERT",
    # Answers about matches are the owner's decisions (ADR-0059).
    "metadata_decision": "INSERT, UPDATE (revoked_at, revoke_reason)",
    "metadata_accept_preview": "INSERT, UPDATE (eligible, applied, skipped, confirmed_at)",
    "metadata_accept_preview_item": "INSERT, UPDATE (skip_reason, left_out)",
    # Rules and searches by hand are the owner's requests; the worker writes what
    # they find (ADR-0080, ADR-0083).
    "metadata_rule": "INSERT, UPDATE (name, revoked_at, revoke_reason)",
    "metadata_manual_search": "INSERT, UPDATE (status, reason, answered_at)",
    # The names the owner chose for artists (ADR-0077).
    "artist_mapping": "INSERT, UPDATE (revoked_at, revoke_reason)",
    # Which clean-up stages the owner has skipped (ADR-0112).
    "workspace_skip": "INSERT, UPDATE (skipped, changed_at)",
}


def _quote_literal(value: str) -> str:
    """Quote a string for use as a SQL literal.

    Passwords cannot be bound as parameters in ``CREATE ROLE`` / ``ALTER ROLE``;
    PostgreSQL requires a literal there. Doubling embedded quotes is the correct
    escape, and the value comes from this deployment's own configuration rather
    than from user input — but it is escaped regardless, because a password
    containing a quote is entirely normal.
    """
    return "'" + value.replace("'", "''") + "'"


def _quote_identifier(value: str) -> str:
    """Quote an identifier. Role names come from configuration, not user input."""
    return '"' + value.replace('"', '""') + '"'


def _role_exists(connection: Connection, role: str) -> bool:
    return bool(
        connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
        ).scalar()
    )


def _ensure_role(connection: Connection, role: str, password: str) -> bool:
    """Create the role if absent, or update its password if present.

    Returns whether the role was created. Updating the password every run makes
    rotation a matter of changing the variable and redeploying.
    """
    ident = _quote_identifier(role)
    secret = _quote_literal(password)

    if _role_exists(connection, role):
        connection.execute(text(f"ALTER ROLE {ident} WITH LOGIN PASSWORD {secret}"))
        return False

    connection.execute(text(f"CREATE ROLE {ident} WITH LOGIN PASSWORD {secret}"))
    return True


def ensure_roles(engine: Engine, settings: Settings) -> dict[str, str]:
    """Create or update the runtime roles and their grants. Idempotent.

    Returns a summary of what happened to each role, for logging.

    Must be called with a connection holding the owner role, after the schema
    exists. Safe to call on every deployment.
    """
    api_user, api_password = settings.credentials_for("api")
    worker_user, worker_password = settings.credentials_for("worker")
    outcome: dict[str, str] = {}

    with engine.begin() as connection:
        # Ask the connection which database it is actually in, rather than
        # trusting settings.db_name. When DATABASE_URL is used as an override -
        # which ADR-0003 supports for an external PostgreSQL - db_name keeps its
        # default and does not describe the real connection, so GRANT CONNECT
        # would name a database that may not exist. Found by CI, where the test
        # database is not called "trackledger".
        database = str(connection.execute(text("SELECT current_database()")).scalar_one())

        for role, password in (
            (api_user, api_password.get_secret_value()),
            (worker_user, worker_password.get_secret_value()),
        ):
            created = _ensure_role(connection, role, password)
            outcome[role] = "created" if created else "password updated"

        for role in (api_user, worker_user):
            ident = _quote_identifier(role)
            connection.execute(
                text(f"GRANT CONNECT ON DATABASE {_quote_identifier(database)} TO {ident}")
            )
            connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {ident}"))
            # No DDL. This is the whole point of the separation: neither runtime
            # role may create or drop anything, so a compromised API or worker
            # cannot alter the schema.
            connection.execute(text(f"REVOKE CREATE ON SCHEMA public FROM {ident}"))

        api_ident = _quote_identifier(api_user)
        worker_ident = _quote_identifier(worker_user)

        # --- API: read everything, write only the job queue -----------------
        connection.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {api_ident}"))
        connection.execute(
            text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {api_ident}")
        )
        for table, operations in _API_WRITE_GRANTS.items():
            if _table_exists(connection, table):
                connection.execute(
                    text(f"GRANT {operations} ON {_quote_identifier(table)} TO {api_ident}")
                )

        # --- Worker: read and write data, but never schema ------------------
        connection.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                f"TO {worker_ident}"
            )
        )
        connection.execute(
            text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {worker_ident}")
        )
        # Rule-set versions are append-only, and the worker never appends one
        # (ADR-0030, ADR-0049). After the blanket grant, and on every run, because the
        # default privileges below grant it again.
        if _table_exists(connection, "policy"):
            connection.execute(text(f"REVOKE INSERT, UPDATE, DELETE ON policy FROM {worker_ident}"))
        # Only the owner's request confirms a batch (ADR-0045). The worker keeps
        # DELETE on batch to prune discarded drafts.
        if _table_exists(connection, "batch"):
            connection.execute(text(f"REVOKE INSERT, UPDATE ON batch FROM {worker_ident}"))
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON batch_action FROM {worker_ident}")
            )

        # Only the owner consents to a provider being contacted (ADR-0055).
        if _table_exists(connection, "provider_consent"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON provider_consent FROM {worker_ident}")
            )

        # Only the owner declines a value or takes it back (ADR-0092).
        if _table_exists(connection, "declined_value"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON declined_value FROM {worker_ident}")
            )

        # Answers are the owner's alone. The worker keeps DELETE on previews to
        # prune expired ones.
        if _table_exists(connection, "metadata_decision"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON metadata_decision FROM {worker_ident}")
            )
            connection.execute(
                text(
                    "REVOKE INSERT, UPDATE ON metadata_accept_preview, "
                    f"metadata_accept_preview_item FROM {worker_ident}"
                )
            )

        # Only the owner makes a rule or asks for a search by hand.
        if _table_exists(connection, "metadata_rule"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON metadata_rule FROM {worker_ident}")
            )
            connection.execute(
                text(f"GRANT UPDATE (last_changed_at) ON metadata_rule TO {worker_ident}")
            )
            connection.execute(text(f"REVOKE INSERT ON metadata_manual_search FROM {worker_ident}"))

        if _table_exists(connection, "artist_mapping"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON artist_mapping FROM {worker_ident}")
            )

        # Only the owner skips a stage (ADR-0112).
        if _table_exists(connection, "workspace_skip"):
            connection.execute(
                text(f"REVOKE INSERT, UPDATE, DELETE ON workspace_skip FROM {worker_ident}")
            )

        # --- Future tables --------------------------------------------------
        # Without default privileges, the next migration's tables would be
        # invisible to both roles and the application would fail at runtime with
        # a permission error on a table that exists. This is the single most
        # common way role separation breaks months after it is set up.
        connection.execute(
            text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {api_ident}")
        )
        connection.execute(
            text(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                f"GRANT USAGE, SELECT ON SEQUENCES TO {api_ident}"
            )
        )
        connection.execute(
            text(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {worker_ident}"
            )
        )
        connection.execute(
            text(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                f"GRANT USAGE, SELECT ON SEQUENCES TO {worker_ident}"
            )
        )

    _logger.info("database_roles_ensured", roles=outcome)
    return outcome


def _table_exists(connection: Connection, table: str) -> bool:
    return bool(
        connection.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :table"
            ),
            {"table": table},
        ).scalar()
    )


def verify_role_privileges(engine: Engine, role: str) -> dict[str, bool]:
    """Report what ``role`` can actually do. For diagnostics and tests.

    Asks PostgreSQL rather than inferring from the grants issued, so it reflects
    the privileges in force rather than the ones intended.
    """
    with engine.connect() as connection:
        return {
            "can_create_in_public": bool(
                connection.execute(
                    text("SELECT has_schema_privilege(:role, 'public', 'CREATE')"),
                    {"role": role},
                ).scalar()
            ),
            "can_select_job": bool(
                connection.execute(
                    text("SELECT has_table_privilege(:role, 'job', 'SELECT')"), {"role": role}
                ).scalar()
            ),
            "can_insert_job": bool(
                connection.execute(
                    text("SELECT has_table_privilege(:role, 'job', 'INSERT')"), {"role": role}
                ).scalar()
            ),
        }
