"""The meta database (command_center.meta.db) on a real PostgreSQL (tests/meta_server.py): events stored and
replaced, the analysis in SQL against the metric's Python on the same results, pasted lists, the
tournament stats and the months; the update (command_center.meta.update) with a source of its own, and
the two sources' with their sites mocked."""
import datetime
import json
import unittest
from unittest import mock

from command_center.meta import grimstat, metric, mhq, sources, update
from command_center.meta.lists import Catalogue, EventList, MetaStore
from tests.meta_server import meta_db
from tests.test_meta import CAT, CORPUS, LISTS, RESULTS, mhq_index, mhq_results

ORKS = Catalogue("Orks", ["Boyz", "Warboss"], ["War Horde"], ["Take and Hold"], {"War Horde": 3})
CATS = {"space_marines/_space_marines": CAT, "orks": ORKS}
VIEW = "space_marines/_space_marines"


def standing(faction, record, dets=(), disp="Take and Hold", text=""):
    w, lo, d = record
    out = {"faction": faction, "detachments": list(dets), "disposition": disp, "wins": w, "losses": lo, "draws": d}
    if text:
        out["text"] = text
    return out


def event(name, day, *standings):
    return {"name": name, "date": day, "url": f"https://example.org/{name}", "rounds": 3, "players": len(standings),
            "standings": list(standings)}


EVENTS = [event("a", "2026-10-03", standing("Space Marines (Astartes)", (3, 0, 0), ["Gladius Task Force"], text=CORPUS),
                standing("Space Marines (Astartes)", (2, 1, 0), ["Stormlance Task Force"]),
                standing("Space Marines (Astartes)", (1, 2, 0)), standing("Orks", (0, 3, 0), ["War Horde"])),
          event("b", "2026-11-07", standing("Space Marines (Astartes)", (3, 0, 0), ["Gladius Task Force"]),
                standing("Space Marines (Astartes)", (1, 2, 0), ["Firestorm Assault Force"], "Purge the Foe"),
                standing("Space Marines (Astartes)", (0, 3, 0)), standing("Orks", (2, 1, 0)))]


class MetaDBTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = meta_db()
        with cls.db.connect() as c:
            for e in EVENTS:
                cls.db.put_event(c, "test", e["url"], e, True, CATS)

    @classmethod
    def tearDownClass(cls):
        cls.db.drop()

    def python(self) -> list[EventList]:
        """The same results as EventLists, for the metric's Python."""
        out = []
        for e in EVENTS:
            for s in e["standings"]:
                if sources.matches(s["faction"], s.get("text", ""), CAT.name):
                    x = sources.entry(s, CAT)
                    out.append(EventList(x.detachments, x.units, s["wins"], s["losses"], s["draws"], x.disposition))
        return out

    def test_the_sql_says_what_the_python_does(self):
        lists = self.python()
        self.assertEqual(self.db.sample(VIEW).lists, len(lists))
        self.assertAlmostEqual(self.db.sample(VIEW).win_rate, metric.win_rate(lists))
        for kind, python in (("detachments", metric.detachments), ("dispositions", metric.dispositions),
                             ("units", metric.units)):
            got = {s.name: s for s in self.db.standings(VIEW, kind)}
            want = {s.name: s for s in python(lists)}
            self.assertEqual(set(got), set(want), kind)
            for name, s in want.items():
                for field in ("lists", "popularity", "win_rate", "smoothed", "success", "copies"):
                    self.assertAlmostEqual(getattr(got[name], field), getattr(s, field), msg=f"{kind} {name} {field}")
        combos = self.db.standings(VIEW, "combinations", dp=CAT.dp)
        self.assertEqual([s.name for s in combos], [s.name for s in metric.combinations(lists, CAT.dp)])

    def test_a_period(self):
        self.assertEqual(self.db.sample(VIEW, since="2026-11-01").lists, 3)
        self.assertEqual(self.db.sample(VIEW, "2026-10-01", "2026-11-01").lists, 3)

    def test_lists_and_factions(self):
        (only,) = self.db.lists(VIEW)
        self.assertEqual((only.event, only.date, only.record, only.source, only.points), ("a", "2026-10-03", "3-0-0",
                                                                                         "test", 2000))
        self.assertEqual(only.units["Librarian"], 1)
        by = {f.view: f for f in self.db.factions()}
        self.assertEqual((by[VIEW].results, by["orks"].results, by[VIEW].lists), (6, 2, 1))
        self.assertAlmostEqual(by["orks"].share, 2 / 8)
        self.assertAlmostEqual(by["orks"].sample.win_rate, 2 / 6)

    def test_months(self):
        months = self.db.months(VIEW)
        self.assertEqual([m.month for m in months], ["2026-10", "2026-11"])
        self.assertEqual([m.sample.lists for m in months], [3, 3])
        self.assertIn("Gladius Task Force", months[0].detachments)

    def test_an_event_stored_again_replaces_it(self):
        db = meta_db()
        self.addCleanup(db.drop)
        with db.connect() as c:
            db.put_event(c, "test", "a", EVENTS[0], False, CATS)
            self.assertIs(db.event_read(c, "test", "a"), False)
            db.put_event(c, "test", "a", EVENTS[0], True, CATS)
            self.assertIs(db.event_read(c, "test", "a"), True)
            self.assertEqual(c.execute("SELECT count(*) FROM result").fetchone()[0], 4)
            self.assertEqual(db.put_event(c, "other", "x", EVENTS[0], True, CATS), 3)    # its list: another source's

    def test_pasted_lists(self):
        db = meta_db()
        self.addCleanup(db.drop)
        rid = db.add_pasted("orks", ORKS, EventList(["War Horde"], {"Boyz": 2}, 4, 1, player="Hugo", date="soon"))
        (e,) = db.lists("orks")
        self.assertEqual((e.id, e.player, e.source, e.units, e.date), (rid, "Hugo", "", {"Boyz": 2}, ""))
        self.assertEqual(db.sample("orks", since="2026-12-01").lists, 1)             # no day: in every period


class UpdateTest(unittest.TestCase):
    def test_created_then_updated(self):
        db = meta_db()
        self.addCleanup(db.drop)
        MetaStore(db.folder).add("orks", EventList(["War Horde"], {"Boyz": 2}, 4, 1, player="Pasted"))
        calls = []

        class Source:
            LABEL, UNIT = "Test", "month"

            @staticmethod
            def update(db_, conn, cats, progress):
                calls.append(sorted(cats))
                with conn.transaction():
                    db_.put_event(conn, "test", "m", grimstat.merge(RESULTS, LISTS)[0], True, cats)
                return 1

        class Broken:
            LABEL, UNIT = "Down", "event"

            @staticmethod
            def update(*_):
                raise RuntimeError("no network")
        report = update.update(db, lambda: CATS, sources=[Source, Broken])
        self.assertEqual(report, ["1 list you pasted taken in", "Test: 1 month read", "Down: failed (no network)"])
        self.assertEqual(calls, [sorted(CATS)])
        self.assertEqual([e.player for e in db.lists("orks")], ["Pasted"])
        self.assertEqual(db.sample(VIEW).lists, 2)
        report = update.update(db, lambda: CATS, sources=[Source])
        self.assertEqual(report, ["Test: 1 month read"])                      # pasted lists: taken in once
        self.assertIn("Test: 1 event", db.status({"test": "Test"}))
        self.assertEqual(json.loads(json.dumps(db.state(db.conn, "pasted"))), {"migrated": True})


class SourcesTest(unittest.TestCase):
    """The two sources' updates, their sites mocked."""

    def setUp(self):
        self.db = meta_db()
        self.addCleanup(self.db.drop)

    def test_grimstat_reads_what_it_lacks(self):
        index = {"files": [{"name": "lists-2026-10.json", "month": "2026-10", "lists": 1},
                           {"name": "lists-2026-11.json", "month": "2026-11", "lists": 1},
                           {"name": "lists-2026-12.json", "month": "2026-12", "lists": 1}]}
        asked = []

        def get(url):
            name = url.rsplit("/", 1)[1]
            asked.append(name)
            data = index if name == "index.json" else RESULTS if name.startswith("results") else LISTS
            return json.dumps(data).encode("utf-8")
        with self.db.connect() as c, mock.patch.object(sources, "get", get), mock.patch.object(grimstat, "RECENT", 1):
            c.autocommit = True
            self.assertEqual(grimstat.update(self.db, c, CATS), 3)
            asked.clear()
            self.assertEqual(grimstat.update(self.db, c, CATS), 1)            # the last month only
        self.assertEqual(asked, ["index.json", "results-2026-12.json", "lists-2026-12.json"])
        self.assertEqual(self.db.sample(VIEW).lists, 2)                       # one event (the same each month)
        self.assertEqual([e.title for e in self.db.lists(VIEW)], ["trajan"])

    def test_miniheadquarters_reads_each_event_once(self):
        index = {1: mhq_index("big-open-2026-11-07", "incursion-1000-points-2026-11-01", "no-results-2026-11-02"),
                 2: mhq_index("old-gt-2026-01-10")}
        asked = []

        def page(url):
            asked.append(url)
            if "page=" in url:
                return index.get(int(url.split("page=")[1].split("&")[0]), "")
            if url.endswith("results/big-open-2026-11-07"):
                return mhq_results(("Hugo", "Imperium - Adeptus Astartes", "WWD"))
            return ""
        today = mock.Mock(today=lambda: datetime.date(2026, 11, 20))         # no-results-2026-11-02: recent
        with self.db.connect() as c, mock.patch.object(mhq, "_page", page), mock.patch.object(mhq, "date", today):
            c.autocommit = True
            self.assertEqual(mhq.update(self.db, c, CATS, since="2026-06-01"), 3)
            self.assertFalse(any("incursion" in u for u in asked if "page=" not in u))   # not 2000 points: not read
            asked.clear()
            self.assertEqual(mhq.update(self.db, c, CATS, since="2026-06-01"), 1)   # without results, recent
        self.assertEqual([u for u in asked if "page=" not in u], [mhq.SITE + "results/no-results-2026-11-02"])
        self.assertEqual([(e.player, e.record) for e in self.db.lists(VIEW)], [])        # no list published
        self.assertEqual(self.db.sample(VIEW).lists, 1)
        self.assertIn("MiniHeadQuarters: 3 events", self.db.status({mhq.NAME: mhq.LABEL}))


if __name__ == "__main__":
    unittest.main()
