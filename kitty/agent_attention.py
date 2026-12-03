#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

from typing import TYPE_CHECKING

from .agents import AgentSnapshot, AgentState, agent_identity
from .child import cached_process_data
from .utils import sanitize_control_codes

if TYPE_CHECKING:
    from .boss import Boss
    from .window import Window


def attention_reason(snapshot: AgentSnapshot, tracker: object) -> str:
    if snapshot.state is AgentState.blocked:
        return 'Needs input'
    if snapshot.state is AgentState.error:
        return 'Turn failed'
    if snapshot.window_id in getattr(tracker, 'unseen_done', ()):
        return 'Unread turn ended · result not verified'
    return ''


def attention_agents(boss: 'Boss') -> tuple[tuple['Window', AgentSnapshot, tuple[object, ...], str], ...]:
    """Observe current windows without relying on a visible sidebar or old rows."""
    result = []
    with cached_process_data():
        for window in tuple(boss.all_windows):
            snapshot = boss.agent_tracker.observe(window)
            if snapshot is not None and (reason := attention_reason(snapshot, boss.agent_tracker)):
                result.append((window, snapshot, agent_identity(window), reason))
    # Stable within each class; never reorder the regular sidebar.
    result.sort(key=lambda item: item[1].state is not AgentState.blocked)
    return tuple(result)


def activate_attention_agent(boss: 'Boss', window: 'Window', identity: tuple[object, ...]) -> bool:
    with cached_process_data():
        if boss.window_id_map.get(window.id) is not window or agent_identity(window) != identity:
            return False
        snapshot = boss.agent_tracker.observe(window)
        if snapshot is None or not attention_reason(snapshot, boss.agent_tracker):
            return False
        target = boss.set_active_window(window, switch_os_window_if_needed=True)
        if target is None:
            return False
        from .constants import is_macos
        if is_macos:
            from .fast_data_types import set_agents_sidebar_focus
            set_agents_sidebar_focus(target, False)
        # Clear unread only after focus really reached this terminal.
        boss.agent_tracker.mark_seen(window.id, explicit=True)
        boss.agent_tracker.mark_dirty(window.id)
        boss.flush_agent_sidebar_updates()
        return True


def focus_next_agent(boss: 'Boss') -> None:
    candidates = attention_agents(boss)
    if not candidates:
        boss.ring_bell_if_allowed()
        return
    index = next((i + 1 for i, item in enumerate(candidates) if item[0] is boss.active_window), 0)
    window, _, identity, _ = candidates[index % len(candidates)]
    if not activate_attention_agent(boss, window, identity):
        boss.ring_bell_if_allowed()


def choose_attention_agent(boss: 'Boss') -> None:
    candidates = attention_agents(boss)
    if not candidates:
        boss.show_error('No agents need attention', 'No observed input requests, failed turns or unread turn endings. Unknown state is not proof of success.')
        return

    def chosen(index: int | str | None) -> None:
        if not isinstance(index, int):
            return
        window, _, identity, _ = candidates[index]
        if not activate_attention_agent(boss, window, identity):
            boss.show_error('Agent changed', 'The agent exited, changed conversation, or no longer needs attention. Open the list again.')

    boss.choose_entry('Agents needing attention', (
        (i, sanitize_control_codes(f'{reason} · {snapshot.agent} · {snapshot.title} · {snapshot.cwd}').replace('\n', ' '))
        for i, (_, snapshot, _, reason) in enumerate(candidates)
    ), chosen, subtitle='Open a terminal; never approves or answers.')
