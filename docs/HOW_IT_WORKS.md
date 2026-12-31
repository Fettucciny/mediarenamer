# How mediarenamer works

A complete guide for anyone (human or Claude session) picking up this project. It covers
what the app is for, how a file goes from a messy download name to a clean Plex name,
where every piece of logic lives, and how the app is built, installed and updated.

---

## 1. Purpose

mediarenamer is a Windows desktop app (plus a CLI) that **renames video files and their
subtitles to Plex-friendly names** using online databases. It was built from scratch by
the owner (GitHub: `Fettucciny`) as a **replacement for FileBot**, which has since been
uninstalled from this PC.

It exists because FileBot's matcher fails on real-world libraries in predictable ways:

| FileBot weakness | mediarenamer's answer |
|---|---|
| `Severance/01.mkv` has no title in the file name, so it can't be matched | The **parent folder is a title source**; a whole folder is matched as one batch |
| Bare numbers (`01.mkv`, `Show - 05`) are guessed as anime absolute numbering | Numbers are checked against each season's episode count (**cardinality fit**) |
| Missing year silently falls back to the most popular result | Years are **soft evidence**; no year lowers confidence so the user reviews it |
| `{tvdb-123}` tags and NFO ids are trusted blindly | **IDs are evidence, not verdicts**; a contradiction with the name flags REVIEW |
| Decisions are opaque | Every file gets a **confidence and a full trace** of why |
| Fansub anime and CJK (Chinese/Japanese/Korean) names fail | Dedicated **anime path (AniList)** and native **CJK parsing** |

The owner's library mixes Western TV, movies, anime and Chinese/Korean/Japanese dramas,
and it ends up in **Plex**, so output names follow Plex conventions.

### What the output looks like

| Kind | Default scheme | Example |
|---|---|---|
| TV episode | `plex` | `Severance (2022) - S01E01 - Good News About Hell.mkv` |
| TV show folder | (always) | `Severance {tvdb-371980}` (name + database id, **no year**) |
| Movie file | `filebot` | `Dune.Part.Two (2024) [Denis Villeneuve] 1080p.x265-GROUP.mkv` |
| Movie folder | (always) | named exactly like the movie file's stem |
| Subtitle | follows its video | `... - S01E01 - Title.chs.ass`, `Heat (1995).eng.srt` |

Alternative `simple` schemes exist: `Show - S01E02 - Title` and `Title (Year)`.

---

## 2. Big picture

```
 drop folder/files ──► scan ──► parse (per file) ──► group ──► classify ──► match ──► plan ──► apply ──► journal
                       cli.py    parse.py            match.py   match.py    match.py   plan.py   journal.py
                                                                            anime.py
                                                                            tvsources.py
                                                                            providers/*
```

1. **Scan** collects video + subtitle files from what was dropped.
2. **Parse** turns each file name *and its folder path* into evidence: title, years,
   episode-number hypotheses, ids, release group, anime-style score.
3. **Group** files that belong together (same folder + same parsed title).
4. **Classify** each group as `tv`, `anime`, `movie` (or weak `tv?`).
5. **Match** the group against online databases and score candidates; each file gets a
   `MatchResult` with a confidence and trace.
6. **Plan** computes target names/paths and folder renames (`Op` list).
7. **Apply** performs the renames and appends them to a journal so **Undo** can revert.

Nothing is renamed until the user applies; matching is always a dry run.

---

## 3. Repository layout

```
src/mediarenamer/
  __init__.py        __version__ (must match pyproject.toml)
  __main__.py        `python -m mediarenamer` -> cli.main
  cli.py             scan(), match/apply/undo commands
  parse.py           filename + path parsing -> ParsedFile
  match.py           grouping, classification, TV + movie matching, MatchResult
  anime.py           AniList matching, season chains, absolute numbering
  tvsources.py       uniform TVmaze / TMDb-TV interface (ShowCand, Ep)
  plan.py            naming schemes, folder logic, build_plan() -> [Op]
  journal.py         apply_ops() and undo_last()
  mediainfo.py       our own container reader: MKV/WebM, MP4/MOV, AVI, RMVB, MPEG-TS
  probe.py           FileBot-style vf/vc from mediainfo.py, else name tags
  config.py          ~/.mediarenamer/config.json settings
  update.py          OTA updates from GitHub releases
  providers/
    __init__.py      HTTP GET/POST with retries, throttling, 7-day disk cache
    tvmaze.py        TVmaze (no key)
    tmdb.py          TMDb movies + TV (needs TMDB_API_KEY)
    anilist.py       AniList GraphQL (no key)
    jikan.py         Jikan/MyAnimeList episode titles (no key, optional)
  gui/
    app.py           PySide6 main window, columns, workers, apply/undo, updates
    style.py         dark/light theme (Fusion + QSS), teal accent
    icon.ico         window icon (copy of assets/icon.ico)
    __main__.py      `python -m mediarenamer.gui`
tools/
  build_installer.py PyInstaller app build -> prune Qt -> zip -> installer exe
  installer_stub.py  the installer itself (install / uninstall / silent)
  entry_gui.py       PyInstaller entry point (absolute import; see §10)
  make_icon.py       renders assets/icon.svg -> icon.ico + icon.png
assets/              icon.svg (source), icon.ico, icon.png
tests/               65 unittest tests (parse, CJK, anime, naming, media headers, offscreen GUI)
  fixtures/media/    15 tiny video clips for the header reader
tools/make_media_fixtures.py   regenerates those clips with ffmpeg
MediaRenamer.cmd     dev launcher (pythonw from source)
```

---

## 4. Parsing (`parse.py`)

`parse_file(path, root)` returns a `ParsedFile`. Everything is **evidence with a
confidence**, never a final answer.

### 4.1 Cleaning the name
`_unbracket` first rewrites bracket-style fansub names (`[Group][Title][01][1080p]`,
`[Group] Title [01]`) to the plain form `[Group] Title EP01 [1080p]`.
`_clean_stem` normalizes full-width characters (NFKC), pulls out bracketed groups
(`[...]`, `{...}`, `【...】`) into a list, strips glued CJK release words
(`1080P国语中字` → `1080P`), CJK punctuation, `年` after years, and turns `.`/`_` into
spaces.

### 4.2 Title
The title is the tokens **before the first episode marker**, stopping at the first
release tag (`1080p`, `x265`, `WEB-DL`, `BluRay`, … see `RELEASE_TAGS`/`STOP_RE`) or year.
Leading years are skipped (`2024.Nosferatu`), unless the title *is* a year (`2012.2009`
→ title `2012`, year 2009). `title_full` ignores bare numbers, for movies like
`Ne Zha 2`.

### 4.3 Years
Any `19xx/20xx` in range 1920..next year is a year (so `Blade Runner 2049` keeps 2049 as
title text). Years come from the name, brackets, and every folder in the path.

### 4.4 Episode hints (`EpisodeHint(season, episode, confidence, source)`)
Patterns in priority order; stronger ones "claim" text so weaker ones don't double count:

| Source | Example | Confidence |
|---|---|---|
| `sxxeyy` | `S01E05`, `s1e5`, `S01E05-E06` | 0.95 |
| `nxnn` | `1x05` | 0.90 |
| `exx` | `E05`, `Ep 5`, `Episode 5` | 0.70 |
| `cjk` | `第01集`, `第1話`, `第三回`, `1화`, `제1화`, `12회`, `#01` | 0.75 |
| `bare` | `01`, `Show - 05` (only if nothing stronger) | 0.50 |

Resolution numbers (720, 1080…) and years are never bare episodes. Chinese numerals are
converted by `cjk_int` (`二十一` → 21).

### 4.5 Seasons
For season-less hints the season comes from, in order: season words in the name
(`2nd Season`, `Season 2`, `S2`, `第2季`, `시즌2`, `シーズン2`, `2期`), a **season folder**
(`Season 2`, `第2季`), or the **Chinese sequel digit** (`庆余年2` → season 2 of `庆余年`).

### 4.6 Path context (`parse_path_context`)
Walks from the file's folder up to the scan root. Each ancestor contributes ids
(`{tvdb-123}`), years, a season (if it's a season folder) or a **candidate title**.
**Structural folders** never become titles: `Season N`, `Specials`, `Extras`, `Subs`,
`Downloads`, `Movies`, `TV`, `Anime`, `New folder`, `temp`, plus CJK equivalents
(`电影`, `电视剧`, `下载`, `드라마`, `アニメ`, …) — see `STRUCTURAL_FOLDERS`.

### 4.7 Other evidence
- **IDs**: `{tmdb-1}`, `{tvdb-2}`, `imdb-tt…`, bare `tt1234567`, `anilist-`, `mal-`;
  sibling `.nfo` files (`read_nfo_ids`).
- **Release group**: leading `[Group]` (fansub) or trailing `-GROUP` (scene), kept for the
  FileBot movie name.
- **anime_score** (0..1): known fansub group (+0.4) or any leading bracket group (+0.25),
  CRC32 tag `[ABCD1234]` (+0.3), kana (+0.25) or Han (+0.1; Han/Hangul alone don't imply
  anime since Chinese/Korean dramas use them), `2nd Season` (+0.3), bare number with a
  group (+0.15).
- `trace`: human-readable lines explaining all of the above.

Companions (`.srt .ass .ssa .sub .idx .vtt`) are parsed too, flagged `is_companion`.

---

## 5. Matching (`match.py`, `anime.py`, `tvsources.py`)

### 5.1 Confidence bands
```
>= 0.80  AUTO       pre-ticked, applied automatically by the CLI
>= 0.55  REVIEW     shown, needs the user to accept (CLI: --accept-review)
<  0.55  UNMATCHED  not renamed unless the user accepts its best guess; the trace says why
```
An UNMATCHED result can still carry a best guess (`MatchResult.candidate`). `accept_match()`
marks it, and its subtitles, `accepted`; the status is then REVIEW and `build_plan` names it.
A guess needs a season and episode for TV and anime: a show without one can't name a file.
The confidence is left as it was. The CLI has no way to accept a guess.

### 5.2 Grouping and classification
`group_files` groups by `(parent folder, normalized file title)`; files with no own title
fall into the folder-wide group and inherit the folder title.

`classify_group` (unless the user forced a kind):
- most files have a strong episode marker → `tv`, or `anime` if anime evidence ≥ 0.5;
- bare numbers → `anime` if anime-ish; `tv` if several small near-sequential numbers;
  `tv?` (soft TV, confidence capped) for a single file with a small number and no year;
- otherwise → `movie`.

Anime evidence is also pooled per folder (a `2nd Season - 05` file next to fansub files
is anime too) and `.ass/.ssa` subtitles add +0.2.

### 5.3 TV matching (`match_tv_group`)
Runs over a **source**: `TVMAZE` (no key; strong for Western shows) or `TMDB_TV`
(needs key; strong for CJK titles and alternative titles). Order: **Latin titles try
TVmaze first, CJK titles try TMDb first**; the second source runs whenever the first
leaves any file below AUTO, and per file the higher-confidence result wins.

Steps:
1. **Queries**: most common file title + nearest folder title, expanded into script
   variants (full, Latin-only, CJK-only, CJK without sequel digit). Max 5.
2. **ID first, validated**: a `tvdb` id is looked up and added as a candidate, but it
   still has to win on score; disagreement adds `! path ID and name evidence disagree`.
3. **Score each candidate** (`_score_show`):
   `0.6 × name similarity` (+0.15 for exact), +0.25 if a year matches the premiere **or
   any season's air year**, −0.10 if every year predates the show, +0.08/−0.20 if it
   has/lacks the wanted seasons, +0.40 for a matching tvdb or imdb id.
   TMDb candidates are **enriched** (alt titles, external ids, season list) and rescored.
4. **Season inference for bare numbers (cardinality fit)**: seasons whose episode count
   covers the max number; if several fit, prefer the one whose air year is in the
   evidence, then the only one already aired; else pick the first with a −0.12 penalty
   (REVIEW). Numbers larger than any season → **absolute order** across all episodes.
5. **Confidence**: `base = min(0.95, 0.5 + 0.4 × score)`; capped below REVIEW if the best
   title similarity < 0.55 (an alias the provider doesn't know); −0.15 if the runner-up
   is within 0.1; `tv?` groups capped at 0.65; bare-number files ×0.95.
6. Each file gets `show`, `show_original`, `show_year`, `show_ids` (tmdb/tvmaze/tvdb/imdb),
   `season`, `episode`, `episode_title`.

`name_sim` blends exact match, token-subset containment (prefix abbreviations discounted
less than mid-title subsets), `difflib` ratio and Jaccard overlap.

### 5.4 Anime matching (`anime.py`)
AniList stores **each season as a separate entry** linked by PREQUEL/SEQUEL relations.
1. Search AniList with the group queries (plus an `anilist-` id if present).
2. Score: name/synonym similarity, year, penalties for MOVIE format when episodes exist
   and for OVA/ONA/SPECIAL unless the name says so, bonus if the episode numbers fit the
   entry, bonus for root entries.
3. Build the **season chain**: walk prequels to the root, then sequels forward.
4. Map each episode: an explicit season picks chain[season−1]; a number within the top
   entry's episode count stays local; otherwise it's **absolute across the chain**
   (`Jujutsu Kaisen - 30` → S02E06).
5. Show name = root entry name with trailing "Season 2/Part 2/Cour 2" stripped; ids are
   `anilist` + `mal`. Episode titles come from **Jikan** (MyAnimeList), which is optional:
   after the first network failure it disables itself for the run (it is unreachable on
   the owner's network, so anime episode titles are often missing — expected).

Fallbacks both ways: anime with no AniList hit retries the TV sources; TV with nothing
convincing (in `auto` mode) retries AniList.

### 5.5 Movie matching (`match_movie`)
Uses TMDb only (needs `TMDB_API_KEY`; without it every movie is UNMATCHED with a message).
1. A `tmdb`/`imdb` id is resolved and **accepted only if** title similarity ≥ 0.6 and the
   year agrees; otherwise falls back to search.
2. Search each title variant with each year, and also without the year.
3. Score: `0.6 × similarity`, +0.3 year match / −0.1 mismatch, −0.1 if TMDb has no date,
   +up to 0.05 popularity (tie-break only).
4. Confidence `0.35 + score`, capped below REVIEW for poor similarity, **below AUTO when
   there is no year anywhere or several years in the name**, −0.1 for a close runner-up.

### 5.6 Companions
Subtitles inherit the match of the video with the same stem (ignoring a language suffix
like `.chs`/`.eng`), else of the video with the same episode number.

---

## 6. Planning names and folders (`plan.py`)

`build_plan(results, output=None, prefer_original=False, tv_scheme="plex",
movie_scheme="filebot", rename_roots=None) -> list[Op]`. Each `Op(src, dst, result)`;
`result is None` means a **folder rename**. It also sets `r.new_name` for display
(`"Folder\file.ext"` when the file moves into a new folder).

- `sanitize`: `Title: Sub` → `Title - Sub`, removes `<>:"/\|?*`, trims dots/spaces.
- `tv_stem`: `Show (Year) - S01E02 - Episode Title` (year only in `plex`).
- `movie_stem` (`filebot`): `Dotted.Title (Year)[.lang] [Director] {vf}.{vc}-GROUP`.
  Director from TMDb credits (cached); `vf`/`vc` from `probe.py`; group from the parse.
- `prefer_original` uses the original-language title (`庆余年` instead of `Joy of Life`).
- Name collisions get ` (2)`, ` (3)`…

### 6.1 Title identity (`title_groups`)
Different providers know one show under disjoint ids (TVmaze: tvmaze/tvdb/imdb; TMDb:
tmdb/tvdb/imdb). Each result yields **identity tokens** (every db id, plus normalized
`(title, year)`), and a **union-find** merges results sharing any token. This keeps a show
whose Season 1 matched via TVmaze and Season 2 via TMDb as **one** title.

### 6.2 TV folder rename
A dropped folder (`rename_roots`) that contains **exactly one TV title** is renamed to
`Show {id}` using the first available of tmdb, tvdb, anilist, tvmaze, imdb. No year, so a
later run can re-identify the show from the id. Season subfolders are left as they are.

### 6.3 Movie folders (`_movie_plan`)
**Every movie ends up in a folder named exactly like its video file's stem.**
- If the movie's parent folder holds only that movie (no other titles, no unmatched files,
  and no other videos on disk — `_other_videos_on_disk` checks the real folder) **and** the
  folder is inside a dropped root, isn't structural (`Movies`, `Downloads`…) and isn't a
  drive root → the **folder is renamed** in place.
- Otherwise a **new subfolder** is created and the video plus its subtitles move into it.

With an `output` folder configured, files are instead moved to `output/<Show>` or
`output/<Movie {tmdb-id}>` and no folder renames happen.

---

## 7. Applying and undo (`journal.py`)

- `apply_ops` creates target folders, refuses to overwrite an existing file (`exists,
  skipped`), renames, and appends one JSON line per batch to
  `~/.mediarenamer/journal.jsonl` (`{"ts":…, "ops":[{"from","to"}…]}`).
- `undo_last` reverts the **last batch** in reverse order, refuses if the original name is
  taken, removes folders that apply created and are now empty, and drops that journal line.
  Undo can be repeated to walk further back.

---

## 8. Data providers and caching (`providers/`)

| Provider | Used for | Key | Notes |
|---|---|---|---|
| TVmaze | TV search, episodes, tvdb lookup | none | default first source for Latin titles |
| TMDb | movies, TV (CJK, alt titles), directors | `TMDB_API_KEY` | key from Settings or env var |
| AniList | anime entries, season chains | none | GraphQL, throttled 0.8 s |
| Jikan | anime episode titles | none | 6 s timeout, 1 attempt, self-disables |

All HTTP goes through `providers/__init__.py`: urllib only (no `requests` dependency),
retries, 429 backoff, per-host throttling, and a **7-day JSON cache** at
`~/.mediarenamer/cache.json` (also caches 404s). Re-matching the same files is therefore
nearly instant and works offline for a week.

**TMDb API key handling**: stored in `~/.mediarenamer/config.json` (`tmdb_api_key`) and in
the user's `HKCU\Environment` as `TMDB_API_KEY`. `config.apply_env` exports the config
value only if the env var is unset. **Never print or log the key** (report lengths only).

---

## 9. Video probing (`probe.py`)

`probe(path)` returns `(vf, vc)` like FileBot (`1080p`, `x265`), used in FileBot-scheme
movie names. Evidence order: the file's own headers via **`mediainfo.py`**, then tags in
the file name, then nothing. It never raises. No MediaInfo DLL, ffprobe or FileBot needed
(the app used FileBot's `MediaInfo.dll` until FileBot was uninstalled on 2026-12-03).

**`mediainfo.read(path) -> VideoInfo | None`** (pure Python) reads only small parts of the
file, so it is fast on network shares:
- **Matroska/WebM** (EBML): walks Segment children, follows the SeekHead when Tracks sits
  after the clusters, reads the first video TrackEntry (CodecID, PixelWidth/Height,
  FlagInterlaced, CodecPrivate).
- **MP4/MOV** (ISO BMFF): finds `moov` even when it is at the end of the file, picks the
  `trak` whose `hdlr` is `vide`, reads the `stsd` sample entry (`avc1`, `hvc1`, `av01`, …)
  for codec and coded width/height.
- **AVI** (RIFF): `strh`/`strf` BITMAPINFOHEADER for size and FourCC (XVID, DIVX, H264…).
- **RealMedia** (.rm/.rmvb): `MDPR` chunk's `VIDO` block (RV40, RV30, RV20 + size).
- **MPEG-TS / M2TS** (188- or 192-byte packets): PAT → PMT gives the video stream type
  (H.264, H.265, MPEG-2…); the size comes from parsing the **H.264 / H.265 SPS** (exp-Golomb
  fields, cropping) in the first ~4 MB of that stream.
- The container is **sniffed from the bytes**, not the extension: some web sources ship
  MPEG-TS files named `.mp4`.
- WMV/ASF is not parsed; it falls back to name tags.

The **encoder** (x264, x265, XviD, DivX) is not in any header field: those encoders write a
text signature (`x264 - core`, `x265 (build`, `XviD`, `DivX`) into the first frame, so the
reader scans the codec private data plus ~1.5 MB from the first cluster / `mdat` / `movi`.

`vc` follows FileBot: `x264`/`x265` when that encoder signed the stream, otherwise `AVC` /
`HEVC`; MPEG-4 Part 2 is `XviD` or `DivX`; others are the format (`AV1`, `VP9`, `RV40`).
`vf` uses **width and height**: a video takes the first standard (4320, 2160, 1440, 1080,
720, 576, 540, 480, 360, 240) it reaches in either dimension, or that it exceeds the next
smaller one in both, so a 1920×800 scope movie is `1080p` and 3840×1600 is `2160p`;
interlaced gets `i` (`1080i`).

Tests: `tests/test_mediainfo.py` runs against 15 tiny clips in `tests/fixtures/media`
(one per container/codec/encoder case, ~500 KB total), regenerated with
`python tools/make_media_fixtures.py` (needs ffmpeg with libx264, libx265, libsvtav1,
libvpx-vp9, libxvid).

---

## 10. Desktop app (`gui/app.py`, `gui/style.py`)

### Layout
- **Toolbar**: Add folder (Ctrl+O), Add files (Ctrl+Shift+O), Match (F5), Apply all
  (Ctrl+Enter), Undo last (Ctrl+Z), Accept all review, Clear, Settings, Check for updates.
- **Options bar**: "Match as" (auto/tv/anime/movie) and "Season" override (0 = auto);
  apply on the next Match.
- **Columns**: each title (one show or one movie per dropped root; unmatched files grouped
  by folder) is a `SectionPanel` card with a table (checkbox, Status, Original name,
  New name, Conf.), the planned folder rename in the footer, "Accept review" and an
  accented **Apply (n)** button. Up to **4 columns** are visible (`MAX_VISIBLE`); when one
  is finished it fades out and the next queued title fades in.
- **Trace pane** at the bottom: full parse + match trace of the selected row.
- **Status bar**: totals and a progress indicator.
- Rows are tinted: AUTO green, REVIEW amber, UNMATCHED grey, DONE blue. AUTO rows with a
  new name start ticked.

### Behaviour
- Drag-and-drop folders/files from Explorer (requires the app to run **unelevated**; see
  §11). Paths are remembered in `recent_paths`.
- Matching runs in a `MatchWorker` QThread, which also calls `build_plan` to fill names.
- Right-click a row: Accept, Reject, Re-match as tv/anime/movie, Re-match with season…,
  Open containing folder. Re-matching replaces only those rows.
- An UNMATCHED row with a guess shows "? Title (Year): not sure, tick to accept". Ticking it (or
  Accept) names it and re-splits the columns (`_regroup`), so the title gets its own column.
- `split_sections` builds the columns using `title_groups`, so cross-provider season
  folders stay one column; it computes `folder_new_name` / `folder_src` for the footer.
- **Apply** on a column: builds ops for the ticked rows; the column's dropped folder is
  renamed **only when every pending file of that title is accepted** (and a show's folder only
  when it holds no other title); shows a confirmation
  with a preview; marks rows DONE; follows renamed folders so later actions use real paths.
- **Undo** reverts the last batch and re-matches the dropped paths.
- **Settings**: TMDb key (masked), TV scheme, movie scheme, rename folders, prefer
  original-language titles, recursive scan, "Organize into" output folder. Saving
  re-matches.
- **Theme** (`style.py`): Fusion style with a palette + stylesheet; follows Windows
  dark/light (`styleHints().colorScheme()`); teal accent `#2fc7b5` (dark) / `#0e8f83`
  (light) matching the icon; `QPushButton[accent="true"]` is the accented button.
- **Icon**: folder with a filmstrip, source `assets/icon.svg`; regenerate with
  `QT_QPA_PLATFORM=offscreen python tools/make_icon.py`, then copy `assets/icon.ico` to
  `src/mediarenamer/gui/icon.ico`.

---

## 11. Install, build and OTA updates

### Installed layout
- App: `C:\Program Files\MediaRenamer\MediaRenamer.exe` (+ `_internal\`, `Setup.exe`).
- Start Menu and Desktop shortcuts; uninstall entry under
  `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MediaRenamer`.
- User data (survives reinstall): `~/.mediarenamer/` → `config.json`, `cache.json`,
  `journal.jsonl`.

### Installer (`tools/installer_stub.py`)
A PyInstaller **onefile** exe with `--uac-admin` that embeds `app.zip` + `VERSION`.
It kills a running copy, extracts to the install dir with a stage-and-swap, creates
shortcuts (PowerShell `WScript.Shell`), writes the uninstall registry key, copies itself as
`Setup.exe`, then relaunches the app **through `explorer.exe` so it runs unelevated**
(an elevated window cannot receive drag-and-drop from Explorer). Flags: `/S` silent,
`/uninstall`.

### Build (`tools/build_installer.py`)
1. PyInstaller **onedir** build of `tools/entry_gui.py` with the icon and `gui/icon.ico`
   as data.
2. **Prune** Qt pieces a QtWidgets app never loads (QML/Quick, Qt PDF, QtNetwork,
   virtual keyboard, `opengl32sw.dll`, Direct2D platform plugin, rare image formats):
   app 119 → 74 MB, installer 60 → 40 MB.
3. Zip to `build/app.zip`, write `build/VERSION`, build the onefile installer
   → `dist/MediaRenamer-Setup.exe`.

PyInstaller gotchas already solved: the entry script must use **absolute imports**
(`gui/__main__.py`'s relative import breaks when frozen); `--add-data` paths must be
**absolute** because `--specpath build_spec` changes the base directory.

### OTA updates (`update.py`)
- On startup of the **frozen** app (3 s delay) and via "Check for updates", it reads
  `https://api.github.com/repos/Fettucciny/mediarenamer/releases/latest`, compares the tag
  with `__version__`, and looks for the asset `MediaRenamer-Setup.exe`. The repo is
  **public**, so no token is needed.
- On "Yes": downloads to `%TEMP%\MediaRenamer-Setup-<ver>.exe` with progress, launches it
  with **`ShellExecuteW … "/S"`** (plain `subprocess` fails with WinError 740 because the
  installer requires elevation), then quits. The silent installer replaces the files and
  relaunches the app. If launching fails, a dialog names the saved installer path.
- Running from source, updates are only reported, never installed.

### Release process
1. Bump the version in **both** `pyproject.toml` and `src/mediarenamer/__init__.py`.
2. `python tools/build_installer.py`
3. Commit, push `main`.
4. `gh release create v<ver> dist/MediaRenamer-Setup.exe --repo Fettucciny/mediarenamer
   --title "..." --notes "..."` — publishing is outward-facing: **get the owner's explicit
   OK first** (Claude's auto-mode classifier also blocks it until they approve).

Releases so far: v0.1.0–v0.1.2 (installer, OTA fixes), v0.2.0 (movie folders, year-less
TV folders), v0.3.0 (icon + theme), v0.3.1 (slim build).

---

## 12. Command line (`cli.py`)

```
python -m mediarenamer match <path> [-r] [-v] [--kind auto|tv|anime|movie] [--season N] [--output DIR]
python -m mediarenamer apply <path> [-r] [--yes] [--accept-review] [...same options]
python -m mediarenamer undo
```
`match` is a dry run (prints each file, its status, confidence and new name; `-v` prints the
full trace; `[FOLDER]` lines show folder renames). `apply` asks for confirmation unless
`--yes`, and applies AUTO only unless `--accept-review`. `-r` is needed to include
subfolders. `scan()` treats the dropped folder's own name as path context, so scanning
`Severance/` still knows the show.

---

## 13. Development and testing

- Run from source: `MediaRenamer.cmd`, or `python -m mediarenamer.gui` (the package is
  installed editable with `pip install -e . --no-deps`). Requires Python 3.14 and PySide6.
- Tests: `python -m unittest discover -s tests` (65 tests). GUI tests run headless; set
  `QT_QPA_PLATFORM=offscreen` and `QT_QPA_FONTDIR=C:/Windows/Fonts`.
- `tests/test_naming.py` uses real temp folders for movie-folder tests, because
  `_other_videos_on_disk` reads the disk.
- Screenshots of the GUI can be rendered offscreen with `win.grab().save(...)`.
- API responses are cached, so repeated end-to-end runs are fast and mostly offline.
- Commit messages end with the `Co-Authored-By:` line the session is given.

---

## 14. Known quirks

- The Settings checkbox label still says "Rename a dropped folder to
  'Title (Year) {tmdb-ID}'" (and `config.py`'s comment matches); the actual forms are
  `Show {id}` for TV and the movie-file stem for movies (§6).
- Without a TMDb key, movies and CJK TV matching degrade (movies all UNMATCHED).
- Jikan is unreachable on the owner's network, so anime episode titles are often absent.
- WMV files get `vf/vc` only from file-name tags (§9).
- Undo after a folder rename re-resolves the dropped path to its parent if the old path
  no longer exists.
