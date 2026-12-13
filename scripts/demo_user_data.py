"""Makes the work saved for the demonstration lists (assets/demo/user_data), which the app installs at its first
start: each unit's Engagement Optimizer tests, and the army plans of a run of them, both ways.

    python scripts/demo_user_data.py

Tests are made of what UWUr offers each unit (a few board states and stratagems), so they follow UWUr's
database; run it again when that changes. The Disposition Cogitator's Estimates (estimates.json) are kept.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from command_center import config  # noqa: E402
from command_center.analysis.army_plans import ArmyPlanStore  # noqa: E402
from command_center.analysis.plan import ATTACKER, FIGHT, SHOOTING, PlanStore, TestPackage  # noqa: E402
from command_center.lists.store import load_list  # noqa: E402

OUT = config.DEMO_USER_DATA_DIR
ATTACKER_TESTS = [                     # what an attacker is tested with, as far as UWUr offers it
    (["attacker.remained_stationary"], [], [SHOOTING]),
    (["attacker.on_objective"], [], [SHOOTING, FIGHT]),
    (["attacker.charged"], [], [FIGHT]),
    ([], ["Command Re-Roll"], [SHOOTING, FIGHT]),
]
DEFENDER_TESTS = [
    (["target.in_cover"], []),
    (["target.on_objective"], []),
]


def make_tests(win) -> None:
    for panel in (win.left, win.right):
        panel._include_all(True)
        for i in panel.selected_units():
            panel.units_tree.select(i)
            panel._on_select()
            offered = set(panel.options.offered)
            plan = panel.plan(i)
            specs = ATTACKER_TESTS if panel.role == ATTACKER else [(f, s, []) for f, s in DEFENDER_TESTS]
            for flags, strats, phases in specs:
                if all(f"flag:{f}" in offered for f in flags) and all(f"strat:{s}" in offered for s in strats):
                    plan.add_test(TestPackage(flags, stratagems=strats, phases=phases))
            panel._refresh_row(i)
    win.plans_changed()


def main():
    from command_center.ui.app import App, application
    from command_center.ui.registry import Selection, discover
    from command_center.ui.tools.optimizer.window import OptimizerWindow
    from tests.test_ui_auspex import wait_until
    from tests.test_ui_windows import fixture_context

    for name in ("test_plans.json", "army_plans.json"):
        (OUT / name).unlink(missing_ok=True)
    discover()
    application()
    ctx = fixture_context()
    ctx._army_plans = ArmyPlanStore(OUT / "army_plans.json")
    app = App(ctx)
    store = PlanStore(OUT / "test_plans.json")
    orks, marines = (load_list(config.LISTS_DIR / f"{n}.json") for n in ("DemOrks", "TestMarines"))
    for att, dfn in ((marines, orks), (orks, marines)):
        win = OptimizerWindow(app, Selection(att, dfn), store)
        make_tests(win)
        win.trials_box.setCurrentText("5,000")
        win.run()
        assert wait_until(lambda: not win._running, 1800), "the run did not end"
        print(f"{att.name} -> {dfn.name}: {win.status.text()}")
        for w in win.result_windows:
            w.close()
        win.close()                                     # saves the tests
    app.close()
    print(f"saved in {OUT}")


if __name__ == "__main__":
    main()
