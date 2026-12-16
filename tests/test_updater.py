"""Offline tests for the release updater (no network: GitHub is faked)."""
import io
import json
import zipfile
from pathlib import Path

import pytest

import yt_chrono_updater as up


def test_version_compare():
    assert up.is_newer("v2.1.0", "2.0.0")
    assert up.is_newer("2.0.1", "2.0")
    assert not up.is_newer("v2.0.0", "2.0")
    assert not up.is_newer("v1.0.0", "2.0.0")          # an older release is never offered
    assert not up.is_newer("2.1.0-beta", "2.1.0")       # pre-release < final
    assert up.is_newer("2.1.0", "2.1.0-rc1")


def test_protected_paths():
    for rel in ("secrets/token_read.json", "data/x.csv", "yt_chrono_gui_settings.json", "client_secret_1.json",
                "overrides.csv", "app.log", ".update_backup/a/b.py", "installed_release.json"):
        assert up.is_protected(rel), rel
    for rel in ("yt_chrono_archive.py", "assets/app_icon.png", "docs/usage.md", "overrides.example.csv"):
        assert not up.is_protected(rel), rel


def _release_zip(top="owner-repo-abc123", extra=None) -> bytes:
    buf = io.BytesIO()
    files = {"yt_chrono_archive.py": "__version__='9.9.9'\n", "yt_chrono_archive_gui.py": "GUI_VERSION='3.0.0'\n",
             "docs/usage.md": "new docs\n", "secrets/evil.json": "{}", "yt_chrono_gui_settings.json": "{\"theme\":\"reset\"}"}
    files.update(extra or {})
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}", text)
    return buf.getvalue()


def _fake_download(payload: bytes):
    def dl(url, dest, ua, progress):
        Path(dest).write_bytes(payload)
    return dl


def _app(tmp_path: Path) -> Path:
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "secrets").mkdir()
    (app / "yt_chrono_archive.py").write_text("__version__='1.0.0'\n")
    (app / "yt_chrono_archive_gui.py").write_text("GUI_VERSION='1.0.0'\n")
    (app / "yt_chrono_gui_settings.json").write_text("{\"theme\":\"mine\"}")
    (app / "secrets" / "token_read.json").write_text("SECRET")
    (app / "data" / "state.json").write_text("STATE")
    (app / "my_notes.txt").write_text("not in release")
    return app


def test_apply_update_keeps_user_info(tmp_path, monkeypatch):
    monkeypatch.setattr(up, "_download", _fake_download(_release_zip()))
    app = _app(tmp_path)
    rel = up.ReleaseInfo(tag="v3.0.0", version="3.0.0", zip_url="https://api.github.com/x")
    out = up.apply_update(app, rel)
    assert "3.0.0" in (app / "yt_chrono_archive_gui.py").read_text()
    assert (app / "docs" / "usage.md").read_text() == "new docs\n"
    assert (app / "yt_chrono_gui_settings.json").read_text() == "{\"theme\":\"mine\"}"
    assert (app / "secrets" / "token_read.json").read_text() == "SECRET"
    assert not (app / "secrets" / "evil.json").exists()
    assert (app / "data" / "state.json").read_text() == "STATE"
    assert (app / "my_notes.txt").exists()
    assert (Path(out["backup"]) / "yt_chrono_archive_gui.py").read_text() == "GUI_VERSION='1.0.0'\n"
    assert up.installed_version(app, "1.0.0") == "3.0.0"
    assert json.loads((app / up.INSTALLED_FILE).read_text())["tag"] == "v3.0.0"


def test_broken_release_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(up, "_download", _fake_download(_release_zip(extra={"yt_chrono_archive_gui.py": "def (:\n"})))
    app = _app(tmp_path)
    with pytest.raises(up.UpdateError):
        up.apply_update(app, up.ReleaseInfo(tag="v3", version="3", zip_url="https://api.github.com/x"))
    assert (app / "yt_chrono_archive_gui.py").read_text() == "GUI_VERSION='1.0.0'\n"
    assert not (app / up.INSTALLED_FILE).exists()


def test_zip_slip_rejected(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("top/../../escape.py", "x")
    monkeypatch.setattr(up, "_download", _fake_download(buf.getvalue()))
    with pytest.raises(up.UpdateError):
        up.apply_update(_app(tmp_path), up.ReleaseInfo(tag="v3", version="3", zip_url="https://api.github.com/x"))


def test_check_states(monkeypatch):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    def fake(tag):
        monkeypatch.setattr(up, "_open", lambda *a, **k: R(json.dumps(
            {"tag_name": tag, "zipball_url": "https://api.github.com/z", "body": "n"}).encode()))
    fake("v1.0.0")
    assert up.check_for_update("2.0.0").state == "up_to_date"
    fake("v2.1.0")
    r = up.check_for_update("2.0.0")
    assert r.state == "available" and r.latest.version == "2.1.0"
