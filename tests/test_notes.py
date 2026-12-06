"""The notes and tuning of a sample (notes.py), and Mashup's harmony fit for one-shots and pads built on them."""
import numpy as np
import pytest

from test_reco import STATE, mashup  # noqa: F401  (the throwaway stem mixer)

SR = 22050


def _tone(hz, secs=1.5):
    t = np.arange(int(SR * secs)) / SR
    return (0.4 * np.sin(2 * np.pi * hz * t) + 0.2 * np.sin(2 * np.pi * 2 * hz * t)).astype(np.float32)


def test_tuning_and_notes_of_a_tone():
    """A tone on the grid reads as in tune; one a third of a semitone sharp or flat reads as that, and its note is
    still named right (the 12-note chroma would smear it over two)."""
    from digitalcrate import notes as N
    for cents in (0, 33, -33):
        f = N.fine(_tone(440 * 2 ** (cents / 1200)))
        got, clarity = N.tuning(f)
        assert abs(N.apart(got, cents)) < 10 and clarity > N.STEADY, (cents, got, clarity)
        p = N.profile(f)
        assert int(np.argmax(p)) == 9 and p[9] > 0.6 and abs(p.sum() - 1) < 1e-6      # A, whatever the tuning
    assert N.tuning(np.zeros(36)) == (0.0, 0.0) and not N.profile(np.zeros(36)).any()     # silence: no opinion
    assert N.apart(45, -45) == -10 and N.apart(-45, 45) == 10 and N.apart(10, 0) == 10    # the short way round


def test_what_a_note_is_worth_against_a_bar(mashup, monkeypatch):
    """Chord tones of the other tracks' bars count for a sample, notes outside the key against it; a one-shot track's
    own notes join the harmony for the others, but not for itself."""
    stems, con = mashup
    from digitalcrate import notes as N
    lib = stems.library()
    m = lib[1]
    monkeypatch.setitem(m, "chords", ["C"] * (len(m["bars"]) - 1))
    state = dict(STATE, key="C")
    W, cents = stems.cycle_target(state, 2, con=con)
    assert W.shape == (2, 12) and cents is None                       # (no song tuning measured here)
    assert all(W[0, i] == stems.CHORD for i in (0, 4, 7))             # C E G
    assert W[0, 2] == stems.SCALE and W[0, 5] == stems.AVOID          # D is in the key; F rubs against E
    assert W[0, 1] == stems.OUT and W[0, 6] == stems.OUT              # C#, F#: outside C major
    assert stems.cycle_target(dict(bpm=100, slots={}), 2, con=con) == (None, None)   # nothing pitched: no target
    # a one-shot on D# in another track makes D# a tone of the bar it hits, for the others only
    path = con.execute("SELECT path FROM samples WHERE chroma IS NOT NULL AND parent_id IS NULL LIMIT 1").fetchone()[0]
    f = np.zeros(36, np.float32)
    f[9] = 1.0                                                         # D#, in tune
    N._tables(con)
    con.execute("INSERT INTO sample_notes VALUES (?, ?, 0, 0.3)", (path, f.tobytes()))
    con.commit()
    state["slots"] = dict(state["slots"], os1=dict(stem="oneshot", sample=path, semis=0, steps=[16], n=2))
    W2, _ = stems.cycle_target(state, 2, con=con)
    assert W2[1, 3] == stems.CLASH and W2[0, 3] == stems.OUT           # the bar it hits (step 16 = bar 2), where
    assert W2[1, 4] == stems.CLASH and W2[1, 0] == stems.CHORD         # it and E rub (a semitone apart); C doesn't
    assert stems.cycle_target(state, 2, skip="os1", con=con)[0][1, 3] == stems.OUT


def test_the_fit_prefers_chord_tones_and_tunes_the_sample(mashup, monkeypatch):
    """Of three measured one-shots (on a chord tone, outside the key, a chord tone but 30 cents sharp), the fit ranks
    the chord tones first, the out-of-key one last, and the sharp one comes with -30 cents. The old fit is still there."""
    stems, con = mashup
    from digitalcrate import notes as N
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    monkeypatch.setattr(live, "policy", lambda s: "new")
    state = dict(STATE, key="C")
    rows = stems._oneshots(con)["rows"]
    N._tables(con)

    def put(i, pos, cents):
        f = np.full(36, 0.01, np.float32)
        f[pos] = 1.0
        con.execute("UPDATE samples SET key_from='none' WHERE path=?", (rows[i]["path"],))   # played as it is
        con.execute("INSERT OR REPLACE INTO sample_notes VALUES (?, ?, ?, 0.3)", (rows[i]["path"], f.tobytes(), cents))
    put(0, 3 * 7, 0.0)        # G
    put(1, 3 * 6, 0.0)        # F#
    put(2, 3 * 4 + 1, 30.0)   # E, a third of a semitone sharp
    con.commit()
    stems._OS["n"] = -1
    N._N["n"] = -1
    got = {name: stems.oneshot(state, 1, path=rows[i]["path"]) for name, i in (("g", 0), ("fs", 1), ("e", 2))}
    assert got["g"]["why"]["fit"] > 0.9 and got["e"]["why"]["fit"] > 0.9 and got["fs"]["why"]["fit"] == 0
    assert got["g"]["ct"] == 0 and got["e"]["ct"] == -30
    assert all(0 <= v <= 1 for p in got.values() for v in p["fit"])
    monkeypatch.setattr(live, "policy", lambda s: "old")
    old = stems.oneshot(state, 1, path=rows[2]["path"])
    assert old["ct"] == 0 and 0 <= old["why"]["fit"] <= 1


def test_a_noisy_sample_with_a_little_on_the_chord_scores_below_a_clear_one(mashup, monkeypatch):
    """With the floor taken off, a sample that is mostly noise with a little more on G has all its share on G, as a
    clear G has: its fit is taken toward SAMPLE_CLEAR_LOW by how little of it stands out as notes."""
    stems, con = mashup
    from digitalcrate import notes as N
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    monkeypatch.setattr(live, "policy", lambda s: "new")
    rows = [r for r in stems._oneshots(con)["rows"] if r["category"] != "Percussion"][:2]
    N._tables(con)
    for r, floor, top in ((rows[0], 0.01, 1.0), (rows[1], 0.3, 0.5)):      # clear G; noise with a little more on G
        f = np.full(36, floor, np.float32)
        f[3 * 7] = top
        con.execute("UPDATE samples SET key_from='none' WHERE path=?", (r["path"],))
        con.execute("INSERT OR REPLACE INTO sample_notes VALUES (?, ?, 0, 0.3)", (r["path"], f.tobytes()))
    con.commit()
    stems._OS["n"] = -1
    N._N["n"] = -1
    got = N.notes(con)
    clear, noisy = (got[r["path"]] for r in rows)
    assert int(np.argmax(noisy[0])) == 7 and noisy[0][7] > 0.99                 # the profile alone: all on G either way
    assert clear[3] > stems.SAMPLE_CLEAR_T and noisy[3] < 0.1
    state = dict(STATE, key="C")
    c, n = (stems.oneshot(state, 1, path=r["path"])["why"]["fit"] for r in rows)
    assert c > 0.9 and n < 0.4 and abs(n - stems.SAMPLE_CLEAR_LOW) < 0.1
    assert N.clear(np.zeros(36)) == 0.0 and N.clear_chroma([0, 0, 1] + [0] * 9) == 1.0


def _measured(con, path, pos, cents):
    from digitalcrate import notes as N
    f = np.full(36, 0.01, np.float32)
    f[pos] = 1.0
    N._tables(con)
    con.execute("INSERT OR REPLACE INTO sample_notes VALUES (?, ?, ?, 0.3)", (path, f.tobytes(), cents))
    con.commit()
    N._N["n"] = -1


def test_another_one_shot_counts_on_the_key_it_plays_in_now(mashup, monkeypatch):
    """A one-shot dealt under another key keeps its old semis; playback shifts it from its filed key to the key now,
    so its notes count where they sound (an E filed in D plays as D in C, not as F by a stale +1)."""
    stems, con = mashup
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _measured(con, path, 3 * 4, 0.0)                                  # E, in tune
    slot = dict(stem="oneshot", sample=path, key="D", cat="Vocals", semis=1, off=0, steps=[16], n=2)
    state = dict(STATE, key="C", slots=dict(STATE["slots"], os1=slot))
    W, _ = stems.cycle_target(state, 2, con=con)
    assert W[1, 2] == stems.CHORD and W[1, 5] == stems.AVOID          # D sounds; F (the stale shift) doesn't
    con.execute("UPDATE samples SET key='D', scale='major', key_from='file' WHERE path=?", (path,))
    con.commit()
    old = {k: v for k, v in slot.items() if k not in ("key", "cat")}  # (a slot that doesn't say: looked up)
    W2, _ = stems.cycle_target(dict(state, slots=dict(STATE["slots"], os1=dict(old, off=2))), 2, con=con)
    assert W2[1, 4] == stems.CHORD and W2[1, 2] == stems.SCALE        # D-to-C, then 2 up: E


def test_a_retune_past_half_a_semitone_scores_the_note_it_lands_on(mashup, monkeypatch):
    """Named on its own grid (+40 cents), a sample brought to the others' -18 is raised 42 cents: its B sounds as C,
    its E as F. The fit scores what it will sound at."""
    stems, con = mashup
    from digitalcrate import notes as N
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    monkeypatch.setattr(live, "policy", lambda s: "new")
    rows = stems._oneshots(con)["rows"]
    N._tables(con)
    con.execute("INSERT INTO track_tuning VALUES (1, -18, 0.3)")
    con.commit()
    N._T["n"] = -1
    for i, pos in ((0, 3 * 11 + 1), (1, 3 * 4 + 1)):                  # B, E, each +33 on the fine grid
        con.execute("UPDATE samples SET key_from='none' WHERE path=?", (rows[i]["path"],))
        _measured(con, rows[i]["path"], pos, 40.0)
    stems._OS["n"] = -1
    state = dict(STATE, key="C")
    b, e = (stems.oneshot(state, 1, path=rows[i]["path"]) for i in (0, 1))
    assert b["ct"] == 42 and e["ct"] == 42
    assert b["why"]["fit"] > 0.9 and e["why"]["fit"] < 0.1           # C (a chord tone); F (rubs against E)


def test_another_slot_retuned_past_half_a_semitone_counts_on_its_sounding_note(mashup, monkeypatch):
    """A one-shot at +40 cents played 42 cents up: its C# sounds as D."""
    stems, con = mashup
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _measured(con, path, 3 * 1 + 1, 40.0)                             # C#, a third sharp on the fine grid
    slot = dict(stem="oneshot", sample=path, key=None, cat="Vocals", semis=0, off=0, ct=42, steps=[16], n=2)
    W, _ = stems.cycle_target(dict(STATE, key="C", slots=dict(STATE["slots"], os1=slot)), 2, con=con)
    assert W[1, 2] == stems.CHORD and W[1, 1] == stems.OUT
    W0, _ = stems.cycle_target(dict(STATE, key="C", slots=dict(STATE["slots"], os1=dict(slot, ct=0))), 2, con=con)
    assert W0[1, 1] == stems.CLASH                                    # not retuned: it plays its C# (against C)


def test_a_sample_filed_in_a_flat_key_is_shifted_to_the_key(mashup):
    """The library files Eb, Ab and Bb flat: such a sample is shifted (and fitted) as playback shifts it."""
    stems, con = mashup
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    con.execute("UPDATE samples SET key='Bb', scale='major', key_from='file' WHERE path=?", (path,))
    con.commit()
    stems._OS["n"] = -1
    assert stems.oneshot(dict(STATE, key="C"), 1, path=path)["semis"] == 2


def test_a_tops_event_does_not_stop_the_dice_from_learning(mashup):
    """Tops tracks log events too; they have no stem of their own in the dice's model, and must not stop its fit
    (five of them left the dice without its taste term)."""
    import json, time
    stems, con = mashup
    from digitalcrate.reco.models import mashup as MM
    stems._db().close()
    x = json.dumps([0.9, -0.1, 0.0, 0.8, 0.0, 0.9])
    for stem, y in (("other", 1), ("bass", 0), ("tops", 1), ("vocals", 1), ("other", 0)):
        con.execute("INSERT INTO stem_events VALUES (?,?,?,?,?,?,?,?,?)", (time.time(), "save" if y else "skip", stem, 1, 0, 4, x, y, 1.0))
    con.commit()
    ch = MM.fit(con, tdir=None, corrections=False)
    assert ch.linear("tops", 1)[1] == 0 and np.isfinite(ch.linear("other", 1)[0]).all()


def test_stem_parts_fit_by_their_chords_and_come_tuned(mashup, monkeypatch):
    """New stem fit: a part whose chords are the other track's scores above one whose chords are outside the key;
    a song steadily 30 cents sharp of the others is dealt with -30 cents. The old fit is still there."""
    stems, con = mashup
    from digitalcrate import notes as N
    from digitalcrate.reco import live
    lib = stems.library()
    nb = lambda t: len(lib[t]["bars"]) - 1
    monkeypatch.setitem(lib[1], "chords", ["C"] * nb(1))
    monkeypatch.setitem(lib[3], "chords", ["C"] * nb(3))
    monkeypatch.setitem(lib[4], "chords", ["F#"] * nb(4))
    for t in (1, 3, 4):
        stems._CHROMA.pop((t, "tones"), None)
    mode = {"stemfit": "new"}
    monkeypatch.setattr(live, "policy", lambda s: mode.get(s, "w0" if s == "mashup" else "new"))
    state = dict(STATE, key="C")
    tgt = stems.stem_target(state, 4, "zz", lib, con)
    assert tgt[0] == "new" and tgt[1].shape == (4, 12)
    same, out = stems.chord_fit(lib[3], 0, 4, 0, 1, tgt[1]), stems.chord_fit(lib[4], 0, 4, 0, 1, tgt[1])
    assert same == pytest.approx(1.0) and out < 0.4 and 0 <= out
    N._tables(con)
    con.execute("INSERT INTO track_tuning VALUES (1, 0, 0.3)")
    con.execute("INSERT INTO track_tuning VALUES (3, 30, 0.3)")
    con.execute("INSERT INTO track_tuning VALUES (4, 5, 0.3)")
    con.commit()
    N._T["n"] = -1
    cents = stems.stem_target(state, 4, "zz", lib, con)[2]
    assert abs(cents) < 1
    assert stems.tune_ct(con, 3, cents) == -30 and stems.tune_ct(con, 4, cents) == 0 and stems.tune_ct(con, 9, cents) == 0
    part = stems.pick("bass", state, slot="zz", track=3)
    assert part["ct"] == -30 and 0 <= part["why"]["fit"] <= 1
    mode["stemfit"] = "old"
    assert stems.stem_target(state, 4, "zz", lib, con) == ("old",)
    assert stems.pick("bass", state, slot="zz", track=3)["ct"] == 0


def _chords(monkeypatch, stems, lib, track, chords):
    """A song's chords bar by bar (the list repeated over its bars)."""
    nb = len(lib[track]["bars"]) - 1
    monkeypatch.setitem(lib[track], "chords", [chords[b % len(chords)] for b in range(nb)])
    stems._CHROMA.pop((track, "tones"), None)


def _plays(monkeypatch, lib, track, notes):
    """A song's bars all playing these notes (its per-bar chroma; a little of every other note underneath)."""
    c = np.full(12, 0.1)
    c[list(notes)] = 1.0
    monkeypatch.setitem(lib[track], "chroma", [c.tolist()] * (len(lib[track]["bars"]) - 1))


def _tuned(con, **cents):
    from digitalcrate import notes as N
    N._tables(con)
    for t, c in cents.items():
        con.execute("INSERT OR REPLACE INTO track_tuning VALUES (?, ?, 0.3)", (int(t[1:]), c))
    con.commit()
    N._T["n"] = -1


def test_a_stem_part_is_scored_on_the_notes_its_bars_play_too(mashup, monkeypatch):
    """Two parts whose bars are all named C, against a C track: by their names alone both fit fully (a tie). Scored
    on the notes they play as well, the one playing C E G stays near the top and the one playing F# A# C# (out of the
    key) falls well below it, in features() too, where the dice and the best-fits list read it. A noisy bar with a
    little more on C E G scores below a clear one: its notes count less."""
    stems, con = mashup
    from digitalcrate.reco import live
    lib = stems.library()
    for t in (1, 3, 4):
        _chords(monkeypatch, stems, lib, t, ["C"])
    _plays(monkeypatch, lib, 3, (0, 4, 7))
    _plays(monkeypatch, lib, 4, (6, 10, 1))
    mode = {"stemfit": "new"}
    monkeypatch.setattr(live, "policy", lambda s: mode.get(s, "w0" if s == "mashup" else "new"))
    monkeypatch.setattr(stems, "key_semis", lambda *a, **k: 0)          # (both heard where they are named)
    state = dict(STATE, key="C")
    tgt = stems.stem_target(state, 4, "zz", lib, con)
    assert tgt[3].shape == (4, 12)
    assert stems.chord_fit(lib[3], 0, 4, 0, 1, tgt[1]) == stems.chord_fit(lib[4], 0, 4, 0, 1, tgt[1]) == pytest.approx(1)
    assert stems.notes_fit(lib[3], 0, 4, 0, 1, tgt[3]) > 0.9 and stems.notes_fit(lib[4], 0, 4, 0, 1, tgt[3]) == 0
    good, bad = stems.part_fit(lib[3], 0, 4, 0, 1, tgt), stems.part_fit(lib[4], 0, 4, 0, 1, tgt)
    assert good > 0.9 and bad == pytest.approx(0.5)
    fit = lambda t: stems.features("other", lib[t], 0, 4, state, lib, {}, (0, "major"), 1, "zz", con=con)[0][3]
    assert fit(3) == pytest.approx(good) and fit(4) == pytest.approx(bad)
    silent = dict(lib[4], track=99, chroma=[[0.0] * 12] * (len(lib[4]["bars"]) - 1))   # nothing sounding: chords alone
    assert stems.notes_fit(silent, 0, 4, 0, 1, tgt[3]) is None
    assert stems.part_fit(silent, 0, 4, 0, 1, tgt) == pytest.approx(1)
    noisy = np.full(12, 0.5)                                            # mostly noise, a little more on C E G
    noisy[[0, 4, 7]] = 0.6
    hazy = dict(lib[3], track=98, chroma=[noisy.tolist()] * (len(lib[3]["bars"]) - 1))
    assert stems._clarity(hazy)[0] < 0.1 < 0.6 < stems._clarity(lib[3])[0]
    assert stems.notes_fit(hazy, 0, 4, 0, 1, tgt[3]) < 0.5 < 0.9 < stems.notes_fit(lib[3], 0, 4, 0, 1, tgt[3])
    assert stems.part_fit(hazy, 0, 4, 0, 1, tgt) < good
    mode["stemfit"] = "chords"                                          # the chord names alone: the tie, as before
    tgt = stems.stem_target(state, 4, "zz", lib, con)
    assert tgt[3] is None and fit(3) == fit(4) == pytest.approx(1)


def test_harmony_is_read_over_the_cycle_the_tracks_make_together(mashup, monkeypatch):
    """A 4-bar part under a 2-bar one-shot: each of its bars sounds over two different bars of the part, and a note
    counts fully only if it is a chord tone both times. Another one-shot's own cycle and `every` place its hits."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C", "C", "F", "F"])
    state = dict(STATE, key="C")
    W, _ = stems.cycle_target(state, 2, con=con)
    assert W.shape == (2, 12)
    assert W[0, 0] == stems.CHORD                                     # C is in C and in F
    assert W[0, 4] == pytest.approx((stems.CHORD + stems.SCALE) / 2)  # E: a chord tone of C, only in the key in F
    tgt = stems.stem_target(state, 2, "zz", lib, con)                 # (the stem fit is folded the same way)
    _chords(monkeypatch, stems, lib, 3, ["C"])
    assert tgt[1].shape == (2, 12) and stems.chord_fit(lib[3], 0, 2, 0, 1, tgt[1]) < 0.95
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _measured(con, path, 3 * 3, 0.0)                                  # D#, in tune
    shot = dict(stem="oneshot", sample=path, key=None, cat="Vocals", semis=0, off=0)
    _chords(monkeypatch, stems, lib, 1, ["C"])
    four = dict(state, slots=dict(STATE["slots"], os1=dict(shot, n=4, steps=[48])))   # bar 4 of its 4
    W4, _ = stems.cycle_target(four, 2, con=con)
    assert W4[1, 3] == pytest.approx((stems.OUT + stems.CLASH) / 2) and W4[0, 3] == stems.OUT   # (D# rubs against E)
    every = dict(state, slots=dict(STATE["slots"], os1=dict(shot, n=1, steps=[0], every=2)))   # every second bar
    assert stems.cycle_target(every, 1, con=con)[0][0, 3] == pytest.approx((stems.OUT + stems.CLASH) / 2)
    # the scored track's own `every`: it is heard only on the turns it plays (bar 1 of 2 here: always on D#)
    mine = dict(every, slots=dict(every["slots"], os2=dict(shot, sample="x", n=1, steps=[0], every=2)))
    assert stems.cycle_target(mine, 1, skip="os2", con=con)[0][0, 3] == stems.CLASH


def test_a_song_tuned_across_the_half_semitone_line_is_dealt_the_long_way_and_scored_where_it_sounds(mashup, monkeypatch):
    """The others at +45, a new song at -45: raised 90 cents its named notes land on theirs (lowered 10, the short
    way, its C would play as their B). A part already in at -10 is counted a semitone down."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"])
    _chords(monkeypatch, stems, lib, 3, ["C"])
    _plays(monkeypatch, lib, 3, (0, 4, 7))                            # (and plays them)
    _tuned(con, t1=45.0, t3=-45.0)
    state = dict(STATE, key="C")
    cents = stems.stem_target(state, 4, "bass", lib, con)[2]
    assert cents == pytest.approx(45.0)
    assert stems.tune_ct(con, 3, cents) == 90
    bass = dict(stem="bass", track=3, bar0=0, n=4, k=1, off=0)
    short = dict(state, slots=dict(STATE["slots"], bass=dict(bass, ct=-10)))
    W, _ = stems.cycle_target(short, 4, con=con)
    assert W[0, 11] == stems.CLASH and W[0, 6] == stems.CLASH          # B major sounds (B D# F#) with C major: rubs
    W2, _ = stems.cycle_target(dict(short, slots=dict(short["slots"], bass=dict(bass, ct=90))), 4, con=con)
    assert W2[0, 11] == stems.SCALE and W2[0, 6] == stems.OUT          # raised the long way: C major, as the others
    taste = {}
    fit = lambda ct: stems.features("bass", lib[3], 0, 4, short, lib, taste, (0, "major"), 1, "bass", ct=ct, con=con)[0][3]
    assert fit(90.0) == pytest.approx(1.0) and fit(-10.0) < 0.6       # its own fit, at the cents it plays at


def test_only_what_you_hear_counts_as_harmony(mashup, monkeypatch):
    """A muted track, or one soloed away, is not harmony for the others, nor part of their shared tuning. With every
    pitched track silent, there is nothing to fit."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"])
    _chords(monkeypatch, stems, lib, 3, ["F#"])
    _tuned(con, t1=0.0, t3=30.0)
    bass = dict(stem="bass", track=3, bar0=0, n=4, k=1, off=0)
    both = dict(STATE, key="C", slots=dict(STATE["slots"], bass=bass))
    W, cents = stems.cycle_target(both, 4, con=con)
    assert W[0, 6] == stems.CLASH and cents == pytest.approx(15.0, abs=0.5)    # (F# major's F# against C's G)
    W, cents = stems.cycle_target(dict(both, slots=dict(both["slots"], bass=dict(bass, mute=True))), 4, con=con)
    assert W[0, 6] == stems.OUT and W[0, 0] == stems.CHORD and cents == pytest.approx(0.0, abs=0.5)
    solo = dict(both, slots=dict(both["slots"], other=dict(STATE["slots"]["other"], solo=True)))
    assert stems.cycle_target(solo, 4, con=con)[0][0, 6] == stems.OUT                     # soloed away
    assert stems.cycle_target(solo, 4, skip="zz", con=con)[0][0, 6] == stems.OUT
    quiet = dict(both, slots=dict(both["slots"], other=dict(STATE["slots"]["other"], mute=True), bass=dict(bass, mute=True)))
    assert stems.cycle_target(quiet, 4, con=con) == (None, None)
    assert stems.stem_target(quiet, 4, "zz", lib, con)[1] is None
    # the track being dealt for is scored whatever its own mute
    assert stems.cycle_target(dict(both, slots=dict(both["slots"], bass=dict(bass, mute=True))), 4, skip="bass",
                              con=con)[0][0, 6] == stems.OUT


def test_a_splice_is_scored_on_its_pieces(mashup, monkeypatch):
    """A spliced part plays its pieces, not the run from its first bar: their chords (a rest adds none, a piece
    backwards the same ones in reverse order) and their key."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"] * 8 + ["F#"] * 4 + ["D"] * 4 + ["C"] * 8)
    other = dict(stem="other", track=1, bar0=8, n=4, k=1, off=0)
    at = lambda cut: stems.cycle_target(dict(STATE, key="C", slots=dict(STATE["slots"], other=dict(other, cut=cut))),
                                        4, con=con)[0]
    W = at([[8, 2], [0, 2]])
    assert [W[j, 6] for j in range(4)] == [stems.CHORD, stems.CHORD, stems.OUT, stems.OUT]   # F# F# C C
    assert W[2, 0] == stems.CHORD
    W = at([[8, 2], [None, 2]])
    assert W[2, 6] == stems.OUT and W[2, 0] != stems.CHORD                                   # a rest: nothing
    W = at([[15, 2, 1], [0, 2]])                                                             # bars 17, 16 backwards
    assert W[0, 0] == stems.CHORD and W[0, 2] != stems.CHORD and W[1, 2] == stems.CHORD     # C, then D
    monkeypatch.setitem(lib[1], "keys", [(0, 0, "major"), (8, 6, "major"), (16, 0, "major")])
    assert stems._part_key(lib[1], dict(other, cut=[[0, 4]])) == (0, "major")               # its pieces' key
    assert stems._part_key(lib[1], other) == (6, "major")


def test_a_stem_part_turned_into_a_one_shot_is_still_harmony(mashup, monkeypatch):
    """A part played as a one-shot sounds its bars where its hits fall, at the shift it was turned at."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"])
    _chords(monkeypatch, stems, lib, 3, ["C"])
    shot = dict(stem="oneshot", sample="stem:3:other:0:2:1:2:0:0", n=4, steps=[0], every=1, off=0, ct=0)
    state = dict(STATE, key="C", slots=dict(STATE["slots"], os1=shot))
    W, _ = stems.cycle_target(state, 4, con=con)
    assert W[0, 6] == stems.CLASH and W[1, 6] == stems.CLASH and W[2, 6] == stems.OUT     # D major for its 2 bars
    W, _ = stems.cycle_target(dict(state, slots=dict(state["slots"], os1=dict(shot, steps=[32]))), 4, con=con)
    assert W[0, 6] == stems.OUT and W[2, 6] == stems.CLASH                                 # placed on bar 3
    assert stems.cycle_target(state, 4, skip="os1", con=con)[0][0, 6] == stems.OUT


def test_takes_and_logs_are_scored_at_the_pitch_that_plays(mashup, monkeypatch):
    """A part moved by your own semitones: its takes are ranked, and its features logged, where it sounds."""
    import json
    stems, con = mashup
    from digitalcrate.reco import live
    monkeypatch.setattr(live, "policy", lambda s: "w0" if s == "mashup" else "new")
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"])
    _chords(monkeypatch, stems, lib, 3, ["C"])
    _plays(monkeypatch, lib, 3, (0, 4, 7))
    bass = dict(stem="bass", track=3, bar0=0, n=4, k=1, off=0)
    at = lambda off: dict(STATE, key="C", slots=dict(STATE["slots"], bass=dict(bass, off=off)))
    fits = lambda off: [a["why"]["fit"] for a in stems.alts(at(off), "bass") if "why" in a]
    assert min(fits(0)) > 0.9 and max(fits(6)) < 0.6
    stems._db().close()
    for off in (0, 6):
        stems.log("kept", at(off), "bass")
    x = [json.loads(r[0]) for r in con.execute("SELECT x FROM stem_events WHERE stem='bass' ORDER BY rowid")]
    assert x[0][3] > 0.9 and x[1][3] < 0.6 and x[1][2] == -6


def test_a_tracks_own_fit_and_shift_follow_the_key(mashup):
    """sample_fits: a one-shot dealt in C (no shift) is shown, and fitted, where it plays after the key moves to D."""
    stems, con = mashup
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _measured(con, path, 0, 0.0)                                       # C
    slot = dict(stem="oneshot", sample=path, semis=0, off=1, n=2, steps=[0], every=1)
    got = stems.sample_fits(dict(STATE, key="D", slots=dict(STATE["slots"], os1=slot)))
    assert got["os1"]["semis"] == 2 and len(got["os1"]["fit"]) == 2 and stems.sample_fits(dict(STATE, slots={})) == {}


def _fine(*pcs, floor=0.01):
    f = np.full(36, floor, np.float32)
    for pc in pcs:
        f[3 * pc] = 1.0
    return f


def _put_fine(con, path, f):
    from digitalcrate import notes as N
    N._tables(con)
    con.execute("UPDATE samples SET key_from='none' WHERE path=?", (path,))   # played as it is: no shift to the key
    con.execute("INSERT OR REPLACE INTO sample_notes VALUES (?, ?, 0, 0.3)", (path, f.tobytes()))
    con.commit()
    N._N["n"] = -1


def test_a_pitch_area_counts_where_it_moves_the_notes(mashup, monkeypatch):
    """A one-shot on D# with bar 2 moved up 2: the others hear F in bar 2 and D# in bar 1 only. Held, an area inside a
    bar counts for that bar alongside the rest of it."""
    stems, con = mashup
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _measured(con, path, 3 * 3, 0.0)                                   # D#, in tune
    shot = dict(stem="oneshot", sample=path, key=None, cat="Vocals", semis=0, off=0, steps=[0, 16], n=2, pr=[[16, 32, 2]])
    state = dict(STATE, key="C", slots=dict(STATE["slots"], os1=shot))
    W, _ = stems.cycle_target(state, 2, con=con)
    assert W[0, 3] == stems.CLASH and W[0, 5] < stems.CLASH                  # bar 1 as it was (D# against E)
    assert W[1, 5] == stems.CLASH and W[1, 3] == stems.OUT                   # bar 2: F, not D#
    held = dict(shot, steps=[0], hold=True, pr=[[8, 16, 2]])
    W, _ = stems.cycle_target(dict(state, slots=dict(STATE["slots"], os1=held)), 2, con=con)
    assert W[0, 3] == stems.CLASH and W[0, 5] == stems.CLASH and W[1, 3] == stems.CLASH and W[1, 5] < stems.CLASH
    assert stems.clean_pr([[16, 40, 2]], 32) == [[16, 32, 2]]


def test_a_pitch_area_offers_every_shift_best_fit_first(mashup, monkeypatch):
    """A C major pad under an F chord in C: every shift from -12 to 12 is offered, each named by where the chord lands
    (any shift: Db, bII), best fit first. F (IV, +5) is the best move, a semitone up the worst near ones; the same
    pitch an octave away falls behind. In F minor a major chord is named on the key's flats (Ab, III); one note by
    its number in the key."""
    stems, con = mashup
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["F"] * (len(lib[1]["bars"]) - 1))
    monkeypatch.setattr(live, "policy", lambda s: "new")
    pads = [r[0] for r in con.execute("SELECT path FROM samples WHERE category='Pads & Atmospheres' LIMIT 3")]
    _put_fine(con, pads[0], _fine(0, 4, 7))                            # C E G
    _put_fine(con, pads[1], _fine(2, 5, 9))                            # D F A
    _put_fine(con, pads[2], _fine(7))                                  # a single G
    pad = lambda i: dict(stem="pad", sample=pads[i], key=None, cat="Pads & Atmospheres", semis=0, off=0, steps=[0], n=4,
                         hold=True)
    at = lambda i, key="C": dict(STATE, key=key, slots=dict(STATE["slots"], pad1=pad(i)))
    got = stems.pitch_options(at(0), "pad1", 0, 64)
    assert got["chord"] == "C" and got["deg"] == "I" and got["kind"] == "chord" and got["key"] == "C" and got["now"] == 0
    opts = got["options"]
    assert sorted(o["semis"] for o in opts) == list(range(-12, 13)) and all(o["chord"] and o["deg"] for o in opts)
    by = {o["semis"]: o for o in opts}
    assert by[12]["fit"] == by[0]["fit"] == by[-12]["fit"]                # an octave fits as well (shown as the fit)
    assert opts.index(by[0]) < opts.index(by[-12]) < opts.index(by[12])   # but ranked behind: far shifts, down first
    alt = [o["semis"] for o in opts if o["semis"]]
    assert alt[0] == 5 and (by[5]["chord"], by[5]["deg"]) == ("F", "IV") and (by[1]["chord"], by[1]["deg"]) == ("Db", "bII")
    assert by[1]["fit"] < by[2]["fit"] and by[1]["fit"] < by[-5]["fit"] < by[5]["fit"]
    assert opts.index(by[5]) <= 1                                       # first, or second after the pad as it is
    got = stems.pitch_options(at(1), "pad1", 16, 32)
    assert got["bars"] == [2] and got["chord"] == "Dm" and len(got["options"]) == 25
    assert got["options"][0]["semis"] == 0                              # D F A on F: F6, as it is
    got = stems.pitch_options(at(0, "Fm"), "pad1", 0, 64)
    assert ("Ab", "III", -4) in {(o["chord"], o["deg"], o["semis"]) for o in got["options"]} and got["key"] == "Fm"
    note = stems.pitch_options(at(2), "pad1", 0, 64)                    # one note: named by its number in the key
    assert note["kind"] == "note" and note["chord"] == "G" and note["deg"] == "5"
    assert len(note["options"]) == 25 and {o["deg"] for o in note["options"]} >= {"1", "3", "5", "b2"}
    moved = dict(pad(0), pr=[[0, 64, 5]])                               # an area already moved: its chord is shown there
    got = stems.pitch_options(dict(STATE, key="C", slots=dict(STATE["slots"], pad1=moved)), "pad1", 0, 16)
    assert got["now"] == 5 and got["chord"] == "F"


def test_a_pitch_area_on_a_stem_part(mashup, monkeypatch):
    """An Other part on A minor in C, under a bass on D minor: its bar 2 moved up 2 makes the others hear B D F# there.
    An area of it is offered the key's minor chords, D minor (ii, +5) first, in the order the stem fit scores them; an
    area across a chord change names both. info names the chord each area plays."""
    stems, con = mashup
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setattr(live, "policy", lambda s: "new")
    _chords(monkeypatch, stems, lib, 1, ["Am"])
    _chords(monkeypatch, stems, lib, 2, ["Dm"])
    _plays(monkeypatch, lib, 1, (9, 0, 4))
    _plays(monkeypatch, lib, 2, (2, 5, 9))
    other = dict(stem="other", track=1, bar0=0, n=4, k=1, off=0)
    bass = dict(stem="bass", track=2, bar0=0, n=4, k=1, off=0)
    state = lambda **kw: dict(bpm=100, key="C", slots=dict(other=dict(other, **kw), bass=bass))
    W, _ = stems.cycle_target(state(pr=[[16, 32, 2]]), 4, skip="bass", con=con)
    assert all(W[0, i] == stems.CHORD for i in (9, 0, 4)) and all(W[1, i] == stems.CHORD for i in (11, 2, 6))
    assert W[1, 9] != stems.CHORD and all(W[2, i] == stems.CHORD for i in (9, 0, 4))
    got = stems.pitch_options(state(), "other", 0, 32)
    assert got["chord"] == "Am" and got["deg"] == "vi" and got["key"] == "C" and got["bars"] == [1, 2]
    order = [(o["semis"], o["chord"], o["deg"]) for o in got["options"]]
    assert order[0] == (5, "Dm", "ii") and {(0, "Am", "vi"), (-5, "Em", "iii"), (1, "Bbm", "bvii")} <= set(order)
    assert len(order) == 25
    fits = [o["fit"] for o in got["options"]]
    assert fits[0] == max(fits) and fits[0] > fits[-1]
    i = stems.info(state(pr=[[0, 16, 5]]))["slots"]
    assert i["other"]["pr"] == [dict(a=0, b=16, semis=5, chord="Dm", deg="ii")] and "pr" not in i["bass"]
    _chords(monkeypatch, stems, lib, 1, ["Am", "F"])
    got = stems.pitch_options(state(), "other", 8, 24)
    assert got["chords"] == ["Am", "F"] and got["chord"] == "Am"


def test_a_tracks_fit_follows_its_pitch_areas(mashup, monkeypatch):
    """sample_fits: a G one-shot on a C chord fits bar 1; bar 2, moved a semitone up (G#), fits badly. The areas come
    back with their chords' names."""
    stems, con = mashup
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setitem(lib[1], "chords", ["C"] * (len(lib[1]["bars"]) - 1))
    monkeypatch.setattr(live, "policy", lambda s: "new")
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    _put_fine(con, path, _fine(7))
    slot = dict(stem="oneshot", sample=path, key=None, cat="Vocals", semis=0, off=0, n=2, steps=[0, 16], every=1)
    state = lambda **kw: dict(STATE, key="C", slots=dict(STATE["slots"], os1=dict(slot, **kw)))
    plain = stems.sample_fits(state())["os1"]
    got = stems.sample_fits(state(pr=[[16, 32, 1]]))["os1"]
    assert plain["fit"][0] > 0.9 and plain["fit"][1] > 0.9 and "pr" not in plain
    assert got["fit"][0] == plain["fit"][0] and got["fit"][1] < 0.3
    assert got["pr"] == [dict(a=16, b=32, semis=1, chord="Ab", deg="b6")]


def test_chord_tones_of_two_tracks_a_semitone_apart_rub(mashup, monkeypatch):
    """An F chord over a bass on A minor: E (the bass's fifth) and F (the other's root) are both chord tones, a semitone
    apart. A 1-bar one-shot hits every bar over them; a sample on E and F used to score as well as one on the A and C
    both chords share (all four tied at 1). Now the pair counts half, and the shared notes win."""
    stems, con = mashup
    from digitalcrate.reco import live
    lib = stems.library()
    monkeypatch.setattr(live, "policy", lambda s: "new")
    _chords(monkeypatch, stems, lib, 1, ["F"])
    _chords(monkeypatch, stems, lib, 3, ["Am"])
    state = dict(STATE, key="C", slots=dict(STATE["slots"], bass=dict(stem="bass", track=3, bar0=0, n=4, k=1, off=0)))
    W, _ = stems.cycle_target(state, 1, con=con)
    assert W.shape == (1, 12)
    assert W[0, 9] == W[0, 0] == stems.CHORD                          # A, C: in both chords
    assert W[0, 4] == W[0, 5] == stems.CLASH                          # E, F: each a chord tone, rubbing
    rows = [r for r in stems._oneshots(con)["rows"] if r["category"] != "Percussion"][:2]
    _put_fine(con, rows[0]["path"], _fine(9, 0))                      # A and C
    _put_fine(con, rows[1]["path"], _fine(4, 5))                      # E and F
    stems._OS["n"] = -1
    shared, rub = (stems.oneshot(state, 1, path=r["path"])["why"]["fit"] for r in rows)
    assert shared > 0.9 and rub < 0.6


def _notes_audio(*hz_secs):
    """Tones one after the other ((hz or 0 for silence, seconds), ...) as one mono signal at SR."""
    return np.concatenate([_tone(hz, s) if hz else np.zeros(int(SR * s), np.float32) for hz, s in hz_secs])


def test_a_samples_notes_over_time(tmp_path, monkeypatch):
    """notes.line: frame by frame, the note that sounds (A, then nothing, then C), its weight 0 where it is silent;
    measured once, then kept in memory and in a file."""
    from digitalcrate import config as C, notes as N
    import soundfile as sf
    y = _notes_audio((440.0, 1.0), (0, 0.5), (261.63, 1.0))
    P, w = N.line_of(N.frames(y))
    hop = N.HOP / SR
    assert P.shape[1] == 12 and len(P) == len(w)
    a, rest, c = slice(int(0.2 / hop), int(0.8 / hop)), slice(int(1.15 / hop), int(1.35 / hop)), slice(int(1.7 / hop), int(2.3 / hop))
    assert (P[a].argmax(1) == 9).all() and (P[c].argmax(1) == 0).all() and not w[rest].any() and w[a].min() > 0.2
    monkeypatch.setattr(C, "LIB_ROOT", tmp_path)
    (tmp_path / "Vocals").mkdir()
    sf.write(tmp_path / "Vocals" / "line.wav", y, SR)
    N._LINES.clear()
    got = N.line("Vocals/line.wav", cache=tmp_path / "cache")
    assert got[2] == pytest.approx(hop) and (got[0][a].argmax(1) == 9).all() and len(list((tmp_path / "cache").glob("line-*.npz"))) == 1
    assert N.line("Vocals/line.wav", cache=tmp_path / "cache") is got
    N._LINES.clear()
    again = N.line("Vocals/line.wav", cache=tmp_path / "cache")                # (from its file)
    assert np.allclose(again[1], got[1], atol=1e-3) and N.line("Vocals/none.wav", cache=tmp_path / "cache") is None


def test_a_melody_is_scored_note_by_note(mashup, tmp_path, monkeypatch):
    """A one-shot singing F for a bar, then E, over a song on F then C: each note on its own chord, so as it is fits
    best. The same two notes the other way round (E on F, F on C) rub, though summed over the sample they are the
    same notes: the fit goes by what sounds when."""
    import soundfile as sf
    stems, con = mashup
    from digitalcrate import config as C, notes as N
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["F", "C"])
    monkeypatch.setattr(C, "LIB_ROOT", tmp_path)
    N._LINES.clear()
    paths = [r[0] for r in con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 2")]
    for path, notes in zip(paths, (((349.23, 2.4), (329.63, 2.4)), ((329.63, 2.4), (349.23, 2.4)))):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        sf.write(tmp_path / path, _notes_audio(*notes), SR)                   # a bar each at 100 bpm
    shot = lambda i: dict(stem="oneshot", sample=paths[i], key=None, cat="Vocals", semis=0, off=0, steps=[0], n=2, every=1)
    at = lambda i: dict(STATE, key="C", slots=dict(STATE["slots"], os1=shot(i)))
    good = stems.pitch_options(at(0), "os1", 0, 32)
    assert good["options"][0]["semis"] == 0 and good["options"][0]["fit"] > 0.7
    fits = stems.shift_fits(at(0), "os1", [0, 1, 5])
    bad = stems.shift_fits(at(1), "os1", [0])
    assert fits[0] > 0.5 and bad[0] < fits[0] - 0.35 and fits[1] < 0 and fits[5] < fits[0] - 0.3
    assert stems.shift_fits(at(0), "os1", [0], 0, 16)[0] > 0.5                # bar 1 alone: F on F
    assert stems.shift_fits(dict(at(0), slots={"os1": shot(0)}), "os1", [0]) is None   # nothing else pitched: no fit


def test_a_hit_is_heard_where_its_frames_play(mashup, monkeypatch):
    """_shot_line: frames from the step of each hit on, tape speed (an octave up plays twice as fast), a warp to its
    beats, a hold to the next hit (round the piece again), the delay's echoes later and quieter."""
    stems, con = mashup
    from digitalcrate import notes as N
    path = con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 1").fetchone()[0]
    hop = 0.15 / 4                                                     # 4 frames a 16th at 100 bpm
    P = np.zeros((40, 12)); P[:, 0] = 1
    monkeypatch.setattr(N, "line", lambda *a, **k: (P, np.ones(40), hop))
    base = dict(stem="oneshot", sample=path, key=None, cat="Vocals", off=0, n=1, steps=[4], every=1)
    pos = lambda **kw: stems._shot_line(con, dict(base, **kw), None, 100)[2]
    assert pos()[0] == 4 and pos()[-1] == pytest.approx(4 + 39 / 4)    # 10 steps from step 4
    assert pos(off=12)[-1] == pytest.approx(4 + 39 / 8)                 # twice as fast
    assert pos(warp=1)[-1] == pytest.approx(4 + 39 / 10)                # 1 beat: 4 steps
    held = pos(steps=[0, 8], hold=True)
    assert len(held) == 32 + 32 and held.max() < 16                     # each held to the next hit (8 steps)
    _, w, e = stems._shot_line(con, dict(base, dly=0.5, dt="1/8", fb=0.5), None, 100)
    assert len(e) == 40 * 5 and e[40] == pytest.approx(6) and w[40] == pytest.approx(0.5) and w[80] == pytest.approx(0.25)


def test_the_dice_deals_a_sample_at_the_shift_that_fits(mashup, monkeypatch):
    """deal_off: a sample on D F# A over a C chord in C (its filed key wrong, say) comes 2 down, on C E G; one already
    on C E G stays where its key puts it; nothing pitched to fit: as it is."""
    stems, con = mashup
    lib = stems.library()
    _chords(monkeypatch, stems, lib, 1, ["C"])
    paths = [r[0] for r in con.execute("SELECT path FROM samples WHERE category='Vocals' LIMIT 2")]
    _put_fine(con, paths[0], _fine(2, 6, 9))
    _put_fine(con, paths[1], _fine(0, 4, 7))
    part = lambda i: dict(stem="oneshot", sample=paths[i], key=None, cat="Vocals", semis=0, off=0, steps=[0], n=1,
                          every=1, why=dict(fit=0.5))
    state = dict(STATE, key="C")
    off, fits = stems.deal_off(state, "os1", part(0))
    assert off == -2 and max(fits, key=fits.get) == -2 and set(fits) == set(range(-7, 8))
    assert stems.deal_off(state, "os1", part(1))[0] == 0
    got = stems._dealt_off(state, "os1", part(0))
    assert got["off"] == -2 and got["why"]["off"] == -2
    assert stems.deal_off(dict(state, slots={}), "os1", part(0)) == (0, None)
