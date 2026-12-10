"""The play strip's run, for the Live export (docs/plans/blend.md, "as the strip plays"): what the strip's auto plays
when it runs once from the first snapshot to the last, worked out as the page does it (studio.js BL and PB), so the
export can lay it out in the Arrangement.

    strip_rows(A, B)               one row per slot of two snapshots: same, change, enter, exit or empty (BL.diffSnaps)
    strip_trans(trans, i, rows)    the settings of transition i for every layer that differs (BL.transFor)
    strip_plan(sections, trans, hold)    the run: where each snapshot starts, each transition, each part's span
    strip_gain / strip_cutoff      a part's blend gain and filter cutoff over its span, as automation breakpoints

The run: every snapshot is held `hold` bars (auto's hold, saved with the mix), then the master moves across the
transition's own bars to the next; auto stops on the last snapshot, so the run ends after the last one's hold.
Every loop runs on the strip's clock from bar 0 (startVoice), so a part's phase is its position in the run.
"""
import json
import math

from .core import rvb_clean

MAX_SNAPS = 16                                                         # BL.MAX_SNAPS
LETTERS = "".join(chr(65 + k) for k in range(MAX_SNAPS))               # BL.LETTERS: a snapshot's letter, A to P


def section_label(sec, k):
    """A section's letter (what the breath's clear points name): its label, else its place's letter."""
    return sec.get("label") or LETTERS[k % len(LETTERS)]


def section_name(sec, k):
    """A section's name in the Live set (scenes, locators): the snapshot's own name when it has one (BL.short), else
    its letter."""
    nm = sec.get("name")
    return nm.strip()[:24] if isinstance(nm, str) and nm.strip() else section_label(sec, k)
BARS = (2, 4, 8, 16)                                                   # BL.BARS: a transition's length
HOLDS = (4, 8, 16)                                                     # BL.HOLDS: auto's hold
WINS = {"all": (0.0, 1.0), "first": (0.0, 0.5), "second": (0.5, 1.0), "cut": (0.5, 0.5)}  # BL.WINS
STYLES = ("filter", "xfade")
EDGE = 0.05            # BL.EDGE: the share of a filter handoff, at each end, over which a part's gain opens or closes
CUT_S = 0.03           # a cut's ramp, in seconds (the page sets the gain with a 20 ms time constant)
STEP = 0.25            # beats between automation breakpoints along a curve


def _js(v):
    """JavaScript truthiness (an empty list or dict is true there)."""
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ""
    return True


def _or(v, d):
    return v if _js(v) else d


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x if x == x else 0.0


def hold_of(x):
    """BL.holdOf: auto's hold, 8 bars unless it is one of HOLDS."""
    try:
        return int(x) if int(x) in HOLDS and float(x) == int(x) else 8
    except (TypeError, ValueError):
        return 8


def _is_rack(p):
    return bool(p) and p.get("track") is None and isinstance(p.get("pads"), list)


def _is_skip(p):
    return bool(p) and p.get("track") is None and isinstance(p.get("loops"), list)


def _skip_plays(p):
    if not _is_skip(p):
        return False
    loops, seq = p["loops"], p.get("seq") or []
    if p.get("from") == "vocals":   # (a Vocal Chopper: its steps play chops, one of its loops' material being there)
        return any(loops) and any(isinstance(i, int) and not isinstance(i, bool) and i >= 0 for i in seq)
    return any(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(loops) and loops[i] for i in seq)


def _skip_sig(p):
    loops = [[x.get("track"), x.get("bar0"), x.get("n"), _or(x.get("k"), 1), _or(x.get("semis"), 0)] + ([x["order"]] if x.get("order") else [])
             for x in (y or {} for y in p["loops"])]
    mel = [["pitch", p.get("pitch"), _or(p.get("pseed"), 1), _or(p.get("formant"), "keep")]] if p.get("pitch") else []   # (a drawn melody: other audio)
    v = _skip_vsig(p)
    vc = []
    if p.get("from") == "vocals":   # (a Vocal Chopper: its chops, wheel and Tune are other audio)
        from .vchop import chopper_fields
        vc = [["vchop", chopper_fields(p)]] + ([["clean", False]] if p.get("clean") is False else [])   # (its songs as they are, not cleaned: other audio)
    return json.dumps([_or(p.get("from"), "drums"), loops, _or(p.get("seq"), []), _or(p.get("res"), 16), _or(p.get("n"), 1)] + mel
                      + ([["vary", v]] if v else []) + vc, sort_keys=True)


def _skip_vsig(p):
    """A slicer's Variations and its melody's own length as a signature's part (the page's skVarSig), None when none."""
    from .loops import PLENS, _skip_vars
    from .slicetune import skip_track
    try:
        n, res = max(1, int(p.get("n") or 1)), max(1, int(p.get("res") or 16))
        plen = int(p.get("plen") or 0)
    except (TypeError, ValueError):
        return None
    v = _skip_vars(p, n * res)
    plen = plen if plen in PLENS and plen != n else 0
    if not (v or plen):
        return None
    return [v.get("cond"), v.get("fill", 0), v.get("vary", 0), v.get("drift", 0), skip_track(p)["seed"], plen]


def _is_shot(p):
    return bool(p) and p.get("track") is None and not isinstance(p.get("pads"), list) and _js(p.get("sample"))


def _rack_plays(p):
    return _is_rack(p) and any(x and _js(x.get("sample")) and len(x.get("steps") or []) and not _js(x.get("mute")) for x in p["pads"])


def audible(p):
    """BL.audible: there, not muted, holding a song part, a rack with something to play or a one-shot track with steps."""
    return bool(p) and p.get("mute") is not True and (p.get("track") is not None or _rack_plays(p) or _skip_plays(p)
                                                     or (_is_shot(p) and len(p.get("steps") or []) > 0))


def _rack_more(x):
    keys = ("label", "flam", "tune", "start", "end", "decay", "choke", "takes", "pins", "order", "seed", "cond")
    def kept(v):   # (as the page's filter: null, "", the number 0 and an empty list or object are left out; false is kept)
        if v is None or v == "" and isinstance(v, str):
            return False
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v != 0
        return not (isinstance(v, (list, dict)) and not v)
    return [[k, x[k]] for k in keys if kept(x.get(k))]


def _rack_sig(p):
    return json.dumps([_or(p.get("n"), 1), _or(p.get("every"), 1), _or(p.get("swing"), 0), _or(p.get("human"), 0), _or(p.get("seed"), 1),
                       [[x.get("sample"), _or(x.get("steps"), []), _or(x.get("vel"), {}), _or(x.get("db"), 0), _js(x.get("mute")), *_rack_more(x)]
                        for x in p["pads"]]] + ([["vary", [_or(p.get(k), 0) for k in ("fill", "vary", "drift", "pseed")]]]
                                                 if any(p.get(k) for k in ("fill", "vary", "drift")) else []), sort_keys=True)


def _harm_amt(p):
    return max(0.0, min(1.0, _num(p.get("harm"))))


def part_sig(p):
    """BL.partSig: everything a one-shot track sets (two parts with the same are the same audio and the same mix)."""
    if _is_skip(p):
        return json.dumps(["skip", _skip_sig(p), _js(p.get("mute")), _or(p.get("db"), 0),
                           _or(p.get("eq"), [0, 0, 0]), _or(p.get("dly"), 0), _or(p.get("dt"), "1/8"), 0.35 if p.get("fb") is None else p.get("fb"),
                           p.get("eqOn") is not False, p.get("dlyOn") is not False, _or(p.get("rev"), 0), p.get("revOn") is not False])
    if not (p and (p.get("track") is not None or _js(p.get("sample")) or _js(p.get("pads")))):
        return None
    pads = p.get("pads")
    x = [p.get("track"), _or(p.get("sample"), None) or (["rack", [[y.get("sample"), y.get("steps"), _or(y.get("vel"), {}), _or(y.get("db"), 0), _js(y.get("mute")), *_rack_more(y)] for y in pads],
                                                          *(["groove", _or(p.get("swing"), 0), _or(p.get("human"), 0), _or(p.get("seed"), 1)] if _js(p.get("swing")) or _js(p.get("human")) else [])] if _js(pads) else None),
         p.get("steps"), p.get("every"), _or(p.get("trim"), None), _or(p.get("warp"), 0), _or(p.get("fin"), 0), _or(p.get("fout"), 0),
         p.get("bar0"), p.get("n"), _or(p.get("k"), 1), _or(p.get("off"), 0), _or(p.get("ct"), 0), _or(p.get("db"), 0), _js(p.get("mute")),
         _or(p.get("eq"), [0, 0, 0]), _or(p.get("dly"), 0), _or(p.get("dt"), "1/8"), 0.35 if p.get("fb") is None else p.get("fb"),
         p.get("eqOn") is not False, p.get("dlyOn") is not False, _or(p.get("rev"), 0), p.get("revOn") is not False, _harm_amt(p),
         _js(p.get("legacyLoop"))]
    if p.get("eq8") is not None:
        x += ["eq8", p["eq8"]]
    if p.get("fxOrder") is not None:
        x += ["fxOrder", p["fxOrder"]]
    if rvb_clean(p.get("rvb")):
        x += ["rvb", rvb_clean(p.get("rvb"))]
    if _js(p.get("cond")):
        x.append(p["cond"])
    if p.get("hk") == "oct":
        x.append("oct")
    if _js(p.get("back")) or _js(p.get("hold")) or (p.get("gate") and len(p["gate"])):
        x += ["shot", _js(p.get("back")), _or(p.get("gate"), {}), _js(p.get("hold"))]
    if p.get("cut"):
        x += ["cut", p["cut"], _or(p.get("xf"), 0)]
    if p.get("pr"):
        x += ["pr", p["pr"]]
    if _js(p.get("fadein")) or _js(p.get("fadeout")):
        x += ["fade", _or(p.get("fadein"), 0), _or(p.get("fadeout"), 0)]
    if _tenv(p.get("tenv")) < 100:
        x += ["tenv", _tenv(p.get("tenv"))]
    return json.dumps(x, sort_keys=True)


def _tenv(v):
    """A part's Transients (render.clean_tenv, BL.tenvOf): 0..100, 100 for none."""
    try:
        return max(0, min(100, int(round(float(v)))))
    except (TypeError, ValueError):
        return 100


def _pr_key(pr):
    return [[a, b, s] for a, b, s in (pr or [])]


def same_audio(a, b):
    """BL.sameAudio: the same audio on both sides (one voice keeps looping; its level and effects glide)."""
    if _is_shot(a) or _is_shot(b):
        return audible(a) and audible(b) and _is_shot(a) and _is_shot(b) and a.get("stem") == b.get("stem") and part_sig(a) == part_sig(b)
    if _is_skip(a) or _is_skip(b):
        return audible(a) and audible(b) and _is_skip(a) and _is_skip(b) and _skip_sig(a) == _skip_sig(b) and _tenv(a.get("tenv")) == _tenv(b.get("tenv"))
    if _is_rack(a) or _is_rack(b):
        return audible(a) and audible(b) and _is_rack(a) and _is_rack(b) and _rack_sig(a) == _rack_sig(b)
    semis = lambda p: _num(p.get("off")) + _num(p.get("ct")) / 100
    return (audible(a) and audible(b) and a.get("stem") == b.get("stem") and a.get("track") == b.get("track")
            and a.get("bar0") == b.get("bar0") and a.get("n") == b.get("n") and _or(a.get("k"), 1) == _or(b.get("k"), 1)
            and _js(a.get("legacyLoop")) == _js(b.get("legacyLoop")) and _or(a.get("cond"), 0) == _or(b.get("cond"), 0)
            and semis(a) == semis(b) and (a.get("cut") or None) == (b.get("cut") or None) and _or(a.get("xf"), 0) == _or(b.get("xf"), 0)
            and _pr_key(a.get("pr")) == _pr_key(b.get("pr")) and _or(a.get("fadein"), 0) == _or(b.get("fadein"), 0)
            and _or(a.get("fadeout"), 0) == _or(b.get("fadeout"), 0) and _js(a.get("back")) == _js(b.get("back"))
            and _tenv(a.get("tenv")) == _tenv(b.get("tenv")))


def strip_rows(A, B):
    """BL.diffSnaps: [{id, stem, a, b, kind}], kind one of same, change, enter, exit, empty."""
    ids = list(A.get("order") or [])
    ids += [i for i in (B.get("order") or []) if i not in ids]
    out = []
    for sid in ids:
        pa, pb = (A.get("slots") or {}).get(sid), (B.get("slots") or {}).get(sid)
        a, b = (pa if audible(pa) else None), (pb if audible(pb) else None)
        kind = ("same" if same_audio(a, b) else "change") if a and b else "enter" if b else "exit" if a else "empty"
        stem = (b or {}).get("stem") or (a or {}).get("stem") or (B.get("roles") or {}).get(sid) or (A.get("roles") or {}).get(sid) or sid
        out.append(dict(id=sid, stem=stem, a=a, b=b, kind=kind))
    return out


def strip_trans(trans, i, rows):
    """BL.transFor: {bars, layers: {slot: {style, win}}} for every layer that differs. A layer with no setting in
    transition i takes the nearest earlier transition's for that slot, else filter handoff over the whole of it."""
    tr = trans or []
    own = tr[i] if i < len(tr) and isinstance(tr[i], dict) else {}
    layers = {}
    for r in rows:
        if r["kind"] not in ("change", "enter", "exit"):
            continue
        found = None
        for j in range(min(i, len(tr) - 1), -1, -1):
            e = ((tr[j] or {}).get("layers") or {}).get(r["id"]) if isinstance(tr[j], dict) else None
            if isinstance(e, dict):
                found = e
                break
        layers[r["id"]] = dict(style=found.get("style") if found and found.get("style") in STYLES else "filter",
                               win=found.get("win") if found and found.get("win") in WINS else "all")
    bars = own.get("bars")
    return dict(bars=bars if bars in BARS else 8, layers=layers)


def _part_db(p):
    return _num((p or {}).get("db"))


def strip_plan(sections, trans, hold, bpm):
    """The strip's run once through, in beats from the start of the Arrangement.
    -> {hold (bars), starts: [beat each snapshot's hold starts], end, trans: [{start, end, bars, label, rows}],
        spans: {(section index, slot id): {start, end, ins, out, glide, cont}}}
    A part's span: from where it starts sounding to where it stops. ins / out: None, or (from, to, style, cut) for the
    window it comes in or goes out over (cut: the page's switch at the midpoint, CUT_S long). glide: None, or (from,
    to, dB) for a layer whose audio stays into the next snapshot (its level moves by dB over the transition, the
    master's own pace). cont: the section index of the span it carries on from (the same audio: no new voice)."""
    hold = hold_of(hold)
    n = len(sections)
    rows = [strip_rows(sections[i], sections[i + 1]) for i in range(n - 1)]
    T = [strip_trans(trans, i, rows[i]) for i in range(n - 1)]
    starts, t = [], 0.0
    for i in range(n):
        starts.append(t)
        t += hold * 4 + (T[i]["bars"] * 4 if i < n - 1 else 0)
    end = starts[-1] + hold * 4 if n else 0.0
    cut = CUT_S * float(bpm) / 60
    win_of = lambda i, w: (starts[i] + hold * 4 + WINS[w][0] * T[i]["bars"] * 4, starts[i] + hold * 4 + WINS[w][1] * T[i]["bars"] * 4)
    spans = {}
    for si, sec in enumerate(sections):
        for sid in sec.get("order") or list(sec.get("slots") or {}):
            p = (sec.get("slots") or {}).get(sid)
            if not audible(p):
                continue
            s = dict(start=starts[si], end=end, ins=None, out=None, glide=None, cont=None)
            if si:
                r = next(x for x in rows[si - 1] if x["id"] == sid)
                if r["kind"] == "same":
                    s["cont"] = si - 1
                else:
                    L = T[si - 1]["layers"][sid]
                    a, b = win_of(si - 1, L["win"])
                    s["ins"] = (a, b + cut, L["style"], True) if L["win"] == "cut" else (a, b, L["style"], False)
                    s["start"] = a
            if si < n - 1:
                r = next(x for x in rows[si] if x["id"] == sid)
                if r["kind"] == "same":
                    s["end"] = starts[si + 1]
                    if abs(_part_db(r["b"]) - _part_db(r["a"])) > 1e-9:
                        s["glide"] = (starts[si] + hold * 4, starts[si + 1], _part_db(r["b"]) - _part_db(r["a"]))
                else:
                    L = T[si]["layers"][sid]
                    a, b = win_of(si, L["win"])
                    s["out"] = (a, b + cut, L["style"], True) if L["win"] == "cut" else (a, b, L["style"], False)
                    s["end"] = s["out"][1]
            spans[si, sid] = s
    labels = [section_label(sec, k) for k, sec in enumerate(sections)]
    names = [section_name(sec, k) for k, sec in enumerate(sections)]
    tl = [dict(start=starts[i] + hold * 4, end=starts[i + 1], bars=T[i]["bars"], label=f"{names[i]} › {names[i + 1]}",
               rows={r["id"]: dict(r, **T[i]["layers"].get(r["id"], {})) for r in rows[i]}) for i in range(n - 1)]
    return dict(hold=hold, starts=starts, end=end, trans=tl, spans=spans, labels=labels, names=names)


def strip_lanes(spans, sig=lambda key: None):
    """Which track ("lane") of its slot each span plays on: a slot needs a second track where its outgoing and incoming
    parts overlap (Live plays one clip at a time on a track), and a span goes on a lane whose devices are set as it
    needs them (sig: (section, slot) -> what its devices are; equal sigs share a track). A span that carries on from
    the one before (cont) stays on its lane. -> {(section, slot): lane number, 0 first}"""
    lanes, busy = {}, {}   # busy: slot -> [(until beat, sig)] per lane
    for key in sorted(spans, key=lambda k: (spans[k]["start"], k[0])):
        si, sid = key
        s, L = spans[key], busy.setdefault(sid, [])
        if s["cont"] is not None and (s["cont"], sid) in lanes:
            k = lanes[s["cont"], sid]
        else:
            g = sig(key)
            k = next((j for j, (until, g_) in enumerate(L) if until <= s["start"] + 1e-9 and g_ == g), None)
            if k is None:
                k = len(L)
                L.append((0.0, g))
        lanes[key] = k
        L[k] = (s["end"], L[k][1])
    return lanes


def _grid(a, b, knots=()):
    """Breakpoint times from a to b: every STEP beats, the knots, and both ends."""
    if b <= a:
        return [a]
    n = max(1, int(math.ceil((b - a) / STEP - 1e-9)))
    return sorted({a, b, *(a + (b - a) * k / n for k in range(n + 1)), *(x for x in knots if a < x < b)})


def _pos(t, a, b):
    return 0.0 if b <= a else max(0.0, min(1.0, (t - a) / (b - a)))


def blend_gain(style, p, incoming):
    """BL.blendAt's gain for one side at layer position p (0: all the outgoing part, 1: all the incoming)."""
    if p <= 0:
        return 0.0 if incoming else 1.0
    if p >= 1:
        return 1.0 if incoming else 0.0
    if style == "xfade":
        return math.sin(p * math.pi / 2) if incoming else math.cos(p * math.pi / 2)
    return min(1.0, p / EDGE) if incoming else min(1.0, (1 - p) / EDGE)


def cutoff(p):
    """BL.blendAt's filter cutoff at layer position p, Hz."""
    return 20 * 1000 ** p


def strip_gain(span):
    """A span's blend gain as [(beat, gain)], from its start to its end: 0 before it comes in and after it goes out,
    the window's curve between (a cut: a straight ramp), and a glide's level (dB) on a layer that stays."""
    ev = []
    ins, out, gl = span["ins"], span["out"], span["glide"]
    if ins:
        a, b, style, cut = ins
        ev += [(t, (_pos(t, a, b) if cut else blend_gain(style, _pos(t, a, b), True))) for t in _grid(a, b, (a + EDGE * (b - a),))]
    else:
        ev.append((span["start"], 1.0))
    if out:
        a, b, style, cut = out
        ev += [(t, (1 - _pos(t, a, b) if cut else blend_gain(style, _pos(t, a, b), False))) for t in _grid(a, b, (b - EDGE * (b - a),))]
    elif gl:
        a, b, db = gl
        ev += [(t, 10 ** (db * _pos(t, a, b) / 20)) for t in _grid(a, b)]
    else:
        ev.append((span["end"], 1.0))
    return ev


def strip_cutoff(span):
    """A span's filter handoff: (lowpass events while it comes in, highpass events while it goes out), each
    [(beat, Hz)] or None (no filter handoff that way)."""
    lp = hp = None
    if span["ins"] and span["ins"][2] == "filter" and not span["ins"][3]:
        a, b = span["ins"][:2]
        lp = [(t, cutoff(_pos(t, a, b))) for t in _grid(a, b)]
    if span["out"] and span["out"][2] == "filter" and not span["out"][3]:
        a, b = span["out"][:2]
        hp = [(t, cutoff(_pos(t, a, b))) for t in _grid(a, b)]
    return lp, hp


HP_PARK, LP_PARK = 10.0, 22000.0   # EQ Eight's cutoff range: a cut parked at its end passes everything
ENV_START = -63072000              # Live's far-before-the-start time: an envelope's first event, its starting value


def _join(ev, more):
    """Append breakpoints, dropping one that repeats the last exactly (Live keeps two at one time as a step)."""
    for t, v in more:
        if ev and abs(ev[-1][0] - t) < 1e-9 and abs(ev[-1][1] - v) < 1e-9:
            continue
        if len(ev) >= 2 and abs(ev[-1][0] - t) < 1e-9 and abs(ev[-2][0] - t) < 1e-9:
            ev[-1] = (t, v)   # (three at one time: the middle one goes)
            continue
        ev.append((t, v))
    return ev


def _thin(ev):
    """Drop a breakpoint between two of the same value (a flat stretch needs only its ends)."""
    out = []
    for k, e in enumerate(ev):
        if 0 < k < len(ev) - 1 and abs(ev[k - 1][1] - e[1]) < 1e-9 and abs(ev[k + 1][1] - e[1]) < 1e-9:
            continue
        out.append(e)
    return out


def strip_envelopes(spans):
    """One track's blend as arrangement automation, from its spans in time order (strip_plan's): {gain, lp, hp},
    each [(beat, value)] starting at ENV_START, or None for a cut that never moves. gain: the Blend Utility's (linear; 0
    between its parts). lp / hp: the Blend filter's cutoffs (Hz), parked open except while it hands a part over."""
    gain, lp, hp = [], [], []
    for s in spans:
        g = strip_gain(s)
        if gain and gain[-1][0] < g[0][0] - 1e-9 and gain[-1][1] != 0:
            _join(gain, [(gain[-1][0], 0.0)])
        _join(gain, g)
        l_, h_ = strip_cutoff(s)
        if l_:
            _join(lp, [(l_[0][0], LP_PARK)] + [(t, min(LP_PARK, max(HP_PARK, v))) for t, v in l_] + [(l_[-1][0], LP_PARK)])
        if h_:
            _join(hp, [(h_[0][0], HP_PARK)] + [(t, min(LP_PARK, max(HP_PARK, v))) for t, v in h_] + [(h_[-1][0], HP_PARK)])
    start = gain[0][1] if gain and gain[0][0] <= 0 else 0.0
    return dict(gain=_thin([(ENV_START, start)] + gain), lp=_thin([(ENV_START, LP_PARK)] + lp) if lp else None,
                hp=_thin([(ENV_START, HP_PARK)] + hp) if hp else None)
