"""The meta database: every tournament result the app knows (imported from the sources, or pasted by the
user), in the app's own PostgreSQL (command_center.meta.server), and the meta analysis as SQL over it.

Tables:
    source       a source's state between updates (Grimstat: the months read and their counts)
    event        an event of a source (its key there: a URL, a slug), its day, rounds, players; complete
                 once its results are in
    result       a player's result at an event: faction, detachments, Force Disposition as the source
                 names them, W-L-D, and their list's text when published (hash: to know it again)
    entry        a result as a faction view sees it (UWUr's names): one per view it is of
    entry_unit   the units of an entry's list: datasheet, copies

The analysis (standings(), sample(), lists(), factions(), months()) reads the entries of a view, of a
period: each table counts the results that say (their detachments, disposition, units), those of each
record weighing as much among them as among all the view's results (command_center.meta.metric), the
totals summed up in SQL, the formula metric.totals'.

The database is created by the first update (create()); a pasted list is a result of its own event
(source "pasted"). Nothing here needs Qt."""
from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from command_center import config
from command_center.meta import metric, sources
from command_center.meta.lists import Catalogue, EventList, MetaStore, _file_name
from command_center.meta.server import DATABASE, Server

PASTED = "pasted"
SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version int NOT NULL);
CREATE TABLE IF NOT EXISTS source (
    name text PRIMARY KEY, state jsonb NOT NULL DEFAULT '{}'::jsonb, updated timestamptz);
CREATE TABLE IF NOT EXISTS event (
    id serial PRIMARY KEY, source text NOT NULL, key text NOT NULL, name text NOT NULL DEFAULT '', day date,
    url text NOT NULL DEFAULT '', rounds int NOT NULL DEFAULT 0, players int NOT NULL DEFAULT 0,
    complete boolean NOT NULL DEFAULT false, read timestamptz NOT NULL DEFAULT now(), UNIQUE (source, key));
CREATE TABLE IF NOT EXISTS result (
    id serial PRIMARY KEY, event int NOT NULL REFERENCES event ON DELETE CASCADE,
    player text NOT NULL DEFAULT '', faction text NOT NULL DEFAULT '', detachments text[] NOT NULL DEFAULT '{}',
    disposition text NOT NULL DEFAULT '', wins int NOT NULL, losses int NOT NULL, draws int NOT NULL,
    title text NOT NULL DEFAULT '', list text, hash text);
CREATE INDEX IF NOT EXISTS result_event ON result (event);
CREATE INDEX IF NOT EXISTS result_hash ON result (hash);
CREATE TABLE IF NOT EXISTS entry (
    result int NOT NULL REFERENCES result ON DELETE CASCADE, view text NOT NULL, detachments text[] NOT NULL,
    disposition text NOT NULL, points int NOT NULL DEFAULT 0, PRIMARY KEY (view, result));
CREATE TABLE IF NOT EXISTS entry_unit (
    result int NOT NULL, view text NOT NULL, datasheet text NOT NULL, copies int NOT NULL,
    PRIMARY KEY (view, result, datasheet), FOREIGN KEY (view, result) REFERENCES entry ON DELETE CASCADE);
"""

# The entries of a view and a period (pasted lists without a day: in every period but none of the months).
BASE = """SELECT r.id, r.wins, r.losses, r.draws, en.detachments, en.disposition
    FROM entry en JOIN result r ON r.id = en.result JOIN event ev ON ev.id = r.event
    WHERE en.view = %(view)s AND (%(since)s::date IS NULL OR ev.day IS NULL OR ev.day >= %(since)s::date)
      AND (%(until)s::date IS NULL OR ev.day < %(until)s::date)"""
SAYS = "EXISTS (SELECT 1 FROM entry_unit u WHERE u.view = %(view)s AND u.result = b.id)"
KINDS = {   # kind -> (the entries that say, what each chose: (choice, copies))
    "detachments": ("cardinality(b.detachments) > 0", "SELECT DISTINCT d, 1 FROM unnest(x.detachments) d"),
    "combinations": ("cardinality(b.detachments) > 0",
                     "SELECT array_to_string(ARRAY(SELECT DISTINCT d FROM unnest(x.detachments) d ORDER BY 1), "
                     "' + '), 1"),
    "dispositions": ("b.disposition <> ''", "SELECT x.disposition, 1"),
    "units": (SAYS, "SELECT u.datasheet, u.copies FROM entry_unit u WHERE u.view = %(view)s AND u.result = x.id"),
}
STANDINGS = """WITH b AS ({base}),
k AS (SELECT * FROM b WHERE {says}),
w AS (SELECT wins, losses, draws, a.n::float8 / c.n AS w
      FROM (SELECT wins, losses, draws, count(*) AS n FROM b GROUP BY 1, 2, 3) a
      JOIN (SELECT wins, losses, draws, count(*) AS n FROM k GROUP BY 1, 2, 3) c USING (wins, losses, draws)),
kw AS (SELECT k.*, w.w FROM k JOIN w USING (wins, losses, draws)),
x AS (SELECT kw.*, kw.w * (SELECT count(*) FROM kw) / (SELECT sum(w) FROM kw) AS wt FROM kw),
t AS MATERIALIZED (SELECT sum(wt) AS weight, sum(wt * (wins + losses + draws)) AS games,
             sum(wt * (wins + 0.5::float8 * draws)) AS score FROM x)
SELECT c.choice, count(*), sum(x.wt), sum(x.wt * (x.wins + x.losses + x.draws)),
       sum(x.wt * (x.wins + 0.5::float8 * x.draws)), sum(x.wins + x.losses + x.draws)::int, avg(c.copies)::float8,
       max(t.weight), max(t.games), max(t.score)
FROM x CROSS JOIN LATERAL ({choices}) AS c(choice, copies) CROSS JOIN t
WHERE c.choice <> ''
GROUP BY c.choice"""


def _count(n: int, what: str) -> str:
    return f"{n:,} {what}{'s' if n != 1 else ''}"


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


@dataclass
class FactionStanding:
    """A faction view among all the results of a period (the tournament stats)."""
    view: str
    results: int
    lists: int
    share: float                            # of all the results
    sample: metric.Sample


@dataclass
class Month:
    """A view's results in a month (the meta tracking)."""
    month: str                              # "2026-11"
    sample: metric.Sample
    lists: int
    detachments: dict[str, float]           # the pick rate of the view's most played detachments that month


class MetaDB:
    def __init__(self, folder: Path | None = None, database: str = DATABASE, server: Server | None = None):
        self.folder = Path(folder) if folder else config.USER_DATA_DIR / "meta"
        self.server = server or Server(self.folder / "pg")
        self.database = database
        self._conn = None
        self._lock = threading.Lock()

    # ---------------- the database ----------------
    @property
    def exists(self) -> bool:
        """Whether the database was created (by an update)."""
        return self.server.installed

    def create(self, progress=lambda _m: None) -> bool:
        """Install the server and make the database and its tables, those missing: True if it was new."""
        new = not self.exists
        self.server.install(progress)
        with self.server.connect("postgres") as c:
            c.autocommit = True
            if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (self.database,)).fetchone():
                c.execute(f'CREATE DATABASE "{self.database}"')
                new = True
        with self.connect() as c:
            c.execute(SCHEMA)
            if not c.execute("SELECT 1 FROM schema_version").fetchone():
                c.execute("INSERT INTO schema_version VALUES (%s)", (SCHEMA_VERSION,))
        return new

    def connect(self):
        """A connection of its own (an import's thread)."""
        return self.server.connect(self.database)

    @property
    def conn(self):
        """The windows' connection (autocommit), opened on first use: the server started then."""
        with self._lock:
            if self._conn is None or self._conn.closed:
                self._conn = self.connect()
                self._conn.autocommit = True
            return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self.server.stop()

    def drop(self) -> None:
        """Delete the database (tests)."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        with self.server.connect("postgres") as c:
            c.autocommit = True
            c.execute(f'DROP DATABASE IF EXISTS "{self.database}" WITH (FORCE)')

    # ---------------- a source's state ----------------
    @staticmethod
    def state(conn, name: str) -> dict:
        row = conn.execute("SELECT state FROM source WHERE name = %s", (name,)).fetchone()
        return row[0] if row else {}

    @staticmethod
    def set_state(conn, name: str, state: dict) -> None:
        conn.execute("INSERT INTO source (name, state, updated) VALUES (%s, %s, now()) ON CONFLICT (name) "
                     "DO UPDATE SET state = EXCLUDED.state, updated = now()", (name, json.dumps(state)))

    @staticmethod
    def event_read(conn, source: str, key: str) -> bool | None:
        """Whether an event was read complete (None: never read)."""
        row = conn.execute("SELECT complete FROM event WHERE source = %s AND key = %s", (source, key)).fetchone()
        return row[0] if row else None

    # ---------------- storing ----------------
    @staticmethod
    def put_event(conn, source: str, key: str, event: dict, complete: bool, cats: dict[str, Catalogue]) -> int:
        """Store an event (sources' format) in place of what was stored for it, each standing with its entries
        for the views (cats) it is of; a list another source has at an event of the same day is left out.
        The results stored."""
        day = _day(event.get("date") or "")
        conn.execute("DELETE FROM event WHERE source = %s AND key = %s", (source, key))
        eid = conn.execute("INSERT INTO event (source, key, name, day, url, rounds, players, complete) VALUES "
                           "(%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                           (source, key, event.get("name") or "", day, event.get("url") or "",
                            event.get("rounds") or 0, event.get("players") or 0, complete)).fetchone()[0]
        rows, kept = [], []
        for s in event.get("standings") or []:
            text = s.get("text") or ""
            digest = sources.text_key(text) if text else None
            if digest and conn.execute("SELECT 1 FROM result r JOIN event e ON e.id = r.event WHERE r.hash = %s "
                                       "AND e.day IS NOT DISTINCT FROM %s AND e.source <> %s",
                                       (digest, day, source)).fetchone():
                continue
            rows.append((eid, s.get("player") or "", s.get("faction") or "", list(s.get("detachments") or []),
                         s.get("disposition") or "", int(s.get("wins") or 0), int(s.get("losses") or 0),
                         int(s.get("draws") or 0), s.get("title") or "", text or None, digest))
            kept.append(s)
        if not rows:
            return 0
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO result (event, player, faction, detachments, disposition, wins, losses, "
                            "draws, title, list, hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                            "RETURNING id", rows, returning=True)
            ids = []
            while True:
                ids.append(cur.fetchone()[0])
                if not cur.nextset():
                    break
            entries, units = [], []
            for rid, s in zip(ids, kept):
                for view in sources.views_of(s, cats):
                    e = sources.entry(s, cats[view])
                    entries.append((rid, view, e.detachments, e.disposition, e.points))
                    units += [(rid, view, name, n) for name, n in e.units.items()]
            if entries:
                cur.executemany("INSERT INTO entry (result, view, detachments, disposition, points) "
                                "VALUES (%s, %s, %s, %s, %s)", entries)
            if units:
                cur.executemany("INSERT INTO entry_unit (result, view, datasheet, copies) VALUES (%s, %s, %s, %s)",
                                units)
        return len(rows)

    def add_pasted(self, view: str, cat: Catalogue, e: EventList, conn=None) -> int:
        """A list the user pasted, of the view: its result's id."""
        conn = conn or self.conn
        with conn.transaction():
            eid = conn.execute("INSERT INTO event (source, key, name, day, complete) VALUES (%s, %s, %s, %s, true) "
                               "RETURNING id", (PASTED, uuid.uuid4().hex, e.event, _day(e.date))).fetchone()[0]
            rid = conn.execute("INSERT INTO result (event, player, faction, detachments, disposition, wins, losses, "
                               "draws, title, list, hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                               "RETURNING id", (eid, e.player, cat.name, e.detachments, e.disposition, e.wins,
                                                e.losses, e.draws, e.title, e.text or None,
                                                sources.text_key(e.text) if e.text else None)).fetchone()[0]
            conn.execute("INSERT INTO entry (result, view, detachments, disposition, points) VALUES "
                         "(%s, %s, %s, %s, %s)", (rid, view, e.detachments, e.disposition, e.points))
            for name, n in e.units.items():
                conn.execute("INSERT INTO entry_unit (result, view, datasheet, copies) VALUES (%s, %s, %s, %s)",
                             (rid, view, name, n))
        return rid

    def migrate_pasted(self, conn, cats: dict[str, Catalogue]) -> int:
        """The lists pasted before the database (user_data/meta/<view>.json), once: how many."""
        if self.state(conn, PASTED).get("migrated"):
            return 0
        store, n = MetaStore(self.folder), 0
        for view, cat in cats.items():
            if (self.folder / _file_name(view)).exists():
                for e in store.lists(view):
                    self.add_pasted(view, cat, e, conn)
                    n += 1
        self.set_state(conn, PASTED, {"migrated": True})
        return n

    # ---------------- the analysis ----------------
    @staticmethod
    def _args(view: str, since: str | None, until: str | None = None) -> dict:
        return {"view": view, "since": since, "until": until}

    def sample(self, view: str, since: str | None = None, until: str | None = None) -> metric.Sample:
        """The view's results as a whole."""
        n, games, score = self.conn.execute(
            f"SELECT count(*), coalesce(sum(wins + losses + draws), 0), "
            f"coalesce(sum(wins + 0.5::float8 * draws), 0) FROM ({BASE}) b", self._args(view, since, until)).fetchone()
        p = score / games if games else 0.0
        return metric.Sample(n, games, p, metric.Z95 * (p * (1 - p) / games) ** 0.5 if games else 1.0)

    def standings(self, view: str, kind: str, since: str | None = None, until: str | None = None,
                  dp: dict[str, int] | None = None, top: int = 5) -> list[metric.Standing]:
        """The view's detachments, dispositions or units, the most successful first; or ("combinations") its
        `top` most played combinations of detachments worth metric.ARMY_DP Detachment Points (dp)."""
        says, choices = KINDS[kind]
        rows = self.conn.execute(STANDINGS.format(base=BASE, says=says, choices=choices),
                                 self._args(view, since, until)).fetchall()
        out = []
        for name, lists, weight, games, score, played, copies, every, all_games, all_score in rows:
            p0 = all_score / all_games if all_games else 0.0
            s = metric.totals(name, lists, weight, games, score, played, every, p0)
            s.copies = copies or 1.0
            out.append(s)
        if kind == "combinations":
            dp = dp or {}
            out = [s for s in out if all(d in dp for d in s.name.split(" + "))
                   and sum(dp[d] for d in s.name.split(" + ")) == metric.ARMY_DP]
            return sorted(out, key=lambda s: (-s.lists, -s.success, s.name))[:top]
        return sorted(out, key=lambda s: (-s.success, -s.lists, s.name))

    def lists(self, view: str, since: str | None = None) -> list[EventList]:
        """The view's lists (those published, those pasted), the latest first."""
        rows = self.conn.execute(
            """SELECT r.id, en.detachments, coalesce((SELECT jsonb_object_agg(u.datasheet, u.copies) FROM entry_unit u
                      WHERE u.view = en.view AND u.result = r.id), '{}'::jsonb),
                      r.wins, r.losses, r.draws, en.disposition, en.points, ev.name, r.player, ev.day,
                      coalesce(r.list, ''), ev.source, ev.url, r.title
               FROM entry en JOIN result r ON r.id = en.result JOIN event ev ON ev.id = r.event
               WHERE en.view = %(view)s AND (r.list IS NOT NULL OR ev.source = 'pasted')
                 AND (%(since)s::date IS NULL OR ev.day IS NULL OR ev.day >= %(since)s::date)
               ORDER BY ev.day DESC NULLS LAST, r.id""", self._args(view, since)).fetchall()
        return [EventList(list(dets), dict(units), w, lo, d, disp, pts, name, player, day.isoformat() if day else "",
                          text, "" if src == PASTED else src, url, title, rid)
                for rid, dets, units, w, lo, d, disp, pts, name, player, day, text, src, url, title in rows]

    def factions(self, since: str | None = None) -> list[FactionStanding]:
        """Every faction view among all the results of the period (a result may be of two views: a chapter's
        and the Space Marines'), the most played first."""
        args = self._args("", since)
        where = "(%(since)s::date IS NULL OR ev.day IS NULL OR ev.day >= %(since)s::date)"
        total = self.conn.execute(f"SELECT count(*) FROM result r JOIN event ev ON ev.id = r.event WHERE {where}",
                                  args).fetchone()[0]
        rows = self.conn.execute(
            f"""SELECT en.view, count(*), count(r.list), sum(r.wins + r.losses + r.draws),
                       sum(r.wins + 0.5::float8 * r.draws)
                FROM entry en JOIN result r ON r.id = en.result JOIN event ev ON ev.id = r.event WHERE {where}
                GROUP BY en.view""", args).fetchall()
        out = []
        for view, n, lists, games, score in rows:
            p = score / games if games else 0.0
            out.append(FactionStanding(view, n, lists, n / total if total else 0.0,
                                       metric.Sample(n, games, p, metric.Z95 * (p * (1 - p) / games) ** 0.5
                                                     if games else 1.0)))
        return sorted(out, key=lambda f: (-f.results, f.view))

    def months(self, view: str, top: int = 3) -> list[Month]:
        """The view's results month by month, with the pick rate of its `top` most played detachments."""
        rows = self.conn.execute(
            """SELECT to_char(ev.day, 'YYYY-MM'), count(*), count(r.list)
                FROM entry en JOIN result r ON r.id = en.result JOIN event ev ON ev.id = r.event
                WHERE en.view = %(view)s AND ev.day IS NOT NULL GROUP BY 1 ORDER BY 1""",
            self._args(view, None)).fetchall()
        picked = sorted(self.standings(view, "detachments"), key=lambda s: -s.lists)[:top]
        out = []
        for month, _n, lists in rows:
            y, m = int(month[:4]), int(month[5:])
            since, until = f"{month}-01", f"{y + m // 12}-{m % 12 + 1:02d}-01"
            got = {s.name: s.popularity for s in self.standings(view, "detachments", since, until)}
            out.append(Month(month, self.sample(view, since, until), lists,
                             {s.name: got.get(s.name, 0.0) for s in picked}))
        return out

    def status(self, labels: dict[str, str] | None = None) -> str:
        """What the database holds: results, lists, events by source (labels: their names), when last
        updated."""
        n, lists = self.conn.execute("SELECT count(*), count(list) FROM result").fetchone()
        by = dict(self.conn.execute("SELECT source, count(*) FROM event GROUP BY source").fetchall())
        last = self.conn.execute("SELECT max(updated) FROM source WHERE name <> %s", (PASTED,)).fetchone()[0]
        labels = labels or {}
        parts = [f"{_count(n, 'result')}, {lists:,} with their list"] + [
            f"{labels.get(src, src)}: {_count(k, 'event')}" for src, k in sorted(by.items()) if src != PASTED]
        return "  ·  ".join(parts) + (f"  ·  updated {last:%Y-%m-%d %H:%M}" if last else "")
