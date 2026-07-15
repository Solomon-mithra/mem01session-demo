from __future__ import annotations

import asyncio
import json
import math

import pytest

from mem01session_demo.demo import (
    MEMORY_QUESTION,
    SEEDS,
    DemoStore,
    UnknownConversationError,
)


class Memory:
    def __init__(self):
        self.calls = []

    async def run_turn(self, session_id, user_id, prompt):
        self.calls.append((session_id, user_id, prompt))
        await asyncio.sleep(0)
        return type(
            "O",
            (),
            {
                "model_dump": lambda self: {
                    "final_output": "ok",
                    "messages": [],
                    "sqlite_item_count": 0,
                    "recalled": [],
                    "lifecycle": [],
                    "phases": [],
                }
            },
        )()

    async def read_session(self, session_id, user_id, *, include_lifecycle=True):
        return {"messages": [], "sqlite_item_count": 0, "lifecycle": []}

    async def sync_lifecycle(self, session_id, user_id):
        self.calls.append((session_id, user_id, "flush"))
        return [{"id": "belief-1", "status": "active"}]

    async def clear_session(self, session_id, user_id):
        self.calls.append((session_id, user_id, "clear_session"))

    async def clear_user_memory(self, session_id, user_id):
        self.calls.append((session_id, user_id, "clear_user_memory"))
        return 1


@pytest.mark.asyncio
async def test_initialize_is_idempotent_and_selects_empty_third_chat(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    first, second = await asyncio.gather(store.initialize(), store.initialize())
    run_calls = [call for call in memory.calls if call[2] != "flush"]
    assert len(run_calls) == 2
    assert run_calls[0][2] == "I live in New York City and my monthly rent is $2,400."
    assert run_calls[1][2] == "I moved to San Francisco."
    assert len({call[0] for call in run_calls}) == 2
    assert len({call[1] for call in run_calls}) == 1
    assert first["selected_session_id"] == first["chats"][2]["session_id"]
    assert first["chats"][2]["suggestion"] == MEMORY_QUESTION
    assert second["initialized"]


@pytest.mark.asyncio
async def test_new_session_keeps_user_id_and_gets_fresh_id(tmp_path):
    store = DemoStore(tmp_path, Memory())
    await store.initialize()
    before = await store.snapshot()
    new = await store.new_session()
    after = await store.snapshot()
    assert new["session_id"] not in {c["session_id"] for c in before["chats"]}
    assert after["user_id"] == before["user_id"]


@pytest.mark.asyncio
async def test_delete_selected_session_clears_sqlite_then_selects_next_chat(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    manifest = store._load()
    removed = manifest["chats"][1]["session_id"]
    manifest["selected_session_id"] = removed
    store._save(manifest)
    memory.calls.clear()

    snapshot = await store.delete_session(removed)

    assert memory.calls == [(removed, manifest["user_id"], "clear_session")]
    assert [chat["session_id"] for chat in snapshot["chats"]] == [
        manifest["chats"][0]["session_id"],
        manifest["chats"][2]["session_id"],
    ]
    assert snapshot["selected_session_id"] == manifest["chats"][2]["session_id"]
    assert all(chat["lifecycle"] == [] for chat in snapshot["chats"])


@pytest.mark.asyncio
async def test_delete_last_selected_session_selects_previous_and_preserves_user(
    tmp_path,
):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    manifest = store._load()
    removed = manifest["chats"][-1]["session_id"]
    user_id = manifest["user_id"]

    snapshot = await store.delete_session(removed)

    assert snapshot["selected_session_id"] == manifest["chats"][-2]["session_id"]
    assert snapshot["user_id"] == user_id
    assert not any(call[2] == "clear_user_memory" for call in memory.calls)


@pytest.mark.asyncio
async def test_delete_session_failure_leaves_manifest_unchanged(tmp_path):
    class FailingDeleteMemory(Memory):
        async def clear_session(self, session_id, user_id):
            raise RuntimeError("could not clear sqlite")

    store = DemoStore(tmp_path, FailingDeleteMemory())
    before = store._load()
    before_text = store.manifest_path.read_text()

    with pytest.raises(RuntimeError, match="could not clear sqlite"):
        await store.delete_session(before["chats"][0]["session_id"])

    assert store.manifest_path.read_text() == before_text


@pytest.mark.asyncio
async def test_delete_unknown_session_does_not_touch_memory(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    store._load()
    memory.calls.clear()

    with pytest.raises(UnknownConversationError, match="Unknown conversation"):
        await store.delete_session("missing")
    assert memory.calls == []


@pytest.mark.asyncio
async def test_clear_all_data_orders_erasure_then_saves_fresh_empty_manifest(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    manifest = store._load()
    old_user_id = manifest["user_id"]
    session_ids = [chat["session_id"] for chat in manifest["chats"]]
    memory.calls.clear()

    snapshot = await store.clear_all_data()

    assert memory.calls == [
        (session_id, old_user_id, "clear_session") for session_id in session_ids
    ] + [(session_ids[0], old_user_id, "clear_user_memory")]
    assert snapshot == {
        "initialized": False,
        "auto_initialize": False,
        "user_id": snapshot["user_id"],
        "selected_session_id": None,
        "chats": [],
    }
    assert snapshot["user_id"] != old_user_id
    persisted = json.loads(store.manifest_path.read_text())
    assert persisted["completed_seed_steps"] == []
    assert persisted["auto_initialize"] is False


@pytest.mark.asyncio
async def test_clear_all_data_uses_internal_session_when_manifest_is_empty(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    manifest = store._new_manifest(guided=False)
    store._save(manifest)

    await store.clear_all_data()

    assert memory.calls == [
        ("demo-clear-all", manifest["user_id"], "clear_user_memory")
    ]


@pytest.mark.asyncio
async def test_clear_all_failure_keeps_original_manifest(tmp_path):
    class FailingDurableClear(Memory):
        async def clear_user_memory(self, session_id, user_id):
            raise RuntimeError("postgresql://user:secret@private/db")

    store = DemoStore(tmp_path, FailingDurableClear())
    before = store._load()
    before_text = store.manifest_path.read_text()

    with pytest.raises(RuntimeError, match="private"):
        await store.clear_all_data()

    assert store.manifest_path.read_text() == before_text
    assert store._load()["user_id"] == before["user_id"]


@pytest.mark.asyncio
async def test_initialize_rebuilds_guided_manifest_after_clear(tmp_path):
    memory = Memory()
    store = DemoStore(tmp_path, memory)
    await store.clear_all_data()
    cleared_user_id = store.user_id()
    memory.calls.clear()

    snapshot = await store.initialize()

    assert snapshot["initialized"] is True
    assert snapshot["auto_initialize"] is True
    assert len(snapshot["chats"]) == 3
    assert snapshot["user_id"] != cleared_user_id


@pytest.mark.asyncio
async def test_first_new_session_after_clear_is_numbered_one_without_auto_init(
    tmp_path,
):
    store = DemoStore(tmp_path, Memory())
    await store.clear_all_data()

    new = await store.new_session()
    snapshot = await store.snapshot(include_lifecycle=False)

    assert new["label"] == "New session 1"
    assert snapshot["auto_initialize"] is False


@pytest.mark.asyncio
async def test_retry_resumes_after_first_seed_checkpoint(tmp_path):
    class FailsSecondOnce(Memory):
        def __init__(self):
            super().__init__()
            self.failed = False

        async def run_turn(self, session_id, user_id, prompt):
            self.calls.append((session_id, user_id, prompt))
            if "San Francisco" in prompt and not self.failed:
                self.failed = True
                raise RuntimeError("temporary failure")
            return type("O", (), {})()

    memory = FailsSecondOnce()
    store = DemoStore(tmp_path, memory)
    with pytest.raises(RuntimeError, match="temporary failure"):
        await store.initialize()
    recovered = await store.initialize()
    prompts = [call[2] for call in memory.calls if call[2] != "flush"]
    assert prompts.count(SEEDS[0][2]) == 1
    assert prompts.count(SEEDS[1][2]) == 2
    assert recovered["initialized"] is True


@pytest.mark.asyncio
async def test_seed_checkpoint_waits_for_successful_memory_flush(tmp_path):
    class FlushFailsOnce(Memory):
        def __init__(self):
            super().__init__()
            self.failed = False

        async def sync_lifecycle(self, session_id, user_id):
            self.calls.append((session_id, user_id, "flush"))
            if not self.failed:
                self.failed = True
                raise RuntimeError("queued write failed")
            return []

    memory = FlushFailsOnce()
    store = DemoStore(tmp_path, memory)
    with pytest.raises(RuntimeError, match="queued write failed"):
        await store.initialize()
    manifest = json.loads((tmp_path / "demo.json").read_text())
    assert manifest["completed_seed_steps"] == []
    assert manifest["chats"][0]["answer_latencies_ms"] == {}


@pytest.mark.asyncio
async def test_second_seed_flush_failure_never_replays_checkpointed_first_seed(
    tmp_path,
):
    class SecondFlushFailsOnce(Memory):
        def __init__(self):
            super().__init__()
            self.flushes = 0

        async def sync_lifecycle(self, session_id, user_id):
            self.flushes += 1
            if self.flushes == 2:
                raise RuntimeError("second queued write failed")
            return []

    memory = SecondFlushFailsOnce()
    store = DemoStore(tmp_path, memory)
    with pytest.raises(RuntimeError, match="second queued write failed"):
        await store.initialize()
    manifest = json.loads((tmp_path / "demo.json").read_text())
    assert manifest["completed_seed_steps"] == ["01"]
    await store.initialize()
    prompts = [call[2] for call in memory.calls]
    assert prompts.count(SEEDS[0][2]) == 1
    assert prompts.count(SEEDS[1][2]) == 2


@pytest.mark.asyncio
async def test_seed_latency_is_written_only_after_durable_checkpoint(tmp_path):
    events = []

    class LatencyMemory(Memory):
        async def run_turn(self, session_id, user_id, prompt):
            events.append("run")
            return type(
                "Observation",
                (),
                {
                    "model_dump": lambda self: {
                        "messages": [
                            {
                                "id": f"assistant-{session_id}",
                                "role": "assistant",
                                "content": "seeded",
                            }
                        ],
                        "answer_latency_ms": 50.0,
                        "answer_latency_persistable": True,
                    }
                },
            )()

        async def sync_lifecycle(self, session_id, user_id):
            events.append("flush")
            return []

    class RecordingStore(DemoStore):
        def _save(self, manifest):
            first = manifest["chats"][0]
            events.append(
                (
                    "save",
                    list(manifest["completed_seed_steps"]),
                    dict(first["answer_latencies_ms"]),
                )
            )
            super()._save(manifest)

    store = RecordingStore(tmp_path, LatencyMemory())
    store._load()
    events.clear()
    await store.initialize()
    assert events[:4] == [
        "run",
        "flush",
        ("save", ["01"], {}),
        (
            "save",
            ["01"],
            {f"id:assistant-{store._load()['chats'][0]['session_id']}": 50.0},
        ),
    ]


def test_v1_manifest_migrates_metadata_without_assigning_old_latency(tmp_path):
    old = {
        "version": 1,
        "user_id": "existing-user",
        "selected_session_id": "old-chat",
        "completed_seed_steps": ["01"],
        "safe_extension": {"enabled": True},
        "chats": [
            {
                "session_id": "old-chat",
                "label": "Old chat",
                "kind": "custom",
                "suggestion": "safe",
                "messages": [
                    {"id": "old-assistant", "role": "assistant", "content": "old"}
                ],
            }
        ],
    }
    (tmp_path / "demo.json").write_text(json.dumps(old))
    manifest = DemoStore(tmp_path, Memory())._load()
    assert manifest["version"] == 2
    assert manifest["user_id"] == "existing-user"
    assert manifest["completed_seed_steps"] == ["01"]
    assert manifest["selected_session_id"] == "old-chat"
    assert manifest["safe_extension"] == {"enabled": True}
    assert manifest["chats"][0]["suggestion"] == "safe"
    assert manifest["chats"][0]["answer_latencies_ms"] == {}
    assert "messages" not in manifest["chats"][0]


def test_manifest_unknown_metadata_is_preserved_but_transcripts_and_secrets_are_removed(
    tmp_path,
):
    manifest = DemoStore(tmp_path, Memory())._new_manifest()
    manifest["safe_extension"] = {
        "label": "keep me",
        "OPENAI_API_KEY": "sk-never-persist",
        "nested": {
            "messages": [{"role": "user", "content": "private transcript"}],
            "safe": 3,
        },
    }
    (tmp_path / "demo.json").write_text(json.dumps(manifest))
    loaded = DemoStore(tmp_path, Memory())._load()
    assert loaded["safe_extension"] == {
        "label": "keep me",
        "nested": {"safe": 3},
    }
    persisted = (tmp_path / "demo.json").read_text()
    assert "sk-never-persist" not in persisted
    assert "private transcript" not in persisted


def test_manifest_latency_cleanup_accepts_only_finite_nonnegative_real_numbers(
    tmp_path,
):
    manifest = DemoStore(tmp_path, Memory())._new_manifest()
    manifest["version"] = 2
    manifest["chats"][0]["answer_latencies_ms"] = {
        "id:good-int": 0,
        "id:good-float": 123.4,
        "id:bool": True,
        "id:nan": math.nan,
        "id:infinity": math.inf,
        "id:negative": -1,
        "id:string": "12.3",
        "bad-key": 5,
    }
    (tmp_path / "demo.json").write_text(json.dumps(manifest))
    loaded = DemoStore(tmp_path, Memory())._load()
    assert loaded["chats"][0]["answer_latencies_ms"] == {
        "id:good-int": 0.0,
        "id:good-float": 123.4,
    }


@pytest.mark.asyncio
async def test_run_and_record_turn_keys_duplicate_text_by_id_and_falls_back_to_ordinal(
    tmp_path,
):
    class TurnMemory(Memory):
        def __init__(self):
            super().__init__()
            self.results = [
                {
                    "final_output": "same",
                    "messages": [
                        {"role": "assistant", "id": "a-1", "content": "same"},
                    ],
                    "answer_latency_ms": 10.5,
                },
                {
                    "final_output": "same",
                    "messages": [
                        {"role": "assistant", "id": "a-1", "content": "same"},
                        {"role": "assistant", "id": "a-2", "content": "same"},
                    ],
                    "answer_latency_ms": 15.0,
                },
                {
                    "final_output": "same",
                    "messages": [
                        {"role": "assistant", "id": "a-1", "content": "same"},
                        {"role": "assistant", "id": "a-2", "content": "same"},
                        {"role": "assistant", "content": "same"},
                    ],
                    "answer_latency_ms": 20.25,
                },
            ]

        async def run_turn(self, session_id, user_id, prompt):
            payload = self.results.pop(0)
            payload.update(
                sqlite_item_count=len(payload["messages"]),
                recalled=[],
                lifecycle=[],
                phases=["agent_call"],
                memory_sync_pending=True,
                warning=None,
                answer_latency_persistable=True,
            )
            return type("O", (), {"model_dump": lambda self: payload})()

    store = DemoStore(tmp_path, TurnMemory())
    manifest = store._load()
    sid = manifest["chats"][0]["session_id"]
    await store.run_and_record_turn(sid, "first")
    await store.run_and_record_turn(sid, "second")
    await store.run_and_record_turn(sid, "third")
    latencies = store._load()["chats"][0]["answer_latencies_ms"]
    assert latencies == {
        "id:a-1": 10.5,
        "id:a-2": 15.0,
        "ordinal:2": 20.25,
    }


@pytest.mark.asyncio
async def test_incomplete_fallback_history_never_assigns_latency_to_old_assistant(
    tmp_path,
):
    class FallbackThenFullHistory(Memory):
        async def run_turn(self, session_id, user_id, prompt):
            payload = {
                "final_output": "new answer",
                "messages": [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": "new answer"},
                ],
                "sqlite_item_count": 0,
                "recalled": [],
                "lifecycle": [],
                "phases": ["agent_call"],
                "answer_latency_ms": 250.0,
                "answer_latency_persistable": False,
                "memory_sync_pending": True,
                "warning": {
                    "code": "inspector_unavailable",
                    "message": (
                        "The turn completed, but memory inspection is unavailable."
                    ),
                },
            }
            return type("Observation", (), {"model_dump": lambda self: payload})()

        async def read_session(self, session_id, user_id, *, include_lifecycle=True):
            return {
                "messages": [
                    {"role": "user", "content": "old prompt"},
                    {"role": "assistant", "content": "old answer"},
                    {"role": "user", "content": "new prompt"},
                    {"role": "assistant", "content": "new answer"},
                ],
                "sqlite_item_count": 4,
                "lifecycle": [],
            }

    memory = FallbackThenFullHistory()
    store = DemoStore(tmp_path, memory)
    manifest = store._load()
    sid = manifest["chats"][0]["session_id"]
    result = await store.run_and_record_turn(sid, "new prompt")
    snapshot = await store.snapshot(include_lifecycle=False)
    chat = next(item for item in snapshot["chats"] if item["session_id"] == sid)
    assert result.model_dump()["final_output"] == "new answer"
    assert result.model_dump()["warning"]["code"] == "inspector_unavailable"
    assert chat["messages"][1]["content"] == "old answer"
    assert chat["answer_latencies_ms"] == {}


@pytest.mark.asyncio
async def test_snapshot_fetches_global_lifecycle_once_and_keeps_sqlite_per_chat(
    tmp_path,
):
    class CountReads(Memory):
        def __init__(self):
            super().__init__()
            self.session_reads = []
            self.lifecycle_reads = 0

        async def read_session(self, session_id, user_id, *, include_lifecycle=True):
            self.session_reads.append((session_id, include_lifecycle))
            return {"messages": [], "sqlite_item_count": 0, "lifecycle": []}

        async def sync_lifecycle(self, session_id, user_id):
            self.lifecycle_reads += 1
            return [{"id": "global"}]

    memory = CountReads()
    store = DemoStore(tmp_path, memory)
    snapshot = await store.snapshot()
    assert len(memory.session_reads) == 3
    assert all(include is False for _, include in memory.session_reads)
    assert memory.lifecycle_reads == 1
    assert all(chat["lifecycle"] == [{"id": "global"}] for chat in snapshot["chats"])
