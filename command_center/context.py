"""Shared application state handed to every window/tool: loaded data plus user settings.

Tools should read data through the context rather than loading their own, so everything is loaded once
and new tools get it for free:
    ctx.engine     UWUr's engine (uwur.api.Engine): its database (army rules, datasheets...) and the mathhammer
    ctx.missions   the mission deck and the battlefield layouts (command_center fetch)
    ctx.meta       the meta database: tournament results for the meta analysis (command_center.meta.db), its
                   PostgreSQL server stopped by close() when the app quits
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from uwur.api import Engine

from command_center import config
from command_center.analysis.army_plans import ArmyPlanStore
from command_center.analysis.plan import PlanStore
from command_center.data.missionbook import MissionBook
from command_center.deploy.estimates import EstimateStore
from command_center.deploy.games import GameStore
from command_center.meta.db import MetaDB


@dataclass
class Settings:
    trials: int = 20_000        # Monte Carlo trials per Armies Auspex duel (UWUr's NumPy simulation: a fraction of a second)


class AppContext:
    def __init__(self, settings: Settings | None = None, missions_dir: str | Path | None = None):
        """missions_dir: the mission deck and layouts' JSON (by default where fetch writes them)."""
        self.settings = settings or Settings()
        self.missions_dir = Path(missions_dir) if missions_dir else config.MISSIONS_DIR
        self._engine: Engine | None = None
        self._sim_engine: Engine | None = None
        self.sim_lock = threading.Lock()        # held while sim_engine computes: one computation at a time
        self._missions: MissionBook | None = None
        self._army_plans: ArmyPlanStore | None = None
        self._estimates: EstimateStore | None = None
        self._games: GameStore | None = None
        self._meta: MetaDB | None = None
        self.test_plans_path: Path | None = None        # the Engagement Optimizer's tests, when not the user's file

    @property
    def engine(self) -> Engine:
        """UWUr's engine, with the database it comes with, loaded on first use. It caches the factions
        and units it builds: one for the whole app."""
        if self._engine is None:
            self._engine = Engine()
        return self._engine

    @property
    def sim_engine(self) -> Engine:
        """The engine computations off the windows' thread use, holding sim_lock: a simulation changes the
        units it runs on while it goes (wounds lost), so it never shares them with what a window shows."""
        if self._sim_engine is None:
            self._sim_engine = Engine(db=self.engine.db)
        return self._sim_engine

    @property
    def missions(self) -> MissionBook:
        """Primary missions and battlefield layouts (written by `command_center fetch`), loaded on first use."""
        if self._missions is None:
            self._missions = MissionBook(self.missions_dir)
        return self._missions

    @property
    def army_plans(self) -> ArmyPlanStore:
        """The Engagement Optimizer's army plans, one per pair of lists, shared by every window (subscribe to
        hear about changes)."""
        if self._army_plans is None:
            self._army_plans = ArmyPlanStore()
        return self._army_plans

    @property
    def estimates(self) -> EstimateStore:
        """The Disposition Cogitator's saved Estimates, which the Score Oracle imports."""
        if self._estimates is None:
            self._estimates = EstimateStore()
        return self._estimates

    @property
    def games(self) -> GameStore:
        """The games under way, one per pair of lists: what the Field Holomap and its Score Oracle keep."""
        if self._games is None:
            self._games = GameStore()
        return self._games

    @property
    def meta(self) -> MetaDB:
        """The meta database (the Faction Review's meta analysis): its server starts when first asked."""
        if self._meta is None:
            self._meta = MetaDB()
        return self._meta

    def close(self) -> None:
        """When the app quits: stop what runs beside it (the meta database's server, if it started it)."""
        if self._meta is not None:
            self._meta.close()

    # what is saved for a list file, by its name: to say what goes with it, then to let it go
    def list_data(self, list_name: str) -> dict[str, int]:
        """How much is saved for a list: its units' tests (Engagement Optimizer), the army plans and the
        games (Field Holomap) it is part of."""
        return {"tests": len(PlanStore(self.test_plans_path).of_list(list_name)),
                "army plans": len(self.army_plans.of_list(list_name)), "games": len(self.games.of_list(list_name))}

    def forget_list(self, list_name: str) -> dict[str, int]:
        """Remove what is saved for a list, and nothing of any other list. How much went, as list_data counts it."""
        return {"tests": PlanStore(self.test_plans_path).forget(list_name),
                "army plans": self.army_plans.forget(list_name), "games": self.games.forget(list_name)}
