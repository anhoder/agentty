#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import json
import shlex
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.agents import AgentSnapshot, AgentState, AgentTracker
from kitty.constants import unserialize_launch_flag
from kitty.session import default_save_as_session_opts, parse_session
from kitty.tabs import Tab
from kitty.window import EdgeWidths, Window

from .agents import FakeWindow
from .base import BaseTest

REFERENCE = 'session-123'


def agent_window(window_id=7, focused=False):
    window = FakeWindow('neutral startup text', focused=focused)
    window.id = window_id
    window.user_vars = {'KITTY_AGENT_SESSION': REFERENCE}
    window.child.foreground_processes = [{'cmdline': ['claude'], 'pid': window_id}]
    window.at_prompt = False
    window.child_is_launched = True
    return window


def state_data(state=AgentState.done, unread=True, manual=True):
    return {'agent': 'claude', 'session_id': REFERENCE, 'state': state.value, 'unread': unread, 'manual_unread': manual}


class TestAgentSessionState(BaseTest):
    def setUp(self):
        self.options = self.set_options({'resume_agents_on_restore': True, 'shell': '/bin/sh'})

    def test_all_states_roundtrip_without_process_identity(self):
        for state in AgentState:
            with self.subTest(state=state):
                old = agent_window()
                tracker = AgentTracker()
                tracker.observe(old)
                tracker.snapshots[old.id] = AgentSnapshot(old.id, 'claude', state, old.title, '/tmp', REFERENCE)
                saved = json.loads(json.dumps(tracker.serialize_state(old, 'claude')))
                self.ae(saved, state_data(state, False, False))
                restored = agent_window(900, focused=True)
                restored.child.foreground_processes = [{'cmdline': ['/bin/sh']}]
                new_tracker = AgentTracker()
                new_tracker.restore_state(restored, saved)
                for _ in range(3):
                    self.ae(new_tracker.observe(restored).state, state)
                self.ae(new_tracker.snapshot_for(900).window_id, 900)
                self.ae(new_tracker.serialize_state(restored, 'claude'), saved)
                self.assertNotIn('pid', saved)

    def test_unread_survives_startup_then_acknowledges_reselection(self):
        for manual in (False, True):
            with self.subTest(manual=manual):
                window = agent_window(800, focused=True)
                tracker = AgentTracker()
                tracker.restore_state(window, state_data(manual=manual))
                self.assertFalse(tracker.mark_seen(window.id))  # Startup focus.
                self.ae(tracker.observe(window).state, AgentState.done)
                self.assertIn(window.id, tracker.unseen_done)
                self.assertTrue(tracker.mark_seen(window.id, explicit=True))
                self.ae(tracker.observe(window).state, AgentState.idle)
                self.assertNotIn(window.id, tracker.unseen_done)

    def test_unfocused_restored_unread_clears_on_first_user_focus(self):
        window = agent_window()
        tracker = AgentTracker()
        tracker.restore_state(window, state_data())
        window.is_focused = True
        self.assertTrue(tracker.mark_seen(window.id))
        self.ae(tracker.observe(window).state, AgentState.idle)

    def test_restored_unread_hands_off_to_live_idle_without_losing_mark(self):
        window = agent_window(800, focused=True)
        tracker = AgentTracker()
        tracker.restore_state(window, state_data())
        window.lines = ('╭──╮', '│ ❯ ', '╰──╯')
        self.ae(tracker.observe(window).state, AgentState.done)
        tracker.focus_lost(window.id)
        self.assertTrue(tracker.mark_seen(window.id))
        self.ae(tracker.observe(window).state, AgentState.idle)

    def test_fresh_evidence_replaces_saved_state_without_inventing_completion(self):
        for state, lines, expected in (
            (AgentState.working, ('╭──╮', '│ ❯ ', '╰──╯'), AgentState.idle),
            (AgentState.blocked, ('✳ Thinking… (3s · esc to interrupt)',), AgentState.working),
            (AgentState.done, ('Do you want to proceed?', '❯ 1. Yes', '  2. No'), AgentState.blocked),
        ):
            with self.subTest(state=state):
                window = agent_window()
                tracker = AgentTracker()
                tracker.restore_state(window, state_data(state, state is AgentState.done, state is AgentState.done))
                window.lines = lines
                self.ae(tracker.observe(window).state, expected)
                self.assertNotIn(window.id, tracker.unseen_done)
                self.assertNotIn(window.id, tracker.restored_states)

    def test_authoritative_idle_replaces_saved_working(self):
        window = agent_window()
        window.child.foreground_processes = [{'cmdline': ['omp']}]
        data = dict(state_data(AgentState.working, False, False), agent='omp')
        tracker = AgentTracker()
        tracker.restore_state(window, data)
        window.status = [{'id': '', 'app': 'omp', 'state': 'idle'}]
        self.ae(tracker.observe(window).state, AgentState.idle)
        self.assertNotIn(window.id, tracker.unseen_done)

    def test_replaced_agent_session_exit_and_close_clear_saved_state(self):
        for change in ('agent', 'session', 'exit', 'close'):
            with self.subTest(change=change):
                window = agent_window()
                tracker = AgentTracker()
                tracker.restore_state(window, state_data())
                if change == 'agent':
                    window.child.foreground_processes = [{'cmdline': ['omp']}]
                elif change == 'session':
                    window.user_vars['KITTY_AGENT_SESSION'] = 'other-session'
                elif change == 'exit':
                    window.child.foreground_processes = [{'cmdline': ['/bin/sh']}]
                    window.at_prompt = True
                else:
                    tracker.discard(window.id)
                snapshot = tracker.observe(window)
                self.assertNotIn(window.id, tracker.unseen_done)
                self.assertNotIn(window.id, tracker.restored_states)
                if change == 'exit':
                    self.assertIsNone(snapshot)
                elif snapshot is not None:
                    self.assertIsNot(snapshot.state, AgentState.done)

    def test_invalid_legacy_and_opt_out_metadata(self):
        for data in (None, [], {}, state_data(state=AgentState.idle, unread=False, manual=False) | {'state': 'invalid'},
                     state_data() | {'session_id': 'other'}, state_data() | {'unread': 'yes'}):
            with self.subTest(data=data):
                tracker = AgentTracker()
                tracker.restore_state(agent_window(), data)
                self.assertIsNone(tracker.snapshot_for(7))
        for enabled in (False, True):
            self.options = self.set_options({'resume_agents_on_restore': enabled, 'shell': '/bin/sh'})
            for metadata in ({'id': 7, 'agent': 'claude'}, {'id': 7, 'agent': 'claude', 'agent_state': state_data()}):
                encoded = unserialize_launch_flag + json.dumps(metadata)
                (session,) = parse_session(shlex.join(['launch', encoded, f'--var=KITTY_AGENT_SESSION={REFERENCE}']), self.options)
                self.ae(session.tabs[0].windows[0].agent_state, metadata.get('agent_state') if enabled else None)

    def test_window_save_parse_startup_and_resave_preserve_unread(self):
        original = agent_window(focused=True)
        original.os_window_id = original.tab_id = 1
        original.actions_on_close = original.actions_on_focus_change = original.actions_on_removal = []
        original.allow_remote_control = False
        original.remote_control_passwords = None
        original.creation_spec = None
        original.padding, original.margin = EdgeWidths(), EdgeWidths()
        original.override_title = original.font_size_override = None
        tracker = AgentTracker()
        tracker.observe(original)
        self.assertTrue(tracker.mark_unseen_done(original.id))
        with patch('kitty.window.get_boss', return_value=SimpleNamespace(agent_tracker=tracker)), \
                patch('kitty.window.get_window_logo_settings_if_not_default', return_value=None):
            saved = Window.as_launch_command(original, default_save_as_session_opts(), '')
        metadata = json.loads(saved[1][len(unserialize_launch_flag):])
        self.ae(metadata['agent_state'], state_data())
        (session,) = parse_session(shlex.join(saved), self.options)
        restored = agent_window(100, focused=True)
        restored.serialized_id = 0
        restored.creation_spec = None
        restored.child.foreground_processes = [{'cmdline': ['/bin/sh']}]
        target_tracker = AgentTracker()
        tab = SimpleNamespace(created_in_session_name='', windows=SimpleNamespace(set_active_window_group_for=Mock()))
        with patch('kitty.tabs.get_boss', return_value=SimpleNamespace(agent_tracker=target_tracker)), \
                patch('kitty.launch.launch', return_value=restored):
            Tab._startup(tab, session.tabs[0])
        self.ae(restored.serialized_id, original.id)
        self.ae(target_tracker.observe(restored).state, AgentState.done)
        self.assertIn(restored.id, target_tracker.unseen_done)
        self.ae(target_tracker.serialize_state(restored, 'claude'), state_data())
        for attr in ('os_window_id', 'tab_id', 'actions_on_close', 'actions_on_focus_change', 'actions_on_removal',
                     'allow_remote_control', 'remote_control_passwords', 'padding', 'margin', 'override_title', 'font_size_override'):
            setattr(restored, attr, getattr(original, attr))
        with patch('kitty.window.get_boss', return_value=SimpleNamespace(agent_tracker=target_tracker)), \
                patch('kitty.window.get_window_logo_settings_if_not_default', return_value=None):
            resaved = Window.as_launch_command(restored, default_save_as_session_opts(), '')
        self.ae(json.loads(resaved[1][len(unserialize_launch_flag):])['agent_state'], state_data())

    def test_snapshot_storage_roundtrip_preserves_agent_state(self):
        from tempfile import TemporaryDirectory

        from kitty.logout_session import ProcessState, load_snapshot, save_snapshot

        encoded = unserialize_launch_flag + json.dumps({'id': 7, 'agent': 'claude', 'agent_state': state_data()})
        session = shlex.join(['launch', encoded, f'--var=KITTY_AGENT_SESSION={REFERENCE}'])
        with TemporaryDirectory() as directory:
            path = save_snapshot(directory, 123, session, {}, ProcessState((), '', {}, 1.), None)
            (restored,) = load_snapshot(path, self.options, None)
        self.ae(restored.tabs[0].windows[0].agent_state, state_data())
