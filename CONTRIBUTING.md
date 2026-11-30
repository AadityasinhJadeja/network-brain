# Contributing

Thanks for helping. Ideas, bug reports and pull requests are all welcome.

## Ground rules

- **Local only.** No hosting, accounts, uploads, analytics or telemetry.
- **No scraping.** Never touch LinkedIn's website or API. The app only reads the user's own export.
- **No real people's data.** Use `examples/fake_export` in examples, tests and screenshots.

## Suggest a feature or report a bug

Open an [issue](../../issues/new/choose). Please don't paste anything from your `exports` or `data` folders.

## Make a change

```bash
python3 start.py --demo     # run with the fake export (Windows: py start.py --demo)
python3 start.py --test     # run the tests
```

1. Fork the repo and create a branch.
2. Keep the change small, and use plain language in anything users see.
3. Run the tests, then open a pull request that says what changed and why.

[docs/how-it-works.md](docs/how-it-works.md) explains the code layout.
