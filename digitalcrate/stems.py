"""Mashup, the stem mixer: drums, bass, vocals and "other" from different songs, on one tempo and key (docs/plans/stems.md).

    prepare(n_random)             the library pass: separate songs and keep their stems + what the mixer needs to know
    library()                     {track_id: meta}
    render(track, stem, bar0, n, bpm, semis)   -> a cached WAV of those bars, exactly n bars long at bpm
    pick(stem, state)             a part for a slot that fits what's playing (scored, drawn with some randomness)
    info(state)                   the key shift of each slot and how well the pitched parts fit together
    log(kind, state, stem)        what you did with a combination (the legacy log: stem_events)

A part is (track, stem, bar0, n, k): n mixer bars of one stem starting at the song's bar bar0 (a whole or a half bar:
12.5 is the middle of bar 12). k is how many of the
song's bars fill one mixer bar: 1 normally, 2 when the song is about twice the mixer's tempo (played "half-time": two
of its bars per bar), 0.5 when it's about half (one of its bars over two). state is what the mixer is playing:
{bpm, key, slots: {slot id: {stem, track, bar0, n, k, off}}} (off: your own semitone offset on top of the key
shift). There can be any number of slots, several of one stem; a slot without "stem" is the stem its id names.

The code is in digitalcrate/mix/ (mix/__init__.py has the map: one module per job). This module re-exports all of
it, so stems.X works as before. Set X through here: stems.X = v (a test's monkeypatch, a tuning script's
SM.FAR = 0.3) sets it in the mix module that defines X and in every mix module that imported it, so the code that
uses X sees v.
"""
import importlib
import sys
import types

from .mix import MODULES

_MODS = tuple(importlib.import_module(f"{__package__}.mix.{m}") for m in MODULES)
for _m in _MODS:  # (each module imports only from the ones before it: the first to have a name defines it)
    for _k, _v in vars(_m).items():
        if not _k.startswith("__"):
            globals().setdefault(_k, _v)
del _m, _k, _v
_NONE = object()


class _Front(types.ModuleType):
    def __setattr__(self, name, value):
        if not name.startswith("__"):
            old = self.__dict__.get(name, _NONE)
            for m in _MODS:
                if m.__dict__.get(name, _NONE) is old:
                    setattr(m, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _Front
