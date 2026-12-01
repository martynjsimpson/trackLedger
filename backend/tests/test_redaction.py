"""Tests for secret redaction.

This module is load-bearing for a requirement the specifications state twice
(``PRD.md`` §7, ``TECHNICAL_ARCHITECTURE.md`` §11): credentials must never reach
logs. The tests therefore cover the awkward cases rather than only the happy
path — percent-encoded forms, overlapping secrets, and URLs that contain a colon
but no credentials at all.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest

from trackledger.redaction import (
    PLACEHOLDER,
    clear_secrets,
    redact,
    redact_url,
    register_secret,
    registered_secret_count,
)


class TestRedactUrl:
    """Structural redaction of credentials in URL userinfo."""

    def test_removes_password_from_dsn(self) -> None:
        url = "postgresql+psycopg://trackledger:s3cr3tvalue@db:5432/trackledger"
        result = redact_url(url)
        assert "s3cr3tvalue" not in result
        assert result == f"postgresql+psycopg://trackledger:{PLACEHOLDER}@db:5432/trackledger"

    def test_works_without_the_password_being_registered(self) -> None:
        """The whole point: a DSN is scrubbed even if nothing registered it.

        This is the realistic leak path. A driver error embedding the connection
        URL can carry a password this process never put in the registry, such as
        one from a DATABASE_URL override.
        """
        assert registered_secret_count() == 0
        assert "never-registered" not in redact_url(
            "postgresql://user:never-registered@host:5432/db"
        )

    def test_preserves_url_without_credentials(self) -> None:
        """A host:port URL has a colon but no userinfo, and must survive intact."""
        for url in (
            "postgresql://db:5432/trackledger",
            "http://api:8000/api/v1/health",
            "https://example.com/path?query=1",
        ):
            assert redact_url(url) == url

    def test_redacts_short_passwords(self) -> None:
        """Length limits apply to literal registration, never to URL userinfo."""
        assert "ab" not in redact_url("postgresql://u:ab@db:5432/trackledger")

    @pytest.mark.parametrize(
        "password",
        ["p@ssword", "pass/word", "with%20encoded", "sym+bo=ls", "trailing-"],
    )
    def test_redacts_awkward_passwords(self, password: str) -> None:
        encoded = quote(password, safe="")
        result = redact_url(f"postgresql+psycopg://user:{encoded}@db:5432/trackledger")
        assert encoded not in result
        assert PLACEHOLDER in result


class TestRegisterSecret:
    """Known-value redaction."""

    def test_redacts_a_registered_value_anywhere(self) -> None:
        register_secret("my-secret-password")
        assert "my-secret-password" not in redact(
            "connection refused for user using my-secret-password at db"
        )

    def test_registers_the_percent_encoded_form_too(self) -> None:
        """A password reaches the DSN encoded, so both forms must be covered."""
        register_secret("p@ss/word")
        assert "p%40ss%2Fword" not in redact("dsn contains p%40ss%2Fword somewhere")

    def test_ignores_empty_and_none(self) -> None:
        register_secret(None)
        register_secret("")
        assert registered_secret_count() == 0

    def test_does_not_register_very_short_values(self) -> None:
        """A two-character secret would mangle unrelated output."""
        register_secret("ab")
        assert registered_secret_count() == 0
        assert redact("a sentence about ab and other things") == (
            "a sentence about ab and other things"
        )

    def test_is_idempotent(self) -> None:
        register_secret("repeated-value")
        first = registered_secret_count()
        register_secret("repeated-value")
        assert registered_secret_count() == first

    def test_replaces_longer_secrets_first(self) -> None:
        """Overlapping secrets must not leave a partial value behind.

        With "secret" registered alongside "secretpassword", replacing the
        shorter one first would turn the longer into "***password", leaking the
        remainder.
        """
        register_secret("secret")
        register_secret("secretpassword")
        result = redact("value is secretpassword here")
        assert "password" not in result
        assert result == f"value is {PLACEHOLDER} here"

    def test_clear_secrets_forgets_everything(self) -> None:
        register_secret("forget-me-please")
        assert registered_secret_count() > 0
        clear_secrets()
        assert registered_secret_count() == 0
        assert "forget-me-please" in redact("forget-me-please")


class TestRedact:
    """Both layers combined."""

    def test_applies_both_layers(self) -> None:
        register_secret("literal-secret-value")
        text = "failed: postgresql://u:url-password@db:5432/x while holding literal-secret-value"
        result = redact(text)
        assert "url-password" not in result
        assert "literal-secret-value" not in result

    def test_leaves_innocent_text_unchanged(self) -> None:
        assert redact("migration 0001 applied in 12ms") == "migration 0001 applied in 12ms"
