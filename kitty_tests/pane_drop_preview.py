#!/usr/bin/env python
# License: GPL v3 Copyright: 2026, kitty contributors

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.fast_data_types import (
    GLFW_MOUSE_BUTTON_LEFT, GLFW_PRESS, GLFW_RELEASE, Region, get_window_being_dragged, set_window_being_dragged,
)
from kitty.layout.interface import Splits, Stack
from kitty.layout.preview import pane_drop_rectangle
from kitty.tabs import MouseEvents, TabManager
from kitty.types import WindowGeometry

from .base import BaseTest
from .layout import Window, create_windows


def region(left, top, right, bottom):
    return Region((left, top, right, bottom, right - left, bottom - top))


class TestPaneDropPreview(BaseTest):
    def setUp(self):
        super().setUp()
        self.set_options({'window_title_bar_min_windows': 1, 'tab_bar_style': 'hidden'})
        self.viewport = region(80, 30, 1080, 830)
        self.enterContext(patch('kitty.layout.base.viewport_for_window', side_effect=self.regions))
        self.enterContext(patch('kitty.layout.base.set_active_window'))

    def regions(self, os_window_id):
        return self.viewport, region(0, 0, 80, 830), 1080, 830, 10, 20

    def layout(self, count=3, proportional=False):
        layout = Splits(1, 1, 'proportional=yes' if proportional else '')
        windows = create_windows(layout, num=0)
        for wid in range(1, count + 1):
            layout.add_window(windows, Window(wid), location='vsplit')
        layout(windows)
        return layout, windows

    def test_preview_stays_inside_current_target_without_live_mutation(self):
        for proportional in (False, True):
            for direction in ('left', 'right', 'top', 'bottom'):
                with self.subTest(proportional=proportional, direction=direction):
                    layout, windows = self.layout(proportional=proportional)
                    moved, target = windows.id_map[3], windows.id_map[1]
                    state = deepcopy(layout.layout_state())
                    geometry = {w.id: w.geometry for w in windows}
                    history = tuple(windows.active_group_history)
                    focused = {w.id: w.focused for w in windows}
                    g = target.geometry
                    expected = {
                        'left': (g.left, g.top, (g.left + g.right) // 2, g.bottom),
                        'right': ((g.left + g.right) // 2, g.top, g.right, g.bottom),
                        'top': (g.left, g.top, g.right, (g.top + g.bottom) // 2),
                        'bottom': (g.left, (g.top + g.bottom) // 2, g.right, g.bottom),
                    }
                    preview = pane_drop_rectangle(windows, layout, moved, target, direction)
                    self.ae(preview, expected[direction])
                    self.ae(layout.layout_state(), state)
                    self.ae({w.id: w.geometry for w in windows}, geometry)
                    self.ae(tuple(windows.active_group_history), history)
                    self.ae({w.id: w.focused for w in windows}, focused)

    def test_preview_does_not_simulate_source_removal_across_adjacent_panes(self):
        layout, windows = self.layout(count=3, proportional=True)
        target, moved, sibling = windows.id_map[1], windows.id_map[2], windows.id_map[3]
        before = {w.id: w.geometry for w in windows}
        with patch.object(Splits, 'insert_window_next_to', side_effect=AssertionError('preview must not reflow panes')):
            rectangle = pane_drop_rectangle(windows, layout, moved, target, 'right')
        g = target.geometry
        self.ae(rectangle, ((g.left + g.right) // 2, g.top, g.right, g.bottom))
        for other in (moved, sibling):
            other_geometry = other.geometry
            self.assertTrue(rectangle[2] <= other_geometry.left or rectangle[0] >= other_geometry.right)
        self.ae({w.id: w.geometry for w in windows}, before)

    def test_preview_follows_current_geometry_without_cached_reflow(self):
        layout, windows = self.layout(count=2)
        target = windows.id_map[1]
        window = Window(90)
        tm = SimpleNamespace(active_tab=SimpleNamespace(windows=windows, current_layout=layout))
        boss = SimpleNamespace(window_id_map={90: window})
        with patch('kitty.tabs.get_boss', return_value=boss):
            first = TabManager._pane_drop_rectangle(tm, 90, target, 'left')
            target.geometry = WindowGeometry(300, 200, 700, 600, 40, 20)
            self.ae(TabManager._pane_drop_rectangle(tm, 90, target, 'left'), (300, 200, 500, 600))
        self.assertNotEqual(first, (300, 200, 500, 600))

    def test_cross_tab_preview_uses_same_current_target_and_no_group_ids(self):
        for direction in ('left', 'right', 'top', 'bottom'):
            layout, windows = self.layout(count=2, proportional=True)
            moved, target = Window(90), windows.id_map[1]
            before = deepcopy(layout.layout_state())
            expected = pane_drop_rectangle(windows, layout, windows.id_map[2], target, direction)
            for _ in range(3):
                self.ae(pane_drop_rectangle(windows, layout, moved, target, direction), expected)
                self.ae(layout.layout_state(), before)
                self.assertNotIn(moved.id, windows.id_map)
            group = windows.add_window(moved, next_to=target)
            self.ae(group.id, 3, 'hover must not consume live group IDs')

    def test_unusable_space_and_self_drop_have_no_placeholder(self):
        layout, windows = self.layout(count=1)
        target = windows.id_map[1]
        self.assertIsNone(pane_drop_rectangle(windows, layout, target, target, 'left'))
        target.show_title_bar = True  # This edge case describes a reserved non-native title row.
        target.geometry = WindowGeometry(0, 0, 10, 20, 1, 1)
        self.assertIsNone(pane_drop_rectangle(windows, layout, Window(90), target, 'left'))
        self.assertIsNone(pane_drop_rectangle(windows, layout, Window(90), target, 'top'))
        self.assertIsNone(pane_drop_rectangle(windows, Stack(1, 1), Window(90), target, 'left'))

    def test_hidden_navigation_overlays_without_relayout(self):
        tab_bar = SimpleNamespace(layout=Mock(), finish_drag_scroll=Mock())
        tm = SimpleNamespace(
            window_drag_over_me=False, drag_tab_bar_overlay=False, tab_bar_hidden=True,
            tab_bar_should_be_visible=False, agent_sidebar_enabled=True,
            mark_tab_bar_dirty=Mock(), tab_bar=tab_bar, resize=Mock(),
            uses_native_tabs=False,
        )
        TabManager.set_drag_over_me(tm, True)
        self.assertTrue(tm.drag_tab_bar_overlay)
        self.assertTrue(tm.window_drag_over_me)
        TabManager.set_drag_over_me(tm, False)
        self.assertFalse(tm.drag_tab_bar_overlay)
        self.assertFalse(tm.window_drag_over_me)
        tm.resize.assert_not_called()

    def test_native_tab_drag_never_exposes_internal_tab_bar(self):
        tm = SimpleNamespace(
            uses_native_tabs=True, window_drag_over_me=False, drag_tab_bar_overlay=False,
            mark_tab_bar_dirty=Mock(), tab_bar=SimpleNamespace(layout=Mock(), finish_drag_scroll=Mock()),
        )
        for over in (True, False):
            TabManager.set_drag_over_me(tm, over)
            self.ae(tm.window_drag_over_me, over)
            self.assertFalse(tm.drag_tab_bar_overlay)
            self.assertFalse(TabManager.tab_bar_should_be_visible.fget(tm))
        tm.tab_bar.layout.assert_not_called()

    def test_native_tab_bar_visibility_does_not_depend_on_tab_count(self):
        tm = SimpleNamespace(uses_native_tabs=True)
        self.assertFalse(TabManager.tab_bar_should_be_visible.fget(tm))

    def test_drag_source_state_arms_starts_and_clears(self):
        previous = get_window_being_dragged()
        try:
            set_window_being_dragged(999999, False, 10, 20)
            self.ae(get_window_being_dragged(), (999999, False, 10, 20))
            set_window_being_dragged(999999, True, 10, 20)
            self.ae(get_window_being_dragged(), (999999, True, 10, 20))
            set_window_being_dragged()
            self.ae(get_window_being_dragged(), (0, False, 0, 0))
        finally:
            set_window_being_dragged(*previous)

    def test_menu_control_does_not_arm_pane_drag(self):
        window = SimpleNamespace(title_bar_control_at=lambda x, y: 'menu')
        boss = SimpleNamespace(window_id_map={10: window}, pane_arrangement_action=Mock())
        tm = SimpleNamespace(os_window_id=1, recent_title_bar_mouse_events=MouseEvents())
        with patch('kitty.tabs.get_boss', return_value=boss), patch('kitty.tabs.is_macos', False), patch('kitty.tabs.set_window_being_dragged') as drag:
            for action in (GLFW_PRESS, GLFW_RELEASE):
                TabManager.handle_window_title_bar_mouse(tm, 10, 200, 10, GLFW_MOUSE_BUTTON_LEFT, 0, action)
            boss.pane_arrangement_action.assert_called_once_with(10, 'actions')
            for call in drag.call_args_list:
                self.ae(call.args, ())
