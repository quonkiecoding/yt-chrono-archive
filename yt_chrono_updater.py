"""Self-updater for YT Chrono Archive.

Checks the latest GitHub *release* of the project and, on request, installs it over the current folder.

It is deliberately separate from the engine and the GUI logic: it never imports Qt or the engine, and it never
edits them. It only replaces files with the ones shipped in the release.

What is never touched (your information stays exactly as it is):
    data/, secrets/, yt_chrono_gui_settings.json, client_secret*.json, token_*.json, overrides.csv, logs, .git

Safety:
    * downloads only from GitHub over HTTPS, with a size cap and zip-slip protection
    * the release is extracted to a temp folder and sanity-checked before anything is replaced
    * every file that gets replaced is first copied to ``.update_backup/<timestamp>/``; if anything fails
      half-way, the already-replaced files are restored
    * files that exist locally but not in the release are left alone (nothing is ever deleted)
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

REPO = "quonkiecoding/yt-chrono-archive"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
INSTALLED_FILE = "installed_release.json"          # remembers which release was installed last
BACKUP_DIR = ".update_backup"
MAX_DOWNLOAD = 150 * 1024 * 1024
MAX_BACKUPS = 3
REQUIRED_FILES = ("yt_chrono_archive.py", "yt_chrono_archive_gui.py")

# Paths (relative to the app folder, forward slashes) that an update must never overwrite.
PROTECTED = (
    "data", "secrets", "yt_chrono_gui_settings.json", "overrides.csv", "client_secret*.json", "token_*.json",
    "*.token", "*.pickle", "*.log", ".git", ".update_backup", INSTALLED_FILE, "venv", ".venv", "__pycache__",
)


class UpdateError(Exception):
    """Anything that stops an update; the message is safe to show to the user."""


@dataclass
class ReleaseInfo:
    tag: str
    version: str
    name: str = ""
    notes: str = ""
    page: str = RELEASES_PAGE
    zip_url: str = ""
    asset_names: list = field(default_factory=list)


@dataclass
class CheckResult:
    state: str                      # "up_to_date" | "available" | "no_release"
    current: str
    latest: Optional[ReleaseInfo] = None


# ------------------------------------------------------------------------------------------------ versions
def parse_version(text: str) -> tuple:
    """'v2.1.0' -> (2, 1, 0, 1); a pre-release suffix ('-beta') sorts before the final release."""
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+)*)(.*)$", str(text or ""))
    if not m:
        return (0, 1)
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:             # 2.0 == 2.0.0
        nums.pop()
    pre = 0 if re.match(r"^[-+.]?(a|b|rc|alpha|beta|pre|dev)", m.group(2).strip(), re.I) else 1
    return tuple(nums) + (pre,)


def is_newer(latest: str, current: str) -> bool:
    a, b = list(parse_version(latest)), list(parse_version(current))
    n = max(len(a), len(b))
    a = a[:-1] + [0] * (n - len(a)) + a[-1:]           # pad the numeric part, keep the pre-release flag last
    b = b[:-1] + [0] * (n - len(b)) + b[-1:]
    return a > b


def installed_version(app_dir: Path, code_version: str) -> str:
    """The newer of the version written in the code and the last release this updater installed.
    (So an update still counts as installed even if the maintainer forgot to bump the version in the code.)"""
    best = code_version
    try:
        rec = json.loads((app_dir / INSTALLED_FILE).read_text(encoding="utf-8"))
        v = str(rec.get("version", ""))
        if v and is_newer(v, best):
            best = v
    except (OSError, ValueError, AttributeError):
        pass
    return best


# ------------------------------------------------------------------------------------------------ network
def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _open(url: str, user_agent: str, timeout: int, accept: str = "application/vnd.github+json"):
    if not url.lower().startswith("https://"):
        raise UpdateError("Refusing to use a non-HTTPS address.")
    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": accept,
                                               "X-GitHub-Api-Version": "2022-11-28"})
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_ssl_context())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise
        if e.code in (403, 429):
            raise UpdateError("GitHub is rate-limiting update checks right now. Try again in a few minutes.") from e
        raise UpdateError(f"GitHub answered with an error ({e.code}).") from e
    except (urllib.error.URLError, OSError, ssl.SSLError) as e:
        raise UpdateError("Couldn't reach GitHub. Check your internet connection.") from e


def check_for_update(current_version: str, user_agent: str = "yt-chrono-archive", timeout: int = 12) -> CheckResult:
    """Ask GitHub for the latest published release and compare it with ``current_version``."""
    try:
        with _open(API_LATEST, user_agent, timeout) as resp:
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError:                      # 404: the repository has no published release yet
        return CheckResult("no_release", current_version)
    except ValueError as e:
        raise UpdateError("GitHub sent an answer that couldn't be read.") from e
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return CheckResult("no_release", current_version)
    zip_url = str(data.get("zipball_url") or "")
    info = ReleaseInfo(tag=tag, version=tag.lstrip("vV"), name=str(data.get("name") or tag),
                       notes=str(data.get("body") or ""), page=str(data.get("html_url") or RELEASES_PAGE),
                       zip_url=zip_url, asset_names=[str(a.get("name", "")) for a in data.get("assets") or []])
    state = "available" if is_newer(tag, current_version) else "up_to_date"
    return CheckResult(state, current_version, info)


# ------------------------------------------------------------------------------------------------ install
def is_protected(rel: str) -> bool:
    parts = rel.replace("\\", "/").strip("/").split("/")
    for pat in PROTECTED:
        if fnmatch.fnmatch(parts[0], pat) or fnmatch.fnmatch(parts[-1], pat):
            return True
    return False


def _download(url: str, dest: Path, user_agent: str, progress: Optional[Callable[[float], None]]) -> None:
    if not url.startswith("https://api.github.com/"):
        raise UpdateError("The release doesn't point to a GitHub download; refusing to continue.")
    with _open(url, user_agent, 60, accept="application/vnd.github+json") as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        if total > MAX_DOWNLOAD:
            raise UpdateError("The release download is unexpectedly large; refusing to continue.")
        got = 0
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_DOWNLOAD:
                    raise UpdateError("The release download is unexpectedly large; refusing to continue.")
                f.write(chunk)
                if progress and total:
                    progress(min(0.9, got / total * 0.9))


def _extract(zip_path: Path, dest: Path) -> Path:
    """Extract safely and return the folder that holds the project (GitHub wraps it in one top-level folder)."""
    root = dest.resolve()
    try:
        with zipfile.ZipFile(zip_path) as z:
            for m in z.infolist():
                target = (dest / m.filename).resolve()
                if root != target and root not in target.parents:
                    raise UpdateError("The download contains an unsafe path; refusing to continue.")
            z.extractall(dest)
    except zipfile.BadZipFile as e:
        raise UpdateError("The downloaded file is not a valid zip.") from e
    entries = [p for p in dest.iterdir()]
    base = entries[0] if len(entries) == 1 and entries[0].is_dir() else dest
    if (base / "repo" / REQUIRED_FILES[0]).exists() and not (base / REQUIRED_FILES[0]).exists():
        base = base / "repo"
    return base


def _validate(src: Path) -> None:
    for name in REQUIRED_FILES:
        f = src / name
        if not f.is_file():
            raise UpdateError(f"The release is missing {name}; nothing was changed.")
        try:
            compile(f.read_bytes(), str(f), "exec")          # syntax check only; never executes the file
        except (SyntaxError, ValueError) as e:
            raise UpdateError(f"{name} in the release doesn't compile; nothing was changed.") from e


def _plan(src: Path) -> list:
    files = []
    for p in sorted(src.rglob("*")):
        if p.is_file() and not p.is_symlink():
            rel = p.relative_to(src).as_posix()
            if not is_protected(rel):
                files.append(rel)
    return files


def apply_update(app_dir: Path, release: ReleaseInfo, user_agent: str = "yt-chrono-archive",
                 progress: Optional[Callable[[float], None]] = None) -> dict:
    """Download ``release`` and install it into ``app_dir``. Returns a summary. Raises UpdateError on failure."""
    app_dir = Path(app_dir).resolve()
    if not release.zip_url:
        raise UpdateError("This release has no downloadable package.")
    with tempfile.TemporaryDirectory(prefix="ytchrono_update_") as tmp:
        tmp_dir = Path(tmp)
        zpath = tmp_dir / "release.zip"
        _download(release.zip_url, zpath, user_agent, progress)
        if progress:
            progress(0.92)
        src = _extract(zpath, tmp_dir / "x")
        _validate(src)
        files = _plan(src)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = app_dir / BACKUP_DIR / stamp
        done: list = []                                  # (rel, existed_before)
        try:
            for i, rel in enumerate(files):
                dst = app_dir / rel
                existed = dst.exists()
                if existed:
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, backup / rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                part = dst.with_name(dst.name + ".updating")
                shutil.copy2(src / rel, part)
                os.replace(part, dst)
                done.append((rel, existed))
                if progress:
                    progress(0.92 + 0.07 * (i + 1) / max(1, len(files)))
        except Exception as e:                           # roll back everything we already replaced
            for rel, existed in reversed(done):
                try:
                    if existed:
                        shutil.copy2(backup / rel, app_dir / rel)
                    else:
                        (app_dir / rel).unlink()
                except OSError:
                    pass
            raise UpdateError(f"Update failed and was rolled back ({e.__class__.__name__}). Nothing was lost.") from e
        (app_dir / INSTALLED_FILE).write_text(
            json.dumps({"version": release.version, "tag": release.tag, "installed_at": stamp}, indent=2) + "\n",
            encoding="utf-8")
        _prune_backups(app_dir / BACKUP_DIR)
    if progress:
        progress(1.0)
    return {"version": release.version, "files": len(files), "backup": str(backup)}


def _prune_backups(root: Path) -> None:
    try:
        old = sorted(p for p in root.iterdir() if p.is_dir())[:-MAX_BACKUPS]
        for p in old:
            shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def restart_app() -> None:
    """Start a fresh copy of the app (the caller then quits this one)."""
    import subprocess
    args = [sys.executable] + ([] if getattr(sys, "frozen", False) else [str(Path(sys.argv[0]).resolve())] + sys.argv[1:])
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, close_fds=True, **kwargs)
