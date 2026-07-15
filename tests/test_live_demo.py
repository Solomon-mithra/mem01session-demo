from __future__ import annotations

import os
from uuid import uuid4

import pytest

from mem01session_demo.memory import MemoryService


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_nyc_to_sf_memory_proof(tmp_path):
    if os.getenv("MEM01SESSION_DEMO_LIVE") != "1":
        pytest.skip("set MEM01SESSION_DEMO_LIVE=1 to run the real proof")
    if not os.getenv("OPENAI_API_KEY") or not os.getenv("DATABASE_URL"):
        pytest.skip("the live proof requires OPENAI_API_KEY and DATABASE_URL")

    service = MemoryService(tmp_path)
    try:
        user_id = f"live-demo-{uuid4().hex}"
        sessions = [f"live-{uuid4().hex}" for _ in range(3)]
        await service.run_turn(
            sessions[0],
            user_id,
            "I live in New York City and my monthly rent is $2,400.",
        )
        await service.sync_lifecycle(sessions[0], user_id)
        await service.run_turn(sessions[1], user_id, "I moved to San Francisco.")
        await service.sync_lifecycle(sessions[1], user_id)
        before_answer = await service.read_session(
            sessions[2], user_id, include_lifecycle=False
        )
        assert before_answer["messages"] == []
        assert before_answer["sqlite_item_count"] == 0
        result = await service.run_turn(
            sessions[2],
            user_id,
            "Where do I live now, and what was my earlier monthly rent?",
        )

        assert len(set(sessions)) == 3
        assert result.messages[0]["role"] == "user"
        assert result.messages[0]["content"] == (
            "Where do I live now, and what was my earlier monthly rent?"
        )
        assert result.lifecycle == []
        assert result.memory_sync_pending is True
        lifecycle = await service.sync_lifecycle(sessions[2], user_id)
        assert any(
            "san francisco" in str(item.get("content", "")).lower()
            and item.get("status") == "active"
            for item in lifecycle
        )
        nyc_records = [
            item
            for item in lifecycle
            if "new york" in str(item.get("content", "")).lower()
        ]
        if nyc_records:
            assert any(item.get("status") == "superseded" for item in nyc_records)
        evidence = " ".join(str(item) for item in [*result.recalled, *lifecycle])
        assert "2400" in evidence or "2,400" in evidence
        assert "sister" not in evidence.lower()
        print(f"Observed model answer: {result.final_output}")
    finally:
        await service.close()
