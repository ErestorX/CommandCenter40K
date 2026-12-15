"""
Download the mission deck (Wahapedia) and the battlefield layouts (Rapid Ingress) into a data tree.
Army data no longer comes from here: it is UWUr's (its own database, see docs/uwur-migration.md).

    python -m command_center fetch                  # -> <project>/mission_data/wh40k11ed/missions/
    python -m command_center fetch --force          # re-download and rebuild even if unchanged
    python -m command_center fetch --from-dir DIR   # build from files saved by hand: mission_deck.html,
                                            # terrain-data-11e.js, measurements-11e.js
    python -m command_center fetch --rebuild-json   # only rebuild missions/json/ from what's saved

The app runs the same update by itself when it starts, if the last check is more than a day old
(update(), is_stale(): see command_center.ui.updater), after tidy(): the data of an earlier version is
moved to where this one keeps it, without what it no longer uses.

Output: <root>/<edition>/{missions/, manifest.json}. The mission deck (command_center.data.missions) and the
layouts (command_center.data.layouts) are checked for updates separately.

Missions: Wahapedia (https://wahapedia.ru); layouts: Rapid Ingress (https://rapidingress.com).
Rules, names and stats are (c) Games Workshop.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from command_center import config
from command_center.data import layouts, missions

DEFAULT_EDITION = config.EDITION
USER_AGENT = "Mozilla/5.0 (command_center fetch; personal mathhammer tool)"


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------
RETRIES, TIMEOUT = 3, 60          # per request: attempts, seconds
MAX_AGE_HOURS = 24                # the data is checked again once the last check is older than this
# Left by earlier versions, no longer used: Wahapedia's army data (an edition's raw/, json/, archive/ and
# README.txt; bsdata/ beside the editions), and the manifest's entries describing it.
LEFTOVERS = ("raw", "json", "archive", "README.txt")
LEGACY_KEYS = ("tables", "missing_tables", "last_update", "source", "edition", "fetched_at")
_sink = None                      # where log() writes instead of the console (see set_log)


def log(msg: str) -> None:
    if _sink:
        _sink(msg)
    else:
        print(msg, flush=True)


def set_log(sink) -> None:
    """Send the progress messages to sink(message) (None: back to the console)."""
    global _sink
    _sink = sink


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch(url: str, retries: int | None = None) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    retries = retries or RETRIES
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = str(getattr(e, "reason", e))
        if attempt < retries:
            time.sleep(2 * attempt)
    raise RuntimeError(f"failed to fetch {url}: {err}")


# -----------------------------------------------------------------------------
# main
# -----------------------------------------------------------------------------
def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m command_center fetch",
                                 description="Download the mission deck and the battlefield layouts.")
    ap.add_argument("--out", default=str(config.DATA_ROOT), help="root output folder (default: <project>/mission_data)")
    ap.add_argument("--edition", default=DEFAULT_EDITION, help="Wahapedia edition path (default: wh40k11ed)")
    ap.add_argument("--force", action="store_true", help="download and rebuild even if unchanged")
    ap.add_argument("--from-dir", type=Path, help="build from the files saved in this folder instead of downloading")
    ap.add_argument("--rebuild-json", action="store_true", help="only rebuild missions/json/ from what's saved")
    a = ap.parse_args(argv)

    if Path(a.out) == config.DATA_ROOT:
        tidy()
    edition_dir = Path(a.out) / a.edition
    edition_dir.mkdir(parents=True, exist_ok=True)
    if a.rebuild_json:
        counts = missions.rebuild_missions(edition_dir)
        log(f"Rebuilt missions/json: {counts}" if counts else "No saved mission deck page to rebuild.")
        n = layouts.rebuild_layouts(edition_dir)
        log(f"Rebuilt missions/json/layouts.json: {n} layouts" if n else "No saved layout data to rebuild.")
        return
    try:
        update(edition_dir, a.edition, a.force, a.from_dir)
    except RuntimeError as e:
        sys.exit(f"{e}\nSave the mission deck page ({config.MISSION_DECK_URL.format(edition=a.edition)}) as "
                 f"{missions.PAGE_FILE}, and {', '.join(layouts.LAYOUT_FILES)} from {config.LAYOUTS_BASE_URL}, "
                 "into a folder and rerun with --from-dir.")


def update(edition_dir: Path, edition: str = DEFAULT_EDITION, force: bool = False, from_dir: Path | None = None) -> bool:
    """Bring the missions and the layouts up to date: download what changed (or read it from `from_dir`)
    and rebuild. Returns whether any of it changed. RuntimeError when neither could be had (the site
    unreachable): nothing is then changed, and the data stays due for a check. A check against the sites
    is noted in the manifest (checked_at): see is_stale()."""
    edition_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = edition_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    failed, changed = [], False

    saved = from_dir / missions.PAGE_FILE if from_dir else None
    page = saved.read_bytes() if saved and saved.exists() else None
    log("Checking the mission deck...")
    try:
        entry = missions.update_missions(edition_dir, config.MISSION_DECK_URL.format(edition=edition), fetch, force,
                                         manifest.get("missions"), page, log)
        if entry:
            manifest["missions"], changed = entry, True
    except RuntimeError as e:
        failed.append(f"mission deck: {e}")
        log(f"  Mission deck skipped: {e}")

    files = {n: (from_dir / n).read_bytes() for n in layouts.LAYOUT_FILES if from_dir and (from_dir / n).exists()}
    log("Checking the battlefield layouts...")
    try:
        entry = layouts.update_layouts(edition_dir, config.LAYOUTS_BASE_URL, fetch, force, manifest.get("layouts"),
                                       files, log)
        if entry:
            manifest["layouts"], changed = entry, True
    except (RuntimeError, ValueError) as e:
        failed.append(f"layouts: {e}")
        log(f"  Layouts skipped: {e}")

    if len(failed) == 2:
        raise RuntimeError("; ".join(failed))
    manifest["attribution"] = config.ATTRIBUTION
    if not from_dir:
        manifest["checked_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(manifest_path, manifest)
    return changed


def tidy(data_root: Path | None = None, legacy_root: Path | None = None) -> None:
    """Put the data where this version keeps it, without what it no longer uses. The folder of earlier
    versions (legacy_root: wahapedia_data) gives each edition's missions, layouts and manifest to
    data_root, unless it has them already; Wahapedia's army data (LEFTOVERS, bsdata/) is deleted from
    both, then legacy_root if nothing else is left in it; and the manifests lose the entries that
    described that data (LEGACY_KEYS). Anything else found there is left alone."""
    data_root = Path(data_root or config.DATA_ROOT)
    legacy = Path(legacy_root or config.LEGACY_DATA_ROOT)
    if legacy.is_dir() and legacy.resolve() != data_root.resolve():
        for ed in _editions(legacy):
            for name in ("missions", "manifest.json"):
                old, new = ed / name, data_root / ed.name / name
                if not old.exists():
                    continue
                if new.exists():
                    _delete(old)                    # this version's own: the old copy is not needed
                else:
                    new.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(old), str(new))
        _drop_leftovers(legacy)
        for folder in [*_editions(legacy), legacy]:
            try:
                folder.rmdir()                      # only if empty
            except OSError:
                pass
    if data_root.is_dir():
        _drop_leftovers(data_root)
        for ed in _editions(data_root):
            path = ed / "manifest.json"
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if any(k in manifest for k in LEGACY_KEYS):
                manifest.setdefault("checked_at", manifest.get("fetched_at"))     # when it was last built
                for k in LEGACY_KEYS:
                    manifest.pop(k, None)
                write_json(path, {k: v for k, v in manifest.items() if v is not None})


def _editions(root: Path) -> list[Path]:
    return [p for p in root.iterdir() if p.is_dir() and p.name != "bsdata"]


def _drop_leftovers(root: Path) -> None:
    for path in [root / "bsdata"] + [ed / name for ed in _editions(root) for name in LEFTOVERS]:
        _delete(path)


def _delete(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


def mark_checked(edition_dir: Path, when: datetime | None = None) -> None:
    """Note in the manifest that the data was checked against the sites (now, unless `when`)."""
    manifest_path = edition_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest["checked_at"] = (when or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    write_json(manifest_path, manifest)


def last_checked(edition_dir: Path) -> datetime | None:
    """When the data was last checked against the sites (or, failing that, last built); None if never."""
    try:
        manifest = json.loads((edition_dir / "manifest.json").read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(manifest.get("checked_at") or manifest["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def is_stale(edition_dir: Path, max_age_hours: float = MAX_AGE_HOURS, now: datetime | None = None) -> bool:
    """The data is due for a check: never checked, or more than `max_age_hours` ago."""
    checked = last_checked(edition_dir)
    if checked is None:
        return True
    return ((now or datetime.now(timezone.utc)) - checked).total_seconds() > max_age_hours * 3600


if __name__ == "__main__":
    main()
