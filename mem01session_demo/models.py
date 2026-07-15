"""Small typed records shared by the demo layers."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SettingsUpdate(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    remove: list[str] = Field(default_factory=list)


class MessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12_000)


class TurnObservation(BaseModel):
    final_output: str
    messages: list[dict[str, str]]
    sqlite_item_count: int
    recalled: list[dict[str, Any]]
    lifecycle: list[dict[str, Any]]
    phases: list[str]
    answer_latency_ms: float
    answer_latency_persistable: bool
    memory_sync_pending: bool
    warning: dict[str, str] | None = None
