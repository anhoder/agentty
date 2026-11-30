#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

import json
from dataclasses import replace
from typing import Any

from kitty.agent_manifest import StateAuthority, authority_for, detect
from kitty.agent_service import service_for
from kitty.agents import (
    AgentSnapshot, _reported_state, agent_event_cursor, agent_identity, detect_agent, session_id_of_window, snapshot_for_window, status_scope,
)

from .base import (
    MATCH_WINDOW_OPTION,
    ArgsType,
    Boss,
    PayloadGetType,
    PayloadType,
    RCOptions,
    RemoteCommand,
    RemoteControlErrorWithoutTraceback,
    ResponseType,
    Window,
)


def agent_record(snapshot: AgentSnapshot, window: Window) -> dict[str, Any]:
    return {
        'id': snapshot.window_id,
        'window_id': snapshot.window_id,
        'agent': snapshot.agent,
        'state': snapshot.state.value,
        'title': snapshot.title,
        'cwd': snapshot.cwd,
        'session_id': snapshot.session_id,
        'generation': snapshot.generation,
        'focused': bool(window.is_focused),
    }


def _matching_cache(boss: Boss, window: Window, snapshot: AgentSnapshot) -> bool:
    tracker = boss.agent_tracker
    cached = tracker.snapshot_for(window.id)
    return (
        cached is not None
        and cached.agent == snapshot.agent
        and cached.session_id == snapshot.session_id
        and tracker.identities.get(window.id, agent_identity(window)) == agent_identity(window)
    )


def _query_snapshot(boss: Boss, window: Window) -> AgentSnapshot | None:
    tracker = boss.agent_tracker
    live_agent = detect_agent(window.child.foreground_processes)
    if live_agent is None:
        return None
    session_id = session_id_of_window(window, live_agent)
    cached = tracker.snapshot_for(window.id)
    identity_matches = tracker.identities.get(window.id, agent_identity(window)) == agent_identity(window)
    if cached is not None and cached.agent == live_agent and cached.session_id == session_id and identity_matches:
        # Preserve presentation holds, but never stale window/session metadata.
        current, _ = snapshot_for_window(window, previous=cached.state)
        return replace(current, state=cached.state, generation=cached.generation) if current is not None else None
    # Read-only queries do not publish snapshots or consume presentation flags.
    current = tracker.live_snapshot(window)[0]
    generation = tracker.generations.get(window.id, 0) + (0 if window.id in tracker.identities and identity_matches else 1)
    return replace(current, generation=generation) if current is not None else None


def explain_agent(boss: Boss, window: Window, current: AgentSnapshot | None = None) -> dict[str, Any] | None:
    """Explain existing arbitration and presentation without publishing tracker state."""
    current = current if current is not None else _query_snapshot(boss, window)
    if current is None:
        return None
    tracker = boss.agent_tracker
    matching_cache = _matching_cache(boss, window, current)
    cached = tracker.snapshot_for(window.id)
    screen = window.agent_detection_snapshot()
    match = detect(current.agent, screen)
    candidate, visible_idle = snapshot_for_window(window, screen, current.state)
    statuses = window.program_status.as_list()
    scope = status_scope(statuses, current.session_id, current.agent)
    reported = _reported_state(statuses, current.session_id, current.agent)
    authority = authority_for(current.agent)
    if reported is not None and authority is StateAuthority.full_lifecycle:
        source = 'program_status'
    elif match.manifest is None or not match.manifest.rules:
        source = 'program_status' if reported is not None else 'no_evidence'
    elif match.skipped:
        source = 'previous_state'
    elif match.rule is not None:
        source = 'agent_detection_snapshot'
    else:
        source = 'program_status' if reported is not None else 'screen_default'
    scoped_error = source == 'program_status' and candidate is not None and candidate.state.value == 'error'
    unread = matching_cache and window.id in tracker.unseen_done
    record = agent_record(current, window)
    record['cursor'] = agent_event_cursor(boss)
    return {
        'record': record,
        'state_source': 'tracker_cache' if matching_cache else 'live_observation',
        'tracker_state': cached.state.value if matching_cache else None,
        'arbitrated_state': candidate.state.value if candidate is not None else None,
        'execution': {'state': candidate.state.value if candidate is not None else None, 'source': source},
        'presentation': {
            'state': current.state.value,
            'source': 'tracker_cache' if matching_cache else 'live_observation',
            'unread_completion': unread,
            'unread_source': 'tracker.unseen_done' if unread else None,
        },
        'task_outcome': {
            'value': 'unknown',
            'source': 'program_status.error' if scoped_error else 'not_established',
            'explanation': (
                'An authoritative scoped error report indicates a failed turn, not successful completion.' if scoped_error else
                'Done means a turn ended or was reported done; idle and done do not establish task success.'
            ),
        },
        'authority': authority.value,
        'status_scope': scope,
        'visible_idle': visible_idle,
        'screen': {
            'source': 'agent_detection_snapshot',
            'state': match.state.value,
            'manifest': match.manifest.id if match.manifest is not None else None,
            'rule': match.rule.id if match.rule is not None else None,
            'region': match.rule.region if match.rule is not None else None,
            'priority': match.rule.priority if match.rule is not None else None,
            'evidence': match.evidence,
            'skipped': match.skipped,
        },
    }


class Agent(RemoteCommand):
    protocol_spec = __doc__ = """
    action+/choices.list.get.explain.read.inspect: Read-only operation to perform
    match/str: Window selector using the existing window matching syntax
    self/bool: Select the window the command was run in
    extent/choices.detection.visible: Text source for read
    """
    short_desc = 'Inspect agents without sending input or changing their state'
    desc = """Return stable JSON describing agents. ACTION is list, get, explain, read or inspect.
List defaults to all live windows and omits non-agents. Other actions require exactly
one selected window (the command window or active window by default), and return
JSON null for a non-agent. Use --match id:NUMBER to select a particular window.
Records use window ids as their ids: these are window-level targets, not stable
agent lifecycle ids. Every query checks the current foreground process identity.
Only a cached snapshot of the same agent type supplies the record state; window
metadata is live. Otherwise state comes from live screen/report arbitration with
no previous state. Cached None never hides a newly started agent. Same-type process
restarts cannot be distinguished by this window-level identity check.
Queries never refresh the global tracker or change its dirty/debounce state.
Explain labels the record state source (tracker_cache or live_observation), and
separates live arbitration from presentation holds and identity-scoped unread
completion. Done means a turn ended, not task success; task outcome remains unknown,
including after a failed turn reported as error. Cached state can lag live evidence;
use explain to observe this distinction.
Read defaults to the live detection screen; the visual screen can show scrollback
when scrolled. For bounded terminal history use agent-read. Neither command reads
agent session files or promises a complete conversation transcript."""
    options_spec = (
        MATCH_WINDOW_OPTION
        + """

--self
type=bool-set
Select the window the command is run in, including for list.


--extent
choices=detection,visible
default=detection
Text to return for read. detection is the live screen independent of scroll
position; visible is the current visual screen. Neither includes full scrollback.
"""
    )
    args = RemoteCommand.Args(
        spec='ACTION',
        count=1,
        json_field='action',
        completion=RemoteCommand.CompletionSpec.from_string('type:keyword kwds:list,get,explain,read,inspect'),
    )

    def message_to_kitty(self, global_opts: RCOptions, opts: Any, args: ArgsType) -> PayloadType:
        if len(args) != 1 or args[0] not in ('list', 'get', 'explain', 'read', 'inspect'):
            self.fatal('agent requires one action: list, get, explain, read or inspect')
        return {'action': args[0], 'match': opts.match, 'self': opts.self, 'extent': opts.extent}

    def response_from_kitty(self, boss: Boss, window: Window | None, payload_get: PayloadGetType) -> ResponseType:
        action = payload_get('action')
        if action not in ('list', 'get', 'explain', 'read', 'inspect'):
            raise RemoteControlErrorWithoutTraceback('Invalid agent action: expected list, get, explain, read or inspect')
        extent = payload_get('extent')
        if action == 'read' and extent not in ('detection', 'visible'):
            raise RemoteControlErrorWithoutTraceback('Invalid agent read extent: expected detection or visible')
        if action == 'list' and not payload_get('match') and not payload_get('self'):
            windows = list(boss.all_windows)
        else:
            windows = self.windows_for_match_payload(boss, window, payload_get)
        if action != 'list' and len(windows) != 1:
            raise RemoteControlErrorWithoutTraceback('agent action requires exactly one window; use --match id:NUMBER')

        if action == 'list':
            records = [agent_record(s, w) for w in sorted(windows, key=lambda w: w.id) if (s := _query_snapshot(boss, w)) is not None]
            for record in records:
                record['cursor'] = agent_event_cursor(boss)
            return json.dumps(records, sort_keys=True)
        selected = windows[0]
        current = _query_snapshot(boss, selected)
        result: Any = None
        if current is not None:
            result = agent_record(current, selected)
            result['cursor'] = agent_event_cursor(boss)
            if action == 'inspect':
                result.update(service_for(boss).inspect(selected))
            if action == 'explain':
                result = explain_agent(boss, selected, current)
            elif action == 'read':
                text = '\n'.join(selected.agent_detection_snapshot().lines) if extent == 'detection' else selected.as_text()
                result = {
                    'record': result,
                    'extent': extent,
                    'source': 'agent_detection_snapshot' if extent == 'detection' else 'window.as_text',
                    'text': text,
                }
        return json.dumps(result, sort_keys=True)


agent = Agent()
