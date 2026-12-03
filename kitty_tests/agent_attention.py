#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.agent_attention import choose_attention_agent, focus_next_agent
from kitty.agents import AgentState, AgentTracker
from kitty.boss import Boss

from .agents import FakeWindow
from .base import BaseTest


class TestAgentAttention(BaseTest):
    def window(self, window_id, title, focused=False):
        window = FakeWindow(title=title, focused=focused)
        window.id = window_id
        window.title = title
        window.child.foreground_processes = [{'cmdline': ['omp'], 'pid': window_id}]
        return window

    def boss(self, windows, active=None):
        tracker = AgentTracker()
        boss = SimpleNamespace(
            all_windows=windows, window_id_map={w.id: w for w in windows}, active_window=active,
            agent_tracker=tracker, ring_bell_if_allowed=Mock(), show_error=Mock(),
            choose_entry=Mock(), flush_agent_sidebar_updates=Mock(),
        )

        def activate(window, **kwargs):
            for w in windows:
                w.is_focused = w is window
            boss.active_window = window
            return 1

        def flush():
            for w in windows:
                tracker.observe(w)

        boss.set_active_window = Mock(side_effect=activate)
        boss.flush_agent_sidebar_updates.side_effect = flush
        return boss

    def test_attention_finds_blocked_before_unread_with_sidebar_hidden(self):
        ended = self.window(1, 'π ⠙ running')
        blocked = self.window(2, 'π ! Question')
        idle = self.window(3, 'π > idle')
        boss = self.boss([ended, blocked, idle])
        boss.agent_tracker.observe(ended)
        ended.osc_title = 'π > finished'
        choose_attention_agent(boss)
        entries = list(boss.choose_entry.call_args.args[1])
        self.assertIn('Needs input', entries[0][1])
        self.assertIn('Unread turn ended', entries[1][1])
        self.ae([i for i, _ in entries], [0, 1])
        self.assertIn(ended.id, boss.agent_tracker.unseen_done)
        boss.set_active_window.assert_not_called()
        with patch('kitty.fast_data_types.set_agents_sidebar_focus'):
            boss.choose_entry.call_args.args[2](1)
        self.assertIs(boss.active_window, ended)
        self.assertNotIn(ended.id, boss.agent_tracker.unseen_done)
        self.ae(boss.agent_tracker.snapshot_for(ended.id).state, AgentState.idle)

    def test_attention_reselects_manually_unread_current_agent(self):
        window = self.window(1, 'π > idle', focused=True)
        boss = self.boss([window], active=window)
        boss.agent_tracker.observe(window)
        self.assertTrue(boss.agent_tracker.mark_unseen_done(window.id))
        self.ae(boss.agent_tracker.observe(window).state, AgentState.done)
        with patch('kitty.fast_data_types.set_agents_sidebar_focus'):
            focus_next_agent(boss)
        self.ae(boss.agent_tracker.snapshot_for(window.id).state, AgentState.idle)
        self.assertNotIn(window.id, boss.agent_tracker.unseen_done)

    def test_attention_rejects_replaced_session_and_closed_target(self):
        for change in ('session', 'process', 'closed'):
            with self.subTest(change=change):
                window = self.window(1, 'π ! Question')
                boss = self.boss([window])
                choose_attention_agent(boss)
                callback = boss.choose_entry.call_args.args[2]
                if change == 'session':
                    window.user_vars = {'KITTY_AGENT_SESSION': 'new-session'}
                elif change == 'process':
                    window.child.foreground_processes[0]['pid'] = 99
                else:
                    boss.window_id_map.clear()
                callback(0)
                boss.set_active_window.assert_not_called()
                self.ae(boss.show_error.call_args.args[0], 'Agent changed')

    def test_next_attention_cycles_without_sending_input(self):
        first = self.window(1, 'π ! First', focused=True)
        second = self.window(2, 'π ! Second')
        busy = self.window(3, 'π ⠙ Working')
        boss = self.boss([first, busy, second], active=first)
        with patch('kitty.fast_data_types.set_agents_sidebar_focus'):
            focus_next_agent(boss)
            self.assertIs(boss.active_window, second)
            focus_next_agent(boss)
            self.assertIs(boss.active_window, first)
        boss.ring_bell_if_allowed.assert_not_called()
        self.ae(boss.agent_tracker.snapshot_for(3).state, AgentState.working)

    def test_attention_cancel_and_resolved_request_do_not_activate(self):
        window = self.window(1, 'π ! Question')
        boss = self.boss([window])
        choose_attention_agent(boss)
        callback = boss.choose_entry.call_args.args[2]
        callback(None)
        window.osc_title = 'π > Idle'
        callback(0)
        boss.set_active_window.assert_not_called()
        boss.show_error.assert_called_once()

    def test_authoritative_done_is_unread_until_viewed(self):
        window = FakeWindow(status=[{'id': '', 'app': 'opencode', 'state': 'done'}])
        window.child.foreground_processes = [{'cmdline': ['opencode']}]
        tracker = AgentTracker()
        tracker.observe(window)
        self.assertIn(window.id, tracker.unseen_done)
        window.is_focused = True
        tracker.observe(window)
        self.assertNotIn(window.id, tracker.unseen_done)
        self.ae(tracker.snapshot_for(window.id).state, AgentState.done)
        window.is_focused = False
        tracker.observe(window)
        self.assertNotIn(window.id, tracker.unseen_done)

    def test_failed_turn_is_attention_not_unread_completion(self):
        for agent in ('opencode', 'omp'):
            with self.subTest(agent=agent):
                window = FakeWindow(title='π > tmp', status=[{'id': '', 'app': agent, 'state': 'error'}])
                window.child.foreground_processes = [{'cmdline': [agent]}]
                boss = self.boss([window])
                choose_attention_agent(boss)
                self.assertIn('Turn failed', list(boss.choose_entry.call_args.args[1])[0][1])
                self.assertNotIn(window.id, boss.agent_tracker.unseen_done)

    def test_failed_turn_notification_is_not_turn_ended(self):
        window = FakeWindow(status=[{'id': '', 'app': 'opencode', 'state': 'error'}])
        window.child.foreground_processes = [{'cmdline': ['opencode']}]
        cmd = SimpleNamespace()
        boss = SimpleNamespace(
            window_id_map={window.id: window},
            notification_manager=SimpleNamespace(create_notification_cmd=lambda: cmd, notify_with_command=Mock()),
        )
        Boss.notify_agent_outcome(boss, AgentTracker().observe(window))
        self.ae(cmd.title, 'opencode turn failed')
        self.assertIn('turn-failed', cmd.identifier)

    def test_completion_notification_does_not_activate_new_agent_identity(self):
        window = self.window(1, 'π > Done')
        cmd = SimpleNamespace()
        boss = SimpleNamespace(
            window_id_map={window.id: window},
            notification_manager=SimpleNamespace(create_notification_cmd=lambda: cmd, notify_with_command=Mock()),
            set_active_window=Mock(),
        )
        tracker = AgentTracker()
        snapshot = tracker.observe(window)
        Boss.notify_agent_outcome(boss, snapshot)
        self.assertIn('turn ended', cmd.title)
        self.assertIn('Result not verified', cmd.body)
        window.child.foreground_processes[0]['pid'] = 99
        cmd.on_activation(None, 0)
        boss.set_active_window.assert_not_called()

    def test_attention_picker_neutralizes_terminal_control_text(self):
        window = self.window(1, 'π ! Question')
        window.title = 'Unsafe\x1b]52;c;secret\x07\nforged row'
        boss = self.boss([window])
        choose_attention_agent(boss)
        label = list(boss.choose_entry.call_args.args[1])[0][1]
        self.assertNotIn('\x1b', label)
        self.assertNotIn('\x07', label)
        self.assertNotIn('\n', label)
