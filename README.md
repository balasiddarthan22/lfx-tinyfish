# Langflow x TinyFish

`lfx-tinyfish` adds seven TinyFish components to Langflow, so a flow can search the live web and use real browsers to read and click through pages.

Langflow's URL component downloads a page's HTML without running its JavaScript. On pages that build their content in the browser, or hide it behind clicks and pop-ups, a flow can get little or nothing and carry on with bad data. **TinyFish Smart Reader** tries TinyFish's free Fetch first and hands the page to a real browser agent when Fetch fails or returns very little text. For content behind clicks or pop-ups, use **TinyFish Agent**.

## Demo

- [Demo video, 60 to 90 seconds](https://youtu.be/CzqR97shikk)
- [Uncut screen recording](https://youtu.be/MXK_dgr_cg8)

Example run, direct chat flow (`Chat Input` -> TinyFish Agent -> `Chat Output`, two Wikipedia pages, Open Live View on): the question "When did each of these open, and who designed it?" finished in 20.8 seconds, 7 steps, about $0.11. Each page got its own answer, with a live step log in the Playground.

## Components

| Component | What it does |
| --- | --- |
| **TinyFish Agent** | Give a goal and page URLs. A browser agent opens each page (JavaScript, pop-ups) and returns the result. Several pages run in parallel, each with its own step count and estimated cost. |
| **TinyFish Search** | Live web search. Outputs result rows and a plain URL list you can wire straight into the Agent. |
| **TinyFish Smart Reader** | Tries the free Fetch first. Only if the page is empty, thin or blocked does it send a browser agent. Every result says which route it used. |
| **TinyFish Monitor** | Watch a page or a search on a schedule. Create it, run "check now" from a flow, or delete it. Schedules faster than every 15 minutes are refused. |
| **TinyFish Research** | A cited report on a question. Slow (about 4.5 minutes in my test) and billed per run, as soon as you run it. |
| **TinyFish Dataset** | Describe a table in words and agents fill the rows from the live web. Capped at 25 rows and billed per row. |
| **TinyFish Wallet** | Shows your remaining balance, handy for a cost line in a demo. |

## Why Langflow

- Langflow is a large, open source visual builder for AI agents: about 157K GitHub stars, MIT licence, owned by IBM (through DataStax). People build agent and research flows in it that often need facts from pages that load with JavaScript or need clicking.
- Its extension system lets a bundle live **inside** the product as native components, with no fork.
- As of 11 December 2026, Langflow's official [bundle list](https://docs.langflow.org/extensions-bundle-list) (version 1.14) has no TinyFish entry.
- Composio has two TinyFish toolkits. The [REST one](https://docs.composio.dev/toolkits/tinyfish) has 32 actions, none of which starts a web agent run. The [TinyFish MCP one](https://docs.composio.dev/toolkits/tinyfish_mcp) can run web automation. Langflow's Composio bundle does not list TinyFish. This bundle adds native Langflow components with typed fields, parallel pages, a live browser view and a cost estimate per page.

Why not just Langflow's URL component or its scrape bundles? Those read pages. These components add an agent that clicks and closes pop-ups, run in parallel across pages.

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

For Research, also add these two. Langflow otherwise stops a run after 300 seconds (a Research run can take longer) and shortens anything over 6,000 characters on screen.

```
LANGFLOW_WORKFLOW_EXECUTION_TIMEOUT=1800
LANGFLOW_MAX_TEXT_LENGTH=60000
```

Then start Langflow (`C:\lfv\Scripts\langflow.exe` on Windows):

```bash
langflow run --env-file .env
```

Open http://localhost:7860, log in as `langflow` with your password, and find the components under **Tinyfish** in the sidebar.

Use a key made for this project and rotate it afterwards. Never commit `.env`.

## Try it

**Ask in chat (the main demo).** Add `Chat Input`, **TinyFish Agent** and `Chat Output`. Wire `Chat Input` -> Agent **Goal**, then Agent **Answer** -> `Chat Output`. Turn on **Open Live View**, open the Playground and type what you want to find.

**Choose the pages yourself.** Under **Parameters**, add **Page URLs** (separate several with commas or new lines). Paste official URLs when accuracy matters. A URL that itself contains a comma will be split in two.

**Or let it search.** Leave **Page URLs** empty and the Agent searches for your goal, then opens the top results (**Pages to Find**, default 3). You can also wire **TinyFish Search** **URLs** into the Agent's **Page URLs**.

Agent, Smart Reader, Search, Monitor and Dataset each have a data output (for other steps) and an **Answer** output (readable text, ready for `Chat Output`).

## Live preview

Each Agent run streams events. Steps appear in the Playground chat and in the terminal running Langflow, and the final record carries `streaming_url`, `steps` and `last_step`.

Turn on **Open Live View** to see every running agent as a small live tile in one pop-up window, with a terminal panel underneath. It closes a few seconds after the last page finishes. It only works when Langflow runs on your own machine. It works in the direct chat flow above, and also when the Agent runs as a tool for a Langflow Agent.

## Use as tools for a Langflow AI agent

All seven components support Langflow's **Tool Mode**, so a Langflow Agent (any LLM) can decide which to use. **Research, Dataset and Monitor spend money, and Monitor creates a standing schedule.** Turn on their Tool Mode only if you want the LLM to be able to trigger them without asking you. The Dataset row count, Research depth and Monitor schedule stay as you set them.

**Open Live View** also works in Tool Mode (the demo video uses it), so you can watch the pages open while a Langflow Agent runs the TinyFish Agent.

## Cost and safety

- Agent runs bill your TinyFish wallet per step. Each record in the **Results** output carries `steps` and `est_cost_usd`, an estimate at the published per-step rate, not an invoice.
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

- Tested by hand in Langflow 1.14.0 on Windows against live TinyFish: Wallet, Search, Search feeding the Agent, Agent in chat (with Open Live View), Agent as a tool for a Langflow Agent (Claude model, one tool call on a named page), Smart Reader (both routes), Monitor (create, delete, and the 15 minute refusal), Dataset and Research.
- Pages the Agent finds by search can be third-party sites that disagree with each other. Each page is answered separately, not merged. Paste official URLs when accuracy matters.
- Smart Reader's free fetch route returns page text and does not read your goal. Use the browser route (raise **Min Characters**) when you need an answer to a question.
- Some sites show a bot check ("Verifying the device") in the live window.
- Monitor works by polling. A TinyFish webhook into Langflow is not wired up, because Langflow's webhook trigger creates its own signing secret.
- Research takes minutes. Without the `LANGFLOW_MAX_TEXT_LENGTH` setting above, the output popup shows only the start of a long report. Research reports can cite blogs, so check any figure before quoting it.
- Costs shown are estimates from the published per-step price, not an invoice. Research and Dataset prices may change.
- Not affiliated with or endorsed by Langflow or IBM.

MIT licensed.
