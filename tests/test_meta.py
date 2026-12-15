"""The meta analysis (command_center.meta), without Qt: reading a pasted list, the success metric, the
archetypes and the store."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from command_center.meta import archetypes, metric
from command_center.meta.lists import Catalogue, EventList, MetaStore
from command_center.meta.reader import read_list

CAT = Catalogue("Space Marines", ["Captain", "Librarian", "Intercessor Squad", "Redemptor Dreadnought", "Scout Squad",
                                  "Hellblaster Squad", "Infernus Squad", "Terminator Squad"],
                ["Gladius Task Force", "Firestorm Assault Force", "Stormlance Task Force"],
                ["Take and Hold", "Purge the Foe", "Disruption"],
                {"Gladius Task Force": 3, "Firestorm Assault Force": 2, "Stormlance Task Force": 1})

GW_APP = """Hugo's Gladius (1990 Points)

Space Marines
Strike Force (2000 Points)
Gladius Task Force
Take and Hold

CHARACTERS

Captain (80 Points)
  • Warlord
  • 1x Bolt pistol
  • Enhancement: Artificer Armour

BATTLELINE

Intercessor Squad (160 Points)
  • 9x Intercessor

Intercessor Squad (80 Points)
  • 5x Intercessor

OTHER DATASHEETS

Redemptor Dreadnought (210 Points)
Made Up Unit (100 Points)

Exported with App Version: v1.2
"""

NEW_RECRUIT = """Space Marines - Ultramarines - Hugo - [2000 pts]

# ++ Matched Play ++ [2000 pts, 3 Detachment Points]
## Configuration
Battle Size: Strike Force (2000 Point limit)
Detachment [3 Detachment Points]: Firestorm Assault Force [2 Detachment Points], Stormlance Task Force [1 Detachment Points]
Force Disposition: Purge the Foe

## Character [65 pts]
Librarian [65 pts]: Force weapon, Warlord
  • Leading: Hellblaster Squads[1]

## Infantry [300 pts]
2x Hellblaster Squads [230 pts]
• 1x Hellblaster Sergeant: Bolt pistol
Scout Squad - 70pts
"""


def entry(det, units, w, lo, d=0, disposition="", **kw) -> EventList:
    return EventList([det], units, w, lo, d, disposition, **kw)


class ReaderTest(unittest.TestCase):
    def test_the_gw_apps_text(self):
        r = read_list(GW_APP, CAT)
        self.assertEqual(r.detachments, ["Gladius Task Force"])
        self.assertEqual(r.disposition, "Take and Hold")
        self.assertEqual(r.units, {"Captain": 1, "Intercessor Squad": 2, "Redemptor Dreadnought": 1})
        self.assertEqual(r.points, 1990)                                  # the first total line
        self.assertEqual(r.unknown, ["Made Up Unit"])                     # shown, left out

    def test_new_recruits_text_with_two_detachments(self):
        r = read_list(NEW_RECRUIT, CAT)
        self.assertEqual(r.detachments, ["Firestorm Assault Force", "Stormlance Task Force"])
        self.assertEqual(r.disposition, "Purge the Foe")
        self.assertEqual(r.units, {"Librarian": 1, "Hellblaster Squad": 2, "Scout Squad": 1})   # counts, plurals
        self.assertEqual(r.points, 2000)
        self.assertEqual(r.unknown, [])                                     # the headings are no units

    def test_nothing_to_read(self):
        r = read_list("", CAT)
        self.assertEqual((r.detachments, r.disposition, r.units, r.points), ([], "", {}, 0))


class MetricTest(unittest.TestCase):
    def setUp(self):
        self.lists = [entry("Gladius Task Force", {"Captain": 1}, 4, 1),
                      entry("Gladius Task Force", {"Captain": 1, "Scout Squad": 2}, 3, 2),
                      entry("Gladius Task Force", {"Librarian": 1}, 2, 3),
                      entry("Stormlance Task Force", {"Captain": 1}, 5, 0, disposition="Disruption"),
                      entry("Firestorm Assault Force", {"Librarian": 1}, 1, 3, 1)]

    def test_the_sample(self):
        s = metric.sample(self.lists)
        self.assertEqual((s.lists, s.games), (5, 25))
        self.assertAlmostEqual(s.win_rate, 15.5 / 25)                      # a draw counts half
        self.assertFalse(s.relevant)
        self.assertGreater(s.margin, 0.15)

    def test_unsmoothed_success_is_the_share_of_the_factions_wins(self):
        with mock.patch.object(metric, "SMOOTHING", 0):
            rows = {s.name: s for s in metric.detachments(self.lists)}
        total = sum(e.score for e in self.lists)
        self.assertAlmostEqual(rows["Gladius Task Force"].success, 9 / total)       # every list played 5 games
        self.assertAlmostEqual(sum(r.success for r in rows.values()), 1.0)

    def test_smoothing_pulls_few_games_towards_the_factions_rate(self):
        rows = {s.name: s for s in metric.detachments(self.lists)}
        p0 = metric.win_rate(self.lists)
        storm = rows["Stormlance Task Force"]                                # 5-0, once
        self.assertEqual(storm.win_rate, 1.0)
        self.assertTrue(p0 < storm.smoothed < 1.0)
        self.assertAlmostEqual(storm.smoothed, (5 + metric.SMOOTHING * p0) / (5 + metric.SMOOTHING))
        self.assertTrue(storm.few)

    def test_popularity_counts_who_chose_it_whatever_they_scored(self):
        rows = {s.name: s for s in metric.detachments(self.lists)}
        self.assertAlmostEqual(rows["Gladius Task Force"].popularity, 3 / 5)
        self.assertEqual(next(iter(rows)), "Gladius Task Force")            # played most, at the faction's rate
        lone = [entry("Gladius Task Force", {}, 0, 5) for _ in range(4)] + [entry("Stormlance Task Force", {}, 5, 0)]
        ranked = [s.name for s in metric.detachments(lone)]
        self.assertEqual(ranked[0], "Stormlance Task Force")                # wins it all: earns every win

    def test_a_list_with_two_detachments_counts_for_both(self):
        lists = self.lists + [EventList(["Gladius Task Force", "Stormlance Task Force"], {}, 3, 2)]
        rows = {s.name: s for s in metric.detachments(lists)}
        self.assertEqual((rows["Gladius Task Force"].lists, rows["Stormlance Task Force"].lists), (4, 2))
        self.assertEqual(lists[-1].detachment, "Gladius Task Force + Stormlance Task Force")

    def test_the_most_played_combinations_of_3_dp(self):
        both = ["Firestorm Assault Force", "Stormlance Task Force"]
        lists = [EventList(["Gladius Task Force"], {}, 3, 2), EventList(list(reversed(both)), {}, 4, 1),
                 EventList(both, {}, 2, 3), EventList(["Stormlance Task Force"], {}, 5, 0),       # 1 DP: not 3
                 EventList(["Made Up Force"], {}, 5, 0)]                                         # DP unknown
        rows = metric.combinations(lists, CAT.dp)
        self.assertEqual([(s.name, s.lists) for s in rows], [("Firestorm Assault Force + Stormlance Task Force", 2),
                                                            ("Gladius Task Force", 1)])
        self.assertAlmostEqual(rows[0].popularity, 2 / 5)                   # of every list
        self.assertEqual(len(metric.combinations(lists * 3, CAT.dp, top=1)), 1)

    def test_units_and_dispositions(self):
        units = {s.name: s for s in metric.units(self.lists)}
        self.assertEqual(units["Captain"].lists, 3)
        self.assertAlmostEqual(units["Scout Squad"].copies, 2.0)
        self.assertEqual([s.name for s in metric.dispositions(self.lists)], ["Disruption"])   # none: not ranked


class ArchetypesTest(unittest.TestCase):
    def lists(self):
        gladius = {"Captain": 1, "Intercessor Squad": 2, "Redemptor Dreadnought": 1}
        storm = {"Librarian": 1, "Scout Squad": 3, "Terminator Squad": 1}
        out = [entry("Gladius Task Force", dict(gladius, **extra), w, 5 - w, disposition="Take and Hold", points=2000,
                     player=f"G{i}") for i, (w, extra) in enumerate([(4, {}), (3, {"Scout Squad": 1}), (4, {}),
                                                                      (3, {"Infernus Squad": 1})])]
        out += [entry("Stormlance Task Force", dict(storm), w, 5 - w, disposition="Disruption", player=f"S{i}")
                for i, w in enumerate([5, 4, 4])]
        out += [entry("Gladius Task Force", {"Hellblaster Squad": 3, "Librarian": 1}, 1, 4, player="odd one")]
        return out

    def test_groups_by_detachment_and_units(self):
        found = archetypes.groups(self.lists())
        self.assertEqual(sorted(len(g) for g in found), [1, 3, 4])           # the odd Gladius list on its own

    def test_the_two_most_successful(self):
        lists = self.lists()
        top = archetypes.archetypes(lists)
        self.assertEqual([a.detachment for a in top], ["Gladius Task Force", "Stormlance Task Force"])
        gladius = top[0]
        self.assertEqual(gladius.core, {"Captain": 1, "Intercessor Squad": 2, "Redemptor Dreadnought": 1})
        self.assertEqual(gladius.flex, {"Scout Squad": 1, "Infernus Squad": 1})
        self.assertEqual((gladius.disposition, gladius.points, len(gladius.lists)), ("Take and Hold", 2000, 4))
        self.assertEqual(top[1].core, {"Librarian": 1, "Scout Squad": 3, "Terminator Squad": 1})
        self.assertEqual(top[1].best.player, "S0")
        self.assertGreater(gladius.standing.success, top[1].standing.success)   # more lists, as many wins each

    def test_nothing(self):
        self.assertEqual(archetypes.archetypes([]), [])


class StoreTest(unittest.TestCase):
    def test_saved_per_view(self):
        folder = Path(tempfile.mkdtemp())
        store = MetaStore(folder)
        store.add("space_marines/_space_marines", EventList(["Gladius Task Force", "Stormlance Task Force"],
                                                            {"Captain": 1}, 4, 1, player="A"))
        store.add("orks", entry("War Horde", {"Boyz": 2}, 2, 3))
        again = MetaStore(folder)
        self.assertEqual([(e.player, e.detachments) for e in again.lists("space_marines/_space_marines")],
                         [("A", ["Gladius Task Force", "Stormlance Task Force"])])
        self.assertEqual(again.lists("orks")[0].units, {"Boyz": 2})
        again.remove("orks", 0)
        self.assertEqual(MetaStore(folder).lists("orks"), [])
        self.assertEqual(MetaStore(folder).lists("necrons"), [])             # nothing saved: none


if __name__ == "__main__":
    unittest.main()
