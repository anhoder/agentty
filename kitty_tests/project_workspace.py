#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

import json
import os
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import call, patch

from kitty.constants import unserialize_launch_flag
from kitty.project_workspace import show_project_workspace
from kitty.session import parse_session

from .base import BaseTest


class WorkspaceBoss:
    def __init__(self, windows=()):
        self.all_windows = list(windows)
        self.active_window = self.all_windows[0] if self.all_windows else SimpleNamespace(id=99)
        self.entries = []
        self.entry_callback = None
        self.line_callback = None
        self.choice_callback = None
        self.errors = []
        self.focused = []
        self.launches = []
        self.previews = []
        self.pagers = []
        self.sessions = []
        self.serialized_options = []
        self.active_tab_manager = SimpleNamespace(os_window_id=1, add_tabs_from_session=lambda session, name: self.sessions.append((name, session)))
        self.snapshot = ''

    def choose_entry(self, title, entries, callback, **kwargs):
        self.entries = list(entries)
        self.entry_callback = callback

    def select(self, value):
        assert value in dict(self.entries), (value, self.entries)
        self.entry_callback(value)

    def get_line(self, message, callback, **kwargs):
        self.line_callback = callback
        self.line_options = kwargs

    def choose(self, message, callback, *choices, **kwargs):
        self.choice_callback = callback
        self.choice_message = message
        self.choices = choices
        self.choice_default = kwargs.get('default')

    def display_scrollback(self, window, data, **kwargs):
        self.previews.append(data)
        pager = SimpleNamespace(actions_on_removal=[])
        self.pagers.append(pager)
        return pager

    def close_preview(self):
        for callback in self.pagers[-1].actions_on_removal:
            callback(self.pagers[-1])

    def set_active_window(self, wid, **kwargs):
        if any(w.id == wid for w in self.all_windows):
            self.focused.append(wid)
            return 1
        return None

    def show_error(self, title, message):
        self.errors.append((title, message))

    def launch(self, *args):
        self.launches.append(args)

    def native_tabs_enabled(self):
        return False

    def serialize_state_as_session(self, path, opts):
        self.serialized_options.append(opts)
        yield self.snapshot(path, opts) if callable(self.snapshot) else self.snapshot


def window(wid, cwd, executable='zsh', session=''):
    return SimpleNamespace(id=wid, cwd_of_child=cwd, title=f'window-{wid}', created_in_session_name=session,
                           child=SimpleNamespace(cwd=cwd, foreground_processes=[{'cmdline': [executable]}]),
                           actions_on_close=[], actions_on_focus_change=[], actions_on_removal=[])


class TestProjectWorkspace(BaseTest):
    def open_saved(self, boss):
        show_project_workspace(boss)
        boss.select('saved')

    def test_distinct_same_basename_worktrees_focus_and_editor_linkage(self):
        with TemporaryDirectory() as directory:
            first = os.path.join(directory, 'a', 'work')
            second = os.path.join(directory, 'b', 'work')
            for root in (first, second):
                os.makedirs(os.path.join(root, '.git'))
                os.mkdir(os.path.join(root, 'src'))
            first, second = os.path.realpath(first), os.path.realpath(second)
            boss = WorkspaceBoss((window(1, first, 'codex'), window(2, first + '/src', 'nvim'),
                                  window(3, second, 'codex'), window(4, second, 'nvim'), window(5, first)))
            show_project_workspace(boss)
            labels = dict(boss.entries)
            self.assertIn('1 agent, 1 editor, 1 shell', labels[first])
            self.assertIn(first + '/src', labels[first])
            self.assertIn(second, labels)
            boss.select(first)
            boss.select('editor')
            self.ae(boss.focused, [2])
            show_project_workspace(boss)
            boss.select(second)
            boss.select('focus')
            boss.select(3)
            self.ae(boss.focused, [2, 3])

    def test_start_trusted_agent_and_shell_use_exact_cwd(self):
        opts = self.set_options()
        with TemporaryDirectory() as root, patch('kitty.project_workspace.which', side_effect=lambda name: '/bin/echo' if name == 'codex' else '/bin/sh') as resolver, \
                patch('kitty.project_workspace.resolved_shell', return_value=['/bin/sh']):
            boss = WorkspaceBoss()
            show_project_workspace(boss)
            boss.select('start')
            boss.line_callback(root)
            boss.select('codex')
            self.ae(len(boss.sessions), 1)
            name, session = boss.sessions[0]
            self.assertTrue(name.startswith('project-'))
            specs = [w.launch_spec for w in session.tabs[0].windows]
            self.ae([s.opts.cwd for s in specs], [os.path.realpath(root)] * 2)
            self.ae([s.args for s in specs], [['/bin/echo'], ['/bin/sh']])
            self.assertIn(call('codex'), resolver.call_args_list)
            self.ae(boss.errors, [])
            self.ae(session.tabs[0].layout, 'tall')
            self.ae(session.tabs[0].active_window_idx, 0)
            self.assertFalse(opts.resume_agents_on_restore)

    def test_saved_sessions_with_same_basename_preview_cancel_and_exact_identity(self):
        self.set_options()
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory):
            paths = []
            for name in ('one', 'two'):
                root = Path(directory) / 'projects' / name
                root.mkdir(parents=True)
                path = root / 'work.kitty-session'
                path.write_text(f'cd {root}\nlaunch /bin/sh\n', encoding='utf-8')
                paths.append(str(path))
            boss = WorkspaceBoss()
            self.open_saved(boss)
            self.assertTrue(all(path in dict(boss.entries) for path in paths))
            boss.select(paths[0])
            self.assertIn(paths[0], boss.previews[-1])
            self.assertIn('launch /bin/sh', boss.previews[-1])
            self.ae(boss.sessions, [])
            boss.close_preview()
            self.ae(boss.choice_default, 'c')
            boss.choice_callback('c')
            self.ae(boss.sessions, [])
            identities = []
            for path in paths:
                self.open_saved(boss)
                boss.select(path)
                boss.close_preview()
                boss.choice_callback('o')
                identities.append(boss.sessions[-1][0])
            self.assertNotEqual(*identities)
            boss.all_windows = [window(7, directory, session=identities[0]), window(8, directory, session=identities[1])]
            count = len(boss.previews)
            self.open_saved(boss)
            boss.select(paths[1])
            boss.select(8)
            self.ae(boss.focused, [8])
            self.ae(len(boss.previews), count)

    def test_safe_save_and_overwrite_confirmation_preserve_existing_file(self):
        from kitty.window import EdgeWidths, Window

        self.set_options({'shell': '/bin/sh'})
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory), \
                patch('kitty.window.get_window_logo_settings_if_not_default', return_value=None):
            root = os.path.realpath(directory)
            live = window(1, root, 'python3')
            live.os_window_id, live.tab_id = 1, 1
            live.allow_remote_control, live.remote_control_passwords, live.creation_spec = False, None, None
            live.user_vars, live.padding, live.margin = {}, EdgeWidths(), EdgeWidths()
            live.override_title, live.font_size_override, live.at_prompt = None, None, False
            live.last_cmd_cmdline = 'python3 dangerous_foreground_script.py'
            boss = WorkspaceBoss((live,))
            boss.snapshot = lambda path, opts: f'cd {root}\n' + shlex.join(Window.as_launch_command(live, opts, ''))
            show_project_workspace(boss)
            boss.select(root)
            boss.select('save')
            path = boss.line_options['initial_value']
            boss.line_callback(path)
            raw = Path(path).read_text()
            self.assertNotIn('cmd_at_shell_startup', raw)
            opts = boss.serialized_options[-1]
            self.assertFalse(opts.use_foreground_process)
            self.ae(opts.match, 'id:1')
            sessions = tuple(parse_session(raw, self.set_options({'shell': '/bin/sh'})))
            self.ae(sessions[0].tabs[0].windows[0].run_command_at_shell_startup, ())
            self.assertNotIn('dangerous_foreground_script', raw)
            self.ae(os.stat(path).st_mode & 0o777, 0o600)
            Path(path).write_text('existing snapshot', encoding='utf-8')
            os.chmod(path, 0o644)
            boss.line_callback(path)
            self.ae(boss.choice_default, 'c')
            boss.choice_callback('c')
            self.ae(Path(path).read_text(), 'existing snapshot')
            boss.line_callback(path)
            boss.choice_callback('s')
            self.ae(Path(path).read_text(), raw)
            self.ae(os.stat(path).st_mode & 0o777, 0o600)

    def test_missing_directory_and_executable_do_not_fallback_or_destroy_snapshot(self):
        self.set_options()
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory):
            root = Path(directory) / 'projects'
            root.mkdir()
            path = root / 'deleted.kitty-session'
            raw = f'cd {root / "missing"}\nlaunch /bin/sh\n'
            path.write_text(raw, encoding='utf-8')
            boss = WorkspaceBoss()
            self.open_saved(boss)
            boss.select(str(path))
            self.ae(boss.sessions, [])
            self.ae(boss.previews, [])
            self.assertIn('missing or was renamed', boss.errors[-1][1])
            self.ae(path.read_text(), raw)
            show_project_workspace(boss)
            boss.select('start')
            boss.line_callback(str(root))
            with patch('kitty.project_workspace.which', return_value=None):
                boss.select('codex')
            self.ae(boss.sessions, [])
            self.assertIn('Executable not found', boss.errors[-1][1])

    def test_editor_diff_and_explicit_test_commands_are_project_scoped(self):
        self.set_options()
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.which', return_value='/bin/sh'), \
                patch('kitty.project_workspace.get_editor', return_value=['nvim']):
            root = os.path.realpath(directory)
            boss = WorkspaceBoss((window(1, root, 'codex'),))
            show_project_workspace(boss)
            boss.select(root)
            boss.select('open-editor')
            self.assertIn('--cwd=' + root, boss.launches[-1])
            boss.select('diff')
            self.ae(boss.launches[-1][-2:], ('/bin/sh', 'diff'))
            self.assertIn('--hold', boss.launches[-1])
            boss.select('test')
            boss.line_callback('python3 -m unittest')
            before = len(boss.launches)
            self.assertIn('Agent done is not a test result', boss.choice_message)
            boss.choice_callback('c')
            self.ae(len(boss.launches), before)
            boss.line_callback('python3 -m unittest')
            boss.choice_callback('r')
            self.ae(boss.launches[-1][-3:], ('/bin/sh', '-m', 'unittest'))
            self.assertIn('--cwd=' + root, boss.launches[-1])

    def test_reopen_executes_reviewed_bytes_and_resume_requires_second_preview(self):
        self.set_options()
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory), \
                patch('kitty.project_workspace.resolved_shell', return_value=['/bin/sh']), \
                patch('kitty.project_workspace.which', return_value='/bin/sh'):
            root = Path(directory) / 'projects'
            root.mkdir()
            path = root / 'agent.kitty-session'
            encoded = unserialize_launch_flag + json.dumps({'id': 1, 'agent': 'codex'})
            path.write_text(f'cd {root}\nlaunch {shlex.quote(encoded)} --var=KITTY_AGENT_SESSION=conversation-123\n', encoding='utf-8')
            boss = WorkspaceBoss()
            self.open_saved(boss)
            boss.select(str(path))
            self.assertIn('Agent resume: off', boss.previews[-1])
            boss.close_preview()
            boss.choice_callback('r')
            self.ae(boss.sessions, [])
            self.assertIn('may contact providers and incur cost', boss.previews[-1])
            boss.close_preview()
            self.ae(boss.choice_default, 'c')
            boss.choice_callback('c')
            self.ae(boss.sessions, [])
            self.open_saved(boss)
            boss.select(str(path))
            path.write_text('launch /a/different/unreviewed/command\n', encoding='utf-8')
            boss.close_preview()
            boss.choice_callback('o')
            self.ae(len(boss.sessions), 1)
            self.ae(boss.sessions[0][1].tabs[0].windows[0].launch_spec.args, ['/bin/sh'])

    def test_untrusted_names_and_raw_session_are_escaped_and_background_waits_for_confirmation(self):
        self.set_options()
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory):
            root = Path(directory) / 'projects'
            root.mkdir()
            path = root / 'unsafe\x1b[2J.kitty-session'
            raw = f'cd {root}\n# malicious \x1b[2J\r# hidden\nlaunch --type=background /bin/sh -c true\n'
            path.write_text(raw, encoding='utf-8')
            boss = WorkspaceBoss((window(1, str(root), 'zsh'),))
            boss.all_windows[0].title = 'title\x1b[2J'
            self.open_saved(boss)
            label = dict(boss.entries)[str(path)]
            self.assertNotIn('\x1b', label)
            boss.select(str(path))
            self.assertNotIn('\x1b', boss.previews[-1])
            self.assertNotIn('\r', boss.previews[-1])
            self.assertIn('\\x1b[2J', boss.previews[-1])
            self.ae(boss.sessions, [])
            boss.close_preview()
            boss.choice_callback('c')
            self.ae(boss.sessions, [])
            self.ae(path.read_text(), raw.replace('\r', '\n'))

    def test_editor_that_changes_project_before_selection_is_not_focused(self):
        with TemporaryDirectory() as directory:
            first = Path(directory) / 'first'
            second = Path(directory) / 'second'
            first.mkdir()
            second.mkdir()
            boss = WorkspaceBoss((window(1, str(first), 'codex'), window(2, str(first), 'nvim')))
            show_project_workspace(boss)
            boss.select(os.path.realpath(first))
            boss.all_windows[1].cwd_of_child = str(second)
            boss.select('editor')
            self.ae(boss.focused, [])
            self.assertIn('No live terminal editor belongs', boss.errors[-1][1])

    def test_invalid_agent_resume_metadata_never_becomes_a_resume_command(self):
        self.set_options({'shell': '/bin/sh'})
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory):
            root = Path(directory) / 'projects'
            root.mkdir()
            path = root / 'agent.kitty-session'
            encoded = unserialize_launch_flag + json.dumps({'id': 1, 'agent': 'claude'})
            path.write_text(f'cd {root}\nlaunch {shlex.quote(encoded)} --var=KITTY_AGENT_SESSION=invalid/session\n', encoding='utf-8')
            boss = WorkspaceBoss()
            self.open_saved(boss)
            boss.select(str(path))
            boss.close_preview()
            boss.choice_callback('r')
            self.assertNotIn('exec claude', boss.previews[-1])
            boss.close_preview()
            boss.choice_callback('o')
            self.ae(boss.sessions[0][1].tabs[0].windows[0].launch_spec.args, ['/bin/sh'])

    def test_window_that_changes_project_while_target_chooser_is_open_is_not_focused(self):
        with TemporaryDirectory() as directory:
            first = Path(directory) / 'first'
            second = Path(directory) / 'second'
            first.mkdir()
            second.mkdir()
            boss = WorkspaceBoss((window(1, str(first)), window(2, str(first))))
            show_project_workspace(boss)
            boss.select(os.path.realpath(first))
            boss.select('focus')
            boss.all_windows[1].cwd_of_child = str(second)
            boss.select(2)
            self.ae(boss.focused, [])
            self.assertIn('no longer belongs', boss.errors[-1][1])

    def test_directory_removed_after_preview_does_not_launch(self):
        self.set_options({'shell': '/bin/sh'})
        with TemporaryDirectory() as directory, patch('kitty.project_workspace.config_dir', directory):
            projects = Path(directory) / 'projects'
            projects.mkdir()
            cwd = Path(directory) / 'working'
            cwd.mkdir()
            path = projects / 'layout.kitty-session'
            raw = f'cd {cwd}\nlaunch /bin/sh\n'
            path.write_text(raw, encoding='utf-8')
            boss = WorkspaceBoss()
            self.open_saved(boss)
            boss.select(str(path))
            boss.close_preview()
            cwd.rmdir()
            boss.choice_callback('o')
            self.ae(boss.sessions, [])
            self.assertIn('missing or was renamed', boss.errors[-1][1])
            self.ae(path.read_text(), raw)

    def test_save_rejects_symlink_and_preserves_target_contents_and_permissions(self):
        self.set_options()
        with TemporaryDirectory() as directory:
            root = os.path.realpath(directory)
            target = Path(root) / 'original'
            target.write_text('must remain unchanged', encoding='utf-8')
            target.chmod(0o644)
            link = Path(root) / 'layout.kitty-session'
            link.symlink_to(target)
            boss = WorkspaceBoss((window(1, root),))
            show_project_workspace(boss)
            boss.select(root)
            boss.select('save')
            boss.line_callback(str(link))
            self.assertIn('not a symlink', boss.errors[-1][1])
            self.ae(target.read_text(), 'must remain unchanged')
            self.ae(target.stat().st_mode & 0o777, 0o644)
            self.assertTrue(link.is_symlink())
