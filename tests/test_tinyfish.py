"""Offline tests. A fake client stands in for TinyFish, so no network or key is used."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
import threading
import time
from types import SimpleNamespace as NS

import pytest

from lfx_tinyfish import _live
from lfx_tinyfish._common import format_answer
from lfx_tinyfish.components.tinyfish.monitor import plain_text
from lfx_tinyfish._common import goal_failed, parse_urls, resolve_api_key, run_one_agent
from lfx_tinyfish.components.tinyfish.agent import TinyFishAgentComponent
from lfx_tinyfish.components.tinyfish.reader import TinyFishSmartReaderComponent, read_one
from lfx_tinyfish.components.tinyfish.search import TinyFishSearchComponent


def status(name: str):
    return NS(value=name)


class FakeStream:
    def __init__(self, events, error=None):
        self.events, self.error = events, error

    def __enter__(self):
        if self.error:
            raise self.error
        return iter(self.events)

    def __exit__(self, *a):
        return False


def ev(kind, **kw):
    return NS(type=NS(value=kind), **kw)


class FakeAgent:
    """Mimics client.agent.stream(): behaviour(url) returns a run-like object or raises."""

    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []
        self.live = 0
        self.peak = 0
        self.lock = threading.Lock()

    def stream(self, *, goal, url, **kw):
        with self.lock:
            self.live += 1
            self.peak = max(self.peak, self.live)
            self.calls.append((url, goal, kw))
        try:
            time.sleep(0.05)
            try:
                run = self.behaviour(url)
            except Exception as exc:  # noqa: BLE001
                return FakeStream([], error=exc)
            events = [ev("STARTED", run_id=run.run_id), ev("STREAMING_URL", run_id=run.run_id, streaming_url="https://live.example/" + url[8:])]
            events += [ev("PROGRESS", run_id=run.run_id, purpose=f"step {i}") for i in range(run.num_of_steps)]
            events.append(ev("COMPLETE", run_id=run.run_id, status=run.status, result_json=run.result, error=run.error))
            return FakeStream(events)
        finally:
            with self.lock:
                self.live -= 1


def ok(result, steps=4):
    return NS(status=status("COMPLETED"), run_id="r1", result=result, error=None, num_of_steps=steps)


class FakeClient:
    def __init__(self, behaviour=lambda u: ok({"price": "$9"}), fetch=None, search=None):
        self.agent = FakeAgent(behaviour)
        self.fetch = fetch
        self.search = search


def agent_component(client, **fields):
    c = TinyFishAgentComponent()
    defaults = dict(api_key="k", urls="https://a.com\nhttps://b.com", goal="get price",
                    browser_profile="lite", max_pages=10, max_parallel=3, use_profile=False, use_vault=False)
    for k, v in {**defaults, **fields}.items():
        setattr(c, k, v)
    c._make_client = lambda: client
    return c


# ---- helpers ---------------------------------------------------------------

def test_parse_urls_dedupes_and_splits():
    assert parse_urls("https://a.com, https://b.com\nhttps://a.com", 5) == ["https://a.com", "https://b.com"]


@pytest.mark.parametrize("text", ["", "   ", "example.com"])
def test_parse_urls_rejects_bad_input(text):
    with pytest.raises(ValueError):
        parse_urls(text, 5)


def test_parse_urls_enforces_cap():
    with pytest.raises(ValueError, match="Max Pages"):
        parse_urls("https://a.com https://b.com", 1)


def test_goal_failed_detects_soft_failure():
    assert goal_failed({"status": "failure", "reason": "no products"}) == "no products"
    assert goal_failed({"error": "blocked"}) == "blocked"
    assert goal_failed({"price": "$9"}) is None


def test_api_key_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("TINYFISH_API_KEY", "envkey")
    assert resolve_api_key("") == "envkey"
    assert resolve_api_key("fieldkey") == "fieldkey"
    monkeypatch.delenv("TINYFISH_API_KEY")
    with pytest.raises(ValueError, match="API key"):
        resolve_api_key(None)


def test_completed_with_goal_failure_is_not_ok():
    rec = run_one_agent(FakeClient(lambda u: ok({"status": "failure", "reason": "captcha"})), "https://a.com", "g", {})
    assert rec["ok"] is False and rec["error"] == "captcha" and rec["status"] == "COMPLETED"


def test_failed_run_reports_error_and_cost():
    bad = NS(status=status("FAILED"), run_id="r", result=None, error=NS(message="crashed"), num_of_steps=2)
    rec = run_one_agent(FakeClient(lambda u: bad), "https://a.com", "g", {})
    assert rec["ok"] is False and rec["error"] == "crashed" and rec["est_cost_usd"] == 0.032


def test_exception_never_escapes():
    def boom(u):
        raise RuntimeError("network down")

    rec = run_one_agent(FakeClient(boom), "https://a.com", "g", {})
    assert rec["ok"] is False and "network down" in rec["error"]


# ---- agent component -------------------------------------------------------

def test_agent_runs_every_page_and_reports_cost():
    client = FakeClient()
    out = asyncio.run(agent_component(client).run_agents())
    assert [d.data["url"] for d in out] == ["https://a.com", "https://b.com"]
    assert all(d.data["ok"] for d in out)


def test_agent_one_bad_page_does_not_sink_the_batch():
    def behaviour(url):
        if "b.com" in url:
            raise RuntimeError("timeout")
        return ok({"price": "$9"})

    out = asyncio.run(agent_component(FakeClient(behaviour)).run_agents())
    assert [d.data["ok"] for d in out] == [True, False]


def test_agent_respects_parallel_limit():
    urls = "\n".join(f"https://s{i}.com" for i in range(6))
    client = FakeClient()
    asyncio.run(agent_component(client, urls=urls, max_parallel=2).run_agents())
    assert client.agent.peak == 2


def test_agent_actually_runs_in_parallel():
    urls = "\n".join(f"https://s{i}.com" for i in range(4))
    client = FakeClient()
    asyncio.run(agent_component(client, urls=urls, max_parallel=4).run_agents())
    assert client.agent.peak > 1


def test_agent_refuses_over_cap_and_missing_goal():
    with pytest.raises(ValueError, match="Max Pages"):
        asyncio.run(agent_component(FakeClient(), max_pages=1).run_agents())
    with pytest.raises(ValueError, match="goal"):
        asyncio.run(agent_component(FakeClient(), goal="  ").run_agents())


def test_agent_passes_login_and_stealth_options():
    client = FakeClient()
    asyncio.run(agent_component(client, browser_profile="stealth", use_profile=True, use_vault=True).run_agents())
    kw = client.agent.calls[0][2]
    assert kw["use_profile"] is True and kw["use_vault"] is True and "browser_profile" in kw


# ---- smart reader ----------------------------------------------------------

def fetch_with(text=None, error=None):
    def get_contents(urls):
        if error:
            return NS(results=[], errors=[NS(url=urls[0], error=error)])
        return NS(results=[NS(url=urls[0], title="T", text=text)], errors=[])

    return NS(get_contents=get_contents)


def test_reader_uses_free_fetch_when_page_has_content():
    client = FakeClient(fetch=fetch_with("x" * 400))
    rec = read_one(client, "https://a.com", "g", 300)
    assert rec["via"] == "fetch" and rec["est_cost_usd"] == 0.0 and client.agent.calls == []


def test_reader_escalates_when_page_is_thin_or_blocked():
    for fetch in (fetch_with("tiny"), fetch_with(error="timeout")):
        client = FakeClient(fetch=fetch)
        rec = read_one(client, "https://a.com", "g", 300)
        assert rec["via"] == "agent" and rec["ok"] is True and rec["fetch_note"]


def test_reader_component_counts_routes():
    c = TinyFishSmartReaderComponent()
    for k, v in dict(api_key="k", urls="https://a.com", goal="g", min_chars=300, max_pages=10).items():
        setattr(c, k, v)
    c._make_client = lambda: FakeClient(fetch=fetch_with("x" * 400))
    out = asyncio.run(c.read_pages())
    assert out[0].data["via"] == "fetch"


# ---- search ----------------------------------------------------------------

def test_search_returns_rows_and_url_list():
    rows = [NS(model_dump=lambda i=i: {"title": f"t{i}", "url": f"https://r{i}.com", "snippet": None}) for i in range(3)]
    client = FakeClient(search=NS(query=lambda q, domain_type=None: NS(results=rows)))
    c = TinyFishSearchComponent()
    for k, v in dict(api_key="k", query="best pens", domain_type="web", max_results=2).items():
        setattr(c, k, v)
    c._make_client = lambda: client
    out = asyncio.run(c.search())
    assert len(out) == 2 and "snippet" not in out[0].data
    assert asyncio.run(c.urls_text()).text == "https://r0.com\nhttps://r1.com"


def test_stream_records_live_link_and_steps():
    rec = run_one_agent(FakeClient(), "https://a.com", "g", {})
    assert rec["streaming_url"] == "https://live.example/a.com" and rec["steps"] == 4 and rec["last_step"] == "step 3"


def test_on_event_gets_live_link_and_steps_and_errors_in_it_are_ignored():
    seen = []

    def on_event(url, kind, text):
        seen.append((kind, text))
        raise RuntimeError("display broke")

    rec = run_one_agent(FakeClient(), "https://a.com", "g", {}, on_event)
    assert rec["ok"] is True and seen[0][0] == "watch" and [k for k, _ in seen].count("step") == 4


def test_langflow_shows_the_rows_not_a_summary_line():
    c = agent_component(FakeClient(), urls="https://a.com")
    out = asyncio.run(c.run_agents())
    raw = c._build_artifact(out)["raw"]
    assert isinstance(raw, list) and len(raw) == 1


def test_answer_has_result_and_cost_and_does_not_pay_twice():
    client = FakeClient()
    c = agent_component(client, urls="https://a.com")
    asyncio.run(c.run_agents())
    text = asyncio.run(c.answer()).text
    assert "$9" in text and "steps" not in text and "$0.064" not in text  # cost stays in the data output only
    assert len(client.agent.calls) == 1


@pytest.mark.parametrize("wanted", [True, False])
def test_live_view_opens_only_when_asked(monkeypatch, wanted):
    opened = []
    closed = []
    monkeypatch.setattr(_live, "open_window", opened.append)
    monkeypatch.setattr(_live, "close_window", lambda: closed.append(True))
    monkeypatch.setattr(_live, "CLOSE_DELAY", 0.01)
    monkeypatch.setattr(_live, "_log", [])
    monkeypatch.setattr(_live, "_tiles", [])
    monkeypatch.setattr(_live, "_opened_at", -100.0)
    monkeypatch.setattr(_live, "_last_seen", -100.0)
    asyncio.run(agent_component(FakeClient(), show_live=wanted).run_agents())
    assert len(opened) == (1 if wanted else 0)  # two pages share one window
    if wanted:
        time.sleep(0.2)
        assert closed  # the window closes itself once every page is done
        with urllib.request.urlopen(opened[0] + "/state") as resp:
            state = json.load(resp)
        tiles = state["tiles"]
        assert any("> step 0" in line for line in state["log"])
        assert {t["link"] for t in tiles} == {"https://live.example/a.com", "https://live.example/b.com"}
        assert all(t["done"] for t in tiles)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(opened[0].rsplit("/", 1)[0] + "/guess/state")


def test_answer_is_readable_and_feeds_a_live_log_to_chat(monkeypatch):
    sent = []

    async def send(message, **_):
        sent.append(message.text)
        return message

    client = FakeClient(lambda u: ok({"founded_year": 1980, "quotes": [{"author": "A"}]}))
    c = agent_component(client, urls="https://a.com")
    monkeypatch.setattr(c, "is_connected_to_chat_output", lambda: True)
    monkeypatch.setattr(c, "send_message", send)
    text = asyncio.run(c.answer()).text
    assert "Founded year: 1980" in text and "Author: A" in text and "*" not in text and "#" not in text
    assert "> step 3" in sent[-1] and "done: 1/1 pages" in sent[-1]


def test_search_answer_is_readable_and_searches_once():
    calls = []

    def query(q, domain_type=None):
        calls.append(q)
        return NS(results=[NS(model_dump=lambda: {"title": "T", "url": "https://r.com", "snippet": "a\n b"})])

    c = TinyFishSearchComponent()
    for k, v in dict(api_key="k", query="pens", domain_type="web", max_results=2).items():
        setattr(c, k, v)
    c._make_client = lambda: FakeClient(search=NS(query=query))
    asyncio.run(c.search())
    assert asyncio.run(c.answer()).text == "1. T\n    - Link: https://r.com\n    - a b"
    assert len(calls) == 1


def test_agent_finds_its_own_pages_when_no_urls_are_given():
    hits = [NS(url=u) for u in ["https://x.com", "https://x.com", None, "https://y.com", "https://z.com"]]
    client = FakeClient(search=NS(query=lambda q: NS(results=hits)))
    out = asyncio.run(agent_component(client, urls="", find_pages=2).run_agents())
    assert [d.data["url"] for d in out] == ["https://x.com", "https://y.com"]


def test_agent_says_so_when_search_finds_nothing():
    client = FakeClient(search=NS(query=lambda q: NS(results=[])))
    with pytest.raises(ValueError, match="no pages"):
        asyncio.run(agent_component(client, urls="").run_agents())


def test_parse_urls_keeps_commas_that_belong_to_a_url():
    odd = "https://a.com/x-158493,r2255.php"
    assert parse_urls(odd, 5) == [odd]
    assert parse_urls(f"{odd},https://b.com, https://c.com,\n", 5) == [odd, "https://b.com", "https://c.com"]


def test_answer_layout_for_prose_fetch_and_many_pages():
    prose = {"url": "https://a.com", "ok": True, "result": {"result": "**Hours:**\n- 10 to 7"}, "steps": 3}
    fetched = {"url": "https://b.com", "ok": True, "via": "fetch", "result": "word " * 500, "steps": 0}
    one = format_answer([prose])
    assert "Hours:\n- 10 to 7" in one and "Result:" not in one and "pages checked" not in one
    both = format_answer([prose, fetched])
    assert both.startswith("2 pages checked") and "does not answer your goal" in both and len(both) < 1300


def test_monitor_text_is_readable_when_it_arrives_nested():
    nested = {"type": "root", "children": [{"type": "link", "url": "https://x", "text": "Top  story"}, {"text": "Next"}]}
    assert plain_text(nested) == "Top story Next"
