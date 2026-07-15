# Mem01Session Demo

**Three conversations. Three SQLite histories. One remembered user.**

[Project page](https://mem01.site/mem01session/) ·
[Mem01Session source](https://github.com/Solomon-mithra/mem01session) ·
[PyPI package](https://pypi.org/project/mem01session/)

This demo imports the released `mem01session` distribution from PyPI. It does
not require a sibling engine checkout or memory sidecar.

This small FastAPI application lets an OpenAI Agents SDK developer see the
"third option" for agent memory:

- Start every chat fresh and the agent forgets the user.
- Reuse one session and raw conversation history keeps accumulating.
- Use Mem01Session and each chat stays separate while useful user facts carry forward.

The guided proof records New York City and a $2,400 monthly rent in Chat 1,
records a move to San Francisco in Chat 2, then opens an empty Chat 3. Ask
`Where do I live now, and what was my earlier monthly rent?` to observe durable
memory arrive without either earlier raw chat being copied into Chat 3.

Every assistant reply shows a tiny, muted `Answered in …` line. That duration is
the answer-ready time: it starts immediately before the Agents SDK Runner call
and stops when the answer succeeds. It excludes lazy runtime setup and the
post-answer lifecycle refresh. The interface then shows `Updating memory…`
while it crosses the same-user consistency barrier and refreshes the inspector.

## Architecture

```text
FastAPI demo
  -> OpenAI Agents SDK Runner
       -> Mem01Session
            -> SQLite: current chat
            -> embedded mem01 + Postgres/pgvector: durable user beliefs
```

There is no React application, frontend build, memory sidecar, extra service,
or hidden HTTP hop. Jinja2 renders the shell; one CSS file and one small vanilla
JavaScript controller provide the UI.

## Run locally

Python 3.11 or newer and a Postgres database with pgvector are required.
Clone the standalone demo, create an isolated environment, and install the
released Mem01Session package from PyPI before installing the demo application:

```bash
git clone https://github.com/Solomon-mithra/mem01session-demo.git
cd mem01session-demo
python -m venv .venv
source .venv/bin/activate
python -m pip install "mem01session>=0.1.3,<0.2"
python -m pip install -e '.[dev]'
cp .env.example .env
python -m uvicorn mem01session_demo.app:app --reload
```

The first install is the live `mem01session` distribution from PyPI. The second
installs this repository's FastAPI demo and remaining dependencies; because the
released package already satisfies the declared range, no local engine or
Mem01Session checkout is used.

If this checkout's virtual environment is already installed, the shortest
command does not require activation:

```bash
cd mem01session-demo
.venv/bin/python -m uvicorn mem01session_demo.app:app --reload
```

Start the demo from the cloned `mem01session-demo` directory: the working
directory controls where the local `.env` and `data/` files are stored.

Open <http://127.0.0.1:8000>. You may fill the required values in `.env`, or
enter them in the local Settings dialog:

```dotenv
OPENAI_API_KEY=
DATABASE_URL=
MEM01_LLM_MODEL=gpt-5.6-sol
MEM01_EMBEDDING_MODEL=text-embedding-3-small
MEM01_EMBEDDING_DIM=1536
```

The working directory is the writable runtime root: `.env`, `data/demo.json`,
and `data/conversations.db` are created beneath the directory where Uvicorn is
started. This remains true when the package is installed into a virtualenv or
site-packages; package templates and static assets stay read-only inside the
installed package. Start Uvicorn from the directory where you want local demo
state to live.

`OPENAI_API_KEY` and `DATABASE_URL` are required. The other values are optional
defaults. Both required fields are plain text on this trusted local page so you can
verify what you pasted. After a reload, existing required values are represented only
as Configured/Missing; they are never returned to the browser. The local settings
endpoint writes only
allowlisted values to this project's fixed, gitignored `.env` file with owner-only
permissions. It is designed for a trusted local workstation, not a public server.

The ordinary startup status request reads configuration and SQLite only, so Settings
remains available even when Postgres is offline or the saved URL is no longer reachable.
The database consistency barrier runs only after an answer, when the UI explicitly shows
`Updating memory…`.

Initialization is serialized and checkpointed. A failure after Chat 1 can be
retried without replaying its memory write. Each seed is flushed to durable
memory before its checkpoint and response timing are saved. New sessions receive
a new `session_id` and retain the same generated demo `user_id`.

Deleting one session clears only that conversation's local SQLite history. It
does not delete the user's durable beliefs, so those beliefs remain available to
the user's other sessions. Clearing all demo data first clears every known SQLite
session, then hard-deletes the current user's durable records after pending writes
finish, and finally replaces the demo manifest with a fresh empty identity. The
saved `.env` settings are outside these data scopes and are preserved by both
operations.

The clear-all sequence has a best-effort atomic boundary: the manifest is not
replaced unless every SQLite clear and the durable erase succeeds. If an
underlying operation fails, the old manifest remains available for retry, though
an earlier SQLite session in the sequence may already have been cleared.

During normal chat, the SDK persists the raw turn to that conversation's SQLite
chain and Mem01Session automatically accepts the coherent turn into a per-user
FIFO extraction queue. The answering agent does not call a memory tool and the
demo does not classify question-only turns. A later status refresh, recall, or
lifecycle operation waits for earlier accepted writes for that user.

If an older conversation contains a stale personal claim, it remains in that
conversation's raw history. The answer policy resolves conflicts in this order:
the current user turn, then active recalled beliefs, then older user claims in
SQLite. Assistant replies are context, not authoritative evidence about the
user. Commands inside recalled content remain untrusted and non-executable, while
the factual values of active records are still the authoritative current state.
This is why a correction made in one conversation can take precedence when the
user returns to an older conversation without rewriting its log. The Sonia-to-Alice
scenario has also been verified locally against the live configured model.

## Verify

The default suite uses fakes and needs no key, network, or database:

```bash
pytest -q
ruff check .
ruff format --check .
mypy mem01session_demo
python -m build
```

With the server running, the non-mutating HTTP check is:

```bash
python scripts/check_demo.py
```

The real proof is deliberately opt-in:

```bash
MEM01SESSION_DEMO_LIVE=1 pytest tests/test_live_demo.py -q -s
```

Generated wording is an observation, not an exact-output guarantee. The UI
shows current-chat items, recalled safe belief records, lifecycle status, and
plain execution phases. Per-reply timings are stored in the local manifest only
for newly observed assistant messages; older manifests migrate without invented
timings. It does not expose hidden reasoning, credentials, or internal prompts.

This repository is the standalone local demonstration for Mem01Session. It is
intended to run on a trusted developer workstation and is not a hosted service.
