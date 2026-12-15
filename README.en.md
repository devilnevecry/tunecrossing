# 🎧 Tunecrossing

**Move your music to the other shore.**

![MIT license](https://img.shields.io/badge/license-MIT-green) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
<!-- badges: add CI/release badges after the repository is published -->

Move playlists and liked songs between Yandex Music, Spotify and Apple Music — from one computer, with no server and no manual list wrangling. You sign in to your own accounts in a real browser; the app finds the same songs on the other service and assembles the playlist there.

![Tunecrossing demo mode: choosing a source](docs/assets/ui-step1-demo.png)

## Download

**[Download the latest release](https://github.com/tunecrossing/tunecrossing/releases/latest)** <!-- placeholder until the repository is published -->

- **Windows:** download `Tunecrossing-windows-x64.zip`, unzip, run `Tunecrossing/Tunecrossing.exe`. Nothing to install.
- **macOS:** download `Tunecrossing-macos.zip`, unzip, drag `Tunecrossing.app` into Applications.

The app is not code-signed yet (free v1 release), so your OS may warn on first launch:

- **Windows (SmartScreen):** click “More info” → “Run anyway”.
- **macOS (Gatekeeper):** right-click the app → “Open” → “Open”, or open “System Settings → Privacy & Security” and click “Open Anyway”.

> Verify your download with the SHA-256 checksum in `SHA256SUMS.txt` next to the archive. The same hint lives in the app settings.

An installed **Edge or Chrome** browser is required — sign-ins happen only there.

## A transfer in 5 steps

1. **From** — pick a source service, Demo mode, or “Your own list”.

   ![Step 1: where from](docs/assets/ui-step1-demo.png)

2. **List** — sign in to the source, paste a public playlist link, text, or a file.

   ![Step 2: provide your list](docs/assets/ui-step2-source.png)

3. **To** — pick a destination and sign in if writing is needed. Unofficial methods get an honest consent screen first.

   ![Step 3: where to](docs/assets/ui-step3-destination.png)

4. **What to move** — tick playlists and liked songs; adjust the new playlist name if you like.

   ![Step 4: what to move](docs/assets/ui-step4-pick.png)

5. **Review** — start with “check only” (nothing changes), then the real move. Every song gets a result: found, needs your check, or not found; export the report as CSV.

   ![Step 5: review and move](docs/assets/ui-step5-done.png)

## Which accounts do you need?

| Service | What a transfer needs |
|---|---|
| **Spotify** | A Spotify account. Premium is not officially required for playlist writes, but writing may not work on free accounts — we’ll tell you honestly if it fails (live-verified by the author’s manual tests). |
| **Apple Music** | **An active Apple Music subscription (or trial) is required for writing** — creating playlists and adding tracks. Reading and searching work without a subscription. |
| **Yandex Music** | Any Yandex ID (2FA and Yandex Key work — you sign in on the real Yandex site). Your region must be one where the service officially operates. Free-account writing has not been live-verified yet. |

## Demo mode (no accounts)

Don’t want to sign in anywhere yet? Pick **“Demo mode”** on step 1: fictional songs and playlists, the full wizard experience (search, matching, report), and your real music is untouched.

## Honest limitations and risks

- Spotify, Apple Music and Yandex Music don’t offer third-party apps a full official API for this job, so Tunecrossing works through **unofficial web sessions in your own browser**: you sign in only on the real service sites and the app never sees your password. The wizard shows a separate consent screen before that.
- Unofficial methods can **stop working or be limited by the services at any time**. We can’t promise otherwise and we don’t hide it.
- Transfer pace is roughly **1 track per second** — services dislike fast requests, and we deliberately go slow to avoid rate limits and duplicates.
- Public Spotify playlists in the limited embed mode expose only the **first 100 tracks** without exact matching data; the app labels such lists honestly.
- Apple Music supports **adding to favorites only** — Apple does not allow removing favorites through our method.
- **You can’t transfer into Apple Music by file:** Apple keeps only songs already in your library on import. For Apple we prepare list files you can open in any player.
- Live sign-in against real services is still going through the author’s manual checks on real accounts; anything unverified is labelled as such, not promised.

## Is it safe? FAQ

**Do you need my keys or browser tokens?**
No, never. You never copy or paste anything — if anyone asks you to send a “token”, “cookie” or password for Tunecrossing, that’s a scam. Tunecrossing never sends them anywhere.

**Where is my sign-in stored?**
Access tokens live only in the OS keyring (Windows Credential Manager / macOS Keychain, etc.); browser profiles stay in the app-data folder on your computer. No secrets in plain settings files.

**What does “Sign out and delete all data” remove?**
All local Tunecrossing state on this computer: sign-ins, browser profiles, the transfer journal, cache and settings. Files you downloaded (reports and lists) are untouched. Nothing in your services is deleted or changed retroactively.

**Any telemetry?**
None. No analytics, identifiers or crash reports. The only non-service request is the optional update check to GitHub on startup (can be disabled).

**Does Tunecrossing delete anything in my services?**
No. It only reads and adds. It never deletes tracks, playlists or favorites.

## Something went wrong?

1. In the error card, click **“Copy diagnostics”** — safe text with no tokens or passwords (versions, stage, error codes, counters).
2. If a service dropped your sign-in, the wizard offers to **sign in again** in the browser; progress is preserved — re-login is a normal scenario, not a crash.
3. Open a [GitHub issue](https://github.com/tunecrossing/tunecrossing/issues): what you did, what you expected, what happened, plus the copied diagnostics. **Never attach passwords, tokens, cookies or screenshots containing them.**

## For developers

Python 3.12; setup: `pip install -e ".[dev,desktop]"`; tests: `pytest -q`; lint: `ruff check src tests scripts`; core types: `mypy src/tunecrossing/core`. Account-free demo: open `src/tunecrossing/ui/index.html?demo=1` or pick “Demo mode” in the app.

- [CONTRIBUTING.md](CONTRIBUTING.md) — getting started
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — architecture
- [docs/AUTH.md](docs/AUTH.md) — how sign-ins work
- [docs/ADDING_A_SERVICE.md](docs/ADDING_A_SERVICE.md) — adding a service
- [docs/MANUAL_TESTS.md](docs/MANUAL_TESTS.md) — author-only live-account checks
- [SECURITY.md](SECURITY.md) — reporting a vulnerability
- [ROADMAP.md](ROADMAP.md), [CHANGELOG.md](CHANGELOG.md)

## Disclaimer

Tunecrossing is an unofficial enthusiast project. It is not affiliated with or endorsed by Spotify, Apple or Yandex. Service names are trademarks of their owners and are mentioned only to denote compatibility. Use it only with your own accounts and at your own risk: unofficial methods may violate the services’ terms and may be limited at any time.
