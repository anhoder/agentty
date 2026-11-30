#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, Kovid Goyal <kovid at kovidgoyal.net>

import hashlib
import json
import os
import shlex
import stat
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from .agents import detect_agent, project_key_for_cwd
from .constants import config_dir, unserialize_launch_flag
from .editors import detect_editor
from .fast_data_types import get_options
from .session import Session, agent_resume_argv, create_session, default_save_as_session_opts, parse_session
from .utils import get_editor, resolved_shell, which

# Commands are shipped here, never loaded from project-controlled configuration.
AGENT_COMMANDS = {'claude': ('claude',), 'codex': ('codex',), 'opencode': ('opencode',), 'omp': ('omp',), 'pi': ('pi',)}
SHELLS = frozenset(('bash', 'zsh', 'fish', 'sh', 'dash', 'ksh', 'tcsh', 'csh', 'nu', 'pwsh'))


def _text(value: str, multiline: bool = False) -> str:
    # Session/project text is untrusted terminal input, including bidi controls.
    return ''.join(c.encode('unicode_escape').decode('ascii') if unicodedata.category(c).startswith('C') and not (multiline and c == '\n')
                   else c for c in value)


@dataclass(frozen=True)
class ProjectWindow:
    window_id: int
    cwd: str
    kind: str
    title: str


@dataclass(frozen=True)
class Project:
    root: str
    windows: tuple[ProjectWindow, ...]

    @property
    def label(self) -> str:
        counts = {kind: sum(w.kind == kind for w in self.windows) for kind in ('agent', 'editor', 'shell', 'terminal')}
        detail = ', '.join(f'{count} {kind}' for kind, count in counts.items() if count or kind != 'terminal')
        paths = ', '.join(sorted({w.cwd for w in self.windows}))
        return _text(f'{os.path.basename(self.root) or self.root} — {detail} — {self.root} — cwd: {paths}')


def live_projects(boss: Any) -> tuple[Project, ...]:
    from .child import cached_process_data

    grouped: dict[str, list[ProjectWindow]] = {}
    project_key_for_cwd.cache_clear()
    with cached_process_data():
        for window in boss.all_windows:
            # UI kittens/overlays are not project members or save targets.
            if window.actions_on_close or window.actions_on_removal or window.actions_on_focus_change:
                continue
            cwd = window.cwd_of_child or window.child.cwd or ''
            if not cwd or not os.path.isabs(cwd):
                continue
            cwd = os.path.realpath(cwd)
            processes = window.child.foreground_processes
            if detect_agent(processes):
                kind = 'agent'
            elif detect_editor(processes):
                kind = 'editor'
            elif not processes or any(os.path.basename((p.get('cmdline') or [''])[0]) in SHELLS for p in processes):
                kind = 'shell'
            else:
                kind = 'terminal'
            grouped.setdefault(project_key_for_cwd(cwd), []).append(ProjectWindow(window.id, cwd, kind, window.title))
    return tuple(Project(root, tuple(windows)) for root, windows in sorted(grouped.items()))


def _directory(path: str) -> str:
    if not os.path.isabs(path):
        raise ValueError('Use an absolute project directory, not a relative path.')
    path = os.path.realpath(path)
    if not os.path.isdir(path):
        raise ValueError(f'Project directory is missing or was renamed: {path}\nChoose its current absolute path to start it again.')
    if not os.access(path, os.R_OK | os.X_OK):
        raise ValueError(f'Project directory is not accessible: {path}')
    return path


def _command(argv: Sequence[str]) -> list[str]:
    if not argv:
        raise ValueError('No command was specified.')
    executable = which(argv[0])
    if not executable or not os.path.isfile(executable) or not os.access(executable, os.X_OK):
        raise ValueError(f'Executable not found or not executable: {argv[0]}\nInstall it or update PATH / exe_search_path, then try again.')
    return [executable, *argv[1:]]


def _error(boss: Any, error: Exception) -> None:
    boss.show_error('Project workspace', _text(str(error), multiline=True))


def _focus(boss: Any, window_id: int) -> None:
    if boss.set_active_window(window_id, switch_os_window_if_needed=True) is None:
        boss.show_error('Project no longer live', 'That exact window has closed. Open Project workspace again to refresh the list.')


def _focus_project_window(boss: Any, root: str, window_id: int, kind: str = '') -> None:
    current = next((p for p in live_projects(boss) if p.root == root), None)
    if current is not None and any(w.window_id == window_id and (not kind or w.kind == kind) for w in current.windows):
        _focus(boss, window_id)
    else:
        boss.show_error('Project target changed', 'That window no longer belongs to this project. Open Project workspace again to refresh.')


def _select_window(boss: Any, project: Project, kind: str = '') -> None:
    project = next((p for p in live_projects(boss) if p.root == project.root), Project(project.root, ()))
    windows = [w for w in project.windows if not kind or w.kind == kind]
    if len(windows) == 1:
        _focus_project_window(boss, project.root, windows[0].window_id, kind)
    elif windows:
        boss.choose_entry('Focus project window', [(w.window_id, _text(f'{w.kind} · {w.title} · {w.cwd} · window {w.window_id}')) for w in windows],
                          lambda wid: _focus_project_window(boss, project.root, wid, kind) if isinstance(wid, int) else None, subtitle=_text(project.root))
    else:
        boss.show_error('No linked editor', _text(f'No live terminal editor belongs to {project.root}. Choose Open editor to start one.'))


def _launch_in_project(boss: Any, root: str, argv: Sequence[str], title: str, hold: bool = False) -> None:
    try:
        root = _directory(root)
        command = _command(argv)
        boss.launch('--type=tab', f'--cwd={root}', f'--tab-title={title}', *(['--hold'] if hold else []), '--', *command)
    except Exception as e:
        _error(boss, e)


def _project_id(path: str) -> str:
    return 'project-' + hashlib.sha256(os.path.realpath(path).encode()).hexdigest()


def _launch_sessions(boss: Any, sessions: Sequence[Session], identity: str) -> None:
    # Keep the incumbent Session/TabManager runtime, including native tab groups.
    for session in sessions:
        session.session_name = identity
    create_session(boss, '', sessions=sessions)


def _start_project(boss: Any, path: str) -> None:
    if not path:
        return
    try:
        root = _directory(path)
    except Exception as e:
        _error(boss, e)
        return

    def selected(value: Any) -> None:
        if not isinstance(value, str):
            return
        try:
            cwd = _directory(root)
            commands = [_command(resolved_shell(get_options()))]
            if value == 'editor':
                commands.insert(0, _command(get_editor(get_options())))
            elif value in AGENT_COMMANDS:
                commands.insert(0, _command(AGENT_COMMANDS[value]))
            elif value != 'shell':
                return
            opts = get_options()._replace(resume_agents_on_restore=False)
            session = Session()
            session.add_tab(opts, os.path.basename(cwd))
            session.tabs[0].enabled_layouts = ['tall']
            session.set_layout('tall')
            for command in commands:
                session.add_window([f'--cwd={cwd}', '--', *command])
            session.num_of_windows_in_definition = len(commands)
            session.tabs[0].active_window_idx = 0
            _launch_sessions(boss, (session,), _project_id(cwd))
        except Exception as e:
            _error(boss, e)

    entries = [('shell', 'Ordinary shell'), ('editor', 'Editor + shell')]
    entries.extend((name, f'{name} + shell') for name in AGENT_COMMANDS)
    boss.choose_entry('Start project', entries, selected, subtitle=_text(root) + '\nStarts a new session, not a surviving PTY or resumed conversation.')


def _test_command(boss: Any, root: str) -> None:
    def entered(text: str) -> None:
        if not text:
            return
        try:
            argv = _command(shlex.split(text))
            cwd = _directory(root)
        except Exception as e:
            _error(boss, e)
            return
        boss.choose(f'Run this test/check command?\nDirectory: {_text(cwd)}\n{_text(shlex.join(argv))}\n'
                    'Arguments are executed directly, not as shell syntax. Agent done is not a test result.',
                    lambda answer: _launch_in_project(boss, cwd, argv, 'Project check', True) if answer == 'r' else None,
                    'r:Run command', 'c:Cancel', default='c', title='Project check')

    boss.get_line('Enter the project test/check command (argv, no shell operators). Nothing is inferred or run automatically.', entered,
                  window_title='Project check')


def _open_editor(boss: Any, root: str) -> None:
    try:
        _launch_in_project(boss, root, get_editor(get_options()), 'Project editor')
    except Exception as e:
        _error(boss, e)


def _snapshot_path(root: str) -> str:
    return os.path.join(config_dir, 'projects', f'{os.path.basename(root) or "project"}-{_project_id(root)[8:]}.kitty-session')


def _save_project(boss: Any, project: Project) -> None:
    def entered(path: str) -> None:
        if not path:
            return
        path = os.path.expanduser(path)
        if not os.path.isabs(path):
            _error(boss, ValueError('Use an absolute session file path.'))
            return
        if not path.endswith('.kitty-session'):
            path += '.kitty-session'

        def save(answer: str, overwrite: bool = False) -> None:
            if answer != 's':
                return
            try:
                from .config import atomic_save

                # Re-sample membership: closed/moved windows must not save a different project.
                current = next((p for p in live_projects(boss) if p.root == project.root), None)
                if current is None:
                    raise ValueError(f'No live windows remain for {project.root}. Existing snapshot was left unchanged.')
                if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
                    raise ValueError('Save target must be a regular file, not a symlink, directory or device. Choose another path.')
                if os.path.lexists(path) and not overwrite:
                    boss.choose(f'Overwrite existing session?\n{_text(path)}', partial(save, overwrite=True),
                                's:Overwrite snapshot', 'c:Cancel', default='c', title='Save project layout')
                    return
                opts = default_save_as_session_opts()
                opts.save_only = True
                opts.use_foreground_process = False
                opts.match = ' or '.join(f'id:{w.window_id}' for w in current.windows)
                raw = '\n'.join(boss.serialize_state_as_session(path, opts))
                if not raw.strip():
                    raise ValueError('No serializable project windows. Existing snapshot was left unchanged.')
                os.makedirs(os.path.dirname(path), exist_ok=True)
                # atomic_save preserves an existing file's mode; restrict it first.
                if os.path.lexists(path):
                    if not stat.S_ISREG(os.lstat(path).st_mode):
                        raise ValueError('Save target changed to a symlink or non-regular file. Existing target was left unchanged.')
                    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    try:
                        if not stat.S_ISREG(os.fstat(fd).st_mode):
                            raise ValueError('Save target is not a regular file. Choose another path.')
                        os.fchmod(fd, 0o600)
                    finally:
                        os.close(fd)
                atomic_save(raw.encode('utf-8'), path)
                boss.show_error('Project layout saved', f'{_text(path)}\nLayout and launch intent only; running processes/PTYs do not survive. '
                                'Arbitrary shell foreground commands were not captured. Reopening always requires a command preview.')
            except Exception as e:
                _error(boss, e)

        save('s')

    boss.get_line('Save project layout as a .kitty-session. Captured foreground command replay is disabled. '
                  'Original launch commands are retained; reopening previews them before execution.', entered,
                  initial_value=_text(_snapshot_path(project.root)), window_title='Save project layout')


def _project_actions(boss: Any, root: str) -> None:
    project = next((p for p in live_projects(boss) if p.root == root), None)
    if project is None:
        boss.show_error('Project no longer live', _text(f'No live windows remain for {root}.'))
        return

    def selected(action: Any) -> None:
        if action == 'focus':
            _select_window(boss, project)
        elif action == 'editor':
            _select_window(boss, project, 'editor')
        elif action == 'open-editor':
            _open_editor(boss, root)
        elif action == 'shell':
            _launch_in_project(boss, root, resolved_shell(get_options()), 'Project shell')
        elif action == 'diff':
            _launch_in_project(boss, root, ('git', 'diff'), 'Project diff', True)
        elif action == 'test':
            _test_command(boss, root)
        elif action == 'save':
            _save_project(boss, project)
        elif action == 'agent':
            _start_project(boss, root)

    boss.choose_entry('Project actions', [('focus', 'Focus exact live window'), ('editor', 'Focus linked editor'),
                      ('open-editor', 'Open editor here'), ('shell', 'Open shell here'), ('agent', 'Start agent + shell here'),
                      ('diff', 'Inspect git diff (does not run tests)'), ('test', 'Run explicit test/check command…'),
                      ('save', 'Save project layout…')], selected, subtitle=project.label)


def _validate_sessions(sessions: Sequence[Session]) -> None:
    for index, session in enumerate(sessions):
        if index == 0 and session.num_of_windows_in_definition == 0:
            continue
        for tab in session.tabs:
            for window in tab.windows:
                spec = window.launch_spec
                if not hasattr(spec, 'opts'):
                    raise ValueError('Project session contains an empty tab. Add an explicit cd and launch command, then retry.')
                cwd = spec.opts.cwd
                if not cwd:
                    raise ValueError('Every project session launch must specify a directory (cd or --cwd). Edit the session and retry.')
                spec.opts.cwd = _directory(cwd)
                command = _command(spec.args or resolved_shell(get_options()))
                window.launch_spec = spec._replace(args=command)


def _preview_saved_project(boss: Any, path: str, resume: bool = False, raw: str | None = None) -> None:
    try:
        path = os.path.realpath(path)
        if raw is None:
            with open(path, encoding='utf-8') as f:
                raw = f.read()
        if resume:
            # Validate the inner manifest command too, not just its shell wrapper.
            for line in raw.splitlines():
                if line.strip().startswith('launch '):
                    args = shlex.split(line.strip())[1:]
                    if args and args[0].startswith(unserialize_launch_flag):
                        data = json.loads(args[0][len(unserialize_launch_flag):])
                        from .launch import parse_launch_args

                        launch = parse_launch_args(args[1:])
                        argv = agent_resume_argv(data.get('agent'), launch.opts.var, True)
                        if argv:
                            _command(argv)
        sessions = tuple(parse_session(raw, get_options()._replace(resume_agents_on_restore=resume),
                                       session_arg=_project_id(path), session_path=path))
        _validate_sessions(sessions)
        if not any(session.num_of_windows_in_definition for session in sessions):
            raise ValueError('The project session has no launch commands. Add cd and launch directives, then retry.')
        launches = []
        for index, session in enumerate(sessions):
            if index == 0 and session.num_of_windows_in_definition == 0:
                continue
            for tab in session.tabs:
                for window in tab.windows:
                    spec = window.launch_spec
                    launches.append(f'cwd: {spec.opts.cwd}\ncommand: {shlex.join(spec.args or resolved_shell(get_options()))}')
                    if window.run_command_at_shell_startup:
                        launches.append(f'SHELL STARTUP REPLAY: {window.run_command_at_shell_startup!r}')
        preview = (f'Project session: {path}\nAgent resume: {"ENABLED — may contact providers and incur cost" if resume else "off"}\n'
                   'This restarts commands; it does not restore surviving processes.\n\nEffective launches:\n' + '\n\n'.join(launches) +
                   '\n\nActual session contents (including environment/options/watchers):\n' + raw)
        window = boss.active_window
        if window is None:
            raise ValueError('Open a terminal window before previewing a project session.')
        pager = boss.display_scrollback(window, _text(preview, multiline=True), title='Project session preview', report_cursor=False)
        if pager is None:
            raise ValueError('Could not open the session preview. No commands were launched.')

        def confirmed(answer: str) -> None:
            if answer == 'r' and not resume:
                _preview_saved_project(boss, path, True, raw)
            elif answer == 'o':
                try:
                    _validate_sessions(sessions)
                    _launch_sessions(boss, sessions, _project_id(path))
                except Exception as e:
                    _error(boss, e)

        def after_preview(*args: Any) -> None:
            choices = ['o:Execute previewed session', 'c:Cancel']
            if not resume:
                choices.insert(1, 'r:Preview manifest agent resume (may incur cost)')
            boss.choose(f'Execute the session you just reviewed?\n{_text(path)}\n'
                        + ('Agent resume ENABLED: may use network credentials and incur cost.' if resume else 'Agent resume is off; original launch commands still execute.'),
                        confirmed, *choices, default='c', title='Open saved project')

        pager.actions_on_removal.append(after_preview)
    except Exception as e:
        _error(boss, e)


def _open_saved_project(boss: Any) -> None:
    directory = os.path.join(config_dir, 'projects')
    try:
        paths = []
        if os.path.isdir(directory):
            for root, dirs, files in os.walk(directory):
                dirs.sort()
                paths.extend(os.path.join(root, name) for name in sorted(files) if name.endswith('.kitty-session'))
    except OSError as e:
        _error(boss, e)
        return

    def selected(path: Any) -> None:
        if path == 'other':
            boss.get_line('Absolute path to a .kitty-session file to preview:',
                          lambda text: open_path(text) if text else None, window_title='Open project layout')
        elif isinstance(path, str):
            open_path(path)

    def open_path(path: str) -> None:
        if not os.path.isabs(path):
            _error(boss, ValueError('Use an absolute session file path.'))
            return
        identity = _project_id(path)
        matches = [w for w in boss.all_windows if w.created_in_session_name == identity]
        if matches:
            boss.choose_entry('Project session already live', [(w.id, _text(f'{path} · {w.title} · window {w.id}')) for w in matches],
                              lambda wid: _focus(boss, wid) if isinstance(wid, int) else None)
        else:
            _preview_saved_project(boss, path)

    boss.choose_entry('Open saved project layout', [(path, _text(path)) for path in paths] + [('other', 'Open another absolute session path…')], selected,
                      subtitle='Paths are identities, not session basenames. Every new launch requires preview and confirmation.')


def show_project_workspace(boss: Any) -> None:
    """No-argument Boss action entry: incumbent selectors, launches, and Sessions."""
    entries = [(project.root, project.label) for project in live_projects(boss)]
    entries.extend((('start', 'Start project from absolute directory…'), ('saved', 'Open saved project layout…')))

    def selected(value: Any) -> None:
        if value == 'start':
            boss.get_line('Absolute project directory:', partial(_start_project, boss), window_title='Start project')
        elif value == 'saved':
            _open_saved_project(boss)
        elif isinstance(value, str):
            _project_actions(boss, value)

    boss.choose_entry('Project workspace', entries, selected,
                      subtitle='Choose a project or start/open a layout.')
