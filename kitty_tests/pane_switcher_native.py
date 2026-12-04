#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kitty.constants import is_macos, kitty_base_dir

from .base import BaseTest


def native_probe_source(root: Path) -> str:
    source = (root / 'kitty/cocoa_window.m').read_text()
    start = source.index('static const void *kitty_pane_switcher_key =')
    end = source.index('\nbool\ncocoa_show_pane_switcher(', start)
    previews = source.index('\nid_type\ncocoa_pane_switcher_next_preview(', end)
    preview_end = source.index('\nstatic void\ndraw_agents_sidebar_icon(', previews)
    # Only the hosting/scrolling boundaries are fake. The real view, model,
    # layout, keyboard, hit testing, lifetime and preview implementations run.
    implementation = (source[start:end] + source[previews:preview_end]).replace('NSScrollView *', 'ProbeScrollView *')
    return PRELUDE + implementation + SCENARIO


PRELUDE = r'''
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef uint64_t id_type;
typedef struct { int unused; } GLFWkeyevent;
typedef struct { int left, top, right, bottom; } WindowGeometry;
typedef struct { id_type id; struct { WindowGeometry geometry; } render_data; } Window;
typedef struct { id_type id; unsigned num_windows; Window *windows; char layout_name[32]; } Tab;
typedef struct { id_type id; void *handle; unsigned active_tab, num_tabs; Tab *tabs; } OSWindow;
static OSWindow state;
static id_type completed_tab, completed_pane;
static unsigned completions;
static OSWindow *os_window_for_id(id_type value) { return value == state.id ? &state : NULL; }
static void *glfwGetCocoaWindow(void *handle) { return handle; }
typedef int PyGILState_STATE;
static int PyGILState_Ensure(void) { return 0; }
static void PyGILState_Release(int gil) { (void)gil; }
static void record_done(id_type tab, id_type pane) { completed_tab = tab; completed_pane = pane; completions++; }
#define call_boss(name, format, tab, pane) record_done(tab, pane)
static void require(bool condition, const char *message) {
    if (!condition) { fprintf(stderr, "%s\n", message); exit(1); }
}
static bool near(CGFloat a, CGFloat b) { return fabs(a - b) < 0.001; }
static void require_rect(NSRect a, NSRect b, const char *message) {
    require(near(a.origin.x, b.origin.x) && near(a.origin.y, b.origin.y) &&
        near(a.size.width, b.size.width) && near(a.size.height, b.size.height), message);
}
// No AppKit application/window may be created, even as an indirect side effect.
static id forbidden_application(id self, SEL cmd) { (void)self; (void)cmd; abort(); }
static id forbidden_window(id self, SEL cmd, NSZone *zone) { (void)self; (void)cmd; (void)zone; abort(); }
@interface ProbeHost : NSObject
@property BOOL key;
@property(retain) NSView *contentView;
@end
@implementation ProbeHost
- (BOOL)isKeyWindow { return self.key; }
- (void)dealloc { [_contentView release]; [super dealloc]; }
@end
// NSScrollView can consult scroller preferences. A plain in-memory NSView
// provides the small hosting boundary used by layout, without those reads.
@interface ProbeScrollView : NSView
@property BOOL hasVerticalScroller;
@property(readonly) NSView *contentView;
@end
@implementation ProbeScrollView
- (NSView *)contentView { return self; }
@end
@interface ProbeImage : NSImage
@property NSRect target;
@end
@implementation ProbeImage
- (void)drawInRect:(NSRect)rect fromRect:(NSRect)source operation:(NSCompositingOperation)operation
    fraction:(CGFloat)fraction respectFlipped:(BOOL)flipped hints:(NSDictionary *)hints {
    self.target = rect;
    [super drawInRect:rect fromRect:source operation:operation fraction:fraction respectFlipped:flipped hints:hints];
}
@end
'''

SCENARIO = r'''
static KittyPaneSwitcherEntry *row(id_type value, NSRect bounds, id_type left, id_type top, id_type right, id_type bottom) {
    KittyPaneSwitcherEntry *entry = [[[KittyPaneSwitcherEntry alloc] init] autorelease];
    entry->pane_id = value;
    entry->title = [[NSString stringWithFormat:@"Pane %llu with a long title for narrow tiles", (unsigned long long)value] copy];
    entry->bounds = bounds;
    entry->neighbors[0] = left; entry->neighbors[1] = top; entry->neighbors[2] = right; entry->neighbors[3] = bottom;
    entry->pending = YES;
    return entry;
}
static KittyPaneSwitcher *make_switcher(ProbeHost *host, NSArray *rows, id_type active) {
    KittyPaneSwitcher *s = [[[KittyPaneSwitcher alloc] initWithFrame:NSMakeRect(0, 0, 1000, 700)] autorelease];
    s->os_window_id = state.id; s->tab_id = state.tabs[0].id; s->hosting_window = (NSWindow *)host;
    s->scroll_view = [[ProbeScrollView alloc] initWithFrame:NSZeroRect];
    s->grid = [[KittyPaneSwitcherGrid alloc] initWithFrame:NSZeroRect]; s->grid->owner = s;
    [s addSubview:s->scroll_view]; [s->scroll_view addSubview:s->grid];
    [s updateEntries:rows activeID:active]; [s layout];
    return s;
}
static void key(KittyPaneSwitcher *s, unsigned short code, NSEventModifierFlags flags) {
    NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags
        timestamp:0 windowNumber:0 context:nil characters:@"" charactersIgnoringModifiers:@"" isARepeat:NO keyCode:code];
    require([s handleEvent:event] == nil, "key leaked to terminal");
}
static NSBitmapImageRep *draw_grid(KittyPaneSwitcher *s) {
    NSInteger width = (NSInteger)ceil(NSWidth(s->grid.bounds)), height = (NSInteger)ceil(NSHeight(s->grid.bounds));
    NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:height
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
        bytesPerRow:width * 4 bitsPerPixel:32] autorelease];
    memset(bitmap.bitmapData, 0, (size_t)bitmap.bytesPerRow * height);
    [NSGraphicsContext saveGraphicsState];
    [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap]];
    [s->grid drawRect:s->grid.bounds];
    [NSGraphicsContext restoreGraphicsState];
    return bitmap;
}
int main(void) { @autoreleasepool {
    class_addMethod(object_getClass(NSApplication.class), @selector(sharedApplication), (IMP)forbidden_application, "@@:");
    class_replaceMethod(object_getClass(NSApplication.class), @selector(sharedApplication), (IMP)forbidden_application, "@@:");
    class_addMethod(object_getClass(NSWindow.class), @selector(allocWithZone:), (IMP)forbidden_window, "@@:^v");
    class_replaceMethod(object_getClass(NSWindow.class), @selector(allocWithZone:), (IMP)forbidden_window, "@@:^v");
    ProbeHost *host = [[[ProbeHost alloc] init] autorelease]; host.key = YES;
    host.contentView = [[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 1000, 700)] autorelease];
    Window panes[] = {{.id=11}, {.id=22}, {.id=33}, {.id=44}};
    Tab tab = {.id=9, .num_windows=3, .windows=panes, .layout_name="stack"};
    state = (OSWindow){.id=7, .handle=host, .num_tabs=1, .tabs=&tab};
    // Logical order deliberately differs from the geometric reading order.
    NSArray *rows = @[row(33, NSMakeRect(.7, .35, .3, .25), 11, 22, 0, 0),
        row(11, NSMakeRect(0, 0, .65, .6), 0, 0, 22, 0),
        row(22, NSMakeRect(.7, 0, .3, .3), 11, 0, 0, 33)];
    KittyPaneSwitcher *s = make_switcher(host, rows, 11);
    require(s->spatial && [s isValid], "spatial stack not valid");
    NSRect a = [s tileRect:1], b = [s tileRect:2], c = [s tileRect:0];
    require(near(NSWidth(a) / .65, NSHeight(a) / .6), "original aspect distorted");
    require(near(NSWidth(b) / .3, NSWidth(a) / .65), "tiles not uniformly scaled");
    require(near(NSMinX(b) - NSMaxX(a), NSWidth(a) / .65 * .05), "original gap lost");
    require(NSMaxY(c) <= NSHeight(s->grid.bounds) + .001, "spatial canvas overflows panel");
    s.frame = NSMakeRect(0, 0, 120, 90); [s layout];
    require(NSWidth([s tileRect:1]) >= 0 && NSHeight([s tileRect:1]) >= 0, "tiny panel has negative tiles");
    require(NSMaxX([s tileRect:0]) <= NSWidth(s->grid.bounds) + .001 &&
        NSMaxY([s tileRect:0]) <= NSHeight(s->grid.bounds) + .001, "tiny panel tiles overflow canvas");
    s.frame = NSMakeRect(0, 0, 1000, 700); [s layout];
    for (NSUInteger i = 0; i < 3; i++) {
        NSRect tile = [s tileRect:i];
        require([s indexAtPoint:NSMakePoint(NSMidX(tile), NSMidY(tile))] == i, "mouse hit differs from drawn tile");
    }
    require([s indexAtPoint:NSMakePoint((NSMaxX(a) + NSMinX(b)) / 2, NSMidY(b))] == NSNotFound, "gap hits pane");
    s->initiating_key = 124; s->initiating_delta = 1;
    key(s, 124, 0); require(s->entries[s->selected]->pane_id == 22, "raw initiating arrow cycled logical order");
    key(s, 125, 0); require(s->entries[s->selected]->pane_id == 33, "down arrow ignored neighbor");
    key(s, 124, 0); require(s->entries[s->selected]->pane_id == 33, "raw initiating arrow wrapped at edge");
    [s move:1 delta:1]; require(s->entries[s->selected]->pane_id == 11, "configured direction ignored highlighted pane");
    [s move:2 delta:1]; require(s->entries[s->selected]->pane_id == 11, "missing neighbor wrapped");
    key(s, 48, 0); require(s->entries[s->selected]->pane_id == 22, "Tab no longer follows logical rows");
    key(s, 48, NSEventModifierFlagShift); require(s->entries[s->selected]->pane_id == 11, "reverse Tab no longer follows rows");
    [s cycle:-1]; require(s->entries[s->selected]->pane_id == 33, "previous cycle incorrect");
    [s cycle:4]; require(s->entries[s->selected]->pane_id == 11, "cycle wrapping incorrect");

    objc_setAssociatedObject(host, kitty_pane_switcher_key, s, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    unsigned char pixels[16] = {255,0,0,255, 0,255,0,255, 0,0,255,255, 255,255,255,255};
    require(cocoa_pane_switcher_next_preview(&state) == 33, "preview order changed");
    cocoa_pane_switcher_set_preview(&state, 11, pixels, 2, 2);
    NSImage *saved_image = s->entries[1]->image;
    require(saved_image != nil, "terminal image not stored");
    require_rect([s tileRect:1], a, "image arrival changed spatial bounds");
    NSString *artifact = NSProcessInfo.processInfo.environment[@"KITTY_PANE_SWITCHER_RENDER"];
    if (artifact.length) require([[draw_grid(s) representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
        writeToFile:[artifact stringByAppendingString:@".spatial.png"] atomically:YES], "could not write spatial artifact");
    // Reorder, add, remove, and change titles/bounds while preserving highlight/image.
    tab.num_windows = 4;
    [s updateEntries:@[row(22, NSMakeRect(.7, 0, .3, .3), 11, 0, 0, 44),
        row(11, NSMakeRect(0, 0, .65, .6), 0, 0, 22, 0),
        row(44, NSMakeRect(.7, .35, .3, .25), 11, 22, 0, 0)] activeID:22];
    [s layout];
    require(s->entries[s->selected]->pane_id == 11, "refresh lost highlight");
    require(s->entries[1]->image == saved_image && !s->entries[1]->pending, "refresh lost cached image object");
    require(s->entries[2]->pending && !s->entries[2]->image, "new pane lacks preview request");
    [s move:3 delta:0]; [s move:4 delta:0];
    require(s->entries[s->selected]->pane_id == 44, "refresh retained stale neighbors");
    [s updateEntries:@[row(22, NSMakeRect(0, 0, 1, .6), 0, 0, 0, 0)] activeID:22];
    require(s->entries[s->selected]->pane_id == 22, "removed highlight did not fall back to active pane");

    KittyPaneSwitcher *fallback = make_switcher(host, @[row(11, NSZeroRect, 0, 0, 0, 0),
        row(22, NSZeroRect, 0, 0, 0, 0), row(33, NSZeroRect, 0, 0, 0, 0)], 11);
    require(!fallback->spatial, "pure stack lost grid fallback");
    [fallback move:3 delta:0]; require(fallback->selected == 1, "fallback right no longer cycles");
    [fallback move:1 delta:0]; require(fallback->selected == 0, "fallback left no longer cycles");
    // Draw a real bitmap without windows. ProbeImage records the actual drawing
    // rectangle while delegating to NSImage, so aspect-fit cannot regress to crop.
    KittyPaneSwitcher *render = make_switcher(host, @[row(11, NSMakeRect(0, 0, 1, .6), 0, 0, 0, 0)], 11);
    ProbeImage *image = [[[ProbeImage alloc] initWithSize:NSMakeSize(400, 40)] autorelease];
    NSBitmapImageRep *rep = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:400 pixelsHigh:40
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
        bytesPerRow:1600 bitsPerPixel:32] autorelease];
    for (NSUInteger y = 0; y < 40; y++) for (NSUInteger x = 0; x < 400; x++) {
        unsigned char *p = rep.bitmapData + y * rep.bytesPerRow + x * 4;
        p[0] = x < 200 ? 255 : 0; p[1] = x < 200 ? 0 : 255; p[2] = 64; p[3] = 255;
    }
    [image addRepresentation:rep]; render->entries[0]->image = [image retain]; render->entries[0]->pending = NO;
    NSBitmapImageRep *bitmap = draw_grid(render);
    NSRect tile = [render tileRect:0];
    require(near(NSWidth(image.target) / NSHeight(image.target), 10), "image aspect distorted");
    require(NSWidth(image.target) <= NSWidth(tile) - 20 + .001 &&
        NSHeight(image.target) <= NSHeight(tile) - 44 + .001, "spatial preview cropped image");
    BOOL red = NO, green = NO;
    for (NSInteger y = 0; y < bitmap.pixelsHigh; y++) for (NSInteger x = 0; x < bitmap.pixelsWide; x++) {
        unsigned char *p = bitmap.bitmapData + y * bitmap.bytesPerRow + x * 4;
        if (p[0] > 220 && p[1] < 30 && p[2] > 40 && p[2] < 90) red = YES;
        if (p[1] > 220 && p[0] < 30 && p[2] > 40 && p[2] < 90) green = YES;
    }
    require(red && green, "offscreen preview did not paint both ends of image");
    // The requested path shows the wide image fitting its tile; the companion
    // .spatial.png shows the unequal original layout with its gap intact.
    if (artifact.length) require([[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
        writeToFile:artifact atomically:YES], "could not write offscreen artifact");
    // A very small tile may omit text, but may never paint outside its bounds.
    render->grid.frame = NSMakeRect(0, 0, 64, 64);
    render->entries[0]->bounds = NSMakeRect(0, 0, .02, .6);
    render->canvas_bounds = NSMakeRect(0, 0, 1, .6);
    bitmap = draw_grid(render);
    tile = [render tileRect:0];
    for (NSInteger y = 0; y < bitmap.pixelsHigh; y++) for (NSInteger x = (NSInteger)ceil(NSMaxX(tile)) + 1; x < bitmap.pixelsWide; x++)
        require(bitmap.bitmapData[y * bitmap.bytesPerRow + x * 4 + 3] == 0, "tiny tile paint overflowed");

    // Growing pane counts get more space, with absolute and host-size caps.
    for (NSUInteger mode = 0; mode < 2; mode++) {
        CGFloat previous_width = 0, previous_height = 0;
        for (NSUInteger count = 4; count <= 36; count += 2) {
            NSMutableArray *many = [NSMutableArray array];
            NSUInteger cols = (NSUInteger)ceil(sqrt((double)count));
            NSUInteger row_count = (count + cols - 1) / cols;
            for (NSUInteger i = 0; i < count; i++) {
                NSRect bounds = mode ? NSMakeRect((CGFloat)(i % cols) / cols, (CGFloat)(i / cols) / row_count,
                    1. / cols, 1. / row_count) : NSZeroRect;
                [many addObject:row(i + 1, bounds, 0, 0, 0, 0)];
            }
            KittyPaneSwitcher *sized = make_switcher(host, many, 1);
            sized.frame = NSMakeRect(0, 0, 2200, 1600); [sized layout];
            require(NSWidth(sized->panel_rect) <= 1440 && NSHeight(sized->panel_rect) <= 960, "panel exceeded absolute cap");
            require(NSWidth(sized->panel_rect) >= previous_width, "more panes shrank panel width");
            if (count == 6) require(NSWidth(sized->panel_rect) > previous_width, "panel did not grow with pane count");
            if (mode && count == 6) require(NSHeight(sized->panel_rect) > previous_height, "spatial panel height did not grow");
            previous_width = NSWidth(sized->panel_rect); previous_height = NSHeight(sized->panel_rect);
            require([sized indexAtPoint:NSMakePoint(NSMidX([sized tileRect:count - 1]), NSMidY([sized tileRect:count - 1]))] == count - 1,
                "large panel lost last pane hit target");
            if (count == 36) {
                require(near(NSWidth(sized->panel_rect), 1440), "large overview did not reach width cap");
                if (mode) require(near(NSHeight(sized->panel_rect), 960), "large overview did not reach height cap");
                else require(NSHeight(sized->grid.frame) > NSHeight(sized->scroll_view.frame) && sized->scroll_view.hasVerticalScroller,
                    "overflow grid lost scrolling");
            }
            if (artifact.length && mode && count == 12) require([[draw_grid(sized) representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
                writeToFile:[artifact stringByAppendingString:@".many.png"] atomically:YES], "could not write many-pane artifact");
            sized.frame = NSMakeRect(0, 0, 700, 420); [sized layout];
            require(NSWidth(sized->panel_rect) <= 668 && NSHeight(sized->panel_rect) <= 388 &&
                NSMinX(sized->panel_rect) >= 16 && NSMinY(sized->panel_rect) >= 16, "panel exceeded small host");
            if (mode) require(NSMaxY([sized tileRect:count - 1]) <= NSHeight(sized->grid.bounds) + .001,
                "spatial panes overflowed small host");
        }
    }

    require([s isValid], "valid pane rejected");
    strcpy(tab.layout_name, "splits"); require(![s isValid], "layout change kept overlay valid");
    strcpy(tab.layout_name, "stack"); tab.id++; require(![s isValid], "tab change kept overlay valid"); tab.id--;
    host.key = NO; require(![s isValid], "key window loss kept overlay valid"); host.key = YES;
    tab.num_windows = 1; require(![s isValid], "removed pane kept overlay valid"); tab.num_windows = 4;
    [s finish:YES]; require(completions == 1 && completed_tab == 9 && completed_pane == 22, "confirmation selected wrong pane");
    [s finish:YES]; require(completions == 1, "finish not idempotent");
    [fallback finish:NO]; require(completed_pane == 0, "cancel confirmed a pane");
    require(NSApp == nil, "probe created an application");
    puts("native spatial pane switcher passed");
} return 0; }
'''


@unittest.skipUnless(is_macos, 'Native pane switcher requires macOS')
class TestPaneSwitcherNative(BaseTest):
    def test_probe_never_uses_python_flags_with_kitty_launcher(self):
        from types import SimpleNamespace

        # This test guards command construction, not source extraction; frozen
        # builds carry no .m sources to read.
        for frozen, embedded in ((False, True), (True, True), (False, False), (True, False)):
            with self.subTest(frozen=frozen, embedded=embedded), \
                    patch.object(sys, 'frozen', frozen, create=True), \
                    patch.object(sys, 'kitty_run_data', {} if embedded else None, create=True), \
                    patch.object(sys, 'executable', '/fixture/kitty' if embedded else '/fixture/python'), \
                    patch.object(self, 'cmd_to_run_python_code', side_effect=lambda code: ['/fixture/kitty', '+runpy', code]), \
                    patch('kitty_tests.pane_switcher_native.kitty_base_dir', '/fixture/resources/kitty'), \
                    patch('kitty_tests.pane_switcher_native.native_probe_source', return_value='/* isolated launcher fixture */'), \
                    patch('kitty_tests.pane_switcher_native.shutil.which', return_value='/fixture/clang'), \
                    patch('kitty_tests.pane_switcher_native.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='', stderr='')) as run:
                self.test_spatial_model_rendering_and_lifetime()
                command = run.call_args.args[0]
                # Guard the process-launch boundary: -c on kitty starts the GUI.
                self.ae(command[:2], ['/fixture/kitty', '+runpy'] if embedded or frozen else ['/fixture/python', '-c'])

    def test_spatial_model_rendering_and_lifetime(self):
        if not shutil.which('clang'):
            self.skipTest('Native pane switcher probe requires clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            source = tmp / 'pane-switcher.m'
            source.write_text(native_probe_source(root))
            executable = tmp / 'pane-switcher.dylib'
            result = subprocess.run(
                ['clang', '-x', 'objective-c', '-fblocks', '-Werror', '-Wno-unused-function', '-dynamiclib', '-Dmain=run_probe',
                 '-framework', 'Foundation', '-framework', 'AppKit', str(source), '-o', str(executable)],
                capture_output=True, text=True, timeout=30,
            )
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            # AppKit's view/font/color internals get disposable preference roots;
            # no caller configuration or existing application is a fixture.
            home = tmp / 'home'
            home.mkdir()
            env = dict(os.environ, HOME=str(home), CFFIXED_USER_HOME=str(home), XDG_CONFIG_HOME=str(home))
            code = f'import ctypes; raise SystemExit(ctypes.CDLL({str(executable)!r}).run_probe())'
            # Source launchers are embedded Python too, but set sys.frozen=False.
            embedded = getattr(sys, 'kitty_run_data', None) is not None or getattr(sys, 'frozen', False)
            command = self.cmd_to_run_python_code(code) if embedded else [sys.executable, '-c', code]
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
