"""TinyFish Research: a cited report on a question."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, DropdownInput, MultilineInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish._common import make_client, resolve_api_key


class TinyFishResearchComponent(Component):
    display_name = "TinyFish Research"
    description = "Searches, reads sources and writes a cited report. Slow (minutes) and billed per run."
    documentation = "https://docs.tinyfish.ai"
    icon = "book-marked"
    name = "TinyFishResearch"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        MultilineInput(name="query", display_name="Question"),
        DropdownInput(name="mode", display_name="Depth", options=["deep", "max"], value="deep",
                      info="Billed per run when it completes (TinyFish lists $2 for deep, $3 for max)."),
        BoolInput(name="confirm_cost", display_name="I understand this run is billed", value=False,
                  info="Must be ticked. Stops an accidental paid run."),
    ]
    outputs = [
        Output(display_name="Report", name="report", method="report", group_outputs=True),
        Output(display_name="Sources", name="sources", method="sources", group_outputs=True),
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
        if not self.confirm_cost:
            msg = "Tick 'I understand this run is billed' to start a paid research run."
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
        self.status = f"report ready, {len(self._citations(detail))} sources"
        text = self._text(detail)
        cites = self._citations(detail)
        if cites:
            # The report cites [1], [2]... in this order, so list them for the markers to mean something.
            text += "\n\n## Sources\n\n" + "\n".join(f"{i}. {url}" for i, url in enumerate(cites, 1))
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
