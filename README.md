# Network Brain

Search your LinkedIn network in plain English, privately, on your own computer.

Before you cold message a stranger, check who you already know.

<!-- Screenshot goes here once docs/screenshot.png is added (take it with: python3 start.py --demo)
![Network Brain](docs/screenshot.png)
-->

```text
who do I know at Google
everyone at Amazon I've actually talked to
people I asked for a referral who never replied
recruiters at big tech
```

Every result shows how well you actually know the person, based on your real messages, not just a connection.

> [!IMPORTANT]
> LinkedIn is reportedly removing companies and job titles from data exports made after **Dec 20, 2026**. Download yours before then if you can.

## Quick start

**1. Get your data.** On LinkedIn: **Me → Settings & Privacy → Data privacy → Get a copy of your data**. Pick the full archive. It arrives by email within 48 hours.

**2. Install [Python](https://www.python.org/downloads/) (3.11+) and [Node.js](https://nodejs.org/) (LTS).** On Windows, tick "Add python.exe to PATH".

**3. Download this app** (green **Code** button → **Download ZIP**, or `git clone`), and drop the LinkedIn zip into its `exports` folder.

**4. Run it** from a terminal inside the app's folder:

```bash
python3 start.py    # Mac / Linux
py start.py         # Windows
```

It sets everything up and opens [http://127.0.0.1:8765](http://127.0.0.1:8765). Next time, run the same command. To refresh, drop a newer export into `exports`.

No data yet? `python3 start.py --demo` opens a made-up network to try it.

New to the terminal? Follow the [step-by-step setup guide](docs/setup.md).

## Private by design

- Runs only on your computer. No account, no upload, no tracking.
- Reads only the export you downloaded. It never visits LinkedIn.
- Optional: add your own Anthropic API key for smarter search. [What that sends](docs/how-it-works.md#what-leaves-your-computer).

Please don't share your `exports` or `data` folders. They hold your connections' personal details.

## Docs

- [Setup guide](docs/setup.md): every step for Mac and Windows, plus troubleshooting
- [How it works](docs/how-it-works.md): search, warmth scores, privacy and security, code layout

## Contributing

Ideas and bug reports are welcome in [Issues](../../issues). Pull requests too. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). Free to use, change and share.

Not affiliated with, endorsed by, or sponsored by LinkedIn. This tool only reads the data export you download from your own account and never accesses LinkedIn's website.
