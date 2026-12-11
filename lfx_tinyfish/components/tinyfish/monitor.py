"""TinyFish Monitor: watch a page or a search for changes on a schedule."""

from __future__ import annotations

import asyncio
from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import DropdownInput, MessageTextInput, Output, SecretStrInput
from lfx.schema.data import Data
from lfx.schema.message import Message

from lfx_tinyfish._common import check_cron, format_search, make_client, readable_preview, resolve_api_key

ACTIONS = ["create and check now", "check now", "status", "pause", "resume", "delete"]


def plain_text(value: Any) -> str:
    """Page text can come back as a nested structure: keep only the readable words."""
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, dict):
        value = [v for k, v in value.items() if k not in ("type", "url", "href", "src", "id")]
    if isinstance(value, (list, tuple)):
        return " ".join(filter(None, (plain_text(v) for v in value)))
    return " ".join(value.split()) if isinstance(value, str) else ""


def summarize_run(run: Any) -> dict[str, Any]:
    """Flatten a monitor run. 'changed' is inferred from TinyFish's own flags, not computed here."""
    out: dict[str, Any] = {"run_id": getattr(run, "id", None)}
    if hasattr(run, "is_baseline"):  # page monitor
        results = list(getattr(run, "results", []) or [])
        out["is_baseline"] = bool(run.is_baseline)
        out["changed"] = (not run.is_baseline) and any(r.not_modified is False for r in results)
        out["errors"] = [getattr(e, "error", str(e)) for e in (getattr(run, "errors", []) or [])]
        if results:
            text = results[0].text
            out["title"] = results[0].title
            out["text"] = (text if isinstance(text, str) else plain_text(text))[:4000]
    else:  # search monitor
        new = list(getattr(run, "new_result_positions", []) or [])
        out["changed"] = bool(new)
        out["new_result_positions"] = new
        out["results"] = [r.model_dump() for r in (getattr(run, "results", []) or [])][:10]
    return out


DASHBOARD_URL = "https://agent.tinyfish.ai/monitor"


def describe(monitor: Any) -> dict[str, Any]:
    config = getattr(monitor, "config", None)
    if hasattr(config, "model_dump"):
        config = config.model_dump()
    config = config if isinstance(config, dict) else {}
    return {
        "watching": config.get("url") or config.get("query"),
        "id": monitor.id,
        "name": monitor.name,
        "type": monitor.type,
        "status": monitor.status,
        "schedule_cron": monitor.schedule_cron,
        "last_error": monitor.last_error,
    }


def describe_result(action: str, data: dict[str, Any]) -> str:
    """The monitor outcome in plain sentences."""
    link = f"See your monitors and their history in TinyFish: {DASHBOARD_URL}"
    if "deleted" in data:
        return f"Monitor deleted.\n\nMonitor ID: {data['deleted']}\n\n{link}"
    monitor, run = data.get("monitor") or {}, data.get("run")
    lines = []
    if run:
        if run.get("is_baseline"):
            outcome = "First check done. This copy is saved, and later checks are compared with it."
        elif run.get("changed"):
            outcome = "The page or results CHANGED since the last check."
        else:
            outcome = "No change since the last check."
        lines.append(outcome)
    facts = [("Watching", monitor.get("watching")), ("Page title", (run or {}).get("title")),
             ("Status", monitor.get("status")),
             ("Schedule (cron, UTC)", monitor.get("schedule_cron")), ("Monitor ID", monitor.get("id")),
             ("Last error", monitor.get("last_error"))]
    facts += [("Problem", "; ".join((run or {}).get("errors") or []))]
    lines.append("\n".join(f"- {name}: {value}" for name, value in facts if value))
    if run and run.get("text"):
        lines.append("What the page says now (start only):")
        lines.append(readable_preview(run["text"]))
    if run and run.get("results"):
        lines.append("Top search results now:")
        lines.append(format_search(run["results"][:5]))
    if action == "create and check now":
        lines.append("It keeps running on this schedule. To stop it, set Action to delete and paste the Monitor ID.")
    lines.append(link)
    return "\n\n".join(lines)


class TinyFishMonitorComponent(Component):
    display_name = "TinyFish Monitor"
    description = (
        "Watch a page (or a search) on a schedule and report when it changes. "
        "Create it once, then run 'check now' from a flow, or set a webhook. Creating one costs money on every "
        "run until deleted: create only when the user asks."
    )
    documentation = "https://docs.tinyfish.ai"
    icon = "eye"
    name = "TinyFishMonitor"

    inputs = [
        SecretStrInput(name="api_key", advanced=True, display_name="TinyFish API Key", required=False,
                       info="Leave empty to use the TINYFISH_API_KEY environment variable."),
        DropdownInput(name="action", display_name="Action", tool_mode=True, options=ACTIONS, value="create and check now"),
        DropdownInput(name="target_type", display_name="Watch", tool_mode=True, options=["page", "search"], value="page",
                      info="Used when creating."),
        MessageTextInput(name="target", display_name="Page URL or Search Query", tool_mode=True,
                         info="Used when creating."),
        MessageTextInput(name="schedule_cron", display_name="Schedule (cron, UTC)", value="0 9 * * *",
                         info="5 fields. Faster than every 15 minutes is refused."),
        MessageTextInput(name="monitor_name", display_name="Name", advanced=True),
        MessageTextInput(name="webhook_url", display_name="Webhook URL", advanced=True,
                         info="Optional. TinyFish posts here when it runs."),
        MessageTextInput(name="monitor_id", display_name="Monitor ID", tool_mode=True,
                         info="Required for every action except 'create and check now'."),
    ]
    outputs = [
        Output(display_name="Answer", name="answer", method="answer", group_outputs=True, tool_mode=False),
        Output(display_name="Monitor", name="monitor", method="tinyfish_monitor", group_outputs=True),
    ]

    def _make_client(self) -> Any:
        return make_client(resolve_api_key(self.api_key))

    def _create_config(self) -> tuple[str, dict[str, Any]]:
        target = (self.target or "").strip()
        if not target:
            msg = "Add a page URL or search query to watch."
            raise ValueError(msg)
        if self.target_type == "page":
            if not target.lower().startswith(("http://", "https://")):
                msg = "A page to watch needs a full URL (https://...)."
                raise ValueError(msg)
            return "fetch", {"url": target}
        return "search", {"query": target}

    def _act(self) -> dict[str, Any]:
        client = self._make_client()
        action = self.action
        if action == "create and check now":
            kind, config = self._create_config()
            cron = check_cron(self.schedule_cron)
            created = client.monitors.create(
                kind, config, cron,
                name=(self.monitor_name or None), webhook_url=(self.webhook_url or None),
            )
            return {"monitor": describe(created.monitor), "run": summarize_run(created.run)}
        monitor_id = (self.monitor_id or "").strip()
        if not monitor_id:
            msg = "Add the Monitor ID (shown when you created it)."
            raise ValueError(msg)
        if action == "check now":
            return {"monitor": describe(client.monitors.get(monitor_id)),
                    "run": summarize_run(client.monitors.run(monitor_id).run)}
        if action == "status":
            return {"monitor": describe(client.monitors.get(monitor_id))}
        if action == "pause":
            return {"monitor": describe(client.monitors.pause(monitor_id))}
        if action == "resume":
            return {"monitor": describe(client.monitors.resume(monitor_id))}
        if action == "delete":
            client.monitors.cancel(monitor_id)
            return {"deleted": monitor_id}
        msg = f"Unknown action: {action}"
        raise ValueError(msg)

    def _act_once(self) -> dict[str, Any]:
        """One action per run, so two connected outputs never create two monitors."""
        key = (self.action, self.target_type, self.target, self.schedule_cron, self.monitor_id,
               self.monitor_name, self.webhook_url)
        cached = getattr(self, "_tf_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        data = self._act()
        self._tf_cache = (key, data)
        return data

    async def answer(self) -> Message:
        data = await asyncio.to_thread(self._act_once)
        text = describe_result(self.action, data)
        self.status = text
        return Message(text=text)

    async def act(self) -> Data:
        data = await asyncio.to_thread(self._act_once)
        run = data.get("run") or {}
        self.log("changed" if run.get("changed") else
                 "baseline saved" if run.get("is_baseline") else "no change" if run else "done")
        result = Data(data=data)
        self.status = result
        return result

    # Langflow names the tool after the method, and shows that name in the chat while it runs.
    async def tinyfish_monitor(self) -> Data:
        return await self.act()
