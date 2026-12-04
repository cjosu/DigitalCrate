"""Regression tests for the STM review fixes (Mashup back end: export staleness, sample maps, atomic writes, saves)."""
import json
import sqlite3
import threading

import numpy as np
import pytest
import soundfile as sf

from conftest import SR, tone


def _samples_db(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript("""CREATE TABLE tracks (id INTEGER PRIMARY KEY, artist TEXT, title TEXT);
        CREATE TABLE samples (id INTEGER PRIMARY KEY, path TEXT, category TEXT, subtype TEXT, kind TEXT, dur REAL,
            key TEXT, scale TEXT, key_from TEXT, chroma TEXT, track_id INTEGER, parent_id INTEGER, loop_q REAL,
            loop_start REAL, loop_end REAL);
        INSERT INTO tracks VALUES (1, 'A', 'Song');""")
    ch = json.dumps([1.0] + [0.0] * 11)
    c.execute("INSERT INTO samples (path, category, subtype, kind, dur, key, scale, key_from, chroma, track_id) "
              "VALUES ('Vocals/x/a.wav', 'Vocals', 'x', 'phrase', 1.0, 'C', 'major', 'audio', ?, 1)", (ch,))
    c.execute("INSERT INTO samples (path, category, subtype, kind, dur, key, scale, key_from, chroma, track_id) "
              "VALUES ('Pads & Atmospheres/x/p.wav', 'Pads & Atmospheres', 'x', 'free', 4.0, 'C', 'major', 'audio', ?, 1)",
              (ch,))
    c.commit()
    return c


def test_sample_maps_follow_a_recategorise(stems_scratch, tmp_path):
    """STM-3: a recategorise moves a sample and changes its category, the row count the same: the path lookup sees it
    at once, and the pools after samples_changed() (what recat calls)."""
    stems = stems_scratch
    con = _samples_db(tmp_path / "s.sqlite")
    assert stems._sample_row(con, "Vocals/x/a.wav")["category"] == "Vocals"
    assert [r["path"] for r in stems._oneshots(con)["rows"]] == ["Vocals/x/a.wav"]
    assert [r["path"] for r in stems._pads(con)["rows"]] == ["Pads & Atmospheres/x/p.wav"]
    con.execute("UPDATE samples SET category='Pads & Atmospheres', path='Pads & Atmospheres/x/a.wav', dur=4 WHERE id=1")
    con.commit()
    assert stems._sample_row(con, "Vocals/x/a.wav") is None
    assert stems._sample_row(con, "Pads & Atmospheres/x/a.wav")["category"] == "Pads & Atmospheres"
    stems.samples_changed()
    assert stems._oneshots(con)["rows"] == []  # (a phrase that is no vocal any more: no one-shot)
    assert sorted(r["path"] for r in stems._pads(con)["rows"]) == ["Pads & Atmospheres/x/a.wav", "Pads & Atmospheres/x/p.wav"]


def test_a_moved_samples_notes_are_found_under_its_new_path(tmp_path):
    """STM-3: sample_notes is keyed by path; a sample moved by recat (the moved table) keeps its notes."""
    from digitalcrate import notes as N
    con = sqlite3.connect(tmp_path / "n.sqlite")
    N._N["n"] = -1
    f = np.zeros(36, np.float32)
    f[0] = 1.0
    N._tables(con)
    con.execute("INSERT INTO sample_notes VALUES ('Vocals/a.wav', ?, 0.0, 0.5)", (f.tobytes(),))
    con.commit()
    assert set(N.notes(con)) == {"Vocals/a.wav"}
    con.execute("CREATE TABLE moved (old TEXT PRIMARY KEY, new TEXT)")
    con.execute("INSERT INTO moved VALUES ('Vocals/a.wav', 'Pads/a.wav')")
    con.commit()
    got = N.notes(con)
    assert set(got) == {"Vocals/a.wav", "Pads/a.wav"} and got["Pads/a.wav"][1] == 0.0
    # a re-measure (INSERT OR REPLACE of the same path, the count the same) is read again
    con.execute("INSERT OR REPLACE INTO sample_notes VALUES ('Vocals/a.wav', ?, 10.0, 0.5)", (f.tobytes(),))
    con.commit()
    assert N.notes(con)["Vocals/a.wav"][1] == 10.0
    N._N["n"] = -1


def test_conform_publishes_through_temp_files_of_its_own(tmp_path, monkeypatch):
    """STM-4: writers never share a temp file; the pulse cache is read again under a lock and a bad file is no crash."""
    from digitalcrate import conform
    out = tmp_path / "x.wav"
    seen = []

    def write(tmp):
        seen.append(tmp)
        sf.write(tmp, np.zeros((100, 2), np.float32), SR)
    ts = [threading.Thread(target=conform._publish, args=(out, write)) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(seen)) == 8 and out.exists() and sf.info(str(out)).frames == 100
    assert [p.name for p in tmp_path.iterdir()] == ["x.wav"]  # no temp file left behind
    monkeypatch.setattr(conform, "PULSE_CACHE", tmp_path / "pulse.json")
    (tmp_path / "pulse.json").write_text("{not json")
    assert conform._pulse_cache() == {}
    with conform._PULSE_LOCK:
        pass


def test_save_refuses_a_mix_changed_elsewhere_and_survives_its_record(stems_scratch, monkeypatch):
    """STM-8: save_mix with the updated_at the page opened it with refuses when another save came in between; a
    failure in the save's record (log) does not fail the save."""
    stems = stems_scratch
    at = stems.save_mix("m", dict(bpm=90, slots={}))
    assert stems.mixes("m")[0]["updated_at"] == at
    at2 = stems.save_mix("m", dict(bpm=91, slots={}), expected=at)
    assert at2 != at
    with pytest.raises(stems.Changed):
        stems.save_mix("m", dict(bpm=92, slots={}), expected=at)  # (another window saved at2 since)
    assert json.loads(stems._db().execute("SELECT state FROM stem_mixes").fetchone()[0])["bpm"] == 91
    assert stems.save_mix("new", dict(bpm=1, slots={}), expected="anything")  # (no row yet: nothing to clash with)

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(stems, "log", boom)
    got = stems.save("m", dict(bpm=93, slots={}), dict(bpm=93, slots={}))
    assert got and json.loads(stems._db().execute("SELECT state FROM stem_mixes WHERE name='m'").fetchone()[0])["bpm"] == 93


def test_one_shot_loop_ignores_steps_past_its_cycle(tmp_path, monkeypatch):
    """STM-6: a stale step past the cycle (16 * n) plays nothing, as in the mixer (no fragment wrapped to the start)."""
    from digitalcrate import stems
    sample = tmp_path / "s.wav"
    sf.write(sample, tone(220, 0.6).T, SR)
    monkeypatch.setattr(stems, "shot_source", lambda *a, **k: sample)
    part = dict(sample=sample.name, steps=[0], n=1)
    stems.oneshot_loop(part, 100, None, tmp_path / "a.wav")
    stems.oneshot_loop(dict(part, steps=[0, 20, -3]), 100, None, tmp_path / "b.wav")
    a, b = (sf.read(str(tmp_path / f), dtype="float32")[0] for f in ("a.wav", "b.wav"))
    assert np.array_equal(a, b)


def test_copy_fresh_copies_again_when_the_source_changed(tmp_path):
    """STM-1: an exported copy is made again when its source changed (a re-export never keeps the old audio)."""
    from digitalcrate import stems
    import os
    src, dst = tmp_path / "a.wav", tmp_path / "b.wav"
    src.write_bytes(b"one")
    stems._copy_fresh(src, dst)
    assert dst.read_bytes() == b"one"
    src.write_bytes(b"two!")
    os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 10 ** 9))
    stems._copy_fresh(src, dst)
    assert dst.read_bytes() == b"two!"
    assert stems._digest(src) == stems._digest(dst)
    (tmp_path / "c.wav").write_bytes(b"one")
    assert stems._digest(tmp_path / "c.wav") != stems._digest(dst)


def test_re_export_under_the_same_name_never_keeps_stale_parts(tmp_path, monkeypatch, stems_scratch):
    """STM-1: (b) a stem part exported at another tempo is another file; (a) a one-shot whose pattern changed, its
    effects rendered in, is another file too (the baked copy is keyed by its audio, not just its effects)."""
    from test_units import _live_set, _mash_env
    stems, part, (A, B, C) = _mash_env(stems_scratch, tmp_path, monkeypatch)
    files = lambda ls: sorted(c.find("SampleRef/FileRef/Path").get("Value") for c in ls.iter("AudioClip"))
    dest = tmp_path / "ableton" / "Mashups" / "Unit stale"
    one = dict(label="A", order=["other"], roles={}, slots=dict(other=part("other", 2)))
    f1 = files(_live_set(dest / stems.export("Unit stale", 100, "C", [one], reveal=False, effects="dry")["als"]))
    f2 = files(_live_set(dest / stems.export("Unit stale", 104, "C", [one], reveal=False, effects="dry")["als"]))
    assert f1 != f2 and sf.info(f1[0]).frames != sf.info(f2[0]).frames
    pattern = {"v": 0.1}

    def loop(p, bpm, key, out, areas=True):
        sf.write(str(out), np.full((SR, 2), pattern["v"], np.float32), SR)
        return 4
    monkeypatch.setattr(stems, "oneshot_loop", loop)
    shot = dict(label="A", order=["s1"], roles={"s1": "oneshot"},
                slots=dict(s1=dict(sample="x.wav", steps=[0], n=1, artist="A", title="T", eq=[3, 0, 0])))
    g1 = files(_live_set(dest / stems.export("Unit stale", 100, "C", [shot], reveal=False, effects="rendered")["als"]))
    pattern["v"] = 0.3
    g2 = files(_live_set(dest / stems.export("Unit stale", 100, "C", [shot], reveal=False, effects="rendered")["als"]))
    assert g1 != g2 and " fx" in g2[0]
    assert np.abs(sf.read(g2[0])[0]).max() > np.abs(sf.read(g1[0])[0]).max()
