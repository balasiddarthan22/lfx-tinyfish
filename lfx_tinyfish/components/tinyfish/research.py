"""TinyFish Research: a cited report on a question."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, MultilineInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish._common import make_client, plain_report, resolve_api_key


class TinyFishResearchComponent(Component):
    display_name = "TinyFish Research"
    description = ("Searches, reads sources and writes a cited report. Slow (minutes) and costs money on every "
                   "call: use only when the user asks for research or a report.")
    documentation = "https://docs.tinyfish.ai"
    icon = "book-marked"
    name = "TinyFishResearch"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        MultilineInput(name="query", display_name="Question", tool_mode=True),
        DropdownInput(name="mode", display_name="Depth", options=["deep", "max"], value="deep",
                      info="Billed per run when it completes (TinyFish lists $2 for deep, $3 for max)."),
    ]
    outputs = [
        Output(display_name="Report", name="report", method="tinyfish_research", group_outputs=True),
        Output(display_name="Sources", name="sources", method="sources", group_outputs=True, tool_mode=False),
    ]

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    def _run(self) -> Any:
        """One billed run per flow run, even when both output ports are connected."""
        key = ((self.query or "").strip(), self.mode)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        detail = self._run_uncached()
        self._tf_cache = (key, detail)
        return detail

    def _run_uncached(self) -> Any:
        query = (self.query or "").strip()
        if not query:
            msg = "Add a research question."
            raise ValueError(msg)
        detail = self._make_client().research.run(query=query, mode=self.mode)
        if detail.status != "COMPLETED":
            err = getattr(detail, "error", None)
            msg = f"Research {detail.status}: {getattr(err, 'message', None) or 'no report returned'}"
            raise RuntimeError(msg)
        return detail

    @staticmethod
    def _text(detail: Any) -> str:
        deep = getattr(detail, "deep_result", None)
        return (deep.result if deep else None) or detail.quick_result_summary or ""

    async def report(self) -> Message:
        detail = await asyncio.to_thread(self._run)
        text = self._text(detail)
        cites = self._citations(detail)
        if cites:
            # The report cites [1], [2]... in this order, so list them for the markers to mean something.
            text += "\n\n## Sources\n\n" + "\n".join(f"{i}. {url}" for i, url in enumerate(cites, 1))
        text = plain_report(text)
        self.status = text
        return Message(text=text)

    @staticmethod
    def _citations(detail: Any) -> list[str]:
        deep = getattr(detail, "deep_result", None)
        return list(deep.citations) if deep and deep.citations else []

    async def sources(self) -> list[Data]:
        detail = await asyncio.to_thread(self._run)
        data = [Data(data={"url": u}) for u in self._citations(detail)]
        self.status = data
        return data

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_research(self) -> Message:
        return await self.report()
