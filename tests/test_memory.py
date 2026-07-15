from __future__ import annotations

import pytest

from mem01session_demo.memory import (
    MemoryService,
    _capture_records,
    serialize_belief,
    serialize_item,
)


class FakeSession:
    def __init__(self, sid, uid, **kwargs):
        self.session_id, self.user_id, self.kwargs = sid, uid, kwargs
        self.configs, self.closed = [], False
        self.history_calls = 0
        self.flush_calls = 0

    def run_config(self):
        value = object()
        self.configs.append(value)
        return value

    async def get_items(self, limit=None):
        return [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]

    async def memory_history(self, **kwargs):
        self.history_calls += 1
        return []

    async def flush_memory(self):
        self.flush_calls += 1
        return True

    async def close(self):
        self.closed = True


class FakeLease:
    def __init__(self):
        self.runtime = object()
        self.releases = 0

    async def release(self):
        self.releases += 1


def fake_runtime_dependencies():
    lease = FakeLease()
    acquisitions = []

    async def acquire(settings):
        acquisitions.append(settings)
        return lease

    return lease, acquisitions, acquire


class Result:
    final_output = "hi"


class FakeRunner:
    calls = []

    @classmethod
    async def run(cls, agent, prompt, **kwargs):
        cls.calls.append((agent, prompt, kwargs))
        return Result()


@pytest.mark.asyncio
async def test_run_turn_uses_strict_session_and_project_sqlite(tmp_path):
    sessions = []

    def factory(*args, **kwargs):
        value = FakeSession(*args, **kwargs)
        sessions.append(value)
        return value

    lease, acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=factory,
        runner=FakeRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
    )
    observation = await service.run_turn("chat", "user", "hello")
    assert sessions[0].kwargs["strict"] is True
    assert sessions[0].kwargs["conversation_db"] == tmp_path / "conversations.db"
    assert len(sessions[0].configs) == 1 and sessions[0].closed
    assert observation.sqlite_item_count == 2
    assert len(acquisitions) == 1
    assert sessions[0].kwargs["runtime"] is lease.runtime
    assert observation.lifecycle == []
    assert observation.memory_sync_pending is True
    assert observation.answer_latency_persistable is True
    assert sessions[0].history_calls == 0
    assert sessions[0].flush_calls == 0


@pytest.mark.asyncio
async def test_answer_latency_stops_at_runner_return_before_inspection(tmp_path):
    events = []
    times = iter((100.0, 101.234))

    def clock():
        events.append("clock")
        return next(times)

    class OrderedSession(FakeSession):
        async def get_items(self, limit=None):
            events.append("get_items")
            return await super().get_items(limit=limit)

    class OrderedRunner(FakeRunner):
        @classmethod
        async def run(cls, *args, **kwargs):
            events.append("runner")
            return Result()

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=OrderedSession,
        runner=OrderedRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
        monotonic_clock=clock,
    )
    observation = await service.run_turn("chat", "user", "hello")
    assert observation.answer_latency_ms == pytest.approx(1234.0)
    assert events == ["clock", "runner", "clock", "get_items"]


@pytest.mark.parametrize("times", [(5.0, 4.0), (5.0, float("nan"))])
@pytest.mark.asyncio
async def test_answer_latency_is_always_finite_and_nonnegative(tmp_path, times):
    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    clock_values = iter(times)
    service = MemoryService(
        tmp_path,
        session_factory=FakeSession,
        runner=FakeRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
        monotonic_clock=lambda: next(clock_values),
    )
    observation = await service.run_turn("chat", "user", "hello")
    assert observation.answer_latency_ms == 0.0


def test_item_serializer_accepts_sdk_string_and_content_part_shapes():
    assert serialize_item({"role": "user", "content": "hello"})["content"] == "hello"
    assert (
        serialize_item(
            {"role": "assistant", "content": [{"type": "output_text", "text": "hi"}]}
        )["content"]
        == "hi"
    )
    assert serialize_item({"role": "system", "content": "hidden"}) is None


def test_item_serializer_preserves_only_safe_message_id():
    assert serialize_item(
        {"id": "msg-123", "role": "assistant", "content": "hello", "secret": "x"}
    ) == {"id": "msg-123", "role": "assistant", "content": "hello"}
    assert serialize_item(
        {"id": {"unsafe": "shape"}, "role": "assistant", "content": "hello"}
    ) == {"role": "assistant", "content": "hello"}


def test_belief_serializer_preserves_safe_lifecycle_fields():
    class Belief:
        id = "b1"
        content = "Lives in SF"
        status = "active"
        source = "extraction"
        confidence = 0.9
        created_at = None
        updated_at = None
        supersedes_id = "b0"

    value = serialize_belief(Belief())
    assert value["supersedes_id"] == "b0"
    assert "prompt" not in value


@pytest.mark.asyncio
async def test_run_turn_closes_session_when_runner_fails(tmp_path):
    sessions = []

    def factory(*args, **kwargs):
        value = FakeSession(*args, **kwargs)
        sessions.append(value)
        return value

    class FailingRunner:
        @classmethod
        async def run(cls, *args, **kwargs):
            raise RuntimeError("runner failed")

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    clock_calls = 0

    def clock():
        nonlocal clock_calls
        clock_calls += 1
        return 1.0

    service = MemoryService(
        tmp_path,
        session_factory=factory,
        runner=FailingRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
        monotonic_clock=clock,
    )
    with pytest.raises(RuntimeError, match="runner failed"):
        await service.run_turn("chat", "user", "hello")
    assert sessions[0].closed is True
    assert clock_calls == 1
    assert sessions[0].history_calls == 0


@pytest.mark.asyncio
async def test_sync_lifecycle_explicitly_flushes_then_reads_history(tmp_path):
    events = []

    class LifecycleSession(FakeSession):
        async def flush_memory(self):
            events.append("flush")
            return True

        async def memory_history(self, **kwargs):
            events.append("history")
            return [type("Belief", (), {"id": "b1", "content": "stored"})()]

        async def close(self):
            events.append("close")
            await super().close()

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=LifecycleSession,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
    )
    lifecycle = await service.sync_lifecycle("chat", "user")
    assert lifecycle[0]["id"] == "b1"
    assert events == ["flush", "history", "close"]


def test_capture_records_returns_only_delimited_json_records():
    model_input = type(
        "ModelInput",
        (),
        {
            "input": [
                {
                    "role": "system",
                    "content": (
                        "secret surrounding prompt\n<mem01-beliefs-data>\n"
                        '[{"content":"Lives in SF","source":"extraction"}]\n'
                        "</mem01-beliefs-data>\nmore hidden instructions"
                    ),
                }
            ]
        },
    )()
    assert _capture_records(model_input) == [
        {"content": "Lives in SF", "source": "extraction"}
    ]


@pytest.mark.asyncio
async def test_safe_session_read_skips_runtime_history_and_closes(tmp_path):
    sessions = []

    class NoHistorySession(FakeSession):
        async def memory_history(self, **kwargs):
            raise AssertionError("safe read must not acquire the long-term runtime")

    def factory(*args, **kwargs):
        value = NoHistorySession(*args, **kwargs)
        sessions.append(value)
        return value

    service = MemoryService(tmp_path, session_factory=factory, agent=object())
    result = await service.read_session("chat", "user", include_lifecycle=False)
    assert result["sqlite_item_count"] == 2
    assert result["lifecycle"] == []
    assert sessions[0].closed is True


@pytest.mark.asyncio
async def test_clear_session_uses_sqlite_only_and_always_closes(tmp_path):
    sessions = []

    class ClearSession(FakeSession):
        async def clear_session(self):
            self.cleared = True

    def factory(*args, **kwargs):
        session = ClearSession(*args, **kwargs)
        sessions.append(session)
        return session

    service = MemoryService(tmp_path, session_factory=factory, agent=object())
    await service.clear_session("chat", "user")

    assert sessions[0].kwargs == {
        "conversation_db": tmp_path / "conversations.db",
        "strict": True,
    }
    assert sessions[0].cleared is True
    assert sessions[0].closed is True


@pytest.mark.asyncio
async def test_clear_session_closes_when_sdk_clear_fails(tmp_path):
    sessions = []

    class FailingClearSession(FakeSession):
        async def clear_session(self):
            raise RuntimeError("sqlite clear failed")

    def factory(*args, **kwargs):
        session = FailingClearSession(*args, **kwargs)
        sessions.append(session)
        return session

    service = MemoryService(tmp_path, session_factory=factory, agent=object())
    with pytest.raises(RuntimeError, match="sqlite clear failed"):
        await service.clear_session("chat", "user")
    assert sessions[0].closed is True


@pytest.mark.asyncio
async def test_clear_user_memory_uses_runtime_returns_count_and_closes(tmp_path):
    sessions = []

    class ClearMemorySession(FakeSession):
        async def clear_memory(self):
            self.cleared = True
            return 4

    def factory(*args, **kwargs):
        session = ClearMemorySession(*args, **kwargs)
        sessions.append(session)
        return session

    lease, acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=factory,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=lambda: "settings",
    )
    deleted = await service.clear_user_memory("chat", "user")

    assert deleted == 4
    assert acquisitions == ["settings"]
    assert sessions[0].kwargs["runtime"] is lease.runtime
    assert sessions[0].cleared is True
    assert sessions[0].closed is True


@pytest.mark.parametrize("deletion_count", [None, True, False, "1", 1.5, -1])
@pytest.mark.asyncio
async def test_clear_user_memory_rejects_invalid_count_and_closes(
    tmp_path, deletion_count
):
    sessions = []

    class InvalidCountSession(FakeSession):
        async def clear_memory(self):
            return deletion_count

    def factory(*args, **kwargs):
        session = InvalidCountSession(*args, **kwargs)
        sessions.append(session)
        return session

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=factory,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
    )
    with pytest.raises(RuntimeError, match="nonnegative deletion count"):
        await service.clear_user_memory("chat", "user")
    assert sessions[0].closed is True


@pytest.mark.asyncio
async def test_runtime_lease_is_reused_then_released_and_reset(tmp_path):
    sessions = []

    def factory(*args, **kwargs):
        session = FakeSession(*args, **kwargs)
        sessions.append(session)
        return session

    lease, acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=factory,
        runner=FakeRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=lambda: "settings",
    )
    await service.run_turn("one", "user", "hello")
    await service.read_session("two", "user")
    assert acquisitions == ["settings"]
    assert all(session.kwargs["runtime"] is lease.runtime for session in sessions)
    await service.reset()
    assert lease.releases == 1
    await service.close()
    assert lease.releases == 1


@pytest.mark.asyncio
async def test_post_run_inspection_failures_return_committed_turn_warning(
    tmp_path,
):
    class PostRunFailure(FakeSession):
        async def close(self):
            self.closed = True
            raise RuntimeError("close failed")

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=PostRunFailure,
        runner=FakeRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
    )
    result = await service.run_turn("chat", "user", "hello")
    assert result.final_output == "hi"
    assert result.messages
    assert result.lifecycle == []
    assert result.memory_sync_pending is True
    assert result.warning == {
        "code": "inspector_unavailable",
        "message": "The turn completed, but memory inspection is unavailable.",
    }


@pytest.mark.asyncio
async def test_post_run_sqlite_read_failure_returns_safe_committed_fallback(tmp_path):
    class ReadFailure(FakeSession):
        async def get_items(self, limit=None):
            raise RuntimeError("sqlite path and private details")

    _lease, _acquisitions, acquire = fake_runtime_dependencies()
    service = MemoryService(
        tmp_path,
        session_factory=ReadFailure,
        runner=FakeRunner,
        agent=object(),
        runtime_acquirer=acquire,
        runtime_settings_factory=object,
    )
    result = await service.run_turn("chat", "user", "my prompt")
    assert result.final_output == "hi"
    assert result.messages == [
        {"role": "user", "content": "my prompt"},
        {"role": "assistant", "content": "hi"},
    ]
    assert result.sqlite_item_count == 0
    assert result.lifecycle == []
    assert result.answer_latency_persistable is False
    assert result.warning == {
        "code": "inspector_unavailable",
        "message": "The turn completed, but memory inspection is unavailable.",
    }
