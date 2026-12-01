"""native FLAC and M4A format support

Revision ID: 0003
Revises: 0002
Created: 2026-12-01 14:20:00.000000

Additive throughout. No table is rewritten, no row is deleted, every new column
is nullable or defaulted, and nothing here reads a music file.

**The point of the backfill.** The owner's catalogue holds 43,502 MP3
observations. Release 0.2.5 adds `container`, `audio_codec`, `lossless` and
`bitrate_source` to `file_revision`, and a dashboard that filtered on those
would otherwise report the entire existing library as "unknown format" until
every file had been re-read — a full rehash of a 50,000-file library on a NAS,
to learn something already recorded.

It is already recorded. `file_revision.codec` holds `mp3-mpeg1-layer3` and
similar for every successfully parsed MP3, which is sufficient evidence to set
the new columns in SQL. The values written here are exactly what the MP3 reader
now produces, which is what allows `.mp3` to keep reader version `0.2.0`: a
migrated revision and a freshly read one are indistinguishable, so the scanner
has no reason to re-read either.

Rows whose `parse_status` is not `ok` are deliberately left NULL. Nothing was
successfully parsed, so no container was ever detected, and asserting one from
the file extension would be recording a guess as an observation.

**What this migration cannot do.** The owner's 1,702 FLAC and M4A files are
recorded as `state = 'unsupported'` with no revision at all — nothing was read,
so there is nothing to backfill. `kind` is set from their extension, which
makes them identifiable as "supported format, not yet analysed", and the next
owner-initiated incremental scan parses them. No migration reads a music file.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


#: Extensions classified as audio this release parses. Duplicated from the
#: application's format registry on purpose: a migration is history and must
#: keep working against code that has moved on, so it cannot import the
#: registry. A test asserts the two agree today.
_SUPPORTED = ("mp3", "flac", "m4a")

#: Audio inventoried but not parsed. Must agree with the registry's
#: unsupported-audio set; asserted by a test.
_UNSUPPORTED_AUDIO = (
    "wav",
    "wave",
    "wma",
    "aiff",
    "aif",
    "aifc",
    "ogg",
    "oga",
    "opus",
    "ape",
    "wv",
    "mpc",
    "dsf",
    "dff",
    "aac",
    "m4b",
    "m4p",
    "m4r",
    "mp4",
    "mp2",
    "mpa",
    "ac3",
    "au",
    "ra",
    "rm",
    "amr",
    "tta",
    "shn",
    "caf",
)

#: Sidecars and companions. Must agree with the registry's ancillary set;
#: asserted by a test.
_ANCILLARY = (
    "jpg",
    "jpeg",
    "png",
    "gif",
    "webp",
    "bmp",
    "tif",
    "tiff",
    "txt",
    "nfo",
    "cue",
    "m3u",
    "m3u8",
    "pls",
    "log",
    "sfv",
    "md5",
    "url",
    "pdf",
)


def _in_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    # -- file.kind ---------------------------------------------------------
    op.add_column(
        "file",
        sa.Column(
            "kind",
            sa.String(length=24),
            server_default=sa.text("'other'"),
            nullable=False,
            comment="What kind of file this is, by extension. See FileKind.",
        ),
    )

    # Classified from the extension, using the same anchored expression the
    # catalogue's format distribution already uses, so a dot in a *directory*
    # name is not mistaken for an extension: "Mixes.2019/track" has none.
    # Verified against PostgreSQL 16 in 0.2.4 (ADR-0013).
    #
    # Bound parameters rather than an interpolated IN list: these values are
    # module literals, but a migration that interpolates its own SQL is a
    # pattern worth not establishing. Anything matching nothing keeps the
    # 'other' default, so no ELSE branch is needed.
    bind = op.get_bind()
    classification = sa.text(
        """
        UPDATE file SET kind = :kind
         WHERE lower(substring(relative_path, '\\.([^./]+)$')) IN :suffixes
        """
    ).bindparams(sa.bindparam("suffixes", expanding=True))

    for kind, suffixes in (
        ("audio_supported", _SUPPORTED),
        ("audio_unsupported", _UNSUPPORTED_AUDIO),
        ("ancillary", _ANCILLARY),
    ):
        bind.execute(classification, {"kind": kind, "suffixes": list(suffixes)})

    # Added after the backfill: a CHECK on a column being populated would have
    # to be valid for 'other' first, and this way the constraint is proved
    # against the real data at the moment it is created.
    op.create_check_constraint(
        "kind_is_known",
        "file",
        "kind IN ('ancillary', 'audio_supported', 'audio_unsupported', 'other')",
    )
    op.create_index("ix_file_library_kind", "file", ["library_id", "kind"], unique=False)

    # -- file_revision: container, codec and quality classification --------
    op.add_column(
        "file_revision",
        sa.Column(
            "container",
            sa.String(length=16),
            nullable=True,
            comment="Detected container: mp3, flac or mp4. NULL when nothing was parsed.",
        ),
    )
    op.add_column(
        "file_revision",
        sa.Column(
            "audio_codec",
            sa.String(length=16),
            nullable=True,
            comment="Detected codec family: mp3, flac, aac or alac.",
        ),
    )
    op.add_column(
        "file_revision",
        sa.Column(
            "lossless",
            sa.Boolean(),
            nullable=True,
            comment="Whether the codec encodes without loss. NULL means unknown.",
        ),
    )
    op.add_column(
        "file_revision",
        sa.Column(
            "bit_depth",
            sa.Integer(),
            nullable=True,
            comment="Bits per sample, for lossless codecs where declared.",
        ),
    )
    op.add_column(
        "file_revision",
        sa.Column(
            "bitrate_source",
            sa.String(length=24),
            nullable=True,
            comment="How bitrate_bps was obtained, which decides what it compares with.",
        ),
    )

    # The backfill. Every successfully parsed MP3 already carries evidence of
    # its container in `codec`; these values are what readers/mp3.py produces
    # for the same file, so no MP3 needs re-reading.
    #
    # bit_depth stays NULL: MP3 is a lossy transform codec and has none.
    op.execute(
        """
        UPDATE file_revision
           SET container = 'mp3',
               audio_codec = 'mp3',
               lossless = false,
               bitrate_source = CASE WHEN bitrate_bps IS NOT NULL THEN 'frame_header' END
         WHERE parse_status = 'ok'
           AND codec LIKE 'mp3%'
        """
    )

    op.create_check_constraint(
        "container_is_known",
        "file_revision",
        "container IS NULL OR container IN ('flac', 'mp3', 'mp4')",
    )
    op.create_check_constraint(
        "audio_codec_is_known",
        "file_revision",
        "audio_codec IS NULL OR audio_codec IN ('aac', 'alac', 'flac', 'mp3')",
    )
    op.create_check_constraint(
        "bitrate_source_is_known",
        "file_revision",
        "bitrate_source IS NULL OR bitrate_source IN "
        "('container_header', 'frame_header', 'frame_sizes')",
    )
    op.create_check_constraint(
        "bit_depth_positive", "file_revision", "bit_depth IS NULL OR bit_depth > 0"
    )
    op.create_index(
        "ix_file_revision_container_codec",
        "file_revision",
        ["container", "audio_codec"],
        unique=False,
    )

    # -- file_artwork.source -----------------------------------------------
    op.add_column(
        "file_artwork",
        sa.Column(
            "source",
            sa.String(length=32),
            nullable=True,
            comment="Native structure the image came from: id3-apic, flac-picture, mp4-covr.",
        ),
    )
    # Every image in an existing catalogue came from an ID3 APIC frame, because
    # MP3 was the only format read before 0.2.5.
    op.execute("UPDATE file_artwork SET source = 'id3-apic' WHERE source IS NULL")

    # -- scan_run: counters that reconcile ---------------------------------
    for column, comment in (
        ("files_unsupported", "Inventoried without parsing, because the format is unsupported."),
        ("files_failed", "Files this run could not record. Excludes unreadable directories."),
        ("files_promoted", "Parsed first time because the format became supported."),
    ):
        op.add_column(
            "scan_run",
            sa.Column(
                column,
                sa.BigInteger(),
                server_default=sa.text("0"),
                nullable=False,
                comment=comment,
            ),
        )

    # Historic runs are left at 0 rather than back-computed. The counts were
    # never recorded, and deriving them now from the current catalogue would
    # describe today's state as though it had been that run's outcome.


def downgrade() -> None:
    op.drop_column("scan_run", "files_promoted")
    op.drop_column("scan_run", "files_failed")
    op.drop_column("scan_run", "files_unsupported")

    op.drop_column("file_artwork", "source")

    op.drop_index("ix_file_revision_container_codec", table_name="file_revision")
    op.drop_constraint("bit_depth_positive", "file_revision", type_="check")
    op.drop_constraint("bitrate_source_is_known", "file_revision", type_="check")
    op.drop_constraint("audio_codec_is_known", "file_revision", type_="check")
    op.drop_constraint("container_is_known", "file_revision", type_="check")
    op.drop_column("file_revision", "bitrate_source")
    op.drop_column("file_revision", "bit_depth")
    op.drop_column("file_revision", "lossless")
    op.drop_column("file_revision", "audio_codec")
    op.drop_column("file_revision", "container")

    op.drop_index("ix_file_library_kind", table_name="file")
    op.drop_constraint("kind_is_known", "file", type_="check")
    op.drop_column("file", "kind")
