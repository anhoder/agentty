#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.fast_data_types import Region
from kitty.layout.base import lgd, outer_region_of
from kitty.layout.interface import Fat, Grid, Horizontal, Splits, Stack, Tall, Vertical
from kitty.layout.preview import pane_switcher_rows
from kitty.tabs import Tab as RealTab
from kitty.types import parse_dock_spec

from .base import BaseTest
from .layout import Window, create_windows

VIEWPORT = Region((0, 0, 1199, 799, 1200, 800))


class GuardedWindow(Window):
    """Refuse every real geometry/visibility write while generating an overview."""
    previewing = False

    def __init__(self, win_id, **kwargs):
        super().__init__(win_id, **kwargs)
        self.title = f'Pane {win_id}'

    def set_geometry(self, geometry):
        if self.previewing:
            raise AssertionError('Preview resized a real terminal')
        super().set_geometry(geometry)

    def set_visible_in_layout(self, visible):
        if self.previewing:
            raise AssertionError('Preview changed real visibility')
        super().set_visible_in_layout(visible)


class TestPaneLayoutPreview(BaseTest):
    def setUp(self):
        self.set_options({'tab_bar_style': 'hidden', 'window_title_bar_min_windows': 2})
        viewport = patch('kitty.layout.base.viewport_for_window', return_value=(VIEWPORT, VIEWPORT, 1200, 800, 10, 20))
        self.viewport = viewport.start()
        self.addCleanup(viewport.stop)

    def windows(self, cls=Splits, opts=''):
        layout = cls(1, 1, opts)
        windows = create_windows(layout, 4, GuardedWindow)
        layout(windows)
        return layout, windows

    def test_original_layout_positions_and_neighbors_survive_zoom_switching(self):
        for cls, opts in ((Splits, ''), (Tall, 'bias=65;mirrored=true'), (Fat, 'bias=60'),
                          (Grid, ''), (Horizontal, ''), (Vertical, '')):
            with self.subTest(layout=cls.name):
                layout, windows = self.windows(cls, opts)
                expected = pane_switcher_rows(windows, layout)
                for row, group in zip(expected, windows.groups):
                    rect = outer_region_of(group.allocated_geometry)
                    self.ae(row[2], (rect.left / 1200, rect.top / 1200, rect.width / 1200, rect.height / 1200))
                state = deepcopy(layout.layout_state())
                stack = Stack(1, 1)
                windows.tab_mem.current_layout = stack
                # Visiting multiple zoomed panes destroys their original real geometry.
                for idx in (0, 2, 1):
                    windows.set_active_group_idx(idx)
                    stack(windows)
                before = [(w.geometry, w.is_visible_in_layout, w.show_title_bar) for w in windows]
                history = tuple(windows.active_window_history)
                globals_before = vars(lgd).copy()
                for w in windows:
                    w.previewing = True
                actual = pane_switcher_rows(windows, layout)
                self.ae([r[:3] for r in actual], [r[:3] for r in expected])
                for row in actual:
                    self.assertTrue(all(target in (0, 1, 2, 3, 4) for target in row[3]))
                self.ae([(w.geometry, w.is_visible_in_layout, w.show_title_bar) for w in windows], before)
                self.ae(tuple(windows.active_window_history), history)
                self.ae(layout.layout_state(), state)
                self.ae(vars(lgd), globals_before)

    def test_split_directions_follow_tree_not_group_list(self):
        layout, windows = self.windows()
        a, b, c, d = (g.id for g in windows.groups)
        # List order A B C D, visual arrangement A C / B D.
        from kitty.layout.splits import Pair
        layout.pairs_root = Pair(horizontal=True)
        left, right = Pair(horizontal=False), Pair(horizontal=False)
        left.one, left.two = a, b
        right.one, right.two = c, d
        layout.pairs_root.one, layout.pairs_root.two = left, right
        rows = {row[0]: row for row in pane_switcher_rows(windows, layout)}
        self.ae(rows[1][3], (0, 0, 3, 2))
        self.ae(rows[4][3], (2, 3, 0, 0))
        self.assertLess(rows[2][2][0], rows[3][2][0])
        self.assertGreater(rows[2][2][1], rows[3][2][1])

    def test_ambiguous_neighbor_uses_original_focus_history(self):
        layout, windows = self.windows(Tall)
        windows.set_active_group_idx(3)
        windows.set_active_group_idx(0)
        history = tuple(windows.active_group_history)
        rows = pane_switcher_rows(windows, layout)
        self.ae(rows[0][3][2], 4)
        self.ae(tuple(windows.active_group_history), history)

    def test_zoom_pane_add_remove_and_viewport_resize_match_restored_layout(self):
        layout, windows = self.windows()
        state = deepcopy(layout.layout_state())
        stack = Stack(1, 1)
        windows.tab_mem.current_layout = stack
        windows.remove_window(windows.window_for_id(2))
        windows.add_window(GuardedWindow(9))
        tall_viewport = Region((0, 0, 799, 1199, 800, 1200))
        self.viewport.return_value = (tall_viewport, tall_viewport, 800, 1200, 10, 20)
        stack(windows)
        actual = pane_switcher_rows(windows, layout)
        self.ae({row[0] for row in actual}, {1, 3, 4, 9})
        self.ae(layout.layout_state(), state)
        # The saved layout reconciles additions/removals on exit just as the probe does.
        layout(windows)
        self.ae(actual, pane_switcher_rows(windows, layout))
        for row, group in zip(actual, windows.groups):
            rect = outer_region_of(group.allocated_geometry)
            self.ae(row[2], (rect.left / 1200, rect.top / 1200, rect.width / 1200, rect.height / 1200))

    def test_overlay_group_and_docks_keep_original_footprints(self):
        layout, windows = self.windows()
        owner = windows.groups[0]
        overlay = GuardedWindow(20, overlay_for=1)
        windows.add_window(overlay, group_of=1)
        dock = GuardedWindow(21)
        layout.add_window(windows, dock, dock=parse_dock_spec('left', '20%'), dock_owner=owner)
        layout(windows)
        before = [(w.geometry, w.is_visible_in_layout) for w in windows]
        rows = pane_switcher_rows(windows, layout)
        self.ae({r[0] for r in rows}, {20, 2, 3, 4})
        rect = outer_region_of(owner.allocated_geometry)
        self.ae(rows[0][2], (rect.left / 1200, rect.top / 1200, rect.width / 1200, rect.height / 1200))
        self.ae([(w.geometry, w.is_visible_in_layout) for w in windows], before)

    def test_stack_only_uses_grid_without_geometry_writes(self):
        layout, windows = self.windows(Stack)
        for w in windows:
            w.previewing = True
        for source in (None, layout):
            rows = pane_switcher_rows(windows, source)
            self.ae([r[0] for r in rows], [1, 2, 3, 4])
            self.assertTrue(all(r[2:] == ((0., 0., 0., 0.), (0, 0, 0, 0)) for r in rows))

    def test_empty_and_single_pane_layout(self):
        layout = Tall(1, 1)
        windows = create_windows(layout, 1, GuardedWindow)
        rows = pane_switcher_rows(windows, layout)
        self.ae(rows[0][0], 1)
        self.ae(rows[0][3], (0, 0, 0, 0))
        self.assertGreater(rows[0][2][2], 0)
        windows.remove_window(1)
        self.ae(pane_switcher_rows(windows, layout), [])

    def test_switcher_passes_original_layout_and_distinct_direction(self):
        layout, windows = self.windows(Tall)
        tab = SimpleNamespace(
            current_layout=Stack(1, 1), _last_used_layout='tall', create_layout_object=Mock(return_value=layout),
            windows=windows, active_window=windows.active_window, os_window_id=1, id=1)
        history = tuple(windows.active_window_history)
        with patch('kitty.tabs.is_macos', True), patch('kitty.fast_data_types.cocoa_show_pane_switcher', return_value=True) as show:
            for edge, value in (('left', 1), ('top', 2), ('right', 3), ('bottom', 4)):
                self.assertTrue(RealTab._show_pane_switcher(tab, direction=edge))
                args = show.call_args.args
                self.ae(args[-2:], (0, value))
                self.ae(args[2], pane_switcher_rows(windows, layout))
        self.ae(tuple(windows.active_window_history), history)
        tab._show_pane_switcher = Mock(return_value=True)
        for edge in ('left', 'top', 'right', 'bottom'):
            RealTab.neighboring_window(tab, edge)
            tab._show_pane_switcher.assert_called_with(direction=edge)
