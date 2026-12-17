"""The PostgreSQL server the tests' meta databases run on: installed once in the temp folder (or where
CC40K_TEST_PG says), kept between runs, started by the first test that needs it and stopped at the end."""
import atexit
import os
import tempfile
import uuid
from pathlib import Path

from command_center.meta.db import MetaDB
from command_center.meta.server import Server

_server: Server | None = None


def server() -> Server:
    global _server
    if _server is None:
        _server = Server(Path(os.environ.get("CC40K_TEST_PG") or Path(tempfile.gettempdir()) / "cc40k-test-pg"))
        _server.install()
        atexit.register(_server.stop)
    return _server


def meta_db() -> MetaDB:
    """A meta database of its own (drop() it after), created, on the tests' server."""
    db = MetaDB(Path(tempfile.mkdtemp()), database="test_" + uuid.uuid4().hex[:12], server=server())
    db.create()
    return db
