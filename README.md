# music-library-organizer

A careful command-line tool that tidies a large music folder into `Artist/Title.ext`, quarantines duplicates, and never deletes a song.

## Why

My library had grown to tens of thousands of songs scattered across album folders, with inconsistent names and duplicate copies. Mass renaming scripts are scary because one bad rule can wreck years of collecting. So this tool plans first, changes nothing until you say so, and keeps every file it touches.

## How it works

1. **`plan`** (read-only). It scans the library, reads artist, title, and bitrate tags with `ffprobe`, and writes `plan.csv` with one row per proposed move. It prints counts: songs scanned, moves, duplicates, and files with no artist tag.
2. **You review `plan.csv`.** It's a plain spreadsheet. Delete any rows you don't want.
3. **`apply`** carries out the plan and writes a `moves.csv` log you can use to undo it.

Rules built in:

- **Tags decide the artist.** A file with no artist tag goes to `_Unknown Artist`. The tool never guesses an artist from a file name.
- **Duplicates keep the best copy.** Same artist and title: lossless first, then higher bitrate, then larger file. The rest move to a dated `_Duplicates_<task>_YYYYMMDD` folder.
- **Nothing is hard-deleted.** Junk files such as `Thumbs.db` move to the log folder before an empty folder is removed.
- **Stays inside the library.** Any move whose source or destination falls outside the root is skipped and logged.
- **Hands off protected folders.** Folders that start with `_Duplicates_` or `_Organize_Logs_` are never scanned or changed.
- **Every quarantine and log folder gets a `README_ARCHIVE.txt`** with the run name, date, and counts.
- Illegal file-name characters are replaced with `_`.

## Install and use

Python 3.9+ and `ffprobe` (part of [ffmpeg](https://ffmpeg.org)). No Python packages are needed.

```bash
git clone https://github.com/rmlyman/music-library-organizer.git
cd music-library-organizer
python3 music_organize.py plan  "/path/to/Music" --task tidy --plan plan.csv
# review plan.csv, then:
python3 music_organize.py apply "/path/to/Music" --task tidy --plan plan.csv
```

Back up the library before the first `apply`. This tool is careful, but a backup is cheaper than regret.

## Test

```bash
pip install pytest
pytest
```

The tests build a throwaway library and check that the plan phase changes nothing, the best copy wins, no song file disappears, and moves outside the root are refused.

## Limits

- The tool works only as well as your tags. Fix tags first if many songs show up under `_Unknown Artist`.
- It flattens everything to one folder per artist, with no album subfolders. That is the layout I wanted, but it isn't for everyone.

## Built with Grok Bot

I wrote this with Grok Bot (Grok Build) from the rules I used when organizing my own library by hand with an assistant. MIT license.

Author: Richard Lyman.
