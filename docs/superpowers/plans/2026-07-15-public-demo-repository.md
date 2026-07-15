# Public Mem01Session Demo Repository Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish a secret-safe standalone FastAPI demo that installs the released `mem01session` dependency from PyPI.

**Architecture:** Keep the existing FastAPI application unchanged while replacing workspace-only installation instructions with an explicit PyPI-first path. The demo install then resolves its remaining dependencies without replacing the already satisfied released package. Add a distribution-contract test, validate the full package from a clean environment, then create and push a new public GitHub repository.

**Tech Stack:** Python 3.11+, FastAPI, OpenAI Agents SDK through `mem01session`, pytest, Ruff, mypy, Hatchling, Git, GitHub CLI

---

### Task 1: Define the public distribution contract

**Files:**
- Create: `tests/test_distribution_contract.py`
- Modify: `README.md`
- Modify: `pyproject.toml`

- [ ] Write tests asserting the compatible PyPI dependency, explicit PyPI-first setup, absence of sibling editable installs, and ignored private runtime state.
- [ ] Run `pytest tests/test_distribution_contract.py -q` and confirm it fails because the current README still uses sibling editable installs and the dependency floor is too broad.
- [ ] Update the README and dependency range with the minimal public-install changes.
- [ ] Run the focused test again and confirm it passes.

### Task 2: Validate the public package

**Files:**
- Verify: `mem01session_demo/`
- Verify: `tests/`
- Verify: `.env.example`
- Verify: `.gitignore`

- [ ] Run the full fake-only pytest suite.
- [ ] Run Ruff lint and format checks.
- [ ] Run strict mypy checking.
- [ ] Build the wheel and source distribution.
- [ ] Create a clean temporary virtual environment, install the released `mem01session` range, install the demo, and import the application.
- [ ] Inspect the built archive and prospective tracked files for secrets, generated state, local paths, and omitted package assets.

### Task 3: Publish the repository

**Files:**
- Create: `.git/` repository metadata

- [ ] Initialize `main` and inspect the complete staged-file list.
- [ ] Commit the verified public repository with a concise initial commit.
- [ ] Create `Solomon-mithra/mem01session-demo` as a public GitHub repository and push `main` with tracking.
- [ ] Verify the public URL, visibility, default branch, and remote commit.
