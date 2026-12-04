"""Regressions the browser tests found after the review fixes, caught here without a browser."""
import sqlite3

import numpy as np


def test_notes_key_works_on_the_apps_row_connection(tmp_path):
    """db.connect() returns sqlite3.Row rows, which can't be added together: the notes' key (with a moved table) must
    still work there, or every Mashup deal fails."""
    from digitalcrate import notes as N
    con = sqlite3.connect(tmp_path / "n.sqlite")
    con.row_factory = sqlite3.Row
    N._N["n"] = N._T["n"] = -1
    N._tables(con)
    f = np.zeros(36, np.float32)
    con.execute("INSERT INTO sample_notes VALUES ('Vocals/a.wav', ?, 0.0, 0.5)", (f.tobytes(),))
    con.execute("CREATE TABLE moved (old TEXT PRIMARY KEY, new TEXT)")
    con.execute("INSERT INTO moved VALUES ('Vocals/a.wav', 'Pads/a.wav')")
    con.commit()
    assert set(N.notes(con)) == {"Vocals/a.wav", "Pads/a.wav"}
    assert N.song_tuning(con) == {}
    N._N["n"] = N._T["n"] = -1
