"""Shared helpers for the TinyFish Langflow components.

Kept free of Langflow imports so they can be unit tested on their own.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any

from lfx_tinyfish._live import echo

PRICE_PER_STEP_USD = 0.016  # published Agent price; shown as an estimate only
CLIENT_NAME = "langflow"
CLIENT_VERSION = "0.1.0"


def resolve_api_key(value: Any) -> str:
    """Return the API key from a Langflow secret field or TINYFISH_API_KEY."""
    key = value
    if hasattr(key, "get_secret_value"):
        key = key.get_secret_value()
    key = (key or "").strip() if isinstance(key, str) else ""
    if not key:
        key = os.environ.get("TINYFISH_API_KEY", "").strip()
    if not key:
        msg = "No TinyFish API key. Fill the API Key field or set TINYFISH_API_KEY."
        raise ValueError(msg)
    return key


def make_client(api_key: str) -> Any:
    """Build the official TinyFish SDK client, tagged so TinyFish can attribute usage."""
    os.environ.setdefault("TF_CLIENT_NAME", CLIENT_NAME)
    os.environ.setdefault("TF_CLIENT_VERSION", CLIENT_VERSION)
    from tinyfish import TinyFish

    return TinyFish(api_key=api_key)


# Commas are legal inside a URL, so a comma only separates when another URL follows it.
_URL_SPLIT = re.compile(r"\s+|,+(?=\s*(?:https?://|$))", re.IGNORECASE)


def parse_urls(text: str, limit: int) -> list[str]:
    """Split pasted text into unique http(s) URLs, in order, capped at ``limit``."""
    seen: list[str] = []
    for raw in _URL_SPLIT.split(text or ""):
        url = raw.strip()
        if not url:
            continue
        if not url.lower().startswith(("http://", "https://")):
            msg = f"Not a full URL (needs https://): {url}"
            raise ValueError(msg)
        if url not in seen:
            seen.append(url)
    if not seen:
        msg = "Add at least one page URL."
        raise ValueError(msg)
    if len(seen) > limit:
        msg = f"{len(seen)} URLs given but Max Pages is {limit}. Raise Max Pages to run more."
        raise ValueError(msg)
    return seen


def goal_failed(result: Any) -> str | None:
    """COMPLETED only means the browser ran. Return a reason if the goal itself failed."""
    if not isinstance(result, dict):
        return None
    if str(result.get("status", "")).lower() == "failure":
        return str(result.get("reason") or "Agent reported failure")
    if result.get("error"):
        return str(result["error"])
    return None


def run_one_agent(client: Any, url: str, goal: str, options: dict[str, Any], on_event: Any = None) -> dict[str, Any]:
    """Run one agent with live streaming and return a flat, JSON-safe record. Never raises.

    ``on_event(kind, text)`` is called as the run progresses (kind is "watch" with the live
    browser link, or "step" with what the agent is doing), so the UI can show it live.
    ``steps`` counts the progress updates seen, which approximates the billed steps.
    """
    record: dict[str, Any] = {"url": url, "ok": False, "status": "ERROR", "steps": 0}

    def notify(kind: str, text: str) -> None:
        if on_event:
            try:
                on_event(url, kind, text)
            except Exception:  # noqa: BLE001  a display problem must never break a run
                pass

    complete = None
    try:
        echo(f"{url}: connecting to TinyFish")
        began = beat = time.monotonic()
        with client.agent.stream(goal=goal, url=url, **options) as stream:
            echo(f"{url}: connected, waiting for events")
            for event in stream:
                kind = getattr(event.type, "value", str(event.type))
                if kind != "PROGRESS" and (kind != "HEARTBEAT" or time.monotonic() - beat >= 15):
                    beat = time.monotonic()
                    echo(f"{url}: {kind} after {beat - began:.0f}s, run {record.get('run_id') or getattr(event, 'run_id', '?')}")
                if kind == "STARTED":
                    record["run_id"] = event.run_id
                elif kind == "STREAMING_URL":
                    record["streaming_url"] = event.streaming_url
                    notify("watch", event.streaming_url)
                elif kind == "PROGRESS":
                    record["steps"] += 1
                    record["last_step"] = event.purpose
                    notify("step", event.purpose)
                elif kind == "COMPLETE":
                    complete = event
        record["est_cost_usd"] = round(record["steps"] * PRICE_PER_STEP_USD, 4)
        if complete is None:
            record["error"] = "Stream ended without a result"
            return record
        status = getattr(complete.status, "value", str(complete.status))
        record["status"] = status
        if status != "COMPLETED":
            err = getattr(complete, "error", None)
            record["error"] = getattr(err, "message", None) or str(err or status)
            return record
        result = complete.result_json
        reason = goal_failed(result)
        if result is None:
            record["error"] = "Run completed with no result"
        elif reason:
            record["error"] = reason
            record["result"] = result
        else:
            record["ok"] = True
            record["result"] = result
    except Exception as exc:  # noqa: BLE001  one bad page must not sink a batch
        record["error"] = f"{type(exc).__name__}: {exc}"
    return record


ANSWER_TEXT_LIMIT = 1500
FETCH_PREVIEW_LIMIT = 300


def _label(key: Any) -> str:
    return str(key).replace("_", " ").strip().capitalize()


def _bullets(value: Any, indent: str = "") -> list[str]:
    """Turn a JSON-like value into nested Markdown bullets that also read fine as plain text."""
    if isinstance(value, dict):
        items = [(f"{_label(k)}:", v) for k, v in value.items()]
    else:
        items = [(f"Item {i}:", v) for i, v in enumerate(value, 1)]
    lines = []
    for name, v in items:
        if isinstance(v, (dict, list)) and v:
            lines.append(f"{indent}- {name}")
            lines.extend(_bullets(v, indent + "    "))
        else:
            lines.append(f"{indent}- {name} {'(none)' if v in (None, '', [], {}) else v}")
    return lines


def format_answer(records: list[dict[str, Any]]) -> str:
    """Readable Markdown for chat: what came back for each page, plus how it was read and the cost."""
    blocks = []
    for r in records:
        lines = [f"Page: {r['url']}"]
        if r.get("ok"):
            result = r.get("result")
            # A lone {"result": "..."} is already written prose: show it as is, not inside a bullet.
            if isinstance(result, dict) and len(result) == 1:
                only = next(iter(result.values()))
                result = only if isinstance(only, str) else result
            if r.get("via") == "fetch":
                lines.append("Page preview (the free fetch does not read your goal, use the Agent for a direct answer):")
                flat = " ".join(str(result).split())
                cut = len(flat) > FETCH_PREVIEW_LIMIT
                lines.append(flat[:FETCH_PREVIEW_LIMIT] + (" ... (full text in Pages)" if cut else ""))
            elif isinstance(result, str):
                cut = len(result) > ANSWER_TEXT_LIMIT
                lines.append(result[:ANSWER_TEXT_LIMIT] + (" ... (cut short)" if cut else ""))
            elif isinstance(result, (dict, list)):
                lines.append("\n".join(_bullets(result)))
            else:
                lines.append(str(result))
        else:
            lines.append(f"Failed: {r.get('error', 'unknown error')}")
        via = r.get("via", "agent")
        lines.append(f"Read via {via}, {r.get('steps', 0)} steps, est. ${r.get('est_cost_usd', 0.0):.3f}")
        blocks.append("\n\n".join(lines))
    if len(blocks) > 1:
        blocks.insert(0, f"{len(blocks)} pages checked, each answered separately. Sources can disagree.")
    return "\n\n---\n\n".join(blocks)


def format_search(rows: list[dict[str, Any]]) -> str:
    """Numbered list of results: title, link, short description."""
    if not rows:
        return "No results."
    blocks = []
    for i, r in enumerate(rows, 1):
        lines = [f"{i}. {r.get('title') or '(no title)'}"]
        if r.get("url"):
            lines.append(f"    - Link: {r['url']}")
        if r.get("snippet"):
            lines.append(f"    - {' '.join(str(r['snippet']).split())[:200]}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def format_record(title: str, data: Any) -> str:
    """A heading line followed by the values as labelled bullets, with long text cut short."""

    def short(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: short(v) for k, v in value.items()}
        if isinstance(value, list):
            return [short(v) for v in value]
        if isinstance(value, str):
            flat = " ".join(value.split())
            return flat[:300] + (" ... (cut short)" if len(flat) > 300 else "")
        return value

    return title + "\n\n" + "\n".join(_bullets(short(data)) if data else ["(nothing returned)"])


MIN_MONITOR_MINUTES = 15


def check_cron(expr: str) -> str:
    """Accept a 5-field cron expression and refuse schedules that would fire more often than every 15 minutes.

    This is our own cost guard, not a TinyFish rule.
    """
    parts = (expr or "").split()
    if len(parts) != 5:
        msg = "Schedule must be a 5-field cron expression, e.g. '0 9 * * *' (daily at 09:00 UTC)."
        raise ValueError(msg)
    minute = parts[0]
    if minute == "*":
        too_fast = True
    elif minute.startswith("*/") and minute[2:].isdigit():
        too_fast = int(minute[2:]) < MIN_MONITOR_MINUTES
    else:
        too_fast = False
    if too_fast:
        msg = f"Schedule fires more often than every {MIN_MONITOR_MINUTES} minutes. Use a slower schedule."
        raise ValueError(msg)
    return " ".join(parts)
