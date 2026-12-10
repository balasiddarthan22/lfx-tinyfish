# Langflow x TinyFish

Langflow's URL component downloads a page's HTML without running its JavaScript. On pages that build their content in the browser, or hide it behind clicks and pop-ups, a flow can get little or nothing and carry on with bad data. **TinyFish Smart Reader** tries TinyFish's free Fetch first and hands the page to a real browser agent when Fetch fails or returns very little text. For content behind clicks, pop-ups or a login, use **TinyFish Agent**.

<!-- Demo: when the recordings exist, add a "## Demo" section here with the uncut run, the 60 to 90 second video and a screenshot, then remove this comment. -->

`lfx-tinyfish` is a TinyFish extension for Langflow that lets your AI flows browse and search the live web.

Seven components that give Langflow flows TinyFish's web tools: a real-browser agent, search, smart reading, page monitoring, research and datasets.

| Component | What it does |
| --- | --- |
| **TinyFish Agent** | Give a goal and page URLs. A browser agent opens each page (JavaScript, pop-ups, saved logins) and returns the result. Several pages run in parallel, each with its own step count and estimated cost. |
| **TinyFish Search** | Live web search. Outputs result rows and a plain URL list you can wire straight into the Agent. |
| **TinyFish Smart Reader** | Tries the free Fetch first. Only if the page is empty, thin or blocked does it send a browser agent. Every result says which route it used. |
| **TinyFish Monitor** | Watch a page or a search on a schedule. Create it, then run "check now" from a flow, or give it a webhook. Schedules faster than every 15 minutes are refused. |
| **TinyFish Research** | A cited report on a question. Slow and billed per run, so it will not start until you tick the cost box. |
| **TinyFish Dataset** | Describe a table in words and agents fill the rows from the live web. Capped at 25 rows, billed per row, and gated by a cost box. |
| **TinyFish Wallet** | Shows your remaining balance, handy for a cost line in a demo. |

## Why Langflow

- People build AI agents and research flows in Langflow, and those often need facts from pages that load with JavaScript or need clicking.
- Its extension system lets a bundle live **inside** the product as native components, with no fork.
- As of December 2026 I found no native TinyFish bundle in Langflow's [bundle list](https://docs.langflow.org/extensions-bundle-list), and no Langflow entry in TinyFish's [integrations repo](https://github.com/tinyfish-io/tinyfish-web-agent-integrations).
- Composio lists a [TinyFish toolkit](https://docs.composio.dev/toolkits/tinyfish) on its own platform, but the Composio components in Langflow (checked in `lfx-bundles` 1.3.18) do not offer TinyFish. This bundle adds native Langflow components with typed fields, parallel pages, a live browser view and a cost estimate per page.

Why not just Langflow's URL component? Langflow already has scrape and search bundles. These components add the part those do not: an agent that clicks, closes pop-ups, and works behind a login, run in parallel across pages.

## Run it

Needs Python 3.10 to 3.13 and a TinyFish API key from https://agent.tinyfish.ai/api-keys. The bundle uses TinyFish's Python SDK, because Langflow components are written in Python.

**Windows (PowerShell).** Langflow has very long file names, so keep the virtual environment on a short path.

```powershell
git clone https://github.com/balasiddarthan22/lfx-tinyfish.git
cd lfx-tinyfish
python -m venv C:\lfv
C:\lfv\Scripts\python.exe -m pip install uv
C:\lfv\Scripts\python.exe -m uv pip install --python C:\lfv\Scripts\python.exe "langflow==1.14.0" -e .
copy .env.example .env
```

**Mac or Linux.**

```bash
git clone https://github.com/balasiddarthan22/lfx-tinyfish.git
cd lfx-tinyfish
python3 -m venv .venv && source .venv/bin/activate
pip install "langflow==1.14.0" -e .
cp .env.example .env
```

Open `.env` and add these settings:

```
TINYFISH_API_KEY=your-key
LANGFLOW_SUPERUSER_PASSWORD=pick-a-password
```

For long Research reports, also add `LANGFLOW_MAX_TEXT_LENGTH=60000`. Langflow otherwise shortens anything over 6,000 characters on screen.

Then start Langflow (`C:\lfv\Scripts\langflow.exe` on Windows):

```bash
langflow run --env-file .env
```

Open http://localhost:7860, log in as `langflow` with your password, and find the components under **Tinyfish** in the sidebar.

Use a key made for this project and rotate it afterwards. Never commit `.env`.

## Try it

**Ask in chat.** Wire `Chat Input` -> **TinyFish Agent** (Goal), then **Answer** -> `Chat Output`. Turn on **Open Live View**, open the Playground and type what you want to find.

**Choose the pages yourself.** Under **Parameters**, add **Page URLs**, one per line.

Leave **Page URLs** empty on the Agent and it searches for your goal, then opens the top results (**Pages to Find**, default 3).

Agent, Smart Reader, Search, Monitor and Dataset each have a data output (for other steps) and an **Answer** output (readable text, ready for Chat Output).

**Logged-in pages:** save a TinyProfile in your TinyFish account, then turn on **Use Saved Login**. Passwords are never typed into a flow.

## Live preview

Each Agent run streams events. Steps appear in the Playground chat and in the terminal running Langflow, and the live window shows the browser itself. The final record also carries `streaming_url`, `steps` and `last_step`.

The live link only works while the run is going. Turn on **Open Live View** to see every running agent as a small live tile in one pop-up window (local Langflow only).

## Use as tools for a Langflow AI agent

Agent, Search and Smart Reader support Langflow's **Tool Mode**, so a Langflow Agent (any LLM) can decide when to search the web or open a page in a real browser. Research, Dataset and Monitor deliberately do not: they spend money or create standing resources, so an LLM should not trigger them on its own.

## Cost and safety

- Agent runs bill your TinyFish wallet per step. Each result shows `steps` and `est_cost_usd`, an estimate at the published per-step rate, not an invoice.
- **Max Pages** caps how many pages one run may open (default 10).
- `COMPLETED` only means the browser finished. A goal the agent could not meet is marked `ok: false` with the reason.
- One failing page never fails the whole batch.

## Development

```bash
pip install -e ".[test]"
python -m pytest                              # offline, uses a fake client
lfx extension validate lfx_tinyfish --execute-imports
```

## Honest limits

- Run by hand in Langflow 1.14.0 on Windows against live TinyFish: Wallet, Search, Agent (including from chat), Smart Reader (both routes), Monitor (create and delete), Dataset and Research. The latest layout and wording changes are covered by offline tests only.
- Pages the Agent finds by search can be third-party sites that disagree with each other. Each page is answered separately, not merged. Paste official URLs when accuracy matters.
- Smart Reader's free fetch route returns page text and does not read your goal.
- A Dataset run can return fewer rows than requested. It says how many it found.
- The live window is a separate small window pinned over Langflow (Windows). It only works when Langflow runs on your own machine.
- Without the `LANGFLOW_MAX_TEXT_LENGTH` setting above, the output popup shows only the start of a long Research report. Research reports can cite blogs, so check any figure before quoting it.
- Costs shown are estimates from the published per-step price, not an invoice. Research and Dataset prices may change.
- Monitor works by polling. A TinyFish webhook into Langflow is not wired up.
- Not affiliated with or endorsed by Langflow or IBM.

MIT licensed.
