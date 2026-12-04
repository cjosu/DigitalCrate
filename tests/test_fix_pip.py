"""Regression tests for the mining-pipeline review fixes (PIP-*): sample ids that never overwrite another sample,
re-mining that keeps a song's samples until the new ones are in, long/short skips that stick, and the smaller fixes."""
import hashlib
import urllib.error

import numpy as np
import pytest
import soundfile as sf

from digitalcrate import config as C
from digitalcrate import db as DB


@pytest.fixture
def lib(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    (root / "_data").mkdir(parents=True)
    monkeypatch.setattr(C, "LIB_ROOT", root)
    monkeypatch.setattr(C, "DATA_DIR", root / "_data")
    monkeypatch.setattr(DB, "DATA_DIR", root / "_data")
    monkeypatch.setattr(DB, "DB_PATH", root / "_data" / "samples.sqlite")
    return root


def _wav(root, rel):
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(root / rel), np.zeros((441, 2), np.float32), 44100)


# ---- PIP-1: ids

def test_sample_id_keeps_six_hex_and_lengthens_only_on_a_clash(lib):
    from digitalcrate.audio import sample_id
    con = DB.connect()
    key = "song.flac|other|12.00|loop"
    h = hashlib.sha1(key.encode()).hexdigest()
    assert sample_id(con, key) == h[:6]                       # the id existing samples already have
    assert sample_id(None, key) == h[:6]
    assert sample_id(con, key, taken={h[:6]}) == h[:8]          # a second cut at the same start in this batch
    con.execute("INSERT INTO tracks (id, path) VALUES (1, 'a'), (2, 'b')")
    con.execute("INSERT INTO samples (id, track_id, category, path) VALUES (?, 2, 'Vocals', 'x.wav')", (h[:6],))
    ours = lambda r: r["track_id"] == 1 and r["parent_id"] is None and r["category"] != "Percussion"
    assert sample_id(con, key, ours=ours) == h[:8]               # another song's sample has it: never replaced
    con.execute("UPDATE samples SET track_id=1")
    assert sample_id(con, key, ours=ours) == h[:6]               # this song's own old row (re-mining): same id again


# ---- PIP-3, PIP-4, PIP-8: the per-track lifecycle

class _Feat:
    def __init__(self, *a, **k):
        self.pratio = np.zeros(10)

    def active(self):
        return np.ones(10, bool)


TK = dict(bpm=100.0, bpm_conf=1.0, tempo_ok=True, pc=9, scale="minor", camelot="8A", key_strength=0.8)


@pytest.fixture
def mining(lib, monkeypatch):
    """process_track with the audio work stubbed out: it finds nothing, so only the bookkeeping runs."""
    from digitalcrate import process as P
    from digitalcrate import pads
    secs = {"n": 20}
    monkeypatch.setattr(P, "decode", lambda path: np.zeros((2, C.SR * secs["n"]), np.float32))
    monkeypatch.setattr(P, "track_tempo_key", lambda y: dict(TK))
    monkeypatch.setattr(P, "SourceFeat", _Feat)
    monkeypatch.setattr(P, "bars", lambda tk, y, mix: (np.arange(0, 20, 2.4), "grid"))
    monkeypatch.setattr(P, "find_candidates", lambda *a: ([], {}))
    monkeypatch.setattr(pads, "find", lambda *a, **k: [])
    monkeypatch.setattr(P, "_COLUMNS", [])  # (the columns go on this test's own database)
    con = DB.connect()
    con.execute("INSERT INTO tracks (id, path, artist, title, duration, status, policy) "
                "VALUES (1, 'song.flac', 'A', 'T', 20, 'done', 'source')")
    old = "Vocals/Phrases/VoxPhrase_08A-Am_100bpm_A-T_0m10s_abc123.wav"
    _wav(lib, old)
    con.execute("INSERT INTO samples (id, track_id, category, subtype, kind, path) VALUES ('abc123', 1, 'Vocals', "
                "'Phrases', 'phrase', ?)", (old,))
    con.commit()
    return P, con, old, secs


def test_remining_keeps_the_old_samples_when_it_fails(mining, monkeypatch, lib):
    P, con, old, _ = mining

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(P, "_finish", boom)
    P.run(reprocess=True, verbose=False)
    assert (lib / old).exists()                                   # the file is still there...
    assert DB.connect().execute("SELECT COUNT(*) FROM samples WHERE track_id=1").fetchone()[0] == 1  # ...and its row
    assert DB.connect().execute("SELECT status FROM tracks WHERE id=1").fetchone()[0] == "error"  # retried next run


def test_remining_replaces_the_old_samples_once_it_succeeds(mining, lib):
    P, con, old, _ = mining
    assert P.process_track(con, con.execute("SELECT * FROM tracks WHERE id=1").fetchone(), "never") == 0
    assert not (lib / old).exists()
    assert DB.connect().execute("SELECT COUNT(*) FROM samples WHERE track_id=1").fetchone()[0] == 0


def test_run_no_longer_deletes_before_mining(mining):
    import inspect
    P = mining[0]
    src = inspect.getsource(P.run)
    assert src.count("remove_track_files") == 1                  # the duplicate branch only


def test_too_short_skip_is_committed(mining):
    P, con, _, secs = mining
    secs["n"] = 3
    P.process_track(con, con.execute("SELECT * FROM tracks WHERE id=1").fetchone(), "never")
    r = DB.connect().execute("SELECT status, error FROM tracks WHERE id=1").fetchone()  # (another connection sees it)
    assert tuple(r) == ("skipped", "too short")


def test_too_long_tracks_are_skipped_before_decoding(mining, monkeypatch):
    P, con, old, _ = mining
    con.execute("UPDATE tracks SET duration=?, status='error' WHERE id=1", (P.MAX_DUR + 60,))
    con.commit()

    def no(*a):
        raise AssertionError("decoded a track over the limit")
    monkeypatch.setattr(P, "decode", no)
    monkeypatch.setattr(P, "duplicate_of", lambda con, row: None)
    P.run(verbose=False)
    r = DB.connect().execute("SELECT status, error FROM tracks WHERE id=1").fetchone()
    assert r[0] == "skipped" and r[1].startswith("too long")
    assert DB.connect().execute("SELECT COUNT(*) FROM samples WHERE track_id=1").fetchone()[0] == 1  # nothing removed


# ---- PIP-5

def test_musicbrainz_outage_raises_instead_of_reading_as_no_samples(monkeypatch):
    from digitalcrate import mbz

    def down(*a, **k):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(mbz.urllib.request, "urlopen", down)
    monkeypatch.setattr(mbz.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        mbz._get("https://musicbrainz.invalid/x")

    def gone(*a, **k):
        raise urllib.error.HTTPError("u", 404, "nf", {}, None)
    monkeypatch.setattr(mbz.urllib.request, "urlopen", gone)
    assert mbz._get("https://musicbrainz.invalid/x") is None      # "not on MusicBrainz" is still an answer


# ---- PIP-7

def test_drumsep_removes_its_temp_folder_on_failure(lib, monkeypatch):
    from digitalcrate import percussion as PC

    class Sep:
        output_dir = None

        def separate(self, src):
            raise RuntimeError("model failed")
    monkeypatch.setattr(PC, "_sep", Sep())
    with pytest.raises(RuntimeError):
        PC.drumsep(np.zeros((2, 4410), np.float32))
    assert not any(p.is_dir() for p in (lib / "_data").iterdir())


def test_percussion_run_rolls_back_a_failed_track(lib, monkeypatch):
    from digitalcrate import percussion as PC
    con = DB.connect()
    con.execute("INSERT INTO tracks (id, path, policy) VALUES (1, 'a', 'source'), (2, 'b', 'source')")
    con.commit()

    def track(con, r):
        if r["id"] == 1:
            con.execute("UPDATE tracks SET title='half done' WHERE id=1")
            raise RuntimeError("write failed")
        con.execute("UPDATE tracks SET title='ok' WHERE id=2")
        con.commit()
        return 1
    monkeypatch.setattr(PC, "process_track", track)
    PC.run()
    titles = dict(DB.connect().execute("SELECT id, title FROM tracks").fetchall())
    assert titles == {1: None, 2: "ok"}                          # the failed track's write never got committed


# ---- recat: a moved sample keeps its measured tuning

def test_moving_a_sample_moves_its_notes_row(lib):
    from digitalcrate.recat import move_sample
    con = DB.connect()
    old = "Pads & Atmospheres/Free/Pad_08A-Am_free_X-Y_0m10s_abc123.wav"
    _wav(lib, old)
    con.execute("INSERT INTO tracks (id, path) VALUES (1, 'x')")
    con.execute("INSERT INTO samples (id, track_id, category, subtype, kind, path) VALUES ('abc123', 1, "
                "'Pads & Atmospheres', 'Free', 'free', ?)", (old,))
    con.execute("CREATE TABLE IF NOT EXISTS sample_notes (path TEXT PRIMARY KEY, fine BLOB, cents REAL, clarity REAL)")
    con.execute("INSERT INTO sample_notes VALUES (?, x'00', 12.0, 0.5)", (old,))
    new = move_sample(con, con.execute("SELECT * FROM samples").fetchone(), "Strings & Orchestral", "Free")
    con.commit()
    assert [r[0] for r in con.execute("SELECT path FROM sample_notes")] == [new]


# ---- PIP-14: shared helpers

def test_envelope64_matches_the_old_one_and_handles_short_clips():
    from digitalcrate.audio import envelope64, clap_clip
    y = np.random.default_rng(0).standard_normal((2, 5000)).astype(np.float32)
    a = np.abs(y).max(0)
    env = [float(x.max()) for x in np.array_split(a, 64)]  # (process.py's copy)
    old = (np.array(env) / (max(env) + 1e-9) * 99).astype(int).tolist()
    assert envelope64(y) == old
    assert envelope64(np.zeros((2, 10), np.float32)) == [0] * 64  # (edit.store used to crash on these)
    m = np.arange(C.SR * 30, dtype=np.float32)
    c = clap_clip(m)
    assert len(c) == C.SR * 10 and c[0] == C.SR * 10            # the middle 10 s
    assert len(clap_clip(m[:C.SR])) == C.SR
