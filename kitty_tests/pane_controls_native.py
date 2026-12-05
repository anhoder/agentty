#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kitty.constants import is_macos, kitty_base_dir

from .base import BaseTest


def native_probe_source(root: Path) -> str:
    cocoa = (root / 'kitty/cocoa_window.m').read_text()
    start = cocoa.index('static const void *kitty_pane_controls_key =')
    end = cocoa.index('\n@interface KittyAgentsSidebarEntry', start)
    return PRELUDE + cocoa[start:end] + SCENARIOS


PRELUDE = r'''
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>

static void require(BOOL condition, const char *message) {
    if (!condition) { fprintf(stderr, "%s\n", message); exit(1); }
}
static BOOL near(CGFloat a, CGFloat b) { return fabs(a - b) < .001; }
static void require_rect(NSRect a, NSRect b, const char *message) {
    require(near(NSMinX(a), NSMinX(b)) && near(NSMinY(a), NSMinY(b)) &&
        near(NSWidth(a), NSWidth(b)) && near(NSHeight(a), NSHeight(b)), message);
}

@class ProbeWindow;
@interface ProbeView : NSObject
@property NSRect frame;
@property BOOL hidden, flipped;
@property(assign) ProbeView *superview;
@property(assign) ProbeWindow *window;
@property(retain) NSMutableArray *children;
@property(readonly) NSRect bounds;
@property(readonly) NSRect visibleRect;
@property(readonly) BOOL isFlipped;
- (instancetype)initWithFrame:(NSRect)frame;
- (void)addSubview:(ProbeView *)view;
- (void)addSubview:(ProbeView *)view positioned:(NSWindowOrderingMode)order relativeTo:(id)relative;
- (void)removeFromSuperview;
- (NSPoint)convertPoint:(NSPoint)point fromView:(id)view;
@end
@implementation ProbeView
- (instancetype)initWithFrame:(NSRect)frame {
    if ((self = [super init])) { self.frame = frame; self.children = [NSMutableArray array]; }
    return self;
}
- (NSRect)bounds { return NSMakeRect(0, 0, NSWidth(self.frame), NSHeight(self.frame)); }
- (BOOL)isFlipped { return self.flipped; }
- (NSRect)visibleRect { return self.bounds; }
- (void)addSubview:(ProbeView *)view {
    require(!view.superview, "button attached more than once");
    [self.children addObject:view]; view.superview = self; view.window = self.window;
}
- (void)addSubview:(ProbeView *)view positioned:(NSWindowOrderingMode)order relativeTo:(id)relative {
    require(order == NSWindowAbove && !relative, "controls not above terminal"); [self addSubview:view];
}
- (void)removeFromSuperview {
    [[self retain] autorelease]; [self.superview.children removeObjectIdenticalTo:self];
    self.superview = nil; self.window = nil;
}
- (NSPoint)convertPoint:(NSPoint)point fromView:(id)view {
    (void)view; return NSMakePoint(point.x - NSMinX(self.frame), point.y - NSMinY(self.frame));
}
- (void)dealloc { [_children release]; [super dealloc]; }
@end
@interface ProbeColor : NSObject
+ (instancetype)labelColor;
+ (instancetype)secondaryLabelColor;
+ (instancetype)tertiaryLabelColor;
- (instancetype)colorWithAlphaComponent:(CGFloat)alpha;
- (void)setFill;
@end
@implementation ProbeColor
+ (instancetype)labelColor {
    static ProbeColor *color; if (!color) color = [[self alloc] init]; return color;
}
+ (instancetype)secondaryLabelColor {
    static ProbeColor *color; if (!color) color = [[self alloc] init]; return color;
}
+ (instancetype)tertiaryLabelColor {
    static ProbeColor *color; if (!color) color = [[self alloc] init]; return color;
}
- (instancetype)colorWithAlphaComponent:(CGFloat)alpha { (void)alpha; return self; }
- (void)setFill {}
@end

@interface ProbeBezierPath : NSObject
+ (instancetype)bezierPathWithRoundedRect:(NSRect)rect xRadius:(CGFloat)x yRadius:(CGFloat)y;
- (void)fill;
@end
@implementation ProbeBezierPath
+ (instancetype)bezierPathWithRoundedRect:(NSRect)rect xRadius:(CGFloat)x yRadius:(CGFloat)y {
    (void)rect; (void)x; (void)y; return [[[self alloc] init] autorelease];
}
- (void)fill {}
@end

@interface ProbeAppearance : NSObject
@property(copy) NSString *name;
+ (instancetype)appearanceNamed:(NSString *)name;
@end
@implementation ProbeAppearance
+ (instancetype)appearanceNamed:(NSString *)name {
    ProbeAppearance *appearance = [[[self alloc] init] autorelease];
    appearance.name = name;
    return appearance;
}
- (void)dealloc { [_name release]; [super dealloc]; }
@end

@interface ProbeSymbolConfiguration : NSObject
@property CGFloat pointSize;
@property NSFontWeight weight;
@property NSImageSymbolScale scale;
+ (instancetype)configurationWithPointSize:(CGFloat)size weight:(NSFontWeight)weight scale:(NSImageSymbolScale)scale;
@end
@implementation ProbeSymbolConfiguration
+ (instancetype)configurationWithPointSize:(CGFloat)size weight:(NSFontWeight)weight scale:(NSImageSymbolScale)scale {
    ProbeSymbolConfiguration *config = [[[self alloc] init] autorelease];
    config.pointSize = size; config.weight = weight; config.scale = scale; return config;
}
@end

@interface ProbeImage : NSObject
@property(copy) NSString *symbol;
@property BOOL template;
@property(retain) ProbeSymbolConfiguration *symbolConfiguration;
- (instancetype)imageWithSymbolConfiguration:(ProbeSymbolConfiguration *)configuration;
+ (instancetype)imageWithSystemSymbolName:(NSString *)name accessibilityDescription:(NSString *)description;
+ (instancetype)imageNamed:(NSString *)name;
@end
@implementation ProbeImage
+ (instancetype)imageWithSystemSymbolName:(NSString *)name accessibilityDescription:(NSString *)description {
    (void)description;
    ProbeImage *image = [[[self alloc] init] autorelease]; image.symbol = name; return image;
}
- (void)dealloc { [_symbol release]; [_symbolConfiguration release]; [super dealloc]; }
- (instancetype)imageWithSymbolConfiguration:(ProbeSymbolConfiguration *)configuration {
    self.symbolConfiguration = configuration; return self;
}
+ (instancetype)imageNamed:(NSString *)name {
    return [self imageWithSystemSymbolName:name accessibilityDescription:nil];
}
@end

@interface ProbeButton : ProbeView
@property(retain) ProbeImage *image;
@property NSCellImagePosition imagePosition;
@property NSImageScaling imageScaling;
@property NSControlSize controlSize;
@property(copy) NSString *title, *toolTip, *accessibilityLabel, *accessibilityHelp;
@property NSBezelStyle bezelStyle;
@property NSButtonType buttonType;
@property BOOL bordered, enabled;
@property(assign) id target;
@property SEL action;
@property BOOL showsBorderOnlyWhileMouseInside, highlighted, needsDisplay;
@property NSFocusRingType focusRingType;
@property CGFloat alphaValue;
@property(retain) ProbeColor *contentTintColor;
@property(retain) ProbeAppearance *appearance;
- (void)mouseDown:(id)event;
- (BOOL)acceptsFirstResponder;
- (BOOL)acceptsFirstMouse:(id)event;
- (void)highlight:(BOOL)highlighted;
- (void)updateTrackingAreas;
- (void)resetCursorRects;
- (void)addTrackingArea:(id)area;
- (void)removeTrackingArea:(id)area;
- (void)addCursorRect:(NSRect)rect cursor:(id)cursor;
@end
static void track_native_button(ProbeButton *button, id event);
@implementation ProbeButton
- (instancetype)initWithFrame:(NSRect)frame {
    if ((self = [super initWithFrame:frame])) { self.title = @""; self.enabled = YES; }
    return self;
}
- (void)mouseDown:(id)event {
    track_native_button(self, event);
}
- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)acceptsFirstMouse:(id)event { (void)event; return NO; }
- (void)dealloc {
    [_title release]; [_toolTip release]; [_accessibilityLabel release]; [_accessibilityHelp release]; [_image release]; [_appearance release]; [super dealloc];
}

- (void)highlight:(BOOL)highlighted { self.highlighted = highlighted; }
- (void)updateTrackingAreas {}
- (void)resetCursorRects {}
- (void)addTrackingArea:(id)area { (void)area; }
- (void)removeTrackingArea:(id)area { (void)area; }
- (void)addCursorRect:(NSRect)rect cursor:(id)cursor { (void)rect; (void)cursor; }
@end
@interface ProbeButtonCell : NSObject
@property BOOL enabled, highlighted;
@end
@implementation ProbeButtonCell
@end

@interface ProbeEvent : NSObject
@property NSEventType type;
@property NSPoint locationInWindow;
@property(assign) id trackingArea;
@end
@implementation ProbeEvent
@end

static unsigned event_reads;
@interface ProbeWindow : NSObject
@property(retain) ProbeView *contentView;
@property CGFloat backingScaleFactor;
@property(retain) NSMutableArray<ProbeEvent *> *events;
- (ProbeEvent *)nextEventMatchingMask:(NSEventMask)mask;
- (ProbeEvent *)nextEventMatchingMask:(NSEventMask)mask untilDate:(NSDate *)date inMode:(NSString *)mode dequeue:(BOOL)dequeue;
- (void)invalidateCursorRectsForView:(id)view;
@end
@implementation ProbeWindow
- (ProbeEvent *)nextEventMatchingMask:(NSEventMask)mask {
    return [self nextEventMatchingMask:mask untilDate:nil inMode:nil dequeue:YES];
}
- (ProbeEvent *)nextEventMatchingMask:(NSEventMask)mask untilDate:(NSDate *)date inMode:(NSString *)mode dequeue:(BOOL)dequeue {
    (void)date; (void)mode;
    require(mask == (NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp), "control captured unrelated input");
    require(dequeue, "mouse tracking failed to consume events"); event_reads++;
    for (ProbeEvent *event in [[self.events copy] autorelease]) {
        if (mask & (1ULL << event.type)) {
            [[event retain] autorelease]; [self.events removeObjectIdenticalTo:event]; return event;
        }
    }
    require(NO, "control waited after mouse release"); return nil;
}
- (void)invalidateCursorRectsForView:(id)view { (void)view; }
- (void)dealloc { [_contentView release]; [_events release]; [super dealloc]; }
@end

// All native hosts, controls, symbols, and event sources are NSObject mocks.
// Unexpected application/window/control/defaults entrypoints abort rather than
// opening a GUI or consulting the user's persistent preferences.
static id forbidden_alloc(id self, SEL cmd, NSZone *zone) { (void)self; (void)cmd; (void)zone; abort(); }
static id forbidden_singleton(id self, SEL cmd) { (void)self; (void)cmd; abort(); }

static void track_native_button(ProbeButton *button, id event) {
    (void)event;
    require(!button.hidden && button.enabled, "inactive native button received input");
    ProbeEvent *up = [button.window nextEventMatchingMask:NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp];
    while (up.type != NSEventTypeLeftMouseUp)
        up = [button.window nextEventMatchingMask:NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp];
    if (NSPointInRect([button convertPoint:up.locationInWindow fromView:nil], button.bounds))
        [button.target performSelector:button.action withObject:button];
}

@interface ProbeCursor : NSObject
+ (instancetype)openHandCursor;
+ (instancetype)closedHandCursor;
+ (instancetype)arrowCursor;
- (void)set;
@end
@implementation ProbeCursor
+ (instancetype)openHandCursor { return [[[self alloc] init] autorelease]; }
+ (instancetype)closedHandCursor { return [self openHandCursor]; }
+ (instancetype)arrowCursor { return [self openHandCursor]; }
- (void)set {}
@end

@interface ProbeTrackingArea : NSObject
- (instancetype)initWithRect:(NSRect)rect options:(NSTrackingAreaOptions)options owner:(id)owner userInfo:(id)info;
@end
@implementation ProbeTrackingArea
- (instancetype)initWithRect:(NSRect)rect options:(NSTrackingAreaOptions)options owner:(id)owner userInfo:(id)info {
    (void)rect; (void)options; (void)owner; (void)info; return [super init];
}
@end
static void forbid_class_method(Class cls, SEL selector, IMP method, const char *types) {
    Class meta = object_getClass(cls);
    class_addMethod(meta, selector, method, types);
    class_replaceMethod(meta, selector, method, types);
}
static void isolate_native_boundaries(void) {
    for (Class cls in @[NSApplication.class, NSWindow.class, NSButton.class, NSView.class])
        forbid_class_method(cls, @selector(allocWithZone:), (IMP)forbidden_alloc, "@@:^v");
    forbid_class_method(NSApplication.class, @selector(sharedApplication), (IMP)forbidden_singleton, "@@:");
    forbid_class_method(NSUserDefaults.class, @selector(standardUserDefaults), (IMP)forbidden_singleton, "@@:");
}

typedef uint64_t id_type;
typedef struct { unsigned left, top, right, bottom; } WindowGeometry;
typedef struct {
    id_type id;
    bool visible, pane_controls_visible;
    struct { WindowGeometry geometry; void *screen; } render_data;
} Window;
typedef struct { unsigned num_windows; Window *windows; } Tab;
typedef struct {
    id_type id; void *handle;
    unsigned active_tab, num_tabs;
    Tab *tabs;
    struct { bool active; } pane_animation;
} OSWindow;
static OSWindow state;
static bool probe_pane_dark;
static bool pane_background_is_dark(const Window *pane) { (void)pane; return probe_pane_dark; }
static OSWindow *os_window_for_id(id_type value) { return value == state.id ? &state : NULL; }
static void *glfwGetCocoaWindow(void *handle) { return handle; }
static unsigned menu_calls, drag_calls, focus_calls;
static id_type menu_os, menu_pane, dragged_pane, focused_pane;
static bool cocoa_show_pane_actions(id_type os, id_type pane) {
    menu_calls++; menu_os = os; menu_pane = pane; return true;
}
typedef int PyGILState_STATE;
static int PyGILState_Ensure(void) { return 0; }
static void PyGILState_Release(int state) { (void)state; }
#define Py_True ((void *)1)
static void probe_boss(const char *name, const char *format, id_type pane, ...) {
    if (strcmp(name, "start_sidebar_window_drag") == 0) {
        require(strcmp(format, "K") == 0, "unexpected drag callback signature");
        drag_calls++; dragged_pane = pane;
    } else if (strcmp(name, "set_active_window") == 0) {
        require(strcmp(format, "KO") == 0, "unexpected focus callback signature");
        va_list args; va_start(args, pane);
        require(va_arg(args, void *) == Py_True, "first click did not activate background native window");
        va_end(args);
        focus_calls++; focused_pane = pane;
    } else require(NO, "button invoked unrelated action or shell launch");
}
#define call_boss(name, format, ...) probe_boss(#name, format, __VA_ARGS__)
static CGFloat probe_drag_threshold = 8;
#define OPT(name) probe_drag_threshold
static NSMutableDictionary *search_overlays;
static NSMutableDictionary *search_overlays_for_window(ProbeWindow *window) { (void)window; return search_overlays; }
#define NSView ProbeView
#define NSButton ProbeButton
#define NSButtonCell ProbeButtonCell
#define NSBezierPath ProbeBezierPath
#define NSWindow ProbeWindow
#define NSImage ProbeImage
#define NSImageSymbolConfiguration ProbeSymbolConfiguration
#define NSColor ProbeColor
#define NSAppearance ProbeAppearance
#define NSEvent ProbeEvent
#define KittySearchOverlay ProbeView
#define NSCursor ProbeCursor
#define NSTrackingArea ProbeTrackingArea
'''


SCENARIOS = r'''
static ProbeWindow *make_host(CGFloat scale, BOOL flipped) {
    ProbeWindow *host = [[[ProbeWindow alloc] init] autorelease];
    host.backingScaleFactor = scale;
    host.contentView = [[[ProbeView alloc] initWithFrame:NSMakeRect(0, 0, 600, 400)] autorelease];
    host.contentView.window = host; host.contentView.flipped = flipped;
    host.events = [NSMutableArray array];
    return host;
}
static Window make_pane(id_type value, unsigned left, unsigned top, unsigned right, unsigned bottom) {
    return (Window){.id=value, .visible=true, .pane_controls_visible=true,
        .render_data={.geometry={left, top, right, bottom}, .screen=(void *)1}};
}
static void setup(ProbeWindow *host, Tab *tabs, unsigned count) {
    state = (OSWindow){.id=71, .handle=host, .num_tabs=count, .tabs=tabs};
    search_overlays = [NSMutableDictionary dictionary];
    cocoa_update_pane_controls(&state);
}
static NSMutableDictionary<NSNumber *, KittyPaneControls *> *controls(ProbeWindow *host) {
    return objc_getAssociatedObject(host, kitty_pane_controls_key);
}
static void require_image_only(KittyPaneControlButton *button, BOOL drag) {
    require(button.title.length == 0 && button.imagePosition == NSImageOnly, "pane title was displayed");
    require(button.image != nil && button.imageScaling == NSImageScaleProportionallyDown, "pane symbol missing or stretched");
    require(button.bordered && !button.showsBorderOnlyWhileMouseInside, "pane buttons cannot draw a hover-only bezel");
    require(button.bezelStyle == NSBezelStyleSmallSquare, "pane buttons lost native metrics");
    require([KittyPaneControlButton cellClass] == [KittyPaneControlButtonCell class], "pane buttons lost their borderless hover bezel");
    require([button.contentTintColor isEqual:NSColor.tertiaryLabelColor], "pane icons lost the quiet resting tint");
    require(![button.contentTintColor isEqual:NSColor.secondaryLabelColor], "pane icons are not dimmer than secondary text");
    if (@available(macOS 11.0, *)) {
        require([button.image.symbol isEqualToString:drag ? @"line.3.horizontal" : @"ellipsis"], "wrong simple native symbol");
        require(near(button.image.symbolConfiguration.pointSize, 14) && button.image.symbolConfiguration.weight == NSFontWeightMedium,
            "pane icons lost readable size or weight");
    }
    require(button.accessibilityLabel.length && button.accessibilityHelp.length && button.toolTip.length,
        "icon-only control lost accessible name or help");
    require(!button.acceptsFirstResponder && !button.canBecomeKeyView && [button acceptsFirstMouse:nil],
        "pane controls stole keyboard focus");
}
static void require_targets_inside(KittyPaneControls *item, NSRect pane) {
    require(NSContainsRect(pane, item.menuButton.frame), "menu hit target outside pane");
    require(item.dragButton.hidden || NSContainsRect(pane, item.dragButton.frame), "drag hit target outside pane");
    require(item.dragButton.hidden || !NSIntersectsRect(item.dragButton.frame, item.menuButton.frame), "hit targets overlap");
}
static void geometry_scenarios(void) {
    for (unsigned flipped = 0; flipped < 2; flipped++) {
        for (unsigned scale = 1; scale <= 2; scale++) {
            @autoreleasepool {
                ProbeWindow *host = make_host(scale, flipped);
                Window panes[] = {make_pane(11, 40 * scale, 30 * scale, 440 * scale, 250 * scale)};
                Tab tab = {.num_windows=1, .windows=panes}; setup(host, &tab, 1);
                KittyPaneControls *item = controls(host)[@11];
                require(item && host.contentView.children.count == 2, "pane acquired extra title row/container");
                require_image_only(item.dragButton, YES); require_image_only(item.menuButton, NO);
                require(item.dragButton.alphaValue == 0 && item.menuButton.alphaValue == 0, "idle pane controls are not hidden");
                [item.menuButton updateTrackingAreas];
                ProbeEvent *approach = [[[ProbeEvent alloc] init] autorelease];
                approach.locationInWindow = NSMakePoint(NSMinX(item.dragButton.frame) - 10, NSMidY(item.menuButton.frame));
                [item.menuButton mouseMoved:approach];
                require(item.menuButton.alphaValue > 0 && item.menuButton.alphaValue < 1, "approaching did not fade in the pane control");
                require(item.dragButton.alphaValue == item.menuButton.alphaValue, "pane controls faded in separately");
                [item.menuButton mouseEntered:nil];
                require([item.menuButton.contentTintColor isEqual:NSColor.labelColor], "hover did not strengthen the pane icon");
                require(item.menuButton.alphaValue == 1 && item.dragButton.alphaValue == 1, "hover did not fully reveal both pane controls");
                [item.menuButton mouseExited:nil];
                require([item.menuButton.contentTintColor isEqual:NSColor.tertiaryLabelColor], "exiting hover kept the pane icon emphasized");
                require(item.menuButton.alphaValue == 0 && item.dragButton.alphaValue == 0, "leaving the control did not hide the pair");
                probe_pane_dark = true; cocoa_update_pane_controls(&state);
                require(item.menuButton.darkContent && item.dragButton.darkContent, "dark pane did not switch controls to dark chrome");
                require([item.menuButton.appearance.name isEqualToString:NSAppearanceNameDarkAqua], "dark pane kept light control appearance");
                require([item.menuButton.contentTintColor isEqual:NSColor.tertiaryLabelColor], "dark chrome lost the quiet resting tint");
                probe_pane_dark = false; cocoa_update_pane_controls(&state);
                require(!item.menuButton.darkContent && [item.menuButton.appearance.name isEqualToString:NSAppearanceNameAqua], "light pane kept dark control appearance");
                require(item.dragButton.superview == host.contentView && item.menuButton.superview == host.contentView,
                    "buttons are not the only terminal overlay hit targets");
                CGFloat y = flipped ? 34 : 344;
                require_rect(item.dragButton.frame, NSMakeRect(388, y, 22, 22), "drag target lost Retina top-right position");
                require_rect(item.menuButton.frame, NSMakeRect(414, y, 22, 22), "menu target lost Retina top-right position");
                NSRect pane = NSMakeRect(40, flipped ? 30 : 150, 400, 220);
                require_targets_inside(item, pane);
                // The rest of the pane is not covered by any native control.
                NSPoint text = NSMakePoint(100, flipped ? 35 : 350);
                for (ProbeView *view in host.contentView.children)
                    require(!NSPointInRect(text, view.frame), "native controls intercept terminal text selection");
                // A moving split repositions existing native controls without rebuilding them.
                panes[0].render_data.geometry.right -= 40 * scale;
                cocoa_update_pane_controls(&state);
                require(controls(host)[@11] == item && near(NSMinX(item.menuButton.frame), 374), "split resize left stale controls");
                // A visible search overlay moves controls down (or up in unflipped coordinates).
                ProbeView *search = [[[ProbeView alloc] initWithFrame:NSMakeRect(300, flipped ? 30 : 310, 100, 60)] autorelease];
                search_overlays[@11] = search; cocoa_update_pane_controls(&state);
                require(!NSIntersectsRect(search.frame, item.menuButton.frame) && !NSIntersectsRect(search.frame, item.dragButton.frame),
                    "pane controls overlap search input");
                require(near(NSMinY(item.menuButton.frame), flipped ? 94 : 284), "search avoidance used wrong coordinate direction");
                search.hidden = YES; cocoa_update_pane_controls(&state);
                require(near(NSMinY(item.menuButton.frame), y), "hidden search displaced controls");
                objc_setAssociatedObject(host, kitty_pane_controls_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
            }
        }
    }
    // Too-small panes suppress controls, then gain menu first, then drag.
    for (unsigned flipped = 0; flipped < 2; flipped++) {
        for (unsigned width = 0; width <= 80; width++) {
            for (unsigned height = 0; height <= 35; height++) {
                NSRect pane = NSMakeRect(7, 13, width, height), drag, menu;
                BOOL shown = pane_control_frames(pane, flipped, NSZeroRect, &drag, &menu);
                require(shown == (width >= 30 && height >= 30), "tiny pane exposes unreachable control");
                if (!shown) { require(NSIsEmptyRect(drag) && NSIsEmptyRect(menu), "hidden controls retain hit targets"); continue; }
                require(NSContainsRect(pane, menu), "tiny menu target escaped pane");
                require(NSIsEmptyRect(drag) == (width < 56), "narrow pane did not prioritize menu");
                if (!NSIsEmptyRect(drag)) require(NSContainsRect(pane, drag), "tiny drag target escaped pane");
            }
        }
    }
    NSRect drag, menu;
    require(!pane_control_frames(NSMakeRect(0, 0, 100, 40), YES, NSMakeRect(0, 0, 100, 35), &drag, &menu),
        "controls collided with search in tiny pane");
    // Out-of-bounds rendered geometry is clipped to native content, not the screen.
    ProbeWindow *host = make_host(1, NO);
    Window pane = make_pane(19, 550, 0, 750, 500); Tab tab = {.num_windows=1, .windows=&pane};
    setup(host, &tab, 1);
    require_targets_inside(controls(host)[@19], host.contentView.bounds);
    objc_setAssociatedObject(host, kitty_pane_controls_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}

static void lifetime_scenarios(void) {
    ProbeWindow *host = make_host(1, NO);
    Window first[] = {make_pane(11, 0, 0, 300, 400), make_pane(22, 300, 0, 600, 400)};
    Window second[] = {make_pane(33, 0, 0, 600, 400)};
    Tab tabs[] = {{.num_windows=2, .windows=first}, {.num_windows=1, .windows=second}};
    setup(host, tabs, 2);
    require(controls(host).count == 2 && host.contentView.children.count == 4, "visible split panes missing controls");
    KittyPaneControls *old = [[controls(host)[@11] retain] autorelease];
    state.pane_animation.active = true; cocoa_update_pane_controls(&state);
    require(controls(host).count == 2 && old.dragButton.hidden && old.menuButton.hidden, "animation exposed live controls");
    state.pane_animation.active = false; cocoa_update_pane_controls(&state);
    require(controls(host)[@11] == old && !old.dragButton.hidden && !old.menuButton.hidden, "animation lost or failed to restore controls");
    first[0].visible = false; cocoa_update_pane_controls(&state);
    require(!controls(host)[@11] && !old.dragButton.superview && !old.menuButton.superview,
        "hidden pane left native hit targets");
    first[0].visible = true; cocoa_update_pane_controls(&state);
    first[0].pane_controls_visible = false; cocoa_update_pane_controls(&state);
    require(!controls(host)[@11] && host.contentView.children.count == 2, "disabled pane controls remained attached");
    first[0].pane_controls_visible = true; first[0].render_data.screen = NULL; cocoa_update_pane_controls(&state);
    require(!controls(host)[@11], "pane without terminal screen acquired controls");
    first[0].render_data.screen = (void *)1; cocoa_update_pane_controls(&state);
    old = [[controls(host)[@22] retain] autorelease];
    tabs[0].num_windows = 1; cocoa_update_pane_controls(&state);
    require(!controls(host)[@22] && !old.menuButton.superview, "removed pane left menu in native content");
    // A removal/tab switch during animation remains hidden, then gets cleaned up.
    state.pane_animation.active = true; state.active_tab = 1; cocoa_update_pane_controls(&state);
    require(controls(host)[@11].menuButton.hidden && !controls(host)[@33], "animation created controls for incoming tab");
    state.pane_animation.active = false; cocoa_update_pane_controls(&state);
    require(controls(host).count == 1 && controls(host)[@33] && !controls(host)[@11] && host.contentView.children.count == 2,
        "tab switch retained inactive-pane controls");
    second[0].render_data.geometry.right = 20; cocoa_update_pane_controls(&state);
    require(controls(host).count == 0 && host.contentView.children.count == 0, "shrunk pane retained overflowing controls");
    second[0].render_data.geometry.right = 600; cocoa_update_pane_controls(&state);
    state.active_tab = 2; cocoa_update_pane_controls(&state);
    require(controls(host).count == 0 && host.contentView.children.count == 0, "missing active tab retained controls");
    objc_setAssociatedObject(host, kitty_pane_controls_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}

static ProbeEvent *event(NSEventType type, NSPoint point) {
    ProbeEvent *result = [[[ProbeEvent alloc] init] autorelease]; result.type = type; result.locationInWindow = point; return result;
}
static void queue(ProbeWindow *host, NSEventType type, CGFloat x, CGFloat y) {
    [host.events addObject:event(type, NSMakePoint(x, y))];
}
static void reset_events(ProbeWindow *host) {
    [host.events removeAllObjects]; menu_calls = drag_calls = focus_calls = event_reads = 0;
}
static void event_scenarios(void) {
    for (unsigned scale = 1; scale <= 2; scale++) {
        ProbeWindow *host = make_host(scale, NO);
        Window pane = make_pane(41, 0, 0, 600 * scale, 400 * scale); Tab tab = {.num_windows=1, .windows=&pane};
        setup(host, &tab, 1);
        KittyPaneControls *item = controls(host)[@41];
        KittyPaneControlButton *drag = item.dragButton, *menu = item.menuButton;
        NSPoint start = NSMakePoint(NSMidX(drag.frame), NSMidY(drag.frame));
        ProbeEvent *down = event(NSEventTypeLeftMouseDown, start);
        // Native menu-button tracking is mocked; production configuration and callback dispatch run.
        NSPoint menu_point = NSMakePoint(NSMidX(menu.frame), NSMidY(menu.frame));
        queue(host, NSEventTypeLeftMouseUp, menu_point.x, menu_point.y);
        [menu mouseDown:event(NSEventTypeLeftMouseDown, menu_point)];
        require(menu_calls == 1 && menu_os == 71 && menu_pane == 41 && !drag_calls && !focus_calls, "menu click focused or dragged wrong pane");
        reset_events(host);
        queue(host, NSEventTypeLeftMouseUp, start.x, start.y);
        [drag mouseDown:down];
        require(focus_calls == 1 && focused_pane == 41 && !drag_calls && !menu_calls, "stationary handle click did not focus pane only");
        reset_events(host);
        queue(host, NSEventTypeKeyDown, 0, 0);
        queue(host, NSEventTypeLeftMouseDragged, start.x + 8. / scale, start.y);
        queue(host, NSEventTypeLeftMouseUp, start.x + 8. / scale, start.y);
        [drag mouseDown:down];
        require(!drag_calls && focus_calls == 1 && event_reads == 2, "exact drag threshold started a move");
        require(host.events.count == 1 && host.events[0].type == NSEventTypeKeyDown, "handle consumed terminal keyboard input");
        reset_events(host);
        queue(host, NSEventTypeKeyDown, 0, 0);
        queue(host, NSEventTypeLeftMouseDragged, start.x + 8. / scale + .01, start.y);
        queue(host, NSEventTypeLeftMouseUp, start.x + 30, start.y);
        [drag mouseDown:down];
        require(drag_calls == 1 && dragged_pane == 41 && !focus_calls && !menu_calls && event_reads == 1,
            "threshold drag selected text, focused pane, or invoked wrong drag boundary");
        require(host.events.count == 2 && host.events[0].type == NSEventTypeKeyDown && host.events[1].type == NSEventTypeLeftMouseUp,
            "native drag consumed events owned by subsequent drag session");
        require(!drag.highlighted, "drag handle stayed pressed after handoff");
        reset_events(host);
        queue(host, NSEventTypeLeftMouseDragged, start.x + 5. / scale, start.y + 7. / scale);
        [drag mouseDown:down];
        require(drag_calls == 1 && !focus_calls, "diagonal movement ignored Euclidean threshold");
        reset_events(host);
        queue(host, NSEventTypeLeftMouseUp, NSMinX(drag.frame) - 1, start.y);
        [drag mouseDown:down];
        require(!focus_calls && !drag_calls && !menu_calls, "release outside handle activated pane");
        reset_events(host); probe_drag_threshold = 0;
        queue(host, NSEventTypeLeftMouseDragged, start.x + 100, start.y);
        queue(host, NSEventTypeLeftMouseUp, start.x, start.y);
        [drag mouseDown:down];
        require(!drag_calls && focus_calls == 1, "disabled drag threshold still started native drag");
        probe_drag_threshold = 8; reset_events(host);
        [drag activatePane:nil]; [menu showPaneActions:nil];
        require(focus_calls == 1 && menu_calls == 1 && !drag_calls, "keyboard/accessibility actions started a drag");
        objc_setAssociatedObject(host, kitty_pane_controls_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        reset_events(host);
    }
}
int main(int argc, const char **argv) {
    @autoreleasepool {
        isolate_native_boundaries();
        require(argc == 2, "expected scenario name");
        if (!strcmp(argv[1], "geometry")) geometry_scenarios();
        else if (!strcmp(argv[1], "lifetime")) lifetime_scenarios();
        else if (!strcmp(argv[1], "events")) event_scenarios();
        else require(NO, "unknown scenario");
    }
    return 0;
}
'''


@unittest.skipUnless(is_macos, 'Native pane controls require macOS')
class TestPaneControlsNative(BaseTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not shutil.which('clang'):
            raise unittest.SkipTest('Native pane controls probe requires clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        cls.probe_directory = tempfile.TemporaryDirectory(prefix='kitty-pane-controls-', dir=root / 'build')
        cls.addClassCleanup(cls.probe_directory.cleanup)
        tmp = Path(cls.probe_directory.name)
        source = tmp / 'pane-controls.m'
        cls.executable = tmp / 'pane-controls'
        source.write_text(native_probe_source(root))
        result = subprocess.run(
            ['clang', '-x', 'objective-c', '-Werror', '-Wno-unused-function', '-framework', 'Cocoa',
             str(source), '-o', str(cls.executable)], capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        # Even framework initialization gets a disposable preference root.
        home = tmp / 'home'
        home.mkdir()
        cls.probe_env = dict(os.environ, HOME=str(home), CFFIXED_USER_HOME=str(home), XDG_CONFIG_HOME=str(home))

    def run_probe(self, scenario):
        result = subprocess.run(
            [str(self.executable), scenario], env=self.probe_env, capture_output=True, text=True, timeout=5,
        )
        self.ae(result.returncode, 0, result.stdout + result.stderr)

    def test_native_icon_geometry_retina_and_tiny_panes(self):
        self.run_probe('geometry')

    def test_native_visibility_tab_removal_and_animation(self):
        self.run_probe('lifetime')

    def test_native_menu_click_and_drag_threshold(self):
        self.run_probe('events')
