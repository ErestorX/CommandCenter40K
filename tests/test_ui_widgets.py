"""The small widgets the windows are built from, without a screen: tables as tall as their rows, tick boxes
in columns."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")       # before Qt starts: no screen is needed, none is used


class WidgetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from command_center.ui.app import application
        cls.qt = application()

    def test_a_table_fits_its_rows_within_limits(self):
        from command_center.ui.widgets import Table
        t = Table([("a", "A")], [-100], rows=6)
        t.fit_rows(2, 4)
        two = t.height()
        t.add_row(("x",))
        self.assertEqual(t.height(), two)                     # at least 2 rows high
        for _ in range(2):
            t.add_row(("x",))
        self.assertEqual(t.height(), two + t.row_height)      # 3 rows
        for _ in range(5):
            t.add_row(("x",))
        self.assertEqual(t.height(), two + 2 * t.row_height)  # 4 at most: then it scrolls
        t.clear_rows()
        self.assertEqual(t.height(), two)

    def test_tick_boxes_take_as_many_columns_as_the_width_allows(self):
        from command_center.ui.widgets import Tick, TickGrid
        g = TickGrid()
        ticks = [g.add(Tick(f"Option {i}")) for i in range(5)]
        cell = max(t.sizeHint().width() for t in ticks) + g.grid.horizontalSpacing()
        self.assertEqual(g.columns_for(cell), 1)
        self.assertEqual(g.columns_for(3 * cell), 3)
        self.assertEqual(g.columns_for(50 * cell), 5)          # no more columns than boxes
        g.resize(2 * cell, 200)
        g.show()
        self.qt.processEvents()
        self.assertEqual(g.columns, 2)
        place = {g.grid.getItemPosition(g.grid.indexOf(t))[:2] for t in ticks}
        self.assertEqual(place, {(0, 0), (1, 0), (2, 0), (0, 1), (1, 1)})     # read down the columns
        g.close()

    def test_in_a_scroll_area_narrower_means_fewer_columns(self):
        from PySide6.QtWidgets import QScrollArea
        from command_center.ui.widgets import Tick, TickGrid
        area, g = QScrollArea(), TickGrid()
        area.setWidgetResizable(True)
        area.setWidget(g)
        ticks = [g.add(Tick(f"Option {i}")) for i in range(6)]
        cell = max(t.sizeHint().width() for t in ticks) + g.grid.horizontalSpacing()
        area.resize(6 * cell + 40, 300)
        area.show()
        self.qt.processEvents()
        wide = g.columns
        area.resize(2 * cell + 40, 300)
        self.qt.processEvents()
        self.assertLess(g.columns, wide)
        self.assertGreaterEqual(g.columns, 1)
        self.assertLessEqual(g.width(), area.viewport().width())                # no sideways scrolling
        self.assertFalse(area.horizontalScrollBar().isVisible())
        area.close()


if __name__ == "__main__":
    unittest.main()
