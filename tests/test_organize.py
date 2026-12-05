import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import music_organize as mo  # noqa: E402

TAGS = {
    "a.mp3": {"artist": "Band One", "title": "Song", "bitrate": 128000},
    "b.flac": {"artist": "Band One", "title": "Song", "bitrate": 900000},
    "c.mp3": {"artist": "", "title": "Mystery", "bitrate": 128000},
    "d.mp3": {"artist": "Solo: Act?", "title": "Tune", "bitrate": 192000},
}


def fake_reader(path):
    return TAGS[pathlib.Path(path).name]


def build_library(tmp_path):
    lib = tmp_path / "lib"
    (lib / "Album X").mkdir(parents=True)
    for name in TAGS:
        (lib / "Album X" / name).write_bytes(b"x" * (10 if name.endswith("mp3") else 20))
    (lib / "Empty").mkdir()
    (lib / "Empty" / "Thumbs.db").write_bytes(b"")
    return lib


def test_plan_keeps_best_quality_and_never_guesses_artist(tmp_path):
    lib = build_library(tmp_path)
    songs = mo.scan(str(lib), fake_reader)
    plan = mo.make_plan(str(lib), songs, "_Duplicates_t_20261205")
    quarantined = [p for p in plan if p["action"] == "quarantine"]
    assert len(quarantined) == 1 and quarantined[0]["source"].endswith("a.mp3")   # flac wins
    assert any(p["destination"].endswith("_Unknown Artist/Mystery.mp3") for p in plan)
    assert any("Solo_ Act_" in p["destination"] for p in plan)                  # unsafe characters replaced


def test_plan_phase_changes_nothing(tmp_path):
    lib = build_library(tmp_path)
    before = sorted(p.relative_to(lib) for p in lib.rglob("*"))
    mo.make_plan(str(lib), mo.scan(str(lib), fake_reader), "_Duplicates_t")
    assert before == sorted(p.relative_to(lib) for p in lib.rglob("*"))


def test_apply_moves_inside_root_and_deletes_no_songs(tmp_path):
    lib = build_library(tmp_path)
    plan = mo.make_plan(str(lib), mo.scan(str(lib), fake_reader), "_Duplicates_t_20261205")
    summary = mo.apply_plan(str(lib), plan, str(lib / "_Organize_Logs_t_20261205"))
    assert summary["quarantined"] == 1 and summary["moved"] == 3
    songs = [p for p in lib.rglob("*") if p.suffix in mo.AUDIO_EXT]
    assert len(songs) == 4                                   # every song still exists
    assert not (lib / "Empty").exists() and not (lib / "Album X").exists()
    assert (lib / "_Organize_Logs_t_20261205" / "moves.csv").exists()


def test_apply_refuses_paths_outside_root(tmp_path):
    lib = build_library(tmp_path)
    outside = tmp_path / "elsewhere" / "a.mp3"
    plan = [{"action": "move", "source": str(lib / "Album X" / "a.mp3"), "destination": str(outside), "reason": "x"}]
    summary = mo.apply_plan(str(lib), plan, str(lib / "_Organize_Logs_t"))
    assert summary["skipped"] == 1 and not outside.exists()
