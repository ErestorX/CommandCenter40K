"""The key to UWUr's database. UWUr is published with its database encrypted (uwur/_db.enc), and opens it
with a key the user brings: given once (the launcher's key window, command_center.ui.keydialog), it is
kept in the user's saved work (user_data/uwur.key) and handed to UWUr at every start-up.

UWUr also finds a key by itself, which comes first: $UWUR_KEY, the file named by $UWUR_KEY_FILE, or
~/uwur.key. Once opened, the database is kept decrypted in UWUr's cache folder, and later starts need
no key until UWUr's database changes.

    use_saved_key()                 # at start-up, before the first Engine
    problem = database_problem()    # None: UWUr's database opens
    problem = try_key(pasted)       # None: it opened with that key, which is now saved
"""
from __future__ import annotations

import os
from pathlib import Path

from command_center import config

KEY_FILE = config.USER_DATA_DIR / "uwur.key"


def use_saved_key(path: Path | None = None) -> None:
    """Hand the saved key to UWUr, unless it was given one otherwise ($UWUR_KEY / $UWUR_KEY_FILE)."""
    path = Path(path or KEY_FILE)
    if path.is_file() and not (os.environ.get("UWUR_KEY") or os.environ.get("UWUR_KEY_FILE")):
        os.environ["UWUR_KEY_FILE"] = str(path)


def database_problem() -> str | None:
    """Why UWUr's database doesn't open (no key, a wrong one, not there), or None when it does."""
    from uwur.db import default_root
    try:
        default_root()
    except (ValueError, FileNotFoundError) as e:          # uwur.sealed.SealError is a ValueError
        return str(e)
    return None


def bundle() -> Path | None:
    """UWUr's encrypted database: inside the installed package, or next to it in a source checkout."""
    import uwur.db
    here = Path(uwur.db.__file__).resolve().parent
    return next((b for b in (here / "_db.enc", here.parent / "UWUr_db.enc") if b.is_file()), None)


def try_key(key: str, path: Path | None = None) -> str | None:
    """Open UWUr's database with a pasted key. It works: the key is saved (for the next starts too) and
    None returned. It doesn't: what went wrong, and nothing is saved."""
    from uwur.sealed import SealError, open_bundle
    key = key.strip()
    if not key:
        return "Paste the key first."
    found = bundle()
    if found is None:
        return "UWUr's database isn't there: reinstall the app."
    try:
        open_bundle(found, key)
    except SealError as e:
        return "This key doesn't open UWUr's database." if "Wrong key" in str(e) else str(e)
    path = Path(path or KEY_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key + "\n", encoding="utf-8")
    os.environ.pop("UWUR_KEY", None)
    os.environ["UWUR_KEY_FILE"] = str(path)
    return None
