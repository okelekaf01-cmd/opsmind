from __future__ import annotations

from src.utils.artifact_naming import ArtifactNamer


def test_artifact_names_are_unique_across_runs_and_operations() -> None:
    first_run = ArtifactNamer("run/a")
    second_run = ArtifactNamer("run-b")

    names = {
        first_run.token(),
        first_run.token(),
        second_run.token(),
    }

    assert len(names) == 3
    assert all("/" not in name and "\\" not in name for name in names)
    assert sum(name.startswith("run_a_") for name in names) == 2
    assert sum(name.startswith("run-b_") for name in names) == 1
