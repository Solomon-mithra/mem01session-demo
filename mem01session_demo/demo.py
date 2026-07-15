"""Checkpointed three-conversation proof state."""

from __future__ import annotations

import asyncio
import json
import math
import numbers
import os
import tempfile
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

MEMORY_QUESTION = "Where do I live now, and what was my earlier monthly rent?"
SAFETY_QUESTION = "What is my sister's name?"
TRANSIENT_CHAT_FIELDS = {
    "messages",
    "sqlite_item_count",
    "recalled",
    "lifecycle",
    "phases",
    "warning",
    "final_output",
    "answer_latency_ms",
    "answer_latency_persistable",
    "memory_sync_pending",
}
SEEDS = (
    (
        "01",
        "01 · New York & rent",
        "I live in New York City and my monthly rent is $2,400.",
    ),
    ("02", "02 · Moved to San Francisco", "I moved to San Francisco."),
)


class UnknownConversationError(LookupError):
    """Raised when a requested conversation is absent from the manifest."""


class DemoStore:
    def __init__(
        self, data_dir: Path, memory: Any, lock: asyncio.Lock | None = None
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.data_dir / "demo.json"
        self.memory = memory
        self.lock = lock or asyncio.Lock()

    def _new_manifest(self, *, guided: bool = True) -> dict[str, Any]:
        suffixes = [uuid4().hex[:10] for _ in range(3)]
        manifest: dict[str, Any] = {
            "version": 2,
            "user_id": f"demo-user-{uuid4().hex[:12]}",
            "selected_session_id": None,
            "completed_seed_steps": [],
            "auto_initialize": guided,
            "chats": [],
        }
        if guided:
            manifest["selected_session_id"] = f"friday-{suffixes[2]}"
            manifest["chats"] = [
                {
                    "session_id": f"monday-{suffixes[0]}",
                    "label": SEEDS[0][1],
                    "kind": "guided",
                    "answer_latencies_ms": {},
                },
                {
                    "session_id": f"wednesday-{suffixes[1]}",
                    "label": SEEDS[1][1],
                    "kind": "guided",
                    "answer_latencies_ms": {},
                },
                {
                    "session_id": f"friday-{suffixes[2]}",
                    "label": "03 · Ask memory",
                    "kind": "guided",
                    "suggestion": MEMORY_QUESTION,
                    "answer_latencies_ms": {},
                },
            ]
        return manifest

    def _load(self) -> dict[str, Any]:
        if self.manifest_path.exists():
            loaded = cast(
                dict[str, Any],
                json.loads(self.manifest_path.read_text(encoding="utf-8")),
            )
        else:
            loaded = self._new_manifest()
        manifest = self._migrate_manifest(loaded)
        if manifest != loaded or not self.manifest_path.exists():
            self._save(manifest)
        return manifest

    def _migrate_manifest(self, loaded: dict[str, Any]) -> dict[str, Any]:
        manifest = {
            key: self._sanitize_metadata(value)
            for key, value in loaded.items()
            if not self._sensitive_key(key) and key != "chats"
        }
        manifest["version"] = 2
        manifest["auto_initialize"] = loaded.get("auto_initialize", True) is True
        chats: list[dict[str, Any]] = []
        raw_chats = loaded.get("chats", [])
        if isinstance(raw_chats, list):
            for raw_chat in raw_chats:
                if not isinstance(raw_chat, dict):
                    continue
                chat = {
                    key: self._sanitize_metadata(value)
                    for key, value in raw_chat.items()
                    if key not in TRANSIENT_CHAT_FIELDS
                    and key != "answer_latencies_ms"
                    and not self._sensitive_key(key)
                }
                chat["answer_latencies_ms"] = self._valid_latencies(
                    raw_chat.get("answer_latencies_ms")
                    if loaded.get("version") == 2
                    else None
                )
                chats.append(chat)
        manifest["chats"] = chats
        return manifest

    def _sanitize_metadata(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: self._sanitize_metadata(item)
                for key, item in value.items()
                if key not in TRANSIENT_CHAT_FIELDS and not self._sensitive_key(key)
            }
        if isinstance(value, list):
            return [self._sanitize_metadata(item) for item in value]
        return value

    @staticmethod
    def _sensitive_key(key: Any) -> bool:
        if not isinstance(key, str):
            return True
        upper = key.upper()
        return any(
            marker in upper
            for marker in ("API_KEY", "DATABASE_URL", "PASSWORD", "SECRET", "TOKEN")
        )

    @staticmethod
    def _valid_latencies(value: Any) -> dict[str, float]:
        if not isinstance(value, dict):
            return {}
        clean: dict[str, float] = {}
        for key, latency in value.items():
            valid_key = isinstance(key, str) and (
                (key.startswith("id:") and bool(key[3:]))
                or (key.startswith("ordinal:") and key[8:].isdigit())
            )
            valid_value = (
                isinstance(latency, numbers.Real)
                and not isinstance(latency, bool)
                and math.isfinite(float(latency))
                and float(latency) >= 0
            )
            if valid_key and valid_value:
                clean[key] = float(latency)
        return clean

    @staticmethod
    def _assistant_key(messages: Any) -> str | None:
        if not isinstance(messages, list):
            return None
        last_key: str | None = None
        assistant_index = -1
        for message in messages:
            if not isinstance(message, dict) or message.get("role") != "assistant":
                continue
            assistant_index += 1
            message_id = message.get("id")
            last_key = (
                f"id:{message_id}"
                if isinstance(message_id, str) and message_id
                else f"ordinal:{assistant_index}"
            )
        return last_key

    def _record_latency(self, chat: dict[str, Any], observation: Any) -> bool:
        dump = getattr(observation, "model_dump", None)
        if not callable(dump):
            return False
        payload = dump()
        if payload.get("answer_latency_persistable") is not True:
            return False
        latency = payload.get("answer_latency_ms")
        key = self._assistant_key(payload.get("messages"))
        valid = self._valid_latencies({key: latency}) if key is not None else {}
        chat.setdefault("answer_latencies_ms", {}).update(valid)
        return bool(valid)

    def _save(self, manifest: dict[str, Any]) -> None:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.data_dir, delete=False
        ) as file:
            json.dump(manifest, file, indent=2)
            temp = Path(file.name)
        os.replace(temp, self.manifest_path)

    async def initialize(self, *, locked: bool = False) -> dict[str, Any]:
        if not locked:
            async with self.lock:
                return await self.initialize(locked=True)
        manifest = self._load()
        if not manifest["chats"] or not manifest["auto_initialize"]:
            manifest = self._new_manifest()
            self._save(manifest)
        for index, (step, _label, prompt) in enumerate(SEEDS):
            if step in manifest["completed_seed_steps"]:
                continue
            observation = await self.memory.run_turn(
                manifest["chats"][index]["session_id"], manifest["user_id"], prompt
            )
            await self.memory.sync_lifecycle(
                manifest["chats"][index]["session_id"], manifest["user_id"]
            )
            manifest["completed_seed_steps"].append(step)
            self._save(manifest)
            if self._record_latency(manifest["chats"][index], observation):
                self._save(manifest)
        return await self.snapshot(manifest=manifest)

    async def snapshot(
        self,
        *,
        manifest: dict[str, Any] | None = None,
        include_lifecycle: bool = True,
    ) -> dict[str, Any]:
        manifest = manifest or self._load()
        chats = []
        for chat in manifest["chats"]:
            observed = await self.memory.read_session(
                chat["session_id"],
                manifest["user_id"],
                include_lifecycle=False,
            )
            chats.append({**chat, **observed})
        lifecycle: list[dict[str, Any]] = []
        if include_lifecycle and chats:
            lifecycle = await self.memory.sync_lifecycle(
                chats[0]["session_id"], manifest["user_id"]
            )
        for chat in chats:
            chat["lifecycle"] = lifecycle
        return {
            "initialized": len(manifest["completed_seed_steps"]) == 2,
            "auto_initialize": manifest["auto_initialize"],
            "user_id": manifest["user_id"],
            "selected_session_id": manifest["selected_session_id"],
            "chats": chats,
        }

    async def new_session(self, *, locked: bool = False) -> dict[str, Any]:
        if not locked:
            async with self.lock:
                return await self.new_session(locked=True)
        manifest = self._load()
        custom_count = sum(chat.get("kind") == "custom" for chat in manifest["chats"])
        chat = {
            "session_id": f"chat-{uuid4().hex[:10]}",
            "label": f"New session {custom_count + 1}",
            "kind": "custom",
            "answer_latencies_ms": {},
        }
        manifest["chats"].append(chat)
        manifest["selected_session_id"] = chat["session_id"]
        self._save(manifest)
        return {**chat, "messages": [], "sqlite_item_count": 0, "lifecycle": []}

    async def delete_session(
        self, session_id: str, *, locked: bool = False
    ) -> dict[str, Any]:
        if not locked:
            async with self.lock:
                return await self.delete_session(session_id, locked=True)
        manifest = self._load()
        index = next(
            (
                position
                for position, chat in enumerate(manifest["chats"])
                if chat["session_id"] == session_id
            ),
            None,
        )
        if index is None:
            raise UnknownConversationError("Unknown conversation")
        await self.memory.clear_session(session_id, manifest["user_id"])
        manifest["chats"].pop(index)
        if manifest["selected_session_id"] == session_id:
            if index < len(manifest["chats"]):
                manifest["selected_session_id"] = manifest["chats"][index]["session_id"]
            elif manifest["chats"]:
                manifest["selected_session_id"] = manifest["chats"][-1]["session_id"]
            else:
                manifest["selected_session_id"] = None
        self._save(manifest)
        return await self.snapshot(manifest=manifest, include_lifecycle=False)

    async def clear_all_data(self, *, locked: bool = False) -> dict[str, Any]:
        if not locked:
            async with self.lock:
                return await self.clear_all_data(locked=True)
        manifest = self._load()
        user_id = manifest["user_id"]
        session_ids = [chat["session_id"] for chat in manifest["chats"]]
        for session_id in session_ids:
            await self.memory.clear_session(session_id, user_id)
        durable_session_id = session_ids[0] if session_ids else "demo-clear-all"
        await self.memory.clear_user_memory(durable_session_id, user_id)
        fresh_manifest = self._new_manifest(guided=False)
        self._save(fresh_manifest)
        return await self.snapshot(
            manifest=fresh_manifest,
            include_lifecycle=False,
        )

    async def run_and_record_turn(
        self, session_id: str, prompt: str, *, locked: bool = False
    ) -> Any:
        if not locked:
            async with self.lock:
                return await self.run_and_record_turn(session_id, prompt, locked=True)
        manifest = self._load()
        chat = next(
            (item for item in manifest["chats"] if item["session_id"] == session_id),
            None,
        )
        if chat is None:
            raise UnknownConversationError("Unknown conversation")
        observation = await self.memory.run_turn(
            session_id, manifest["user_id"], prompt
        )
        self._record_latency(chat, observation)
        self._save(manifest)
        return observation

    def user_id(self) -> str:
        return str(self._load()["user_id"])

    def answer_latencies(self, session_id: str) -> dict[str, float]:
        chat = next(
            (
                item
                for item in self._load()["chats"]
                if item["session_id"] == session_id
            ),
            None,
        )
        if chat is None:
            return {}
        return self._valid_latencies(chat.get("answer_latencies_ms"))
