# Coach POV Switcher

A full-screen viewer for the five players' NDI feeds. Use the arrow keys to move between players. By default it runs in **Eco** mode: only the player on screen is received, which keeps internet and PC load low, and a switch takes a second or two. Press **Space** for **All live**, which keeps all five feeds connected so switching is instant.

## Keys

| Key | Action |
|---|---|
| **→ / ←** (also PageDown/PageUp, ↓/↑, mouse wheel) | Next / previous player (wraps around) |
| **1–5** (top row or numpad) | Jump straight to a player |
| **Space** | Switch between **All live** (instant switches, heavier load) and **Eco** (only the player on screen is received, switches take about 1 s) |
| **Backspace** | Go back to the last player you watched |
| **H** | Keep the player bar on screen (it hides itself 1.5 s after a switch by default) |
| **S** | Show the NDI sources on the network and which player each one is mapped to |
| **F** / F11 | Switch between full screen and a window |
| **Esc** / Q | Quit |

Presentation clickers send PageUp/PageDown, so a cheap wireless clicker works as a handheld switcher.

## For the coach: the .exe (no install)

Download `Coach-POV-Switcher-Windows.zip` (built automatically by GitHub on every push, published to the `dist` branch), unzip, and double-click `CoachPOVSwitcher.exe`. `READ ME FIRST.txt` inside has the keys. Windows warns once because the file isn't signed: **More info → Run anyway**.

## Developer set-up (Windows, runs from source)

1. Copy this folder to the coach's PC. It must be on the same network as the player PCs, or connected to it through NDI Bridge.
2. Double-click **`try_demo_windows.bat`** to try the keys with fake feeds. If Python isn't installed, the first run installs Python 3.13 for the current user with winget (built into Windows 10/11), then the app's packages. That takes 2–3 minutes once; after that it starts straight away.
3. Double-click **`run_windows.bat`** for the real feeds.

If the automatic install fails (for example on a locked-down PC), install Python 3.13 from python.org, tick "Add python.exe to PATH", and run it again.

The NDI runtime comes with the `ndi-python` package, so you don't need to install NDI Tools on the coach PC.

## Which feed is which player: `config.json`

```json
{ "name": "Eduardo", "source": "SATO-COMPUTAH" }
```

- `source` can be the machine name (`SATO-COMPUTAH`) or the full NDI name (`SATO-COMPUTAH (Screen 1)`). Machine names must match exactly, so `CAPS` won't pick up `CAPSULE-PC`. If a PC sends more than one stream, the one with "Screen" in its name is used.
- The order of the list is the arrow-key order and the 1–5 numbering.
- These defaults come from the OBS setup on 2026-12-07. If a player changes PCs, press **S** to see the new name and edit the file.

Other settings:

| Setting | Default | What it does |
|---|---|---|
| `extra_ips` | `""` | Comma-separated IPs of the player PCs. Use it if feeds don't show up because the PCs are on a different subnet or discovery is blocked. |
| `keep_all_warm` | `false` | Sets the mode the app starts in: `false` = Eco, `true` = All live. Press Space to switch while it's running. |
| `start_fullscreen` | `true` | Use `--windowed` to override this for one run. |
| `always_show_name` | `true` | Keeps the small "3 EDUARDO" tag in the top-left corner. |
| `hud_seconds` | `1.5` | How long the player bar stays up after a switch. |

## Status lights

- **Cyan**: live.
- **Grey**: on standby (Eco mode, not being received).
- **Amber**: connecting.
- **Red**: no source found, or the signal was lost for more than 2 s. When the signal is lost, the last picture stays on screen, dimmed, with "SIGNAL LOST".

## Notes

- **Choppy feeds:** if a feed is choppy here, it will also be choppy in NDI Studio Monitor and OBS. That comes from the player's PC, not this app. See the checklist in `pov-recording-plan.md`.
- **Load:** in All live mode, decoding five 1080p60 HX feeds is the heaviest part. If the coach PC struggles (check Task Manager, or watch for a stuttering picture), press Space. In Eco mode the other four feeds are fully disconnected, so they use no network or decoding.
- **Mac:** `ndi-python` has no Apple Silicon build. Running this on the Mac mini later would mean swapping to `cyndilib` (only the `NdiFeed` and `Finder` classes change).
- **Testing:** `devtools/fake_players.py` publishes five fake NDI feeds named like the real ones. Run it on any PC on the network to test without the players.
