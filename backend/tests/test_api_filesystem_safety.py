"""No API endpoint mutates the filesystem.

This was asserted by inspection only: there was no such endpoint, but nothing
failed if one was added. The real protection is the read-only mount, which the
Compose tests and the smoke gate check from the outside. These tests are the
inside view, so that a change which *tries* is stopped in review rather than by
the kernel in production, and so that a mutating route cannot be added without
someone saying in a diff what it does.

Two complementary checks, because each alone has a hole:

* a **route inventory** of every state-changing endpoint, each with the reason it
  is safe. A new one fails until it is classified, as the authentication test does
  for public routes;
* a **static scan** of the API package for calls that write, delete, rename or
  create anything on disk. It looks at the code that serves requests, not at the
  routes, so it also catches a helper reached from an existing endpoint.

The scan is deliberately blunt. A false positive costs a reviewer a minute; a false
negative is a handler that touches the owner's library.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from tests.route_inventory import declared_operations
from trackledger.api.app import API_PREFIX, create_app
from trackledger.config import load_settings

if TYPE_CHECKING:
    from trackledger.config import Settings

#: Every state-changing route, with what it changes. Each of these changes
#: database rows or a cookie and nothing else. Adding a route here is a claim a
#: reviewer is asked to check.
MUTATING_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/auth/login"): "sets a session cookie",
    ("POST", "/auth/logout"): "clears a session cookie",
    ("POST", "/system/jobs/synthetic"): "enqueues a job that sleeps and touches no file",
    ("POST", "/jobs/{job_id}/cancel"): "job state",
    ("POST", "/jobs/{job_id}/retry"): "enqueues a new job row; the worker acts later",
    ("POST", "/catalogue/selection"): "freezes a list of ids in the database",
    ("POST", "/catalogue/scans"): "enqueues a scan job (the scan only reads the library)",
    ("POST", "/analysis/runs"): "enqueues an analysis job",
    ("POST", "/analysis/runs/{run_id}/cancel"): "job state",
    ("POST", "/simulations"): "enqueues a simulation job; database only",
    ("POST", "/simulations/{run_id}/cancel"): "job state; database only",
    ("POST", "/actions/{action_id}/decision"): "records the owner's decision; database only",
    ("POST", "/actions/{action_id}/decision/revoke"): "database row",
    ("POST", "/actions/decisions/previews"): "stores a frozen selection in the database",
    ("POST", "/actions/decisions/previews/{preview_id}/confirm"): "database rows",
    ("POST", "/naming/check"): "read-only computation",
    ("POST", "/audio/measurements"): "enqueues a measuring job; the worker reads audio only",
    ("PUT", "/naming/template"): "appends a rule-set version; database only",
    ("PUT", "/metadata/credit-format"): "appends a rule-set version; database only",
    ("POST", "/naming/previews"): "stores projected paths in the database; renames nothing",
    ("POST", "/naming/previews/{preview_id}/plan"): (
        "enqueues a job that writes proposals to the database; renames nothing"
    ),
    ("POST", "/batches"): "freezes approved operations into database rows",
    ("POST", "/batches/{batch_id}/confirm"): "records the owner's confirmation; starts nothing",
    ("POST", "/batches/{batch_id}/discard"): "database row",
    ("POST", "/batches/{batch_id}/withdraw"): "database row",
    ("POST", "/duplicates/group/decisions"): "records the owner's intent; writes nothing to files",
    ("POST", "/duplicates/decisions/{decision_id}/revoke"): "database row",
    ("POST", "/duplicates/pairs/{edge_id}/decision"): "database row",
    ("POST", "/duplicates/selection"): "freezes a list of ids in the database",
    ("POST", "/duplicates/bulk/accept-keepers"): "records intent only",
    ("POST", "/duplicates/inheritance/{suggestion_id}"): "records intent only; no tag writer",
    ("POST", "/duplicates/declined/revoke"): "database rows",
    ("POST", "/duplicates/keeper-batches"): "database rows",
    ("POST", "/duplicates/keeper-batches/{batch_id}"): "database rows",
    ("POST", "/duplicates/recording-rules/preview"): "read-only computation",
    ("POST", "/duplicates/recording-rules/verify"): "read-only computation",
    ("PUT", "/duplicates/recording-rules"): "saves the owner's rules to the database",
    ("PUT", "/metadata/providers/{provider}"): "records the owner's consent; database only",
    ("POST", "/metadata/lookups/preview"): "read-only computation",
    ("POST", "/metadata/lookups"): "enqueues a lookup job; reads the database, asks a provider",
    ("POST", "/metadata/files/{file_id}/answers"): "records the owner's answer; database only",
    ("POST", "/metadata/files/{file_id}/answers/{answer_id}/undo"): "withdraws an answer",
    ("POST", "/metadata/files/{file_id}/answers/{answer_id}/still-right"): "repeats an answer",
    ("POST", "/metadata/accept-previews"): "stores a preview; database only",
    ("POST", "/metadata/accept-previews/{preview_id}/confirm"): "records answers; database only",
    ("POST", "/metadata/accept-previews/{preview_id}/leave-out"): "marks a preview; database only",
    ("POST", "/metadata/files/{file_id}/searches"): "queues a search; database only",
    ("POST", "/metadata/rules/preview"): "counts what a rule would do; writes nothing",
    ("POST", "/metadata/rules"): "stores a rule; database only",
    ("PUT", "/metadata/rules/{rule_key}"): "stores a rule's new version; database only",
    ("POST", "/metadata/rules/{rule_key}/revoke"): "ends a rule; database only",
    ("POST", "/metadata/artists/{provider}/{artist_id}/preview"): (
        "counts what a chosen name would cover; writes nothing"
    ),
    ("POST", "/metadata/artists/{provider}/{artist_id}/mapping"): (
        "records the name the owner chose for an artist"
    ),
    ("POST", "/metadata/artists/{provider}/{artist_id}/mapping/{mapping_id}/undo"): (
        "withdraws a chosen name"
    ),
    ("PUT", "/workspace/stages/{stage}/skip"): "records a skipped stage; database only",
}

_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}

_API_PACKAGE = Path(__file__).resolve().parents[1] / "trackledger" / "api"

#: Method names that change something on disk, whichever object they are called on.
_MUTATING_ATTRIBUTES = frozenset(
    {
        "write_text",
        "write_bytes",
        "unlink",
        "rmdir",
        "mkdir",
        "touch",
        "rename",
        "symlink_to",
        "hardlink_to",
        "chmod",
        "truncate",
        "makedirs",
        "removedirs",
        "rmtree",
        "copyfile",
        "copy2",
        "copytree",
        "move",
        "utime",
        "chown",
        "mkfifo",
    }
)

#: ``os.remove`` and friends, which are mutations whatever they are called on.
_MUTATING_OS_ATTRIBUTES = frozenset({"remove", "replace"})


def _settings() -> Settings:
    return load_settings(
        _env_file=None,
        DB_PASSWORD="unused-no-connection-is-made",
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD="a-sufficiently-long-test-password",
    )


def _actual_state_changing_routes() -> set[tuple[str, str]]:
    """From the OpenAPI schema, not ``app.routes``: see ``test_auth._declared_operations``.

    Under FastAPI 0.165 the routers added with ``include_router`` are opaque
    objects in ``app.routes``, so walking it would see only the handful of routes
    declared on the application itself and report every other state-changing
    endpoint as stale.
    """
    engine = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none", poolclass=NullPool)
    app = create_app(_settings(), engine=engine)
    return {
        (method, path.removeprefix(API_PREFIX))
        for method, path in declared_operations(app)
        if method in _STATE_CHANGING
    }


class TestRouteInventory:
    def test_every_state_changing_route_is_classified(self) -> None:
        unclassified = _actual_state_changing_routes() - set(MUTATING_ROUTES)
        assert not unclassified, (
            "A state-changing endpoint exists that is not in MUTATING_ROUTES. Check that it "
            "changes database state or a cookie and nothing on disk, then add it with the "
            f"reason: {sorted(unclassified)}"
        )

    def test_the_inventory_has_no_stale_entries(self) -> None:
        """A stale entry would let a removed route be quietly re-added unreviewed."""
        stale = set(MUTATING_ROUTES) - _actual_state_changing_routes()
        assert not stale, f"MUTATING_ROUTES lists routes that no longer exist: {sorted(stale)}"

    def test_no_endpoint_uses_a_verb_that_implies_deleting_or_patching_files(self) -> None:
        """The API has no DELETE or PATCH at all; the first one deserves a conversation."""
        verbs = {method for method, _path in _actual_state_changing_routes()}
        assert not verbs & {"DELETE", "PATCH"}, sorted(verbs & {"DELETE", "PATCH"})


def _mutations_in(source: str, filename: str) -> list[str]:
    """Calls in ``source`` that write, delete, rename or create anything on disk."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source, filename)):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        where = f"{filename}:{node.lineno}"

        if isinstance(function, ast.Name) and function.id == "open":
            mode = _open_mode(node)
            if mode is not None and set(mode) & set("wax+"):
                found.append(f"{where} open(..., {mode!r})")
        elif isinstance(function, ast.Attribute):
            if function.attr in _MUTATING_ATTRIBUTES:
                found.append(f"{where} .{function.attr}(...)")
            elif (
                function.attr in _MUTATING_OS_ATTRIBUTES
                and isinstance(function.value, ast.Name)
                and function.value.id == "os"
            ):
                found.append(f"{where} os.{function.attr}(...)")
            elif function.attr == "open":
                mode = _open_mode(node, positional=0)
                if mode is not None and set(mode) & set("wax+"):
                    found.append(f"{where} .open({mode!r})")
    return found


def _open_mode(call: ast.Call, *, positional: int = 1) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            return str(keyword.value.value)
    if len(call.args) > positional:
        argument = call.args[positional]
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            return argument.value
    return None


class TestStaticScan:
    def test_the_api_package_is_where_we_think_it_is(self) -> None:
        """Guards the scan below against passing because it looked at nothing."""
        modules = sorted(path.name for path in _API_PACKAGE.glob("*.py"))
        assert "app.py" in modules
        assert "media_routes.py" in modules
        assert len(modules) >= 8

    def test_no_api_module_writes_deletes_or_renames_anything_on_disk(self) -> None:
        offences: list[str] = []
        for path in sorted(_API_PACKAGE.rglob("*.py")):
            offences.extend(_mutations_in(path.read_text(encoding="utf-8"), path.name))
        assert not offences, (
            "The API must never change the filesystem; the library is mounted read-only and "
            f"workers own every write. Found: {offences}"
        )

    def test_the_scan_notices_what_it_is_looking_for(self) -> None:
        """A scan that cannot fail is not a test. Prove it flags each kind of mutation."""
        bad = """
import os, shutil
from pathlib import Path

def handler(p: Path):
    open("x", "w")
    open("x", mode="ab")
    p.write_text("x")
    p.unlink()
    p.rename("y")
    p.mkdir()
    p.open("w")
    os.remove("x")
    shutil.rmtree("d")
    shutil.move("a", "b")
"""
        assert len(_mutations_in(bad, "bad.py")) == 10

    def test_the_scan_leaves_reading_alone(self) -> None:
        good = """
from pathlib import Path

def handler(p: Path):
    open("x")
    open("x", "rb")
    p.read_bytes()
    p.stat()
    p.open("rb")
    p.exists()
"""
        assert _mutations_in(good, "good.py") == []
