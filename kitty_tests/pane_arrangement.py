#!/usr/bin/env python
# License: GPL v3 Copyright: 2026, kitty contributors

import os
import weakref
from collections import deque
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.boss import Boss
from kitty.pane_arrangement import Arrangement, ArrangementHistory
from kitty.tabs import Tab as RealTab
from kitty.window import Window as RealWindow
from kitty.window_list import WindowGroup, WindowList

from .base import BaseTest


class Pane:
    effective_session_name = RealWindow.effective_session_name

    def __init__(self, wid, tab):
        self.id, self.title = wid, f'pane {wid}'
        self.created_in_session_name = 'live-session'
        self.change_tab(tab)

    def change_tab(self, tab):
        self.tabref = weakref.ref(tab)
        self.os_window_id = tab.os_window_id

    def focus_changed(self, focused):
        pass


class Layout:
    name = 'splits'

    def __init__(self):
        self.weights = [0.3, 0.7]

    def serialize(self, windows):
        return {'class': 'Layout', 'weights': list(self.weights), 'all_windows': windows.serialize_layout_state()}

    def unserialize(self, data, windows, mapper, apply_to_window_list=True):
        self.weights = list(data['weights'])
        return True

    def set_owner(self, oid, tid):
        self.owner = oid, tid


class Tab:
    def __init__(self, tm, tid):
        self.id, self.os_window_id = tid, tm.os_window_id
        self.sidebar_id = f'tab-{tid}'
        self.name, self.cwd, self.created_in_session_name = 'original', '/isolated', 'live-session'
        self.enabled_layouts = ['splits']
        self._current_layout_name, self._last_used_layout = 'splits', None
        self.current_layout = Layout()
        self._used_layouts = {'splits': self.current_layout}
        self.windows = WindowList(self, tm.os_window_docks)
        self.tab_manager_ref = weakref.ref(tm)

    def __iter__(self):
        return iter(self.windows)

    def __len__(self):
        return len(self.windows)

    take_over_from = RealTab.take_over_from

    def make_active(self):
        self.tab_manager_ref().set_active_tab(self)

    def set_title(self, title):
        self.name = title

    def detach_window(self, window):
        windows = tuple(self.windows.windows_in_group_of(window))
        for pane in windows:
            self.windows.remove_window(pane)
        return windows

    def attach_windows(self, windows):
        for pane in windows:
            self.add(pane)

    def destroy(self):
        pass

    def mark_tab_bar_dirty(self):
        pass

    @property
    def active_window(self):
        return self.windows.active_window

    def add(self, window):
        window.change_tab(self)
        group = WindowGroup()
        group.windows.append(window)
        self.windows.groups.append(group)
        self.windows.all_windows.append(window)
        self.windows.id_map[window.id] = window
        self.windows._active_group_idx = 0

    def active_window_changed(self):
        pass

    def relayout(self):
        pass

    def restore_sidebar_id(self, sid):
        self.sidebar_id = sid


class Manager:
    def __init__(self, oid):
        self.os_window_id = oid
        self.created_in_session_name = 'live-session'
        self.tabs, self.os_window_docks = [], []
        self.active_tab_history = deque()
        self.active_tab = None
        self.on_window_drop_move = Mock()
        self.on_tab_drop_move = Mock()

    def __iter__(self):
        return iter(self.tabs)

    def __len__(self):
        return len(self.tabs)

    def park_os_window_docks(self, tab):
        pass

    def sync_os_window_docks(self):
        pass

    def new_tab(self, empty_tab=False, location='last', title=''):
        assert empty_tab, 'Moving panes must never launch a shell'
        tab = Tab(self, 100 + len(self.tabs))
        tab.name = title
        self.tabs.append(tab)
        self.active_tab = tab
        return tab

    def remove(self, tab):
        assert not list(tab), 'Live panes must not be destroyed'
        self.tabs.remove(tab)
        self.active_tab = self.tabs[0] if self.tabs else None

    def apply_tab_ordering(self, order):
        self.tabs.sort(key=lambda t: order.index(t.id))

    def set_active_tab(self, tab):
        self.active_tab = tab

    def mark_tab_bar_dirty(self):
        pass


class TestPaneArrangement(BaseTest):
    def setUp(self):
        super().setUp()
        self.reset_arrangement_world()
        for name in ('attach_window', 'detach_window', 'mark_os_window_for_close', 'set_tab_layout_name'):
            patcher = patch('kitty.fast_data_types.' + name)
            patcher.start()
            self.addCleanup(patcher.stop)

    def reset_arrangement_world(self):
        self.tm = Manager(1)
        self.tab = Tab(self.tm, 1)
        self.other = Tab(self.tm, 2)
        self.tm.tabs = [self.tab, self.other]
        self.tm.active_tab = self.tab
        self.tm.active_tab_history = deque([2])
        self.panes = [Pane(i, self.tab) for i in (10, 11)]
        for pane in self.panes:
            self.tab.add(pane)
        self.other.add(Pane(12, self.other))
        self.boss = SimpleNamespace(os_window_map={1: self.tm}, active_window=self.panes[0],
                                    window_id_map={p.id: p for t in self.tm.tabs for p in t},
                                    suppress_focus_change_events=nullcontext, mark_os_window_for_close=Mock())
        self.boss.set_active_window = lambda window, **kw: setattr(self.boss, 'active_window', window)
        self.history = ArrangementHistory()

    def move_boss(self, sole=False):
        if sole:
            self.tab.windows.remove_window(self.panes[1])
            self.tm.tabs.remove(self.other)
        boss = SimpleNamespace(os_window_map={1: self.tm}, all_tabs=self.tm.tabs[:], active_window=self.panes[0],
                               suppress_focus_change_events=nullcontext, _pane_arrangement_transaction=nullcontext,
                               shutting_down=False, mark_os_window_for_close=Mock())

        def add_os_window(**kwargs):
            oid = max(boss.os_window_map) + 1
            boss.os_window_map[oid] = Manager(oid)
            return oid

        boss.add_os_window = Mock(side_effect=add_os_window)
        for name in ('native_tabs_enabled', '_sole_window_of_tab', '_new_os_window_for_session', '_cleanup_tab_after_window_removal', '_move_tab_to', '_move_window_to'):
            setattr(boss, name, getattr(Boss, name).__get__(boss))
        return boss

    def finish_drag(self, boss, canceled=False, accepted=False, internal=False):
        data = {f'application/net.kovidgoyal.kitty-window-{os.getpid()}': b'10'}
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)), patch('kitty.boss.get_tab_being_dragged', return_value=(0, False)), \
                patch('kitty.boss.set_window_being_dragged'), patch('kitty.boss.set_tab_being_dragged'):
            Boss.on_drag_source_finished(boss, True, canceled, 'text/plain' if accepted else '', 1 if accepted else 0, data, False, internal)

    def test_new_tab_native_mode_uses_requested_or_source_group(self):
        for sole in (False, True):
            for target_id in (None, 1, 2):
                with self.subTest(sole=sole, target=target_id):
                    self.reset_arrangement_world()
                    boss = self.move_boss(sole)
                    if target_id == 2:
                        boss.os_window_map[2] = Manager(2)
                    source_layout = self.tab.current_layout
                    with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                            patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
                        boss._move_window_to(self.panes[0], target_tab_id='new', target_os_window_id=target_id)
                    dest = self.panes[0].tabref()
                    boss.add_os_window.assert_called_once_with(tab_group_parent_os_window_id=target_id or 1)
                    self.assertNotEqual(dest.os_window_id, target_id or 1)
                    self.assertIs(boss.os_window_map[dest.os_window_id].active_tab, dest)
                    self.ae((dest.created_in_session_name, boss.os_window_map[dest.os_window_id].created_in_session_name), ('live-session', 'live-session'))
                    self.ae(self.panes[0].created_in_session_name, 'live-session')
                    if sole:
                        self.ae(dest.name, 'original')
                        self.assertIs(dest.current_layout, source_layout)
                        boss.mark_os_window_for_close.assert_called_once_with(1)
                    else:
                        self.assertIs(self.panes[1].tabref(), self.tab)
                        self.ae(list(self.tab), [self.panes[1]])
                        boss.mark_os_window_for_close.assert_not_called()

    def test_new_tab_native_disabled_or_non_macos_stays_internal(self):
        for macos, native in ((True, False), (False, True)):
            for sole in (False, True):
                with self.subTest(macos=macos, native=native, sole=sole):
                    self.reset_arrangement_world()
                    boss = self.move_boss(sole)
                    with patch('kitty.boss.is_macos', macos), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=native)), \
                            patch('kitty.boss.current_os_window', return_value=1):
                        boss._move_window_to(self.panes[0], target_tab_id='new')
                    boss.add_os_window.assert_not_called()
                    self.ae(self.panes[0].os_window_id, 1)
                    self.ae(len(self.tm.tabs), 1 if sole else 3)
                    if sole:
                        self.assertIs(self.panes[0].tabref(), self.tab)

    def test_new_native_tab_explicit_title_survives_sole_tab_transfer(self):
        boss = self.move_boss(sole=True)
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
            boss._move_window_to(self.panes[0], target_tab_id='new', new_tab_title='Moved title')
        self.ae(self.panes[0].tabref().name, 'Moved title')

    def test_outside_drop_detaches_sole_and_multiple_panes_without_native_grouping(self):
        for native in (False, True):
            for sole in (False, True):
                with self.subTest(native=native, sole=sole):
                    self.reset_arrangement_world()
                    boss = self.move_boss(sole)
                    boss.window_id_map = {10: self.panes[0]}
                    boss.awaiting_window_drop = False
                    boss._reset_drop_previews, boss._hide_force_shown_title_bars = Mock(), Mock()
                    with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=native)), \
                            patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
                        self.finish_drag(boss)
                    boss.add_os_window.assert_called_once_with()
                    self.assertNotEqual(self.panes[0].os_window_id, 1)
                    self.assertIs(boss.os_window_map[self.panes[0].os_window_id].active_tab, self.panes[0].tabref())
                    boss._reset_drop_previews.assert_called_once_with(restore_focus=False)
                    if sole:
                        boss.mark_os_window_for_close.assert_called_once_with(1)
                        self.ae(self.panes[0].tabref().name, 'original')

    def test_canceled_or_accepted_or_pending_internal_drop_never_creates_window(self):
        for canceled, accepted, internal in ((True, False, False), (True, False, True), (False, True, False), (False, False, True)):
            with self.subTest(canceled=canceled, accepted=accepted, internal=internal):
                boss = self.move_boss()
                boss.window_id_map = {10: self.panes[0]}
                boss.awaiting_window_drop = False
                boss._reset_drop_previews, boss._hide_force_shown_title_bars = Mock(), Mock()
                self.finish_drag(boss, canceled, accepted, internal)
                boss.add_os_window.assert_not_called()
                self.assertIs(self.panes[0].tabref(), self.tab)
                if internal and not canceled:
                    self.assertTrue(boss.awaiting_window_drop)
                    boss._reset_drop_previews.assert_not_called()
                else:
                    boss._reset_drop_previews.assert_called_once_with(restore_focus=True)

    def test_explicit_new_os_window_never_joins_native_tab_group(self):
        for native in (False, True):
            with self.subTest(native=native):
                self.reset_arrangement_world()
                boss = self.move_boss(sole=True)
                with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=native)), \
                        patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
                    Boss.pane_arrangement_action(SimpleNamespace(window_id_map={10: self.panes[0]}, _move_window_to=boss._move_window_to), 10, 'new_window')
                boss.add_os_window.assert_called_once_with()
                self.assertNotEqual(self.panes[0].os_window_id, 1)

    def test_sidebar_and_command_new_tab_use_native_grouped_move(self):
        for command in (False, True):
            with self.subTest(command=command):
                self.reset_arrangement_world()
                boss = self.move_boss()
                with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)):
                    if command:
                        Boss.detach_window(boss, 'new-tab')
                    else:
                        Boss.pane_arrangement_action(SimpleNamespace(window_id_map={10: self.panes[0]}, _move_window_to=boss._move_window_to), 10, 'new_tab')
                boss.add_os_window.assert_called_once_with(tab_group_parent_os_window_id=1)
                self.assertNotEqual(self.panes[0].os_window_id, 1)

    def test_delayed_internal_drop_moves_to_existing_tab_not_new_os_window(self):
        boss = self.move_boss()
        boss.window_id_map = {10: self.panes[0]}
        boss.awaiting_window_drop = False
        boss._reset_drop_previews, boss._hide_force_shown_title_bars = Mock(), Mock()
        self.tm.on_window_drop = lambda x, y, wid: boss._move_window_to(boss.window_id_map[wid], target_tab_id=self.other.id)
        self.finish_drag(boss, internal=True)
        self.assertTrue(boss.awaiting_window_drop)
        data = {f'application/net.kovidgoyal.kitty-window-{os.getpid()}': b'10'}
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                patch('kitty.boss.set_window_being_dragged'):
            Boss.on_drop(boss, 1, data, True, 30, 40)
        boss.add_os_window.assert_not_called()
        self.assertIs(self.panes[0].tabref(), self.other)
        self.assertIs(self.panes[1].tabref(), self.tab)
        self.assertFalse(boss.awaiting_window_drop)
        boss._reset_drop_previews.assert_called_once_with()

    def test_native_new_tab_inherits_effective_session_not_source_manager(self):
        for sole in (False, True):
            with self.subTest(sole=sole):
                self.reset_arrangement_world()
                boss = self.move_boss(sole)
                self.tm.created_in_session_name = 'source-manager'
                self.tab.created_in_session_name = 'source-tab'
                self.panes[0].created_in_session_name = 'pane-session' if sole else ''
                with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                        patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
                    boss._move_window_to(self.panes[0], target_tab_id='new')
                dest = self.panes[0].tabref()
                session_name = 'pane-session' if sole else 'source-tab'
                self.ae((dest.created_in_session_name, boss.os_window_map[dest.os_window_id].created_in_session_name), (session_name, session_name))
                self.ae(self.panes[0].created_in_session_name, 'pane-session' if sole else '')

    def reorder(self):
        self.tab.windows.groups.reverse()
        self.tab.current_layout.weights = [0.8, 0.2]
        self.tm.tabs.reverse()
        self.tm.active_tab = self.other
        self.boss.active_window = self.other.active_window

    def test_undo_restores_layout_container_order_focus_and_live_identity(self):
        windows = tuple(self.tab)
        with self.history.transaction(self.boss):
            self.reorder()
        self.assertTrue(self.history.undo(self.boss))
        self.ae(self.tm.tabs, [self.tab, self.other])
        self.ae([g.windows[0].id for g in self.tab.windows.groups], [10, 11])
        self.ae(self.tab.current_layout.weights, [0.3, 0.7])
        self.assertIs(self.boss.active_window, windows[0])
        self.assertIs(self.tab.windows.id_map[10], windows[0])
        self.ae(windows[0].created_in_session_name, 'live-session')
        self.ae(tuple(self.tm.active_tab_history), (2,))

    def test_later_layout_change_invalidates_without_overwriting_it(self):
        with self.history.transaction(self.boss):
            self.reorder()
        self.tab.current_layout.weights = [0.4, 0.6]
        self.assertFalse(self.history.undo(self.boss))
        self.ae(self.tab.current_layout.weights, [0.4, 0.6])
        self.ae(self.tm.tabs, [self.other, self.tab])

    def test_focus_changes_do_not_invalidate_arrangement(self):
        with self.history.transaction(self.boss):
            self.reorder()
        self.tab.windows._active_group_idx = 1
        self.tm.active_tab_history.append(1)
        self.assertTrue(self.history.undo(self.boss))
        self.assertIs(self.boss.active_window, self.panes[0])

    def test_later_pane_creation_invalidates_without_closing_session(self):
        with self.history.transaction(self.boss):
            self.reorder()
        new = Pane(99, self.tab)
        self.tab.add(new)
        self.assertFalse(self.history.undo(self.boss))
        self.assertIs(new.tabref(), self.tab)
        self.assertIn(new, list(self.tab))

    def test_drag_records_one_transaction_before_hover_focus(self):
        self.history.begin_drag(self.boss)
        self.boss.active_window = self.other.active_window
        with self.history.transaction(self.boss):
            self.reorder()
        self.ae(len(self.history.entries), 0)
        self.history.finish_drag(self.boss, True)
        self.ae(len(self.history.entries), 1)
        self.assertTrue(self.history.undo(self.boss))
        self.assertIs(self.boss.active_window, self.panes[0])

    def test_nested_transaction_and_cancel_do_not_add_spurious_undo(self):
        with self.history.transaction(self.boss):
            with self.history.transaction(self.boss):
                self.reorder()
        self.ae(len(self.history.entries), 1)
        self.history.begin_drag(self.boss)
        self.history.finish_drag(self.boss, False)
        self.ae(len(self.history.entries), 1)

    def test_arrangement_commit_and_undo_are_silent(self):
        self.boss.notification_manager = Mock()
        self.boss._pane_arrangement_history = lambda: self.history
        with self.history.transaction(self.boss):
            self.reorder()
        self.ae(len(self.history.entries), 1)
        Boss.undo_pane_move(self.boss)
        self.ae(self.tm.tabs, [self.tab, self.other])
        Boss.undo_pane_move(self.boss)
        self.boss.notification_manager.create_notification_cmd.assert_not_called()

    def test_invalidated_arrangement_undo_is_silent(self):
        self.boss.notification_manager = Mock()
        self.boss._pane_arrangement_history = lambda: self.history
        with self.history.transaction(self.boss):
            self.reorder()
        self.tab.current_layout.weights = [0.4, 0.6]
        Boss.undo_pane_move(self.boss)
        self.ae(self.tab.current_layout.weights, [0.4, 0.6])
        self.boss.notification_manager.create_notification_cmd.assert_not_called()

    def native_hover_boss(self):
        boss = self.move_boss()
        destination = Manager(2)
        self.tm.tabs.remove(self.other)
        self.tm.active_tab_history.clear()
        self.other.os_window_id = 2
        self.other.tab_manager_ref = weakref.ref(destination)
        destination.tabs = [self.other]
        destination.active_tab = self.other
        for pane in self.other:
            pane.change_tab(self.other)
        destination.active_window = self.other.active_window
        self.tm.active_window = self.panes[0]
        boss.os_window_map[2] = destination
        boss.window_id_map = {pane.id: pane for manager in boss.os_window_map.values() for tab in manager for pane in tab}
        boss.tab_for_id = lambda tid: next((tab for manager in boss.os_window_map.values() for tab in manager if tab.id == tid), None)
        boss.active_window = self.panes[0]

        def focus(pane, switch_os_window_if_needed=False):
            self.assertTrue(switch_os_window_if_needed)
            boss.active_window = pane
            manager = boss.os_window_map[pane.os_window_id]
            manager.active_tab = pane.tabref()
            manager.active_tab_history.append(pane.tabref().id)
            pane.tabref().windows.active_group_history.append(pane.tabref().windows.group_for_window(pane).id)

        boss.set_active_window = Mock(side_effect=focus)
        boss.native_tabs_enabled = lambda: True
        return boss

    def test_native_hover_selects_without_moving_then_cancel_restores_focus_history(self):
        boss = self.native_hover_boss()
        histories = {oid: tuple(tm.active_tab_history) for oid, tm in boss.os_window_map.items()}
        pane_history = tuple(self.other.windows.active_group_history)
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)):
            self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, False))
            boss.set_active_window.assert_not_called()
            self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
            self.assertIs(boss.active_window, self.other.active_window)
            self.assertIs(self.panes[0].tabref(), self.tab)
            Boss._finish_native_drag_focus(boss, True)
        self.assertIs(boss.active_window, self.panes[0])
        self.ae({oid: tuple(tm.active_tab_history) for oid, tm in boss.os_window_map.items()}, histories)
        self.ae(tuple(self.other.windows.active_group_history), pane_history)
        boss.add_os_window.assert_not_called()

    def test_native_hover_rejects_stale_sources_and_unsplittable_tab_drag(self):
        boss = self.native_hover_boss()
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)), \
                patch('kitty.boss.get_tab_being_dragged', return_value=(self.tab.id, True)):
            for oid, kind, identifier in ((99, 'pane', 10), (2, 'pane', 99),
                                          (2, 'tab', self.tab.id), (2, 'other', 10)):
                self.assertFalse(Boss.native_tab_drag_hover(boss, oid, kind, identifier, True))
            self.tab.windows.remove_window(self.panes[1])
            self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'tab', self.tab.id, False))
            boss.window_id_map.pop(10)
            self.assertFalse(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, False)):
            boss.window_id_map[10] = self.panes[0]
            self.assertFalse(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
        boss.set_active_window.assert_not_called()

    def test_native_hover_can_return_to_source_tab_before_release(self):
        boss = self.native_hover_boss()
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)):
            self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, False))
            self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
            self.assertIs(boss.active_window, self.other.active_window)
            # Moving back onto the tab the drag started from re-selects it
            # without cancelling the drag or losing the source pane.
            self.assertTrue(Boss.native_tab_drag_hover(boss, 1, 'pane', 10, False))
            self.assertTrue(Boss.native_tab_drag_hover(boss, 1, 'pane', 10, True))
            self.assertIs(boss.active_window, self.panes[0])
            self.assertIs(self.panes[0].tabref(), self.tab)
            Boss._finish_native_drag_focus(boss, False)
        self.assertIs(boss.active_window, self.panes[0])

    def test_native_hover_successful_cross_tab_move_keeps_destination_and_live_pane(self):
        for direction in ('left', 'right', 'top', 'bottom'):
            with self.subTest(direction=direction):
                self.reset_arrangement_world()
                boss = self.native_hover_boss()
                pane, target = self.panes[0], self.other.active_window
                attach = self.other.attach_windows
                self.other.attach_windows = Mock(side_effect=lambda windows, **kwargs: attach(windows))
                with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)):
                    self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
                    Boss._insert_window_in_direction(boss, pane, target, direction)
                    Boss._finish_native_drag_focus(boss, False)
                self.other.attach_windows.assert_called_once_with((pane,), next_to=target,
                    horizontal=direction in ('left', 'right'), after=direction in ('right', 'bottom'))
                self.assertIs(pane.tabref(), self.other)
                self.assertIs(self.other.windows.id_map[10], pane)
                self.assertIs(self.panes[1].tabref(), self.tab)
                self.assertIs(boss.active_window, self.other.active_window)
                boss.add_os_window.assert_not_called()

    def test_native_hover_cancel_after_source_or_target_closes_is_safe(self):
        for removed in (10, 12):
            with self.subTest(removed=removed):
                self.reset_arrangement_world()
                boss = self.native_hover_boss()
                with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)):
                    self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
                boss.window_id_map.pop(removed)
                if removed == 12:
                    boss.os_window_map.pop(2)
                Boss._finish_native_drag_focus(boss, True)
                self.assertIsNone(boss._native_drag_focus)

    def test_native_hover_drop_reset_restores_only_canceled_or_unchanged_drag(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                self.reset_arrangement_world()
                boss = self.native_hover_boss()
                boss.all_tab_managers = list(boss.os_window_map.values())
                boss._update_drag_over = Mock()
                for manager in boss.all_tab_managers:
                    manager.finish_tab_drag_hover = Mock()
                    manager.layout_tab_bar = Mock()
                boss._arrangement_history = SimpleNamespace(drag=object(), drag_changed=lambda unused: changed)
                with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)):
                    self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
                    self.assertTrue(Boss.native_tab_drag_hover(boss, 2, 'pane', 10, True))
                Boss._reset_drop_previews(boss)
                self.assertIs(boss.active_window, self.other.active_window if changed else self.panes[0])
                self.assertIsNone(boss._native_drag_focus)

    def test_native_tab_drop_preview_never_mutates_arrangement(self):
        boss = self.move_boss()
        boss.window_id_map = {10: self.panes[0]}
        boss.tab_for_id = lambda tid: self.tab if tid == self.tab.id else None
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)):
            for before in (False, True):
                self.ae(Boss.native_tab_pane_drop(boss, 1, 'pane', 10, before, False), 1)
                self.ae(Boss.native_tab_pane_drop(boss, 1, 'pane', 999, before, False), 0)
                self.ae(Boss.native_tab_pane_drop(boss, 999, 'pane', 10, before, False), 0)
        boss.add_os_window.assert_not_called()
        self.assertIs(self.panes[0].tabref(), self.tab)

    def test_native_tab_drop_clear_releases_content_preview(self):
        boss = self.move_boss()
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)):
            self.ae(Boss.native_tab_pane_drop(boss, 1, 'pane', 0, False, False), 0)
        self.tm.on_window_drop_move.assert_called_once_with()
        self.tm.on_tab_drop_move.assert_called_once_with()
        boss.add_os_window.assert_not_called()

    def test_native_tab_drop_commit_returns_live_destination(self):
        boss = self.move_boss()
        boss.window_id_map = {10: self.panes[0]}
        boss.tab_for_id = lambda tid: self.tab if tid == self.tab.id else None
        boss._reset_drop_previews = Mock()
        boss._pane_arrangement_history = lambda: SimpleNamespace(finish_drag=Mock())
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                patch('kitty.boss.set_window_being_dragged'), patch('kitty.boss.set_tab_being_dragged'):
            destination = Boss.native_tab_pane_drop(boss, 1, 'pane', 10, False, True)
        self.ae(destination, self.panes[0].os_window_id)
        self.assertNotEqual(destination, 1)
        boss.add_os_window.assert_called_once_with(tab_group_parent_os_window_id=1)
        self.assertIs(self.panes[1].tabref(), self.tab)

    def test_native_bar_drop_transfers_whole_tab_without_merging_its_panes(self):
        boss = self.move_boss()
        target = Manager(2)
        boss.os_window_map[2] = target
        boss.window_id_map = {10: self.panes[0], 11: self.panes[1]}
        boss.tab_for_id = lambda tid: self.tab if tid == self.tab.id else None
        boss._reset_drop_previews = Mock()
        boss._pane_arrangement_history = lambda: SimpleNamespace(finish_drag=Mock())
        original_layout = self.tab.current_layout
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)), \
                patch('kitty.boss.set_window_being_dragged'), patch('kitty.boss.set_tab_being_dragged'), \
                patch('kitty.tabs.detach_window'), patch('kitty.tabs.attach_window'), patch('kitty.tabs.set_tab_layout_name'):
            self.ae(Boss.native_tab_pane_drop(boss, 2, 'tab', self.tab.id, True, False), 2)
            boss.add_os_window.assert_not_called()
            destination = Boss.native_tab_pane_drop(boss, 2, 'tab', self.tab.id, True, True)
        self.assertNotEqual(destination, 2)
        self.assertIs(self.panes[0].tabref(), self.panes[1].tabref())
        self.assertIs(self.panes[0].tabref().current_layout, original_layout)
        boss.add_os_window.assert_called_once_with(tab_group_parent_os_window_id=2)

    def test_native_bar_drop_into_own_sole_tab_is_noop(self):
        boss = self.move_boss(sole=True)
        boss.window_id_map = {10: self.panes[0]}
        boss.tab_for_id = lambda tid: self.tab
        with patch('kitty.boss.is_macos', True), patch('kitty.boss.get_options', return_value=SimpleNamespace(macos_native_tabs=True)):
            for kind, identifier in (('pane', 10), ('tab', self.tab.id)):
                self.ae(Boss.native_tab_pane_drop(boss, 1, kind, identifier, False, True), 0)
        boss.add_os_window.assert_not_called()

    def test_undo_recreates_emptied_tab_without_new_child(self):
        original = self.tab.windows
        with self.history.transaction(self.boss):
            self.tm.tabs.remove(self.tab)
            self.other.windows.groups.extend(original.groups)
            self.other.windows.all_windows.extend(original.all_windows)
            self.other.windows.id_map.update(original.id_map)
            for pane in original:
                pane.change_tab(self.other)
            self.tm.active_tab = self.other
        self.assertTrue(self.history.undo(self.boss))
        restored = self.tm.tabs[0]
        self.ae(restored.sidebar_id, 'tab-1')
        self.ae(restored.name, 'original')
        self.ae(restored.created_in_session_name, 'live-session')
        self.assertIs(restored.windows.id_map[10], self.panes[0])
        self.assertIs(self.panes[0].tabref(), restored)
        self.ae(restored.current_layout.weights, [0.3, 0.7])

    def test_snapshot_is_independent_of_later_group_mutation(self):
        before = Arrangement(self.boss)
        self.tab.windows.groups[0].windows.clear()
        self.tab.current_layout.weights[0] = 0.9
        self.ae(before.managers[1].tabs[0].windows.groups[0].windows, [self.panes[0]])
        self.ae(before.managers[1].tabs[0].layouts['splits'][1]['weights'], [0.3, 0.7])

    def test_external_accepted_drop_never_detaches_live_pane(self):
        boss = SimpleNamespace(window_id_map={10: self.panes[0]}, tab_for_id=lambda tid: None, all_tab_managers=[],
                               awaiting_window_drop=False, _move_window_to=Mock(), _hide_force_shown_title_bars=Mock(),
                               _reset_drop_previews=Mock())
        data = {f'application/net.kovidgoyal.kitty-window-{os.getpid()}': b'10'}
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)), patch('kitty.boss.get_tab_being_dragged', return_value=(0, False)), \
                patch('kitty.boss.set_window_being_dragged'), patch('kitty.boss.set_tab_being_dragged'):
            Boss.on_drag_source_finished(boss, True, False, 'text/plain', 1, data, False, False)
        boss._move_window_to.assert_not_called()
        boss._reset_drop_previews.assert_called_once_with(restore_focus=True)

    def test_internal_source_finishes_before_drop_without_detaching_twice(self):
        boss = SimpleNamespace(awaiting_window_drop=False, _move_window_to=Mock(), _reset_drop_previews=Mock())
        data = {f'application/net.kovidgoyal.kitty-window-{os.getpid()}': b'10'}
        with patch('kitty.boss.get_window_being_dragged', return_value=(10, True)), patch('kitty.boss.get_tab_being_dragged', return_value=(0, False)):
            Boss.on_drag_source_finished(boss, False, False, '', 0, data, True, True)
        self.assertTrue(boss.awaiting_window_drop)
        boss._move_window_to.assert_not_called()
        boss._reset_drop_previews.assert_not_called()

    def test_multiple_undo_steps_preserve_each_layout(self):
        with self.history.transaction(self.boss):
            self.reorder()
        with self.history.transaction(self.boss):
            self.tab.current_layout.weights = [0.6, 0.4]
        self.assertTrue(self.history.undo(self.boss))
        self.ae(self.tab.current_layout.weights, [0.8, 0.2])
        self.assertTrue(self.history.undo(self.boss))
        self.ae(self.tab.current_layout.weights, [0.3, 0.7])
        self.ae(self.tm.tabs, [self.tab, self.other])

    def test_same_tab_move_is_noop_before_any_detachment(self):
        boss = SimpleNamespace(active_window=self.panes[0])
        self.tab.detach_window = Mock()
        Boss._move_window_to(boss, self.panes[0], target_tab_id=self.tab.id)
        self.tab.detach_window.assert_not_called()

    def test_duplicate_native_data_after_sidebar_commit_is_ignored(self):
        target = SimpleNamespace(on_window_drop=Mock())
        boss = SimpleNamespace(_finished_arrangement_drag=('pane', 10), os_window_map={1: target})
        data = {f'application/net.kovidgoyal.kitty-window-{os.getpid()}': b'10'}
        Boss.on_drop(boss, 1, data, True, 30, 40)
        target.on_window_drop.assert_not_called()

    def test_overlay_focus_change_remains_undoable(self):
        overlay = Pane(15, self.tab)
        self.tab.windows.groups[0].windows.append(overlay)
        self.tab.windows.all_windows.append(overlay)
        self.tab.windows.id_map[overlay.id] = overlay
        self.boss.window_id_map[overlay.id] = overlay
        with self.history.transaction(self.boss):
            self.reorder()
        self.tab.windows.groups[-1].windows.reverse()
        self.assertTrue(self.history.undo(self.boss))
        self.ae([p.id for p in self.tab.windows.groups[0].windows], [10, 15])

    def test_move_chooser_ignores_closed_target_tab(self):
        calls = []
        self.tab.effective_title, self.other.effective_title = 'Source', 'Destination'
        boss = SimpleNamespace(window_id_map={10: self.panes[0]}, os_window_map={1: self.tm},
                               tab_for_id=lambda tid: None, _choose_pane_entry=lambda *args: calls.append(args),
                               pane_arrangement_action=Mock(), _move_window_to=Mock())
        with patch('kitty.boss.get_os_window_title', return_value='Isolated'):
            Boss.move_pane(boss, 10)
        calls[0][2](999)
        self.ae(len(calls), 1)
        boss._move_window_to.assert_not_called()

    def test_move_chooser_omits_unsupported_directions(self):
        calls = []
        self.other.effective_title = 'Stack destination'
        self.tab.effective_title = 'Source'
        boss = SimpleNamespace(window_id_map={10: self.panes[0]}, os_window_map={1: self.tm},
                               tab_for_id=lambda tid: self.other if tid == 2 else None,
                               _choose_pane_entry=lambda *args: calls.append(args), pane_arrangement_action=Mock())
        with patch('kitty.boss.get_os_window_title', return_value='Isolated'), patch('kitty.layout.preview.pane_drop_rectangle', return_value=None):
            Boss.move_pane(boss, 10)
            calls[0][2](2)
        self.ae(calls[1][1], [('default', 'Default layout insertion')])

    def test_sidebar_cross_window_pane_into_moves_live_pane_to_owning_tab(self):
        target_tm = Manager(2)
        target = Tab(target_tm, 3)
        target_tm.tabs = [target]
        target_tm.active_tab = target
        pane = Pane(20, target)
        target.add(pane)
        target_tm.on_window_drop_move, target_tm.on_tab_drop_move = Mock(), Mock()
        history = SimpleNamespace(finish_drag=Mock())
        boss = SimpleNamespace(os_window_map={1: self.tm, 2: target_tm}, window_id_map={10: self.panes[0], 20: pane},
                               tab_for_id=lambda tid: None, _pane_arrangement_transaction=nullcontext,
                               _move_window_to=Mock(), _reset_drop_previews=Mock(), _pane_arrangement_history=lambda: history)
        with patch('kitty.boss.set_window_being_dragged'), patch('kitty.boss.set_tab_being_dragged'):
            self.assertTrue(Boss.sidebar_pane_drop(boss, 2, 20, 'pane', 10, 'into', False))
            boss._move_window_to.assert_not_called()
            self.assertTrue(Boss.sidebar_pane_drop(boss, 2, 20, 'pane', 10, 'into', True))
        boss._move_window_to.assert_called_once_with(self.panes[0], target_tab_id=3)
        history.finish_drag.assert_called_once_with(boss, True)

    def test_sidebar_same_tab_into_is_rejected_without_mutation(self):
        self.tm.on_window_drop_move, self.tm.on_tab_drop_move = Mock(), Mock()
        boss = SimpleNamespace(os_window_map={1: self.tm}, window_id_map={p.id: p for p in self.panes},
                               tab_for_id=lambda tid: None, _move_window_to=Mock())
        self.assertFalse(Boss.sidebar_pane_drop(boss, 1, 11, 'pane', 10, 'into', True))
        boss._move_window_to.assert_not_called()
