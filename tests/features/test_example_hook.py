"""The feature-crud example's real HTTP hook, against a local server speaking the Overpass JSON shape.

This checks the hook's parsing and error mapping over real HTTP; it does NOT prove the public Overpass service.
"""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from semente.property_sources import PropertySourceError

SOURCES = Path(__file__).resolve().parents[2] / "examples" / "feature-crud" / "domain" / "sources.py"
RING = [{"lat": -16.60, "lon": -49.27}, {"lat": -16.60, "lon": -49.26}, {"lat": -16.61, "lon": -49.26},
        {"lat": -16.61, "lon": -49.27}, {"lat": -16.60, "lon": -49.27}]


@pytest.fixture
def hook(monkeypatch):
    spec = importlib.util.spec_from_file_location("feature_crud_example_sources", SOURCES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state = {"status": 200, "body": {"elements": []}}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(state["status"])
            self.end_headers()
            self.wfile.write(json.dumps(state["body"]).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(module, "OVERPASS_URL", f"http://127.0.0.1:{server.server_port}/")
    yield module.osm_landuse, state
    server.shutdown()


def test_closed_way_becomes_a_polygon_candidate(hook):
    source, state = hook
    state["body"] = {"elements": [{"id": 1, "geometry": RING[:3]},
                                  {"id": 7, "tags": {"landuse": "farmland", "name": "Fazenda"}, "geometry": RING}]}
    (cand,) = source.find_by_point(-16.605, -49.265)
    assert cand.candidate_id == "way/7" and cand.name == "Fazenda" and cand.origin.value == "osm_landuse"
    assert cand.geometry["type"] == "Polygon" and cand.area_ha > 0


def test_no_polygon_is_empty(hook):
    source, state = hook
    assert source.find_by_point(-16.605, -49.265) == []


def test_http_error_is_a_source_error(hook):
    source, state = hook
    state["status"] = 502
    with pytest.raises(PropertySourceError, match="unavailable") as exc:
        source.find_by_point(-16.605, -49.265)
    assert exc.value.kind == "unavailable"


def test_demo_runs_offline_end_to_end(tmp_path):
    """The real example, unmocked: geo file in UTM 22S, SQL store in a scratch cwd, full CRUD cycle."""
    import shutil
    import subprocess
    import sys

    pytest.importorskip("geopandas")
    app = tmp_path / "app"
    shutil.copytree(SOURCES.parents[1], app, ignore=shutil.ignore_patterns("tmp", "__pycache__"))
    done = subprocess.run([sys.executable, "demo.py"], cwd=app, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    for step in ("== CREATE", "== READ", "== UPDATE", "== DELETE -> READ again\nNone", "RoiNotFoundError"):
        assert step in done.stdout
    assert '"source": "plots"' in done.stdout and "herd_size must be int" in done.stdout
