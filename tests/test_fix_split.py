"""stems.py is a front for digitalcrate/mix/: the modules stay layered, and setting stems.X reaches the code that uses X."""
import ast
import importlib
from pathlib import Path

import pytest

from digitalcrate import stems
from digitalcrate.mix import MODULES


def test_each_mix_module_imports_only_from_the_ones_before_it():
    root = Path(stems.__file__).parent / "mix"
    for i, m in enumerate(MODULES):
        for n in ast.walk(ast.parse((root / f"{m}.py").read_text())):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                got = [n.module] if n.module else [a.name for a in n.names]
                assert all(g in MODULES[:i] for g in got), (m, got)


def test_the_shared_state_lives_in_core_only():
    for m in MODULES[1:]:
        mod = importlib.import_module(f"digitalcrate.mix.{m}")
        assert not {"DIR", "CACHE", "connect"} & set(vars(mod)), m


def test_setting_stems_x_reaches_every_module_that_uses_it():
    from digitalcrate.mix import core, dice, prep, render
    lib, far = stems.library, stems.FAR
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(stems, "library", lambda: "patched")
        mp.setattr(stems, "DIR", Path("/nowhere"))
        mp.setattr(stems, "FAR", 0.25)
        assert prep.library() == render.library() == dice.library() == "patched"
        assert core.DIR == stems.DIR == Path("/nowhere")
        assert importlib.import_module("digitalcrate.mix.pitch").FAR == 0.25
    assert stems.library is prep.library is render.library is lib and stems.FAR == far
