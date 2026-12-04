"""Regression tests for the REC review fixes (recommendation and taste), on throwaway data."""
import sqlite3
import threading
import time

import numpy as np
import pytest

from digitalcrate import taste
from digitalcrate.db import SCHEMA
from digitalcrate.reco import eval as E, live
from digitalcrate.reco import items as I
from digitalcrate.reco.models import mashup as MM, taste as T

from test_reco_taste import _library as make_library


# ---------------------------------------------------------------- REC-1: a fitted Taste keeps its own library

def test_a_library_rebuild_never_changes_the_one_a_fit_holds(tmp_path):
    T._LIB.clear()
    con, heard, far = make_library(tmp_path / "db.sqlite")
    old = T.library(con)
    n, key, pos = len(old["paths"]), old["key"], dict(old["pos"])
    con.execute("""INSERT INTO samples (id, track_id, category, kind, dur, clap, path) VALUES (?,?,?,?,?,?,?)""",
                ("new", 1, "Vocals", "loop", 4.0, np.ones(512, np.float16).tobytes(), "Vocals/new.wav"))
    con.commit()
    new = T.library(con)
    assert new is not old and len(new["paths"]) == n + 1
    assert old["key"] == key and len(old["paths"]) == n and old["pos"] == pos  # the old snapshot is intact
    assert T.library(con) is new


def test_items_made_before_a_library_change_keep_their_tables():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.execute("INSERT INTO tracks (id, path, artist) VALUES (1, 'a.mp3', 'A')")
    a = I.Items(con)
    a._tracks()
    c = a._c
    con.execute("INSERT INTO tracks (id, path, artist) VALUES (2, 'b.mp3', 'B')")
    b = I.Items(con)
    assert b._c is not c and "tracks" in c and "tracks" not in b._c


def test_a_part_needs_no_samples_table(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    it = I.Items(con)
    monkeypatch.setattr(it, "_samples", lambda: pytest.fail("loaded the samples table"))
    from digitalcrate import stems
    monkeypatch.setattr(stems, "_emb", lambda t, s: np.ones(512, np.float32))
    E_, m = it.clap([("part", 3, "vocals", 0, 4)])
    assert m.all()


# ---------------------------------------------------------------- REC-2: the earlier model's shared state

def test_the_old_models_trees_come_back_with_the_fit():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 5))
    tp, clf = taste._trees(X[:40], (X[:40, 0] > 0) * 1.0, X, list(range(40, 200)), 20, rng)
    assert tp is not None and clf is not None and not hasattr(taste._trees, "last")


def test_two_callers_waiting_for_the_old_model_share_one_fit(monkeypatch):
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.execute("CREATE TABLE samples (path TEXT)")
    con.execute("INSERT INTO samples VALUES ('a')")
    fits = []

    def fit(recent_hours, labels=None):
        fits.append(1)
        time.sleep(0.3)
        return dict(paths=["a"], score=[1.0], discover=[0.0], n_labels=1, n_pos=1)
    monkeypatch.setattr(taste, "_FIT", {})
    monkeypatch.setattr(taste, "_db", lambda: con)
    monkeypatch.setattr(taste, "_library", lambda c: dict(key=(1, 1), durs={}, X=None))
    monkeypatch.setattr(taste, "item_labels", lambda c, r, durs=None: {"a": (1, 1.0)})
    monkeypatch.setattr(taste, "fit", fit)
    th = [threading.Thread(target=taste._old_payload, args=(None,)) for _ in range(3)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    assert len(fits) == 1


# ---------------------------------------------------------------- REC-3: by song, everything about a held-out song

def test_a_song_fold_hides_the_songs_mashup_and_collection_rows(tmp_path):
    p = tmp_path / "db.sqlite"
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)
    con.execute("""CREATE TABLE stem_events (ts REAL, kind TEXT, stem TEXT, track INTEGER, bar0 INTEGER, n INTEGER,
                   x TEXT, y INTEGER, w REAL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS collection_items (collection TEXT, path TEXT, sample_id TEXT,
                   added_at REAL)""")
    for t in (1, 2):
        con.execute("INSERT INTO tracks (id, path) VALUES (?, ?)", (t, f"{t}.mp3"))
        con.execute("INSERT INTO samples (id, track_id, path) VALUES (?,?,?)", (f"s{t}", t, f"Vocals/s{t}.wav"))
        con.execute("INSERT INTO stem_events VALUES (?,?,?,?,?,?,?,?,?)", (100 + t, "save", "vocals", t, 0, 4, "[]", 1, 1))
        con.execute("INSERT INTO collection_items VALUES ('c', ?, ?, ?)", (f"Vocals/s{t}.wav", f"s{t}", 100.0))
    con.commit()
    con.close()
    src = E.Source(p)
    try:
        ex = [E.Example(("sample", "Vocals/s1.wav"), 1.0, group=1), E.Example(("sample", "Vocals/s2.wav"), 0.0, group=2)]
        fd = E.Fold("song", "k0", [0], [1])
        assert fd.hide(ex) == {("sample", "Vocals/s1.wav")}
        m = src.masked(fd.hide(ex, songs=True))
        assert [r[0] for r in m.execute("SELECT track FROM stem_events")] == [2]
        assert [r[0] for r in m.execute("SELECT path FROM collection_items")] == ["Vocals/s2.wav"]
        m.close()
    finally:
        src.close()


def test_new_songs_counts_mashup_as_touched():
    from digitalcrate.reco.tasks import NewSongs
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.execute("""CREATE TABLE stem_events (ts REAL, kind TEXT, stem TEXT, track INTEGER, bar0 INTEGER, n INTEGER,
                   x TEXT, y INTEGER, w REAL)""")
    con.execute("INSERT INTO stem_events VALUES (1, 'save', 'vocals', 7, 0, 4, '[]', 1, 1)")
    train = E.Train(con, [], E.Fold("sample", "k0", [], []), "new_songs")
    assert not NewSongs().keep(train, E.Example(("sample", "x"), 1.0, group=7))
    assert NewSongs().keep(train, E.Example(("sample", "y"), 1.0, group=8))


# ---------------------------------------------------------------- REC-4: refit only when the evidence changed

def _labels_db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.execute("CREATE TABLE IF NOT EXISTS events (ts REAL, path TEXT, sample_id TEXT, type TEXT, value REAL, context TEXT)")
    con.execute("""CREATE TABLE IF NOT EXISTS favorites (path TEXT PRIMARY KEY, sample_id TEXT, label TEXT,
                   added_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    return con


def test_a_relisten_or_a_suggestion_leaves_the_evidence_hash_alone():
    con = _labels_db()
    con.execute("INSERT INTO events VALUES (1, 'a.wav', NULL, 'listen', 0.5, NULL)")
    h0 = live.evidence_hash(con, live.evidence_key(con))
    con.execute("INSERT INTO events VALUES (2, 'a.wav', NULL, 'listen', 0.9, NULL)")
    con.execute("""INSERT INTO events VALUES (3, 'a.wav', NULL, 'suggest', NULL, '{"action": "shown", "move": "m"}')""")
    assert live.evidence_hash(con, live.evidence_key(con)) == h0
    con.execute("INSERT INTO favorites (path, added_at) VALUES ('a.wav', '2026-01-01 00:00:00')")
    assert live.evidence_hash(con, live.evidence_key(con)) != h0


def test_a_background_refit_with_unchanged_evidence_keeps_the_fit(monkeypatch):
    con = _labels_db()
    calls = []
    monkeypatch.setattr(T, "fit", lambda c: calls.append(1))
    monkeypatch.setattr(live, "evidence_hash", lambda c, k: "same")

    class F:
        evidence = "same"
    live.reset()
    live._S["fit"] = f = F()
    try:
        assert live.refit(con, force=False) is f and not calls
        assert live.refit(con) is None and calls == [1]  # force (the default): fits
        monkeypatch.setattr(live, "evidence_hash", lambda c, k: "changed")
        live._S["fit"] = f
        live.refit(con, force=False)
        assert calls == [1, 1]
    finally:
        live.reset()


# ---------------------------------------------------------------- REC-5: no synchronous refit on a click

def test_why_serves_the_last_old_fit(monkeypatch):
    got = []
    monkeypatch.setattr(taste, "_old_fit", lambda r=None, wait=True: (got.append(wait), (None, None))[1])
    monkeypatch.setattr(taste, "_library", lambda c: None)
    assert "error" in taste.why("x.wav") and got == [False]


# ---------------------------------------------------------------- REC-8: the forward test's cut is strict

def test_labels_before_a_cut_leave_out_the_cut_and_later_collections():
    con = _labels_db()
    con.execute("INSERT INTO events VALUES (100, 'a.wav', NULL, 'dislike', 1, NULL)")
    con.execute("INSERT INTO events VALUES (99, 'b.wav', NULL, 'dislike', 1, NULL)")
    con.execute("INSERT INTO collection_items VALUES ('c', 'c.wav', NULL, 150)")
    con.execute("INSERT INTO collection_items VALUES ('c', 'd.wav', NULL, 50)")
    lab = taste.item_labels(con, None, {}, until=100)
    assert "a.wav" not in lab and lab["b.wav"][0] == 0
    assert "c.wav" not in lab and lab["d.wav"][0] == 1


# ---------------------------------------------------------------- REC-9: built once

def test_a_fits_score_map_is_built_once():
    class Tt:
        pass
    f = live.Fit(Tt(), ["a", "b", "c"], np.array([1.0, np.nan, 3.0]), np.ones(3), None)
    s = f.scores()
    assert s is f.scores() and set(s) == {"a", "c"} and s["c"] > s["a"]


def test_style_embeddings_are_cached_per_table_state(tmp_path):
    from digitalcrate import styles
    con = sqlite3.connect(tmp_path / "db.sqlite")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE styles (track_id INTEGER PRIMARY KEY, top TEXT, probs BLOB, emb BLOB)")
    con.execute("INSERT INTO styles VALUES (1, '[[\"Jazz\", 0.5]]', NULL, ?)", (np.ones(1280, np.float16).tobytes(),))
    con.commit()
    a = styles.embeddings(con)
    assert styles.embeddings(con) is a and a[2] is None and not a[1].flags.writeable
    assert styles.embeddings(con, with_top=True)[2] == [[["Jazz", 0.5]]]
    con.execute("INSERT INTO styles VALUES (2, '[]', NULL, ?)", (np.ones(1280, np.float16).tobytes(),))
    con.commit()
    assert len(styles.embeddings(con)[0]) == 2


# ---------------------------------------------------------------- REC-10: one 'sound' with each song left out

def test_loso_sound_for_events_is_the_per_song_function():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE stem_events (ts REAL, stem TEXT, track INTEGER, y INTEGER, w REAL)")
    rng = np.random.default_rng(1)
    V = {t: rng.normal(size=512) for t in range(1, 5)}
    for t in range(1, 5):
        con.execute("INSERT INTO stem_events VALUES (?, 'vocals', ?, ?, 1.0)", (t, t, t % 2))
    emb = lambda t, s: V[int(t)]
    ex = [E.Example(("part", t, "vocals", 0, 4), 1.0) for t in range(1, 5)]
    f = MM.loso_sound(con, emb)
    assert np.allclose(MM._loso_sound(con, emb, None, ex), [f(t, "vocals") for t in range(1, 5)])
