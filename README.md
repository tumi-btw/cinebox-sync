# cinebox-sync

Watches a private Telegram storage channel. When you post or forward something there, it
updates the CineBox app's `data.json` (and posters) by itself, and optionally copies the video
to a streaming host. Runs for free on GitHub Actions; the same code runs as a live bot on any server later.

```
Telegram channel --> sources/telegram_source.py --> core/pipeline.py --> GitHub (data.json, images, state)
                                                          |--> core/storage.py (video host, optional)
                                                          '--> core/report.py  (summary to your Telegram)
```
Only `sources/` knows Telegram, only `core/storage.py` knows the video host. Everything else is plain Python.

## How to post in the channel
1. **Poster** (photo). Caption:
   ```
   Harbor Lights | series | Drama | 2024
   desc: One line about it
   hindi: हार्बर लाइट्स          (optional Hindi title)
   hindi desc: ...                (optional)
   lang: Hindi                    (default language for the videos below)
   featured: yes                  (optional, home banner)
   mature: yes                    (optional, hidden by Family Mode)
   ```
   Type is `movie`, `series` or `anime`.
2. **Videos** right after it (upload or forward, as many as you like).
   - Series/anime: `S01E05` in the caption or file name (also `1x05`, `Ep 5`).
   - Language: a word like `Hindi` in the caption/file name, or `lang: Hindi`.
   - Movie: no episode number needed. A second video in another language becomes an extra language.
   - A new poster starts the next title. A video can also name its title (`Harbor.Lights.S01E06.mkv`).
3. Wait for the next run (about 15 min). A report arrives from your bot.

## What the app learns from each post
- **Notifications.** A new title, new episodes (grouped, e.g. "3 new episodes, S2 E22-E24") or a new language
  are written to `notices.json` automatically. The app shows them in its notification center. A brand-new title
  never also spams "new episode" notifications, and replays never create duplicates.
- **Quality.** Put `720p` / `1080p` / `480p` in the file name or caption, or let the bot read it from the real video
  (when videos are copied to storage). Several qualities of the same episode are merged, the best one is the default and the
  viewer can switch in the app.
- **Telegram-only mode** (`STORAGE=none`): episodes carry just the Telegram link, and the app opens that post when tapped.

## Free setup (GitHub Actions)
1. Make this folder a **public** repo (unlimited free minutes; secrets are never exposed). A private repo works too, but change the cron to `*/30`.
2. Repo > Settings > Secrets and variables > Actions. Add:

| Secret | What |
|---|---|
| `API_ID`, `API_HASH` | from my.telegram.org |
| `TG_SESSION` | Pyrogram/Pyrofork string session of a **spare** account that is a member of the channel |
| `CHANNEL` | channel id (`-100...`) or `@username` |
| `GH_REPO` | e.g. `tumi-btw/Btw` (the app repo) |
| `GH_TOKEN` | fine-grained token, Contents read/write on that repo only |
| `BOT_TOKEN`, `ADMIN_CHAT` | optional, only to get reports |
| `START_ID` | optional, ignore channel history up to this message id on the first run |
| `STORAGE` | `none` (default) or `s3` |
| `S3_ENDPOINT`, `S3_BUCKET`, `S3_KEY`, `S3_SECRET` | only for `s3` (Cloudflare R2, Backblaze B2, MinIO...) |

3. Actions tab > sync > Run workflow. Try it once with a poster and one video.

### Two modes
- `STORAGE=none`: no video host. Catalog + posters update automatically; every title gets a "Watch on Telegram" link to the channel post.
- `STORAGE=s3`: videos are copied (remuxed or re-encoded to browser-friendly MP4 when needed) to the bucket and stream inside the app.
  Put the bucket's public URL in the app (Upload tab > Streaming settings > Video host base URL) and add a CORS rule that allows GET/HEAD from your app's origin.

## Moving to a server later
Nothing to rewrite. Copy the settings into a `.env`, run `python run_bot.py` (live, instant) instead of the schedule.
A different video host = change the `S3_*` secrets (or the app's Video host base URL). The catalog stores only relative paths.

## Good to know
- Keep one poster per title; re-posting the same title updates its details.
- A failed post (network etc.) is retried 3 times, then skipped and reported. A mistake in the post itself (no title, no episode number) is reported once.
- Large-file downloads/uploads run on the Actions runner (14 GB disk, 6 h limit per run).
- GitHub pauses scheduled workflows after 60 days without repo activity; the workflow commits a tiny heartbeat on the 1st of each month.
- Use a spare Telegram account for `TG_SESSION`, not your main one.
- Run tests: `python -m unittest discover -s tests`
