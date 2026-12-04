#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kitty.constants import kitty_base_dir

from .base import BaseTest


class TestPaneAnimationCadence(BaseTest):
    def test_zoom_style_configuration(self):
        from kitty.config import load_config
        from kitty.fast_data_types import set_options
        from kitty.options.types import defaults

        self.ae(defaults.window_zoom_animation, 'spring')
        try:
            for style in ('spring', 'smooth', 'reveal', 'focus', 'slide', 'cascade', 'elastic'):
                with self.subTest(style=style):
                    errors = []
                    opts = load_config(overrides=(f'window_zoom_animation {style}',), accumulate_bad_lines=errors)
                    self.ae(errors, [])
                    self.ae(opts.window_zoom_animation, style)
                    set_options(opts)
            errors = []
            load_config(overrides=('window_zoom_animation invalid',), accumulate_bad_lines=errors)
            self.ae(len(errors), 1)
        finally:
            set_options(defaults)

    def test_zoom_transitions_and_interruption(self):
        if not shutil.which('clang'):
            self.skipTest('Native transition probe requires clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        source = (root / 'kitty/cocoa_window.m').read_text()
        start = source.index('bool\ncocoa_prepare_pane_animation(')
        end = source.index('\nvoid\ncocoa_update_search_overlay(', start)
        # Substitute only AppKit queries. The real transition state machine and
        # motion sampling run without an application, preferences or windows.
        implementation = source[start:end].replace(
            'NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion', 'reduce_motion'
        ).replace('[(NSWindow *)glfwGetCocoaWindow(osw->handle) backingScaleFactor]', '1.')
        prelude = r'''
#include "kitty/pane-animation.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MAX(a,b) ((a) > (b) ? (a) : (b))
#define OPT(x) options.x
typedef double monotonic_t;
typedef struct {uint64_t id; bool visible; struct {void *screen;} render_data; PaneAnimationRect rect;} Window;
typedef struct {uint64_t id; unsigned active_window, num_windows; Window *windows; char layout_name[16];} Tab;
typedef struct {
    PaneAnimation pane_animation; Tab *tabs; unsigned active_tab;
    int viewport_width, viewport_height; bool suppress_pane_animation;
    struct {bool in_progress;} live_resize;
} OSWindow;
static struct {uint64_t active_drag_resize;} global_state;
static struct {bool window_jelly_enabled; double window_jelly_duration, window_jelly_bounce, window_jelly_bounce_max;
    PaneAnimationStyle window_zoom_animation;} options = {true, .35, 6.8, 0};
static bool reduce_motion;
static OSWindow *os_window_for_kitty_window(uint64_t id) {(void)id; return NULL;}
static double monotonic_t_to_s_double(double t) {return t;}
static PaneAnimationRect pane_animation_rect(const Window *w) {return w->rect;}
static void fatal(const char *message) {fprintf(stderr, "%s\n", message); exit(1);}
static void require(bool ok, const char *message) {if (!ok) fatal(message);}
static PaneAnimationFrame *find_frame(PaneAnimation *a, uint64_t id) {
    for (size_t i = 0; i < a->count; i++) if (a->frames[i].id == id) return a->frames + i;
    fatal("missing pane animation frame"); return NULL;
}
static bool outside(PaneAnimationRect r, int width, int height) {
    return r.x + r.width <= 0 || r.y + r.height <= 0 || r.x >= width || r.y >= height;
}
static void same_rect(PaneAnimationRect a, PaneAnimationRect b, const char *message) {
    require(fabs(a.x - b.x) < 1e-8 && fabs(a.y - b.y) < 1e-8 &&
            fabs(a.width - b.width) < 1e-8 && fabs(a.height - b.height) < 1e-8, message);
}
'''
        scenario = r'''
int main(void) {
    for (unsigned style = PANE_ANIMATION_SPRING; style <= PANE_ANIMATION_ELASTIC; style++) {
        Window windows[] = {{1, true, {(void *)1}, {0,0,80,100}}, {2, true, {(void *)1}, {80,0,80,100}}};
        Tab tab = {.id=1, .num_windows=2, .windows=windows, .layout_name="splits"};
        OSWindow w = {.tabs=&tab, .viewport_width=160, .viewport_height=100};
        options.window_zoom_animation = style;
        cocoa_prepare_pane_animation(&w, 1);
        require(!w.pane_animation.active, "first layout animated");
        strcpy(tab.layout_name, "stack"); windows[1].visible = false; windows[0].rect.width = 160;
        cocoa_prepare_pane_animation(&w, 2);
        require(w.pane_animation.active && w.pane_animation.style == style, "Zoom ignored configured style");
        require(w.pane_animation.capture_previous == (style == PANE_ANIMATION_FOCUS || style == PANE_ANIMATION_SLIDE ||
                style == PANE_ANIMATION_CASCADE), "incorrect snapshot request");
        PaneAnimationRect mid = pane_animation_sample(w.pane_animation.frames, .04, .35);
        strcpy(tab.layout_name, "splits"); windows[1].visible = true; windows[0].rect.width = 80;
        cocoa_prepare_pane_animation(&w, 2.04);
        require(w.pane_animation.active && w.pane_animation.style == style, "leaving Zoom lost configured style");
        PaneAnimationRect resumed = pane_animation_sample(w.pane_animation.frames, 0, .35);
        require(fabs(mid.x - resumed.x) < 1e-9 && fabs(mid.width - resumed.width) < 1e-9, "interrupted motion jumped");
        cocoa_prepare_pane_animation(&w, 3);
        windows[0].rect.width = 70;
        cocoa_prepare_pane_animation(&w, 4);
        require(w.pane_animation.style == PANE_ANIMATION_SPRING, "Zoom style affected ordinary layout changes");
        for (unsigned disabled = 0; disabled < 3; disabled++) {
            reduce_motion = disabled == 0;
            options.window_jelly_enabled = disabled != 1;
            options.window_jelly_duration = disabled == 2 ? 0 : .35;
            strcpy(tab.layout_name, disabled == 1 ? "splits" : "stack");
            cocoa_prepare_pane_animation(&w, 5 + disabled);
            require(!w.pane_animation.active, "disabled motion still animated");
        }
        reduce_motion = false; options.window_jelly_enabled = true; options.window_jelly_duration = .35;
        free(w.pane_animation.frames); free(w.pane_animation.next_frames);
    }
    for (unsigned style = PANE_ANIMATION_SPRING; style <= PANE_ANIMATION_ELASTIC; style++)
    for (unsigned selected = 0; selected < 2; selected++) {
        Window windows[] = {{1, true, {(void *)1}, {0,0,80,100}}, {2, true, {(void *)1}, {80,0,80,100}}};
        Tab tab = {.id=1, .active_window=selected, .num_windows=2, .windows=windows, .layout_name="splits"};
        OSWindow w = {.tabs=&tab, .viewport_width=160, .viewport_height=100};
        options.window_zoom_animation = style;
        cocoa_prepare_pane_animation(&w, 1);
        strcpy(tab.layout_name, "stack");
        windows[1 - selected].visible = false;
        windows[selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 2);
        require(w.pane_animation.foreground_id == windows[selected].id, "Zoom did not start in front");
        cocoa_prepare_pane_animation(&w, 3);
        require(w.pane_animation.zoomed_id == windows[selected].id, "settled Zoom lost its owner");
        // Exit can coincide with a focus change. The pane that was zoomed,
        // not the newly focused sibling, must cover every overlapping frame.
        strcpy(tab.layout_name, "splits");
        windows[0].visible = windows[1].visible = true;
        windows[0].rect = (PaneAnimationRect){0,0,80,100};
        windows[1].rect = (PaneAnimationRect){80,0,80,100};
        tab.active_window = 1 - selected;
        cocoa_prepare_pane_animation(&w, 4);
        require(w.pane_animation.foreground_id == windows[selected].id, "exit raised the focused sibling over Zoom");
        windows[selected].rect.width -= 5;
        cocoa_prepare_pane_animation(&w, 4.04);
        require(w.pane_animation.foreground_id == windows[selected].id, "retargeting lowered the exiting Zoom pane");
        cocoa_prepare_pane_animation(&w, 5);
        require(!w.pane_animation.active && !w.pane_animation.zoomed_id, "exit retained Zoom ownership");
        windows[selected].rect.width -= 5;
        cocoa_prepare_pane_animation(&w, 6);
        require(w.pane_animation.foreground_id == windows[1 - selected].id, "ordinary layout retained old Zoom owner");
        // Changing the selected pane while zoomed must hand ownership over.
        strcpy(tab.layout_name, "stack");
        windows[selected].visible = false;
        windows[1 - selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 7);
        tab.active_window = selected;
        windows[selected].visible = true; windows[1 - selected].visible = false;
        windows[selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 7.04);
        require(w.pane_animation.foreground_id == windows[selected].id, "switching Zoom panes retained hidden owner");
        strcpy(tab.layout_name, "splits"); windows[1 - selected].visible = true;
        cocoa_prepare_pane_animation(&w, 7.08);
        windows[selected].visible = false; tab.active_window = 1 - selected;
        cocoa_prepare_pane_animation(&w, 7.12);
        require(w.pane_animation.foreground_id == windows[1 - selected].id, "removed Zoom pane retained stacking");
        tab.id = 2;
        cocoa_prepare_pane_animation(&w, 7.16);
        require(!w.pane_animation.active && !w.pane_animation.zoomed_id, "tab switch retained Zoom ownership");
        free(w.pane_animation.frames); free(w.pane_animation.next_frames);
    }
    // Four panes exercise distance-based staggering and foreground positions
    // at either end and in the middle, rather than only a two-pane ordering.
    for (unsigned style = PANE_ANIMATION_SPRING; style <= PANE_ANIMATION_ELASTIC; style++)
    for (unsigned selected = 0; selected < 4; selected++) {
        Window windows[4];
        for (unsigned i = 0; i < 4; i++)
            windows[i] = (Window){i + 1, true, {(void *)1}, {40. * i,0,40,100}};
        Tab tab = {.id=1, .active_window=selected, .num_windows=4, .windows=windows, .layout_name="splits"};
        OSWindow w = {.tabs=&tab, .viewport_width=160, .viewport_height=100};
        options.window_zoom_animation = style;
        cocoa_prepare_pane_animation(&w, 1);
        strcpy(tab.layout_name, "stack");
        for (unsigned i = 0; i < 4; i++) windows[i].visible = i == selected;
        windows[selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 2);
        PaneAnimation *a = &w.pane_animation;
        bool outgoing = style == PANE_ANIMATION_SLIDE || style == PANE_ANIMATION_CASCADE;
        require(a->live_count == 1 && a->count == (outgoing ? 4 : 1), "incorrect outgoing ghost count");
        for (size_t i = 0; i < a->count; i++) {
            PaneAnimationFrame *f = a->frames + i;
            require(f->retiring == (i >= a->live_count), "ghost precedes live content");
            same_rect(pane_animation_sample(f, 0, .35), f->from, "inexact entering start");
            same_rect(pane_animation_sample(f, .35, .35), f->target, "inexact entering endpoint");
            if (f->retiring) {
                same_rect(f->source, (PaneAnimationRect){40. * (f->id - 1),0,40,100}, "ghost lost snapshot source");
                require(outside(f->target, 160, 100), "outgoing sibling did not leave canvas");
                if (style == PANE_ANIMATION_CASCADE) {
                    require(f->fade && pane_animation_alpha(f, 0, .35) == 1 &&
                            pane_animation_alpha(f, .35, .35) == 0, "outgoing cascade did not fade completely");
                }
            }
        }
        if (style == PANE_ANIMATION_CASCADE) {
            for (size_t i = 1; i < a->count; i++) for (size_t j = 1; j < a->count; j++) {
                PaneAnimationFrame *f = a->frames + i, *g = a->frames + j;
                double fd = fabs((double)f->id - windows[selected].id), gd = fabs((double)g->id - windows[selected].id);
                require(f->delay >= 0 && f->delay <= .24, "cascade delay exceeds its bound");
                if (fd < gd) require(f->delay < g->delay, "cascade does not follow distance order");
            }
        }
        if (outgoing) {
            PaneAnimationRect before[4], sources[4]; double alpha[4];
            for (size_t i = 0; i < a->count; i++) {
                before[i] = pane_animation_sample(a->frames + i, .02, .35);
                sources[i] = a->frames[i].source;
                alpha[i] = pane_animation_alpha(a->frames + i, .02, .35);
            }
            a->capture_previous = false; // The compositor consumed the request.
            windows[selected].rect.width -= 1;
            cocoa_prepare_pane_animation(&w, 2.02);
            require(!a->capture_previous, "ghost-only retarget recaptured its snapshot");
            for (size_t i = 0; i < a->count; i++) {
                same_rect(pane_animation_sample(a->frames + i, 0, .35), before[i], "ghost retarget jumped geometry");
                require(fabs(pane_animation_alpha(a->frames + i, 0, .35) - alpha[i]) < 1e-8,
                        "ghost retarget jumped opacity");
                if (a->frames[i].retiring) same_rect(a->frames[i].source, sources[i], "ghost retarget changed source");
            }
        }
        // Reversing before completion must reuse both live and disappearing
        // sibling presentations, including their partially faded opacity.
        PaneAnimationRect before[4]; double alpha[4]; bool existed[4];
        for (unsigned i = 0; i < 4; i++) {
            existed[i] = outgoing || i == selected;
            if (existed[i]) {
                PaneAnimationFrame *f = find_frame(a, windows[i].id);
                before[i] = pane_animation_sample(f, outgoing ? .02 : .04, .35);
                alpha[i] = pane_animation_alpha(f, outgoing ? .02 : .04, .35);
            }
            windows[i].visible = true;
            windows[i].rect = (PaneAnimationRect){40. * i,0,40,100};
        }
        strcpy(tab.layout_name, "splits");
        cocoa_prepare_pane_animation(&w, 2.04);
        require(a->live_count == 4 && a->count == 4, "reversal duplicated ghosts");
        for (unsigned i = 0; i < 4; i++) {
            PaneAnimationFrame *f = find_frame(a, windows[i].id);
            require(!f->retiring, "reversed sibling remained a ghost");
            if (existed[i]) {
                same_rect(pane_animation_sample(f, 0, .35), before[i], "reversal jumped geometry");
                require(fabs(pane_animation_alpha(f, 0, .35) - alpha[i]) < 1e-8, "reversal jumped opacity");
            }
            before[i] = pane_animation_sample(f, .02, .35);
            alpha[i] = pane_animation_alpha(f, .02, .35);
        }
        windows[selected].rect.width -= 3;
        cocoa_prepare_pane_animation(&w, 2.06);
        for (unsigned i = 0; i < 4; i++) {
            PaneAnimationFrame *f = find_frame(a, windows[i].id);
            same_rect(pane_animation_sample(f, 0, .35), before[i], "retarget jumped geometry");
            require(fabs(pane_animation_alpha(f, 0, .35) - alpha[i]) < 1e-8, "retarget jumped opacity");
        }
        cocoa_prepare_pane_animation(&w, 3);
        // Enter again after completion; stale ghosts must not accumulate.
        strcpy(tab.layout_name, "stack");
        for (unsigned i = 0; i < 4; i++) windows[i].visible = i == selected;
        windows[selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 4);
        cocoa_prepare_pane_animation(&w, 5);
        require(!a->active, "completed Zoom remained active");
        windows[selected].rect.width -= 1;
        cocoa_prepare_pane_animation(&w, 6);
        require(a->count == 1 && a->live_count == 1 && !a->frames[0].retiring, "completed ghosts were re-emitted");
        // Compatibility and accessibility changes cancel, not retarget, motion.
        w.viewport_width++;
        cocoa_prepare_pane_animation(&w, 6.01);
        require(!a->active && !a->content_valid && !a->capture_previous, "viewport change retained stale animation");
        tab.id++;
        cocoa_prepare_pane_animation(&w, 6.02);
        require(!a->active && !a->content_valid && !a->capture_previous, "tab change retained stale animation");
        free(a->frames); free(a->next_frames);
    }
    // A settled Zoom exit introduces new siblings from beyond the viewport.
    for (unsigned style = PANE_ANIMATION_SLIDE; style <= PANE_ANIMATION_CASCADE; style++)
    for (unsigned selected = 0; selected < 4; selected++)
    for (unsigned retained_ghosts = 0; retained_ghosts < 2; retained_ghosts++) {
        Window windows[4];
        for (unsigned i = 0; i < 4; i++)
            windows[i] = (Window){i + 1, i == selected, {(void *)1}, {0,0,160,100}};
        Tab tab = {.id=1, .active_window=selected, .num_windows=4, .windows=windows, .layout_name="stack"};
        OSWindow w = {.tabs=&tab, .viewport_width=160, .viewport_height=100};
        options.window_zoom_animation = style;
        if (retained_ghosts) {
            strcpy(tab.layout_name, "splits");
            for (unsigned i = 0; i < 4; i++) {
                windows[i].visible = true;
                windows[i].rect = (PaneAnimationRect){40. * i,0,40,100};
            }
            cocoa_prepare_pane_animation(&w, .1);
            strcpy(tab.layout_name, "stack");
            for (unsigned i = 0; i < 4; i++) windows[i].visible = i == selected;
            windows[selected].rect = (PaneAnimationRect){0,0,160,100};
            cocoa_prepare_pane_animation(&w, .2);
            cocoa_prepare_pane_animation(&w, .6);
        }
        cocoa_prepare_pane_animation(&w, 1);
        strcpy(tab.layout_name, "splits");
        for (unsigned i = 0; i < 4; i++) {
            windows[i].visible = true;
            windows[i].rect = (PaneAnimationRect){40. * i,0,retained_ghosts ? 28. + 4 * i : 40,100};
        }
        cocoa_prepare_pane_animation(&w, 2);
        PaneAnimation *a = &w.pane_animation;
        require(a->count == 4 && a->live_count == 4 && !a->capture_previous, "exit introduced retiring ghosts");
        for (unsigned i = 0; i < 4; i++) {
            PaneAnimationFrame *f = find_frame(a, windows[i].id);
            same_rect(pane_animation_sample(f, .35, .35), f->target, "exit missed endpoint");
            if (i == selected) continue;
            require(outside(f->from, 160, 100), "new sibling did not enter from offscreen");
            require(f->from.width == f->target.width && f->from.height == f->target.height,
                    "settled sibling reused stale ghost dimensions");
            if (style == PANE_ANIMATION_CASCADE) {
                require(f->fade && pane_animation_alpha(f, 0, .35) == 0 &&
                        pane_animation_alpha(f, .35, .35) == 1, "new cascade sibling did not fade in");
                same_rect(pane_animation_sample(f, f->delay * .35, .35), f->from, "cascade moved before its delay");
                require(pane_animation_alpha(f, f->delay * .35, .35) == 0, "cascade faded before its delay");
                for (unsigned j = 0; j < 4; j++) {
                    if (j == selected || abs((int)i - (int)selected) >= abs((int)j - (int)selected)) continue;
                    require(f->delay < find_frame(a, windows[j].id)->delay, "exit cascade ignored distance order");
                }
            }
        }
        // Exit-to-entry reversal captures the uncomposited live attachment,
        // not GL_FRONT presentation pixels, so snapshot source stays target.
        PaneAnimationRect source[4], presented[4]; double alpha[4];
        for (unsigned i = 0; i < 4; i++) {
            PaneAnimationFrame *f = find_frame(a, windows[i].id);
            source[i] = f->target;
            presented[i] = pane_animation_sample(f, .005, .35);
            alpha[i] = pane_animation_alpha(f, .005, .35);
            windows[i].visible = i == selected;
        }
        a->content_valid = true; a->capture_previous = false;
        strcpy(tab.layout_name, "stack"); windows[selected].rect = (PaneAnimationRect){0,0,160,100};
        cocoa_prepare_pane_animation(&w, 2.005);
        require(a->capture_previous && a->capture_content, "exit reversal did not capture live content");
        for (unsigned i = 0; i < 4; i++) {
            PaneAnimationFrame *f = find_frame(a, windows[i].id);
            same_rect(pane_animation_sample(f, 0, .35), presented[i], "exit reversal jumped geometry");
            require(fabs(pane_animation_alpha(f, 0, .35) - alpha[i]) < 1e-8, "exit reversal jumped opacity");
            if (i != selected) same_rect(f->source, source[i], "live-content snapshot sampled presentation geometry");
        }
        // Accessibility can change between display ticks without a layout
        // mutation; cancel pending captures even on this no-change path.
        reduce_motion = true;
        cocoa_prepare_pane_animation(&w, 2.006);
        require(!a->active && !a->capture_previous, "unchanged disabled layout retained snapshot capture");
        reduce_motion = false;
        for (unsigned disabled = 0; disabled < 3; disabled++) {
            reduce_motion = disabled == 0;
            options.window_jelly_enabled = disabled != 1;
            options.window_jelly_duration = disabled == 2 ? 0 : .35;
            windows[selected].rect.width -= 1;
            cocoa_prepare_pane_animation(&w, 2.01 + .01 * disabled);
            require(!a->active && !a->capture_previous, "disabled motion retained a snapshot transition");
        }
        reduce_motion = false; options.window_jelly_enabled = true; options.window_jelly_duration = .35;
        free(a->frames); free(a->next_frames);
    }
    // Elastic changes clipping bounds on separate axes, never content size.
    PaneAnimationFrame elastic = {.style=PANE_ANIMATION_ELASTIC, .from={10,20,40,30}, .target={30,40,120,90}};
    PaneAnimationRect p = pane_animation_sample(&elastic, .04, .35);
    require(fabs((p.width - 40) / 80 - (p.height - 30) / 60) > 1e-4, "elastic axes have identical phases");
    PaneAnimationRect content = pane_animation_content_rect(&elastic, p);
    require(content.width == 120 && content.height == 90, "elastic scaled its content");
    same_rect(pane_animation_sample(&elastic, 0, .35), elastic.from, "elastic start is not exact");
    same_rect(pane_animation_sample(&elastic, .35, .35), elastic.target, "elastic end is not exact");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='zoom-state-') as directory:
            probe, executable = Path(directory) / 'probe.c', Path(directory) / 'probe'
            probe.write_text(prelude + implementation + scenario)
            result = subprocess.run(['clang', '-O2', '-I', str(root), str(probe), '-o', str(executable)], capture_output=True, text=True)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.ae(result.returncode, 0, result.stdout + result.stderr)

    def test_display_frames_are_not_throttled_by_output_batching(self):
        if not shutil.which('clang'):
            self.skipTest('Native render scheduler probe requires clang')
        source_dir = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        source = (source_dir / 'kitty' / 'child-monitor.c').read_text()
        start = source.index('static void\nrender(monotonic_t now, bool input_read)')
        end = source.index('\n#undef TD\n}', start) + len('\n#undef TD\n}')
        # Execute the production scheduler with a deterministic display clock.
        # No application, terminal child, graphics context or real window is started.
        prelude = r'''
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef int64_t monotonic_t;
#define MONOTONIC_T_MIN INT64_MIN
#define OPT(x) options.x
#define EVDBG(...) do {} while (0)
#define call_boss(...) do {} while (0)
#define debug_rendering(...) do {} while (0)
#define USE_RENDER_FRAMES sync_frames
#define RENDER_FRAME_READY 1
#define __APPLE__ 1
static bool sync_frames = true;
static struct {monotonic_t repaint_delay;} options;
typedef struct {bool active;} PaneAnimation;
typedef struct {bool in_progress;} LiveResize;
typedef struct {
    PaneAnimation pane_animation;
    LiveResize live_resize;
    unsigned id, keep_rendering_till_swap, render_state, painted;
    bool input_held, needs_render, visible;
} OSWindow;
static OSWindow windows[2];
static struct {
    bool check_for_active_animated_images;
    struct {unsigned os_window;} thumbnail_callback;
    size_t num_os_windows;
    OSWindow *os_windows;
} global_state = {.num_os_windows=2, .os_windows=windows};
static void set_maximum_wait(monotonic_t wait) {(void)wait;}
static bool should_os_window_be_rendered(OSWindow *w) {return w->visible;}
static bool render_os_window(OSWindow *w, monotonic_t now, bool scan) {
    (void)now; (void)scan;
    if (!w->visible || w->render_state != RENDER_FRAME_READY) return false;
    w->painted++;
    w->render_state = 0;
    return true;
}
'''
        scenario = r'''
static void require(bool condition, const char *message) {
    if (!condition) {fprintf(stderr, "%s\n", message); exit(1);}
}
int main(int argc, char **argv) {
    require(argc == 4, "expected rate, repaint delay and sync mode");
    const unsigned hz = (unsigned)atoi(argv[1]);
    options.repaint_delay = (monotonic_t)atoi(argv[2]) * 1000000;
    sync_frames = atoi(argv[3]) != 0;
    windows[0].id=1; windows[1].id=2;
    windows[0].visible=windows[1].visible=true;
    windows[0].pane_animation.active=true;
    monotonic_t now=1000000000ll;
    for (unsigned frame=0; frame<hz; frame++) {
        windows[0].render_state=windows[1].render_state=RENDER_FRAME_READY;
        global_state.check_for_active_animated_images=true;
        now=1000000000ll+(monotonic_t)frame*1000000000ll/hz;
        render(now, false);
    }
    const unsigned ordinary_expected = (hz-1) / ((options.repaint_delay*hz+999999999ll)/1000000000ll) + 1;
    require(windows[1].painted == ordinary_expected, "animation changed ordinary window output limit");
    require(windows[0].painted == (sync_frames ? hz : ordinary_expected), "animation skipped ready display frames or bypassed unsynchronized limit");
    // Ending motion must immediately restore ordinary batching, not keep repainting.
    windows[0].pane_animation.active=false;
    windows[0].render_state=RENDER_FRAME_READY;
    unsigned before=windows[0].painted;
    render(now+1, false);
    require(windows[0].painted==before, "finished animation bypassed ordinary output delay");
    // Input remains latency-sensitive regardless of the output batching deadline.
    render(now+2, true);
    require(windows[0].painted==before+1, "pending input was delayed");
    printf("%uHz: animation=%u ordinary=%u sync=%d\n", hz, sync_frames ? hz : ordinary_expected, ordinary_expected, sync_frames);
    return 0;
}
'''
        build_dir = source_dir / 'build'
        build_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='pane-cadence-', dir=build_dir) as directory:
            probe = Path(directory) / 'probe.c'
            executable = Path(directory) / 'probe'
            probe.write_text(prelude + source[start:end] + scenario)
            compiled = subprocess.run(['clang', '-O2', str(probe), '-o', str(executable)], capture_output=True, text=True)
            self.ae(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            for hz in (60, 120, 144, 160, 240):
                for delay in (8, 10):
                    for sync in (0, 1):
                        with self.subTest(hz=hz, delay=delay, sync=sync):
                            result = subprocess.run([str(executable), str(hz), str(delay), str(sync)], capture_output=True, text=True, timeout=5)
                            self.ae(result.returncode, 0, result.stdout + result.stderr)


class TestPaneAnimationPixels(BaseTest):
    def test_pane_animation_preserves_content_pixels(self):
        from kitty.constants import is_macos

        if not is_macos or not shutil.which('clang'):
            self.skipTest('Offscreen pane compositor probe requires macOS and clang')
        from kitty.shaders.slang import glsl_shaders, load_glsl_metadata

        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        source = (root / 'kitty/shaders.c').read_text()
        helper_start = source.index('static void\ncapture_pane_animation_previous(')
        helper_end = source.index('\n#endif', helper_start)
        start = source.index('static void\ndraw_pane_animation(')
        end = source.index('\n#endif', start)
        monitor = (root / 'kitty/child-monitor.c').read_text()
        content_start = monitor.index('static Window *\nrender_prepared_os_window_content(')
        content_end = monitor.index('\nstatic void\nrender_prepared_os_window(', content_start)
        # Compile the real generated shader variants, including their uniform
        # metadata: a handwritten fragment shader would hide sRGB regressions.
        shaders = 'static const char *shader_sources[2][2] = {\n'
        for variant in ('premult', 'srgb_premult'):
            shaders += '{' + ','.join(json.dumps(s) for s in glsl_shaders('graphics', variant)) + '},\n'
        shaders += '};\n'
        uniforms = load_glsl_metadata()['graphics']['loose_uniforms']
        uniform_names = 'static const char *uniform_names[][2] = {\n'
        uniform_names += ''.join('{' + json.dumps(k) + ',' + json.dumps(v) + '},\n' for k, v in uniforms.items())
        uniform_names += '};\n'
        prelude = r'''
#define GL_SILENCE_DEPRECATION
#include <OpenGL/OpenGL.h>
#include <OpenGL/gl3.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include "kitty/pane-animation.h"
#define MAX(a,b) ((a) > (b) ? (a) : (b))
#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define arraysz(a) (sizeof(a) / sizeof((a)[0]))
#define OPT(x) options.x
#define GRAPHICS_UNIT 0
#define GRAPHICS_PREMULT_PROGRAM 0
#define GRAPHICS_SRGB_PREMULT_PROGRAM 1
typedef double monotonic_t;
typedef unsigned color_type;
typedef struct {color_type rgb;} DynamicColor;
typedef struct {DynamicColor default_bg;} Colors;
typedef struct {Colors overridden, configured;} ColorProfile;
typedef struct {int left, top, right, bottom;} Region;
typedef struct {int left, top, width, height;} Viewport;
typedef struct {
    ColorProfile *color_profile;
    unsigned start_visual_bell_at, start_drag_overlay_at, progress_state;
    int glyph_offset, cursor_offset;
    bool cursor_visible;
    color_type output_rgb;
} Screen;
typedef struct {Screen *screen; Region geometry;} WindowRenderData;
typedef struct {
    unsigned long long id;
    WindowRenderData render_data, window_title_render_data;
    bool visible, animation_content_dirty;
} Window;
typedef struct {unsigned vao_idx, num_border_rects; void *rect_buf; bool is_dirty;} BorderRects;
typedef struct {BorderRects border_rects; unsigned num_windows, active_window; Window *windows;} Tab;
typedef struct {
    PaneAnimation pane_animation;
    int viewport_width, viewport_height;
    Tab *tabs;
    unsigned active_tab, num_tabs;
    bool has_too_few_tabs;
    WindowRenderData tab_bar_render_data;
    bool tab_bar_overlay;
} OSWindow;
static struct {color_type background; unsigned progress_bar;} options = {.background=0x193451};
#define TD os_window->tab_bar_render_data
#define WD w->render_data
#define PROGRESS_BAR_HIDDEN 0
#define PROGRESS_STATE_INDETERMINATE 1
#define ANIMATION_SAMPLE_WAIT .01
static void set_maximum_wait(double t) {(void)t;}
static void setup_os_window_for_rendering(OSWindow *, Tab *, Window *, bool, monotonic_t);
static void draw_borders(unsigned, unsigned, void *, bool, color_type, unsigned, bool, OSWindow *);
static void draw_rounded_borders(BorderRects *, color_type, unsigned, bool, OSWindow *);
static void draw_cells(WindowRenderData *, OSWindow *, bool, bool, bool, Window *, Window *, monotonic_t);
static struct {bool supports_framebuffer_srgb;} global_state;
static GLuint programs[2], framebuffer, output_framebuffer;
// Redirect only the probe's default framebuffer reads to an offscreen FBO.
// The production capture path runs unchanged; no window or GUI is created.
static void probe_bind_framebuffer(GLenum target, GLuint f) {
    glBindFramebuffer(target, f ? f : framebuffer);
}
static void probe_read_buffer(GLenum buffer) {
    glReadBuffer(buffer == GL_FRONT || buffer == GL_BACK ? GL_COLOR_ATTACHMENT0 : buffer);
}
#define glBindFramebuffer probe_bind_framebuffer
#define glReadBuffer probe_read_buffer
static const int width = 160, height = 120;
static Region central;
static float opacity = 1;
static void require(bool ok, const char *message) {
    if (!ok) {fprintf(stderr, "%s\n", message); exit(1);}
}
static void fatal(const char *format, ...) {
    va_list args; va_start(args, format); vfprintf(stderr, format, args); va_end(args); exit(1);
}
static double monotonic_t_to_s_double(double t) {return t;}
static void free_texture(GLuint *t) {glDeleteTextures(1, t); *t = 0;}
static void free_framebuffer(GLuint *f) {glDeleteFramebuffers(1, f); *f = 0;}
static const char *check_framebuffer_status(void) {
    return glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE ? NULL : "incomplete framebuffer";
}
static void bind_vertex_array(GLuint vao) {glBindVertexArray(vao);}
static void unbind_vertex_array(void) {glBindVertexArray(0);}
static void bind_program(int p) {glUseProgram(programs[p]);}
static void unbind_program(void) {glUseProgram(0);}
'''
        prelude += uniform_names + shaders + r'''
static GLint program_uniform_location(int p, const char *name) {
    for (size_t i = 0; i < arraysz(uniform_names); i++)
        if (!strcmp(name, uniform_names[i][0])) return glGetUniformLocation(programs[p], uniform_names[i][1]);
    fatal("Unknown graphics uniform: %s", name); return -1;
}
static void set_framebuffer_to_use_for_output(GLuint f) {output_framebuffer = f;}
static void bind_framebuffer_for_output(GLuint f) {
    glBindFramebuffer(GL_FRAMEBUFFER, f ? f : (output_framebuffer ? output_framebuffer : framebuffer));
}
static void set_gpu_viewport(int w, int h) {glViewport(0, 0, w, h);}
static void draw_quad(bool blend, unsigned instances) {
    require(!blend && !instances, "unexpected pane compositor draw mode");
    glDisable(GL_BLEND); glBlendFunc(GL_ONE, GL_ZERO); glDrawArrays(GL_TRIANGLE_FAN, 0, 4);
}
static void os_window_regions(OSWindow *w, Region *region, Region *bar) {
    (void)w; (void)bar; *region = central;
}
static void enable_scissor_using_top_left_origin(Viewport v, unsigned h) {
    glEnable(GL_SCISSOR_TEST); glScissor(v.left, h - v.top - v.height, v.width, v.height);
}
static void disable_scissor(void) {glDisable(GL_SCISSOR_TEST);}
static float effective_os_window_alpha(OSWindow *w) {(void)w; return opacity;}
static DynamicColor colorprofile_to_color(ColorProfile *cp, DynamicColor value, DynamicColor fallback) {
    (void)cp; (void)fallback; return value;
}
'''
        scenario = r'''
static GLuint shader(GLenum type, const char *text) {
    GLuint s = glCreateShader(type); glShaderSource(s, 1, &text, NULL); glCompileShader(s);
    GLint ok; glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {char log[2048]; glGetShaderInfoLog(s, sizeof(log), NULL, log); fprintf(stderr, "%s", log); exit(1);}
    return s;
}
static unsigned char source_pixels[160 * 120 * 4];
static unsigned char previous_pixels[160 * 120 * 4];
static void rgba(color_type rgb, float alpha, unsigned char *pixel) {
    pixel[0] = (unsigned char)round(((rgb >> 16) & 255) * alpha);
    pixel[1] = (unsigned char)round(((rgb >> 8) & 255) * alpha);
    pixel[2] = (unsigned char)round((rgb & 255) * alpha);
    pixel[3] = (unsigned char)round(255 * alpha);
}
static void draw_rect(int x, int y, int w, int h, color_type rgb, float alpha) {
    unsigned char pixel[4]; rgba(rgb, alpha, pixel);
    enable_scissor_using_top_left_origin((Viewport){x, y, w, h}, height);
    glClearColor(pixel[0] / 255.f, pixel[1] / 255.f, pixel[2] / 255.f, pixel[3] / 255.f);
    glClear(GL_COLOR_BUFFER_BIT); disable_scissor();
}
static void expect_rect(int x, int y, int w, int h, color_type rgb, float alpha) {
    unsigned char pixel[4]; rgba(rgb, alpha, pixel);
    for (int py = MAX(0, y); py < MIN(height, y + h); py++)
        for (int px = MAX(0, x); px < MIN(width, x + w); px++)
            memcpy(source_pixels + 4 * (py * width + px), pixel, 4);
}
static void paint_rect(int x, int y, int w, int h, color_type rgb, float alpha) {
    draw_rect(x, y, w, h, rgb, alpha);
    expect_rect(x, y, w, h, rgb, alpha);
}
static void capture_previous(OSWindow *w) {
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glDisable(GL_FRAMEBUFFER_SRGB);
    draw_rect(0, 0, width, height, 0x284c70, opacity);
    draw_rect(10, 10, 55, 65, 0x746348, opacity);
    for (int y = 0; y < 7; y++) for (int x = 0; x < 11; x++)
        draw_rect(33 + x, 41 + y, 1, 1, ((x + y) & 1) ? 0x36b4ce : 0xd57249, opacity);
    draw_rect(20, 20, 6, 10, 0xffffff, 1);
    unsigned char pixels[160 * 120 * 4];
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    for (int y = 0; y < height; y++)
        memcpy(previous_pixels + 4 * (y * width), pixels + 4 * ((height - 1 - y) * width), 4 * width);
    w->pane_animation.capture_previous = true;
    capture_pane_animation_previous(w);
    require(!w->pane_animation.capture_previous, "snapshot capture was not consumed");
    require(w->pane_animation.previous_texture_id != 0, "focus snapshot was not captured");
}
static void paint_source(OSWindow *w, const color_type *backgrounds, int marker_offset) {
    bind_framebuffer_for_output(w->pane_animation.framebuffer_id);
    glDisable(GL_FRAMEBUFFER_SRGB);
    // Final content is already premultiplied and sRGB-encoded, as with the
    // production final-content pass. An sRGB sampler must decode and re-encode
    // these stored RGB channels without unpremultiplying or changing alpha.
    paint_rect(0, 0, width, height, 0xff0000, 1);
    for (size_t i = 0; i < w->pane_animation.live_count; i++) {
        PaneAnimationRect r = w->pane_animation.frames[i].target;
        paint_rect(r.x, r.y, r.width, r.height, backgrounds[i], opacity);
        paint_rect(r.x + marker_offset, r.y + 8, 6, 10, 0xffffff, 1);
        paint_rect(r.x + 2, r.y + 3, 5, 4, i ? 0x5b79c9 : 0x91b75d, opacity);
        // A high-frequency image patch catches scaling/filtering independently
        // of solid-color glyphs and backgrounds.
        for (int y = 0; y < 7; y++) for (int x = 0; x < 11; x++)
            paint_rect(r.x + 12 + x, r.y + 33 + y, 1, 1, ((x + y) & 1) ? 0x36b4ce : 0xd57249, opacity);
    }
    // Four distinct strips catch a missing restore, wrong origin or accidental
    // clearing of the tab bar and margins, including on freshly rendered frames.
    paint_rect(0, 0, width, central.top, 0x526a91, opacity);
    paint_rect(0, central.bottom, width, height - central.bottom, 0xa46c39, opacity);
    paint_rect(0, central.top, central.left, central.bottom - central.top, 0x388b74, opacity);
    paint_rect(central.right, central.top, width - central.right, central.bottom - central.top, 0x8564ab, opacity);
}
static void poison_output(void) {
    glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glDisable(GL_FRAMEBUFFER_SRGB); disable_scissor();
    glClearColor(1, 0, 1, 0); glClear(GL_COLOR_BUFFER_BIT);
}
static void capture_content(OSWindow *w) {
    unsigned char original[160 * 120 * 4], captured[160 * 120 * 4];
    bind_framebuffer_for_output(w->pane_animation.framebuffer_id);
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, original);
    for (int y = 0; y < height; y++)
        memcpy(previous_pixels + 4 * (y * width), original + 4 * ((height - 1 - y) * width), 4 * width);
    // The default framebuffer is intentionally unrelated to the live cache.
    // Capturing it, or decoding/re-encoding premultiplied RGB, corrupts ghosts.
    poison_output();
    w->pane_animation.capture_previous = w->pane_animation.capture_content = true;
    capture_pane_animation_previous(w);
    require(!w->pane_animation.capture_previous && !w->pane_animation.capture_content,
            "live attachment snapshot request was not consumed");
    require(w->pane_animation.previous_texture_id != 0, "live attachment snapshot was not captured");
    glBindTexture(GL_TEXTURE_2D, w->pane_animation.previous_texture_id);
    glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_UNSIGNED_BYTE, captured);
    require(!memcmp(original, captured, sizeof(original)), "live attachment snapshot changed encoded RGB or alpha");
}
// Independent delayed-opacity oracle, including interrupted partial fades.
static double expected_alpha(const PaneAnimationFrame *f, double t, double duration) {
    if (!f->fade) return 1;
    double start = duration * f->delay, p;
    if (t <= start) p = 0;
    else if (t >= duration) p = 1;
    else p = (1 - exp(-8 * (t - start) / (duration - start))) / (1 - exp(-8));
    return f->alpha_from * (1 - p) + f->alpha_to * p;
}
static void check_pixels(OSWindow *w, const color_type *backgrounds, double t) {
    PaneAnimation *a = &w->pane_animation;
    unsigned char pixels[160 * 120 * 4];
    GLint bound; glGetIntegerv(GL_FRAMEBUFFER_BINDING, &bound);
    require((GLuint)bound == framebuffer, "compositor did not bind the output framebuffer");
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    Viewport presentations[4];
    require(a->count <= arraysz(presentations), "too many test panes");
    for (size_t i = 0; i < a->count; i++) {
        PaneAnimationFrame *f = a->frames + i;
        PaneAnimationRect p = a->style == PANE_ANIMATION_FOCUS && f->id != a->foreground_id ?
            (f->retiring ? f->source : f->target) : pane_animation_sample(f, t, a->duration);
        presentations[i] = (Viewport){round(p.x), round(p.y), round(p.width), round(p.height)};
    }
    int whites = 0, expected_whites = 0;
    for (int y = 0; y < height; y++) for (int x = 0; x < width; x++) {
        unsigned char expected[4];
        bool crisp_content = false;
        memcpy(expected, source_pixels + 4 * (y * width + x), 4);
        if (x >= central.left && x < central.right && y >= central.top && y < central.bottom) {
            rgba(options.background, opacity, expected);
            bool focus = a->style == PANE_ANIMATION_FOCUS && a->previous_texture_id;
            if (focus) {
                double p = pane_animation_ease(t, a->duration);
                unsigned char old[4];
                memcpy(old, previous_pixels + 4 * (y * width + x), 4);
                for (unsigned channel = 0; channel < 4; channel++)
                    expected[channel] = (unsigned char)round(old[channel] * (1 - p) + expected[channel] * p);
            }
            for (unsigned layer = 0; layer < 2; layer++) for (size_t i = 0; i < a->count; i++) {
                if ((a->frames[i].id == a->foreground_id) != (layer == 1)) continue;
                PaneAnimationFrame *f = a->frames + i;
                bool fading = (focus && f->id != a->foreground_id) || f->fade;
                Viewport p = presentations[i];
                int dx = x - p.left, dy = y - p.top;
                if (dx < 0 || dy < 0 || dx >= p.width || dy >= p.height) continue;
                crisp_content = false;
                unsigned char under[4]; memcpy(under, expected, 4);
                PaneAnimationRect rect = f->retiring ? f->source : f->target;
                const unsigned char *cache = f->retiring ? previous_pixels : source_pixels;
                rgba(backgrounds[i], opacity, expected);
                // Reveal clips stationary final-layout content; all other
                // styles translate original-sized glyph/image pixels only.
                int sx = f->style == PANE_ANIMATION_REVEAL ? x : (int)rect.x + dx;
                int sy = f->style == PANE_ANIMATION_REVEAL ? y : (int)rect.y + dy;
                bool has_source = sx >= rect.x && sy >= rect.y && sx < rect.x + rect.width &&
                    sy < rect.y + rect.height && sx >= 0 && sx < width && sy >= 0 && sy < height;
                if (has_source) memcpy(expected, cache + 4 * (sy * width + sx), 4);
                if (has_source && !fading) crisp_content = true;
                if (fading) {
                    double progress = focus && f->id != a->foreground_id ?
                        pane_animation_ease(t, a->duration) : expected_alpha(f, t, a->duration);
                    if (!has_source) progress = 0;
                    for (unsigned channel = 0; channel < 4; channel++)
                        expected[channel] = (unsigned char)round(under[channel] * (1 - progress) + expected[channel] * progress);
                }
            }
        }
        unsigned char *v = pixels + 4 * ((height - 1 - y) * width + x);
        bool white = v[0] > 250 && v[1] > 250 && v[2] > 250;
        bool marker = expected[0] > 250 && expected[1] > 250 && expected[2] > 250;
        require(marker == white, "glyph pixels were scaled, filtered or clipped incorrectly");
        whites += white; expected_whites += marker;
        if (crisp_content) for (unsigned channel = 0; channel < 4; channel++)
            require(v[channel] == expected[channel], "source or endpoint content lost exact pixels");
        for (int channel = 0; channel < 4; channel++) if (abs(v[channel] - expected[channel]) > 2)
            fatal("Pixel (%d,%d) channel %d: got %u expected %u (sRGB=%d alpha=%.1f t=%.3f panes=%zu)\n",
                  x, y, channel, v[channel], expected[channel], global_state.supports_framebuffer_srgb, opacity, t, a->count);
        if (v[0] > 250 && v[1] < 5)
            fatal("Adjacent pane pixels leaked at (%d,%d), style=%d t=%.3f panes=%zu\n", x, y, a->style, t, a->count);
    }
    require(whites == expected_whites, "incorrect unscaled glyph footprint");
    // Drawing a presentation frame must never overwrite the unscaled cache.
    bind_framebuffer_for_output(a->framebuffer_id);
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    for (int y = 0; y < height; y++)
        require(!memcmp(pixels + 4 * (y * width), source_pixels + 4 * ((height - 1 - y) * width), 4 * width),
                "compositor modified its source framebuffer");
    require(glGetError() == GL_NO_ERROR, "OpenGL error in pane compositor");
}
// The renderer's terminal/border seams draw real pixels but never update the
// expected cache. In particular, skipping the wrong pane cannot hide a failure.
static unsigned outside_revision;
static unsigned pane_draws, decoration_draws;
static const color_type outside_colors[][4] = {
    {0x526a91, 0xa46c39, 0x388b74, 0x8564ab},
    {0x71985d, 0x645cab, 0xa26348, 0x427e9b},
};
static void setup_os_window_for_rendering(OSWindow *w, Tab *tab, Window *active, bool start, monotonic_t now) {
    (void)tab; (void)active; (void)now;
    require(start, "unexpected content renderer setup phase");
    prepare_pane_animation_target(w);
    set_framebuffer_to_use_for_output(w->pane_animation.framebuffer_id);
    bind_framebuffer_for_output(0);
    glDisable(GL_FRAMEBUFFER_SRGB);
}
static void draw_borders(unsigned vao, unsigned count, void *rects, bool dirty, color_type bg,
                         unsigned visible, bool same_bg, OSWindow *w) {
    (void)vao; (void)count; (void)rects; (void)dirty; (void)bg; (void)visible; (void)same_bg; (void)w;
    decoration_draws++;
    draw_rect(0, 0, width, height, 0xff0000, 1);
    draw_rect(0, central.bottom, width, height - central.bottom, outside_colors[outside_revision][1], opacity);
    draw_rect(0, central.top, central.left, central.bottom - central.top, outside_colors[outside_revision][2], opacity);
}
static void draw_rounded_borders(BorderRects *rects, color_type bg, unsigned visible, bool same_bg, OSWindow *w) {
    (void)rects; (void)bg; (void)visible; (void)same_bg; (void)w;
    decoration_draws++;
    draw_rect(central.right, central.top, width - central.right, central.bottom - central.top,
              outside_colors[outside_revision][3], opacity);
}
static void draw_cells(WindowRenderData *rd, OSWindow *w, bool active, bool bar, bool only,
                       Window *pane, Window *title, monotonic_t now) {
    (void)active; (void)bar; (void)only; (void)pane; (void)title; (void)now;
    if (rd == &w->tab_bar_render_data) {
        decoration_draws++;
        draw_rect(0, 0, width, central.top, outside_colors[outside_revision][0], opacity);
        return;
    }
    pane_draws++;
    Region r = rd->geometry;
    Screen *s = rd->screen;
    draw_rect(r.left, r.top, r.right - r.left, r.bottom - r.top, s->color_profile->overridden.default_bg.rgb, opacity);
    draw_rect(r.left + s->glyph_offset, r.top + 8, 6, 10, 0xffffff, 1);
    draw_rect(r.left + 2, r.top + 3, 5, 4, s->output_rgb, opacity);
    if (s->cursor_visible) draw_rect(r.left + s->cursor_offset, r.top + 25, 3, 8, 0x41dce8, 1);
}
static void expect_pane(Region r, color_type bg, int glyph, color_type output, int cursor, bool cursor_visible) {
    expect_rect(r.left, r.top, r.right - r.left, r.bottom - r.top, bg, opacity);
    expect_rect(r.left + glyph, r.top + 8, 6, 10, 0xffffff, 1);
    expect_rect(r.left + 2, r.top + 3, 5, 4, output, opacity);
    if (cursor_visible) expect_rect(r.left + cursor, r.top + 25, 3, 8, 0x41dce8, 1);
}
static void check_source_foreground(GLuint vao) {
    ColorProfile profiles[] = {{.overridden.default_bg.rgb=0x5387b3}, {.overridden.default_bg.rgb=0xad6d39}};
    Screen screens[] = {{.color_profile=profiles}, {.color_profile=profiles + 1}};
    Window windows[] = {
        {.id=1, .visible=true, .render_data={.screen=screens, .geometry={18,24,100,84}}},
        {.id=2, .visible=true, .render_data={.screen=screens + 1, .geometry={70,24,142,84}}},
    };
    Tab tab = {.border_rects.vao_idx=vao, .num_windows=2, .windows=windows};
    PaneAnimationFrame frames[] = {
        {.id=1, .from={18,24,82,60}, .target={18,24,82,60}},
        {.id=2, .from={70,24,72,60}, .target={70,24,72,60}},
    };
    OSWindow w = {.viewport_width=width, .viewport_height=height, .tabs=&tab, .num_tabs=1,
        .pane_animation={.active=true, .frames=frames, .count=2, .live_count=2, .duration=.35, .foreground_id=1}};
    central = (Region){6,12,width - 7,height - 9};
    render_prepared_os_window_content(&w, 0x5387b3, 2, false, 0);
    poison_output(); draw_pane_animation(&w, &tab, 0);
    unsigned char actual[4], expected[4];
    glReadPixels(80,height - 50 - 1,1,1,GL_RGBA,GL_UNSIGNED_BYTE,actual);
    rgba(0x5387b3,opacity,expected);
    for (unsigned c=0;c<4;c++) require(abs(actual[c]-expected[c])<=2,
        "foreground source pixels were overwritten by a later sibling");
    // A partial sibling redraw can overlap an otherwise-clean Zoom owner.
    // The active terminal is deliberately not the presentation foreground.
    tab.active_window = 1;
    w.pane_animation.overlapping_content = w.pane_animation.partial_content = true;
    windows[0].animation_content_dirty = false; windows[1].animation_content_dirty = true;
    profiles[1].overridden.default_bg.rgb = 0x7c43a9;
    screens[1].output_rgb = 0x3da96c;
    render_prepared_os_window_content(&w, 0x7c43a9, 2, false, .04);
    poison_output(); draw_pane_animation(&w, &tab, .04);
    glReadPixels(80,height - 50 - 1,1,1,GL_RGBA,GL_UNSIGNED_BYTE,actual);
    for (unsigned c=0;c<4;c++) require(abs(actual[c]-expected[c])<=2,
        "partial sibling redraw overwrote clean foreground source pixels");
    free_framebuffer(&w.pane_animation.framebuffer_id); free_texture(&w.pane_animation.texture_id);
}
static void check_content_refresh(GLuint vao) {
    const color_type backgrounds[] = {0x5387b3, 0xad6d39};
    ColorProfile profiles[] = {{.overridden.default_bg.rgb=0x5387b3}, {.overridden.default_bg.rgb=0xad6d39}};
    Screen screens[] = {
        {.color_profile=profiles, .glyph_offset=8, .cursor_offset=24, .cursor_visible=true, .output_rgb=0x91b75d},
        {.color_profile=profiles + 1, .glyph_offset=8, .cursor_offset=24, .cursor_visible=true, .output_rgb=0x5b79c9},
    };
    Window windows[] = {
        {.id=1, .visible=true, .render_data={.screen=screens, .geometry={18,24,63,84}}},
        {.id=2, .visible=true, .render_data={.screen=screens + 1, .geometry={94,28,142,98}}},
    };
    Tab tab = {.border_rects.vao_idx=vao, .num_windows=2, .windows=windows};
    PaneAnimationFrame frames[] = {
        {.id=1, .from={8,16,58,80}, .target={18,24,45,60}},
        {.id=2, .from={90,20,45,60}, .target={94,28,48,70}},
    };
    for (unsigned i = 0; i < arraysz(frames); i++)
        frames[i].position_spring = frames[i].size_spring = pane_animation_spring(pane_animation_damping(80, 6.8, 0));
    OSWindow w = {.viewport_width=width, .viewport_height=height, .tabs=&tab, .num_tabs=1,
        .tab_bar_render_data.screen=screens,
        .pane_animation={.active=true, .frames=frames, .count=2, .live_count=2, .duration=.35}};
    central = (Region){6, 12, width - 7, height - 9};
    Region left = windows[0].render_data.geometry, right = windows[1].render_data.geometry;
    for (unsigned tick = 0; tick < 5; tick++) {
        w.pane_animation.partial_content = tick > 0 && tick < 4;
        windows[0].animation_content_dirty = tick == 1 || tick == 2;
        windows[1].animation_content_dirty = tick == 3;
        if (tick == 1) {
            screens[0].glyph_offset = 16; screens[0].output_rgb = 0x42bd78;
            // Pending sibling changes must not replace its cached pixels yet.
            screens[1].glyph_offset = 24; screens[1].output_rgb = 0xc8549d; screens[1].cursor_offset = 32;
        } else if (tick == 2) screens[0].cursor_visible = false;
        else if (tick == 3) tab.active_window = 1;
        else if (tick == 4) {
            screens[0].glyph_offset = 24; screens[0].output_rgb = 0xc87964;
            screens[0].cursor_offset = 16; screens[0].cursor_visible = true;
            screens[1].glyph_offset = 8; screens[1].output_rgb = 0x786ac8; screens[1].cursor_visible = false;
        }
        // Changed global decorations are retained during a local refresh, then
        // updated on a full refresh even though neither pane is marked dirty.
        outside_revision = tick != 0;
        double t = .025 * tick;
        pane_draws = decoration_draws = 0;
        render_prepared_os_window_content(&w, backgrounds[tab.active_window], 2, false, t);
        if (!global_state.supports_framebuffer_srgb && opacity == 1.f)
            printf("Renderer workload tick %u (%s): %u pane cell draws, %u decoration draws\n", tick,
                   w.pane_animation.partial_content ? "partial" : "full", pane_draws, decoration_draws);
        if (tick == 0 || tick == 4) {
            expect_rect(0, 0, width, height, 0xff0000, 1);
            expect_rect(0, 0, width, central.top, outside_colors[outside_revision][0], opacity);
            expect_rect(0, central.bottom, width, height - central.bottom, outside_colors[outside_revision][1], opacity);
            expect_rect(0, central.top, central.left, central.bottom - central.top, outside_colors[outside_revision][2], opacity);
            expect_rect(central.right, central.top, width - central.right, central.bottom - central.top,
                        outside_colors[outside_revision][3], opacity);
        }
        if (tick == 0) {
            expect_pane(left, backgrounds[0], 8, 0x91b75d, 24, true);
            expect_pane(right, backgrounds[1], 8, 0x5b79c9, 24, true);
        } else if (tick == 1) expect_pane(left, backgrounds[0], 16, 0x42bd78, 24, true);
        else if (tick == 2) expect_pane(left, backgrounds[0], 16, 0x42bd78, 24, false);
        else if (tick == 3) expect_pane(right, backgrounds[1], 24, 0xc8549d, 32, true);
        else {
            expect_pane(left, backgrounds[0], 24, 0xc87964, 16, true);
            expect_pane(right, backgrounds[1], 8, 0x786ac8, 32, false);
        }
        poison_output();
        draw_pane_animation(&w, &tab, t);
        check_pixels(&w, backgrounds, t);
    }
    free_framebuffer(&w.pane_animation.framebuffer_id); free_texture(&w.pane_animation.texture_id);
}
static void check_layered_styles(GLuint vao) {
    const color_type backgrounds[] = {0x5387b3, 0xad6d39, 0x6c9d56, 0x8d64a7};
    ColorProfile profiles[4]; Screen screens[4]; Window windows[4];
    memset(profiles, 0, sizeof(profiles)); memset(screens, 0, sizeof(screens)); memset(windows, 0, sizeof(windows));
    for (unsigned i = 0; i < 4; i++) {
        profiles[i].overridden.default_bg.rgb = backgrounds[i];
        screens[i].color_profile = profiles + i;
        windows[i].id = i + 1; windows[i].render_data.screen = screens + i;
    }
    Tab tab = {.border_rects.vao_idx=vao, .num_windows=4, .windows=windows};
    const double times[] = {0, .015, .04, .085, .16, .28, .35};
    for (unsigned style = PANE_ANIMATION_SLIDE; style <= PANE_ANIMATION_ELASTIC; style++)
    for (unsigned foreground = 0; foreground < 4; foreground++)
    for (unsigned entering = 0; entering < 2; entering++)
    for (unsigned content_snapshot = 0; content_snapshot < (entering && style != PANE_ANIMATION_ELASTIC ? 2 : 1); content_snapshot++) {
        PaneAnimationFrame frames[4]; memset(frames, 0, sizeof(frames));
        unsigned live = entering && style != PANE_ANIMATION_ELASTIC ? 1 : 4;
        // Live foreground first on entry, but any array position on exit.
        for (unsigned i = 0; i < 4; i++) {
            unsigned pane = live == 1 ? (i ? (i <= foreground ? i - 1 : i) : foreground) : i;
            PaneAnimationRect split = {8. + 36 * pane,20,32,80};
            PaneAnimationRect full = {8,16,136,90};
            PaneAnimationFrame *f = frames + i;
            f->id = pane + 1; f->style = style;
            bool owner = pane == foreground;
            f->from = entering ? split : full;
            f->target = entering ? full : split;
            if (!owner && style != PANE_ANIMATION_ELASTIC) {
                // Different snapshot/live locations catch wrong texture and
                // source-rectangle selection, even with matching pane sizes.
                f->source = (PaneAnimationRect){10. + 14 * pane,content_snapshot ? 24 : 10,32,65};
                PaneAnimationRect offscreen = {pane < foreground ? -40 : width + 8,20,32,80};
                if (entering) {
                    f->retiring = true;
                    f->from = (PaneAnimationRect){8. + 36 * pane,20,32,65};
                    f->target = offscreen; f->target.height = 65;
                } else {f->from = offscreen; f->target = split;}
                if (style == PANE_ANIMATION_CASCADE) {
                    f->fade = true; f->delay = .06 * abs((int)pane - (int)foreground);
                    f->alpha_from = entering ? .83 : .17;
                    f->alpha_to = entering ? 0 : 1;
                }
            }
        }
        color_type ordered_backgrounds[4];
        for (unsigned i = 0; i < 4; i++) ordered_backgrounds[i] = backgrounds[frames[i].id - 1];
        OSWindow w = {.viewport_width=width, .viewport_height=height,
            .pane_animation={.active=true, .frames=frames, .count=4, .live_count=live, .duration=.35,
                             .style=style, .foreground_id=foreground + 1}};
        central = (Region){6,12,width - 7,height - 9};
        prepare_pane_animation_target(&w);
        if (live == 1) {
            if (content_snapshot) {
                paint_source(&w, ordered_backgrounds, 8);
                capture_content(&w);
            } else capture_previous(&w);
        }
        paint_source(&w, ordered_backgrounds, content_snapshot ? 16 : 8);
        for (unsigned tick = 0; tick < arraysz(times); tick++) {
            poison_output(); draw_pane_animation(&w, &tab, times[tick]);
            check_pixels(&w, ordered_backgrounds, times[tick]);
        }
        w.pane_animation.active = false; draw_pane_animation(&w, &tab, .35);
        require(!w.pane_animation.previous_texture_id, "completed ghost retained snapshot");
        free_framebuffer(&w.pane_animation.framebuffer_id); free_texture(&w.pane_animation.texture_id);
    }
}
int main(void) {
    CGLPixelFormatAttribute attrs[] = {kCGLPFAOpenGLProfile, (CGLPixelFormatAttribute)kCGLOGLPVersion_3_2_Core,
        kCGLPFAColorSize, (CGLPixelFormatAttribute)24, kCGLPFAAlphaSize, (CGLPixelFormatAttribute)8, 0};
    CGLPixelFormatObj format; GLint count; CGLContextObj context;
    require(CGLChoosePixelFormat(attrs, &format, &count) == kCGLNoError, "no offscreen pixel format");
    require(CGLCreateContext(format, NULL, &context) == kCGLNoError, "no offscreen context");
    CGLDestroyPixelFormat(format); CGLSetCurrentContext(context);
    GLuint shader_ids[2][2];
    for (int p = 0; p < 2; p++) {
        programs[p] = glCreateProgram();
        shader_ids[p][0] = shader(GL_VERTEX_SHADER, shader_sources[p][0]);
        shader_ids[p][1] = shader(GL_FRAGMENT_SHADER, shader_sources[p][1]);
        glAttachShader(programs[p], shader_ids[p][0]); glAttachShader(programs[p], shader_ids[p][1]);
        glLinkProgram(programs[p]);
        GLint linked; glGetProgramiv(programs[p], GL_LINK_STATUS, &linked); require(linked, "shader link failed");
    }
    GLuint output, vao; glGenVertexArrays(1, &vao);
    glGenTextures(1, &output); glBindTexture(GL_TEXTURE_2D, output);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &framebuffer); glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, output, 0);
    require(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE, "incomplete offscreen framebuffer");
    glViewport(0, 0, width, height);
    const color_type backgrounds[] = {0x5387b3, 0xad6d39};
    ColorProfile profiles[] = {{.overridden.default_bg.rgb=0x5387b3}, {.overridden.default_bg.rgb=0xad6d39}};
    Screen screens[] = {{profiles}, {profiles + 1}};
    Window windows[] = {{.id=1, .render_data.screen=screens}, {.id=2, .render_data.screen=screens + 1}};
    Tab tab = {.border_rects.vao_idx=vao, .num_windows=2, .windows=windows};
    const PaneAnimationRect pairs[][2] = {
        {{10,10,120,90}, {20,20,60,45}}, // Exit Zoom.
        {{20,20,60,45}, {10,10,120,90}}, // Enter Zoom.
        {{-8,-4,120,90}, {20,20,60,45}}, // Destination clipping.
        {{20,20,100,80}, {-8,-4,60,45}}, // Source clipping.
        {{15,10,20,15}, {20,20,60,45}}, // Clip part of the glyph.
    };
    const double times[] = {0, .025, .08, .16, .35};
    for (unsigned style = PANE_ANIMATION_SPRING; style <= PANE_ANIMATION_ELASTIC; style++)
    for (unsigned srgb = 0; srgb < 2; srgb++) for (unsigned translucent = 0; translucent < 2; translucent++)
    for (unsigned c = 0; c <= arraysz(pairs) + 2; c++) {
        global_state.supports_framebuffer_srgb = srgb;
        opacity = translucent ? .5f : 1.f;
        bool two_panes = c >= arraysz(pairs);
        bool zoom_overlap = c > arraysz(pairs);
        central = two_panes ? (Region){6, 12, width - 7, height - 9} : (Region){0, 0, width, height};
        PaneAnimationFrame frames[2] = {
            {.id=1, .from=two_panes ? (PaneAnimationRect){8,16,58,80} : pairs[c][0],
             .target=two_panes ? (PaneAnimationRect){18,24,45,60} : pairs[c][1]},
            {.id=2, .from={90,20,45,60}, .target={94,28,48,70}},
        };
        if (zoom_overlap) {
            // Both presentations overlap at animation start, then separate.
            // Exercise a zoom pane both before and after its sibling in order.
            frames[0].from = frames[1].from = (PaneAnimationRect){8,16,130,90};
        }
        for (unsigned i = 0; i < arraysz(frames); i++) {
            frames[i].style = style;
            frames[i].position_spring = frames[i].size_spring = pane_animation_spring(pane_animation_damping(80, 6.8, 0));
            if (style != PANE_ANIMATION_SPRING) {
                double previous = 0;
                for (unsigned step = 0; step <= 100; step++) {
                    double p = pane_animation_ease(.35 * step / 100, .35);
                    require(p >= previous && p <= 1, "non-spring motion bounced or overshot");
                    previous = p;
                }
                require(previous == 1, "non-spring motion did not reach its target");
            }
        }
        OSWindow w = {.viewport_width=width - 1, .viewport_height=height - 1,
            .pane_animation={.active=true, .frames=frames, .count=two_panes ? 2 : 1, .live_count=two_panes ? 2 : 1,
                             .duration=.35, .style=style,
                             .foreground_id=zoom_overlap ? (c == arraysz(pairs) + 1 ? 1 : 2) : 1}};
        // Exercise size-mismatch recreation using only small attachments.
        prepare_pane_animation_target(&w); w.pane_animation.content_valid = true;
        w.viewport_width = width; w.viewport_height = height;
        prepare_pane_animation_target(&w);
        require(!w.pane_animation.content_valid, "resizing retained stale cached content");
        if (style == PANE_ANIMATION_FOCUS) capture_previous(&w);
        GLuint texture = w.pane_animation.texture_id, target = w.pane_animation.framebuffer_id;
        glBindTexture(GL_TEXTURE_2D, texture);
        GLint format, tw, th;
        glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_INTERNAL_FORMAT, &format);
        glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &tw);
        glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_HEIGHT, &th);
        require(format == (srgb ? GL_SRGB8_ALPHA8 : GL_RGBA8) && tw == width && th == height,
                "incorrect cache texture format or dimensions");
        for (unsigned tick = 0; tick < arraysz(times) + 2; tick++) {
            bool refresh = tick == arraysz(times);
            double t = tick < arraysz(times) ? times[tick] : (refresh ? .04 : .07);
            w.pane_animation.reuse_content = tick != 0 && !refresh;
            prepare_pane_animation_target(&w);
            require(w.pane_animation.texture_id == texture && w.pane_animation.framebuffer_id == target,
                    "size-matched cache attachment was reallocated");
            if (!w.pane_animation.reuse_content) paint_source(&w, backgrounds, refresh ? 16 : 8);
            // Swapped output is undefined even on a live refresh. Route output
            // to the cache first, so the compositor must explicitly reset it.
            poison_output(); set_framebuffer_to_use_for_output(target);
            if (tick & 1) bind_framebuffer_for_output(0);
            bool enabled_srgb = (tick & 1) != 0;
            if (enabled_srgb) glEnable(GL_FRAMEBUFFER_SRGB);
            draw_pane_animation(&w, &tab, t);
            require((glIsEnabled(GL_FRAMEBUFFER_SRGB) != 0) == enabled_srgb, "sRGB state was not restored");
            require(w.pane_animation.content_valid, "fresh cache content was not marked valid");
            check_pixels(&w, backgrounds, t);
        }
        w.pane_animation.active = false;
        draw_pane_animation(&w, &tab, .35);
        require(!w.pane_animation.content_valid, "inactive animation retained valid cached content");
        require(!w.pane_animation.previous_texture_id, "finished focus transition retained its snapshot");
        free_framebuffer(&w.pane_animation.framebuffer_id); free_texture(&w.pane_animation.texture_id);
    }
    for (unsigned srgb = 0; srgb < 2; srgb++) for (unsigned translucent = 0; translucent < 2; translucent++) {
        global_state.supports_framebuffer_srgb = srgb;
        opacity = translucent ? .5f : 1.f;
        check_content_refresh(vao);
        check_layered_styles(vao);
        check_source_foreground(vao);
    }
    puts("Spring/Smooth/Reveal/Focus/Slide/Cascade/Elastic: unscaled glyphs/images, clipping, four-pane stacking, RGB, sRGB, alpha, delayed fades, ghosts, cache reuse and live refresh passed");
    glDeleteFramebuffers(1, &framebuffer); glDeleteTextures(1, &output); glDeleteVertexArrays(1, &vao);
    for (int p = 0; p < 2; p++) {
        glDeleteShader(shader_ids[p][0]); glDeleteShader(shader_ids[p][1]); glDeleteProgram(programs[p]);
    }
    CGLSetCurrentContext(NULL); CGLDestroyContext(context);
    return 0;
}
'''
        build_dir = root / 'build'
        build_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='pane-pixels-', dir=build_dir) as directory:
            probe, executable = Path(directory) / 'probe.c', Path(directory) / 'probe'
            probe.write_text(prelude + source[helper_start:helper_end] + source[start:end]
                             + monitor[content_start:content_end] + scenario)
            result = subprocess.run(['clang', '-O2', '-I', str(root), str(probe), '-framework', 'OpenGL', '-o', str(executable)],
                                    capture_output=True, text=True)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=20)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            print(result.stdout, end='')
