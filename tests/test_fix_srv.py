"""Server-layer fixes: job identity, the Origin/Host check, caching headers, request errors, and the smaller ones."""
import http.client
import json
import os
import sys
import threading
import types
from functools import partial
from http.server import ThreadingHTTPServer

import numpy as np
import pytest


@pytest.fixture
def server(tmp_path):
    from digitalcrate import serve
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(serve.Handler, directory=str(tmp_path)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_port

    def ask(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.putrequest(method, path, skip_host=True)
        if "Host" not in headers:
            headers["Host"] = f"localhost:{port}"
        for k, v in headers.items():
            if v is not None:
                c.putheader(k, v)
        data = json.dumps(body).encode() if body is not None else b""
        c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        out = r.status, r.getheaders(), r.read()
        c.close()
        return out
    ask.port = port
    yield ask
    httpd.shutdown()
    httpd.server_close()


def test_a_saved_job_is_alive_only_while_its_pid_is_still_that_process():
    """A pid in jobs.json used again (after a reboot) by another process is not the job: not running, never signalled."""
    from digitalcrate import serve
    me = os.getpid()
    born = serve._started(me)
    assert born
    assert serve._alive(dict(pid=me, born=born, kind="ingest"))
    assert not serve._alive(dict(pid=me, born="Mon Jan  1 00:00:00 2001", kind="ingest"))
    assert not serve._alive(dict(pid=me, kind="ingest"))  # (an older entry: alive only as `digitalcrate ingest`)
    assert not serve._alive(dict(pid=2 ** 22 + 7, born=born, kind="ingest"))


def test_stop_never_signals_a_process_that_isnt_the_job(monkeypatch, tmp_path):
    from digitalcrate import config as C, serve
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    (tmp_path / "jobs.json").write_text(json.dumps({"1": dict(kind="process", target="x", pid=os.getpid(),
                                                              born="Mon Jan  1 00:00:00 2001", log="x", args=[])}))
    sent = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append(sig) if sig else None)
    assert serve.stop_job("1") is False and sent == []


def test_concurrent_starts_keep_every_job(monkeypatch, tmp_path):
    """start_job from several threads at once: every job saved, and jobs.json is written whole (tmp + replace)."""
    import subprocess
    from digitalcrate import config as C, serve
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    monkeypatch.setattr(serve, "_started", lambda pid: "then")
    monkeypatch.setattr(serve, "JOBS", {})

    class P:
        n = 0

        def __init__(self, *a, **k):
            P.n += 1
            self.pid = 10 ** 6 + P.n
    monkeypatch.setattr(subprocess, "Popen", P)
    ts = [threading.Thread(target=serve.start_job, args=("ingest", [f"/m/{i}"], str(i))) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    saved = json.loads((tmp_path / "jobs.json").read_text())
    assert len(saved) == 8 and all(j["born"] == "then" for j in saved.values())
    assert not list(tmp_path.glob("*.tmp"))


def test_only_the_apps_own_pages_drive_the_server(server):
    port = server.port
    assert server("GET", "/api/ping")[0] == 200
    assert server("GET", "/api/ping", Host=f"127.0.0.1:{port}", Origin=f"http://127.0.0.1:{port}")[0] == 200
    assert server("GET", "/api/ping", Host=None)[0] == 200                       # (a plain local tool)
    assert server("GET", "/api/ping", Host="evil.example:80")[0] == 403          # DNS rebinding
    assert server("GET", "/x.sqlite", Host=f"evil.example:{port}")[0] == 403     # (the data folder too)
    assert server("POST", "/api/quit", {}, Origin="https://evil.example")[0] == 403
    assert server("POST", "/api/nothing", {}, Origin=f"http://localhost:{port}")[0] == 404
    assert server("POST", "/api/nothing", {}, Origin=f"http://localhost:{port + 1}")[0] == 403


def test_studio_files_are_revalidated_and_api_answers_are_not_kept(server):
    code, h, _ = server("GET", "/studio/studio.js")
    h = dict(h)
    assert code == 200 and h["Cache-Control"] == "no-cache" and h["ETag"]
    code, h2, body = server("GET", "/studio/studio.js", **{"If-None-Match": h["ETag"]})
    assert code == 304 and not body
    _, h, _ = server("GET", "/api/ping")
    assert [v for k, v in h if k == "Cache-Control"] == ["no-store"]


def test_the_page_is_kept_and_revalidated(server, monkeypatch, tmp_path):
    from digitalcrate import app, config as C
    monkeypatch.setattr(C, "LIB_ROOT", tmp_path)
    monkeypatch.setattr(app, "configured", lambda: True)
    (tmp_path / "Browser.html").write_text("<html></html>")
    code, h, _ = server("GET", "/Browser.html")
    h = dict(h)
    assert code == 200 and h["Cache-Control"] == "no-cache" and h["Last-Modified"]
    assert server("GET", "/", **{"If-Modified-Since": h["Last-Modified"]})[0] == 304


def test_a_failing_get_answers_with_its_error(server, monkeypatch):
    from digitalcrate import sets
    monkeypatch.setattr(sets, "sets", lambda **k: (_ for _ in ()).throw(RuntimeError("boom")))
    code, _, body = server("GET", "/api/sets")
    assert code == 500 and json.loads(body)["error"] == "boom"


def test_a_mix_save_passes_its_opened_updated_at(server, monkeypatch):
    from digitalcrate import stems
    got = []

    def save(name, mix, state, outs=None, expected=None):
        got.append(expected)
        if expected == "old":
            raise stems.Changed("saved elsewhere")
        return "2026-01-01 00:00:00.000"
    monkeypatch.setattr(stems, "save", save)
    monkeypatch.setattr(stems, "rated", lambda: 0)
    monkeypatch.setattr(stems, "mixes", lambda *a: [])
    code, _, body = server("POST", "/api/stems/save", dict(name="a", mix={}, expected="2025"))
    assert code == 200 and json.loads(body)["updated_at"] == "2026-01-01 00:00:00.000"
    assert server("POST", "/api/stems/save", dict(name="a", mix={}, expected="old"))[0] == 409
    assert server("POST", "/api/stems/save", dict(name="a", mix={}))[0] == 200
    assert got == ["2025", "old", None]


def test_job_status_reads_the_end_of_the_log(monkeypatch, tmp_path):
    from digitalcrate import serve
    f = tmp_path / "ingest_1.log"
    f.write_text("x" * 300_000 + "\nINGEST TRACKS 4,5\nINGEST DONE\n")
    done = types.SimpleNamespace(poll=lambda: 0)
    monkeypatch.setattr(serve, "JOBS", {"1": dict(kind="ingest", target="t", proc=done, log=f),
                                        "2": dict(kind="process", target="p", proc=done, log=f)})
    js = serve.job_status("ingest")
    assert [j["id"] for j in js] == ["1"] and js[0]["ok"] and js[0]["tracks"] == "4,5"


def test_the_add_source_dialog_stops_polling_when_closed():
    from digitalcrate import browser
    assert "fetch('api/jobs?kind=ingest')" in browser.TEMPLATE and "$('modal').hidden){clearInterval(jobTimer)" in browser.TEMPLATE


def test_sets_see_a_moved_sample(tmp_path):
    import sqlite3
    from digitalcrate import sets
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE samples (path TEXT)")
    con.execute("INSERT INTO samples VALUES ('a')")
    k0 = sets._stamp(con)
    con.execute("CREATE TABLE moved (old TEXT PRIMARY KEY, new TEXT)")
    con.execute("INSERT INTO moved VALUES ('a', 'b')")
    con.execute("UPDATE samples SET path='b'")
    assert sets._stamp(con) != k0


def test_collection_names_stay_inside_collections(monkeypatch, tmp_path):
    from digitalcrate import collections_ as CO
    lib = tmp_path / "lib"
    (lib / "Vocals" / "Sub").mkdir(parents=True)
    real = lib / "Vocals" / "Sub" / "x.wav"
    real.write_bytes(b"x")
    monkeypatch.setattr(CO, "DIR", lib / "Collections")
    monkeypatch.setattr(CO, "_db", lambda: pytest.fail("no database before the name is checked"))
    for bad in ("..", ".", " .. "):
        with pytest.raises(ValueError):
            CO._clean(bad)
    with pytest.raises(ValueError):
        CO.remove("../Vocals", "Sub/x.wav")
    with pytest.raises(ValueError):
        CO.remove("..", "Vocals/x.wav")
    with pytest.raises(ValueError):
        CO.rename("../Vocals", "fine")
    assert real.exists() and (lib / "Vocals").is_dir()


def test_reference_search_times_skip_silent_windows(monkeypatch):
    """A silent first 10 s window is left out: the match on the next one says 0:10, not 0:00."""
    from digitalcrate import audio, search
    y = np.zeros(44100 * 40, np.float32)
    y[44100 * 10:] = 0.1 * np.sin(np.arange(44100 * 30) / 7.0)
    monkeypatch.setattr(search, "_resolve_ref", lambda t: ("f", "ref", None))
    monkeypatch.setattr(audio, "decode", lambda p: y)
    fake = types.ModuleType("digitalcrate.models")
    fake.clap = lambda: types.SimpleNamespace(embed_audio=lambda clips: np.eye(len(clips), 4, dtype=np.float32))
    monkeypatch.setitem(sys.modules, "digitalcrate.models", fake)
    E = np.eye(2, 4, dtype=np.float32)
    monkeypatch.setattr(search, "matrix", lambda: dict(E=E, paths=["a", "b"], ids=["1", "2"], tids=np.array([1, 2])))
    r = search.reference_search("x", k=2)
    assert r["windows"] == 2 and {x["path"]: x["at"] for x in r["results"]} == {"a": "0:10", "b": "0:20"}


def test_plugin_chains_only_load_installed_plugins(monkeypatch):
    from digitalcrate import plugins
    monkeypatch.setattr(plugins, "scan", lambda: [])
    monkeypatch.setattr(plugins, "load", lambda p: pytest.fail("loaded"))
    with pytest.raises(ValueError):
        plugins.apply(np.zeros((2, 10), np.float32), 44100, [dict(path="/tmp/Evil.vst3")])


def test_dragpad_log_appends(monkeypatch, tmp_path):
    from digitalcrate import config as C, dragpad
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    for k in range(5):
        dragpad._log("grip", k)
    lines = (tmp_path / "dragpad.log").read_text().splitlines()
    assert len(lines) == 5 and lines[-1].endswith("grip 4")
    (tmp_path / "dragpad.log").write_text("old\n" * 30_000)
    dragpad._log("last")
    lines = (tmp_path / "dragpad.log").read_text().splitlines()
    assert len(lines) == 400 and lines[-1].endswith("last")


def test_the_page_is_written_whole(tmp_path):
    from digitalcrate import browser
    f = tmp_path / "Browser.html"
    f.write_text("old")
    browser._write(f, "new")
    assert f.read_text() == "new" and not list(tmp_path.glob("*.tmp"))
