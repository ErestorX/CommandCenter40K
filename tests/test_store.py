import json
import tempfile
import unittest
from pathlib import Path

from uwur.api import ArmyList, Engine, UnitSpec

from command_center import config
from command_center.lists.store import (SavedList, add_from_link, link_problem, load_list, refetch, save_list,
                                        unit_labels)

ENGINE = Engine()


class FakeEngine:
    """Engine.load_newrecruit without NewRecruit: the list it gives, and the links it was asked for."""

    def __init__(self, army: ArmyList):
        self.army, self.asked = army, []

    def load_newrecruit(self, link):
        self.asked.append(link)
        return self.army


def boyz() -> ArmyList:
    return ArmyList("orks", ["War Horde"], [UnitSpec("Boyz"), UnitSpec("Boyz"), UnitSpec("Warboss")],
                    name="Waaagh", force_disposition="Purge the Foe")


class DemoListsTest(unittest.TestCase):
    def test_the_demonstration_lists_are_uwur_lists(self):
        for name, points, disposition in (("DemOrks", 885, "Take and Hold"), ("TestMarines", 645, "Priority Assets")):
            army = load_list(config.LISTS_DIR / f"{name}.json")
            self.assertEqual(army.title, name)
            self.assertEqual(army.force_disposition, disposition)
            report = ENGINE.validate(army.spec)
            self.assertEqual(report.warnings, [])
            self.assertEqual(report.points, points)
            for spec in army.units:
                self.assertEqual(ENGINE.build(army.spec.side(spec)).notes, [], spec.name)

    def test_a_leader_is_in_its_bodyguard_unit(self):
        army = load_list(config.LISTS_DIR / "DemOrks.json")
        self.assertIn("Beastboss + Beast Snagga Boyz", army.labels)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_labels_tell_units_apart(self):
        self.assertEqual(unit_labels(boyz().units), ["Boyz #1", "Boyz #2", "Warboss"])

    def test_saved_and_loaded(self):
        saved = save_list(boyz(), self.dir / "Mine.json", "https://www.newrecruit.eu/app/list/AbCd1")
        back = load_list(saved.path)
        self.assertEqual(back.spec, boyz())
        self.assertEqual((back.name, back.title, back.source), ("Mine", "Waaagh", saved.source))
        self.assertEqual(back.side(2).unit.datasheet, "Warboss")
        self.assertEqual(back.side(2).detachments, ["War Horde"])

    def test_files_it_cannot_read(self):
        bad = self.dir / "bad.json"
        for text in ("not json", "[1, 2]", json.dumps({"format": 99, "army": {"view": "orks"}})):
            bad.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_list(bad)

    def test_link_problems(self):
        self.assertIsNone(link_problem("https://www.newrecruit.eu/app/list/AwCnh"))
        self.assertIsNone(link_problem("AwCnh"))
        self.assertIn("first", link_problem("  "))
        self.assertIn("isn't", link_problem("https://example.com/my list"))

    def test_added_from_a_link(self):
        engine = FakeEngine(boyz())
        link = "https://www.newrecruit.eu/app/list/AbCd1"
        saved = add_from_link(engine, link, "My Orks.json", self.dir)
        self.assertEqual(saved.path, self.dir / "My Orks.json")
        self.assertEqual(engine.asked, [link])
        self.assertEqual(load_list(saved.path).source, link)
        with self.assertRaisesRegex(ValueError, "already a list"):
            add_from_link(engine, link, "my orks", self.dir)
        (self.dir / "Old.txt").write_text("a text export", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already a list"):
            add_from_link(engine, link, "Old", self.dir)
        with self.assertRaisesRegex(ValueError, "link"):
            add_from_link(engine, "nope nope", "Other", self.dir)
        self.assertEqual(len(engine.asked), 1)
        with self.assertRaisesRegex(ValueError, "No unit"):
            add_from_link(FakeEngine(ArmyList("orks")), link, "Empty", self.dir)
        self.assertFalse((self.dir / "Empty.json").exists())

    def test_fetched_again(self):
        saved = save_list(boyz(), self.dir / "Mine.json", "https://www.newrecruit.eu/app/list/AbCd1")
        changed = boyz()
        changed.units.append(UnitSpec("Weirdboy"))
        again = refetch(FakeEngine(changed), saved)
        self.assertEqual(load_list(saved.path).units[-1].datasheet, "Weirdboy")
        self.assertEqual(again.labels[-1], "Weirdboy")
        with self.assertRaises(ValueError):
            refetch(FakeEngine(changed), SavedList(self.dir / "x.json", boyz()))


if __name__ == "__main__":
    unittest.main()
