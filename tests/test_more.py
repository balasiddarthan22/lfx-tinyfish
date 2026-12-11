"""Offline tests for Monitor, Research, Dataset and Wallet. A fake client stands in for TinyFish."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import pytest

from lfx_tinyfish._common import check_cron
from lfx_tinyfish.components.tinyfish.dataset import TinyFishDatasetComponent, build_dataset
from lfx_tinyfish.components.tinyfish.monitor import TinyFishMonitorComponent, summarize_run
from lfx_tinyfish.components.tinyfish.research import TinyFishResearchComponent
from lfx_tinyfish.components.tinyfish.wallet import TinyFishWalletComponent


def make(cls, client, **fields):
    c = cls()
    for k, v in fields.items():
        setattr(c, k, v)
    c._make_client = lambda: client
    return c


# ---- cron guard ------------------------------------------------------------

@pytest.mark.parametrize("expr", ["0 9 * * *", "*/15 * * * *", "30 */2 * * 1-5"])
def test_cron_accepts_sane_schedules(expr):
    assert check_cron(expr) == expr


@pytest.mark.parametrize("expr", ["* * * * *", "*/5 * * * *", "0 9 * *", ""])
def test_cron_refuses_fast_or_malformed(expr):
    with pytest.raises(ValueError):
        check_cron(expr)


# ---- monitor ---------------------------------------------------------------

def monitor_obj(status="active"):
    return NS(id="m1", name="n", type="fetch", status=status, schedule_cron="0 9 * * *", last_error=None)


def fetch_run(baseline, not_modified):
    res = NS(not_modified=not_modified, text="hello", title="T")
    return NS(id="r1", is_baseline=baseline, results=[res], errors=[])


class FakeMonitors:
    def __init__(self):
        self.calls = []

    def create(self, kind, config, cron, **kw):
        self.calls.append(("create", kind, config, cron, kw))
        return NS(monitor=monitor_obj(), run=fetch_run(True, None))

    def get(self, mid):
        return monitor_obj()

    def run(self, mid):
        return NS(run=fetch_run(False, False))

    def pause(self, mid):
        return monitor_obj("paused")

    def resume(self, mid):
        return monitor_obj()

    def cancel(self, mid):
        self.calls.append(("cancel", mid))


def test_summarize_flags_baseline_and_change():
    assert summarize_run(fetch_run(True, None))["changed"] is False
    assert summarize_run(fetch_run(False, False))["changed"] is True
    assert summarize_run(fetch_run(False, True))["changed"] is False


def test_summarize_search_run_uses_new_positions():
    run = NS(id="r", new_result_positions=[2], results=[NS(model_dump=lambda: {"url": "https://x.com"})])
    assert summarize_run(run)["changed"] is True


def base_monitor(client, **kw):
    fields = dict(api_key="k", action="create and check now", target_type="page", target="https://a.com",
                  schedule_cron="0 9 * * *", monitor_name="", webhook_url="", monitor_id="")
    return make(TinyFishMonitorComponent, client, **{**fields, **kw})


def test_monitor_create_sends_page_config_and_schedule():
    client = NS(monitors=FakeMonitors())
    out = asyncio.run(base_monitor(client).act())
    assert client.monitors.calls[0][:4] == ("create", "fetch", {"url": "https://a.com"}, "0 9 * * *")
    assert out.data["run"]["is_baseline"] is True


def test_monitor_create_refuses_fast_schedule_and_bad_url():
    client = NS(monitors=FakeMonitors())
    with pytest.raises(ValueError, match="often"):
        asyncio.run(base_monitor(client, schedule_cron="* * * * *").act())
    with pytest.raises(ValueError, match="full URL"):
        asyncio.run(base_monitor(client, target="a.com").act())
    assert client.monitors.calls == []


def test_monitor_actions_need_an_id_and_work():
    client = NS(monitors=FakeMonitors())
    with pytest.raises(ValueError, match="Monitor ID"):
        asyncio.run(base_monitor(client, action="check now").act())
    out = asyncio.run(base_monitor(client, action="check now", monitor_id="m1").act())
    assert out.data["run"]["changed"] is True
    assert asyncio.run(base_monitor(client, action="pause", monitor_id="m1").act()).data["monitor"]["status"] == "paused"
    assert asyncio.run(base_monitor(client, action="delete", monitor_id="m1").act()).data == {"deleted": "m1"}


# ---- research --------------------------------------------------------------

def research_client(status="COMPLETED"):
    detail = NS(status=status, error=NS(message="boom"), quick_result_summary="short",
                deep_result=NS(result="Full report", citations=["https://s1.com", "https://s2.com"]))
    calls = []

    def run(**kw):
        calls.append(kw)
        return detail

    return NS(research=NS(run=run)), calls



def test_research_returns_report_and_sources():
    client, calls = research_client()
    c = make(TinyFishResearchComponent, client, api_key="k", query="q", mode="max")
    assert asyncio.run(c.report()).text.startswith("Full report")
    assert [d.data["url"] for d in asyncio.run(c.sources())] == ["https://s1.com", "https://s2.com"]
    assert calls[0] == {"query": "q", "mode": "max"}


def test_research_failure_is_loud():
    client, _ = research_client("FAILED")
    c = make(TinyFishResearchComponent, client, api_key="k", query="q", mode="deep")
    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(c.report())


# ---- dataset ---------------------------------------------------------------

class FakeDatasets:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.cancelled = []

    def _ds(self, status):
        return NS(id="d1", status=status, run=NS(id="run1"))

    def create(self, **kw):
        self.created = kw
        return self._ds(self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0])

    def get(self, did):
        return self._ds(self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0])

    def rows(self, did, limit=None):
        return NS(columns=[NS(name="name")], rows=[NS(data={"name": "A"}), NS(data={"name": "B"})])

    def cancel_run(self, did, rid):
        self.cancelled.append((did, rid))


def test_dataset_polls_until_ready():
    fake = FakeDatasets(["populating", "populating", "ready"])
    out = build_dataset(NS(datasets=fake), "p", 2, 60, 0, sleep=lambda s: None)
    assert out["rows"] == [{"name": "A"}, {"name": "B"}] and fake.created["populate"] is True


def test_dataset_timeout_cancels_the_run():
    fake = FakeDatasets(["populating"])
    ticks = iter(range(0, 1000, 100))
    with pytest.raises(TimeoutError, match="cancelled"):
        build_dataset(NS(datasets=fake), "p", 2, 150, 0, sleep=lambda s: None, clock=lambda: next(ticks))
    assert fake.cancelled == [("d1", "run1")]


def test_dataset_failed_status_raises():
    with pytest.raises(RuntimeError, match="failed"):
        build_dataset(NS(datasets=FakeDatasets(["failed"])), "p", 2, 60, 0, sleep=lambda s: None)


def test_dataset_component_guards():
    client = NS(datasets=FakeDatasets(["ready"]))
    base = dict(api_key="k", prompt="roasters", target_rows=5, timeout_seconds=60)
    with pytest.raises(ValueError, match="between"):
        asyncio.run(make(TinyFishDatasetComponent, client, **{**base, "target_rows": 99}).build_rows())
    out = asyncio.run(make(TinyFishDatasetComponent, client, **base).build_rows())
    assert [d.data for d in out] == [{"name": "A"}, {"name": "B"}]


# ---- wallet ----------------------------------------------------------------

def test_wallet_returns_balance_text():
    client = NS(wallet=NS(get=lambda: NS(available_balance="4.20", currency="USD")))
    assert asyncio.run(make(TinyFishWalletComponent, client, api_key="k").balance()).text == "4.20 USD"


# ---- no double billing when both output ports are connected ----------------

def test_research_both_ports_make_one_billed_run():
    client, calls = research_client()
    c = make(TinyFishResearchComponent, client, api_key="k", query="q", mode="deep")
    asyncio.run(c.report())
    asyncio.run(c.sources())
    assert len(calls) == 1


def test_research_changed_question_runs_again():
    client, calls = research_client()
    c = make(TinyFishResearchComponent, client, api_key="k", query="q", mode="deep")
    asyncio.run(c.report())
    c.query = "a different question"
    asyncio.run(c.report())
    assert len(calls) == 2


def test_search_both_ports_make_one_call():
    from lfx_tinyfish.components.tinyfish.search import TinyFishSearchComponent

    n = {"calls": 0}

    def query(q, domain_type=None):
        n["calls"] += 1
        return NS(results=[NS(model_dump=lambda: {"title": "t", "url": "https://r.com"})])

    c = make(TinyFishSearchComponent, NS(search=NS(query=query)), api_key="k", query="pens",
             domain_type="web", max_results=5)
    asyncio.run(c.search())
    asyncio.run(c.urls_text())
    assert n["calls"] == 1


def test_report_lists_its_sources_in_citation_order():
    from lfx_tinyfish.components.tinyfish import TinyFishResearchComponent

    detail = NS(status="COMPLETED", error=None, quick_result_summary="",
                deep_result=NS(result="Body [1][2]", citations=["https://one.example", "https://two.example"]))
    c = TinyFishResearchComponent()
    for k, v in dict(api_key="k", query="q", mode="deep").items():
        setattr(c, k, v)
    c._make_client = lambda: NS(research=NS(run=lambda **kw: detail))
    text = asyncio.run(c.report()).text
    assert text.endswith("SOURCES\n\n1. https://one.example\n2. https://two.example")


def test_plain_report_removes_markdown_symbols_and_keeps_the_content():
    from lfx_tinyfish._common import plain_report

    out = plain_report("# Title\n\nSome **bold** and *soft* text [1].\n\n---\n\n"
                       "| Stall | Price |\n|---|---|\n| **A** | S$5 [2] |\n\n### Next\n* one\n* two")

    assert out == "TITLE\n\nSome bold and soft text [1].\n\n- A\n    - Price: S$5 [2]\n\nNext:\n\n- one\n- two"


def test_fetch_preview_skips_tables_and_symbols():
    from lfx_tinyfish._common import readable_preview

    sentence = "**Marina Bay Sands** is an integrated resort fronting [Marina Bay](https://x) in Singapore, opened in 2010.[1]"
    out = readable_preview("From Wikipedia\n\n| Name | |\n| --- | --- |\n\n## History\n\n" + sentence)

    assert out == "Marina Bay Sands is an integrated resort fronting Marina Bay in Singapore, opened in 2010."


def test_paid_and_wallet_components_work_as_tools_without_exposing_spend_settings():
    from lfx_tinyfish.components.tinyfish.wallet import TinyFishWalletComponent

    expected = {
        TinyFishWalletComponent: {"reason"},
        TinyFishResearchComponent: {"query"},
        TinyFishDatasetComponent: {"prompt"},
        TinyFishMonitorComponent: {"action", "target_type", "target", "monitor_id"},
    }
    for component, arguments in expected.items():
        tools = asyncio.run(component(api_key="k").to_toolkit())
        assert len(tools) == 1, component.__name__  # a second tool could start a second paid run
        assert set(tools[0].args) == arguments, component.__name__


def test_tool_names_say_tinyfish_and_still_run():
    from lfx_tinyfish.components.tinyfish.agent import TinyFishAgentComponent
    from lfx_tinyfish.components.tinyfish.reader import TinyFishSmartReaderComponent
    from lfx_tinyfish.components.tinyfish.search import TinyFishSearchComponent
    from lfx_tinyfish.components.tinyfish.wallet import TinyFishWalletComponent

    components = [TinyFishAgentComponent, TinyFishSmartReaderComponent, TinyFishSearchComponent,
                  TinyFishWalletComponent, TinyFishResearchComponent, TinyFishDatasetComponent, TinyFishMonitorComponent]
    names = [t.name for c in components for t in asyncio.run(c(api_key="k").to_toolkit())]
    assert names == ["tinyfish_agent", "tinyfish_smart_reader", "tinyfish_search", "tinyfish_wallet",
                     "tinyfish_research", "tinyfish_dataset", "tinyfish_monitor"]

    client = NS(wallet=NS(get=lambda: NS(available_balance="4.20", currency="USD")))
    TinyFishWalletComponent._make_client, original = lambda self: client, TinyFishWalletComponent._make_client
    try:
        tool = asyncio.run(TinyFishWalletComponent(api_key="k").to_toolkit())[0]
        assert "4.20 USD" in str(asyncio.run(tool.ainvoke({"reason": "check"})))
    finally:
        TinyFishWalletComponent._make_client = original
