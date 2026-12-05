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


class TestNativeTabDrop(BaseTest):
    def test_native_bar_drag_geometry_hover_and_lifecycle_without_application(self):
        if not is_macos or not shutil.which('clang'):
            self.skipTest('Isolated Cocoa drag probe requires macOS and clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        cocoa = (root / 'kitty' / 'cocoa_window.m').read_text()

        def function(declaration):
            start = cocoa.index(declaration)
            return cocoa[start:cocoa.index('\n}', start) + 2]

        hover_start = cocoa.index('static NSTimer *native_tab_hover_timer;')
        hover_end = cocoa.index('\n@end', hover_start) + len('\n@end')
        production = cocoa[hover_start:hover_end] + '\n'
        production += '\n'.join(function(declaration) for declaration in (
            'static BOOL\nnative_tab_bar_is_visible(',
            'static NSRect\nnative_tab_bar_rect(',
            'static void\ncancel_native_tab_hover(',
            'static void\nclear_native_tab_drag_preview(',
            'static void\nclear_native_tab_drag(',
            'static BOOL\nnative_tab_drop_slot(',
            'static BOOL\nnative_tab_hover_slot(',
            'static NSWindow *\nnative_tab_window_at_point(',
        ))
        timer_start = cocoa.index('static BOOL update_native_tab_drag(')
        timer_end = cocoa.index('\n@end', timer_start) + len('\n@end')
        production += '\n' + cocoa[timer_start:timer_end]
        production += '\n' + function('static BOOL\nupdate_native_tab_drag(')
        category_start = cocoa.index('@interface NSWindow (KittyNativePaneTabDrag)')
        category_end = cocoa.index('\n@end', cocoa.index('@implementation NSWindow (KittyNativePaneTabDrag)', category_start))
        production += '\n' + cocoa[category_start:category_end + len('\n@end')]
        draw_start = cocoa.index('- (void)drawRect:(NSRect)dirtyRect {', cocoa.index('@implementation KittyNativeTabDropPreview'))
        draw_end = cocoa.index('\n- (void)dealloc', draw_start)
        painter = '''
@interface ProbePainter : NSObject
@property NSRect bounds;
@property CGFloat insertionX;
@property(copy) NSArray<NSString *> *titles;
@property NSUInteger hoverIndex;
@property(copy) NSString *incomingTitle;
@property NSUInteger activeIndex;
@property CGFloat barHeight;
@property NSRect hoverRect;
- (void)drawRect:(NSRect)dirtyRect;
- (void)drawSwitchHintIn:(NSRect)chip;
@end
@implementation ProbePainter
''' + cocoa[draw_start:draw_end] + '\n@end\n'
        # Only NSObject mocks are instantiated: no NSApplication, NSWindow,
        # screen, Window Server, preference access, or user's real tab groups.
        prelude = r'''
#import <Cocoa/Cocoa.h>
#include <assert.h>
#include <string.h>

@interface ProbeView : NSObject
@property NSRect frame;
@property CGFloat insertionX;
@property(copy) NSArray<NSString *> *titles;
@property(copy) NSString *incomingTitle;
@property NSUInteger activeIndex;
@property NSUInteger hoverIndex;
@property CGFloat barHeight;
@property NSRect hoverRect;
@property(retain) ProbeView *superview;
@property BOOL attached;
- (instancetype)initWithFrame:(NSRect)frame;
- (void)layoutSubtreeIfNeeded;
- (void)removeFromSuperview;
- (NSRect)convertRect:(NSRect)rect fromView:(id)view;
- (void)addSubview:(ProbeView *)view positioned:(NSWindowOrderingMode)order relativeTo:(id)relative;
- (void)setNeedsDisplay:(BOOL)value;
@end
@implementation ProbeView
- (instancetype)initWithFrame:(NSRect)frame { self = [super init]; self.frame = frame; return self; }
- (void)layoutSubtreeIfNeeded {}
- (void)removeFromSuperview { self.attached = NO; }
- (NSRect)convertRect:(NSRect)rect fromView:(id)view { (void)view; return rect; }
- (void)addSubview:(ProbeView *)view positioned:(NSWindowOrderingMode)order relativeTo:(id)relative {
    assert(order == NSWindowAbove && relative == nil); view.attached = YES;
}
- (void)setNeedsDisplay:(BOOL)value { assert(value); }
- (void)dealloc { [_superview release]; [_titles release]; [_incomingTitle release]; [super dealloc]; }
@end

// A deterministic run loop: no timer is ever registered with AppKit. Advancing
// this clock invokes production timer callbacks even without pointer motion.
static NSTimeInterval probe_now;
@interface ProbeTimer : NSObject
@property NSTimeInterval deadline;
@property(retain) id target;
@property SEL selector;
@property BOOL valid;
@property(retain) NSMutableSet<NSString *> *modes;
+ (instancetype)timerWithTimeInterval:(NSTimeInterval)interval target:(id)target selector:(SEL)selector userInfo:(id)info repeats:(BOOL)repeats;
- (void)invalidate;
@end
@implementation ProbeTimer
+ (instancetype)timerWithTimeInterval:(NSTimeInterval)interval target:(id)target selector:(SEL)selector userInfo:(id)info repeats:(BOOL)repeats {
    assert(!info && !repeats);
    ProbeTimer *timer = [[[self alloc] init] autorelease];
    timer.deadline = probe_now + interval; timer.target = target;
    timer.selector = selector; timer.valid = YES; timer.modes = [NSMutableSet set];
    return timer;
}
- (void)invalidate { self.valid = NO; }
- (void)dealloc { [_target release]; [_modes release]; [super dealloc]; }
@end
@interface ProbeRunLoop : NSObject
@property(retain) NSMutableArray<ProbeTimer *> *timers;
+ (instancetype)mainRunLoop;
+ (instancetype)currentRunLoop;
- (void)addTimer:(ProbeTimer *)timer forMode:(NSString *)mode;
@end
@implementation ProbeRunLoop
+ (instancetype)mainRunLoop {
    static ProbeRunLoop *loop;
    if (!loop) { loop = [[self alloc] init]; loop.timers = [NSMutableArray array]; }
    return loop;
}
+ (instancetype)currentRunLoop { return [self mainRunLoop]; }
- (void)addTimer:(ProbeTimer *)timer forMode:(NSString *)mode {
    assert([mode isEqual:NSRunLoopCommonModes] || [mode isEqual:NSEventTrackingRunLoopMode]);
    [timer.modes addObject:mode];
    if (![self.timers containsObject:timer]) [self.timers addObject:timer];
}
- (void)dealloc { [_timers release]; [super dealloc]; }
@end
static void advance_tracking_clock(NSTimeInterval delta) {
    probe_now += delta;
    NSArray<ProbeTimer *> *timers = [[[[ProbeRunLoop mainRunLoop] timers] copy] autorelease];
    for (ProbeTimer *timer in timers) {
        if (timer.valid && timer.deadline <= probe_now && [timer.modes containsObject:NSEventTrackingRunLoopMode]) {
            timer.valid = NO;
            [timer.target performSelector:timer.selector withObject:timer];
        }
    }
}
static NSUInteger pending_tracking_timers(void) {
    NSUInteger count = 0;
    for (ProbeTimer *timer in [ProbeRunLoop mainRunLoop].timers) if (timer.valid) count++;
    return count;
}
static NSPoint probe_pointer;
@interface ProbeEvent : NSObject
+ (NSPoint)mouseLocation;
@end
@implementation ProbeEvent
+ (NSPoint)mouseLocation { return probe_pointer; }
@end

@class ProbeWindow;
static BOOL probe_invert_bar_visibility;
@interface ProbeGroup : NSObject
@property BOOL tabBarVisible;
@property(retain) NSArray<ProbeWindow *> *windows;
@property(assign) ProbeWindow *selectedWindow;
@end
@implementation ProbeGroup
// AppKit can still report the pre-toggle state right after toggleTabBar:. The
// probe inverts the read to reproduce that lag for the cleanup assertions.
- (BOOL)isTabBarVisible { return probe_invert_bar_visibility ? !self.tabBarVisible : self.tabBarVisible; }
- (void)dealloc { [_windows release]; [super dealloc]; }
@end

static NSInteger probe_hit;
static NSUInteger probe_toggles, probe_reorders;
static BOOL probe_before;
static ProbeWindow *probe_reorder_target, *probe_reorder_moved;
@interface ProbeWindow : NSObject
@property NSRect frame, contentLayoutRect;
@property NSWindowStyleMask styleMask;
@property NSWindowTabbingMode tabbingMode;
@property NSInteger windowNumber;
@property BOOL visible, miniaturized, alive;
@property(retain) ProbeView *contentView;
@property(retain) ProbeGroup *tabGroup;
@property unsigned long long identifier;
@property(copy) NSString *title;
- (ProbeWindow *)tab;
+ (NSRect)contentRectForFrameRect:(NSRect)frame styleMask:(NSWindowStyleMask)style;
+ (NSInteger)windowNumberAtPoint:(NSPoint)point belowWindowWithWindowNumber:(NSInteger)number;
- (NSPoint)convertPointToScreen:(NSPoint)point;
- (NSRect)convertRectFromScreen:(NSRect)rect;
- (void)toggleTabBar:(id)sender;
- (void)addTabbedWindow:(ProbeWindow *)window ordered:(NSWindowOrderingMode)order;
@end
@implementation ProbeWindow
+ (NSRect)contentRectForFrameRect:(NSRect)frame styleMask:(NSWindowStyleMask)style {
    assert(!(style & NSWindowStyleMaskFullSizeContentView)); frame.size.height -= 28; return frame;
}
+ (NSInteger)windowNumberAtPoint:(NSPoint)point belowWindowWithWindowNumber:(NSInteger)number {
    (void)point; return number == 7 || number == 8 ? 1 : number ? 0 : probe_hit;
}
- (NSPoint)convertPointToScreen:(NSPoint)point {
    return NSMakePoint(point.x + NSMinX(self.frame), point.y + NSMinY(self.frame));
}
- (NSRect)convertRectFromScreen:(NSRect)rect {
    rect.origin.x -= NSMinX(self.frame); rect.origin.y -= NSMinY(self.frame); return rect;
}
- (void)toggleTabBar:(id)sender {
    assert(!sender); probe_toggles++;
    self.tabGroup.tabBarVisible = !self.tabGroup.tabBarVisible;
    NSRect rect = self.contentLayoutRect;
    rect.size.height += self.tabGroup.tabBarVisible ? -24 : 24;
    self.contentLayoutRect = rect;
}
- (void)addTabbedWindow:(ProbeWindow *)window ordered:(NSWindowOrderingMode)order {
    assert(order == NSWindowBelow || order == NSWindowAbove);
    probe_reorders++; probe_before = order == NSWindowBelow;
    probe_reorder_target = self; probe_reorder_moved = window;
}
- (void)dealloc { [_contentView release]; [_tabGroup release]; [super dealloc]; }
- (ProbeWindow *)tab { return self; }
@end

@interface ProbeApp : NSObject
@property(retain) NSArray<ProbeWindow *> *orderedWindows;
- (id)windowWithWindowNumber:(NSInteger)number;
@end
@implementation ProbeApp
- (id)windowWithWindowNumber:(NSInteger)number {
    for (ProbeWindow *window in self.orderedWindows) if (window.windowNumber == number) return window;
    return nil;
}
- (void)dealloc { [_orderedWindows release]; [super dealloc]; }
@end
static ProbeApp *probe_app;
static BOOL probe_native_tabs = YES;
static const CGFloat native_tab_hover_hint_height = 24;
static BOOL native_tab_window_belongs_to_process(NSInteger number) { return number == 8; }
static ProbeWindow *native_tab_drag_window;
static ProbeView *native_tab_drag_preview;
static NSWindowTabbingMode native_tab_drag_original_mode;
static BOOL native_tab_drag_original_bar_visible, native_tab_drag_bar_forced;
static unsigned long long native_tab_drag_target_id;
static unsigned long long probe_target, probe_source, probe_commit_result;
static NSInteger probe_kind;
static NSUInteger probe_previews, probe_commits, probe_clears;
static BOOL probe_accept = YES, probe_commit_before;
static unsigned long long native_tab_os_window_id(ProbeWindow *window) { return window.alive ? window.identifier : 0; }
static NSString *native_tab_drag_title(NSInteger kind, unsigned long long source) {
    assert((kind == 1 || kind == 2) && source); return @"Incoming pane";
}
static unsigned long long native_tab_pane_drop(unsigned long long target, NSInteger kind, unsigned long long source, BOOL before, BOOL commit) {
    if (!source) { probe_clears++; return 0; }
    probe_target = target; probe_source = source; probe_kind = kind;
    if (commit) {
        assert(!native_tab_drag_window && !native_tab_drag_preview.attached);
        probe_commits++; probe_commit_before = before;
        return probe_accept ? probe_commit_result : 0;
    }
    probe_previews++;
    return probe_accept ? target : 0;
}
static NSArray<ProbeWindow *> *probe_windows;
static BOOL probe_source_alive = YES;
static unsigned long long probe_reject_target = 2;
static NSUInteger probe_hover_checks, probe_activations;
static BOOL native_tab_drag_hover(unsigned long long target, NSInteger kind, unsigned long long source, BOOL activate) {
    probe_hover_checks++;
    ProbeWindow *destination = nil;
    for (ProbeWindow *window in probe_windows) if (native_tab_os_window_id(window) == target) destination = window;
    if (!probe_accept || !probe_source_alive || !destination || target == probe_reject_target ||
            (kind == 2 && source != 66) || (kind == 1 && source != 55)) return NO;
    if (activate) {
        probe_activations++; destination.tabGroup.selectedWindow = destination;
        probe_hit = destination.windowNumber;
    }
    return YES;
}
typedef struct { ProbeWindow *handle; } OSWindow;
static OSWindow probe_moved;
static OSWindow *os_window_for_id(unsigned long long identifier) {
    return identifier == 99 ? &probe_moved : NULL;
}
static ProbeWindow *glfwGetCocoaWindow(ProbeWindow *handle) { return handle; }
#define NSWindow ProbeWindow
#define NSView ProbeView
#define KittyNativeTabDropPreview ProbeView
#define NSApp probe_app
#define NSTimer ProbeTimer
#define NSRunLoop ProbeRunLoop
#define NSEvent ProbeEvent
#define OPT(name) probe_native_tabs
static id native_tab_frames_window;
static NSUInteger native_tab_frames_count;
static NSArray<NSValue *> *native_tab_frames;
static NSArray<NSValue *> *probe_tab_frames;
static NSArray<NSValue *> *native_tab_cached_frames(ProbeWindow *window, NSUInteger count) {
    (void)window; (void)count; return probe_tab_frames;
}
'''
        scenarios = r'''
static BOOL move_native_drag(NSPoint point, NSInteger kind, unsigned long long source, BOOL commit) {
    probe_pointer = point;
    return update_native_tab_drag(point, kind, source, commit);
}

static ProbeWindow *window_at(unsigned long long identifier, NSRect rect, BOOL bar) {
    ProbeWindow *window = [[[ProbeWindow alloc] init] autorelease];
    window.identifier = identifier; window.windowNumber = (NSInteger)identifier;
    window.frame = rect; window.visible = YES; window.alive = YES;
    window.styleMask = NSWindowStyleMaskTitled | NSWindowStyleMaskFullSizeContentView;
    window.tabbingMode = NSWindowTabbingModeDisallowed;
    window.contentLayoutRect = NSMakeRect(0, 0, NSWidth(rect), NSHeight(rect) - 28 - (bar ? 24 : 0));
    window.contentView = [[[ProbeView alloc] init] autorelease];
    window.contentView.superview = [[[ProbeView alloc] init] autorelease];
    window.tabGroup = [[[ProbeGroup alloc] init] autorelease];
    window.tabGroup.tabBarVisible = bar;
    window.title = [NSString stringWithFormat:@"Terminal %llu", identifier];
    return window;
}

int main(void) {
    @autoreleasepool {
        probe_app = [[[ProbeApp alloc] init] autorelease];
        ProbeWindow *first = window_at(1, NSMakeRect(-900, 100, 900, 600), NO);
        ProbeWindow *second = window_at(2, first.frame, YES);
        ProbeWindow *moved = window_at(99, first.frame, NO);
        first.tabGroup.windows = @[first];
        probe_moved.handle = moved; probe_commit_result = 99;
        probe_windows = @[first, second, moved];
        probe_app.orderedWindows = @[first]; probe_hit = 1;
        NSPoint title = NSMakePoint(-850, 660), content = NSMakePoint(-850, 300);
        // Content does not reveal or paint a bar. Title hover of a lone
        // independent destination reveals a real bar without making windows.
        assert(!update_native_tab_drag(content, 1, 55, NO));
        assert(probe_toggles == 0 && probe_previews == 0);
        assert([first kittyUpdatePaneTabDragAtScreenPoint:title sourceKind:1 sourceID:55 commit:NO]);
        assert(first.tabGroup.isTabBarVisible && probe_toggles == 1);
        assert(first.tabbingMode == NSWindowTabbingModeAutomatic);
        assert(native_tab_drag_preview.attached);
        assert(native_tab_drag_preview.frame.origin.y == 548);
        assert(native_tab_drag_preview.frame.size.height == 24);
        assert(probe_target == 1 && probe_source == 55 && probe_kind == 1);
        assert(probe_commits == 0 && probe_reorders == 0);
        assert(([native_tab_drag_preview.titles isEqualToArray:@[@"Terminal 1"]]));
        assert([native_tab_drag_preview.incomingTitle isEqualToString:@"Incoming pane"]);
        assert(native_tab_drag_preview.activeIndex == 0);
        assert(update_native_tab_drag(title, 1, 55, NO));
        assert(probe_toggles == 1); // Stable hover does not oscillate the bar.
        assert(!update_native_tab_drag(content, 1, 55, NO));
        assert(!first.tabGroup.isTabBarVisible && probe_toggles == 2);
        assert(first.tabbingMode == NSWindowTabbingModeDisallowed);
        assert(!native_tab_drag_preview.attached && probe_clears == 1);
        clear_native_tab_drag(); assert(probe_clears == 1);

        // A fast titlebar release can outrun AppKit's relayout: the forced
        // toggle becomes visible after cleanup, while isTabBarVisible still
        // reports the hidden pre-drag state. The drag must remember that it
        // revealed the bar instead of trusting that read, or a lone window is
        // left with an empty, icon-only tab strip.
        first.tabGroup.windows = @[first];
        first.tabGroup.tabBarVisible = NO;
        first.tabbingMode = NSWindowTabbingModeDisallowed;
        NSUInteger toggles_before_lag = probe_toggles;
        assert(update_native_tab_drag(title, 1, 55, NO));
        probe_invert_bar_visibility = YES;  // The forced show has not landed yet.
        assert(!first.tabGroup.isTabBarVisible);
        clear_native_tab_drag();
        probe_invert_bar_visibility = NO;
        assert(!first.tabGroup.isTabBarVisible);
        assert(probe_toggles == toggles_before_lag + 2);
        assert(first.tabbingMode == NSWindowTabbingModeDisallowed);
        assert(!native_tab_drag_preview.attached);

        // A tab group's strip is shared by every tab. Hover selection can swap
        // the active tab mid-drag and make AppKit briefly report the strip as
        // hidden; the drag must not turn that into toggling a real group's bar
        // off, which left the strip gone after release.
        first.tabGroup.windows = @[first, second];
        second.tabGroup.windows = @[first, second];
        first.contentLayoutRect = NSMakeRect(0, 0, 900, 548);
        first.tabGroup.tabBarVisible = YES;
        second.tabGroup.tabBarVisible = YES;
        first.tabbingMode = NSWindowTabbingModeAutomatic;
        NSUInteger toggles_before_group = probe_toggles;
        probe_invert_bar_visibility = YES;
        assert(update_native_tab_drag(title, 1, 55, NO));
        assert(native_tab_drag_preview.attached);
        probe_invert_bar_visibility = NO;
        clear_native_tab_drag();
        assert(!native_tab_drag_preview.attached);
        assert(first.tabGroup.tabBarVisible && second.tabGroup.tabBarVisible);
        assert(probe_toggles == toggles_before_group);
        assert(first.tabbingMode == NSWindowTabbingModeAutomatic);
        first.tabGroup.windows = @[first];
        first.tabGroup.tabBarVisible = NO;
        first.tabbingMode = NSWindowTabbingModeDisallowed;

        // Reject foreign windows covering kitty, unrecognized panes and
        // disabled native tabs; none can leave a hidden bar expanded.
        probe_hit = 7;
        assert(!update_native_tab_drag(title, 1, 55, NO));
        probe_hit = 1; probe_accept = NO;
        assert(!update_native_tab_drag(title, 1, 55, NO));
        assert(!first.tabGroup.isTabBarVisible && !native_tab_drag_preview.attached);
        probe_accept = YES; probe_native_tabs = NO;
        assert(!update_native_tab_drag(title, 1, 55, NO));
        probe_native_tabs = YES;
        assert(!update_native_tab_drag(title, 0, 55, NO));
        assert(!update_native_tab_drag(title, 1, 0, NO));

        // An existing native group's order, not the selected window, chooses
        // the target; source pane and whole-Tab drags use the same native bar.
        first.tabGroup.windows = @[first, second];
        first.tabGroup.tabBarVisible = YES;
        first.contentLayoutRect = NSMakeRect(0, 0, 900, 548);
        NSRect bar = native_tab_bar_rect(first);
        assert(NSEqualRects(bar, NSMakeRect(-900, 648, 900, 24)));
        NSPoint trailing = NSMakePoint(-100, 660);
        assert(update_native_tab_drag(trailing, 2, 66, NO));
        assert(probe_target == 2 && probe_kind == 2 && probe_source == 66);
        assert(native_tab_drag_preview.insertionX == 876);
        assert(([native_tab_drag_preview.titles isEqualToArray:@[@"Terminal 1", @"Terminal 2"]]));
        // Titlebar, native tab bar, and the trailing + area share one drop
        // region. Moving vertically must preserve the same insertion slot.
        for (NSUInteger region = 0; region < 3; region++) {
            CGFloat y = region == 0 ? 649 : region == 1 ? 680 : 699;
            assert(update_native_tab_drag(NSMakePoint(-850, y), 1, 55, NO));
            assert(probe_target == 1 && native_tab_drag_preview.insertionX == 0);
            assert(update_native_tab_drag(NSMakePoint(-100, y), 2, 66, NO));
            assert(probe_target == 2 && native_tab_drag_preview.insertionX == 876);
            assert(update_native_tab_drag(NSMakePoint(-1, y), 1, 55, NO));
            assert(probe_target == 2 && native_tab_drag_preview.insertionX == 876);
        }
        assert(!update_native_tab_drag(NSMakePoint(-850, 647), 1, 55, NO));
        assert(!native_tab_drag_preview.attached && first.tabGroup.isTabBarVisible);
        assert(!update_native_tab_drag(NSMakePoint(-901, 680), 1, 55, NO));
        assert(update_native_tab_drag(NSMakePoint(-100, 690), 2, 66, NO));
        assert(update_native_tab_drag(NSMakePoint(-100, 690), 2, 66, YES));
        assert(probe_commits == 1 && !probe_commit_before);
        assert(probe_reorders == 1 && probe_reorder_target == second && probe_reorder_moved == moved && !probe_before);
        assert(first.tabGroup.isTabBarVisible && first.tabbingMode == NSWindowTabbingModeDisallowed);
        assert(!native_tab_drag_preview.attached);
        assert(update_native_tab_drag(NSMakePoint(-850, 690), 1, 55, YES));
        assert(probe_commits == 2 && probe_commit_before && probe_before);
        assert(probe_reorder_target == first);

        // The central native tab body is a spring-loaded selection target,
        // not an insertion slot. Timers run in event-tracking mode while the
        // pointer stays still; the Boss boundary alone selects a live target.
        clear_native_tab_drag();
        second.tabGroup = first.tabGroup;
        first.tabGroup.selectedWindow = second;
        probe_app.orderedWindows = @[second, first]; probe_hit = 2;
        NSPoint first_center = NSMakePoint(-681, 660), second_center = NSMakePoint(-243, 660);
        NSUInteger commits_before_hover = probe_commits, reorders_before_hover = probe_reorders;
        assert(move_native_drag(first_center, 1, 55, NO));
        assert(pending_tracking_timers() == 1 && probe_activations == 0);
        assert(native_tab_drag_preview.hoverIndex == 0);
        ProbeTimer *dwell = [ProbeRunLoop mainRunLoop].timers.lastObject;
        assert([dwell.modes containsObject:NSRunLoopCommonModes]);
        assert([dwell.modes containsObject:NSEventTrackingRunLoopMode]);
        advance_tracking_clock(0.599);
        assert(probe_activations == 0 && first.tabGroup.selectedWindow == second);
        // Repeated motion over one target does not restart the dwell.
        assert(move_native_drag(NSMakePoint(-680, 660), 1, 55, NO));
        advance_tracking_clock(0.001);
        assert(probe_activations == 1 && first.tabGroup.selectedWindow == first);
        assert(pending_tracking_timers() == 0);
        assert(native_tab_drag_preview.activeIndex == 0 && native_tab_drag_preview.hoverIndex == 0);
        assert(probe_commits == commits_before_hover && probe_reorders == reorders_before_hover);
        advance_tracking_clock(2);
        assert(probe_activations == 1); // No repeated activation while stationary.
        assert(!move_native_drag(content, 1, 55, NO));
        assert(first.tabGroup.selectedWindow == first && pending_tracking_timers() == 0);
        assert(!native_tab_drag_preview.attached); // Content directional drop owns the next preview.

        // Before/after edges, the titlebar above a tab, and the trailing +
        // region retain native insertion. None arm selection timers.
        for (NSUInteger region = 0; region < 4; region++) {
            assert(move_native_drag(first_center, 1, 55, NO));
            assert(pending_tracking_timers() == 1);
            NSUInteger checks_before_edge = probe_hover_checks;
            NSPoint edge = region == 0 ? NSMakePoint(-850, 660) : region == 1 ? NSMakePoint(-490, 660) :
                region == 2 ? NSMakePoint(-681, 690) : NSMakePoint(-1, 660);
            assert(move_native_drag(edge, 1, 55, NO));
            assert(native_tab_drag_preview.hoverIndex == NSNotFound);
            assert(pending_tracking_timers() == 0);
            assert(probe_hover_checks == checks_before_edge);
            advance_tracking_clock(0.7);
            assert(probe_activations == 1);
        }
        clear_native_tab_drag();

        // Changing native targets restarts the complete dwell, not just the
        // unspent portion of the previous target's timer.
        probe_reject_target = 99;
        first.tabGroup.selectedWindow = first;
        assert(move_native_drag(first_center, 1, 55, NO));
        advance_tracking_clock(0.4);
        assert(move_native_drag(second_center, 1, 55, NO));
        assert(pending_tracking_timers() == 1);
        advance_tracking_clock(0.3);
        assert(probe_activations == 1 && first.tabGroup.selectedWindow == first);
        advance_tracking_clock(0.301);
        assert(probe_activations == 2 && first.tabGroup.selectedWindow == second);
        clear_native_tab_drag();

        // Native tab button frames, when AppKit exposes them, place the hover
        // mask exactly and select the tab actually under the pointer instead
        // of dividing the bar into equal cells. The first frame is narrow so
        // the pointer's x falls in the other cell under equal division.
        probe_tab_frames = @[[NSValue valueWithRect:NSMakeRect(-898, 650, 98, 20)],
                             [NSValue valueWithRect:NSMakeRect(-790, 650, 780, 20)]];
        first.tabGroup.windows = @[first, second];
        first.tabGroup.tabBarVisible = YES;
        second.tabGroup.tabBarVisible = YES;
        first.tabGroup.selectedWindow = second;
        probe_hit = 2;
        assert(move_native_drag(NSMakePoint(-600, 660), 1, 55, NO));
        assert(native_tab_drag_preview.hoverIndex == 1);
        assert(NSEqualRects(native_tab_drag_preview.hoverRect, NSMakeRect(108, 0, 780, 20)));
        clear_native_tab_drag();
        probe_tab_frames = nil;

        // Only a one-pane whole Tab can spring-load another destination. A
        // multi-pane Tab and any target the Boss boundary rejects are strict
        // no-ops; the source's own tab can be re-selected (covered in the
        // Python hover tests).
        probe_reject_target = 2;
        assert(!move_native_drag(first_center, 2, 77, NO));
        assert(pending_tracking_timers() == 0);
        advance_tracking_clock(0.7);
        assert(probe_activations == 2);
        assert(!move_native_drag(second_center, 1, 55, NO));
        assert(pending_tracking_timers() == 0);
        advance_tracking_clock(0.7);
        assert(probe_activations == 2);
        assert(move_native_drag(first_center, 2, 66, NO));
        advance_tracking_clock(0.601);
        assert(probe_activations == 3 && first.tabGroup.selectedWindow == first);
        clear_native_tab_drag();

        // Removal is revalidated at fire time, not merely when motion last
        // established the target. A stale timer cannot select either object.
        first.tabGroup.selectedWindow = second;
        assert(move_native_drag(first_center, 1, 55, NO));
        first.alive = NO;
        advance_tracking_clock(0.601);
        assert(probe_activations == 3 && first.tabGroup.selectedWindow == second);
        assert(pending_tracking_timers() == 0);
        clear_native_tab_drag(); first.alive = YES;
        assert(move_native_drag(first_center, 1, 55, NO));
        probe_source_alive = NO;
        advance_tracking_clock(0.601);
        assert(probe_activations == 3 && first.tabGroup.selectedWindow == second);
        assert(pending_tracking_timers() == 0);
        clear_native_tab_drag(); probe_source_alive = YES;

        // Leaving the bar or cancelling before expiry invalidates a pending
        // timer. Native cleanup never restores focus selected by a prior dwell.
        assert(move_native_drag(first_center, 1, 55, NO));
        advance_tracking_clock(0.3);
        assert(!move_native_drag(content, 1, 55, NO));
        assert(pending_tracking_timers() == 0);
        advance_tracking_clock(0.4);
        assert(probe_activations == 3 && first.tabGroup.selectedWindow == second);
        assert(move_native_drag(first_center, 1, 55, NO));
        advance_tracking_clock(0.3);
        [second kittyClearPaneTabDrag];
        assert(pending_tracking_timers() == 0 && !native_tab_drag_preview.attached);
        advance_tracking_clock(0.4);
        assert(probe_activations == 3 && first.tabGroup.selectedWindow == second);
        assert(move_native_drag(first_center, 1, 55, NO));
        assert(move_native_drag(first_center, 1, 55, YES)); // Consumed no-op, never detached.
        advance_tracking_clock(0.7);
        assert(probe_activations == 3 && pending_tracking_timers() == 0);
        assert(probe_commits == commits_before_hover && probe_reorders == reorders_before_hover);
        // A stationary timer also checks the current pointer, even if leaving
        // the bar did not deliver another source drag update in the meantime.
        assert(move_native_drag(first_center, 1, 55, NO));
        probe_pointer = content;
        advance_tracking_clock(0.601);
        assert(probe_activations == 3 && pending_tracking_timers() == 0);
        assert(!native_tab_drag_preview.attached);
        clear_native_tab_drag(); probe_hit = 1;

        // Skip process-local helper panels and drag images, but not foreign
        // windows; transitioning to another OS window clears transient UI.
        ProbeWindow *destination = window_at(3, NSMakeRect(100, -500, 500, 400), NO);
        destination.tabGroup.windows = @[destination];
        probe_app.orderedWindows = @[destination, first];
        assert(update_native_tab_drag(NSMakePoint(-850, 660), 1, 55, NO));
        probe_hit = 3;
        assert(update_native_tab_drag(NSMakePoint(150, -140), 1, 55, NO));
        assert(probe_target == 3 && first.tabGroup.isTabBarVisible);
        assert(destination.tabGroup.isTabBarVisible);
        [destination kittyClearPaneTabDrag];
        assert(!destination.tabGroup.isTabBarVisible);
        ProbeWindow *panel = window_at(0, first.frame, YES); panel.windowNumber = 7;
        probe_app.orderedWindows = @[panel, first]; probe_hit = 7;
        assert(update_native_tab_drag(NSMakePoint(-850, 660), 1, 55, NO));
        clear_native_tab_drag();
        probe_hit = 8; // A process-owned drag image not in NSApp.windows.
        assert(update_native_tab_drag(NSMakePoint(-850, 660), 1, 55, NO));
        clear_native_tab_drag();
        probe_hit = 9; // Unknown window owned by a different application.
        assert(!update_native_tab_drag(NSMakePoint(-850, 660), 1, 55, NO));

        // Both insertion halves, exact endpoints, tiny bars, empty groups,
        // and the native + button are deterministic geometry boundaries.
        NSUInteger index; BOOL before; CGFloat x;
        assert(native_tab_drop_slot(NSMakePoint(-800, 660), bar, 2, &index, &before, &x));
        assert(index == 0 && before && x == 0);
        assert(native_tab_drop_slot(NSMakePoint(-490, 660), bar, 2, &index, &before, &x));
        assert(index == 0 && !before && x == 438);
        assert(native_tab_drop_slot(NSMakePoint(-450, 660), bar, 2, &index, &before, &x));
        assert(index == 1 && before && x == 438);
        assert(!native_tab_drop_slot(NSMakePoint(-24, 660), bar, 2, &index, &before, &x));
        assert(!native_tab_drop_slot(NSMakePoint(-901, 660), bar, 2, &index, &before, &x));
        assert(!native_tab_drop_slot(title, bar, 0, &index, &before, &x));
        assert(!native_tab_drop_slot(NSZeroPoint, NSMakeRect(0, 0, 10, 24), 1, &index, &before, &x));
        assert(!native_tab_drop_slot(NSMakePoint(-800, 685), bar, 2, &index, &before, &x));
        // Paint the entire production tab bar into a bitmap, never a window.
        NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL pixelsWide:600 pixelsHigh:28 bitsPerSample:8
            samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace
            bytesPerRow:0 bitsPerPixel:0] autorelease];
        NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
        ProbePainter *painter = [[[ProbePainter alloc] init] autorelease];
        painter.titles = @[@"Backend", @"Logs"];
        painter.incomingTitle = @"Agent task";
        painter.activeIndex = 0;
        painter.hoverIndex = NSNotFound;
        painter.bounds = NSMakeRect(0, 0, 600, 28);
        painter.barHeight = 28;
        for (NSUInteger mode = 0; mode < 5; mode++) {
            BOOL hovering = mode >= 3;
            painter.hoverIndex = hovering ? mode - 3 : NSNotFound;
            painter.insertionX = (hovering ? 0 : mode) * 572.0 / painter.titles.count;
            [NSGraphicsContext saveGraphicsState];
            [NSGraphicsContext setCurrentContext:context];
            [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
            [painter drawRect:painter.bounds];
            [NSGraphicsContext restoreGraphicsState];
            if (!hovering) {
                // Insertion paints an opaque strip with titles and a dashed
                // incoming placeholder across the whole bar.
                for (NSInteger x = 0; x < 600; x++)
                    assert([bitmap colorAtX:x y:0].alphaComponent > 0.99);
                for (NSUInteger tile = 0; tile < 3; tile++) {
                    BOOL text_pixels = NO;
                    NSInteger center = (NSInteger)((tile + 0.5) * 572.0 / 3);
                    NSColor *fill = [bitmap colorAtX:center y:3];
                    for (NSInteger x = center - 30; x < center + 30 && !text_pixels; x++)
                        for (NSInteger y = 7; y < 21; y++)
                            if (![[bitmap colorAtX:x y:y] isEqual:fill]) { text_pixels = YES; break; }
                    assert(text_pixels);
                }
            } else {
                // Hover replaces the hovered tab's label with the hint using
                // the tab's own foreground/background colours.
                NSInteger center = (NSInteger)((mode - 3 + 0.5) * 572.0 / 2);
                assert([bitmap colorAtX:center y:14].alphaComponent > 0.5);
                assert([bitmap colorAtX:590 y:14].alphaComponent < 0.05);
            }
        }
        // Hover paints no overlay, so incoming title, insertion position and
        // tab titles cannot alter any bar pixels.
        painter.activeIndex = NSNotFound;
        painter.hoverIndex = 0;
        painter.incomingTitle = @"Incoming title must not be painted";
        painter.insertionX = 0;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        NSData *hover_pixels = [NSData dataWithBytes:bitmap.bitmapData length:bitmap.bytesPerRow * bitmap.pixelsHigh];
        painter.incomingTitle = @""; painter.insertionX = 572;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        assert([hover_pixels isEqualToData:[NSData dataWithBytes:bitmap.bitmapData length:bitmap.bytesPerRow * bitmap.pixelsHigh]]);
        painter.titles = @[@"Different", @"Names"];
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        assert([hover_pixels isEqualToData:[NSData dataWithBytes:bitmap.bitmapData length:bitmap.bytesPerRow * bitmap.pixelsHigh]]);
        painter.titles = @[@"Backend", @"Logs"];
        painter.hoverIndex = 1;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        assert(![hover_pixels isEqualToData:[NSData dataWithBytes:bitmap.bitmapData length:bitmap.bytesPerRow * bitmap.pixelsHigh]]);
        NSData *hover_png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        assert([hover_png writeToFile:@"build/native-tab-hover.png" atomically:YES]);
        // Insertion and hover-to-switch are different actions and must not
        // share a fill style: the placeholder uses a light tile, the switch
        // target uses a stronger accent fill with a selection bar.
        painter.incomingTitle = @"Agent task";
        painter.insertionX = 0;
        painter.hoverIndex = NSNotFound;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        NSColor *placeholder_fill = [bitmap colorAtX:95 y:14];
        painter.hoverIndex = 0;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        NSColor *switch_fill = [bitmap colorAtX:143 y:14];
        assert(![placeholder_fill isEqual:switch_fill]);
        // A supplied native frame paints the hint exactly on that tab.
        painter.hoverRect = NSMakeRect(300, 6, 200, 16);
        painter.hoverIndex = 0;
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        assert([bitmap colorAtX:400 y:14].alphaComponent > 0.5);
        assert([bitmap colorAtX:100 y:14].alphaComponent < 0.05);
        painter.hoverRect = NSZeroRect;
        painter.hoverIndex = NSNotFound;
        // Empty titles fall back to New Tab; long Unicode titles clip without
        // drawing over the trailing native new-tab button, even at tiny widths.
        painter.incomingTitle = @"";
        painter.titles = @[@"Very long terminal title 界界界界界界界界", @"Logs"];
        for (NSInteger width = 1; width <= 600; width += 37) {
            painter.bounds = NSMakeRect(0, 0, width, 28);
            [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
            [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        }
        // Hovering a tab reserves a transparent strip below the bar and draws a
        // floating hint there: exactly one half is the fully painted bar, the
        // other contains capsule pixels plus transparent area.
        NSBitmapImageRep *hint_bitmap = [[[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL pixelsWide:600 pixelsHigh:74 bitsPerSample:8
            samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace
            bytesPerRow:0 bitsPerPixel:0] autorelease];
        NSGraphicsContext *hint_context = [NSGraphicsContext graphicsContextWithBitmapImageRep:hint_bitmap];
        painter.titles = @[@"Backend", @"Logs"];
        painter.activeIndex = NSNotFound;
        painter.hoverIndex = 0;
        painter.bounds = NSMakeRect(0, 0, 600, 74);
        painter.barHeight = 28;
        memset(hint_bitmap.bitmapData, 0, hint_bitmap.bytesPerRow * hint_bitmap.pixelsHigh);
        [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:hint_context];
        [[NSColor clearColor] setFill]; NSRectFill(painter.bounds);
        [painter drawRect:painter.bounds]; [NSGraphicsContext restoreGraphicsState];
        BOOL hint_opaque = NO, hint_clear = NO;
        for (NSInteger x = 0; x < 600; x++)
            for (NSInteger y = 0; y < 74; y++) {
                CGFloat alpha = [hint_bitmap colorAtX:x y:y].alphaComponent;
                if (alpha > 0.9) hint_opaque = YES;
                else if (alpha < 0.05) hint_clear = YES;
            }
        // Hover paints the hint directly on the tab and leaves the area below
        // the bar untouched.
        assert(hint_opaque && hint_clear);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='kitty-native-tab-drop-', dir=root / 'build') as directory:
            source = Path(directory) / 'probe.m'
            executable = Path(directory) / 'probe'
            source.write_text(prelude + painter + production + scenarios)
            result = subprocess.run(
                ['clang', '-x', 'objective-c', '-framework', 'Cocoa', str(source), '-o', str(executable)],
                capture_output=True, text=True, timeout=20,
            )
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
