"""The meta data's update, all of it at once (the Faction Review's Update button): the first time, the
meta database is created (its server downloaded, the lists pasted before taken in); then each source
stores what it has new. A source that fails doesn't stop the others: the report says so."""
from __future__ import annotations

from collections.abc import Callable

from command_center.meta import grimstat, mhq
from command_center.meta.db import MetaDB
from command_center.meta.lists import Catalogue

SOURCES = [grimstat, mhq]                   # each: update(db, conn, cats, progress) -> how many UNITs it read


def update(db: MetaDB, catalogues: Callable[[], dict[str, Catalogue]],
           progress: Callable[[str], None] = lambda _m: None, sources=None) -> list[str]:
    """Create the database if it isn't, then update it from every source; catalogues(): every faction view's
    names (view -> Catalogue), made here, off the windows' thread. What happened, a line a source."""
    db.create(progress)
    progress("Reading the factions…")
    cats = catalogues()
    report = []
    with db.connect() as conn:
        conn.autocommit = True                  # each source commits as it goes (a month, an event)
        pasted = db.migrate_pasted(conn, cats)  # once
        if pasted:
            report.append(f"{pasted} list{'s' if pasted != 1 else ''} you pasted taken in")
        for module in SOURCES if sources is None else sources:
            try:
                n = module.update(db, conn, cats, progress)
            except Exception as e:  # noqa: BLE001 - a source down mustn't stop the others; the report says why
                report.append(f"{module.LABEL}: failed ({e})")
            else:
                report.append(f"{module.LABEL}: {n} {module.UNIT}{'s' if n != 1 else ''} read")
        progress("Updating the statistics…")
        conn.execute("ANALYZE")                 # the planner's statistics, after many rows came in
    return report
