# Setup guide

Every step, for people who have never used a terminal. It takes about 15 minutes, plus the wait for LinkedIn's email.

## 1. Get your LinkedIn data

1. On LinkedIn, click **Me** (your photo, top right) → **Settings & Privacy**.
2. Click **Data privacy** → **Get a copy of your data**.
3. Pick the full archive (the first option) and click **Request archive**.
4. LinkedIn emails you a download link, usually within 48 hours. Download the zip.

The zip is named like `Complete_LinkedInDataExport_11-29-2026.zip` or `Basic_LinkedInDataExport_...zip`. Keep it as it is.

## 2. Install Python and Node.js

You only do this once.

**Mac**

1. Download Python from [python.org/downloads](https://www.python.org/downloads/) and run the installer.
2. Download the **LTS** version of Node.js from [nodejs.org](https://nodejs.org/) and run the installer.

**Windows**

1. Download Python from [python.org/downloads](https://www.python.org/downloads/). In the first installer screen, tick **Add python.exe to PATH**, then click **Install Now**.
2. Download the **LTS** version of Node.js from [nodejs.org](https://nodejs.org/) and run the installer with the default options.

## 3. Download the app

- **Easiest:** on the GitHub page, click the green **Code** button → **Download ZIP**. Unzip it somewhere easy, like Documents.
- **With git:** click **Code**, copy the link, and run `git clone` followed by that link.

## 4. Add your export

Open the app's folder. Drop your LinkedIn zip into the `exports` folder inside it. Don't unzip it; the app does that.

## 5. Open a terminal in the app's folder

- **Mac:** open the **Terminal** app. Type `cd ` (with a space after it), drag the app's folder onto the Terminal window, and press Enter.
- **Windows:** open the app's folder in File Explorer, click the address bar at the top, type `powershell`, and press Enter.

## 6. Run it

```bash
python3 start.py    # Mac
py start.py         # Windows
```

The first run takes a few minutes. It checks your Python and Node versions, installs what the app needs into the app's folder, builds the web page, and loads your export. Then it opens [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser.

Keep the terminal window open while you use the app. Press **Ctrl+C** in it to stop.

## Using it again

- **Start again:** run the same command. Setup steps that are already done are skipped.
- **Refresh your data:** download a new export from LinkedIn and drop it into `exports`. The app loads the newest one. The **Changed jobs** tab shows who changed jobs between your exports.
- **Try it without data:** `python3 start.py --demo` (Windows: `py start.py --demo`) uses a made-up network. It's kept separate from your real data.
- **Port 8765 already in use:** `python3 start.py --port 8800`.

## Optional: keep it running on a Mac

By default the app runs only while the terminal window is open. If you'd rather have it always on, so you can bookmark http://127.0.0.1:8765, you can have macOS start it at login. This is optional and not part of the app.

Run `python3 start.py` once first, then press Ctrl+C. Then, in a terminal inside the app's folder:

```bash
cat > ~/Library/LaunchAgents/com.networkbrain.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.networkbrain</string>
  <key>WorkingDirectory</key><string>$(pwd)</string>
  <key>ProgramArguments</key><array>
    <string>$(pwd)/.venv/bin/python</string><string>-m</string><string>uvicorn</string><string>nb.api:app</string>
    <string>--host</string><string>127.0.0.1</string><string>--port</string><string>8765</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict></plist>
PLIST
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.networkbrain.plist
```

Now it starts on its own whenever you log in. To load a newer export, drop it into `exports` and run `python3 start.py` as usual. It loads the data and opens the app that's already running.

To turn it off:

```bash
launchctl bootout gui/$(id -u)/com.networkbrain
rm ~/Library/LaunchAgents/com.networkbrain.plist
```

If you move the app's folder, turn it off and set it up again.

## Optional: smarter search with Claude

The app works fully offline. With an [Anthropic API key](https://console.anthropic.com/), search understands more ways of asking, and companies and job titles get better labels.

1. Make a copy of `.env.example` in the app's folder and name it `.env`.
2. Paste your key after `ANTHROPIC_API_KEY=`.
3. Run the app again.

You pay Anthropic for what you use. See [what gets sent](how-it-works.md#what-leaves-your-computer).

## Troubleshooting

| Message | Fix |
| --- | --- |
| `python3: command not found` (Mac) | Install Python from python.org, then open a new Terminal window. |
| `py is not recognized` (Windows) | Reinstall Python and tick **Add python.exe to PATH**. Then open a new PowerShell window. |
| `Node.js is not installed` or `needs Node.js 20.19` | Install the LTS version from nodejs.org, then open a new terminal window. |
| `No LinkedIn export found` | Put the zip in the `exports` folder. Its name must start with `Basic_LinkedInDataExport_` or `Complete_LinkedInDataExport_`. |
| `Your export doesn't include companies and titles` | Your export was made after Dec 20, 2026. Name search and warmth still work. |

Still stuck? Paste this into Claude or ChatGPT, with your error at the bottom. Don't paste anything from your `exports` or `data` folders.

```text
I'm trying to run Network Brain, an open-source app that runs on my own computer and lets me
search my LinkedIn data export in plain English. It needs Python 3.11+ and Node.js 20.19+.
I put my LinkedIn export zip in the "exports" folder and ran "python3 start.py" (Mac) or
"py start.py" (Windows). The script creates a .venv folder, installs Python packages from
requirements.txt, runs npm install and builds the web app in the "web" folder, loads my
export, and opens http://127.0.0.1:8765.

My computer: [Mac or Windows, and version]
The error: [paste it here]

Please explain what went wrong in simple steps. I'm not a programmer.
```
