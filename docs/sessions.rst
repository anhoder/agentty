.. _sessions:

Sessions
=============

kitty has robust support for sessions. A session is basically a simple text
file where you can define kitty windows, tabs and what programs to run in them
as well as how to layout the windows. kitty also supports actions to easily
:ac:`create and switch between existing sessions <goto_session>`, so that you
can move seamlessly from working on one project to another with a couple of keystrokes.

Let's see a quick example to get a feel of how easy it is to create sessions. First,
a session file to develop a project:

.. code-block:: session

    # Set the layout for the current tab
    layout tall
    # Set the working directory for windows in the current tab
    cd ~/path/to/myproject
    # Create the "main" window and run an editor in it to edit the project files
    launch --title "Edit My Project" /usr/bin/nvim
    # Create a side window to run a shell to build or test project
    launch --title "Build My Project"
    # Create another side window to keep an eye on some useful log file
    launch --title "Log for my project" /usr/bin/tail -f /path/to/project/log/file

Save this file as :file:`~/path/to/myproject/launch.kitty-session`. Now when
you want to work on the project, simply run:

.. code-block:: sh

    kitty --session ~/path/to/myproject/launch.kitty-session

You can also set the session in :file:`kitty.conf` via :opt:`startup_session`.

Thus, it is very easy to create sessions and work on projects. To learn how to
create more complex sessions, see :ref:`complex_sessions`.

.. _project_workspace:

Project workspace
--------------------

On macOS, :kbd:`Cmd+Option+P` opens the ``show_project_workspace`` action.
It is also available from the command palette and Agents sidebar context menu.
The entry lists live projects using their Git worktree root, or normalized
working directory outside Git, with separate agent, editor and shell counts.
Two worktrees remain separate projects. Project paths, not session basenames,
identify saved layouts opened through this entry.

Choose a live project to focus one of its terminals, focus a linked terminal
editor, open a configured editor or shell, or start an agent with a companion
shell. Starting a project requires an existing absolute directory and an
available executable. The shipped startup choices are Claude, Codex, OpenCode,
OMP and Pi; the project never supplies a hidden executable registry. Starting a
CLI is not confirmation that it is ready or that a conversation was resumed.

The diff action launches ``git diff`` in the selected project. It is the
worktree's diff, not a claim of authorship by an individual agent. The check
action asks for an explicit command and confirmation, executes argv directly
(not shell operators), and keeps the resulting terminal open. Its actual
output/exit result, not an agent's ``done`` state, is the evidence for a check.

**Save project layout** uses existing Session serialization restricted to the
selected project's windows. Foreground shell command capture is disabled;
original launch intent and options can still be present. These session files
can contain environment values and should be treated as private executable
configuration, not portable harmless data. Default filenames under the Kitty
configuration directory's ``projects`` subdirectory include a path-derived
suffix so equally named worktrees do not overwrite each other. Existing files
require overwrite confirmation; an empty/failed save leaves the old file intact.

**Open saved project layout** lists saved session paths and accepts another
absolute session-file path. If that exact project session is already live, it
offers its existing windows rather than launching it again. Otherwise it shows
the effective commands and actual session contents in the configured pager.
Close the preview to choose **Execute previewed session** or **Cancel**; cancel
is the default. The confirmed parsed contents are executed without rereading a
possibly changed file. Missing directories/executables produce an error instead
of silently selecting another project.

Agent resume is off in the initial preview even when the global option is on.
A separate explicit choice previews manifest-based agent resume, with a warning
that it can use network credentials and incur costs. A manifest command and a
valid reported conversation reference remain prerequisites. This is layout
recovery and program restart, not live PTY survival or guaranteed task success.
For automatic snapshot recovery, continue using :opt:`persist_session` and
:opt:`resume_agents_on_restore`.



.. _goto_session:

Creating/Switching to sessions with a keypress
------------------------------------------------

If you like to manage multiple sessions within a single terminal and
easily swap between them, kitty has you covered. You can use the
:ac:`goto_session` action in kitty.conf, like this:

.. code-block:: conf

   # Press F7 and then c to jump to the "cool" project
   map f7>c goto_session ~/path/to/cool/cool.kitty-session
   # Press F7 and then h to jump to the "hot" project
   map f7>h goto_session ~/path/to/hot/hot.kitty-session
   # Browse and select from the list of known projects defined via goto_session commands
   map f7>/ goto_session
   # Browse and select from the list of active projects defined via goto_session commands
   map f7>/ goto_session --active-only
   # Same as above, but the sessions are listed alphabetically instead of by most recent
   map f7>/ goto_session --sort-by=alphabetical
   # Browse session files inside a directory and pick one
   map f7>p goto_session ~/.local/share/kitty/sessions
   # Go to the previously active session (larger negative numbers jump further back in history)
   map f7>- goto_session -1

In this manner you can define as many projects/sessions as you like and easily
switch between them with a keypress.

When a directory path is supplied to :ac:`goto_session`, kitty scans it for
files ending in ``.kitty-session``, ``.kitty_session`` or ``.session`` and
presents an interactive list. The ``--sort-by`` option controls the ordering of that list just like it does
for globally known sessions.

You can also close sessions using the :ac:`close_session` action, which closes
all windows in the session with a single keypress.


Displaying the currently active session name
----------------------------------------------

You can display the name of the currently active session file in the kitty tab
bar using :opt:`tab_title_template`. For example, using the value::

    {session_name} {title}

will show you the name of the session file the current tab was loaded from, as
well as the normal tab title. Or alternatively, you can set the tab title
directly to a project name in the session file itself when creating the tab,
like this::

    new_tab My Project Name

.. _complex_sessions:

More complex sessions
-------------------------

If you want to create more complex sessions, with sophisticated layouts, such
as :ref:`splits_layout`, the easiest way is to set up the state you want to
save manually by first starting kitty like this:

.. code-block:: sh

    kitty -o 'map f1 save_as_session --use-foreground-process --relocatable'

Now create whatever splits and tabs you need and start whatever programs such
as editors, REPLs, debuggers, etc. you want to start in each of them. Once
kitty is the way you want it, press the :kbd:`F1` key, and you will be prompted
for a path at which to save the session file. Specify the path and the session
will be saved there with the exact setup you created. The saved file will even
be opened in your editor for you to review, automatically.

.. tip::
   If you want session files to be saved to a specific directory regardless of
   your current working directory, use the ``--base-dir`` option. For example::

       map f7>s save_as_session --use-foreground-process --base-dir ~/.local/share/kitty/sessions

   This is particularly useful when kitty is launched from system-wide shortcuts
   where the working directory might not be your home directory. Note that
   ``--relocatable`` is typically not used with ``--base-dir``, since relocatable
   is meant for session files that are co-located with their project directories.

If instead, you want to create these by hand, see the example below which shows
all the major keywords you can use in kitty session files:

.. code-block:: session

    # Set the layout for the current tab
    layout tall
    # Set the working directory for windows in the current tab. Relative paths
    # are resolved with respect to the location of this session file.
    cd ~
    # Create a window and run the specified command in it
    launch zsh
    # Create a window with some environment variables set and run vim in it
    launch --env FOO=BAR vim
    # Set the title for the next window
    launch --title "Chat with x" irssi --profile x
    # Run a short lived command and see its output
    launch --hold message-of-the-day

    # Create a new tab
    # The part after new_tab is the optional tab title which will be displayed in
    # the tab bar, if omitted, the title of the active window will be used instead.
    new_tab my tab
    cd somewhere
    # Set the layouts allowed in this tab
    enabled_layouts tall,stack
    # Set the current layout
    layout stack
    launch zsh

    # Create a new OS window
    # Any definitions specified before the first new_os_window will apply to first OS window.
    new_os_window
    # Set new window size to 80x24 cells
    os_window_size 80c 24c
    # Place the new window at x=100, y=50 on the screen
    os_window_position 100x50
    # Set the --title for the new OS window
    os_window_title my fancy os window
    # Set the --class for the new OS window
    os_window_class mywindow
    # Set the --name for the new OS window
    os_window_name myname
    # Change the OS window state to normal, fullscreen, maximized or minimized
    os_window_state normal
    launch sh
    # Resize the current window (see the resize_window action for details)
    resize_window wider 2
    # Make the current window the active (focused) window in its tab
    focus
    # Make the current OS Window the globally active window
    focus_os_window
    launch emacs

    # Create another tab
    new_tab logs
    launch tail -f /var/log/syslog

    # Focus the first tab (index 0) when the session loads
    # You can also use a match expression like: focus_tab title:logs
    focus_tab 0

    # Create a complex layout using multiple splits. Creates two columns of
    # windows with two windows in each column. The windows in the first column are
    # split 50:50. In the second column the windows are not evenly split.
    new_tab complex tab
    layout splits
    # First window, set a user variable on it so we can focus it later
    launch --var window=first
    # Create the second column by splitting the first window vertically
    launch --location=vsplit
    # Create the third window in the second column by splitting the second window horizontally
    # Make it take 40% of the height instead of 50%
    launch --location=hsplit --bias=40
    # Go back to focusing the first window, so that we can split it
    focus_matching_window var:window=first
    # Create the final window in the first column
    launch --location=hsplit


.. note::
    The :doc:`launch <launch>` command when used in a session file cannot create
    new OS windows, or tabs.

.. note::
    Environment variables of the form :code:`${NAME}` or :code:`$NAME` are
    expanded in the session file, except in the *arguments* (not options) to the
    launch command. For example:

    .. code-block:: sh

        launch --cwd=$THIS_IS_EXPANDED some-program $THIS_IS_NOT_EXPANDED


Making newly created windows join an existing session
---------------------------------------------------------

Normally, after activating a session, if you create new windows/tabs
they don't belong to the session. If you would prefer to have them belong
to the currently active session, you can use the :ac:`new_window_with_cwd`
and :ac:`new_tab_with_cwd` actions instead, like this::

    map kitty_mod+enter new_window_with_cwd
    map kitty_mod+t new_tab_with_cwd
    map kitty_mod+n new_os_window_with_cwd

This will cause newly created windows and tabs to belong to the currently active
session, if any. Note that adding a window to a session in this way is
temporary, it does not edit the session file. If you wish to update the
session file of the currently active session, you can use the following
mapping for it::

    map f5 save_as_session --relocatable --use-foreground-process --match=session:. .

The two can be combined, using the :ac:`combine` action.
For even more control of what session a window is added to use
the :doc:`launch <launch>` command with the :option:`launch --add-to-session`
flag.


Sessions with remote connections
-------------------------------------

If you use the :doc:`ssh kitten </kittens/ssh>` to connect to remote computers,
:ac:`save_as_session` is smart enough to save the ssh kitten invocation to your
session file, preserving the remote working directory and even the currently
running program on the remote host! Try it, run kitty with::

    kitty -o 'map f1 save_as_session --use-foreground-process --relocatable' --session <(printf '%s\n' 'layout vertical' launch launch)

Now in both windows, run::

    kitten ssh localhost

To connect them both to a remote computer (replace ``localhost`` with another
computer if you like). In one window change the directory to /tmp and in the
other start some program. Then press :kbd:`F1` to save the session file.
When you run the session file in another kitty instance you will see both
windows re-created, as expected with the correct working directories and
running programs.

.. _persist_session:

Saving and restoring the session automatically
-------------------------------------------------

kitty can save its state whenever it exits and restore it the next time it is
started, so that your windows, tabs, layouts, working directories and
scrollback come back as you left them. To enable this, set
:opt:`persist_session` in :file:`kitty.conf`::

    persist_session on-exit

This covers quitting kitty, closing its last window and kitty being terminated
by a signal. It does not cover kitty being killed outright or crashing, as no
code of kitty's runs then. To survive those as well, use::

    persist_session always

which also saves the state periodically, see :opt:`persist_session_interval`.
The periodic saves leave out the scrollback, as serializing it repeatedly is
expensive; only the save when kitty exits includes it.

The saved session also restores the macOS Agents sidebar visibility, width and
collapsed group state when the sidebar is enabled. Resumed Agent conversations
retain their saved status and unread marks while starting up. Startup selection
does not acknowledge an unread mark; select or focus that Agent again to read it.
Once the resumed Agent provides fresh status evidence, it replaces the saved
presentation state. Saved activity is not proof that a task is still running or
has succeeded. Transient hover and animation state is not saved.

The newest available backup is restored when kitty is started without
:option:`kitty --session` or a command to run. Programs that were running in
windows, other than the shell and :ref:`resumable AI agents <agent_resume>`,
are not started again, since they could have been run for their effects, like
:file:`rm`.

Each backup records its save time in the ``saved_at`` field of :file:`process.json`.
The latest three ordinary backups are retained per installation, including after a
successful restoration. Each save creates a separate backup. Backups with failed
restoration, unavailable keys or unreadable data are retained separately and are
not removed by automatic rotation or by disabling persistence. Live backups are
also protected. If several kitty instances saved backups, only the newest
available one is restored; older backups do not launch additional instances.

Automatic snapshots are isolated by the resolved absolute path of the kitty executable.
For example, :file:`/Applications/kitty.app` and a development copy on your Desktop
save, restore and clean up separate sessions. Symlink aliases of the same executable
share a session store, and replacing the executable in place keeps its session store.
Moving or renaming the application selects a different store.

Snapshots are stored in :file:`saved-sessions/<installation-id>/` inside kitty's
cache directory (normally :file:`~/Library/Caches/kitty/` on macOS). The installation
id is the SHA-256 hash of the resolved executable path, not the binary contents.
The local encryption keys and snapshot locks are isolated by the same id, so
installation-scoped snapshots and keys are not restored or cleaned up by another
installation.
This applies to both :opt:`persist_session` and :opt:`restore_session_after_logout`;
manually saved session files are unaffected.

For backward compatibility, if this installation's snapshot directory does not
exist, restoration falls back to the older :file:`saved-at-logout/` directory and
its original macOS keychain service. An existing but empty installation directory
does not trigger this fallback. Legacy snapshots have no application-path identity,
so whichever installation first claims an available legacy snapshot restores it;
the existing locks prevent concurrent claims. Restored legacy snapshots and
their keys are retained too. New saves always use the installation-scoped
directory, and disabling persistence does not clear the shared legacy directory.

On macOS with :opt:`macos_native_tabs` enabled, saved sessions also preserve
native tab groups and their tab order. Separate OS windows remain separate;
split layouts are restored within their original tabs. The session directive
``os_window_tab_group <identifier>`` associates OS windows with the same native
tab group. It is ignored when native tabs are disabled. Older saved sessions
without this metadata cannot reconstruct native tab grouping.

The state is saved in the same place, and with the same protections, as the
state saved at logout, described below. On macOS it uses persistent local
encryption keys; on Linux it is protected only by its file permissions.
Treat it like your shell history: it contains the scrollback and the
environment variables of every window.

Saved sessions preserve user variables explicitly assigned with :option:`launch
--var` and agent conversation metadata needed for resuming agents. Variables
reported by running programs, such as ``in_editor``, are not restored: they
describe the old program rather than the newly started shell, and can otherwise
leave application-specific keyboard mappings active. Restarted programs can
report their state again. Older saved sessions do not record which variables
were assigned at launch, so only their agent metadata is retained when loading
them. Explicit ``launch --var`` entries in hand-written session files are
unchanged.

.. _restore_after_logout:

Restoring kitty after logging out
------------------------------------

kitty can save its state when you log out, restart or shut down the computer
and restore it the next time it is started, just like other applications. To
enable this, set :opt:`restore_session_after_logout` in :file:`kitty.conf`::

    restore_session_after_logout yes

This works on macOS and on Linux, where it needs a desktop portal that supports
monitoring the session state (version 3 of the Inhibit portal), such as the one
used by GNOME. The state of every kitty instance is saved as a session file,
including the size, position and state of every OS Window, and the scrollback
of every window. The next time kitty is started, it restores the newest
available backup, regardless of the command line arguments that saved it.
The latest three backups are retained even after restoration, as described
in :ref:`persist_session`.

The scrollback of every window is restored before the shell starts, followed by
a line showing when it was saved. Only text and its formatting and hyperlinks
are restored. Programs that were running in windows, other than the shell, are
not started again, since they could have been run for their effects, like
:file:`rm`. To save OS Window geometry in your own session files, use the
``--os-window-geometry`` option of :ac:`save_as_session`.

On macOS, each backup is encrypted with its own random AES-256-GCM key. These
keys are wrapped with a persistent random 256-bit master key stored in
:file:`~/Library/Application Support/agentty/session-keys/<installation-id>/master.key`.
The directory is private (0700) and key files are readable only by their owner
(0600). New backups do not use the login keychain, so replacing kitty in place
or changing its code signature does not change access to the keys. Symlinked,
hard-linked, incorrectly owned or overly permissive key files are rejected.

Keep the entire installation's key directory with your backups, separately from
the application and cache. Losing the master key or a wrapped backup key makes
the corresponding backup unreadable; kitty will not silently replace a missing
master while local encrypted backups or wrapped keys remain. A copy of the
snapshots without the keys cannot be decrypted. This does not protect against
other programs running as your user, or anyone who obtains both snapshots and
keys. Snapshots can contain sensitive scrollback and environment variables.

Older keychain-encrypted backups are migrated only after the whole snapshot has
been decrypted and parsed successfully. The migrated key is wrapped and read
back for verification before its old keychain entry is deleted. If the keychain
is locked or the old signature is not authorized, the backup and key are kept;
restoring access to the old key is required to migrate it. No keychain prompts
are shown automatically.
The old shared :file:`saved-at-logout/` backups use the :file:`legacy/` key
directory instead of an installation id, preserving their existing shared
restoration behavior. New installation-scoped backups never use those keys.


After repeated restoration crashes a backup is skipped, not deleted. Once the
cause is fixed, explicitly retry it with the same installation of kitty::

    kitty +runpy 'from kitty.logout_session import retry_snapshot; retry_snapshot("/absolute/path/to/backup")'

Then start kitty without a command or ``--session``. The backup remains protected
from automatic removal until restoration succeeds. Errors include its path in
the system log. Corrupt backups are never executed just to bypass a failure.

On Linux, the saved state is not encrypted, as there is no way to store the key
securely without asking you for a password. It is stored in the kitty cache
directory and is readable only by you, like your shell history. It is saved when
the desktop says that the session is about to end, and deleted again if the
logout is cancelled, for example, by another application.

If your session is not restored on macOS, any errors are written to the system
log, where you can see them with::

    /usr/bin/log show --last 1d --predicate 'processImagePath contains "kitty" and messageType == error'

On Linux, they are written to the standard error of kitty.

Managing multi tab sessions in a single OS Window
----------------------------------------------------

The natural way to organise sessions in kitty is one per :term:`os_window`.
However, if you prefer to manage multiple sessions in a single OS Window, you
can configure the kitty tab bar to only show tabs that belong to the currently
active session. To do so, use :opt:`tab_bar_filter` in :file:`kitty.conf` set::

    tab_bar_filter session:~ or session:^$

This will restrict the tab bar to only showing tabs from the currently active
session as well tabs that do not belong to any session. Furthermore, when you
are in a window or tab that does not belong to any session, the tab bar will
show the tabs from the most recent active session, to maintain context.

If you use :option:`launch --focus-existing` with the special value :code:`@title`
to switch to named tabs, only the tabs visible in the tab bar are considered, so
you won't jump into a tab from another session. Add :option:`launch --add-to-session`
to give each session its own set of named tabs, otherwise the created tabs belong to
no session and are shown in all sessions::

    map ctrl+1 launch --type=tab --tab-title=1 --location=by-title --focus-existing=@title --add-to-session=.

Keyword reference
---------------------

Below is the list of all supported keywords in session files along with
documentation for them.

``cd [path]``
    Change the working directory for all windows in the current tab to
    ``path``. Relative paths are resolved with respect to the directory
    containing the session file.

``focus``
    Give keyboard focus to the window created by the previous launch command

``focus_matching_window``
    Give keyboard focus to window that matches the specified expression. See
    :ref:`search_syntax` for the syntax for matching expressions.

``focus_os_window``
    Give keyboard focus to the current OS Window. This is guaranteed to work
    only is some other OS Window in the current kitty process has focus,
    otherwise the window manager might block changing focus to prevent *focus
    stealing*.

``focus_tab [tab specifier]``
    Set which tab should be active (focused) in the current OS Window. The tab
    specifier can be either a plain number (treated as a 0-based index) or a
    match expression. For example, ``focus_tab 0`` will focus the first tab,
    ``focus_tab 1`` the second tab, and ``focus_tab title:logs`` will focus the
    tab whose title matches "logs". See :ref:`search_syntax` for the full syntax
    of match expressions. This is useful for session files that create multiple
    tabs and want to ensure a specific tab is active when the session is loaded.

``enabled_layouts comma separated list of layout names``
    Set the layouts allowed in the current tab. Same syntax as
    :opt:`enabled_layouts`.

``launch``
    Create a new window running the specified command or the default shell if
    no command is specified. See :doc:`launch` for details. Note that creating
    tabs and OS Windows using launch is not supported in session files, use the
    dedicated keywords for these.

``layout name``
    Set the layout for the current tab to the specified layout, including any
    specified options, see :doc:`layouts` for the available layouts and
    options.

``new_os_window``
    Create a new OS Window. Any OS window related keywords specified before the
    first ``new_os_window`` will apply to the first OS Window.

``new_tab [tab title]``
    Create a new tab with the specified title. If no title is specified, the
    title behaves just as for a regular tab in kitty.

``os_window_title``
    Set the title for the current OS Window. The OS Window will then always
    have this title, it will not change based on the title of the currently active
    window inside the OS Window.

``os_window_class``
    Set the class part of WM_CLASS or Wayland Application Id for the current OS Window

``os_window_name``
    Set the name part of WM_CLASS or Wayland Window tag for the current OS Window

``os_window_position``
    Set the position of the current OS Window on the screen. For example:
    ``100x50``. This may or may not work depending on the policies of the
    desktop environment/window manager. It never works on Wayland. If the
    position is not on any connected monitor, it is ignored.

``os_window_size``
    Set the size of the current OS Window, can be specified in pixels or cells.
    For example: 80c 24c is a window of width 80 cells by 24 cells.

``os_window_state``
    Set the state of the current OS Window, can be: ``normal``, ``fullscreen``, ``maximized`` or ``minimized``

``resize_window``
    Resize the current window. See the :ac:`resize_window` action for details.
    For example: resize_window wider 2

``set_layout_state``
    This keyword is only used in session files generated by the
    :ac:`save_as_session` action, it's syntax is undocumented and for internal
    use only.

``title``
    Set the title for the next window. Deprecated, use ``launch --title``
    instead.


.. _save_as_session:

The save_as_session action
------------------------------

This action can be mapped to a key press in :file:`kitty.conf`. It will save
the currently open OS Windows, tabs, windows, running programs, working
directories, etc. into a session file. It is a convenient way to
:ref:`complex_sessions`. The options this action takes are documented below.

.. include:: generated/save-as-session.rst
