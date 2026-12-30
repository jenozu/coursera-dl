"""Create jobs, summarize outcomes (roadmap 1.2, 2.5).

Summary is derived from item rows: downloaded, skipped, failed counts. A job with any failed
item is ``done_with_errors``, never plain ``done`` (audit H-1).
"""

from __future__ import annotations


def summarize(items: list[dict]) -> dict:
    """Count item outcomes.

    Each item has ``status`` (done/skipped/failed/cancelled), ``file`` and ``reason``.
    """

    def count(status: str) -> int:
        return sum(1 for i in items if i.get("status") == status)

    failed = count("failed")
    cancelled = count("cancelled")
    if cancelled:
        state = "cancelled"
    elif failed:
        state = "done_with_errors"
    else:
        state = "done"
    return {
        "downloaded": count("done"),
        "skipped": count("skipped"),
        "failed": failed,
        "cancelled": cancelled,
        "state": state,
        "failures": [
            {"file": i.get("file", ""), "reason": i.get("reason") or "error"}
            for i in items
            if i.get("status") == "failed"
        ],
    }
