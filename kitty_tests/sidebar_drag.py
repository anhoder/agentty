#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kitty.constants import is_macos, kitty_base_dir

from .base import BaseTest


class TestNativeSidebarDrag(BaseTest):
    def test_pane_detach_targets_and_lifecycle_without_application(self):
        if not is_macos or not shutil.which('clang'):
            self.skipTest('Isolated Cocoa geometry probe requires macOS and clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        glfw = (root / 'glfw' / 'cocoa_window.m').read_text()
        cocoa = (root / 'kitty' / 'cocoa_window.m').read_text()

        def function(source, declaration):
            start = source.index(declaration)
            return source[start:source.index('\n}', start) + 2]

        production = '\n'.join((
            function(glfw, 'static PaneArrangementDrag\npane_arrangement_drag_type('),
            function(glfw, 'static _GLFWwindow *\npane_drag_window_at_point('),
            function(glfw, 'static bool\npane_drag_is_over_detach_target('),
            function(glfw, 'static void\nhide_pane_detach_preview('),
            function(glfw, 'static void\nset_pane_drag_destination('),
            function(glfw, 'static bool\nroute_native_pane_drag('),
            function(glfw, 'static void\nclear_native_pane_drag('),
            function(glfw, 'static NSRect\npane_drag_detach_rect('),
            function(glfw, 'static void\nset_pane_detach_placement('),
            function(glfw, 'static bool\nrestore_pane_detach_placement('),
            function(glfw, 'static bool\nupdate_pane_detach_preview('),
            function(glfw, 'GLFWAPI void\nglfwCocoaEnableNativeTabs('),
            function(cocoa, 'static NSString *\nkitty_pane_drag_type('),
        ))
        # Foundation collections and rects are real. All application, screen,
        # window, panel and Window Server boundaries are in-memory substitutes.
        prelude = r'''
#import <Cocoa/Cocoa.h>
#import <objc/runtime.h>
#include <assert.h>
#include <unistd.h>
#include <limits.h>
typedef enum { NO_ARRANGEMENT_DRAG, PANE_ARRANGEMENT_DRAG, TAB_ARRANGEMENT_DRAG } PaneArrangementDrag;
typedef NSUInteger GLFWid;
typedef NSUInteger GLFWDragOperationType;
enum { GLFW_DRAG_OPERATION_COPY = 1, GLFW_DRAG_OPERATION_MOVE = 2, GLFW_DRAG_OPERATION_GENERIC = 4 };
enum { GLFW_DRAG_CANCELLED = 1, GLFW_DRAG_DROPPED, GLFW_DRAG_FINSHED };
typedef struct { int type; GLFWDragOperationType action; bool drop_maybe_a_cancel; } GLFWDragEvent;
typedef struct { const char *mime_type, *optional_data; size_t data_size; } GLFWDragSourceItem;
typedef GLFWDragSourceItem ProbeDragItem;
@interface ProbeScreen : NSObject
@property NSRect frame;
@property NSRect visibleFrame;
+ (NSArray *)screens;
@end
static NSArray *probe_screens;
@implementation ProbeScreen
+ (NSArray *)screens { return probe_screens; }
@end
@interface ProbeWindow : NSObject
@property NSRect frame;
@property NSInteger windowNumber;
@property NSWindowTabbingMode tabbingMode;
@property BOOL visible, miniaturized, onActiveSpace;
@property(retain) NSArray *tabbedWindows;
- (BOOL)kittyUpdatePaneTabDragAtScreenPoint:(NSPoint)point sourceKind:(NSInteger)kind sourceID:(uint64_t)identifier commit:(BOOL)commit;
- (void)kittyClearPaneTabDrag;
@property(retain) ProbeWindow *tabbedChild;
- (instancetype)initWithContentRect:(NSRect)rect styleMask:(NSWindowStyleMask)style backing:(NSBackingStoreType)backing defer:(BOOL)defer;
- (void)setFrame:(NSRect)rect display:(BOOL)display;
- (void)addTabbedWindow:(ProbeWindow *)child ordered:(NSWindowOrderingMode)order;
@end
static bool probe_native_target, probe_native_visible;
static NSUInteger probe_native_commits, probe_native_updates, probe_native_clears;
@implementation ProbeWindow
- (BOOL)kittyUpdatePaneTabDragAtScreenPoint:(NSPoint)point sourceKind:(NSInteger)kind sourceID:(uint64_t)identifier commit:(BOOL)commit {
    assert(kind == 1 || kind == 2);
    assert(identifier == 17);
    if (probe_native_target) assert(point.x == 100 && point.y == 800);
    if (commit) { if (probe_native_target) probe_native_commits++; }
    else probe_native_updates++;
    probe_native_visible = probe_native_target && !commit;
    return probe_native_target;
}
- (void)kittyClearPaneTabDrag { probe_native_visible = false; probe_native_clears++; }
- (instancetype)initWithContentRect:(NSRect)rect styleMask:(NSWindowStyleMask)style backing:(NSBackingStoreType)backing defer:(BOOL)defer {
    (void)style; (void)backing; (void)defer;
    self = [super init]; self.frame = rect; return self;
}
- (void)setFrame:(NSRect)rect display:(BOOL)display { (void)display; self.frame = rect; }
- (void)addTabbedWindow:(ProbeWindow *)child ordered:(NSWindowOrderingMode)order {
    assert(order == NSWindowAbove);
    assert(self.tabbingMode == NSWindowTabbingModeAutomatic && child.tabbingMode == NSWindowTabbingModeAutomatic);
    self.tabbedChild = child;
}
- (void)dealloc { [_tabbedChild release]; [super dealloc]; }
@end
@interface ProbePanel : ProbeWindow
@property BOOL releasedWhenClosed, ignoresMouseEvents, hidesOnDeactivate, opaque, hasShadow;
@property(retain) id backgroundColor, contentView;
@property NSInteger level;
@property NSWindowCollectionBehavior collectionBehavior;
- (void)orderOut:(id)sender;
- (void)orderFrontRegardless;
@end
@implementation ProbePanel
- (void)orderOut:(id)sender { (void)sender; self.visible = NO; }
- (void)orderFrontRegardless { self.visible = YES; }
@end
@interface ProbeColor : NSObject
+ (id)clearColor;
@end
@implementation ProbeColor
+ (id)clearColor { return nil; }
@end
@interface ProbeView : NSObject
- (instancetype)initWithFrame:(NSRect)rect;
@end
@implementation ProbeView
- (instancetype)initWithFrame:(NSRect)rect { (void)rect; return [super init]; }
@end
@interface ProbeEvent : NSObject
@property NSEventType type;
@property unsigned short keyCode;
@end
@implementation ProbeEvent
@end
@interface ProbeApp : NSObject
@property(retain) ProbeEvent *currentEvent;
@end
@implementation ProbeApp
@end
typedef struct _GLFWwindow { struct _GLFWwindow *next; GLFWid id; struct { ProbeWindow *object; } ns; } _GLFWwindow;
typedef _GLFWwindow GLFWwindow;
static bool native_tabs_enabled;
static NSUInteger probe_resize_requests;
static void request_window_resize(_GLFWwindow *window) { assert(window); probe_resize_requests++; }
#define GLFWAPI
static _GLFWwindow probe_source;
static struct { _GLFWwindow *windowListHead; struct { size_t item_count; ProbeDragItem *items; GLFWid window_id; int operations; } drag; } _glfw;
static _GLFWwindow *_glfwWindowForId(GLFWid identifier) {
    if (probe_native_target && probe_native_commits == 2) return NULL;
    for (_GLFWwindow *window = _glfw.windowListHead; window; window = window->next) if (window->id == identifier) return window;
    return NULL;
}
static ProbePanel *pane_detach_preview;
static NSRect pane_detach_rect;
static bool pane_detach_placement_pending;
static GLFWid pane_drag_destination_window_id;
static const void *pane_detach_placement_key = &pane_detach_placement_key;
static NSArray *probe_windows;
static NSUInteger probe_window_queries;
static ProbeApp *probe_app;
static CFArrayRef probe_window_list(CGWindowListOption options, CGWindowID relative) {
    (void)options; (void)relative; probe_window_queries++;
    return probe_windows ? CFRetain((CFArrayRef)probe_windows) : NULL;
}
#define NSScreen ProbeScreen
#define NSWindow ProbeWindow
#define NSPanel ProbePanel
#define NSColor ProbeColor
#define GLFWPaneDetachPreviewView ProbeView
#define NSEvent ProbeEvent
#define NSApp probe_app
#define CGWindowListCopyWindowInfo probe_window_list
#define debug_input(...) ((void)0)
'''
        lifecycle = r'''
static GLFWDragEvent probe_last_event;
static NSUInteger probe_requests, probe_finishes, probe_frees;
static bool probe_create_windows;
static ProbeWindow *probe_created_window;
static void _glfwPlatformFreeDragSourceData(void) {}
static void _glfwFreeDragSourceData(void) { probe_frees++; }
static void _glfwInputDragSourceRequest(_GLFWwindow *window, GLFWDragEvent *event) {
    assert(window == &probe_source);
    probe_last_event = *event; probe_requests++;
    if (probe_create_windows && pane_detach_placement_pending) {
        ProbeWindow *temp = [[[ProbeWindow alloc] init] autorelease];
        set_pane_detach_placement(temp);
        assert(NSEqualRects(temp.frame, pane_detach_rect));
        probe_created_window = [[[ProbeWindow alloc] init] autorelease];
        set_pane_detach_placement(probe_created_window);
        assert(NSEqualRects(probe_created_window.frame, pane_detach_rect));
        // Placement must survive intermediate geometry changes until Show.
        probe_created_window.frame = NSMakeRect(0, 0, 1, 1);
        assert(restore_pane_detach_placement(probe_created_window));
        assert(NSEqualRects(probe_created_window.frame, pane_detach_rect));
        assert(!restore_pane_detach_placement(probe_created_window));
    }
}
static GLFWid drag_finish_window_id;
static GLFWDragOperationType drag_finish_action;
static NSArray *file_promise_providers;
static void fire_drag_finished(void) { probe_finishes++; }
static void schedule_drag_finish_timer(void) { assert(false); }
@interface ProbeDraggingSource : NSObject {
    NSPoint start_point, current_point;
}
@end
@implementation ProbeDraggingSource
'''
        lifecycle += '\n'.join((
            function(glfw, '- (NSDragOperation)draggingSession:(NSDraggingSession *)session sourceOperationMaskForDraggingContext:'),
            function(glfw, '- (void)draggingSession:(NSDraggingSession *)session willBeginAtPoint:'),
            function(glfw, '- (void)draggingSession:(NSDraggingSession *)session movedToPoint:'),
            function(glfw, '- (void)draggingSession:(NSDraggingSession *)session endedAtPoint:'),
        )) + '\n@end\n'
        lifecycle += r'''
@interface ProbeCreatedWindow : ProbeWindow {
    _GLFWwindow *glfw_window;
}
@end
@implementation ProbeCreatedWindow
'''
        initializer_start = glfw.index('- (instancetype)initWithGlfwWindow:', glfw.index('@implementation GLFWWindow\n'))
        lifecycle += glfw[initializer_start:glfw.index('\n}', initializer_start) + 2] + '\n@end\n'
        lifecycle += function(glfw, 'GLFWAPI void\nglfwCocoaMergeWindowIntoTabs(') + '\n'
        scenarios = r'''
static NSDictionary *window_info(NSInteger number, NSInteger pid, NSInteger layer, CGRect rect) {
    CFDictionaryRef bounds = CGRectCreateDictionaryRepresentation(rect);
    NSDictionary *result = @{
        (id)kCGWindowNumber:@(number), (id)kCGWindowOwnerPID:@(pid),
        (id)kCGWindowLayer:@(layer), (id)kCGWindowAlpha:@1,
        (id)kCGWindowBounds:(id)bounds
    };
    CFRelease(bounds);
    return result;
}
int main(void) {
    @autoreleasepool {
        ProbeScreen *primary = [[[ProbeScreen alloc] init] autorelease];
        primary.frame = NSMakeRect(0, 0, 1440, 900);
        primary.visibleFrame = NSMakeRect(0, 40, 1440, 830);
        ProbeScreen *secondary = [[[ProbeScreen alloc] init] autorelease];
        secondary.frame = NSMakeRect(-1920, -200, 1920, 1080);
        secondary.visibleFrame = NSMakeRect(-1920, -200, 1920, 1050);
        probe_screens = @[primary, secondary];
        probe_source.ns.object = [[[ProbeWindow alloc] init] autorelease];
        probe_source.ns.object.frame = NSMakeRect(500, 200, 800, 600);
        probe_source.id = 1;
        probe_source.ns.object.visible = YES;
        probe_source.ns.object.onActiveSpace = YES;
        _glfw.windowListHead = &probe_source;
        _GLFWwindow destination = {.id = 2, .ns.object = [[[ProbeWindow alloc] init] autorelease]};
        destination.ns.object.frame = NSMakeRect(50, 550, 300, 300);
        destination.ns.object.windowNumber = 2;
        destination.ns.object.visible = destination.ns.object.onActiveSpace = YES;
        char pane[80], tab[80];
        snprintf(pane, sizeof(pane), "application/net.kovidgoyal.kitty-window-%d", getpid());
        snprintf(tab, sizeof(tab), "application/net.kovidgoyal.kitty-tab-%d", getpid());
        ProbeDragItem item = {.mime_type = pane, .optional_data = "17", .data_size = 2};
        _glfw.drag.item_count = 1; _glfw.drag.items = &item;
        _glfw.drag.window_id = 1; _glfw.drag.operations = GLFW_DRAG_OPERATION_MOVE;
        assert(pane_arrangement_drag_type() == PANE_ARRANGEMENT_DRAG);
        NSPoint pointer = NSMakePoint(100, 800);
        CGRect hit = CGRectMake(50, 50, 300, 300);
        probe_windows = nil;
        assert(!update_pane_detach_preview(pointer));
        probe_windows = @[];
        assert(update_pane_detach_preview(pointer));
        pane_detach_preview.windowNumber = 42;
        assert(pane_detach_preview.visible);
        assert(NSEqualRects(pane_detach_preview.frame, pane_detach_rect));
        probe_windows = @[window_info(1, 100, CGWindowLevelForKey(kCGDesktopIconWindowLevelKey), hit)];
        assert(update_pane_detach_preview(pointer));
        probe_windows = @[window_info(2, getpid() + 1, 0, hit)];
        assert(update_pane_detach_preview(pointer));
        NSRect expected = pane_drag_detach_rect(pointer, probe_source.ns.object.frame.size, primary.visibleFrame);
        assert(NSEqualRects(pane_detach_preview.frame, expected));
        NSUInteger queries = probe_window_queries;
        assert(!update_pane_detach_preview(NSMakePoint(600, 500)));
        assert(!pane_detach_preview.visible);
        assert(queries == probe_window_queries);  // Source frame needs no Window Server query.
        probe_source.next = &destination;
        probe_windows = @[window_info(2, getpid(), 0, hit)];
        assert(!update_pane_detach_preview(pointer));
        assert(!pane_detach_preview.visible);
        probe_source.next = NULL;
        probe_windows = @[window_info(42, getpid(), NSFloatingWindowLevel, hit),
            window_info(43, getpid(), CGWindowLevelForKey(kCGDraggingWindowLevelKey), hit),
            window_info(2, getpid() + 1, 0, hit)];
        assert(update_pane_detach_preview(pointer));
        // Detached screenshot panels have arbitrary Window Server levels.
        probe_windows = @[window_info(43, getpid(), NSFloatingWindowLevel + 3, hit),
            window_info(2, getpid() + 1, 0, hit)];
        assert(update_pane_detach_preview(pointer));
        probe_source.next = &destination;
        probe_windows = @[window_info(43, getpid(), NSFloatingWindowLevel + 3, hit),
            window_info(2, getpid(), 0, hit)];
        assert(!update_pane_detach_preview(pointer));
        // A visible native tab sibling owns the inactive tab's frame too.
        ProbeWindow *sibling = [[[ProbeWindow alloc] init] autorelease];
        sibling.visible = sibling.onActiveSpace = YES;
        destination.ns.object.onActiveSpace = NO;
        destination.ns.object.visible = NO;
        destination.ns.object.tabbedWindows = @[sibling];
        probe_windows = @[];
        assert(!update_pane_detach_preview(pointer));
        destination.ns.object.onActiveSpace = YES;
        destination.ns.object.tabbedWindows = nil;
        assert(update_pane_detach_preview(pointer));
        destination.ns.object.visible = YES;
        destination.ns.object.miniaturized = YES;
        assert(update_pane_detach_preview(pointer));
        destination.ns.object.miniaturized = NO;
        destination.ns.object.onActiveSpace = NO;
        assert(update_pane_detach_preview(pointer));
        destination.ns.object.onActiveSpace = YES;
        // Other apps in front of an obscured kitty window remain outside targets.
        probe_windows = @[window_info(2, getpid() + 1, 0, hit), window_info(3, getpid(), 0, hit)];
        assert(update_pane_detach_preview(pointer));
        probe_source.next = NULL;
        item.mime_type = tab;
        assert(pane_arrangement_drag_type() == TAB_ARRANGEMENT_DRAG);
        assert(!update_pane_detach_preview(pointer));
        probe_windows = @[];
        assert(update_pane_detach_preview(pointer));
        item.mime_type = "text/plain";
        assert(pane_arrangement_drag_type() == NO_ARRANGEMENT_DRAG);
        assert(!update_pane_detach_preview(pointer));
        item.mime_type = pane;
        assert(!update_pane_detach_preview(NSMakePoint(2000, 2000)));
        assert(update_pane_detach_preview(NSMakePoint(-1900, 840)));
        assert(NSMinX(pane_detach_preview.frame) == NSMinX(secondary.visibleFrame));
        assert(NSMaxY(pane_detach_preview.frame) <= NSMaxY(secondary.visibleFrame));
        NSRect bounds = secondary.visibleFrame;
        NSRect rect = pane_drag_detach_rect(NSMakePoint(-20, -190), NSMakeSize(900, 700), bounds);
        assert(NSMaxX(rect) == NSMaxX(bounds));
        assert(NSMinY(rect) == NSMinY(bounds));
        rect = pane_drag_detach_rect(NSMakePoint(-1000, 400), NSMakeSize(4000, 2000), bounds);
        assert(NSEqualRects(rect, bounds));
        assert(probe_requests == 0 && !pane_detach_placement_pending);

        probe_app = [[[ProbeApp alloc] init] autorelease];
        ProbeDraggingSource *source = [[[ProbeDraggingSource alloc] init] autorelease];
        assert([source draggingSession:nil sourceOperationMaskForDraggingContext:NSDraggingContextOutsideApplication] == NSDragOperationNone);
        assert([source draggingSession:nil sourceOperationMaskForDraggingContext:NSDraggingContextWithinApplication] & NSDragOperationMove);
        item.mime_type = "text/plain";
        assert([source draggingSession:nil sourceOperationMaskForDraggingContext:NSDraggingContextOutsideApplication] & NSDragOperationCopy);
        item.mime_type = pane;
        // Source motion and destination enter/update may arrive in either order.
        [source draggingSession:nil willBeginAtPoint:pointer];
        probe_windows = @[];
        [source draggingSession:nil movedToPoint:pointer];
        assert(pane_detach_preview.visible);
        probe_source.next = &destination;
        set_pane_drag_destination(&destination, true); // Enter immediately clears the caption.
        assert(!pane_detach_preview.visible && pane_drag_destination_window_id == 2);
        [source draggingSession:nil movedToPoint:pointer];
        assert(!pane_detach_preview.visible);
        set_pane_drag_destination(&destination, true); // A later update also clears it.
        assert(!pane_detach_preview.visible);
        probe_windows = @[window_info(2, getpid() + 1, 0, hit)];
        [source draggingSession:nil movedToPoint:pointer];
        assert(pane_detach_preview.visible); // A real external window in front remains an outside target.
        probe_windows = @[];
        set_pane_drag_destination(&destination, true);
        assert(!pane_detach_preview.visible);
        set_pane_drag_destination(&probe_source, true);
        set_pane_drag_destination(&destination, false); // Late old-window exit cannot clear the new destination.
        assert(pane_drag_destination_window_id == 1);
        set_pane_drag_destination(&probe_source, false);
        assert(pane_drag_destination_window_id == 0);
        [source draggingSession:nil movedToPoint:pointer]; // Motion before enter: native frames still win.
        assert(!pane_detach_preview.visible);
        set_pane_drag_destination(&destination, true);
        set_pane_drag_destination(&destination, false);
        probe_source.next = NULL;
        [source draggingSession:nil movedToPoint:pointer];
        assert(pane_detach_preview.visible); // Leaving restores the outside target.
        set_pane_drag_destination(&destination, true); // A missed exit must not suppress a true outside target.
        [source draggingSession:nil movedToPoint:pointer];
        assert(pane_detach_preview.visible && pane_drag_destination_window_id == 0);
        // Native tab bars are handled by the real cross-library source callback.
        probe_native_target = true;
        [source draggingSession:nil movedToPoint:pointer];
        assert(probe_native_visible && !pane_detach_preview.visible);
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationNone];
        assert(probe_native_commits == 1 && probe_requests == 1 && probe_finishes == 1);
        assert(probe_last_event.type == GLFW_DRAG_DROPPED && probe_last_event.action == GLFW_DRAG_OPERATION_MOVE);
        assert(!probe_last_event.drop_maybe_a_cancel && !probe_native_visible && !pane_detach_placement_pending);
        assert(pane_drag_destination_window_id == 0);
        probe_requests = probe_finishes = 0;
        probe_native_target = false;
        probe_windows = @[window_info(2, getpid() + 1, 0, hit)];
        probe_create_windows = true;
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationNone];
        assert(probe_requests == 1 && probe_finishes == 1);
        assert(probe_last_event.type == GLFW_DRAG_DROPPED && probe_last_event.action == 0);
        assert(probe_last_event.drop_maybe_a_cancel);
        assert(probe_created_window && !pane_detach_placement_pending && !pane_detach_preview.visible);
        assert(NSEqualRects(probe_created_window.frame, expected));
        ProbeWindow *later = [[[ProbeWindow alloc] init] autorelease];
        set_pane_detach_placement(later);
        assert(!restore_pane_detach_placement(later));
        // Esc outside the source must not create an OS window or finish a drop.
        ProbeEvent *escape = [[[ProbeEvent alloc] init] autorelease];
        escape.type = NSEventTypeKeyDown; escape.keyCode = 53; probe_app.currentEvent = escape;
        probe_native_target = true;
        [source draggingSession:nil movedToPoint:pointer];
        assert(probe_native_visible);
        set_pane_drag_destination(&destination, true);
        probe_created_window = nil;
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationNone];
        assert(probe_last_event.type == GLFW_DRAG_CANCELLED && probe_finishes == 1);
        assert(!probe_created_window && !pane_detach_placement_pending && !pane_detach_preview.visible);
        assert(probe_native_commits == 1 && !probe_native_visible && pane_drag_destination_window_id == 0);
        probe_native_target = false;
        probe_app.currentEvent = nil;
        [source draggingSession:nil endedAtPoint:NSMakePoint(600, 500) operation:NSDragOperationNone];
        assert(probe_last_event.type == GLFW_DRAG_CANCELLED);
        probe_windows = @[window_info(3, getpid(), 0, hit)];
        probe_source.next = &destination;
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationNone];
        assert(probe_last_event.type == GLFW_DRAG_CANCELLED);
        probe_source.next = NULL;
        // Accepted pane/tab moves keep their normal action and never detach.
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationMove];
        assert(probe_last_event.type == GLFW_DRAG_DROPPED && probe_last_event.action == GLFW_DRAG_OPERATION_MOVE);
        assert(!probe_last_event.drop_maybe_a_cancel && !probe_created_window && probe_finishes == 2);
        assert(probe_native_commits == 1); // Accepted content moves are never committed a second time.
        assert(probe_frees == 3);
        // Moving the last pane can retire its source OS window synchronously.
        probe_native_target = true;
        probe_created_window = nil;
        [source draggingSession:nil endedAtPoint:pointer operation:NSDragOperationNone];
        assert(probe_native_commits == 2 && probe_frees == 4);
        assert(!probe_native_visible && !pane_detach_preview.visible && !probe_created_window);
        probe_native_target = false;
        glfwCocoaEnableNativeTabs(true);
        ProbeCreatedWindow *created = [[[ProbeCreatedWindow alloc] initWithGlfwWindow:NSZeroRect
            styleMask:0 backing:NSBackingStoreBuffered initWindow:&probe_source] autorelease];
        assert(created.tabbingMode == NSWindowTabbingModeDisallowed);
        _GLFWwindow child = {.ns.object = created};
        probe_source.ns.object.tabbingMode = NSWindowTabbingModeDisallowed;
        glfwCocoaMergeWindowIntoTabs(&child, &probe_source);
        assert(probe_source.ns.object.tabbedChild == created && probe_resize_requests == 2);
        // A new independent window is disallowed even after a tab group exists.
        ProbeCreatedWindow *independent = [[[ProbeCreatedWindow alloc] initWithGlfwWindow:NSZeroRect
            styleMask:0 backing:NSBackingStoreBuffered initWindow:&probe_source] autorelease];
        assert(independent.tabbingMode == NSWindowTabbingModeDisallowed);
        glfwCocoaEnableNativeTabs(false);
        ProbeCreatedWindow *disabled = [[[ProbeCreatedWindow alloc] initWithGlfwWindow:NSZeroRect
            styleMask:0 backing:NSBackingStoreBuffered initWindow:&probe_source] autorelease];
        assert(disabled.tabbingMode == NSWindowTabbingModeDisallowed);
        for (int tab = 0; tab < 2; tab++) {
            NSString *type = kitty_pane_drag_type(tab);
            NSString *prefix = @"uti-is-typical-apple-nih.";
            assert([type hasPrefix:prefix]);
            NSString *hex = [type substringFromIndex:prefix.length];
            NSMutableData *decoded = [NSMutableData data];
            for (NSUInteger i = 0; i < hex.length; i += 2) {
                unsigned value = 0;
                NSScanner *scanner = [NSScanner scannerWithString:[hex substringWithRange:NSMakeRange(i, 2)]];
                assert([scanner scanHexInt:&value]);
                unsigned char byte = value;
                [decoded appendBytes:&byte length:1];
            }
            NSString *mime = [[[NSString alloc] initWithData:decoded encoding:NSUTF8StringEncoding] autorelease];
            assert(([mime isEqualToString:[NSString stringWithFormat:@"application/net.kovidgoyal.kitty-%@-%d", tab ? @"tab" : @"window", getpid()]]));
        }
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='kitty-sidebar-drag-', dir=root / 'build') as directory:
            source = Path(directory) / 'probe.m'
            executable = Path(directory) / 'probe'
            source.write_text(prelude + production + lifecycle + scenarios)
            result = subprocess.run(
                ['clang', '-x', 'objective-c', '-framework', 'Cocoa', str(source), '-o', str(executable)],
                capture_output=True, text=True, timeout=20,
            )
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
