# Guide for AI coding tools

Network Brain lets people search their own LinkedIn data export in plain English, on their own computer. Read [docs/how-it-works.md](docs/how-it-works.md) for the data flow and code layout.

## Rules

1. **Local only.** The server binds to `127.0.0.1`, never `0.0.0.0`. No login, hosting, upload, analytics or telemetry. The only network call allowed is the Anthropic API, when the user adds their own key. Don't add code that opens links or calls other services.
2. **No scraping.** Never touch LinkedIn's website or API, and no browser automation. Only read the export the user downloaded.
3. **No personal data in the repo.** Nothing about the user is hardcoded. It comes from `settings.json`, filled from their own export. Examples and tests use `examples/fake_export` only. Never commit `exports/`, `data/`, `settings.json` or `.env`.
4. **Keep it simple.** No new frameworks or config the app doesn't need. Plain language in the UI and docs.
5. **Exports may lack companies and titles.** Exports made after Dec 20, 2026 may leave out Email, Company and Position. Name search and warmth must keep working.

## Commands

```bash
python3 start.py            # set up and run (Windows: py start.py)
python3 start.py --demo     # run with the fake export
python3 start.py --test     # run the tests
```
