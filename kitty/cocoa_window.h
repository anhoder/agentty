/*
 * cocoa_window.h
 * Copyright (C) 2024 Kovid Goyal <kovid at kovidgoyal.net>
 *
 * Distributed under terms of the GPL3 license.
 */

#pragma once

#include "data-types.h"

typedef enum {
    PREFERENCES_WINDOW,
    NEW_OS_WINDOW,
    NEW_OS_WINDOW_WITH_WD,
    NEW_TAB_WITH_WD,
    CLOSE_OS_WINDOW,
    CLOSE_TAB,
    NEW_TAB,
    NEXT_TAB,
    PREVIOUS_TAB,
    DETACH_TAB,
    LAUNCH_URLS,
    NEW_WINDOW,
    CLOSE_WINDOW,
    RESET_TERMINAL,
    CLEAR_TERMINAL_AND_SCROLLBACK,
    CLEAR_SCROLLBACK,
    CLEAR_SCREEN,
    CLEAR_LAST_COMMAND,
    RELOAD_CONFIG,
    TOGGLE_MACOS_SECURE_KEYBOARD_ENTRY,
    MACOS_CYCLE_THROUGH_OS_WINDOWS,
    MACOS_CYCLE_THROUGH_OS_WINDOWS_BACKWARDS,
    SEARCH_SCROLLBACK,
    SEARCH_EVENT,
    TOGGLE_MACOS_TAB_OVERVIEW,
    TOGGLE_FULLSCREEN,
    OPEN_KITTY_WEBSITE,
    HIDE,
    HIDE_OTHERS,
    MINIMIZE,
    QUIT,
    PASTE_FROM_CLIPBOARD,
    COPY_OR_NOOP,
    USER_MENU_ACTION,
    AGENTS_SIDEBAR_CLICK,
    AGENTS_SIDEBAR_MENU,
    AGENTS_SIDEBAR_RESIZE,
    AGENTS_SIDEBAR_GROUP_TOGGLE,
    AGENTS_SIDEBAR_TOGGLE,
    COCOA_NOTIFICATION_UNTRACKED,
    NUM_COCOA_PENDING_ACTIONS,
} CocoaPendingAction;

void cocoa_focus_window(void *w);
bool cocoa_prepare_pane_animation(void *os_window, monotonic_t now);
void cocoa_update_search_overlay(void *os_window);
void cocoa_update_pane_controls(void *os_window);
// Refresh pane-local live command markers after toggling the Screen setting.
void cocoa_update_command_blocks(id_type os_window_id, id_type window_id);
// OSWindow pointers, not NSWindow/GLFWwindow pointers. Rows contain a pane ID,
// title, original-layout bounds normalized by a common canvas scale, and four
// neighbor IDs (left, top, right, bottom). Zero bounds select the stack grid.
// Direction is 0 to cycle, or 1=left, 2=top, 3=right, 4=bottom. Completion calls
// boss.pane_switcher_done(tab_id, selected_id), or 0 on cancel; focus stays put.
bool cocoa_show_pane_switcher(void *os_window, id_type tab_id, PyObject *rows, id_type active_id, int delta, int direction);
bool cocoa_show_pane_actions(unsigned long long os_window_id, unsigned long long window_id);
// Called once per render frame, including after all previews have been supplied,
// to validate the switcher's lifetime. Zero means no pending preview. A matching
// set_preview completes that request; zero dimensions mark it unavailable.
// Pixels are top-down straight-alpha sRGB RGBA, copied before this call returns.
id_type cocoa_pane_switcher_next_preview(void *os_window);
void cocoa_pane_switcher_set_preview(void *os_window, id_type window_id, const unsigned char *pixels, unsigned width, unsigned height);
long cocoa_window_number(void *w);
void cocoa_set_native_tab_title(void *w, const char *title);
void cocoa_application_lifecycle_event(bool);
void cocoa_recreate_global_menu(void);
void cocoa_system_beep(const char *);
void cocoa_set_activation_policy(bool);
bool cocoa_alt_option_key_pressed(unsigned long);
void cocoa_toggle_secure_keyboard_entry(void);
void cocoa_hide(void);
void cocoa_clear_global_shortcuts(void);
void cocoa_hide_others(void);
void cocoa_minimize(void *w);
void cocoa_set_uncaught_exception_handler(void);
void cocoa_update_menu_bar_title(PyObject *);
size_t cocoa_get_workspace_ids(void *w, size_t *workspace_ids, size_t array_sz);
monotonic_t cocoa_cursor_blink_interval(void);
bool cocoa_render_line_of_text(
    const char *text, const color_type fg, const color_type bg, uint8_t *rgba_output, const size_t width, const size_t height, const char *family);
size_t cocoa_text_width_for_single_line(const char *text, const size_t height, const char *family);
extern uint8_t *render_single_ascii_char_as_mask(const char ch, size_t *result_width, size_t *result_height);
void get_cocoa_key_equivalent(uint32_t, int, char *key, size_t key_sz, int *);
void set_cocoa_pending_action(CocoaPendingAction action, const char *);
void set_scrollback_search(id_type os_window_id, id_type window_id, const char *query, const char *status, bool visible, bool focus);
void cocoa_initialize_agents_sidebar_toggle(void *);
void cocoa_update_agents_sidebar_opacity(void *nswindow, float opacity);
void cocoa_update_agents_sidebar_font(void *ptr, const char *family);
bool cocoa_set_agents_sidebar_focus(void *nswindow, bool focused, bool toggle);
// After updating sidebar rows on tab activation, select the active Agent or Editor.
// Zero (or a pane absent from the rows) clears selection and relations.
void cocoa_sync_agents_sidebar_editor_selection(void *nswindow, unsigned long long window_id);
void cocoa_set_agents_sidebar(
    void *,
    unsigned,
    bool,
    unsigned,
    unsigned,
    const char *,
    const char *,
    const unsigned long long *,
    const char **,
    const char **,
    const char **,
    const char **,
    const char **,
    const char **,
    const unsigned char *,
    const bool *,
    const char **,
    size_t,
    size_t,
    const char **);
void cocoa_report_live_notifications(const char *ident);
void cocoa_set_dock_badge(const char *label);
void cocoa_clear_dock_badge_if_set(void);
bool cocoa_yield_reopen_to_other_instance(void);
