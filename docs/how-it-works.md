# How it works

A plain explanation of what the app does with your data, for users, contributors and AI coding tools.

## The flow

```text
LinkedIn export (zip)  →  exports/  →  start.py unzips it
        ↓
nb/ingest.py reads the CSV files  →  data/network.db (SQLite, on your computer)
        ↓
You type a question  →  a search plan  →  SQL  →  ranked people with reasons
        ↓
Web page at http://127.0.0.1:8765 (only your computer can open it)
```

1. **Export.** LinkedIn gives you CSV files: `Connections.csv`, `messages.csv`, `Invitations.csv`, `Endorsement_Received_Info.csv`, your own `Profile.csv`, `Positions.csv`, `Education.csv`, and saved jobs.
2. **Your settings.** On the first load, `settings.json` is created from `settings.example.json` and filled from your own profile files: your name, current employer, past employers and schools. Edit it any time. `about_me` sets the one line used in drafted notes.
3. **Companies and titles.** Each company gets an industry and size, from a small built-in list of well-known companies (`seed/companies.txt`) or simple name rules. Each title gets a function (product, engineering, data, recruiting...) and seniority, from rules in `nb/enrich/title_rules.py`. With an API key, Claude labels the ones the rules don't know.
4. **Search.** Your question becomes a typed plan, like `company: Google, talked: yes`. Offline rules do this (`nb/search/planner_rules.py`), or Claude if you added a key. The plan becomes SQL. The AI never writes SQL. The filters show as chips you can remove.
5. **Ranking.** Each person gets a match score and a warmth score, mixed 60/40 by default. You can change both in Settings.

## Warmth score

Warmth (0 to 100) is a simple sum of points, and the app always shows the breakdown:

| Signal | Points |
| --- | --- |
| Two-way message thread | 30 |
| Message volume | up to 15 |
| Last message under 90 days / 1 year / 2 years | 20 / 12 / 6 |
| They reached out first | 10 |
| They endorsed you | 10 |
| Shared school or employer | 10 |
| New connection, no messages yet | 5 |

## Other features

- **Referral asks.** Rules find the messages where you asked for a referral or advice, and whether they replied (`nb/asks.py`). The Overview tab shows patterns in what gets replies.
- **Job opening.** Paste a job description to see warm contacts, the right cold contacts, and bridges at that company.
- **Changed jobs.** With two or more exports, see who changed company or title.
- **Draft notes.** Drafts a short message. Nothing is ever sent. Drafts come from a template, or from a local model if you run [Ollama](https://ollama.com/).
- **MCP server.** Optional: `python -m nb.mcp_server` lets a Claude desktop app search your network.

## What leaves your computer

**Nothing**, unless you add your own `ANTHROPIC_API_KEY` in `.env`. With a key, these go to Anthropic's API:

- your search questions, with your first name and current role so Claude understands "my colleagues"
- company names and job titles of your connections, to label them
- job descriptions you paste into Job opening

Message content is **not** sent. The only exception is the **Allow Claude for drafts** switch in Settings, which is off by default and shows a warning when on.

Without a key, everything runs on built-in rules, fully offline. The key is only worth adding if you want search to understand looser wording and want better labels for unusual companies and titles.

## Security

- The server listens on `127.0.0.1`, so other devices on your Wi-Fi can't reach it.
- It only answers requests addressed to `127.0.0.1` or `localhost`. This blocks a known trick where a website tries to read local apps through your browser ("DNS rebinding").
- Your API key stays in `.env` on your computer. It is only read by the Python server and never sent to the web page or saved anywhere else.
- No analytics, telemetry or tracking. Pasted links are never opened. Fonts and code are bundled, so the page loads nothing from the internet.
- `exports/`, `data/`, `settings.json`, `.env`, `*.csv` and `*.zip` are all in `.gitignore`, so a fork or pull request can't accidentally include your data.
- All database queries use parameters, never string building from your input.

If you find a security problem, please open an issue without including any personal data.

## Code layout

```text
start.py                 one-command setup and start, for Mac, Windows and Linux
nb/                      Python backend (FastAPI + SQLite)
  config.py              paths, settings, finding and unzipping exports
  ingest.py              export CSVs → data/network.db
  search/                question → plan → SQL → ranked results
  enrich/                company and title labels
  asks.py, insights.py   referral asks and outreach patterns
  drafts.py, jobs.py     draft notes, job opening
  api.py                 the HTTP API and the web page
web/src/                 React + Vite frontend
seed/companies.txt       well-known companies, for offline search
examples/fake_export/    a made-up export for demos and tests
tests/                   pytest, runs on the fake export only
```

## Development

```bash
python3 start.py --demo     # run with the fake export
python3 start.py --test     # run the tests
cd web && npm run dev       # live-reloading frontend at http://127.0.0.1:5173 (with the app running)
```
