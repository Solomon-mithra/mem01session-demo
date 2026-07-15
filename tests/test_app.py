from __future__ import annotations

import asyncio
import importlib
import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from mem01session_demo.app import create_app
from mem01session_demo.demo import DemoStore
from mem01session_demo.settings import SettingsService

app_module = importlib.import_module("mem01session_demo.app")


class FakeMemory:
    def __init__(self):
        self.read_calls = []
        self.sync_calls = []
        self.reset_calls = 0
        self.close_calls = 0

    async def reset(self):
        self.reset_calls += 1

    async def close(self):
        self.close_calls += 1

    async def run_turn(self, session_id, user_id, prompt):
        return type(
            "O",
            (),
            {
                "model_dump": lambda self: {
                    "final_output": (
                        "You live in San Francisco; your earlier rent was $2,400."
                    ),
                    "messages": [
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": "answer"},
                    ],
                    "sqlite_item_count": 2,
                    "recalled": [{"content": "Lives in SF"}],
                    "lifecycle": [],
                    "phases": ["agent_call"],
                    "answer_latency_ms": 123.0,
                    "answer_latency_persistable": True,
                    "memory_sync_pending": True,
                }
            },
        )()

    async def read_session(self, session_id, user_id, *, include_lifecycle=True):
        self.read_calls.append((session_id, include_lifecycle))
        return {"messages": [], "sqlite_item_count": 0, "lifecycle": []}

    async def sync_lifecycle(self, session_id, user_id):
        self.sync_calls.append((session_id, user_id))
        return []

    async def clear_session(self, session_id, user_id):
        return None

    async def clear_user_memory(self, session_id, user_id):
        return 1


@pytest.mark.asyncio
async def test_index_and_missing_configuration(tmp_path):
    settings = SettingsService(tmp_path, {})
    demo = DemoStore(tmp_path / "data", FakeMemory())
    app = create_app(
        settings=settings,
        demo=demo,
        memory=demo.memory,
        project_root=Path(__file__).parents[1],
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/")
        response = await client.post("/api/demo/initialize")
    assert page.status_code == 200 and "Developer memory workstation" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "configuration_missing"


@pytest.mark.asyncio
async def test_initialize_chat_and_unknown_session(tmp_path):
    env = {
        "OPENAI_API_KEY": "sk-secret",
        "DATABASE_URL": "postgresql://u:p@localhost/db",
    }
    settings = SettingsService(tmp_path, env)
    demo = DemoStore(tmp_path / "data", FakeMemory())
    app = create_app(
        settings=settings,
        demo=demo,
        memory=demo.memory,
        project_root=Path(__file__).parents[1],
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        initialized = await client.post("/api/demo/initialize")
        sync_count_before_message = len(demo.memory.sync_calls)
        sid = initialized.json()["selected_session_id"]
        chat = await client.post(
            f"/api/sessions/{sid}/messages", json={"message": "Where?"}
        )
        missing = await client.post(
            "/api/sessions/nope/messages", json={"message": "Where?"}
        )
    assert initialized.json()["chats"][2]["messages"] == []
    assert chat.status_code == 200 and chat.json()["sqlite_item_count"] == 2
    assert chat.json()["answer_latency_ms"] == 123.0
    assert chat.json()["answer_latencies_ms"] == {"ordinal:0": 123.0}
    assert len(demo.memory.sync_calls) == sync_count_before_message
    stored = json.loads(demo.manifest_path.read_text())
    assert list(stored["chats"][2]["answer_latencies_ms"].values()) == [123.0]
    assert missing.status_code == 404
    assert "sk-secret" not in initialized.text + chat.text + missing.text


@pytest.mark.asyncio
async def test_request_validation_error_never_reflects_secret_input(tmp_path):
    secret = "sk-validation-secret-do-not-reflect"
    settings = SettingsService(tmp_path, {})
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    app = create_app(settings=settings, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/settings", json={"values": secret})
    assert response.status_code == 422
    assert response.json() == {
        "error": {"code": "validation_error", "message": "Request validation failed"}
    }
    assert secret not in response.text


@pytest.mark.asyncio
async def test_status_with_manifest_and_missing_config_avoids_runtime_history(tmp_path):
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    await demo.initialize()
    memory.read_calls.clear()
    missing = SettingsService(tmp_path / "missing", {})
    app = create_app(settings=missing, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/status")
    assert response.status_code == 200
    assert response.json()["configuration"]["ready"] is False
    assert response.json()["demo"]["initialized"] is True
    assert memory.read_calls
    assert all(include_lifecycle is False for _, include_lifecycle in memory.read_calls)


@pytest.mark.asyncio
async def test_ready_status_is_fast_until_memory_sync_is_explicit(tmp_path):
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    await demo.initialize()
    memory.read_calls.clear()
    memory.sync_calls.clear()
    settings = SettingsService(
        tmp_path / "settings",
        {
            "OPENAI_API_KEY": "sk-secret",
            "DATABASE_URL": "postgresql://localhost/db",
        },
    )
    app = create_app(settings=settings, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        ordinary = await client.get("/api/status")
        synchronized = await client.get("/api/status?sync_memory=true")

    assert ordinary.status_code == 200
    assert memory.read_calls[:3] == [
        (chat["session_id"], False) for chat in ordinary.json()["demo"]["chats"]
    ]
    assert memory.sync_calls == [
        (synchronized.json()["demo"]["chats"][0]["session_id"], demo.user_id())
    ]


@pytest.mark.asyncio
async def test_invalid_loaded_configuration_blocks_initialization(tmp_path):
    (tmp_path / ".env").write_text(
        "OPENAI_API_KEY=sk-secret\n"
        "DATABASE_URL=https://wrong.example/db\n"
        "MEM01_EMBEDDING_DIM=0\n"
    )
    settings = SettingsService(tmp_path, {})
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    app = create_app(settings=settings, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/demo/initialize")
    assert response.status_code == 409
    assert memory.read_calls == []


@pytest.mark.asyncio
async def test_lifespan_shutdown_closes_shared_runtimes(tmp_path, monkeypatch):
    closed = 0

    async def close_runtime():
        nonlocal closed
        closed += 1

    monkeypatch.setattr(app_module, "close_shared_runtimes", close_runtime)
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    app = create_app(settings=SettingsService(tmp_path, {}), demo=demo, memory=memory)
    async with app.router.lifespan_context(app):
        pass
    assert closed == 1
    assert memory.close_calls == 1


@pytest.mark.asyncio
async def test_settings_update_resets_memory_before_shared_runtime_shutdown(
    tmp_path, monkeypatch
):
    events = []

    class OrderedMemory(FakeMemory):
        async def reset(self):
            await super().reset()
            events.append("memory_reset")

    async def close_runtime():
        events.append("shared_close")

    monkeypatch.setattr(app_module, "close_shared_runtimes", close_runtime)
    memory = OrderedMemory()
    demo = DemoStore(tmp_path / "data", memory)
    settings = SettingsService(
        tmp_path,
        {
            "OPENAI_API_KEY": "sk-existing",
            "DATABASE_URL": "postgresql://localhost/db",
        },
    )
    app = create_app(settings=settings, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/settings", json={"values": {"MEM01_LLM_MODEL": "gpt-new"}}
        )
    assert response.status_code == 200
    assert events == ["memory_reset", "shared_close"]


def test_default_runtime_root_is_current_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = create_app()
    assert app.state.settings.project_root == tmp_path
    assert app.state.demo.data_dir == tmp_path / "data"
    assert app.state.memory.data_dir == tmp_path / "data"
    assert app_module.PACKAGE_ROOT != tmp_path


@pytest.mark.asyncio
async def test_status_falls_back_to_sqlite_when_runtime_history_fails(tmp_path):
    normal_memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", normal_memory)
    await demo.initialize()

    class RuntimeUnavailable(FakeMemory):
        async def sync_lifecycle(self, session_id, user_id):
            raise RuntimeError(
                "postgresql://user:password@private.example/db is unavailable"
            )

    memory = RuntimeUnavailable()
    demo.memory = memory
    settings = SettingsService(
        tmp_path / "settings",
        {
            "OPENAI_API_KEY": "sk-secret",
            "DATABASE_URL": "postgresql://localhost/db",
        },
    )
    app = create_app(settings=settings, demo=demo, memory=memory)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/status?sync_memory=true")
    assert response.status_code == 200
    assert response.json()["demo"]["initialized"] is True
    assert response.json()["warning"] == {
        "code": "memory_runtime_unavailable",
        "message": "Long-term memory is unavailable. Check Settings and retry.",
    }
    assert memory.read_calls
    assert all(include_lifecycle is False for _, include_lifecycle in memory.read_calls)
    assert "password" not in response.text
    assert "private.example" not in response.text


@pytest.mark.asyncio
async def test_delete_session_works_without_ready_settings_and_404s_unknown(tmp_path):
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    manifest = demo._load()
    session_id = manifest["chats"][0]["session_id"]
    app = create_app(
        settings=SettingsService(tmp_path / "settings", {}),
        demo=demo,
        memory=memory,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        deleted = await client.delete(f"/api/sessions/{session_id}")
        missing = await client.delete("/api/sessions/not-a-session")

    assert deleted.status_code == 200
    assert session_id not in {chat["session_id"] for chat in deleted.json()["chats"]}
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "session_not_found"


@pytest.mark.asyncio
async def test_delete_session_failure_is_sanitized(tmp_path):
    secret = "sqlite-secret-path"

    class FailingMemory(FakeMemory):
        async def clear_session(self, session_id, user_id):
            raise RuntimeError(secret)

    memory = FailingMemory()
    demo = DemoStore(tmp_path / "data", memory)
    session_id = demo._load()["chats"][0]["session_id"]
    app = create_app(
        settings=SettingsService(tmp_path / "settings", {}),
        demo=demo,
        memory=memory,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.delete(f"/api/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["error"] == {
        "code": "memory_operation_failed",
        "message": "Memory operation failed",
    }
    assert secret not in response.text


@pytest.mark.asyncio
async def test_delete_session_internal_key_error_is_sanitized_as_502(tmp_path):
    secret = "private-storage-key"

    class FailingMemory(FakeMemory):
        async def clear_session(self, session_id, user_id):
            raise KeyError(secret)

    memory = FailingMemory()
    demo = DemoStore(tmp_path / "data", memory)
    session_id = demo._load()["chats"][0]["session_id"]
    app = create_app(
        settings=SettingsService(tmp_path / "settings", {}),
        demo=demo,
        memory=memory,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.delete(f"/api/sessions/{session_id}")

    assert response.status_code == 502
    assert response.json()["error"] == {
        "code": "memory_operation_failed",
        "message": "Memory operation failed",
    }
    assert secret not in response.text


@pytest.mark.asyncio
async def test_message_returns_404_when_blocking_delete_wins_lock(tmp_path):
    class ObservableLock:
        def __init__(self):
            self.lock = asyncio.Lock()
            self.waiter_started = asyncio.Event()

        async def __aenter__(self):
            if self.lock.locked():
                self.waiter_started.set()
            await self.lock.acquire()
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            self.lock.release()

    class BlockingDeleteMemory(FakeMemory):
        def __init__(self):
            super().__init__()
            self.delete_started = asyncio.Event()
            self.finish_delete = asyncio.Event()
            self.run_calls = 0

        async def clear_session(self, session_id, user_id):
            self.delete_started.set()
            await self.finish_delete.wait()

        async def run_turn(self, session_id, user_id, prompt):
            self.run_calls += 1
            return await super().run_turn(session_id, user_id, prompt)

    memory = BlockingDeleteMemory()
    lock = ObservableLock()
    demo = DemoStore(tmp_path / "data", memory, lock=lock)
    session_id = demo._load()["chats"][0]["session_id"]
    settings = SettingsService(
        tmp_path / "settings",
        {
            "OPENAI_API_KEY": "sk-secret",
            "DATABASE_URL": "postgresql://localhost/db",
        },
    )
    app = create_app(settings=settings, demo=demo, memory=memory)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        delete_task = asyncio.create_task(client.delete(f"/api/sessions/{session_id}"))
        await memory.delete_started.wait()
        message_task = asyncio.create_task(
            client.post(
                f"/api/sessions/{session_id}/messages",
                json={"message": "Where?"},
            )
        )
        await lock.waiter_started.wait()
        memory.finish_delete.set()
        deleted, message = await asyncio.gather(delete_task, message_task)

    assert deleted.status_code == 200
    assert message.status_code == 404
    assert message.json()["error"]["code"] == "session_not_found"
    assert memory.run_calls == 0


@pytest.mark.asyncio
async def test_clear_all_data_requires_ready_settings(tmp_path):
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "data", memory)
    app = create_app(
        settings=SettingsService(tmp_path / "settings", {}),
        demo=demo,
        memory=memory,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.delete("/api/demo/data")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "configuration_missing"
    assert demo._load()["chats"]


@pytest.mark.asyncio
async def test_clear_all_data_returns_empty_state_and_sanitizes_failures(tmp_path):
    env = {
        "OPENAI_API_KEY": "sk-secret",
        "DATABASE_URL": "postgresql://localhost/db",
    }
    memory = FakeMemory()
    demo = DemoStore(tmp_path / "success-data", memory)
    app = create_app(
        settings=SettingsService(tmp_path / "success-settings", env),
        demo=demo,
        memory=memory,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.delete("/api/demo/data")

    assert response.status_code == 200
    assert response.json()["chats"] == []
    assert response.json()["auto_initialize"] is False

    secret = "postgresql://user:password@private.example/db"

    class FailingMemory(FakeMemory):
        async def clear_user_memory(self, session_id, user_id):
            raise RuntimeError(secret)

    failing_memory = FailingMemory()
    failing_demo = DemoStore(tmp_path / "failure-data", failing_memory)
    failing_app = create_app(
        settings=SettingsService(tmp_path / "failure-settings", env),
        demo=failing_demo,
        memory=failing_memory,
    )
    async with AsyncClient(
        transport=ASGITransport(app=failing_app), base_url="http://test"
    ) as client:
        failed = await client.delete("/api/demo/data")

    assert failed.status_code == 502
    assert failed.json()["error"] == {
        "code": "memory_operation_failed",
        "message": "Database configuration failed",
    }
    assert "password" not in failed.text
    assert "private.example" not in failed.text
