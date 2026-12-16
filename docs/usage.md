# Usage

## Everyday workflow

Upload → `sync` → read `data/sync_report.md` → `apply --approve <CODE> --limit 5` → `apply --approve <CODE>`.
If you only uploaded newer videos, the work is plain appends (cheap, and they never need Manual sort).

```bash
# 1. DRY RUN. Reads your channel and the existing playlist. Writes NOTHING to YouTube.
python yt_chrono_archive.py sync          # (scan does exactly the same)

# 2. Read the report, then decide.

# 3. Small test first: just 5 write operations (adds or moves). Check the playlist on YouTube.
python yt_chrono_archive.py apply --approve <CODE> --limit 5

# 4. The rest. Safe to repeat: it stops at the quota limit and the next run continues.
python yt_chrono_archive.py apply --approve <CODE>

# 5. Read-only check of the live playlist.
python yt_chrono_archive.py verify
```

Other options: `apply --max-units 3000`, `apply --retry-failed`, `sync --only-privacy private,unlisted`,
`sync --use-playlist <ID>` (pick the archive when you own another playlist with the same name),
`sync --remove-duplicates`. Run any command with `-h` for details.

Changing your playlist always needs an explicit approval. For a scheduled job, schedule `sync` only: it is read-only.

## Titles and dates

`YYYY MM DD ...`, for example `2026 12 13`. Anything after the date is ignored for the date. Videos with the same
date are ordered by title (numbers compared numerically, so `part 2` comes before `part 10`), then by video ID.
Videos with no, invalid or ambiguous date are never guessed: they go to `data/manual_review.csv`.

## Fixing a video without editing its title

Add a row to `data/overrides.csv` (`video_id,override_date`, format `YYYY-MM-DD`; see
[`overrides.example.csv`](../overrides.example.csv)) and run `sync` again. Overrides are only used for videos that
couldn't otherwise be classified.

## Output files (under `data/`)

| File | Contents |
|---|---|
| `sync_report.md` | Start here: summary, what to add, what to move, review list, full order |
| `to_add.csv` | New videos and the position each will get |
| `wrong_position.csv` | Existing videos that are out of order (current → correct position) |
| `operations.csv` | Every step, in the exact order it will be done |
| `proposed_order.csv` | The full proposed order with `current_position` and `action` |
| `manual_review.csv` | Videos with a missing or uncertain date |
| `playlist_issues.csv` | Duplicates and items that are not eligible videos |
| `all_videos.csv`, `plan.json`, `state.json`, `verification.json`, `final_report.md` | Working and resume records |
| `backups/`, `logs/` | Playlist order saved before each run; redacted logs |

## Desktop app

Dashboard, Playlist, Review, Console, Reports, Toolkit, Setup and Settings pages. Shortcuts: `Ctrl+1..7` pages,
`Ctrl+R` sync, `F5` refresh, `Ctrl+F` search playlist, `Ctrl+T` toggle theme. On Windows run `create_shortcuts.bat`
for Desktop and Start Menu shortcuts. To change the icon, replace the three files in `assets/` and keep the names.
