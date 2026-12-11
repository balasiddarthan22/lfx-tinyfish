"""TinyFish Agent: run a real-browser web agent on one or many pages in parallel."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, DropdownInput, IntInput, MultilineInput, Output, SecretStrInput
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

MAX_PARALLEL_CAP = 10


class TinyFishAgentComponent(Component):
    display_name = "TinyFish Agent"
    description = (
        "Say what you want. A real-browser agent finds the pages, opens them (JavaScript, "
        "pop-ups, logins) and returns the result. Several pages run in parallel."
    )
    documentation = "https://docs.tinyfish.ai"
    icon = "globe"
    name = "TinyFishAgent"

    inputs = [
        SecretStrInput(
            name="api_key", advanced=True,
            display_name="TinyFish API Key",
            info="Leave empty to use the TINYFISH_API_KEY environment variable.",
            required=False,
        ),
        MultilineInput(
            name="urls", tool_mode=True, advanced=True,
            display_name="Page URLs",
            info="Optional. One full URL per line. Leave empty and the agent searches the web for your goal.",
        ),
        MultilineInput(
            name="goal", tool_mode=True,
            display_name="Goal",
            info="What the agent should do and return, e.g. 'Return the product name and price as JSON'.",
        ),
        DropdownInput(
            name="browser_profile",
            display_name="Browser",
            options=["lite", "stealth"],
            value="lite",
            info="Use stealth for sites with bot protection (slower).",
        ),
        IntInput(
            name="find_pages",
            display_name="Pages to Find",
            value=3,
            advanced=True,
            info="Only used when Page URLs is empty: how many search results to open (each one costs steps).",
        ),
        IntInput(
            name="max_pages",
            display_name="Max Pages",
            value=10,
            advanced=True,
            info="Safety cap on how many pages one run may open (each page costs steps).",
        ),
        IntInput(
            name="max_parallel",
            display_name="Parallel Agents",
            value=3,
            advanced=True,
            info=f"How many agents run at once (1 to {MAX_PARALLEL_CAP}).",
        ),
        BoolInput(
            name="show_live",
            display_name="Open Live View",
            value=False,
            info="Show each agent's live browser as a small tile in one pop-up window (local Langflow only).",
        ),
        BoolInput(
            name="use_profile",
            display_name="Use Saved Login (TinyProfile)",
            value=False,
            advanced=True,
            info="Reuse a signed-in browser profile saved in your TinyFish account.",
        ),
        BoolInput(
            name="use_vault",
            display_name="Use Vault Credentials",
            value=False,
            advanced=True,
            info="Let TinyFish sign in with a connected password manager. Passwords are never shown to the agent.",
        ),
    ]

    outputs = [
        Output(display_name="Answer", name="answer", method="answer", group_outputs=True, tool_mode=False),
        Output(display_name="Results", name="results", method="tinyfish_agent", group_outputs=True),
    ]

    # Overridden in tests so no network is touched.
    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    def _options(self) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if self.browser_profile == "stealth":
            from tinyfish import BrowserProfile

            options["browser_profile"] = BrowserProfile.STEALTH
        if self.use_profile:
            options["use_profile"] = True
        if self.use_vault:
            options["use_vault"] = True
        return options

    async def run_agents(self) -> list[Data]:
        _live.echo(f"results requested (live view {'on' if self.show_live else 'off'})")
        data = [Data(data=r) for r in await self._records()]
        _live.echo(f"returning {len(data)} results to Langflow")
        # Langflow shows ``status`` in place of a list result, so it has to be the rows themselves.
        self.status = data
        return data

    async def answer(self) -> Message:
        text = format_answer(await self._records_with_feed())
        self.status = text
        return Message(text=text)

    async def _records_with_feed(self) -> list[dict[str, Any]]:
        """Run the agents while keeping a terminal-style log in the chat up to date."""
        self._feed = ["$ tinyfish agent"]
        if not self.is_connected_to_chat_output():
            return await self._records()
        run = asyncio.ensure_future(self._records())
        message, shown = None, 0
        while True:
            finished = run.done()
            if len(self._feed) > shown or finished:
                shown = len(self._feed)
                tail = [] if finished else ["..."]
                text = "```text\n" + "\n".join(self._feed + tail) + "\n```"
                try:
                    if message is None:
                        message = Message(text=text, sender="Machine", sender_name="TinyFish live log",
                                          session_id=getattr(self.graph, "session_id", None) or "")
                    message.text = text
                    message = await self.send_message(message)
                except Exception as exc:  # noqa: BLE001  the log must never break a paid run
                    self.log(f"Could not update the chat log: {exc}")
            if finished:
                return run.result()
            await asyncio.wait({run}, timeout=0.5)

    async def _find_urls(self, client: Any, goal: str, count: int) -> list[str]:
        """No URLs given: search the web for the goal and take the top results."""
        _live.echo(f"searching: {goal}")
        response = await asyncio.to_thread(client.search.query, goal)
        found = [getattr(r, "url", None) for r in response.results]
        urls = list(dict.fromkeys(u for u in found if u and u.startswith(("http://", "https://"))))[:count]
        if not urls:
            msg = "Search found no pages for that goal. Reword it, or add Page URLs."
            raise ValueError(msg)
        feed = getattr(self, "_feed", None)
        if feed is not None:
            feed.append(f"searched the web, opening {len(urls)} pages")
            feed.extend(f"  {u}" for u in urls)
        self.log("Search picked: " + ", ".join(urls))
        return urls

    async def _records(self) -> list[dict[str, Any]]:
        """One paid run per flow run, even when both output ports are connected."""
        key = (self.urls, self.goal, getattr(self, "find_pages", 3), self.browser_profile, self.use_profile, self.use_vault)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        goal = (self.goal or "").strip()
        if not goal:
            msg = "Add a goal for the agent."
            raise ValueError(msg)
        limit = max(1, int(self.max_pages))
        given = (self.urls or "").strip()
        urls = parse_urls(given, limit=limit) if given else []
        parallel = min(max(1, int(self.max_parallel)), MAX_PARALLEL_CAP)

        client = self._make_client()
        if not urls:
            urls = await self._find_urls(client, goal, min(limit, max(1, int(getattr(self, "find_pages", 3)))))
        options = self._options()
        gate = asyncio.Semaphore(parallel)
        live: dict[str, str] = {}
        feed = getattr(self, "_feed", None)

        def show(url: str, kind: str, text: str) -> None:
            """Called from worker threads as each agent runs: surface the live browser link and steps."""
            if feed is not None:
                page = url.split("//", 1)[-1].split("/", 1)[0].removeprefix("www.")[:30]  # the site name
                feed.append(f"[{page}] " + ("browser started" if kind == "watch" else f"> {text}"))
            note = "browser started" if kind == "watch" else f"> {text}"
            _live.echo(f"{url}: {note}")
            _live.log(url, note)
            if kind == "watch":
                live[url] = text
                self.status = "Watch live: " + "  |  ".join(f"{u} -> {w}" for u, w in live.items())
                _live.show(url, text)
            try:
                self.log(f"{url}: {text}")
            except Exception:  # noqa: BLE001
                pass

        async def one(url: str) -> dict[str, Any]:
            _live.echo(f"{url}: waiting for a free agent slot")
            async with gate:
                # The SDK call blocks, so run it off the event loop to keep the editor responsive.
                _live.echo(f"{url}: starting agent")
                if getattr(self, "show_live", False):
                    _live.start(url)
                try:
                    return await asyncio.to_thread(run_one_agent, client, url, goal, options, show)
                finally:
                    _live.finish(url)
                    _live.echo(f"{url}: agent finished")

        records = await asyncio.gather(*(one(u) for u in urls))

        done = sum(1 for r in records if r["ok"])
        steps = sum(r["steps"] for r in records)
        if feed is not None:
            feed.append(f"done: {done}/{len(records)} pages, {steps} steps")
        _live.echo(f"done: {done}/{len(records)} pages, {steps} steps, est. ${steps * 0.016:.3f}")
        self.log(f"{done}/{len(records)} pages succeeded, {steps} steps (est. ${steps * 0.016:.2f})")
        self._tf_cache = (key, records)
        return records

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_agent(self) -> list[Data]:
        return await self.run_agents()
