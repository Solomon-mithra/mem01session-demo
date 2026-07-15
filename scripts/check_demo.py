#!/usr/bin/env python3
"""Non-mutating local HTTP acceptance check."""

from __future__ import annotations

import argparse
import json
import urllib.request


def read(url: str) -> tuple[str, str]:
    with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310
        return response.read().decode(), response.headers.get_content_type()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    page, content_type = read(args.base_url.rstrip("/") + "/")
    status_text, _ = read(args.base_url.rstrip("/") + "/api/status")
    status = json.loads(status_text)
    assert content_type == "text/html"
    assert "Mem01Session" in page and "Developer memory workstation" in page
    assert set(status["configuration"]) == {"ready", "required", "optional"}
    assert all(
        set(item) == {"name", "configured"}
        for item in status["configuration"]["required"]
    )
    combined = page + status_text
    for marker in ("sk-proj-", "postgresql://", "password="):
        assert marker not in combined.lower(), f"unsafe credential marker: {marker}"
    print("Mem01Session demo acceptance check passed")


if __name__ == "__main__":
    main()
