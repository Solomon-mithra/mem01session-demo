"""The demo's only adapter around the Agents SDK and Mem01Session."""

from __future__ import annotations

import asyncio
import json
import math
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from agents import Agent, Runner
from mem01.runtime import OpenAIRuntimeSettings  # type: ignore[import-untyped]
from mem01session import SharedRuntimeLease, acquire_shared_runtime, memSession

from .models import TurnObservation


def _text(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(getattr(part, "text", None), str):
                parts.append(part.text)
        return "\n".join(parts) or None
    return None


def serialize_item(item: Any) -> dict[str, str] | None:
    if hasattr(item, "model_dump"):
        item = item.model_dump()
    if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
        return None
    content = _text(item.get("content"))
    if not content:
        return None
    serialized = {"role": str(item["role"]), "content": content}
    message_id = item.get("id")
    if isinstance(message_id, str) and message_id:
        serialized["id"] = message_id
    return serialized


def _safe_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def serialize_belief(belief: Any) -> dict[str, Any]:
    return {
        name: _safe_value(getattr(belief, name, None))
        for name in (
            "id",
            "content",
            "status",
            "source",
            "confidence",
            "created_at",
            "updated_at",
            "supersedes_id",
        )
    }


def _capture_records(model_input: Any) -> list[dict[str, Any]]:
    items = getattr(model_input, "input", [])
    for item in items:
        if not isinstance(item, dict) or item.get("role") != "system":
            continue
        content = item.get("content")
        if not isinstance(content, str) or "<mem01-beliefs-data>" not in content:
            continue
        raw = content.split("<mem01-beliefs-data>", 1)[1].split(
            "</mem01-beliefs-data>", 1
        )[0]
        try:
            records = json.loads(raw)
        except json.JSONDecodeError:
            return []
        return records if isinstance(records, list) else []
    return []


class MemoryService:
    def __init__(
        self,
        data_dir: Path,
        *,
        session_factory: Callable[..., Any] = memSession,
        runner: Any = Runner,
        agent: Any | None = None,
        runtime_acquirer: Callable[[Any], Awaitable[Any]] = acquire_shared_runtime,
        runtime_settings_factory: Callable[[], Any] = OpenAIRuntimeSettings.from_env,
        monotonic_clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.session_factory = session_factory
        self.runner = runner
        self.runtime_acquirer = runtime_acquirer
        self.runtime_settings_factory = runtime_settings_factory
        self.monotonic_clock = monotonic_clock
        self._runtime_lease: SharedRuntimeLease | Any | None = None
        self._runtime_lock = asyncio.Lock()
        self.agent = agent or Agent(
            name="Mem01Session demo",
            model="gpt-5.6-sol",
            instructions=(
                "Answer personal questions only when supported by the current "
                "conversation or supplied memory. If a personal fact is unsupported, "
                "say it is not stored."
            ),
        )

    async def _runtime(self) -> Any:
        async with self._runtime_lock:
            if self._runtime_lease is None:
                settings = self.runtime_settings_factory()
                self._runtime_lease = await self.runtime_acquirer(settings)
            return self._runtime_lease.runtime

    def _session(
        self, session_id: str, user_id: str, *, runtime: Any | None = None
    ) -> Any:
        kwargs: dict[str, Any] = {
            "conversation_db": self.data_dir / "conversations.db",
            "strict": True,
        }
        if runtime is not None:
            kwargs["runtime"] = runtime
        return self.session_factory(session_id, user_id, **kwargs)

    async def close(self) -> None:
        async with self._runtime_lock:
            lease = self._runtime_lease
            self._runtime_lease = None
            if lease is not None:
                await lease.release()

    async def reset(self) -> None:
        await self.close()

    async def run_turn(
        self, session_id: str, user_id: str, prompt: str
    ) -> TurnObservation:
        session = self._session(session_id, user_id, runtime=await self._runtime())
        recalled: list[dict[str, Any]] = []
        observation: TurnObservation | None = None
        committed = False
        close_failed = False
        try:
            config = session.run_config()
            original = getattr(config, "call_model_input_filter", None)
            if original is not None:

                async def capture(data: Any) -> Any:
                    filtered = await original(data)
                    recalled[:] = _capture_records(filtered)
                    return filtered

                config.call_model_input_filter = capture
            started_at = self.monotonic_clock()
            result = await self.runner.run(
                self.agent, prompt, session=session, run_config=config
            )
            finished_at = self.monotonic_clock()
            committed = True
            elapsed_ms = (finished_at - started_at) * 1000
            answer_latency_ms = (
                elapsed_ms if math.isfinite(elapsed_ms) and elapsed_ms >= 0 else 0.0
            )
            final_output = str(result.final_output)
            warning: dict[str, str] | None = None
            try:
                items = await session.get_items()
            except Exception:
                answer_latency_persistable = False
                items = []
                messages = [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": final_output},
                ]
                warning = {
                    "code": "inspector_unavailable",
                    "message": (
                        "The turn completed, but memory inspection is unavailable."
                    ),
                }
            else:
                answer_latency_persistable = True
                messages = [value for item in items if (value := serialize_item(item))]
            observation = TurnObservation(
                final_output=final_output,
                messages=messages,
                sqlite_item_count=len(items),
                recalled=recalled,
                lifecycle=[],
                phases=[
                    "sqlite_history",
                    "bounded_recall",
                    "agent_call",
                ],
                answer_latency_ms=answer_latency_ms,
                answer_latency_persistable=answer_latency_persistable,
                memory_sync_pending=True,
                warning=warning,
            )
        finally:
            try:
                await session.close()
            except Exception:
                close_failed = True
        if observation is None:
            raise RuntimeError("Agent turn did not produce an observation")
        if committed and close_failed:
            observation.warning = {
                "code": "inspector_unavailable",
                "message": "The turn completed, but memory inspection is unavailable.",
            }
        return observation

    async def sync_lifecycle(
        self, session_id: str, user_id: str
    ) -> list[dict[str, Any]]:
        """Cross the user's write barrier, then return the durable lifecycle."""
        session = self._session(session_id, user_id, runtime=await self._runtime())
        try:
            flushed = await session.flush_memory()
            if flushed is not True:
                raise RuntimeError("Memory synchronization failed")
            history = await session.memory_history(include_invalidated=True, limit=100)
            return [serialize_belief(item) for item in (history or [])]
        finally:
            await session.close()

    async def read_session(
        self,
        session_id: str,
        user_id: str,
        *,
        include_lifecycle: bool = True,
    ) -> dict[str, Any]:
        runtime = await self._runtime() if include_lifecycle else None
        session = self._session(session_id, user_id, runtime=runtime)
        try:
            items = await session.get_items()
            history = (
                await session.memory_history(include_invalidated=True, limit=100)
                if include_lifecycle
                else []
            )
            return {
                "messages": [
                    value for item in items if (value := serialize_item(item))
                ],
                "sqlite_item_count": len(items),
                "lifecycle": [serialize_belief(item) for item in (history or [])],
            }
        finally:
            await session.close()

    async def clear_session(self, session_id: str, user_id: str) -> None:
        session = self._session(session_id, user_id)
        try:
            await session.clear_session()
        finally:
            await session.close()

    async def clear_user_memory(self, session_id: str, user_id: str) -> int:
        session = self._session(session_id, user_id, runtime=await self._runtime())
        try:
            deleted = await session.clear_memory()
            if not isinstance(deleted, int) or isinstance(deleted, bool) or deleted < 0:
                raise RuntimeError(
                    "Memory deletion did not return a nonnegative deletion count"
                )
            return deleted
        finally:
            await session.close()
