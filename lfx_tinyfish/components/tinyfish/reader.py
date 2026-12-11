"""TinyFish Smart Reader: free Fetch first, a browser agent only when Fetch is not enough."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, IntInput, MultilineInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish import _live
from lfx_tinyfish._common import (
    format_answer,
    make_client,
    parse_urls,
    resolve_api_key,
    run_one_agent,
)


def read_one(client: Any, url: str, goal: str, min_chars: int, on_event: Any = None) -> dict[str, Any]:
    """Try Fetch. Escalate to the agent when the page comes back empty, thin or failed."""
    fetch_note = ""
    try:
        resp = client.fetch.get_contents([url])
        hit = resp.results[0] if resp.results else None
        text = (hit.text or "").strip() if hit else ""
        if hit and len(text) >= min_chars:
            return {"url": url, "ok": True, "via": "fetch", "steps": 0, "est_cost_usd": 0.0,
                    "title": hit.title, "result": text}
        err = resp.errors[0].error if resp.errors else None
        fetch_note = str(err) if err else f"only {len(text)} characters came back"
    except Exception as exc:  # noqa: BLE001
        fetch_note = f"{type(exc).__name__}: {exc}"
    record = run_one_agent(client, url, goal, {}, on_event)
    record["via"] = "agent"
    record["fetch_note"] = fetch_note
    return record


class TinyFishSmartReaderComponent(Component):
    display_name = "TinyFish Smart Reader"
    description = (
        "Reads each page with the free Fetch first. If the page is empty or needs a real browser, "
        "it escalates to a browser agent. Each result says which one was used."
    )
    documentation = "https://docs.tinyfish.ai"
    icon = "book-open"
    name = "TinyFishSmartReader"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        MultilineInput(name="urls", tool_mode=True, display_name="Page URLs", info="One full URL per line."),
        MultilineInput(name="goal", tool_mode=True, display_name="Goal (used only if the agent is needed)",
                       info="What to extract when a plain fetch is not enough."),
        BoolInput(name="show_live", display_name="Open Live View", value=False,
                  info="If the agent is needed, show its live browser in a small pop-up window (local Langflow only)."),
        IntInput(name="min_chars", display_name="Min Characters", value=300, advanced=True,
                 info="A fetch shorter than this counts as 'not enough' and escalates."),
        IntInput(name="max_pages", display_name="Max Pages", value=10, advanced=True),
    ]
    outputs = [
        Output(display_name="Answer", name="answer", method="answer", group_outputs=True, tool_mode=False),
        Output(display_name="Pages", name="pages", method="tinyfish_smart_reader", group_outputs=True),
    ]

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    async def read_pages(self) -> list[Data]:
        data = [Data(data=r) for r in await self._records()]
        # Langflow shows ``status`` in place of a list result, so it has to be the rows themselves.
        self.status = data
        return data

    async def answer(self) -> Message:
        text = format_answer(await self._records())
        self.status = text
        return Message(text=text)

    async def _records(self) -> list[dict[str, Any]]:
        """One run per flow run, even when both output ports are connected."""
        key = (self.urls, self.goal, self.min_chars)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        goal = (self.goal or "").strip()
        if not goal:
            msg = "Add a goal (used when the agent is needed)."
            raise ValueError(msg)
        urls = parse_urls(self.urls, limit=max(1, int(self.max_pages)))
        client = self._make_client()

        def show(url: str, kind: str, text: str) -> None:
            note = "browser started" if kind == "watch" else f"> {text}"
            _live.echo(f"{url}: {note}")
            if kind == "watch" and getattr(self, "show_live", False):
                _live.start(url)
                _live.show(url, text)
            _live.log(url, note)
            self.log(f"{url}: {text}")

        async def one(url: str) -> dict[str, Any]:
            try:
                return await asyncio.to_thread(read_one, client, url, goal, int(self.min_chars), show)
            finally:
                _live.finish(url)

        records = await asyncio.gather(*(one(u) for u in urls))
        agent_n = sum(1 for r in records if r["via"] == "agent")
        self.log(f"{len(records) - agent_n} via fetch, {agent_n} via agent")
        self._tf_cache = (key, records)
        return records

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_smart_reader(self) -> list[Data]:
        return await self.read_pages()
