#!/usr/bin/env python
# License: GPL v3 Copyright: 2026, kitty contributors

from collections import deque
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass
from typing import Any, Iterator
from weakref import ref


def clone_group(group: Any) -> Any:
    ans = copy(group)
    ans.windows = list(group.windows)
    ans.docks = [clone_group(g) for g in group.docks]
    return ans


def clone_windows(windows: Any, os_docks: list[Any]) -> Any:
    ans = copy(windows)
    ans.all_windows = list(windows.all_windows)
    ans.id_map = dict(windows.id_map)
    ans.groups = [clone_group(g) for g in windows.groups]
    ans.tab_docks = [clone_group(g) for g in windows.tab_docks]
    ans.orphaned_docks = [clone_group(g) for g in windows.orphaned_docks]
    ans.os_window_docks = os_docks
    ans.active_group_history = deque(windows.active_group_history, 64)
    return ans


def structural_layout(state: dict[str, Any]) -> dict[str, Any]:
    ans = deepcopy(state)
    windows = ans.get('all_windows', {})
    windows.pop('active_group_idx', None)
    windows.pop('active_group_history', None)
    for group in windows.get('window_groups', ()):
        group['window_ids'] = tuple(sorted(group['window_ids']))
    return ans


def group_signature(group: Any) -> tuple[Any, ...]:
    return (group.id, tuple(sorted(w.id for w in group)), group.dock, group.dock_scope, tuple(group_signature(g) for g in group.docks))


@dataclass
class TabState:
    tab: Any
    windows: Any
    layouts: dict[str, tuple[Any, dict[str, Any]]]
    metadata: dict[str, Any]

    @classmethod
    def capture(cls, tab: Any, os_docks: list[Any]) -> 'TabState':
        layouts = {name: (layout, deepcopy(layout.serialize(tab.windows))) for name, layout in tab._used_layouts.items()}
        metadata = {name: copy(getattr(tab, name)) for name in (
            'name', 'cwd', 'created_in_session_name', 'sidebar_id', 'enabled_layouts', '_current_layout_name', '_last_used_layout',
        )}
        return cls(tab, clone_windows(tab.windows, os_docks), layouts, metadata)

    def signature(self) -> tuple[Any, ...]:
        w = self.windows
        return (
            self.metadata['sidebar_id'], self.metadata['_current_layout_name'], tuple(self.metadata['enabled_layouts']),
            self.metadata['name'], self.metadata['cwd'], self.metadata['created_in_session_name'],
            tuple(group_signature(g) for g in (*w.groups, *w.tab_docks, *w.orphaned_docks)),
            tuple((name, structural_layout(state)) for name, (_, state) in sorted(self.layouts.items())),
        )


@dataclass
class ManagerState:
    manager: Any
    tabs: list[TabState]
    docks: list[Any]
    active: str
    history: tuple[str, ...]
    session: str


class Arrangement:
    """An in-memory arrangement, retaining live Window objects, never child commands.

    Layouts and group containers are copied; screens, child processes and their
    session identities are not. Focus is restored but is not an invalidation event.
    """

    def __init__(self, boss: Any):
        self.managers: dict[int, ManagerState] = {}
        self.focus = getattr(getattr(boss, 'active_window', None), 'id', 0)
        for oid, tm in boss.os_window_map.items():
            docks = [clone_group(g) for g in tm.os_window_docks]
            tabs = [TabState.capture(t, docks) for t in tm.tabs]
            ids = {t.id: t.sidebar_id for t in tm.tabs}
            self.managers[oid] = ManagerState(
                tm, tabs, docks, getattr(tm.active_tab, 'sidebar_id', ''),
                tuple(ids[tid] for tid in tm.active_tab_history if tid in ids), tm.created_in_session_name,
            )

    def signature(self) -> tuple[Any, ...]:
        return tuple((oid, tuple(t.signature() for t in m.tabs), tuple(group_signature(g) for g in m.docks))
                     for oid, m in self.managers.items() if m.tabs or m.docks)

    def restore(self, boss: Any) -> None:
        from .fast_data_types import NO_CLOSE_REQUESTED, attach_window, detach_window, mark_os_window_for_close, set_tab_layout_name
        from .window_list import WindowList

        # Recreate emptied containers with no initial process. Native IDs can change;
        # sidebar/session identities and every live Window remain the same.
        managers = {}
        for oid, state in self.managers.items():
            tm = boss.os_window_map.get(oid)
            if tm is None:
                tm = boss._new_os_window_for_session(state.session)
            else:
                mark_os_window_for_close(tm.os_window_id, NO_CLOSE_REQUESTED)
            managers[oid] = tm
        existing_tabs = [t for tm in boss.os_window_map.values() for t in tm.tabs]
        for tab in existing_tabs:
            for window in tab:
                detach_window(tab.os_window_id, tab.id, window.id)
            # Discard containers after native detachment so tab creation cannot
            # park or detach already transferred docks a second time.
            tab.windows = WindowList(tab, tab.windows.os_window_docks)
        restored_tabs = set()
        for oid, state in self.managers.items():
            tm = managers[oid]
            # Create all empty Tabs before restoring any dock/window ownership:
            # new_tab changes the active Tab and normally reparents OS docks.
            tm.os_window_docks.clear()
            tm._os_window_docks_host = None
            tm._os_window_docks_parked = False
            order = []
            by_identity = {t.sidebar_id: t for t in tm.tabs}
            for saved in state.tabs:
                sid = saved.metadata['sidebar_id']
                if sid not in by_identity:
                    by_identity[sid] = tm.new_tab(empty_tab=True)
            tm.os_window_docks[:] = [clone_group(g) for g in state.docks]
            for saved in state.tabs:
                tab = by_identity[saved.metadata['sidebar_id']]
                restored_tabs.add(tab)
                order.append(tab.id)
                for name, value in saved.metadata.items():
                    if name != 'sidebar_id':
                        setattr(tab, name, copy(value))
                tab.restore_sidebar_id(saved.metadata['sidebar_id'])
                tab.windows = clone_windows(saved.windows, tm.os_window_docks)
                tab.windows.change_tab(tab)
                for window in tab.windows:
                    window.change_tab(tab)
                    attach_window(tab.os_window_id, tab.id, window.id)
                tab._used_layouts = {name: layout for name, (layout, _) in saved.layouts.items()}
                for name, (layout, data) in saved.layouts.items():
                    layout.set_owner(tab.os_window_id, tab.id)
                    layout.unserialize(deepcopy(data), tab.windows, lambda wl: {w.id: w.id for w in wl},
                                       apply_to_window_list=name == tab._current_layout_name)
                tab.current_layout = tab._used_layouts[tab._current_layout_name]
                set_tab_layout_name(tab.os_window_id, tab.id, tab.current_layout.name)
                tab.active_window_changed()
                tab.relayout()
            host = next((t for t in tm.tabs if t.windows.hosts_os_window_docks), None)
            tm._os_window_docks_host = ref(host) if host is not None else None
            # Remove obsolete containers only after their live windows belong to
            # their restored owners. Never ask their destroy path to close a child.
            for tab in tuple(tm.tabs):
                if tab not in restored_tabs:
                    tab.windows.all_windows.clear()
                    tab.windows.id_map.clear()
                    tab.windows.groups.clear()
                    tab.windows.tab_docks.clear()
                    tab.windows.orphaned_docks.clear()
                    tab.windows.hosts_os_window_docks = False
                    tm.remove(tab)
            tm.apply_tab_ordering(order)
            by_identity = {t.sidebar_id: t for t in tm.tabs}
            if state.active in by_identity:
                tm.set_active_tab(by_identity[state.active])
            tm.active_tab_history = deque(by_identity[sid].id for sid in state.history if sid in by_identity)
            tm.mark_tab_bar_dirty()
        for tm in tuple(boss.os_window_map.values()):
            if tm not in managers.values():
                for tab in tuple(tm.tabs):
                    tab.windows.all_windows.clear()
                    tab.windows.id_map.clear()
                    tab.windows.groups.clear()
                    tab.windows.tab_docks.clear()
                    tab.windows.orphaned_docks.clear()
                    tab.windows.hosts_os_window_docks = False
                    tm.remove(tab)
                boss.mark_os_window_for_close(tm.os_window_id)
        if self.focus and (window := boss.window_id_map.get(self.focus)) is not None:
            boss.set_active_window(window, switch_os_window_if_needed=True)
        # Restoring OS focus can append history; restore history last.
        for oid, state in self.managers.items():
            tm = managers[oid]
            by_identity = {t.sidebar_id: t for t in tm.tabs}
            tm.active_tab_history = deque(by_identity[sid].id for sid in state.history if sid in by_identity)
            for saved in state.tabs:
                tab = by_identity[saved.metadata['sidebar_id']]
                tab.windows.active_group_history = deque(saved.windows.active_group_history, 64)
                tab.windows._active_group_idx = saved.windows._active_group_idx
                tab.windows._active_dock_id = saved.windows._active_dock_id


class ArrangementHistory:
    def __init__(self) -> None:
        self.entries: deque[tuple[Arrangement, tuple[Any, ...]]] = deque(maxlen=20)
        self.depth = 0
        self.restoring = False
        self.drag: Arrangement | None = None

    def drag_changed(self, boss: Any) -> bool:
        return self.drag is not None and self.drag.signature() != Arrangement(boss).signature()

    def begin_drag(self, boss: Any) -> None:
        self.drag = Arrangement(boss)

    def finish_drag(self, boss: Any, commit: bool) -> None:
        before, self.drag = self.drag, None
        if before is not None and commit:
            self.record(boss, before)

    def record(self, boss: Any, before: Arrangement) -> None:
        after = Arrangement(boss).signature()
        if before.signature() != after:
            self.entries.append((before, after))

    @contextmanager
    def transaction(self, boss: Any) -> Iterator[None]:
        if self.restoring or self.depth or self.drag is not None:
            yield
            return
        before = Arrangement(boss)
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
            self.record(boss, before)

    def undo(self, boss: Any) -> bool:
        if not self.entries:
            return False
        before, after = self.entries.pop()
        if self.drag is not None or Arrangement(boss).signature() != after:
            self.entries.clear()
            return False
        self.restoring = True
        try:
            with boss.suppress_focus_change_events():
                before.restore(boss)
            if self.entries:
                # Empty native IDs may be recreated. Older snapshots are still
                # valid only against the successfully restored arrangement.
                previous, _ = self.entries[-1]
                self.entries[-1] = previous, Arrangement(boss).signature()
        finally:
            self.restoring = False
        return True
