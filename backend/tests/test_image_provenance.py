"""Images carry the version and revision they were built from.

``TECHNICAL_ARCHITECTURE.md`` §3.1 requires the web and backend images to be the
same release, and the Settings page compares what each reports. The labels are how
an operator on the NAS tells which release a running container is without trusting
a tag, and they are easy to get silently wrong: a Dockerfile ``ARG`` declared
before ``FROM`` is not visible inside a build stage, so a ``LABEL`` that refers to
it is written empty and nothing fails.

These read the Dockerfiles and the release workflow as text. What they cannot show
is a built image's metadata, which only ``docker image inspect`` can; the release
workflow does that after building, and this is the check that fails earlier and
without Docker.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILES = {
    "backend": REPO_ROOT / "backend" / "Dockerfile",
    "web": REPO_ROOT / "frontend" / "Dockerfile",
}
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"

VERSION_ARG = "TRACKLEDGER_VERSION"
REVISION_ARG = "TRACKLEDGER_BUILD_SHA"


def _final_stage(dockerfile: Path) -> list[str]:
    """The instructions after the last ``FROM``: the stage that becomes the image."""
    lines = dockerfile.read_text().splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r"\s*FROM\s", line, re.IGNORECASE)]
    assert starts, f"{dockerfile} has no FROM"
    return lines[starts[-1] :]


@pytest.mark.parametrize("image", sorted(DOCKERFILES))
class TestFinalStageLabels:
    def test_the_arguments_are_declared_inside_the_stage_that_uses_them(self, image: str) -> None:
        stage = "\n".join(_final_stage(DOCKERFILES[image]))
        for argument in (VERSION_ARG, REVISION_ARG):
            assert re.search(rf"^\s*ARG\s+{argument}\b", stage, re.MULTILINE), (
                f"{image}: ARG {argument} is not declared in the final stage, so the label "
                "that refers to it would be written empty"
            )

    def test_the_labels_are_built_from_those_arguments(self, image: str) -> None:
        stage = "\n".join(_final_stage(DOCKERFILES[image]))
        assert re.search(rf'org\.opencontainers\.image\.version="\$\{{{VERSION_ARG}\}}"', stage), (
            f"{image}: version label is not taken from {VERSION_ARG}"
        )
        assert re.search(
            rf'org\.opencontainers\.image\.revision="\$\{{{REVISION_ARG}\}}"', stage
        ), f"{image}: revision label is not taken from {REVISION_ARG}"

    def test_the_arguments_are_declared_before_the_label_that_reads_them(self, image: str) -> None:
        stage = "\n".join(_final_stage(DOCKERFILES[image]))
        label = stage.index("org.opencontainers.image.version")
        for argument in (VERSION_ARG, REVISION_ARG):
            declared = re.search(rf"^\s*ARG\s+{argument}\b", stage, re.MULTILINE)
            assert declared is not None
            assert declared.start() < label, f"{image}: ARG {argument} comes after the LABEL"


class TestReleaseWorkflowSuppliesThem:
    def test_both_images_are_built_with_the_version_and_the_commit(self) -> None:
        text = RELEASE_WORKFLOW.read_text()
        lines = text.splitlines()
        blocks = [
            "\n".join(lines[i + 1 : i + 3])
            for i, line in enumerate(lines)
            if line.strip().startswith("build-args:")
        ]
        assert len(blocks) >= 2, "expected a build-args block for each image"
        for block in blocks:
            assert f"{VERSION_ARG}=" in block
            assert f"{REVISION_ARG}=" in block

    def test_the_published_images_are_inspected_for_their_labels_afterwards(self) -> None:
        """The check this file cannot make: what the built image actually says."""
        text = RELEASE_WORKFLOW.read_text()
        assert "docker image inspect" in text
