#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

"""Read-only, metadata-only agent diagnostics in the existing terminal pager."""

from typing import Any

from .agent_integration import AGENTS, inspect_integration
from .agent_manifest import manifests
from .agent_provider import OPENCODE_CAPABILITIES
from .agent_service import service_for
from .agents import AgentState, resume_argv_for
from .rc.agent import explain_agent
from .utils import sanitize_control_codes


def agent_state_label(state: AgentState | str) -> str:
    """Human presentation labels, never claims about task success."""
    return {
        'idle': 'Idle',
        'working': 'Working',
        'blocked': 'Needs input',
        'done': 'Turn ended',
        'error': 'Turn failed',
        'unknown': 'Unknown',
    }.get(state, 'Unknown')


def agent_support_matrix() -> tuple[dict[str, Any], ...]:
    """Generate support claims from shipped metadata, not a CLI certification list."""
    registry = {agent.id: agent for agent in AGENTS}
    known = {manifest.id: manifest for manifest in manifests().values()}
    result = []
    for agent_id in sorted(known.keys() | registry.keys()):
        manifest = known.get(agent_id)
        integration = registry.get(agent_id)
        kind = integration.integration_kind if integration is not None else 'unavailable'
        reporter = kind in ('hook', 'native', 'tui-plugin')
        result.append({
            'agent': agent_id,
            'recognized': manifest is not None,
            'aliases': manifest.aliases if manifest is not None else (),
            'screen_rules': len(manifest.rules) if manifest is not None else 0,
            'status_authority': manifest.authority.value if manifest is not None else 'full_lifecycle',
            'session_reporter': kind,
            'reporter_available': reporter,
            'resume': manifest.resume is not None if manifest is not None else False,
            'session_reference': 'validated session id or absolute session path' if agent_id in ('pi', 'omp') else 'validated session id',
            'provider_observations': tuple(sorted(OPENCODE_CAPABILITIES)) if agent_id == 'opencode' else (),
            # Install inspection is explicitly scoped to Kitty's current process
            # environment, not the selected foreground process (which can be remote).
            'installation': inspect_integration(integration).state if integration is not None else 'unsupported',
        })
    return tuple(result)


def format_agent_diagnostics(boss: Any, window: Any = None) -> str:
    """Build a shareable report without terminal text, config contents or provider payloads."""
    window = window if window is not None else boss.active_window
    explained = explain_agent(boss, window) if window is not None else None
    lines = [
        'Agent diagnostics (read-only)',
        '',
        'No screen text, history, prompts, credentials, environment values or session contents are included.',
        'Live detector evidence may be read for state arbitration; no history is requested.',
        'Nothing is installed or changed by this report.',
        '',
        'Selected window',
    ]
    if explained is None:
        lines.append('No recognized foreground agent in the selected window.')
    else:
        record = explained['record']
        execution = explained['execution']
        presentation = explained['presentation']
        screen = explained['screen']
        inspected = service_for(boss).inspect(window)
        provider = inspected.get('provider') or {}
        lines.extend((
            f"Agent: {record['agent']} (window {record['window_id']})",
            f"Live arbitration: {agent_state_label(execution['state'])} [{execution['state']}; source: {execution['source']}]",
            f"Presentation: {agent_state_label(presentation['state'])} [{presentation['state']}; source: {presentation['source']}]",
            f"Unread turn completion: {'yes' if presentation['unread_completion'] else 'no'} (matching identity only)",
            f"Unread source: {presentation['unread_source'] or 'none'}",
            'Task outcome: unknown; source: ' + explained['task_outcome']['source'],
            explained['task_outcome']['explanation'],
            f"Status authority: {explained['authority']}",
            f"Screen detector: {screen['state']}; source: {screen['source']}; rule: {screen['rule'] or 'none'}; skipped: {screen['skipped']}",
            f"Root session reference: {'reported' if record['session_id'] else 'not reported'} (value omitted)",
            f"Scoped status records: {len(explained['status_scope']['matched_ids'])} matched; {len(explained['status_scope']['ignored_ids'])} ignored",
            f"Resume reference accepted by manifest: {'yes' if resume_argv_for(record['agent'], record['session_id']) else 'no'}",
            f"Provider observation: {'connected' if provider.get('connected') else 'not connected'}; source: {inspected['state_source']}",
            'Provider observations do not establish task success or enable automatic approval.',
        ))
    lines.extend((
        '',
        'Generated support matrix',
        'This describes shipped recognition/rules/adapters, not a claim that every CLI version was tested.',
        'Installation status below is for the current Kitty process environment only; it is not proof of the selected agent configuration.',
        'Current means generated integration assets match local files, not that a running CLI loaded them.',
        'Resume requires a manifest command, an available CLI, a valid reported session reference and accessible session data.',
        'Session reporters marked adapter-required/plugin-required are not installed by Kitty.',
        'Provider actions: observation-only; semantic approve/answer/cancel_confirm are unsupported.',
        'Terminal focus/input/cancel are separate explicit user actions, not provider confirmations.',
        '',
    ))
    for row in agent_support_matrix():
        aliases = ', '.join(row['aliases']) or 'none'
        observations = ', '.join(row['provider_observations']) or 'none'
        lines.extend((
            f"{row['agent']}: recognized={'yes' if row['recognized'] else 'no'}; aliases={aliases}",
            f"  Screen rules: {row['screen_rules']}; status authority: {row['status_authority']}",
            f"  Session reporter: {row['session_reporter']}; available={'yes' if row['reporter_available'] else 'no'}; installation={row['installation']}",
            f"  Resume command: {'declared' if row['resume'] else 'not declared'}; requires {row['session_reference']}",
            f"  Provider observations: {observations}; provider actions: observation-only",
        ))
    return '\n'.join(sanitize_control_codes(line).replace('\n', ' ') for line in lines) + '\n'


def show_agent_diagnostics(boss: Any, window: Any = None) -> None:
    """Display diagnostics using Kitty's configured pager, including for non-agents."""
    selected = window if window is not None else boss.active_window
    report = format_agent_diagnostics(boss, selected)
    # display_scrollback creates its overlay in the active tab. The selected
    # agent can belong to another tab; keep diagnosis and pager anchor separate.
    anchor = boss.active_window
    if anchor is None:
        boss.show_error('Agent diagnostics', report)
    else:
        boss.display_scrollback(anchor, report, title='Agent diagnostics', report_cursor=False)
