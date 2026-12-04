#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

from copy import copy, deepcopy
from typing import cast

from kitty.types import WindowGeometry
from kitty.typing_compat import EdgeLiteral, WindowType
from kitty.window_list import WindowGroup, WindowList

from .base import DragOverlayMode, Layout, lgd, outer_region_of

PaneSwitcherRow = tuple[int, str, tuple[float, float, float, float], tuple[int, int, int, int]]


class PreviewWindow:
    """Read decoration settings from a pane, but never apply layout to its terminal."""

    def __init__(self, window: WindowType) -> None:
        self.window = window
        self.geometry = window.geometry
        self.is_visible_in_layout = window.is_visible_in_layout
        self.show_title_bar = window.show_title_bar
        self.pane_controls_visible = getattr(window, 'pane_controls_visible', False)

    def __getattr__(self, name: str) -> object:
        return getattr(self.window, name)

    def set_geometry(self, geometry: WindowGeometry) -> None:
        self.geometry = geometry

    def set_visible_in_layout(self, visible: bool) -> None:
        self.is_visible_in_layout = visible

    def focus_changed(self, focused: bool) -> None:
        pass


def preview_windows(windows: WindowList) -> WindowList:
    """Copy only mutable layout state, retaining group IDs and overlay ordering."""
    panes: dict[int, WindowType] = {}
    groups: dict[int, WindowGroup] = {}

    def pane(window: WindowType) -> WindowType:
        if window.id not in panes:
            panes[window.id] = cast(WindowType, PreviewWindow(window))
        return panes[window.id]

    def group(original: WindowGroup) -> WindowGroup:
        if original.id not in groups:
            clone = groups[original.id] = copy(original)
            clone.windows = [pane(w) for w in original]
            clone.docks = [group(g) for g in original.docks]
        return groups[original.id]

    ans = copy(windows)
    ans.groups = [group(g) for g in windows.groups]
    ans.tab_docks = [group(g) for g in windows.tab_docks]
    ans.os_window_docks = [group(g) for g in windows.os_window_docks]
    ans.orphaned_docks = [group(g) for g in windows.orphaned_docks]
    ans.all_windows = [pane(w) for w in windows]
    ans.id_map = {wid: pane(w) for wid, w in windows.id_map.items()}
    return ans


def pane_switcher_rows(windows: WindowList, layout: Layout | None) -> list[PaneSwitcherRow]:
    """Return original-layout rectangles and neighbors without resizing real panes.

    Both axes use the same normalization scale, preserving the canvas aspect.
    A stack-only tab has no spatial layout and uses zero rectangles instead.
    """
    if layout is None or layout.only_active_window_visible:
        return [(w.id, w.title, (0., 0., 0., 0.), (0, 0, 0, 0))
                for g in windows.groups if (w := windows.window_for_id(g.active_window_id)) is not None]

    probe = type(layout)(layout.os_window_id, layout.tab_id, layout.full_name.partition(':')[2])
    state = deepcopy(layout.layout_state())
    state['opts'] = layout.layout_opts.serialized()
    probe.set_layout_state(state, lambda gid: gid)
    isolated = preview_windows(windows)
    saved_globals = vars(lgd).copy()
    try:
        probe(isolated)
        area = lgd.central
        scale = max(1, area.width, area.height)
        group_panes = {g.id: g.active_window_id for g in isolated.groups}
        recency = {gid: i for i, gid in enumerate(windows.active_group_history)}
        rows: list[PaneSwitcherRow] = []
        for g in isolated.groups:
            w = isolated.window_for_id(g.active_window_id)
            if w is None or g.allocated_geometry is None:
                continue
            rect = outer_region_of(g.allocated_geometry)
            neighbors = probe.neighbors_for_window(w, isolated)
            targets = []
            edges: tuple[EdgeLiteral, ...] = ('left', 'top', 'right', 'bottom')
            for edge in edges:
                candidates = [gid for gid in neighbors.get(edge, ()) if gid in group_panes]
                target = max(candidates, key=lambda gid: recency.get(gid, -1)) if candidates else 0
                targets.append(group_panes.get(target, 0))
            rows.append((w.id, w.title,
                         ((rect.left - area.left) / scale, (rect.top - area.top) / scale, rect.width / scale, rect.height / scale),
                         (targets[0], targets[1], targets[2], targets[3])))
        return rows
    finally:
        vars(lgd).clear()
        vars(lgd).update(saved_globals)


def pane_drop_rectangle(
    windows: WindowList, layout: Layout, window: WindowType, target: WindowType, direction: EdgeLiteral,
) -> tuple[int, int, int, int] | None:
    """Highlight one edge of the current target pane, never a future reflowed layout."""
    if window is target or layout.only_active_window_visible or not target.is_visible_in_layout:
        return None
    target_group = windows.group_for_window(target)
    if target_group is None or target_group.dock is not None:
        return None
    source_group = windows.group_for_window(window) if window.id in windows.id_map else None
    if source_group is not None and (source_group is target_group or source_group.dock is not None):
        return None
    horizontal = direction in ('left', 'right')
    mode = layout.drag_overlay_mode
    if mode is DragOverlayMode.full or (mode is DragOverlayMode.axis_x and not horizontal) or (mode is DragOverlayMode.axis_y and horizontal):
        return None
    g = target.geometry
    if (horizontal and g.xnum < 2) or (not horizontal and g.ynum < 2 * (1 + int(target.show_title_bar))):
        return None
    left, top, right, bottom = g.left, g.top, g.right, g.bottom
    if direction == 'left':
        right = (left + right) // 2
    elif direction == 'right':
        left = (left + right) // 2
    elif direction == 'top':
        bottom = (top + bottom) // 2
    else:
        top = (top + bottom) // 2
    return (left, top, right, bottom) if right > left and bottom > top else None
