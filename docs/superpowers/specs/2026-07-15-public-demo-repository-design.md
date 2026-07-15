# Public Mem01Session Demo Repository Design

## Goal

Publish the existing FastAPI chat demonstration as a standalone public repository at
`Solomon-mithra/mem01session-demo`. Judges must use the released `mem01session` package from
PyPI rather than editable sibling checkouts.

## Repository boundary

The repository contains only the FastAPI demo, its packaged templates and static assets,
tests, safe example configuration, and documentation. The existing `mem01.site` website and
the older Next.js `mem01-chat` sidecar experiment remain unchanged and outside this
repository.

## Installation path

The primary setup installs `mem01session` from PyPI first, then installs the demo checkout
and its remaining dependencies:

```bash
python -m pip install "mem01session>=0.1.3,<0.2"
python -m pip install -e '.[dev]'
```

The second command keeps the already satisfied released package while installing FastAPI,
Uvicorn, and the demo's development dependencies. The demo's project metadata retains the
same compatible PyPI dependency, so a normal `pip install -e .` also resolves the released
package. The source imports `mem01session`
through its installed distribution; it has no sibling-repository path manipulation.

## Configuration and safety

The public repository includes `.env.example` with empty placeholders for
`OPENAI_API_KEY` and `DATABASE_URL`, plus documented optional model and embedding settings.
The real `.env`, generated SQLite/database manifests, virtual environment, caches, and
distribution artifacts remain ignored and untracked. A pre-publication scan checks tracked
content for secrets and local absolute paths.

## Validation

An automated distribution-contract test verifies the PyPI dependency range, public setup
commands, absence of sibling editable installs, and ignored runtime state. The full fake-only
test suite, Ruff, formatting, mypy, package build, and a clean-environment install/import
smoke must pass before the initial commit is pushed.

## Publication

Initialize the demo directory as a new Git repository on `main`, commit only the intended
public files, create the public GitHub repository, and push `main`. No pull request is needed
for the initial publication. Verify the public repository URL after the push.
