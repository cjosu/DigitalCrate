"""The fixes that span modules: the saved-mix conflict protocol end to end, the render cache cap, scout preview
pruning, the shared library load, the stem taste centres, and the smaller switches."""
import http.client
import inspect
import json
import os
import sqlite3
import threading
import time
from functools import partial
from http.server import ThreadingHTTPServer

import numpy as np
import pytest


@pytest.fixture
def post(tmp_path):
    from digitalcrate import serve
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(serve.Handler, directory=str(tmp_path)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(path, body):
        c = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        c.request("POST", path, json.dumps(body), {"Host": f"localhost:{httpd.server_port}"})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out
    yield ask
    httpd.shutdown()
    httpd.server_close()


def test_saving_a_mix_changed_elsewhere_asks_first(stems_scratch, post):
    """The page sends the updated_at it opened or last saved the mix at as `expected` ("" for a name it thinks is
    new); a save from elsewhere since gets 409 {conflict} and writes nothing; without expected it saves."""
    stems = stems_scratch
    code, r = post("/api/stems/save", dict(name="m", mix=dict(bpm=90, slots={}), expected=""))  # brand new
    assert code == 200 and r["ok"] and r["updated_at"]
    opened = r["updated_at"]
    code, r = post("/api/stems/save", dict(name="m", mix=dict(bpm=91, slots={}), expected=opened))  # a plain re-save
    assert code == 200 and r["updated_at"] > opened
    elsewhere = stems.save_mix("m", dict(bpm=99, slots={}))  # (another window)
    code, r = post("/api/stems/save", dict(name="m", mix=dict(bpm=92, slots={}), expected=r["updated_at"]))
    assert code == 409 and r["conflict"] and r["updated_at"] == elsewhere and "error" not in r
    assert stems.mixes("m")[0]["state"]["bpm"] == 99
    code, r = post("/api/stems/save", dict(name="m", mix=dict(bpm=92, slots={})))  # "replace it?" yes
    assert code == 200 and stems.mixes("m")[0]["state"]["bpm"] == 92
    code, r = post("/api/stems/save", dict(name="n", mix=dict(bpm=1, slots={}), expected=""))
    assert code == 200
    assert post("/api/stems/save", dict(name="n", mix=dict(bpm=2, slots={}), expected=""))[0] == 409  # new here, not there


def test_the_page_speaks_the_same_protocol():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "digitalcrate/static/studio.js").read_text()
    assert "expected:row?row.updated_at||'':''" in js and "if(r.conflict)" in js and "delete body.expected" in js


def test_stem_taste_is_the_shared_centres(stems_scratch, monkeypatch):
    """stems._taste now calls reco.models.mashup.sound_centroids: the same numbers as the old copy, a song whose
    embedding fails left out."""
    stems = stems_scratch
    rng = np.random.default_rng(1)
    E = {(t, s): rng.normal(size=512).astype(np.float32) for t in range(6) for s in stems.STEMS}

    def emb(t, s):
        if t == 5:
            raise FileNotFoundError("gone")
        return E[(t, s)] / np.linalg.norm(E[(t, s)])
    monkeypatch.setattr(stems, "_emb", emb)
    con = stems._db()
    for i in range(40):
        con.execute("INSERT INTO stem_events (ts, stem, track, y, w) VALUES (?,?,?,?,?)",
                    (1.7e9 + i, stems.STEMS[i % 4], i % 6, i % 3 == 0, [1.0, 0.4, 1.2, 0.6][i % 4]))
    con.commit()

    def old(con):  # the copy stems.py had
        acc = {}
        for r in con.execute("SELECT stem, track, y, w FROM stem_events"):
            try:
                e = emb(r["track"], r["stem"])
            except Exception:
                continue
            d = acc.setdefault(r["stem"], [np.zeros(512), np.zeros(512)])
            d[1 if r["y"] else 0] += r["w"] * e
        return {s: tuple(v / (np.linalg.norm(v) + 1e-9) if np.linalg.norm(v) else None for v in d)
                for s, d in acc.items()}
    a, b = stems._taste(con), old(con)
    assert a.keys() == b.keys()
    for s in a:
        for x, y in zip(a[s], b[s]):
            assert (x is None and y is None) or np.array_equal(x, y)


def test_shifts_take_no_span():
    from digitalcrate import stems
    assert list(inspect.signature(stems.pitch_options).parameters) == ["state", "slot", "a", "b"]


def test_sample_pools_see_a_move_from_another_process(stems_scratch):
    stems = stems_scratch
    con = stems._db()
    con.execute("CREATE TABLE samples (id TEXT, path TEXT)")
    con.execute("INSERT INTO samples VALUES ('a', 'x.wav')")
    con.commit()
    k = stems._samples_key(con)
    con.execute("CREATE TABLE moved (old TEXT PRIMARY KEY, new TEXT)")
    con.execute("INSERT INTO moved VALUES ('x.wav', 'y.wav')")
    con.execute("UPDATE samples SET path='y.wav'")
    assert stems._samples_key(con) != k
    k = stems._samples_key(con)
    stems.samples_changed()
    assert stems._samples_key(con) != k


def test_recategorise_tells_the_mixer(monkeypatch):
    from digitalcrate import recat, stems
    calls = []
    monkeypatch.setattr(stems, "samples_changed", lambda: calls.append(1))
    monkeypatch.setattr(recat, "move_sample", lambda con, row, cat, sub: "Vocals/Chops/x.wav")
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE samples (id TEXT, category TEXT, subtype TEXT, path TEXT)")
    con.execute("INSERT INTO samples VALUES ('s', 'Vocals', 'Phrases', 'Vocals/Phrases/x.wav')")
    con.execute("""CREATE TABLE overrides (sample_id TEXT PRIMARY KEY, category TEXT, subtype TEXT, old_category TEXT,
                   old_subtype TEXT, created_at TEXT)""")
    monkeypatch.setattr(recat, "_db", lambda: con)
    recat.recategorise("s", "Vocals", "Chops")
    assert calls == [1]


def _lib(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE tracks (id INTEGER PRIMARY KEY, artist TEXT, title TEXT, album TEXT, genre TEXT, "
                "processed_at TEXT, path TEXT)")
    con.execute("CREATE TABLE samples (id TEXT, track_id INTEGER, path TEXT, category TEXT, quality REAL, clap BLOB, "
                "chroma TEXT, camelot TEXT, key_from TEXT, bpm REAL, kind TEXT)")
    con.execute("INSERT INTO tracks (id, artist) VALUES (1, 'a')")
    return con


def _add(con, i, cat="Vocals"):
    rng = np.random.default_rng(i)
    con.execute("INSERT INTO samples VALUES (?,1,?,?,?,?,?,'8A','key',90,'loop')",
                (f"s{i}", f"{cat}/x{i}.wav", cat, 0.5 + i / 100, rng.normal(size=512).astype(np.float16).tobytes(),
                 json.dumps(list(rng.random(12)))))
    con.commit()


def test_the_shared_library_load_appends_new_rows(tmp_path, monkeypatch):
    """build.cached: a saved edit (rows added) is appended to the kept load, with the same arrays a full load gives;
    anything else reloads it all."""
    from digitalcrate import build, pairing
    monkeypatch.setattr(pairing, "vectors", lambda emb, cat: None)
    build._LOADED.clear()
    con = _lib(tmp_path / "lib.sqlite")
    for i in range(5):
        _add(con, i)
    d0 = build.cached(con)
    assert build.cached(con) is d0
    _add(con, 5, "Bass & Sub")
    d1, full = build.cached(con), build.load(con)
    assert d1 is not d0 and d1["n"] == full["n"] == 6 and d0["n"] == 5  # (the old one untouched)
    order = [next(k for k, r in enumerate(full["rows"]) if r["id"] == x["id"]) for x in d1["rows"]]
    for k in ("emb", "chroma", "cat", "num", "quality", "track", "artist"):
        assert np.array_equal(d1[k], full[k][order])
    con.execute("DELETE FROM samples WHERE id='s0'")
    con.commit()
    assert [r["id"] for r in build.cached(con)["rows"]] == [r["id"] for r in build.load(con)["rows"]]
    build._LOADED.clear()


def test_the_render_cache_is_kept_under_its_cap(tmp_path):
    from digitalcrate import cachecap
    d = tmp_path / "cache"
    d.mkdir()
    (tmp_path / "outside.wav").write_bytes(b"x" * 1000)
    now = time.time()
    for k in range(6):  # 100 bytes each, used k hours ago
        f = d / f"r{k}.wav"
        f.write_bytes(b"x" * 100)
        os.utime(f, (now - 3600 * (6 - k), now - 3600 * (6 - k)))
    (d / "tmpab12.wav").write_bytes(b"x" * 100)  # being written
    os.utime(d / "tmpab12.wav", (now - 9e5, now - 9e5))
    (d / "new.wav").write_bytes(b"x" * 100)  # just made
    os.symlink(tmp_path / "outside.wav", d / "link.wav")
    n, freed = cachecap.trim(d, 500, now=now)
    left = sorted(p.name for p in d.iterdir())
    assert left == ["link.wav", "new.wav", "r3.wav", "r4.wav", "r5.wav", "tmpab12.wav"] and (n, freed) == (3, 300)
    assert (tmp_path / "outside.wav").exists()
    assert cachecap.trim(d, 0) == (0, 0)  # (0: no cap)


def test_cache_cap_setting(monkeypatch):
    from digitalcrate import config as C
    assert C.RENDER_CACHE_GB == 6  # (conftest's empty config: the default)


def test_old_scout_previews_are_pruned(monkeypatch, tmp_path):
    from digitalcrate import ytscout as Y
    d = tmp_path / "scout_yt"
    d.mkdir()
    monkeypatch.setattr(Y, "DIR", d)
    con = sqlite3.connect(tmp_path / "s.sqlite")
    monkeypatch.setattr(Y, "_db", lambda: sqlite3.connect(tmp_path / "s.sqlite"))
    con.execute("CREATE TABLE yt_scout (id TEXT PRIMARY KEY, status TEXT, created_at TEXT)")
    old, new = "datetime('now', '-20 days')", "datetime('now', '-2 days')"
    for vid, st, at in (("old_skip123", "skipped", old), ("old_add1234", "ingested", old), ("old_filt123", "filtered", old),
                        ("old_wait123", "scored", old), ("new_skip123", "skipped", new), ("old", "skipped", old)):
        con.execute(f"INSERT INTO yt_scout VALUES (?, ?, {at})", (vid, st))
    con.commit()
    names = []
    for vid in ("old_skip123", "old_add1234", "old_filt123", "old_wait123", "new_skip123", "old_wait123_x"):
        names += [f"{vid}_preview.wav", f"{vid}_m1.wav", f"{vid}.m4a"]
    for n in names:
        (d / n).write_bytes(b"x")
    assert Y.prune()[0] == 9
    left = sorted(p.name for p in d.iterdir())
    assert all(n.startswith(("old_wait123", "new_skip123")) for n in left) and len(left) == 9


def test_no_memory_wait_in_tests(monkeypatch):
    from digitalcrate import memguard
    assert os.environ.get("DIGITALCRATE_NO_MEMWAIT") and memguard.free_pct() == 100


def test_reclassify_is_retired():
    from digitalcrate import process
    from digitalcrate.__main__ import FOREGROUND
    assert not hasattr(process, "reclassify") and "reclassify" not in FOREGROUND
