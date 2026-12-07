"""Drum one-shot check: does a hit sound like the subtype it's filed under?

The separation-based labels (percussion._label) go wrong in both directions: a "Kick" can be a conga, a bass note or a
kick with a cymbal ringing over it. This reads each hit's sound directly, band by band, and judges it.

Features (features()): how the energy splits across five bands (sub, body, mid, upper, air), how fast each band dies
away, how much of each is left 120-500 ms on, how noisy 1-5 kHz is, and how tonal the low end is and whether its pitch
falls (a kick's does).

Evidence (evidence()), measured against the hand labels in drum_labels, one feature at a time:
  kick      the share of energy under 150 Hz (AUC 0.91)
  cymbal    air (above 5 kHz) still ringing 120-500 ms after the peak: crash, ride, open hat (AUC 0.93)
  low_tone  a low note that holds without a falling pitch: bass in the drum stem, not a drum
Snares, hats and toms have no feature nearly as good (AUC 0.72-0.80), so when the sound rules out what a hit is
filed as, the classifier learned from those labels (drumclass.py) names what it is instead, if it clearly favors
one piece that fits the sound.

verdict() compares that with the filed subtype and gives one of:
  clean       the sound agrees with the subtype
  combo       another piece is clearly there too: move to the combo subtype (e.g. Kick -> Kick + Cymbal)
  wrong       the filed piece isn't there and something else is: move to the subtype it sounds like
  borderline  some doubt either way: left where it is, flagged for review on the drum-label page

It's deliberately conservative: a move needs strong evidence and no disagreement from the learned model.
calibrate() reports agreement with the hand labels; docs/plans/drum-check.md has the numbers.
"""
import json
import time

import numpy as np

from . import config as C

BANDS = dict(sub=(20, 150), body=(150, 400), mid=(400, 1500), upper=(1500, 5000), air=(5000, 16000))
HOP = 128
NFFT = 2048
FEATS = ["dur", "t_peak", "sub", "body", "mid", "upper", "air", "lowshare", "t20", "t20_sub", "t20_body",
         "t20_upper", "t20_air", "air_tail", "upper_tail", "sub_tail", "noise", "low_tonal", "low_glide",
         "attack_hf", "centroid"]


def _bands(freqs):
    return {k: (freqs >= lo) & (freqs < hi) for k, (lo, hi) in BANDS.items()}


def _t20(env, fps, drop=20.0):
    """Seconds from the envelope's peak until it falls `drop` dB below it (the clip's end if it never does)."""
    p = int(np.argmax(env))
    below = np.flatnonzero(env[p:] < env[p] - drop)
    return (below[0] if len(below) else len(env) - p) / fps


def features(y, sr):
    """A hit's features (dict), from a mono or (channels, n) array."""
    y = np.asarray(y, dtype=np.float32)
    if y.ndim > 1:
        y = y.mean(0) if y.shape[0] < y.shape[-1] else y.mean(1)
    n = len(y)
    if n < NFFT:
        y = np.pad(y, (0, NFFT - n))
    win = np.hanning(NFFT).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, (NFFT // 2, NFFT // 2)), NFFT)[::HOP]
    S = np.abs(np.fft.rfft(frames * win, axis=1)) ** 2  # (frames, bins) power
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    fps = sr / HOP
    bm = _bands(freqs)
    E = {k: S[:, m].sum(1) + 1e-12 for k, m in bm.items()}
    tot = S[:, freqs >= 20].sum(1) + 1e-12
    db = lambda e: 10 * np.log10(e)
    tdb = db(tot)
    pk = int(np.argmax(tdb))
    whole = {k: float(e.sum()) for k, e in E.items()}
    allE = sum(whole.values())
    f = dict(dur=n / sr, t_peak=pk / fps)
    for k in BANDS:
        f[k] = 10 * np.log10(whole[k] / allE + 1e-12)  # band share of the whole hit, dB
    f["lowshare"] = whole["sub"] / allE
    f["t20"] = _t20(tdb, fps)
    for k in ("sub", "body", "upper", "air"):
        f[f"t20_{k}"] = _t20(db(E[k]), fps)
    # tails: a band's energy 120-500 ms after the peak against the whole hit's peak frame (dB)
    a, b = pk + int(0.12 * fps), pk + int(0.5 * fps)
    tail = lambda k: float(db(E[k][a:b].mean()) - tdb[pk]) if a < len(tdb) - 1 else -80.0  # (a short hit: silence)
    f["air_tail"], f["upper_tail"], f["sub_tail"] = tail("air"), tail("upper"), tail("sub")
    # noise: spectral flatness of 1-5 kHz in the 60 ms after the peak (a snare's wires, a clap; a tom/kick is tonal)
    w = S[pk:pk + int(0.06 * fps) + 1][:, (freqs >= 1000) & (freqs < 5000)].mean(0) + 1e-12
    f["noise"] = float(np.exp(np.log(w).mean()) / w.mean())
    # a held low note: in 80-300 ms after the peak, how peaky the 40-400 Hz spectrum is, and how far its peak moves
    lo = (freqs >= 40) & (freqs < 400)
    s1, s2 = S[pk + int(0.03 * fps):pk + int(0.08 * fps) + 1][:, lo], S[pk + int(0.08 * fps):pk + int(0.3 * fps) + 1][:, lo]
    if len(s2) >= 3 and len(s1):
        m2 = s2.mean(0) + 1e-12
        f["low_tonal"] = float(m2.max() / m2.mean())
        f1_, f2_ = freqs[lo][np.argmax(s1.mean(0))], freqs[lo][np.argmax(m2)]
        f["low_glide"] = float(12 * np.log2(f1_ / f2_))  # semitones the low peak falls (a kick's pitch drop)
    else:
        f["low_tonal"], f["low_glide"] = 1.0, 0.0
    # how bright the attack is: air+upper against sub+body in the first 20 ms
    at = slice(max(0, pk - 2), pk + int(0.02 * fps) + 1)
    f["attack_hf"] = float(db(E["air"][at].sum() + E["upper"][at].sum()) - db(E["sub"][at].sum() + E["body"][at].sum()))
    sp = S[at].mean(0)
    f["centroid"] = float((sp * freqs).sum() / (sp.sum() + 1e-12))
    return {k: float(v) for k, v in f.items()}


def load(path):
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return y.mean(1), sr


# ------------------------------------------------------------------ evidence and verdicts

# what each one-shot subtype claims is in the hit, as groups: K kick, S snare/rim/clap, H closed hat/shaker,
# C ringing cymbal (crash, ride, open hat), T tom/hand drum/orchestral, W wood/metal
CLAIMS = {"Kick": "K", "Snare": "S", "Rim & Clap": "S", "Hat Closed": "H", "Hat Open": "C", "Ride": "C",
          "Crash": "C", "Tom": "T", "Hand Drum": "T", "Shaker & Tamb": "H", "Wood & Metal": "W", "Orchestral": "T",
          "Kick + Hat": "KH", "Kick + Snare": "KS", "Snare + Hat": "SH", "Kick + Cymbal": "KC",
          "Snare + Cymbal": "SC", "Perc + Hat": "TH", "Other Combos": None}
GROUP_PIECES = dict(K={"kick"}, S={"snare", "rim_clap"}, H={"hat_closed", "shaker"},
                    C={"hat_open", "ride", "crash"}, T={"tom", "hand_drum", "orchestral"}, W={"wood_metal"})
PIECE_GROUP = {p: g for g, ps in GROUP_PIECES.items() for p in ps}
PIECE_SUBTYPE = {"kick": "Kick", "snare": "Snare", "rim_clap": "Rim & Clap", "hat_closed": "Hat Closed",
                 "hat_open": "Hat Open", "ride": "Ride", "crash": "Crash", "tom": "Tom", "hand_drum": "Hand Drum",
                 "shaker": "Shaker & Tamb", "wood_metal": "Wood & Metal", "orchestral": "Orchestral"}
COMBO = {frozenset("KH"): "Kick + Hat", frozenset("KS"): "Kick + Snare", frozenset("SH"): "Snare + Hat",
         frozenset("KC"): "Kick + Cymbal", frozenset("SC"): "Snare + Cymbal", frozenset("TH"): "Perc + Hat"}

# thresholds, set against the hand labels (calibrate())
KICK_YES, KICK_NO = 0.6, 0.2       # share of the energy under 150 Hz
KICK_ALONE = 0.75                  # ... for a hit filed as something else (or as a combo) to be called a kick alone
CYM_YES, CYM_NO = -20.0, -30.0     # air (above 5 kHz) 120-500 ms after the peak, dB under the peak frame
CYM_DOUBT = -27.0                  # a tail this loud under a kick: you might hear a cymbal (review)
RINGS_ANYWAY = {"Shaker & Tamb"}   # a tambourine's jingles ring on: not a cymbal
CLAP_LEAD = 0.15                   # how far the learned model must favor one piece group over another to decide


def _ramp(x, a, b):
    return float(np.clip((x - a) / (b - a), 0, 1))


def evidence(f):
    """Acoustic evidence per axis, 0..1: kick (low end), cymbal (ringing air), and a held low note (bass, not a
    drum: the low end still almost as loud 120-500 ms on, without a kick's falling pitch)."""
    held = f["t20_sub"] >= 0.6 and f["sub_tail"] >= -6 and abs(f["low_glide"]) < 1.5  # (a kick is under -9 dB by then)
    return dict(kick=0.0 if held else _ramp(f["lowshare"], KICK_NO, KICK_YES),
                cymbal=_ramp(f["air_tail"], CYM_NO, CYM_YES), low_tone=float(held))


def _groups_of(clap):
    """The learned model's piece probabilities, as the best probability per group."""
    out = {}
    for p, v in (clap or {}).items():
        g = PIECE_GROUP.get(p)
        if g:
            out[g] = max(out.get(g, 0.0), float(v))
    return out


def _name(g, filed, clap):
    """The single-piece subtype for group g: the filed one when it's in g, else the learned model's pick."""
    if CLAIMS.get(filed) == g:
        return filed
    if g == "K":
        return "Kick"
    if g == "W":
        return "Wood & Metal"
    if g == "C" and filed == "Hat Closed":
        return "Hat Open"  # a closed hat that rings on
    if g == "H" and filed == "Hat Open":
        return "Hat Closed"
    if g == "S" and filed == "Rim & Clap":
        return filed
    cand = [p for p in GROUP_PIECES[g] if p in (clap or {})]
    if not cand:
        return {"S": "Snare", "H": "Hat Closed", "C": None, "T": None}[g]
    return PIECE_SUBTYPE[max(cand, key=clap.get)]


def _subtype(groups, filed, clap):
    g = frozenset(groups)
    if CLAIMS.get(filed) and frozenset(CLAIMS[filed]) == g:
        return filed
    if len(g) == 1:
        return _name(next(iter(g)), filed, clap)
    return COMBO.get(g) or ("Other Combos" if len(g) > 2 else None)


def _guess(f, ev, clap):
    """What a hit is when what it was filed as isn't there: from the sound where it's clear, else the learned
    model when it clearly favors one group that fits the sound. None when unsure."""
    if ev["cymbal"] >= 1:
        return "C"
    cg = _groups_of(clap)
    if not cg:
        return None
    fits = {"K": ev["kick"] >= 0.5, "S": f["lowshare"] < 0.4 and f["noise"] >= 0.45, "C": ev["cymbal"] >= 0.5,
            "H": ev["cymbal"] < 1 and f["centroid"] > 1500 and f["lowshare"] < 0.4, "T": f["lowshare"] >= 0.2,
            "W": f["noise"] < 0.45}
    ok = sorted((g for g in cg if fits[g]), key=cg.get, reverse=True)
    if not ok:
        return None
    rest = [cg[g] for g in cg if g != ok[0]]
    return ok[0] if cg[ok[0]] >= max(rest, default=0) + CLAP_LEAD else None


def verdict(f, filed, clap=None):
    """Judge one hit filed as `filed` from its features f (and the learned model's piece probabilities, a dict
    piece -> 0..1, if any). Returns dict(verdict=clean|combo|wrong|borderline, subtype=where it belongs (the filed
    subtype unless it's a move), reason=a short why, groups=what it sounds like)."""
    ev = evidence(f)
    k, c = ev["kick"], ev["cymbal"]
    claim = CLAIMS.get(filed, "?")
    cg = _groups_of(clap)

    def out(v, sub=filed, why=(), groups=""):
        return dict(verdict=v, subtype=sub, reason="; ".join(why), groups="".join(sorted(groups)),
                    kick=round(k, 2), cymbal=round(c, 2))

    if claim == "?":
        return out("clean")  # not a one-shot drum subtype
    kit = claim is None or not (set(claim) & {"T", "W"})  # toms, congas, timpani: low and boomy without being kicks
    claim = set(claim or "")
    if ev["low_tone"] and (not claim or "K" in claim):
        return out("borderline", why=["a held low note (a bass note?), not a drum hit"])
    # a clean kick: most of the energy low down and nothing ringing above it
    if kit and f["lowshare"] >= KICK_ALONE and f["air_tail"] <= CYM_NO and f["t20_sub"] < 0.45:
        if claim == {"K"}:
            return out("clean", groups="K")
        other = max((cg.get(g, 0) for g in claim - {"K"}), default=0)
        if cg and other > cg.get("K", 0) + CLAP_LEAD:
            return out("borderline", why=[f"sounds like a kick alone ({f['lowshare']:.0%} under 150 Hz), but the "
                                          f"model hears {'/'.join(sorted(claim - {'K'}))}"], groups="K")
        return out("wrong", "Kick", [f"a kick alone ({f['lowshare']:.0%} under 150 Hz, nothing ringing above it)"], "K")
    groups, why, doubt = set(claim), [], []
    if "K" in claim:
        if k <= 0:
            groups.discard("K"); why.append(f"no kick ({f['lowshare']:.0%} under 150 Hz)")
        elif k < 0.5:
            doubt.append(f"weak low end ({f['lowshare']:.0%} under 150 Hz)")
    if "C" in claim:
        if c <= 0:
            groups.discard("C"); why.append(f"no ringing cymbal ({f['air_tail']:.0f} dB at 120-500 ms)")
        elif c < 0.5:
            doubt.append("a weak cymbal tail")
    elif c >= 1 and (not claim or filed in RINGS_ANYWAY or claim == {"T", "H"}):
        if claim == {"T", "H"} or not claim:  # a hand drum and a shaker, or a combo: which rings is a guess
            doubt.append(f"a ringing tail ({f['air_tail']:.0f} dB)")
    elif c >= 1:
        rivals = [cg.get(g, 0) for g in claim - {"K"}]
        if not cg or "K" in groups or cg.get("C", 0) >= max(rivals, default=0):
            groups.add("C"); why.append(f"a cymbal ringing on ({f['air_tail']:.0f} dB at 120-500 ms)")
            if "H" in groups:
                groups.discard("H")  # a hat that rings on is an open hat
            if "T" in groups:  # a tom filed hit with a cymbal ring: the cymbal, when the model hears it over the tom
                if cg and cg.get("C", 0) >= cg.get("T", 0) + CLAP_LEAD:
                    groups.discard("T")
                else:
                    doubt.append("a tom or a cymbal")
        else:
            doubt.append(f"a bright tail ({f['air_tail']:.0f} dB) the model doesn't hear as a cymbal")
    elif f["air_tail"] >= CYM_DOUBT and "K" in claim:
        doubt.append(f"some cymbal tail ({f['air_tail']:.0f} dB)")
    if groups == claim:
        return out("borderline" if doubt else "clean", why=doubt, groups=groups)
    if not groups:
        g = _guess(f, ev, clap)
        if g is None:
            return out("borderline", why=why + ["unsure what it is instead"])
        groups = {g}
    sub = _subtype(groups, filed, clap)
    if sub is None or sub == filed or doubt:
        return out("borderline", why=why + doubt + ([f"maybe {sub}"] if sub and sub != filed else []), groups=groups)
    return out("combo" if claim < groups else "wrong", sub, why, groups)


# ------------------------------------------------------------------ your labels

def label_subtype(sets):
    """The subtype your drum labels (one or more label sets for a hit) say, or None when they don't settle it
    (marked not sure, not a drum, or repeats that disagree)."""
    subs = set()
    for ps in sets:
        ps = set(ps)
        if "unsure" in ps or "not_drum" in ps:
            return None
        groups = {PIECE_GROUP[p] for p in ps if p in PIECE_GROUP}
        if not groups:
            return None
        if len(groups) == 1 and len(ps) == 1:
            subs.add(PIECE_SUBTYPE[next(iter(ps))])
        elif len(groups) == 1:  # two pieces of one group (snare and rim, closed hat and shaker...)
            g = next(iter(groups))
            subs.add("Hat Open" if g == "C" and "hat_open" in ps else
                     dict(K="Kick", S="Snare", H="Hat Closed", C="Crash", T="Tom", W="Wood & Metal")[g])
        else:
            subs.add(COMBO.get(frozenset(groups)) or "Other Combos")
    return subs.pop() if len(subs) == 1 else None


def your_labels(con):
    lab = {}
    for r in con.execute("SELECT sample_id, pieces FROM drum_labels"):
        lab.setdefault(r[0].split("#")[0], []).append(json.loads(r[1]))
    return lab


# ------------------------------------------------------------------ the learned model, as a second opinion

def learned(con):
    """The drumclass model trained on every hand label, or None (too few labels, no sklearn)."""
    try:
        from .drumclass import Model, training_set
        ids, E, Y, W = training_set(con)
        if len(ids) < 20:
            return None
        return Model(E, Y, W)
    except Exception:
        return None


def clap_probs(model, emb):
    """Piece probabilities (dict) for one CLAP embedding (bytes or array), or None."""
    if model is None or emb is None:
        return None
    from .drumclass import PIECES
    e = np.frombuffer(emb, np.float16).astype(np.float32) if isinstance(emb, (bytes, bytearray)) else np.asarray(emb)
    return dict(zip(PIECES, model.probs(e[None].astype(np.float32))[0].tolist()))


# ------------------------------------------------------------------ the library

# drum_review (in db.py's schema): kind 'auto', moved by the check (undo puts it back as it was: prev_override is the
# override row before the move, if any); kind 'review', borderline, waiting for your ear (done once labeled)


def _ro(path=None):
    """The library database, read-only (a dry run writes nothing)."""
    import sqlite3
    p = path or C.DB_PATH
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=60)
    con.row_factory = sqlite3.Row
    return con


def _has(con, t):
    return con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone() is not None


def scan(con, limit=None, progress=True):
    """Judge every drum one-shot in the library. Hits you moved yourself (an override that isn't the check's) and
    hits already reviewed are left alone; a hit you labeled on the drum-label page goes where your label says."""
    rows = con.execute("""SELECT s.id, s.path, s.subtype, s.clap, t.artist, t.title FROM samples s
                          LEFT JOIN tracks t ON t.id=s.track_id WHERE s.category='Percussion' AND s.kind='oneshot'
                          AND s.parent_id IS NULL ORDER BY s.id""").fetchall()
    ours = {}
    if _has(con, "drum_review"):
        ours = {r["sample_id"]: r["kind"] if not r["done"] else "done" for r in con.execute("SELECT * FROM drum_review")}
    manual = {r[0] for r in con.execute("SELECT sample_id FROM overrides")} - {k for k, v in ours.items() if v == "auto"}
    labels = your_labels(con) if _has(con, "drum_labels") else {}
    model = learned(con)
    out = []
    for k, r in enumerate(rows[:limit] if limit else rows, 1):
        if progress and k % 250 == 0:
            print(f"drumcheck: {k}/{len(rows)}", flush=True)
        if r["id"] in manual or ours.get(r["id"]) in ("done", "auto"):
            continue
        base = dict(id=r["id"], path=r["path"], filed=r["subtype"], artist=r["artist"] or "", title=r["title"] or "")
        lab = label_subtype(labels[r["id"]]) if r["id"] in labels else None
        if lab:
            v = "clean" if lab == r["subtype"] else ("combo" if " + " in lab and r["subtype"] in lab.split(" + ")
                                                    else "wrong")
            out.append(dict(base, verdict=v, subtype=lab, reason="your drum label", groups=""))
            continue
        try:
            y, sr = load(C.LIB_ROOT / r["path"])
            f = features(y, sr)
        except Exception as e:
            out.append(dict(base, verdict="missing", subtype=r["subtype"], reason=str(e)[:80], groups=""))
            continue
        out.append(dict(base, **verdict(f, r["subtype"], clap_probs(model, r["clap"]))))
    return out


def report(results, examples=10):
    """Text: per filed subtype how many are clean, moved where, and borderline; then examples per kind of move."""
    from collections import Counter, defaultdict
    by = defaultdict(Counter)
    moves = defaultdict(list)
    for r in results:
        by[r["filed"]][r["verdict"]] += 1
        if r["verdict"] in ("combo", "wrong"):
            by[r["filed"]]["-> " + r["subtype"]] += 1
            moves[(r["filed"], r["subtype"])].append(r)
        elif r["verdict"] == "borderline":
            moves[(r["filed"], "borderline")].append(r)
    lines = ["Drum check (dry run): what would change", ""]
    tot = Counter(r["verdict"] for r in results)
    lines.append(f"{len(results)} one-shots: {tot['clean']} clean, {tot['combo']} combo, {tot['wrong']} wrong, "
                 f"{tot['borderline']} borderline" + (f", {tot['missing']} unreadable" if tot["missing"] else ""))
    lines.append("")
    for sub in sorted(by, key=lambda s: -sum(v for k, v in by[s].items() if not k.startswith("->"))):
        c = by[sub]
        n = c["clean"] + c["combo"] + c["wrong"] + c["borderline"] + c["missing"]
        to = ", ".join(f"{k[3:]} {v}" for k, v in c.most_common() if k.startswith("->"))
        lines.append(f"{sub:16s} {n:4d}: clean {c['clean']}, borderline {c['borderline']}, moved {c['combo'] + c['wrong']}"
                     + (f" ({to})" if to else ""))
    lines.append("")
    for (a, b), rs in sorted(moves.items(), key=lambda x: -len(x[1])):
        lines.append(f"{a} -> {b}: {len(rs)}")
        step = max(1, len(rs) // examples)
        for r in rs[::step][:examples]:
            lines.append(f"    {r['path']}  ({r['reason']})")
        lines.append("")
    return "\n".join(lines)


def _prev_override(con, sid):
    r = con.execute("SELECT category, subtype, old_category, old_subtype, created_at FROM overrides WHERE sample_id=?",
                    (sid,)).fetchone()
    return json.dumps(list(r)) if r else None


def apply(moves=(), review=()):
    """(The server, for the check's CLI.) Move each sample in `moves` (dicts id, subtype, reason) the way the
    browser's recategorise does (an override, the file into its new subtype's folder, favorites and sketches
    following), noting what it was so undo() can put it back; flag each in `review` (id, reason) for the
    drum-label page's review queue. Hits moved by hand since the dry run are skipped."""
    from .recat import _db, recategorise
    con = _db()
    manual = {r[0] for r in con.execute("SELECT sample_id FROM overrides")} - \
             {r[0] for r in con.execute("SELECT sample_id FROM drum_review WHERE kind='auto'")}
    done = dict(moved=0, flagged=0, skipped=0)
    for m in moves:
        row = con.execute("SELECT subtype, category FROM samples WHERE id=?", (m["id"],)).fetchone()
        if not row or row["category"] != "Percussion" or m["id"] in manual or \
                (m.get("filed") and row["subtype"] != m["filed"]) or row["subtype"] == m["subtype"]:
            done["skipped"] += 1
            continue
        prev = _prev_override(con, m["id"])
        recategorise(m["id"], "Percussion", m["subtype"])
        con.execute("INSERT OR REPLACE INTO drum_review VALUES (?,?,?,?,?,?,?,NULL)",
                    (m["id"], "auto", row["subtype"], m["subtype"], m.get("reason", ""), prev, time.time()))
        con.commit()
        done["moved"] += 1
    for m in review:
        row = con.execute("SELECT subtype FROM samples WHERE id=?", (m["id"],)).fetchone()
        if not row or m["id"] in manual:
            done["skipped"] += 1
            continue
        con.execute("""INSERT INTO drum_review VALUES (?,?,?,?,?,NULL,?,NULL) ON CONFLICT(sample_id) DO UPDATE
                       SET reason=excluded.reason WHERE kind='review'""",
                    (m["id"], "review", row["subtype"], m.get("maybe"), m.get("reason", ""), time.time()))
        done["flagged"] += 1
    con.commit()
    return done


def undo(ids=None):
    """Put back what the check moved (all of it, or just `ids`): each to the subtype it had, its override as it was.
    A hit you've moved again since is left where you put it."""
    from .recat import _db, recategorise
    con = _db()
    q = "SELECT * FROM drum_review WHERE kind='auto'" + (f" AND sample_id IN ({','.join('?' * len(ids))})" if ids else "")
    res = dict(undone=0, kept=0)
    for r in con.execute(q, list(ids or ())).fetchall():
        s = con.execute("SELECT subtype FROM samples WHERE id=?", (r["sample_id"],)).fetchone()
        if not s or s["subtype"] != r["to_subtype"]:
            res["kept"] += 1
            continue
        back = recategorise(r["sample_id"], "Percussion", r["from_subtype"])["path"]
        con.execute("DELETE FROM overrides WHERE sample_id=?", (r["sample_id"],))
        if r["prev_override"]:
            con.execute("INSERT INTO overrides(sample_id, category, subtype, old_category, old_subtype, created_at) "
                        "VALUES (?,?,?,?,?,?)", [r["sample_id"], *json.loads(r["prev_override"])])
        if _has(con, "moved"):
            con.execute("DELETE FROM moved WHERE old=? AND new=?", (back, back))  # (there and back leaves a self-loop)
        con.execute("DELETE FROM drum_review WHERE sample_id=?", (r["sample_id"],))
        con.commit()
        res["undone"] += 1
    return res


def review_manifest():
    """The drum-label page's review queue: borderline hits not yet labeled."""
    from .recat import _db
    con = _db()
    rows = con.execute("""SELECT r.sample_id, r.reason, r.to_subtype, s.path, s.subtype FROM drum_review r
                          JOIN samples s ON s.id=r.sample_id WHERE r.kind='review' AND r.done IS NULL
                          ORDER BY s.subtype, r.ts""").fetchall()
    from .listening import PIECES
    items = [dict(id=r["sample_id"], path=r["path"], subtype=r["subtype"], reason=r["reason"], maybe=r["to_subtype"])
             for r in rows]
    return dict(created=time.time(), review=True, pieces=PIECES, items=items)


def review_vote(sample_id, pieces):
    """You labeled a flagged hit: the label goes to drum_labels (training the model too), the hit moves to the
    subtype your label says (a manual recategorise: an override like any other), and leaves the queue."""
    from .listening import drum_vote
    from .recat import _db, recategorise
    drum_vote(sample_id, pieces)
    con = _db()
    row = con.execute("SELECT subtype FROM samples WHERE id=?", (sample_id,)).fetchone()
    sub = label_subtype([pieces]) if pieces else None
    moved = None
    if row and sub and sub != row["subtype"]:
        moved = recategorise(sample_id, "Percussion", sub)
    con.execute("UPDATE drum_review SET done=? WHERE sample_id=? AND kind='review'", (time.time(), sample_id))
    con.commit()
    return dict(ok=True, subtype=sub or (row["subtype"] if row else None), moved=bool(moved))


def status():
    from .recat import _db
    con = _db()
    c = dict(con.execute("""SELECT kind || CASE WHEN done IS NULL THEN '' ELSE '_done' END, COUNT(*)
                            FROM drum_review GROUP BY 1""").fetchall())
    return dict(auto=c.get("auto", 0), review=c.get("review", 0), reviewed=c.get("review_done", 0))


# ------------------------------------------------------------------ mining (percussion.process_track)

def judge_hit(clip, sr, sub, model=None, emb=None):
    """For a newly mined one-shot: (subtype to file it under, review reason or None, keep?). A held low note isn't a
    drum: dropped. Clear failures move; borderline ones keep their subtype and are flagged for review."""
    try:
        f = features(clip, sr)
    except Exception:
        return sub, None, True
    v = verdict(f, sub, clap_probs(model, emb))
    if v["verdict"] == "borderline" and "held low note" in v["reason"]:
        return sub, None, False
    if v["verdict"] in ("combo", "wrong"):
        return v["subtype"], None, True
    return sub, (v["reason"] if v["verdict"] == "borderline" else None), True


def flag(con, sid, sub, reason):
    """(Mining.) Note a new hit as borderline, for the review queue."""
    con.execute("INSERT OR REPLACE INTO drum_review VALUES (?,?,?,?,?,NULL,?,NULL)",
                (sid, "review", sub, None, reason, time.time()))


# ------------------------------------------------------------------ calibration

def calibrate(con, loo=True):
    """Agreement with your hand labels, before (the filed subtypes) and after (the check's), as piece groups: the
    share of hits whose whole group set matches, and per group the share right about its presence. The learned
    model is scored leave-one-out, so no hit is judged by a model that saw its label."""
    from .drumclass import Model, PIECES
    labels = your_labels(con)
    rows = {r["id"]: r for r in con.execute(
        f"SELECT id, path, subtype, clap FROM samples WHERE id IN ({','.join('?' * len(labels))})", list(labels))}
    ids = [s for s in labels if s in rows and not any("not_drum" in p for p in labels[s])]
    lab = {s: frozenset(PIECE_GROUP[p] for p in labels[s][0] if p in PIECE_GROUP) for s in ids}
    E = np.stack([np.frombuffer(rows[s]["clap"], np.float16).astype(np.float32) for s in ids])
    Y = np.array([[p in labels[s][0] for p in PIECES] for s in ids], float)
    cl = lambda sub: frozenset(CLAIMS.get(sub) or "?")
    res = dict(n=len(ids), before=0, after=0, acoustic_only=0, per_group={g: [0, 0] for g in "KSHCT"}, moves=0,
               moves_right=0)
    for i, s in enumerate(ids):
        tr = np.arange(len(ids)) != i if loo else np.ones(len(ids), bool)
        P = Model(E[tr], Y[tr], np.ones(tr.sum())).probs(E[i:i + 1])[0]
        y, sr = load(C.LIB_ROOT / rows[s]["path"])
        f = features(y, sr)
        filed = rows[s]["subtype"]
        v = verdict(f, filed, dict(zip(PIECES, P.tolist())))
        res["before"] += cl(filed) == lab[s]
        res["after"] += cl(v["subtype"]) == lab[s]
        res["acoustic_only"] += cl(verdict(f, filed)["subtype"]) == lab[s]
        for g in "KSHCT":
            res["per_group"][g][0] += (g in cl(filed)) == (g in lab[s])
            res["per_group"][g][1] += (g in cl(v["subtype"])) == (g in lab[s])
        if v["subtype"] != filed:
            res["moves"] += 1
            res["moves_right"] += cl(v["subtype"]) == lab[s]
    return res


# ------------------------------------------------------------------ command line

def main(apply_to=None, undo_at=None, out=None, limit=None, calib=False):
    """digitalcrate drumcheck: a dry run (read-only) unless --apply, which sends the moves and flags to the running
    app (its /api/drumcheck/apply) so the app does the moving, as it does for your own recategorising."""
    if undo_at:
        return _post(undo_at, "/api/drumcheck/undo", {})
    con = _ro()
    if calib:
        r = calibrate(con)
        n = r["n"]
        print(f"hand labels: {n}; whole piece set right: filed {r['before']} ({r['before'] / n:.0%}), after the check "
              f"{r['after']} ({r['after'] / n:.0%}; sound alone {r['acoustic_only'] / n:.0%})")
        print("per group, presence right (filed -> after): " + ", ".join(
            f"{g} {a / n:.0%}->{b / n:.0%}" for g, (a, b) in r["per_group"].items()))
        print(f"moves: {r['moves']}, of them exactly right {r['moves_right']}")
        return r
    print("TASK checking drum one-shots against their sound", flush=True)
    res = scan(con, limit=limit)
    con.close()
    txt = report(res)
    print(txt)
    if out:
        from pathlib import Path
        Path(out).write_text(json.dumps(res, indent=0))
        print(f"(every verdict: {out})")
    if apply_to:
        moves = [dict(id=r["id"], subtype=r["subtype"], filed=r["filed"], reason=r["reason"])
                 for r in res if r["verdict"] in ("combo", "wrong")]
        review = [dict(id=r["id"], reason=r["reason"], maybe=None) for r in res if r["verdict"] == "borderline"]
        got = {"moved": 0, "flagged": 0, "skipped": 0}
        for k in range(0, max(len(moves), len(review)), 100):
            g = _post(apply_to, "/api/drumcheck/apply", dict(moves=moves[k:k + 100], review=review[k:k + 100]))
            for x in got:
                got[x] += g.get(x, 0)
        print(f"TASK DONE moved {got['moved']} · flagged {got['flagged']} for review · skipped {got['skipped']}",
              flush=True)
        return got
    print("TASK DONE dry run", flush=True)
    return res


def _post(base, path, body):
    import urllib.request
    req = urllib.request.Request(base.rstrip("/") + path, json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        got = json.loads(r.read())
    print(got, flush=True)
    return got
