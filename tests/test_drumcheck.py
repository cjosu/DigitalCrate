"""The drum check (drumcheck.py): synthetic hits judged by their sound, a dry run that writes nothing, moves that
undo exactly, and the review queue."""
import json
import sqlite3

import numpy as np
import pytest
import soundfile as sf
from scipy.signal import butter, sosfilt

from digitalcrate import config as C
from digitalcrate import db as DB
from digitalcrate import drumcheck as D

SR = 44100


def _t(d):
    return np.arange(int(d * SR)) / SR


def _pre(x):  # a few ms before the hit, as mined hits have
    return np.r_[np.zeros(int(0.005 * SR)), x].astype(np.float32)


def kick(d=0.5):
    t = _t(d)
    f = 50 + 90 * np.exp(-t / 0.03)  # the pitch drop
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.12)
    click = np.random.default_rng(0).normal(size=len(t)) * np.exp(-t / 0.003) * 0.05
    return _pre(0.9 * body + click)


def cymbal(d=0.8):
    t = _t(d)
    n = np.random.default_rng(1).normal(size=len(t))
    return _pre(sosfilt(butter(4, 6000, "hp", fs=SR, output="sos"), n) * np.exp(-t / 0.5) * 0.5)


def snare(d=0.4):
    t = _t(d)
    n = np.random.default_rng(2).normal(size=len(t))
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.06)
    wires = sosfilt(butter(2, [1500, 7000], "bp", fs=SR, output="sos"), n) * np.exp(-t / 0.07)
    return _pre(0.6 * body + 0.8 * wires)


def bass(d=0.8):
    t = _t(d)
    env = np.minimum(1, t / 0.01) * np.exp(-t / 2.0)
    return _pre(sum(np.sin(2 * np.pi * 55 * k * t) / k for k in (1, 2, 3)) * env * 0.5)


# ---------------------------------------------------------------- verdicts

def test_synthetic_hits_are_labeled_by_their_sound():
    v = lambda y, filed: D.verdict(D.features(y, SR), filed)
    assert v(kick(), "Kick")["verdict"] == "clean"
    kc = v(kick(0.8) + cymbal(0.8), "Kick")
    assert (kc["verdict"], kc["subtype"]) == ("combo", "Kick + Cymbal")
    assert v(snare(), "Snare")["verdict"] == "clean"
    assert v(kick(), "Shaker & Tamb")["subtype"] == "Kick"  # a kick filed as something else
    ks = v(snare(), "Kick + Snare")  # no low end: the kick goes, the snare stays
    assert (ks["verdict"], ks["subtype"]) == ("wrong", "Snare")
    assert v(kick(0.8) + cymbal(0.8), "Kick + Cymbal")["verdict"] == "clean"
    assert v(kick(), "Kick + Cymbal")["subtype"] == "Kick"  # no cymbal ringing


def test_a_bass_note_is_not_a_kick():
    v = D.verdict(D.features(bass(), SR), "Kick")
    assert v["verdict"] == "borderline" and "low note" in v["reason"]
    assert D.judge_hit(bass(), SR, "Kick")[2] is False  # mining drops it
    assert D.judge_hit(kick(), SR, "Kick") == ("Kick", None, True)
    assert D.judge_hit(np.stack([kick(0.8) + cymbal(0.8)] * 2), SR, "Kick")[0] == "Kick + Cymbal"  # (stereo)


def test_doubt_goes_to_review_not_a_move():
    # a hit with no low end filed as a kick, and nothing to say what it is instead: flagged, not moved
    v = D.verdict(D.features(snare(), SR), "Kick")
    assert v["verdict"] == "borderline" and v["subtype"] == "Kick"
    # ... unless the learned model clearly hears one piece that fits the sound
    probs = {p: 0.1 for p in ("kick", "snare", "rim_clap", "hat_closed", "hat_open", "tom", "wood_metal", "shaker",
                              "ride", "crash", "hand_drum", "orchestral")}
    v = D.verdict(D.features(snare(), SR), "Kick", dict(probs, snare=0.8))
    assert (v["verdict"], v["subtype"]) == ("wrong", "Snare")
    # the model hearing a snare in a low, dry hit filed as a snare keeps it there for review
    v = D.verdict(D.features(kick(), SR), "Snare", dict(probs, snare=0.8))
    assert v["verdict"] == "borderline" and v["subtype"] == "Snare"


def test_tambourines_ring_without_being_cymbals():
    assert D.verdict(D.features(cymbal(), SR), "Shaker & Tamb")["verdict"] == "clean"
    assert D.verdict(D.features(cymbal(), SR), "Hat Closed")["subtype"] == "Hat Open"


def test_your_labels_as_subtypes():
    assert D.label_subtype([["kick"]]) == "Kick"
    assert D.label_subtype([["kick", "hat_open"]]) == "Kick + Cymbal"
    assert D.label_subtype([["snare", "hat_closed"]]) == "Snare + Hat"
    assert D.label_subtype([["kick", "snare", "crash"]]) == "Other Combos"
    assert D.label_subtype([["kick", "unsure"]]) is None
    assert D.label_subtype([["not_drum"]]) is None
    assert D.label_subtype([["kick"], ["snare"]]) is None  # repeats that disagree


# ---------------------------------------------------------------- the library

@pytest.fixture
def lib(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    (root / "_data").mkdir(parents=True)
    for m in (C, DB):
        monkeypatch.setattr(m, "DATA_DIR", root / "_data")
        monkeypatch.setattr(m, "DB_PATH", root / "_data" / "samples.sqlite")
    monkeypatch.setattr(C, "LIB_ROOT", root)
    from digitalcrate import serve
    monkeypatch.setattr(serve, "FAV_DIR", root / "Favorites")
    con = DB.connect()
    con.execute("INSERT INTO tracks (id, path, artist, title) VALUES (1, 'song.wav', 'A', 'B')")
    for sid, sub, y in (("aaa001", "Kick", kick()), ("aaa002", "Kick", kick(0.8) + cymbal(0.8)),
                        ("aaa003", "Shaker & Tamb", kick()), ("aaa004", "Snare", snare()),
                        ("aaa005", "Kick", snare()), ("aaa006", "Ride", kick())):
        pref = sub.replace(" + ", "").replace(" & ", "").replace(" ", "")
        rel = f"Percussion/{sub}/{pref}_free_A-B_0m01s_{sid}.wav"
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        sf.write(root / rel, np.stack([y, y], 1), SR)
        con.execute("INSERT INTO samples (id, track_id, category, subtype, kind, path) VALUES (?,1,'Percussion',?,"
                    "'oneshot',?)", (sid, sub, rel))
    con.commit()
    return root


def _rows(con):
    return {r["id"]: (r["subtype"], r["path"]) for r in con.execute("SELECT id, subtype, path FROM samples")}


def _files(root):
    return sorted(str(p.relative_to(root)) for p in (root / "Percussion").rglob("*.wav"))


def test_a_dry_run_reads_only(lib):
    db = lib / "_data" / "samples.sqlite"
    before = db.read_bytes()
    con = D._ro()
    res = {r["id"]: r for r in D.scan(con, progress=False)}
    with pytest.raises(sqlite3.OperationalError):
        con.execute("INSERT INTO drum_labels VALUES ('x', '[]', 0)")  # read-only
    con.close()
    assert db.read_bytes() == before
    assert res["aaa001"]["verdict"] == "clean"
    assert (res["aaa002"]["verdict"], res["aaa002"]["subtype"]) == ("combo", "Kick + Cymbal")
    assert res["aaa003"]["subtype"] == "Kick" and res["aaa006"]["subtype"] == "Kick"
    assert res["aaa004"]["verdict"] == "clean"
    assert res["aaa005"]["verdict"] == "borderline"
    assert "Kick -> Kick + Cymbal: 1" in D.report(list(res.values()))


def test_your_label_and_your_own_moves_win(lib):
    con = DB.connect()
    con.execute("INSERT INTO drum_labels VALUES ('aaa005', ?, 0)", (json.dumps(["snare"]),))
    con.execute("INSERT INTO overrides (sample_id, category, subtype, old_category, old_subtype) "
                "VALUES ('aaa003', 'Percussion', 'Shaker & Tamb', 'Percussion', 'Kick')")  # moved there by hand
    con.commit()
    res = {r["id"]: r for r in D.scan(D._ro(), progress=False)}
    assert (res["aaa005"]["subtype"], res["aaa005"]["reason"]) == ("Snare", "your drum label")
    assert "aaa003" not in res


def test_moves_undo_exactly(lib):
    con = DB.connect()
    # one hit already has an override of yours from before, and a favorite
    con.execute("INSERT INTO overrides (sample_id, category, subtype, old_category, old_subtype, created_at) "
                "VALUES ('aaa006', 'Percussion', 'Ride', 'Percussion', 'Crash', '2020-01-01 00:00:00')")
    fav = con.execute("SELECT path FROM samples WHERE id='aaa002'").fetchone()[0]
    con.execute("INSERT INTO favorites (path, sample_id) VALUES (?, 'aaa002')", (fav,))
    con.commit()
    before, files, ov = _rows(con), _files(lib), [tuple(r) for r in con.execute("SELECT * FROM overrides")]
    res = D.scan(D._ro(), progress=False)
    moves = [dict(id=r["id"], subtype=r["subtype"], filed=r["filed"], reason=r["reason"])
             for r in res if r["verdict"] in ("combo", "wrong")]
    assert {m["id"] for m in moves} == {"aaa002", "aaa003"}  # (aaa006 has your override: left alone)
    got = D.apply(moves + [dict(id="aaa006", subtype="Kick", filed="Ride")], [])
    assert got == dict(moved=2, flagged=0, skipped=1)
    con = DB.connect()
    after = _rows(con)
    assert after["aaa002"][0] == "Kick + Cymbal" and after["aaa002"][1].startswith("Percussion/Kick + Cymbal/KickCymbal_")
    assert (lib / after["aaa002"][1]).exists() and not (lib / before["aaa002"][1]).exists()
    assert con.execute("SELECT path FROM favorites").fetchone()[0] == after["aaa002"][1]
    assert dict(con.execute("SELECT sample_id, old_subtype FROM overrides WHERE sample_id IN ('aaa002','aaa003')")
                .fetchall()) == {"aaa002": "Kick", "aaa003": "Shaker & Tamb"}
    assert D.status()["auto"] == 2
    # a move the check made that you change again by hand stays yours
    from digitalcrate.recat import recategorise
    recategorise("aaa003", "Percussion", "Tom")
    assert D.undo() == dict(undone=1, kept=1)
    recategorise("aaa003", "Percussion", "Shaker & Tamb")
    con.execute("DELETE FROM overrides WHERE sample_id='aaa003'")
    con.commit()
    assert D.undo() == dict(undone=0, kept=1)  # (no longer what the check made: kept)
    con.execute("DELETE FROM drum_review")
    con.commit()
    assert _rows(con) == before and _files(lib) == files
    assert [tuple(r) for r in con.execute("SELECT * FROM overrides")] == ov
    assert con.execute("SELECT path FROM favorites").fetchone()[0] == fav
    assert not con.execute("SELECT 1 FROM moved WHERE old=new AND old=?", (fav,)).fetchone()  # (undo tidies its own)


def test_review_flags_and_your_label_files_it(lib):
    assert D.apply([], [dict(id="aaa005", reason="no kick")]) == dict(moved=0, flagged=1, skipped=0)
    m = D.review_manifest()
    assert [(i["id"], i["subtype"], i["reason"]) for i in m["items"]] == [("aaa005", "Kick", "no kick")]
    assert D.status()["review"] == 1
    r = D.review_vote("aaa005", ["snare", "crash"])
    assert r == dict(ok=True, subtype="Snare + Cymbal", moved=True)
    con = DB.connect()
    assert con.execute("SELECT subtype FROM samples WHERE id='aaa005'").fetchone()[0] == "Snare + Cymbal"
    assert json.loads(con.execute("SELECT pieces FROM drum_labels WHERE sample_id='aaa005'").fetchone()[0]) == \
        ["snare", "crash"]
    assert D.review_manifest()["items"] == [] and D.status()["reviewed"] == 1
    # "not sure" leaves it where it is, and out of the queue
    D.apply([], [dict(id="aaa001", reason="x")])
    assert D.review_vote("aaa001", ["kick", "unsure"])["moved"] is False
    assert con.execute("SELECT subtype FROM samples WHERE id='aaa001'").fetchone()[0] == "Kick"


def test_the_app_refuses_while_a_job_runs(lib, monkeypatch):
    import http.client
    import threading
    from functools import partial
    from http.server import ThreadingHTTPServer
    from digitalcrate import serve
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(serve.Handler, directory=str(lib)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def ask(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Host": f"localhost:{httpd.server_port}"})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out
    try:
        monkeypatch.setattr(serve, "activity", lambda: [dict(kind="process", running=True)])
        st, got = ask("POST", "/api/drumcheck/apply", dict(moves=[dict(id="aaa003", subtype="Kick")]))
        assert st == 409 and "process" in got["error"]
        monkeypatch.setattr(serve, "activity", lambda: [])
        assert ask("POST", "/api/drumcheck/apply", dict(moves=[dict(id="aaa003", subtype="Kick", filed="Shaker & Tamb")],
                                                         review=[dict(id="aaa005", reason="no kick")]))[1] == \
            dict(moved=1, flagged=1, skipped=0)
        st, m = ask("GET", "/api/drumlabel?queue=review")
        assert st == 200 and [i["id"] for i in m["items"]] == ["aaa005"] and m["review"]
        assert ask("POST", "/api/drumlabel/vote", dict(id="aaa005", pieces=["snare"], review=True))[1]["subtype"] == "Snare"
        assert ask("GET", "/api/drumcheck")[1] == dict(auto=1, review=0, reviewed=1)
        assert ask("POST", "/api/drumcheck/undo", {})[1] == dict(undone=1, kept=0)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_mining_files_and_flags_new_hits(lib):
    """percussion._write: a hit judged doubtful is flagged for the review queue (mining itself no longer judges hits)."""
    from digitalcrate import percussion as PC
    from digitalcrate.process import MOOD_PROMPTS
    con = DB.connect()
    con.execute("ALTER TABLE tracks ADD COLUMN drums_done INTEGER")  # (as percussion.run adds it)
    con.execute("INSERT INTO tracks (id, path, artist, title, policy) VALUES (2, 'x.wav', 'A', 'C', 'source')")
    row = con.execute("SELECT * FROM tracks WHERE id=2").fetchone()
    items = []
    for k, (y, filed) in enumerate(((kick(0.8) + cymbal(0.8), "Kick"), (snare(), "Kick"), (bass(), "Kick"))):
        clip = np.stack([y, y])
        sub, review, keep = D.judge_hit(clip, SR, filed)
        items.append(dict(kind="oneshot", clip=clip, sub=sub, review=review, keep=keep, start=1.0 + k, src="drums",
                          emb=np.zeros(512, np.float32), probs=np.zeros(len(PC.PK)), quality=0.8, h=dict(pieces=["kick"]),
                          moods=np.zeros(len(MOOD_PROMPTS))))
    assert [i["keep"] for i in items] == [True, True, False]
    tk = dict(bpm=None, tempo_ok=False, pc=0, scale="major", camelot="8B")
    PC._write(con, row, [i for i in items if i["keep"]], tk, [])
    got = {r["subtype"]: r["id"] for r in con.execute("SELECT id, subtype FROM samples WHERE track_id=2")}
    assert set(got) == {"Kick + Cymbal", "Kick"}
    assert [r[0] for r in con.execute("SELECT sample_id FROM drum_review WHERE kind='review'")] == [got["Kick"]]
