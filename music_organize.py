#!/usr/bin/env python3
"""Organize a music library into <Library>/<Artist>/<Title>.<ext> without ever deleting a file.

  plan   (default, read-only)  scan the library and write plan.csv + a summary
  apply                        carry out a plan: rename/move songs, quarantine duplicates, remove empty folders

Rules:
  * Artist and title come from the file's tags (read with ffprobe). Untagged files go to "_Unknown Artist";
    an artist is never guessed from a file name.
  * Duplicates (same artist + title) keep the best copy: lossless first, then higher bitrate, then the
    larger file. The others move to a dated "_Duplicates_<task>_YYYYMMDD" folder. Nothing is hard-deleted.
  * Moves stay inside the library root. Folders starting with "_Duplicates_" or "_Organize_Logs_" are never touched.
  * Junk files such as Thumbs.db are moved into the log folder, not deleted, before an empty folder is removed.
  * Every quarantine and log folder gets a README_ARCHIVE.txt with the run name, date, and counts.
  * Nothing changes on disk until you run `apply`, and `apply` writes a moves.csv you can use to undo.

Usage:
  python3 music_organize.py plan  /path/to/Music --task tidy --plan plan.csv
  python3 music_organize.py apply /path/to/Music --task tidy --plan plan.csv
Requires ffprobe (from ffmpeg) on the PATH for tag reading.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict

AUDIO_EXT = {".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".wma", ".aiff", ".alac"}
LOSSLESS = {".flac", ".wav", ".aiff", ".alac"}
JUNK = {"desktop.ini", "thumbs.db", ".ds_store"}
PROTECTED_PREFIXES = ("_Duplicates_", "_Organize_Logs_")
UNKNOWN = "_Unknown Artist"
BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(s: str, fallback: str) -> str:
    s = BAD_CHARS.sub("_", s).strip().rstrip(". ")
    return s[:150] or fallback


def read_tags(path: str) -> dict:
    """Return {'artist', 'title', 'bitrate'} using ffprobe. Missing values are empty strings or 0."""
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
                             capture_output=True, text=True, timeout=30, check=True).stdout
        fmt = json.loads(out).get("format", {})
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"artist": "", "title": "", "bitrate": 0}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    artist = tags.get("album_artist") or tags.get("artist") or ""
    return {"artist": artist.strip(), "title": (tags.get("title") or "").strip(), "bitrate": int(fmt.get("bit_rate") or 0)}


def is_protected(rel: str) -> bool:
    return any(part.startswith(PROTECTED_PREFIXES) for part in rel.split(os.sep))


def scan(root: str, tag_reader=read_tags) -> list[dict]:
    songs = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        dirnames[:] = [d for d in dirnames if not is_protected(os.path.join(rel_dir, d))]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in AUDIO_EXT:
                continue
            src = os.path.join(dirpath, fn)
            t = tag_reader(src)
            artist = safe_name(t["artist"], UNKNOWN) if t["artist"] else UNKNOWN
            title = safe_name(t["title"], "") if t["title"] else ""
            if not title:           # keep the original title-ish name when there is no title tag
                title = safe_name(os.path.splitext(fn)[0], "Untitled")
            songs.append({"src": src, "artist": artist, "title": title, "ext": ext,
                          "bitrate": t["bitrate"], "size": os.path.getsize(src)})
    return songs


def quality(s: dict) -> tuple:
    return (s["ext"] in LOSSLESS, s["bitrate"], s["size"])


def make_plan(root: str, songs: list[dict], quarantine_rel: str) -> list[dict]:
    groups = defaultdict(list)
    for s in songs:
        groups[(s["artist"].lower(), s["title"].lower())].append(s)
    plan = []
    for (_, _), items in sorted(groups.items()):
        items.sort(key=quality, reverse=True)
        keep, extras = items[0], items[1:]
        dest = os.path.join(root, keep["artist"], keep["title"] + keep["ext"])
        if os.path.abspath(keep["src"]) != os.path.abspath(dest):
            plan.append({"action": "move", "source": keep["src"], "destination": dest, "reason": "organize"})
        for n, e in enumerate(extras, 1):
            qdest = os.path.join(root, quarantine_rel, e["artist"], f"{e['title']} ({n}){e['ext']}")
            plan.append({"action": "quarantine", "source": e["src"], "destination": qdest, "reason": "duplicate"})
    return plan


def write_csv(path: str, rows: list[dict], fields=("action", "source", "destination", "reason")) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def inside(root: str, path: str) -> bool:
    return os.path.commonpath([os.path.abspath(root), os.path.abspath(path)]) == os.path.abspath(root)


def apply_plan(root: str, plan: list[dict], log_dir: str) -> dict:
    os.makedirs(log_dir, exist_ok=True)
    done, skipped = [], []
    for step in plan:
        src, dest = step["source"], step["destination"]
        if not (inside(root, src) and inside(root, dest)):
            skipped.append({**step, "reason": "outside library root"})
            continue
        if not os.path.exists(src) or os.path.exists(dest):
            skipped.append({**step, "reason": "source missing or destination exists"})
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(src, dest)
        done.append(step)
    removed = remove_empty_dirs(root, os.path.join(log_dir, "junk_files"))
    write_csv(os.path.join(log_dir, "moves.csv"), done)
    write_csv(os.path.join(log_dir, "skipped.csv"), skipped)
    summary = {"moved": sum(s["action"] == "move" for s in done),
               "quarantined": sum(s["action"] == "quarantine" for s in done),
               "skipped": len(skipped), "empty_folders_removed": removed}
    return summary


def remove_empty_dirs(root: str, junk_dest: str) -> int:
    """Remove folders that are empty or hold only junk files (Thumbs.db and friends).
    Junk files are moved to junk_dest, not deleted. Only empty folders are removed (rmdir)."""
    removed = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        rel = os.path.relpath(dirpath, root)
        if rel == "." or is_protected(rel):
            continue
        entries = os.listdir(dirpath)
        if all(e.lower() in JUNK and os.path.isfile(os.path.join(dirpath, e)) for e in entries):
            for e in entries:
                os.makedirs(junk_dest, exist_ok=True)
                target = os.path.join(junk_dest, f"{removed}_{e}")
                shutil.move(os.path.join(dirpath, e), target)
            os.rmdir(dirpath)
            removed += 1
    return removed


def write_archive_readme(folder: str, task: str, summary: dict) -> None:
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "README_ARCHIVE.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"Run: {task}\nDate: {dt.date.today().isoformat()}\n")
        fh.write("Created by music_organize.py. Files here were moved, never deleted.\n")
        for k, v in summary.items():
            fh.write(f"{k}: {v}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["plan", "apply"])
    ap.add_argument("root")
    ap.add_argument("--task", default="organize")
    ap.add_argument("--plan", default="plan.csv")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    stamp = dt.date.today().strftime("%Y%m%d")
    quarantine_rel = f"_Duplicates_{a.task}_{stamp}"
    log_rel = f"_Organize_Logs_{a.task}_{stamp}"
    if a.mode == "plan":
        songs = scan(root)
        plan = make_plan(root, songs, quarantine_rel)
        write_csv(a.plan, plan)
        moves = sum(p["action"] == "move" for p in plan)
        dups = sum(p["action"] == "quarantine" for p in plan)
        unknown = sum(s["artist"] == UNKNOWN for s in songs)
        print(f"{len(songs)} songs scanned: {moves} to move or rename, {dups} duplicates to quarantine, {unknown} with no artist tag.")
        print(f"Plan written to {a.plan}. Nothing has been changed. Review it, then run: apply")
        return 0
    with open(a.plan, newline="", encoding="utf-8") as fh:
        plan = list(csv.DictReader(fh))
    summary = apply_plan(root, plan, os.path.join(root, log_rel))
    write_archive_readme(os.path.join(root, log_rel), a.task, summary)
    if any(p["action"] == "quarantine" for p in plan):
        write_archive_readme(os.path.join(root, quarantine_rel), a.task, summary)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
