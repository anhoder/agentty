#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kitty.constants import kitty_base_dir

from .base import BaseTest


class TestPaneAnimationOverlays(BaseTest):
    def test_native_overlays_suspend_during_pane_animation(self):
        if sys.platform != 'darwin' or not shutil.which('clang'):
            self.skipTest('Foundation-only native overlay probe requires macOS and clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        commands = (root / 'kitty/command_blocks_native.h').read_text()
        cocoa = (root / 'kitty/cocoa_window.m').read_text()
        pane_start = commands.index('static Window *\ncommand_blocks_pane(')
        pane_end = commands.index('\nstatic BOOL\ncommand_blocks_available(', pane_start)
        command_start = commands.index('static void\nposition_command_blocks(')
        command_end = commands.index('\nvoid\ncocoa_update_command_blocks(', command_start)
        search_start = cocoa.index('static void\nposition_search_overlay(')
        search_end = cocoa.index('\nvoid\nset_scrollback_search(', search_start)
        # Compile the real positioning paths against Foundation-only doubles.
        # No AppKit is linked: views are plain NSObject subclasses, and the
        # extracted functions' window type is replaced with FakeWindow.
        prelude = r'''
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef uint64_t id_type;
typedef struct {BOOL available;} Screen;
typedef struct {int left, top, right, bottom;} WindowGeometry;
typedef struct {
    id_type id;
    BOOL visible;
    struct {Screen *screen; WindowGeometry geometry;} render_data;
    NSRect control_frame;
} Window;
typedef struct {unsigned num_windows; Window *windows;} Tab;
typedef struct {
    void *handle;
    id_type id;
    unsigned active_tab, num_tabs;
    Tab *tabs;
    struct {BOOL active;} pane_animation;
} OSWindow;
enum {NSWindowBelow = -1, NSWindowAbove = 1};

@interface NSResponder : NSObject
@end
@implementation NSResponder
@end

@interface NSView : NSResponder
@property BOOL hidden;
@property NSRect frame;
@property(readonly) NSRect bounds;
@property(readonly) BOOL isFlipped;
@property(assign) NSView *parent;
@property(retain) NSMutableArray *children;
- (id)initWithFrame:(NSRect)frame;
- (void)addSubview:(NSView *)view positioned:(NSInteger)position relativeTo:(NSView *)other;
- (void)removeFromSuperview;
- (BOOL)isDescendantOf:(NSView *)other;
@end
@implementation NSView
- (id)initWithFrame:(NSRect)frame {
    if ((self = [super init])) { self.frame = frame; self.children = [NSMutableArray array]; }
    return self;
}
- (NSRect)bounds {return NSMakeRect(0, 0, NSWidth(self.frame), NSHeight(self.frame));}
- (BOOL)isFlipped {return YES;}
- (void)addSubview:(NSView *)view positioned:(NSInteger)position relativeTo:(NSView *)other {
    (void)position; (void)other;
    [self.children addObject:view]; view.parent = self;
}
- (void)removeFromSuperview {
    [self.parent.children removeObjectIdenticalTo:self]; self.parent = nil;
}
- (BOOL)isDescendantOf:(NSView *)other {
    return self == other || (self.parent && [self.parent isDescendantOf:other]);
}
- (void)dealloc {[self.children release]; [super dealloc];}
@end

@interface FakeWindow : NSObject
@property CGFloat backingScaleFactor;
@property(retain) NSView *contentView;
@property(retain) NSResponder *firstResponder;
@property unsigned focus_changes;
- (BOOL)makeFirstResponder:(NSResponder *)responder;
@end
@implementation FakeWindow
- (BOOL)makeFirstResponder:(NSResponder *)responder {
    self.focus_changes++; self.firstResponder = responder; return YES;
}
- (void)dealloc {[self.contentView release]; [self.firstResponder release]; [super dealloc];}
@end

@interface FakePopover : NSObject
@property BOOL shown;
- (void)close;
@end
@implementation FakePopover
- (void)close {self.shown = NO;}
@end

@interface FakeSearchField : NSObject
@property(retain) NSResponder *currentEditor;
@end
@implementation FakeSearchField
- (void)dealloc {[self.currentEditor release]; [super dealloc];}
@end

@interface KittySearchOverlay : NSView
@property id_type paneID;
@property(retain) FakeSearchField *searchField;
@property(copy) NSString *query;
@property unsigned layouts;
- (void)layoutSubtreeIfNeeded;
@end
@implementation KittySearchOverlay
- (void)layoutSubtreeIfNeeded {self.layouts++;}
- (void)dealloc {[self.searchField release]; [self.query release]; [super dealloc];}
@end

static unsigned controls_created, geometry_calls;
@interface KittyCommandBlocks : NSView {
@public
    id_type os_window_id, pane_id;
    BOOL pending_content_click, has_selection;
    int pending_y, selected_start;
    FakePopover *info_popover;
    unsigned refreshes, selection_clears;
}
- (void)clearSelection;
- (void)refresh:(Screen *)screen scale:(CGFloat)scale;
@end
@implementation KittyCommandBlocks
- (id)initWithFrame:(NSRect)frame {
    if ((self = [super initWithFrame:frame])) {
        controls_created++; info_popover = [[FakePopover alloc] init];
    }
    return self;
}
- (void)clearSelection {
    selection_clears++; has_selection = pending_content_click = NO;
    [info_popover close];
}
- (void)refresh:(Screen *)screen scale:(CGFloat)scale {
    (void)screen; (void)scale; refreshes++;
}
- (void)dealloc {[info_popover release]; [super dealloc];}
@end

static const void *kitty_command_blocks_key = &kitty_command_blocks_key;
static const void *kitty_search_overlay_key = &kitty_search_overlay_key;
static FakeWindow *glfwGetCocoaWindow(void *handle) {return (FakeWindow *)handle;}
static NSMutableDictionary<NSNumber *, KittyCommandBlocks *> *command_blocks_for_window(FakeWindow *window) {
    return objc_getAssociatedObject(window, kitty_command_blocks_key);
}
static NSMutableDictionary<NSNumber *, KittySearchOverlay *> *search_overlays_for_window(FakeWindow *window) {
    return objc_getAssociatedObject(window, kitty_search_overlay_key);
}
static BOOL command_blocks_available(Screen *screen) {return screen && screen->available;}
static NSRect command_blocks_frame(KittyCommandBlocks *overlay, const Window *pane,
                                   NSRect bounds, BOOL flipped, CGFloat scale) {
    (void)overlay; (void)bounds; (void)flipped; (void)scale;
    geometry_calls++; return pane->control_frame;
}
static void require(BOOL condition, const char *message) {
    if (!condition) {fprintf(stderr, "%s\n", message); exit(1);}
}
'''
        scenario = r'''
static KittyCommandBlocks *selected_overlay(FakeWindow *window, NSMutableDictionary *overlays, NSNumber *key) {
    KittyCommandBlocks *overlay = [[[KittyCommandBlocks alloc] initWithFrame:NSMakeRect(1, 2, 3, 4)] autorelease];
    overlay->has_selection = YES; overlay->selected_start = -12;
    overlay->pending_content_click = YES; overlay->pending_y = 7;
    overlay->info_popover.shown = YES;
    overlays[key] = overlay;
    [window.contentView addSubview:overlay positioned:NSWindowAbove relativeTo:nil];
    return overlay;
}
static KittySearchOverlay *search_overlay(NSMutableDictionary *overlays, NSNumber *key) {
    KittySearchOverlay *overlay = [[[KittySearchOverlay alloc] initWithFrame:NSMakeRect(1, 2, 3, 4)] autorelease];
    overlay.paneID = key.unsignedLongLongValue;
    overlay.query = @"keep this query";
    overlay.searchField = [[[FakeSearchField alloc] init] autorelease];
    overlay.searchField.currentEditor = [[[NSResponder alloc] init] autorelease];
    overlays[key] = overlay;
    return overlay;
}
int main(void) {
    @autoreleasepool {
        FakeWindow *window = [[[FakeWindow alloc] init] autorelease];
        window.backingScaleFactor = 2;
        window.contentView = [[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 800, 600)] autorelease];
        Screen screen = {.available=YES};
        Window panes[] = {
            {.id=1, .visible=YES, .render_data={&screen, {100,80,900,600}}, .control_frame={.origin={10,20}, .size={400,300}}},
            {.id=2, .visible=YES, .render_data={&screen, {900,80,1500,600}}, .control_frame={.origin={410,20}, .size={300,300}}},
            {.id=3, .visible=NO, .render_data={&screen, {100,80,900,600}}},
        };
        Tab tab = {.num_windows=3, .windows=panes};
        OSWindow osw = {.handle=window, .id=1, .num_tabs=1, .tabs=&tab, .pane_animation={YES}};
        // A transition must not instantiate controls, even for eligible panes.
        position_command_blocks(&osw);
        require(!command_blocks_for_window(window) && !controls_created,
                "animation created command controls without existing overlays");
        NSMutableDictionary *commands = [NSMutableDictionary dictionary];
        objc_setAssociatedObject(window, kitty_command_blocks_key, commands, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        KittyCommandBlocks *selected = selected_overlay(window, commands, @1);
        KittyCommandBlocks *invisible = selected_overlay(window, commands, @3);
        KittyCommandBlocks *removed = selected_overlay(window, commands, @99);
        NSMutableDictionary *searches = [NSMutableDictionary dictionary];
        objc_setAssociatedObject(window, kitty_search_overlay_key, searches, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        KittySearchOverlay *search = search_overlay(searches, @1);
        search_overlay(searches, @3); search_overlay(searches, @99);
        window.firstResponder = search.searchField.currentEditor;
        NSRect original = selected.frame, original_search = search.frame;
        for (unsigned tick = 0; tick < 3; tick++) {
            position_command_blocks(&osw); position_search_overlay(&osw);
            for (KittyCommandBlocks *overlay in commands.objectEnumerator) {
                require(overlay.hidden, "command overlay still covers an animating pane");
                require(!overlay->info_popover.shown, "command popover floats above animation");
                require(!overlay->pending_content_click && overlay->pending_y == INT_MIN,
                        "pre-animation click can select a block after animation");
                require(overlay->has_selection && overlay->selected_start == -12 && !overlay->selection_clears,
                        "temporary animation hiding discarded command selection");
                require(!overlay->refreshes, "animation refreshed controls at final geometry");
            }
            for (KittySearchOverlay *overlay in searches.objectEnumerator) {
                require(overlay.hidden && !overlay.layouts, "search overlay covers animation or lays out at final geometry");
                require([overlay.query isEqualToString:@"keep this query"], "temporary hiding discarded search query");
            }
            require(!geometry_calls && controls_created == 3 && !commands[@2],
                    "animation created or positioned command controls");
            require(NSEqualRects(selected.frame, original) && NSEqualRects(search.frame, original_search),
                    "hidden overlays moved before animation completed");
            require(window.firstResponder == search.searchField.currentEditor && !window.focus_changes,
                    "temporary search hiding explicitly stole keyboard focus");
        }
        panes[0].control_frame = NSMakeRect(20, 30, 380, 280);
        osw.pane_animation.active = NO;
        position_command_blocks(&osw); position_search_overlay(&osw);
        require(!selected.hidden && selected->refreshes == 1 && NSEqualRects(selected.frame, panes[0].control_frame),
                "completion did not restore selected command controls at current geometry");
        require(selected->has_selection && selected->selected_start == -12 && !selected->selection_clears,
                "completion lost unchanged command selection");
        require(!selected->info_popover.shown && !selected->pending_content_click,
                "completion reopened transient popover or resumed stale click");
        KittyCommandBlocks *created = commands[@2];
        require(created && !created.hidden && created->refreshes == 1 && controls_created == 4,
                "completion did not create newly eligible controls");
        require(invisible.hidden && !invisible->has_selection && invisible->selection_clears == 1,
                "completion bypassed ordinary invisible-pane selection cleanup");
        require(!commands[@99] && !removed.parent && !removed->has_selection,
                "completion retained deleted-pane command overlay");
        require(!search.hidden && search.layouts == 1 && NSEqualRects(search.frame, NSMakeRect(66,56,368,80)),
                "completion did not restore search overlay at pane geometry");
        require([search.query isEqualToString:@"keep this query"] &&
                window.firstResponder == search.searchField.currentEditor && !window.focus_changes,
                "completion lost search query or focus");
        require(((KittySearchOverlay *)searches[@3]).hidden && ((KittySearchOverlay *)searches[@99]).hidden,
                "completion restored search controls for unavailable panes");
        puts("native overlay animation suspension and completion passed");
    }
    return 0;
}
'''
        implementation = commands[pane_start:pane_end] + commands[command_start:command_end] + cocoa[search_start:search_end]
        implementation = implementation.replace('NSWindow *', 'FakeWindow *')
        with tempfile.TemporaryDirectory(prefix='pane-overlays-') as directory:
            probe, executable = Path(directory) / 'probe.m', Path(directory) / 'probe'
            probe.write_text(prelude + implementation + scenario)
            result = subprocess.run(
                ['clang', '-O2', '-framework', 'Foundation', str(probe), '-o', str(executable)],
                capture_output=True, text=True, timeout=30,
            )
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
