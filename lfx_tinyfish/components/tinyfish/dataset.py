"""TinyFish Dataset: describe a table in words, get rows built from the live web."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import IntInput, MultilineInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish._common import format_record, make_client, resolve_api_key

PRICE_PER_ROW_USD = 0.10  # TinyFish's listed price per complete row
MAX_ROWS = 25
DONE = {"ready", "failed", "cancelled"}


def build_dataset(client: Any, prompt: str, rows: int, timeout_s: int, poll_s: float,
                  sleep: Any = time.sleep, clock: Any = time.monotonic) -> dict[str, Any]:
    ds = client.datasets.create(prompt=prompt, target_rows=rows, populate=True)
    deadline = clock() + timeout_s
    while ds.status not in DONE:
        if clock() > deadline:
            if ds.run is not None:
                client.datasets.cancel_run(ds.id, ds.run.id)
            msg = f"Dataset still building after {timeout_s}s. The run was cancelled. Rows already added are kept and billed."
            raise TimeoutError(msg)
        sleep(poll_s)
        ds = client.datasets.get(ds.id)
    if ds.status != "ready":
        msg = f"Dataset {ds.status}."
        raise RuntimeError(msg)
    got = client.datasets.rows(ds.id, limit=rows)
    return {"dataset_id": ds.id, "columns": [c.name for c in got.columns], "rows": [r.data for r in got.rows]}


class TinyFishDatasetComponent(Component):
    display_name = "TinyFish Dataset"
    description = ("Describe a table in plain words. Agents research the web and fill the rows. Costs money for "
                   "every row: use only when the user asks for a table or list.")
    documentation = "https://docs.tinyfish.ai"
    icon = "table"
    name = "TinyFishDataset"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        MultilineInput(name="prompt", display_name="What table do you want?", tool_mode=True,
                       info="e.g. 'Singapore coffee roasters with name, website and city'."),
        IntInput(name="target_rows", display_name="Rows", value=5,
                 info=f"1 to {MAX_ROWS}. Billed at about ${PRICE_PER_ROW_USD:.2f} per complete row."),
        IntInput(name="timeout_seconds", display_name="Timeout (s)", value=600, advanced=True),
    ]
    outputs = [
        Output(display_name="Answer", name="answer", method="answer", group_outputs=True, tool_mode=False),
        Output(display_name="Rows", name="rows", method="tinyfish_dataset", group_outputs=True),
    ]

    _sleep = staticmethod(time.sleep)

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    def _build(self) -> dict[str, Any]:
        prompt = (self.prompt or "").strip()
        if not prompt:
            msg = "Describe the table you want."
            raise ValueError(msg)
        rows = int(self.target_rows)
        if not 1 <= rows <= MAX_ROWS:
            msg = f"Rows must be between 1 and {MAX_ROWS}."
            raise ValueError(msg)
        return build_dataset(self._make_client(), prompt, rows, int(self.timeout_seconds), 3.0, self._sleep)

    def _build_once(self) -> dict[str, Any]:
        """One billed build per run, even when both outputs are connected."""
        key = (self.prompt, self.target_rows)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        result = self._build()
        self._tf_cache = (key, result)
        return result

    async def answer(self) -> Message:
        rows = (await asyncio.to_thread(self._build_once))["rows"]
        wanted = int(self.target_rows)
        text = format_record(f"{len(rows)} of {wanted} rows found", rows)
        if len(rows) < wanted:
            text += ("\n\nThe run finished with fewer rows than asked. There may not be that many real matches. "
                     "Try a broader description.")
        self.status = text
        return Message(text=text)

    async def build_rows(self) -> list[Data]:
        result = await asyncio.to_thread(self._build_once)
        self.log(f"{len(result['rows'])} of {int(self.target_rows)} rows found")
        data = [Data(data=row) for row in result["rows"]]
        self.status = data
        return data

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_dataset(self) -> list[Data]:
        return await self.build_rows()
