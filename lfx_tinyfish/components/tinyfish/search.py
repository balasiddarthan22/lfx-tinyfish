"""TinyFish Search: live web results for a query."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, IntInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish._common import format_search, make_client, resolve_api_key


class TinyFishSearchComponent(Component):
    display_name = "TinyFish Search"
    description = "Find pages on the live web. Feed the URLs into TinyFish Agent."
    documentation = "https://docs.tinyfish.ai"
    icon = "search"
    name = "TinyFishSearch"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        MessageTextInput(name="query", tool_mode=True, display_name="Query", info="What to search for."),
        DropdownInput(name="domain_type", display_name="Type", options=["web", "news"], value="web"),
        IntInput(name="max_results", display_name="Max Results", value=5, advanced=True),
    ]
    outputs = [
        Output(display_name="Results", name="results", method="tinyfish_search", group_outputs=True),
        Output(display_name="URLs", name="urls", method="urls_text", group_outputs=True, tool_mode=False),
        Output(display_name="Answer", name="answer", method="answer", group_outputs=True, tool_mode=False),
    ]

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    def _query(self) -> list[dict[str, Any]]:
        query = (self.query or "").strip()
        if not query:
            msg = "Add a search query."
            raise ValueError(msg)
        resp = self._make_client().search.query(query, domain_type=self.domain_type)
        rows = [r.model_dump() if hasattr(r, "model_dump") else dict(r) for r in resp.results]
        return rows[: max(1, int(self.max_results))]

    def _rows(self) -> list[dict[str, Any]]:
        """One API call per run, even when both output ports are connected."""
        key = (self.query, self.domain_type, self.max_results)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        rows = self._query()
        self._tf_cache = (key, rows)
        return rows

    async def search(self) -> list[Data]:
        rows = await asyncio.to_thread(self._rows)
        data = [Data(data={k: v for k, v in r.items() if v is not None}) for r in rows]
        self.status = data
        return data

    async def answer(self) -> Message:
        text = format_search(await asyncio.to_thread(self._rows))
        self.status = text
        return Message(text=text)

    async def urls_text(self) -> Message:
        rows = await asyncio.to_thread(self._rows)
        text = "\n".join(r["url"] for r in rows if r.get("url"))
        self.status = text
        return Message(text=text)

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_search(self) -> list[Data]:
        return await self.search()
