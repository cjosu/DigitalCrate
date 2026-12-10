"""The stem mixer's code (Mashup), one module per job. digitalcrate.stems re-exports all of it: use stems.X.

Each module imports only from the ones above it in MODULES:
    core          the folders (DIR, CACHE: read as core.DIR), the stems and roles, the database (core.connect)
    ssmap         one Signalsmith Stretch following a time map (a C++ shim built with clang++): the groove warp's engine
    groove        a song's onsets and groove from its drums stem; the groove the mixer follows (target)
    prep          the library pass: library(), prepare(), tops, chords
    render        a part rendered to n bars at a tempo and key; cuts, fades, pitch areas (pr), peaks
    slicetune     a Step Slicer vocal layer pulled onto its drawn melody (the page's static/slicetune.js, in numpy)
    align         a bass part moved a few ms and/or inverted so its lows add to the kick's (align_parts)
    keys          key shifts, chroma per bar, how well chords and notes fit
    cycles        what plays in each bar of the cycle (lines, cycle_target, stem_target), sample slots
    deals         the deal log, prefetched deals, outcomes
    dice          learning what you like: scoring, features, pick(), alts(), log()
    pitch         pitch areas of one-shots and pads: chord labels, shift fits, deal_off
    samples       one-shot and pad tracks: the sample pools, oneshot(), pad(), sample_fits()
    fits          info(), pitch_options(), area fits, top_fits()
    loops         one-shot loops and drum racks to audio
    vclean        a Vocal Chopper's vocals cleaned (lead only, reverb off), made in the background once a song
    vchop         the Vocal Chopper: its material (vocal loops' sounding bits joined), its passes and its audio
    breath        the breath conductor, Submerge's hall, the stretched shadow (Spatial FX on the page; docs/plans/spatial-fx.md)
    strip         the play strip's run as its auto plays it, for the export's "strip" layout
    slicer_live   a Step Slicer as playable chops for Live: a Drum Rack of its chops and a MIDI clip with chances
    live_export   export() to Ableton Live and where it writes
    saved         saved mixes
"""
MODULES = ("core", "ssmap", "groove", "prep", "render", "slicetune", "align", "keys", "cycles", "deals", "dice", "pitch", "samples",
           "fits", "loops", "vclean", "vchop", "breath", "strip", "slicer_live", "live_export", "saved")
