import unittest

from command_center.analysis.turn_card import as_text, sentence, turn_card


def part(attacks, answers=(), results=None, cp=0, enemy_cp=0):
    return {"attacks": list(attacks), "answers": list(answers), "cp": cp, "enemy_cp": enemy_cp,
            "results": results or {}, "there": {}}


def attack(attacker, target, phase="shooting", strats=(), cp=0, alone=0.3):
    return {"attacker": attacker, "phase": phase, "target": target, "strats": list(strats), "cp": cp,
            "test": "Both · Nothing selected", "alone": alone}


def target(unit, value, status="Answered", p=0.0):
    return {"unit": unit, "value": value, "status": status, "p": p}


REPORT = {
    "yours": {
        "targets": [target("Boyz", 300), target("Warboss", 100), target("Deff Dread", 200, "Unanswered")],
        "attackers": [{"unit": "Intercessors", "value": 250}, {"unit": "Captain", "value": 150},
                      {"unit": "Hellblasters", "value": 200}, {"unit": "Scouts", "value": 50}],
        "swings": [part([attack("Intercessors", "Boyz", alone=0.2),
                         attack("Captain", "Warboss", "fight", ["Honour the Chapter"], 1, 0.6),
                         attack("Hellblasters", "Boyz", alone=0.4)],
                        [{"target": "Warboss", "phase": "fight", "strats": ["Orks Is Never Beaten"], "against": None}],
                        {"Boyz": {"share": 0.6, "p": 0.3}, "Warboss": {"share": 0.7, "p": 0.55}}, cp=1, enemy_cp=2),
                   part([attack("Intercessors", "Boyz")], results={"Boyz": {"share": 0.5, "p": 0.4}}, cp=0)],
        "removed": 360,
    },
    "theirs": {
        "targets": [target("Intercessors", 250, p=0.8), target("Captain", 150, p=0.2),
                    target("Hellblasters", 200), target("Scouts", 50)],
        "attackers": [],
        "swings": [part([attack("Boyz", "Intercessors", "fight", alone=0.7),
                         attack("Deff Dread", "Intercessors", "fight", alone=0.4)]), part([])],
        "removed": 260,
    },
}


class TurnCardTest(unittest.TestCase):
    def test_orders(self):
        card = turn_card(REPORT)
        first = card.swings[0]
        # the shooting first, the most valuable target first, its attackers the strongest first; then the charges
        self.assertEqual([(o.n, o.unit, o.target, o.phase) for o in first.orders],
                         [(1, "Hellblasters", "Boyz", "shooting"), (2, "Intercessors", "Boyz", "shooting"),
                          (3, "Captain", "Warboss", "fight")])
        self.assertEqual(first.idle, ["Scouts"])
        self.assertEqual(first.strikes[1].answers, ["Orks Is Never Beaten"])
        self.assertEqual((first.strikes[0].share, first.strikes[0].p), (0.6, 0.3))
        self.assertEqual(card.swings[1].idle, ["Hellblasters", "Captain", "Scouts"])
        self.assertAlmostEqual(card.removed, 360 / 600)
        self.assertAlmostEqual(card.lost, 260 / 650)
        self.assertEqual([(d.unit, d.by) for d in card.dangers], [("Intercessors", "Boyz")])
        self.assertEqual(card.gaps, ["Deff Dread"])

    def test_words(self):
        card = turn_card(REPORT)
        s = sentence(card)
        self.assertTrue(s.startswith("Your plan: shoot Boyz with Hellblasters and Intercessors, then charge "
                                     "Warboss with Captain."), s)
        self.assertIn("You remove 60% of their army, they remove 40% of yours.", s)
        self.assertIn("their Boyz destroys your Intercessors 80% of the time", s)
        self.assertIn("nothing of yours deals with their Deff Dread", s)
        self.assertNotIn("Watch out", sentence(card, whole=False))
        self.assertIn("[Boyz]", sentence(card, lambda u, side: f"[{u}]"))
        crowd = {**REPORT, "yours": {**REPORT["yours"], "swings": [
            part([attack(f"Squad {i}", "Boyz") for i in range(5)]), part([])]}}
        self.assertIn("shoot Boyz with Squad 0, Squad 1, Squad 2 and 2 more.", sentence(turn_card(crowd)))
        text = as_text(card, "A against B")
        self.assertTrue(text.startswith("A against B\n"))
        self.assertIn("3. Charge Warboss with Captain — Honour the Chapter (1 CP)", text)
        self.assertIn("they may answer with Orks Is Never Beaten", text)
        self.assertIn("Nothing to do: Scouts", text)
        self.assertIn("Intercessors: destroyed 80%, mostly by Boyz", text)

    def test_no_attack(self):
        report = {"yours": {**REPORT["yours"], "swings": [part([]), part([])]}, "theirs": REPORT["theirs"]}
        card = turn_card(report)
        self.assertTrue(sentence(card).startswith("Your plan: no attack worth making."))
        self.assertIn("Nothing worth attacking.", as_text(card))


if __name__ == "__main__":
    unittest.main()
