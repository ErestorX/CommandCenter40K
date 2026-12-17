"""The Servitor's bridge (command_center.bridge): its HTTP guards, the discovery file, the lists, and the
live context read from the windows' thread."""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from command_center.bridge import discovery
from command_center.bridge.provider import Provider
from command_center.bridge.server import BridgeServer
from tests.test_ui_windows import fixture_context


def get(server, path, token=None, headers=None, body=None):
    """(status, body) of a GET, or of a POST of `body` (JSON)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data=data,
                                 headers={"Authorization": f"Bearer {token or server.token}", **(headers or {}),
                                          **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except HTTPError as e:
        with e:
            return e.code, json.loads(e.read())


class HeadlessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = BridgeServer(Provider(fixture_context(), "headless").routes(), "secret-token")
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def test_guards(self):
        self.assertEqual(get(self.server, "/v1/health", token="wrong")[0], 401)
        status, body = get(self.server, "/v1/health", headers={"Origin": "http://evil.example"})
        self.assertEqual((status, body["error"]["code"]), (403, "forbidden"))      # not for browsers
        self.assertEqual(get(self.server, "/v1/health", headers={"Host": "evil.example"})[0], 403)   # DNS rebinding
        status, body = get(self.server, "/v1/nothing")
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"))

    def test_health_and_context(self):
        status, body = get(self.server, "/v1/health")
        self.assertEqual((status, body["api"], body["mode"], body["pid"]), (200, 1, "headless", os.getpid()))
        for field in ("as_of", "source", "saved"):                             # the envelope
            self.assertIn(field, body)
        status, body = get(self.server, "/v1/context")
        self.assertEqual((status, body["error"]["code"]), (409, "not_live"))   # no window: nothing to look at

    def test_lists(self):
        status, body = get(self.server, "/v1/lists")
        self.assertEqual(status, 200)
        demo = {r["name"]: r for r in body["lists"]}["DemOrks"]
        self.assertEqual((demo["faction"], demo["view"], demo["demo"], demo["points"]), ("Orks", "orks", True, 900))
        status, body = get(self.server, "/v1/lists/DemOrks")
        self.assertEqual(status, 200)
        self.assertEqual(body["army"]["view"], "orks")
        self.assertEqual(len(body["report"]["units"]), len(body["army"]["units"]))
        self.assertEqual(body["report"]["points"], 900)
        status, body = get(self.server, "/v1/lists/" + quote("No Such List"))
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"))
        self.assertIn("DemOrks", body["error"]["names"])                       # what there is, to suggest


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.file = Path(tempfile.mkdtemp()) / "bridge.json"
        os.environ["CC40K_BRIDGE_FILE"] = str(self.file)
        self.addCleanup(os.environ.pop, "CC40K_BRIDGE_FILE")

    def test_written_then_cleared(self):
        discovery.write({"port": 1234, "token": "t", "pid": os.getpid(), "mode": "app"})
        data = discovery.read()
        self.assertEqual((data["api"], data["live"]["port"], data["live"]["mode"]), (1, 1234, "app"))
        self.assertIn("started_at", data["live"])
        self.assertIn("--bridge-only", data["headless"])                       # how to start it without windows
        discovery.clear(os.getpid() + 1)                                       # another process's: left as it is
        self.assertIsNotNone(discovery.read()["live"])
        discovery.clear(os.getpid())
        self.assertIsNone(discovery.read()["live"])                            # the file stays, live is null
        self.assertIn("user_data", discovery.read())

    def test_ask_the_servitor(self):
        import sys
        from unittest import mock
        from command_center.bridge import launch
        prompt = launch.context_prompt({"window": "auspex", "units": [{"name": "Boyz"}, {"name": "Intercessor Squad"}],
                                        "lists": ["DemOrks", "TestMarines"]})
        self.assertEqual(prompt, "I'm in Command Center's Armies Auspex: Boyz vs Intercessor Squad. "
                                 "Read the app context first.")
        with mock.patch.object(launch.shutil, "which", return_value=None):
            self.assertEqual(launch.launch(prompt), launch.NOT_SET_UP)         # nowhere: how to set it up
        fake = self.file.parent / "servitor.py"                                # prints the command, as `servitor` does
        fake.write_text('import sys\nprint("noise")\nprint("open-claude " + sys.argv[-1])\n', encoding="utf-8")
        (self.file.parent / launch.SERVITOR_FILE).write_text(json.dumps({"command": [sys.executable, str(fake)]}),
                                                             encoding="utf-8")
        with mock.patch.object(launch, "open_session") as opened:
            self.assertIsNone(launch.launch(prompt))
        opened.assert_called_once_with("open-claude " + prompt)                # its last line, run


class LiveTest(unittest.TestCase):
    """The bridge of the running app: what the windows show is read on the windows' thread."""

    @classmethod
    def setUpClass(cls):
        from command_center.lists.store import load_list
        from command_center.ui.app import App, application
        from command_center.ui.bridge_host import BridgeHost
        from command_center.ui.registry import Selection, discover
        from tests.helpers import FIXTURE_ARMY, FIXTURE_ENEMY
        discover()
        os.environ["CC40K_BRIDGE_FILE"] = str(Path(tempfile.mkdtemp()) / "bridge.json")
        application()
        cls.ctx = fixture_context()
        cls.ctx.settings.trials = 2_000
        cls.app = App(cls.ctx)
        cls.app.show()
        cls.host = BridgeHost(cls.app)
        cls.host.start()
        cls.selection = Selection(load_list(FIXTURE_ARMY), load_list(FIXTURE_ENEMY))
        cls.a, cls.b = (quote(str(x.path.resolve())) for x in (cls.selection.attacker, cls.selection.defender))

    @classmethod
    def tearDownClass(cls):
        cls.host.stop()
        cls.app.close()
        os.environ.pop("CC40K_BRIDGE_FILE", None)

    def ask(self, path, body=None):
        """GET (POST with a body) off the windows' thread, as the Servitor's requests come, Qt's loop running."""
        from tests.test_ui_auspex import wait_until
        got = []
        threading.Thread(target=lambda: got.append(get(self.host.server, path, body=body)), daemon=True).start()
        self.assertTrue(wait_until(lambda: bool(got), 30))
        return got[0]

    def test_context_of_the_launcher(self):
        self.assertEqual(discovery.read()["live"]["port"], self.host.server.port)
        status, body = self.ask("/v1/context")
        self.assertEqual((status, body["window"]), (200, "launcher"))
        self.assertEqual(len(body["lists"]), 2)                                # the launcher's two lists
        self.assertEqual(self.ask("/v1/health")[1]["mode"], "app")

    def test_auspex(self):
        from tests.test_ui_auspex import wait_until
        self.assertEqual(self.ask("/v1/auspex")[0], 409)                       # no Auspex open: nothing on show
        win = self.app.open_tool("auspex", self.selection)
        self.addCleanup(win.close)
        self.assertTrue(wait_until(lambda: win.last_duel is not None, 30))
        status, body = self.ask("/v1/auspex")
        self.assertEqual(status, 200)
        self.assertEqual(body["attacker"]["list"], str(self.selection.attacker.path.resolve()))   # not in lists/: its path
        self.assertEqual((body["attacker"]["index"], body["attacker"]["name"]), (win.left.index, win.left.name))
        self.assertEqual(body["phase"], "shooting")
        self.assertAlmostEqual(body["result"]["damage"], win.last_duel["result"].damage)
        self.assertTrue(body["result"]["pools"])
        self.assertFalse(body["attacker"]["side"].get("extra_effects"))       # never hand-made effects
        status, body = self.ask("/v1/context")
        self.assertEqual(body["window"], "auspex")
        self.assertEqual([u["role"] for u in body["units"]], ["attacker", "defender"])

    def test_holomap(self):
        from command_center.deploy.games import GameStore
        from tests.test_ui_auspex import wait_until
        from command_center.lists.store import load_list
        from command_center.ui.registry import Selection
        from tests.helpers import FIXTURE_ENEMY
        self.ctx._games = GameStore(Path(tempfile.mkdtemp()))
        mirror = Selection(load_list(FIXTURE_ENEMY), load_list(FIXTURE_ENEMY))    # the fixtures' layouts: Take and Hold
        a = b = quote(str(FIXTURE_ENEMY.resolve()))
        win = self.app.open_tool("holomap", mirror)
        self.addCleanup(win.close)
        self.assertTrue(wait_until(lambda: not win._arrange_timer.isActive()))
        for role in ("attacker", "defender"):
            win.side.toggle(role, next(iter(win.side.rows[role])))
        m = next(m for m in win.maps if m.layout_data)
        att = next(k for k in win.placed if k.startswith("attacker"))
        dfn = next(k for k in win.placed if k.startswith("defender"))
        m.move_token(att, 20, 22)
        m.move_token(dfn, 32, 22)
        status, body = self.ask(f"/v1/holomap/game?a={a}&b={b}")
        self.assertEqual((status, body["saved"]), (200, False))               # the open window's
        board = next(x for x in body["boards"] if x["layout_id"] == m.layout_data["id"])
        self.assertEqual(len(board["units"]), 2)
        self.assertTrue(board["objectives"])
        unit = next(u for u in board["units"] if u["role"] == "attacker")
        self.assertEqual((unit["x"], unit["y"]), (20, 22))
        self.assertEqual(unit["strength"], m.tokens[att].strength)
        lid = board["layout_id"]
        status, body = self.ask(f"/v1/holomap/relations?a={a}&b={b}&board={lid}&unit={a}:{unit['index']}")
        self.assertEqual(status, 200)
        (rel,) = body["relations"]
        self.assertEqual(rel["to"]["role"], "defender")
        self.assertLess(rel["distance"], 12)                                  # centres 12" apart, the bases between
        self.assertIn("visible", rel)
        status, _ = self.ask(f"/v1/holomap/relations?a={a}&b={b}&board=nowhere&unit={a}:0")
        self.assertEqual(status, 409)

        # the Servitor asks to place the defender elsewhere; the user accepts
        status, body = self.ask("/v1/actions/place_unit", {"a": str(FIXTURE_ENEMY.resolve()),
                                                           "b": str(FIXTURE_ENEMY.resolve()), "board": lid,
                                                           "unit": f"{FIXTURE_ENEMY.resolve()}:{int(dfn[len('defender:u'):])}",
                                                           "role": "defender", "x": 40, "y": 30, "angle": 45})
        self.assertEqual((status, body["status"]), (202, "pending"))
        self.host.prompts[body["id"]].answer(True)
        status, done = self.ask(f"/v1/actions/{body['id']}")
        self.assertEqual(done["status"], "done", done)
        t = m.tokens[dfn]
        self.assertEqual((round(t.x), round(t.y), t.angle), (40, 30, 45))

    def action(self, kind, request, accept=True):
        """POST an action, answer its prompt, and return its final state."""
        status, body = self.ask(f"/v1/actions/{kind}", request)
        self.assertEqual(status, 202, body)
        self.host.prompts[body["id"]].answer(accept)
        return self.ask(f"/v1/actions/{body['id']}")[1]

    def test_actions(self):
        a, d = (str(x.path.resolve()) for x in (self.selection.attacker, self.selection.defender))
        ask = {"attacker": {"list": a, "index": 0}, "defender": {"list": d, "index": 1},
               "conditions": {"phase": "fight", "flags": ["attacker.charged"]}}
        before = len(self.app.open_windows)
        declined = self.action("open_auspex", ask, accept=False)
        self.assertEqual(declined["status"], "declined")
        self.assertEqual(len(self.app.open_windows), before)                  # nothing done
        done = self.action("open_auspex", ask)
        self.assertEqual(done["status"], "done", done)
        win = self.app.open_windows[-1]
        self.addCleanup(win.close)
        self.assertEqual((win.left.index, win.right.index, win.phase), (0, 1, "fight"))
        self.assertIn("attacker.charged", win.left.flags())

        done = self.action("add_optimizer_test", {"list": a, "index": 0, "test": {"stratagems": ["Command Re-Roll"]}})
        self.assertEqual((done["status"], done["message"]), ("done", "Added"))
        from command_center.analysis.plan import PlanStore
        plan = PlanStore(self.ctx.test_plans_path).get(self.selection.attacker, "attacker", self.selection.attacker.labels[0])
        self.assertIn(["Command Re-Roll"], [t.stratagems for t in plan.tests])   # saved, the Optimizer not open

        done = self.action("show_in_faction_review", {"view": "orks", "item": {"kind": "datasheet", "name": "Boyz"}})
        self.assertEqual(done["status"], "done", done)
        review = next(w for w in self.app.open_windows if type(w).__name__ == "FactionReviewWindow")
        self.addCleanup(review.close)
        self.assertEqual((review.view, review.sheet_list.selected_key()), ("orks", "Boyz"))

        for kind, request, code in (("open_auspex", {"attacker": {"list": a, "index": 99}, "defender": ask["defender"]},
                                     "not_found"),
                                    ("open_auspex", {"attacker": "Boyz"}, "bad_request"),
                                    ("nuke_everything", {}, "not_found")):
            status, body = self.ask(f"/v1/actions/{kind}", request)
            self.assertEqual(body["error"]["code"], code, kind)
        self.assertEqual(self.ask("/v1/actions/act-999")[0], 404)


class SavedWorkTest(unittest.TestCase):
    """What the bridge reads of the saved work, windows or not."""

    def setUp(self):
        from command_center.analysis.army_plans import ArmyPlanStore, PlanEntry, PlanTarget, SavedPlan
        from command_center.lists.store import load_list
        from tests.helpers import FIXTURE_ARMY, FIXTURE_ENEMY
        self.ctx = fixture_context()
        self.ctx._army_plans = ArmyPlanStore(Path(tempfile.mkdtemp()) / "army_plans.json")
        a, b = load_list(FIXTURE_ARMY), load_list(FIXTURE_ENEMY)
        target = PlanTarget(b.labels[0], [b.labels[0]], 0.4, 12.0)
        self.ctx._army_plans.put(SavedPlan(a.path.name, b.path.name, [PlanEntry(a.labels[0], [a.labels[0]], target)]))
        provider = Provider(self.ctx, "headless", open_lists=lambda: [a.path, b.path])
        self.server = BridgeServer(provider.routes(), "t")
        self.server.start()
        self.addCleanup(self.server.stop)
        self.pair = f"a={quote(str(a.path.resolve()))}&b={quote(str(b.path.resolve()))}"

    def test_plan_saved_and_what_needs_a_window(self):
        status, body = get(self.server, f"/v1/optimizer/plan?{self.pair}")
        self.assertEqual((status, body["saved"]), (200, True))
        self.assertEqual(body["saved_plan"]["entries"][0]["primary"]["frac_wounds"], 0.4)
        for path in (f"/v1/optimizer/results?{self.pair}", "/v1/auspex"):
            self.assertEqual(get(self.server, path)[1]["error"]["code"], "not_live")
        self.assertEqual(get(self.server, f"/v1/holomap/game?{self.pair}")[1]["error"]["code"], "no_state")
        self.assertEqual(get(self.server, "/v1/optimizer/plan?a=x")[0], 400)
        status, body = get(self.server, "/v1/actions/open_auspex", body={})
        self.assertEqual((status, body["error"]["code"]), (409, "not_live"))   # actions: the user must be there

    def test_meta(self):
        from command_center.meta.lists import EventList, catalogue
        from tests.meta_server import meta_db
        db = meta_db()
        self.addCleanup(db.drop)
        self.ctx._meta = db
        view = "space_marines/_space_marines"
        cat = catalogue(self.ctx.engine, view)
        for w, lo in ((4, 1), (2, 3)):
            db.add_pasted(view, cat, EventList(["Gladius Task Force"], {"Intercessor Squad": 2}, w, lo, date="2026-11-07"))
        status, body = get(self.server, "/v1/meta/factions")
        self.assertEqual(status, 200)
        row = {f["view"]: f for f in body["factions"]}[view]
        self.assertEqual((row["n"], row["name"]), (2, "Space Marines"))
        status, body = get(self.server, f"/v1/meta/factions/{view}/standings?kind=units")
        self.assertEqual(body["rows"][0]["name"], "Intercessor Squad")
        self.assertIn("margin", body["rows"][0])
        status, body = get(self.server, f"/v1/meta/factions/{view}/lists?record=4-1-0")
        self.assertEqual((status, body["total"]), (200, 1))
        self.assertEqual(get(self.server, f"/v1/meta/factions/{view}")[1]["sample"]["n"], 2)
        self.assertEqual(get(self.server, "/v1/meta/factions/nowhere")[1]["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
