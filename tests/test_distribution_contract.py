import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_public_demo_installs_released_mem01session() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    dependencies = project["project"]["dependencies"]
    readme = (ROOT / "README.md").read_text()

    assert "mem01session>=0.1.3,<0.2" in dependencies
    assert 'python -m pip install "mem01session>=0.1.3,<0.2"' in readme
    assert "python -m pip install -e '.[dev]'" in readme
    assert "../mem01" not in readme
    assert "sibling packages" not in readme


def test_private_runtime_state_is_ignored() -> None:
    ignored = set((ROOT / ".gitignore").read_text().splitlines())

    assert {".env", ".venv/", "dist/", "data/*.json", "data/*.db*"} <= ignored


def test_public_demo_has_an_open_source_license() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    license_text = (ROOT / "LICENSE").read_text()

    assert project["project"]["license"] == "MIT"
    assert "LICENSE" in project["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert "MIT License" in license_text
    assert "Copyright (c) 2026" in license_text
