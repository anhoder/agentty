// Standalone in-memory renderer for the production live command NSView.
// clang -fno-objc-arc -framework Cocoa $(dependencies/darwin-arm64/bin/python3-config --includes) \
//   $(PKG_CONFIG_PATH=dependencies/darwin-arm64/lib/pkgconfig pkg-config --cflags harfbuzz) \
//   gui_tests/command_blocks_native_probe.m $(dependencies/darwin-arm64/bin/python3-config --embed --ldflags) \
//   -o /tmp/command-blocks-native-probe
// /tmp/command-blocks-native-probe /tmp/command-blocks-native
// Does not initialize Python, NSApplication, windows, pasteboards, displayed menus, or persistent preferences.
#include "../kitty/state.h"
#include "../kitty/lineops.h"
#import <Cocoa/Cocoa.h>
#import <objc/runtime.h>
#include <limits.h>

// The production renderer subclasses the search control's non-focusing button.
// Hover effects are deliberately outside this geometry/rendering fixture.
@interface KittySearchButton : NSButton
@end
@implementation KittySearchButton
@end
@interface KittySearchOverlay : NSView
@end
@implementation KittySearchOverlay
@end
@interface ProbeRootView : NSView
@end
@implementation ProbeRootView
- (BOOL)isFlipped { return YES; }
@end
static NSMutableDictionary *search_overlays_for_window(NSWindow *window) { (void)window; return nil; }

GlobalState global_state;
void request_tick_callback(void) {}
void screen_set_command_blocks_enabled(Screen *screen, bool enabled) { screen->command_blocks_enabled = enabled; }
glfwGetCocoaWindow_func glfwGetCocoaWindow_impl;
static Screen fixture_screen;
static Window fixture_pane;
static Tab fixture_tab;
static OSWindow fixture_osw;
static HistoryBuf fixture_history;
static ColorProfile fixture_colors;
static Cursor fixture_cursor;
static unsigned fixture_flags[5];
static int fixture_end = 13;
static unsigned selection_calls;
static unsigned fixture_prompt_blank_rows;
static BOOL fixture_prompt_all_blank;
static BOOL fixture_indexed_prompt_whitespace;
char_type tc_first_char_at_index(const TextCache *cache, char_type index) {
    (void)cache; (void)index; return ' ';
}

static void fixture_init_prompt_line(int row, Line *line) {
    static CPUCell cells[80];
    memset(cells, 0, sizeof(cells));
    BOOL blank = fixture_prompt_all_blank || (row >= 4 - (int)fixture_screen.search_history_added &&
        row < 4 - (int)fixture_screen.search_history_added + (int)fixture_prompt_blank_rows);
    if (blank) {
        cells[0].ch_is_idx = fixture_indexed_prompt_whitespace;
        cells[0].ch_or_idx = fixture_indexed_prompt_whitespace ? 1 : ' ';
    }
    else cells[0].ch_or_idx = '$';
    line->cpu_cells = cells; line->xnum = 80;
}
void linebuf_init_line_at(LineBuf *buffer, index_type row, Line *line) {
    (void)buffer; fixture_init_prompt_line((int)row, line);
}
void historybuf_init_line(HistoryBuf *buffer, index_type row, Line *line) {
    (void)buffer; fixture_init_prompt_line(-((int)row + 1), line);
}

OSWindow *os_window_for_id(id_type ident) { return ident == fixture_osw.id ? &fixture_osw : NULL; }
DynamicColor colorprofile_to_color(const ColorProfile *self, DynamicColor entry, DynamicColor fallback) {
    (void)self; (void)fallback; return entry;
}
static int fixture_shift(Screen *screen) { return (int)screen->search_history_added; }
static int fixture_start(Screen *screen, int index) {
    const int starts[] = {-8, -4, 4, 8};
    return (index == 4 ? fixture_end : starts[index]) - fixture_shift(screen);
}
static int fixture_output(Screen *screen, int index) {
    const int outputs[] = {-7, -3, 5, 9};
    return (index == 4 ? fixture_end + 1 : outputs[index] + (index == 2 ? (int)fixture_prompt_blank_rows : 0)) - fixture_shift(screen);
}
static int fixture_limit(Screen *screen, int index) {
    return index < 4 ? fixture_start(screen, index + 1) : fixture_end + 1 - fixture_shift(screen);
}
static BOOL fixture_hidden(Screen *screen, int row) {
    for (int i = 0; i < 5; ++i)
        if ((fixture_flags[i] & 1) && row >= fixture_output(screen, i) && row < fixture_limit(screen, i)) return YES;
    return NO;
}
static int fixture_projected_top(Screen *screen) {
    int count = 0, requested = 0;
    for (int row = -(int)screen->historybuf->count; row < (int)screen->lines; ++row) if (!fixture_hidden(screen, row)) {
        if (row < -(int)screen->scrolled_by) ++requested;
        ++count;
    }
    int last = MAX(0, count - (int)screen->lines);
    return screen->scrolled_by ? MIN(last, requested) : last;
}
int screen_command_visual_to_row(Screen *screen, int y) {
    BOOL folded = NO;
    for (int i = 0; i < 5; ++i) folded |= (fixture_flags[i] & 1) != 0;
    if (!folded) return y - (int)screen->scrolled_by;
    int wanted = fixture_projected_top(screen) + y, index = 0;
    if (wanted < 0) return (int)screen->lines;
    for (int row = -(int)screen->historybuf->count; row < (int)screen->lines; ++row)
        if (!fixture_hidden(screen, row) && index++ == wanted) return row;
    return (int)screen->lines;
}
int screen_command_row_to_visual(Screen *screen, int row) {
    BOOL folded = NO;
    for (int i = 0; i < 5; ++i) folded |= (fixture_flags[i] & 1) != 0;
    if (!folded) return row + (int)screen->scrolled_by;
    if (fixture_hidden(screen, row)) return -1;
    int index = 0;
    for (int r = -(int)screen->historybuf->count; r < row; ++r) if (!fixture_hidden(screen, r)) ++index;
    return index - fixture_projected_top(screen);
}
bool screen_command_block_at(Screen *screen, int y, int *start, int *output, int *end) {
    const int first_y = pixel_scroll_enabled(screen) && rendered_pixel_scroll_offset_y(screen) > 0 ? -1 : 0;
    if (y < first_y || y >= (int)screen->lines || screen->paused_rendering.expires_at ||
        !screen->command_blocks_enabled || screen->linebuf != screen->main_linebuf || screen->modes.mouse_tracking_mode != NO_TRACKING) return false;
    int row = screen_command_visual_to_row(screen, y);
    if (row < -(int)screen->historybuf->count || row >= (int)screen->lines) return false;
    for (int i = 0; i < 5; ++i) if (fixture_start(screen, i) >= -(int)screen->historybuf->count &&
        row >= fixture_start(screen, i) && row < fixture_limit(screen, i)) {
        *start = fixture_start(screen, i); *output = fixture_output(screen, i); *end = fixture_limit(screen, i); return true;
    }
    // Only the editable prompt itself resolves; native clicks map trailing blanks to the cursor.
    return false;
}
unsigned screen_command_block_flags(Screen *screen, int start) {
    for (int i = 0; i < 5; ++i) if (start == fixture_start(screen, i)) return fixture_flags[i];
    return 0;
}
bool screen_command_block_action(Screen *screen, int y, const char *action) {
    int start, output, end;
    if (!screen_command_block_at(screen, y, &start, &output, &end)) return false;
    for (int i = 0; i < 5; ++i) if (start == fixture_start(screen, i)) {
        if (strcmp(action, "select") == 0) ++selection_calls;
        else if (strcmp(action, "fold") == 0) {
            if (output >= end) return false;
            fixture_flags[i] ^= 1;
        }
        else if (strcmp(action, "bookmark") == 0) fixture_flags[i] ^= 2;
        else if (strcmp(action, "expand") == 0) fixture_flags[i] &= ~1u;
        else return false;
        return true;
    }
    return false;
}
bool screen_command_next_bookmark(Screen *screen, int direction) { (void)screen; (void)direction; return false; }
PyObject *screen_command_block_text(Screen *screen, int start, int end) {
    (void)screen; (void)start; (void)end;
    // Clipboard intentionally never runs in this rendering-only fixture.
    abort();
}
PyObject *screen_command_block_info(Screen *screen, int viewport_y) {
    (void)screen; (void)viewport_y;
    // Info rendering uses NSDictionary fixtures, never a Python interpreter.
    abort();
}
// Focus and the enable toggle are the only exercised Python-call boundaries. Do not start an interpreter.
// Geometry, activation, observer, hit testing, metadata view, and drawing remain production code.
static unsigned focus_calls;
static PyGILState_STATE probe_gil_ensure(void) { return PyGILState_UNLOCKED; }
static void probe_gil_release(PyGILState_STATE state) { (void)state; }
static void probe_call_boss(const char *name) {
    if (strcmp(name, "toggle_command_selection") == 0) {
        fixture_screen.command_blocks_enabled = !fixture_screen.command_blocks_enabled;
        return;
    }
    if (strcmp(name, "switch_focus_to_in_active_tab") != 0) abort();
    ++focus_calls;
}
#undef call_boss
#define call_boss(name, ...) probe_call_boss(#name)
#define PyGILState_Ensure probe_gil_ensure
#define PyGILState_Release probe_gil_release
#include "../kitty/command_blocks_native.h"
#undef PyGILState_Ensure
#undef PyGILState_Release
#undef call_boss

// A terminal-target event without an NSWindow, event queue, or NSApplication.
@interface ProbeEvent : NSObject {
@public
    NSEventType event_type;
    NSEventModifierFlags event_flags;
    NSInteger event_clicks;
    NSPoint event_point;
}
@end
@implementation ProbeEvent
- (NSEventType)type { return event_type; }
- (NSEventModifierFlags)modifierFlags { return event_flags; }
- (NSInteger)clickCount { return event_clicks; }
- (NSInteger)buttonNumber { return 0; }
- (NSPoint)locationInWindow { return event_point; }
- (NSTimeInterval)timestamp { return 1; }
@end

static void observe(KittyCommandBlocks *view, NSEventType type, NSPoint point, NSInteger clicks, NSEventModifierFlags flags) {
    ProbeEvent *event = [[[ProbeEvent alloc] init] autorelease];
    event->event_type = type; event->event_point = point; event->event_clicks = clicks; event->event_flags = flags;
    [view observeTerminalEvent:(NSEvent *)event atPoint:point];
}
static void click(KittyCommandBlocks *view, NSPoint point, NSInteger clicks, NSEventModifierFlags flags) {
    observe(view, NSEventTypeLeftMouseDown, point, clicks, flags);
    observe(view, NSEventTypeLeftMouseUp, point, clicks, flags);
}

static void require_true(BOOL condition, const char *message) {
    if (!condition) { fprintf(stderr, "FAIL: %s\n", message); exit(1); }
}
static id forbidden_application(id self, SEL selector) {
    (void)self; (void)selector; fprintf(stderr, "FAIL: application initialization forbidden\n"); abort();
}

static id forbidden_allocation(id self, SEL selector) {
    (void)self; (void)selector; fprintf(stderr, "FAIL: application/window/preferences allocation forbidden\n"); abort();
}

static id forbidden_window(id self, SEL selector, NSZone *zone);
static void forbid_allocations(Class cls) {
    Class meta = object_getClass(cls);
    Method plain = class_getClassMethod(cls, @selector(alloc));
    Method zoned = class_getClassMethod(cls, @selector(allocWithZone:));
    class_replaceMethod(meta, @selector(alloc), (IMP)forbidden_allocation, method_getTypeEncoding(plain));
    class_replaceMethod(meta, @selector(allocWithZone:), (IMP)forbidden_window, method_getTypeEncoding(zoned));
}
static id forbidden_window(id self, SEL selector, NSZone *zone) {
    (void)self; (void)selector; (void)zone; fprintf(stderr, "FAIL: window allocation forbidden\n"); abort();
}
// AppKit consults defaults while constructing controls. Keep that boundary entirely
// in memory rather than allowing even reads of the user's persistent domains.
@interface ProbeDefaults : NSObject
@end
@implementation ProbeDefaults
- (id)objectForKey:(NSString *)key { (void)key; return nil; }
- (id)valueForKey:(NSString *)key { return [self objectForKey:key]; }
- (id)valueForKeyPath:(NSString *)key { return [self objectForKey:key]; }
- (BOOL)boolForKey:(NSString *)key { (void)key; return NO; }
- (NSInteger)integerForKey:(NSString *)key { (void)key; return 0; }
- (double)doubleForKey:(NSString *)key { (void)key; return 0; }
- (float)floatForKey:(NSString *)key { (void)key; return 0; }
- (NSDictionary *)dictionaryRepresentation { return @{}; }
- (NSMethodSignature *)methodSignatureForSelector:(SEL)selector {
    return [NSUserDefaults instanceMethodSignatureForSelector:selector] ?: [super methodSignatureForSelector:selector];
}
- (void)forwardInvocation:(NSInvocation *)invocation {
    NSUInteger length = invocation.methodSignature.methodReturnLength;
    if (length) {
        void *zero = calloc(1, length);
        [invocation setReturnValue:zero]; free(zero);
    }
}
@end
static id isolated_preferences(id self, SEL selector) {
    (void)self; (void)selector;
    static ProbeDefaults *defaults;
    if (!defaults) defaults = [[ProbeDefaults alloc] init];
    return defaults;
}
static void draw_windowless_view(NSView *view) {
    if (view.hidden) return;
    [view.effectiveAppearance performAsCurrentDrawingAppearance:^{
        [view drawRect:view.bounds];
        for (NSView *child in view.subviews) {
            [NSGraphicsContext saveGraphicsState];
            NSAffineTransform *position = [NSAffineTransform transform];
            [position translateXBy:NSMinX(child.frame) yBy:NSMinY(child.frame)];
            [position concat];
            draw_windowless_view(child);
            [NSGraphicsContext restoreGraphicsState];
        }
    }];
}

static void reset_fixture(KittyCommandBlocks *view) {
    static unsigned long long generation;
    memset(&fixture_screen, 0, sizeof(fixture_screen));
    memset(fixture_flags, 0, sizeof(fixture_flags));
    fixture_prompt_blank_rows = 0; fixture_prompt_all_blank = NO;
    fixture_indexed_prompt_whitespace = NO;
    fixture_flags[1] = 2; fixture_end = 13;
    fixture_screen.lines = 16; fixture_screen.columns = 80; fixture_screen.cell_size.height = 20;
    fixture_screen.cell_size.width = 9; fixture_screen.command_blocks_enabled = true;
    fixture_cursor.y = fixture_end; fixture_screen.cursor = &fixture_cursor;
    fixture_screen.command_blocks_generation = ++generation;
    fixture_screen.main_linebuf = fixture_screen.linebuf = (LineBuf *)1;
    fixture_screen.historybuf = &fixture_history; fixture_history.count = 40;
    fixture_screen.color_profile = &fixture_colors;
    fixture_colors.overridden.default_bg.rgb = 0x16191f;
    fixture_colors.configured.default_bg = fixture_colors.overridden.default_bg;
    fixture_pane.render_data.screen = &fixture_screen;
    global_state.opts.pixel_scroll = false;
    view.frame = NSMakeRect(0, 0, 760, 320);
    view->gutter_width = view->text_left = 18;
    view->text_top = 0;
    [view clearSelection];
    [view refresh:&fixture_screen scale:1];
}

static void require_toolbar_contained(KittyCommandBlocks *view) {
    require_true(!view->toolbar.hidden, "selected toolbar must be visible");
    require_true(NSContainsRect(view.bounds, view->toolbar.frame), "toolbar must stay inside pane");
    require_true(NSContainsRect(view->selection_rect, view->toolbar.frame), "toolbar must stay inside visible command block");
    NSArray *actions = @[view->fold_button, view->info_button, view->copy_button, view->settings_button];
    require_true([view->toolbar.subviews isEqualToArray:actions], "toolbar must contain only fold, info, copy, settings in order");
    CGFloat previous_right = 0;
    for (NSButton *button in actions) {
        require_true(!button.hidden && NSWidth(button.frame) > 0, "narrow toolbar must keep every action visible and clickable");
        require_true(NSMinX(button.frame) >= previous_right, "compact action hit targets must not overlap");
        previous_right = NSMaxX(button.frame);
    }
    for (NSView *control in view->toolbar.subviews)
        if (!control.hidden) require_true(NSContainsRect(view->toolbar.bounds, control.frame), "toolbar control must not overflow");
}

static void probe_clicks(KittyCommandBlocks *view) {
    NSPoint prompt = NSMakePoint(100, 85), output = NSMakePoint(100, 105);
    reset_fixture(view);
    [view activateRow:8 screen:&fixture_screen];
    require_true(view->has_selection && view->selected_start == 8, "row activation must record native identity");
    [view activateRow:8 screen:&fixture_screen];
    require_true(view->has_selection && view->selected_start == 8, "explicit repeated activation must stay selected");
    observe(view, NSEventTypeLeftMouseDown, prompt, 1, 0);
    require_true(view->selected_start == 8, "mouse down must leave text selection gesture undecided");
    observe(view, NSEventTypeLeftMouseUp, prompt, 1, 0);
    require_true(view->selected_start == 4 && selection_calls == 0, "single prompt click activates without selecting core text");
    click(view, prompt, 1, 0);
    require_true(!view->has_selection && view->toolbar.hidden && NSIsEmptyRect(view->selection_rect),
        "repeated prompt click must remove native selection and toolbar");
    [view activateRow:0 screen:&fixture_screen];
    click(view, output, 1, 0);
    require_true(view->selected_start == 4 && selection_calls == 0, "single output click activates without selecting core text");
    require_true([view hitTest:output] == nil, "active command text must remain terminal mouse target");
    click(view, output, 1, 0);
    require_true(!view->has_selection && selection_calls == 0, "repeated output click must toggle off without selecting core text");

    NSEventModifierFlags modifiers[] = {NSEventModifierFlagShift, NSEventModifierFlagControl, NSEventModifierFlagOption, NSEventModifierFlagCommand};
    for (unsigned i = 0; i < sizeof(modifiers) / sizeof(modifiers[0]); ++i) {
        [view activateRow:8 screen:&fixture_screen];
        click(view, prompt, 1, modifiers[i]);
        require_true(view->selected_start == 8, "modifier/link click must not activate another block");
    }
    click(view, prompt, 2, 0);
    require_true(view->selected_start == 8, "double click must remain ordinary terminal word selection");
    click(view, prompt, 3, 0);
    require_true(view->selected_start == 8, "triple click must remain ordinary terminal line selection");
    observe(view, NSEventTypeLeftMouseDown, prompt, 1, 0);
    observe(view, NSEventTypeLeftMouseDragged, NSMakePoint(prompt.x + 16, prompt.y), 1, 0);
    observe(view, NSEventTypeLeftMouseUp, prompt, 1, 0);
    require_true(view->selected_start == 8, "drag gesture must not activate even when returning to its origin");
    observe(view, NSEventTypeLeftMouseDown, prompt, 1, 0);
    observe(view, NSEventTypeLeftMouseUp, NSMakePoint(prompt.x + 16, prompt.y), 1, 0);
    require_true(view->selected_start == 8, "moved release must not be treated as click without a drag event");
    observe(view, NSEventTypeLeftMouseDown, prompt, 1, 0);
    observe(view, NSEventTypeScrollWheel, prompt, 0, 0);
    observe(view, NSEventTypeLeftMouseUp, prompt, 1, 0);
    require_true(view->selected_start == 8, "scroll event must cancel a pending click");

    for (unsigned stale = 0; stale < 6; ++stale) {
        reset_fixture(view);
        [view activateRow:8 screen:&fixture_screen];
        observe(view, NSEventTypeLeftMouseDown, prompt, 1, 0);
        Screen replacement = fixture_screen;
        switch (stale) {
            case 0: fixture_screen.scrolled_by = 1; break;
            case 1: global_state.opts.pixel_scroll = true; fixture_screen.pixel_scroll_offset_y = 8; break;
            case 2: fixture_screen.search_history_added++; break;
            case 3: fixture_screen.command_blocks_generation++; break;
            case 4: fixture_pane.render_data.screen = &replacement; break;
            case 5: fixture_screen.command_input_generation++; break;
        }
        observe(view, NSEventTypeLeftMouseUp, prompt, 1, 0);
        require_true(!view->has_selection || view->selected_start != 4, "changed scroll/history/generation/input/screen must cancel stale click");
        fixture_pane.render_data.screen = &fixture_screen;
    }

    reset_fixture(view);
    [view activateRow:4 screen:&fixture_screen];
    click(view, NSMakePoint(100, 265), 1, 0);
    require_true(view->has_selection && view->selected_start == fixture_end &&
        view->selected_output == fixture_end + 1 && view->selected_end == fixture_end + 1,
        "editable live prompt must activate with empty output");
    require_true(NSMinY(view->selection_rect) == 260 && NSMaxY(view->selection_rect) == NSHeight(view.bounds),
        "editable prompt highlight must include trailing blank pane area");
    require_true(!view->fold_button.enabled, "editable prompt must not offer output folding");
    click(view, NSMakePoint(100, 305), 1, 0);
    require_true(!view->has_selection, "blank click must toggle off the selected editable prompt");
    click(view, NSMakePoint(100, 305), 1, 0);
    require_true(view->has_selection && view->selected_start == fixture_end,
        "trailing blank click must activate editable prompt");
    require_toolbar_contained(view);
    [view clearSelection];
    fixture_cursor.y = fixture_end + 1;
    [view refresh:&fixture_screen scale:1];
    click(view, NSMakePoint(100, 305), 1, 0);
    require_true(view->has_selection && view->selected_start == fixture_end && NSMaxY(view->selection_rect) == NSHeight(view.bounds),
        "blank cursor row after input must still focus the final editable prompt");
    fixture_cursor.y = fixture_end;
    unsigned focus_before = focus_calls;
    [view selectMarker:view->markers[2]];
    require_true(view->has_selection && view->selected_start == 8 && selection_calls == 0 && focus_calls == focus_before + 1,
        "marker focuses pane and activates native block without selecting core text");
    [view selectMarker:view->markers[2]];
    require_true(!view->has_selection && view->toolbar.hidden && focus_calls == focus_before + 2,
        "repeated marker click must toggle selection off while keeping pane focus behavior");
    [view selectMarker:view->markers[3]];
    require_true(view->has_selection && view->selected_start == fixture_end && !view->fold_button.enabled,
        "editable prompt marker must activate its non-foldable block");
    NSPoint toolbar_point = NSMakePoint(NSMidX(view->toolbar.frame), NSMidY(view->toolbar.frame));
    NSView *target = [view hitTest:toolbar_point];
    require_true(target && (target == view->toolbar || [target isDescendantOf:view->toolbar]), "toolbar must win hit testing over terminal text");
}

static void probe_identity(KittyCommandBlocks *view) {
    reset_fixture(view);
    [view activateRow:4 screen:&fixture_screen];
    fixture_screen.scrolled_by = 20;
    [view refresh:&fixture_screen scale:1];
    require_true(view->has_selection && view->selected_start == 4 && view->selected_y == INT_MIN && view->toolbar.hidden,
        "offscreen identity survives but exposes no actionable toolbar");
    fixture_screen.scrolled_by = 0;
    [view refresh:&fixture_screen scale:1];
    require_true(view->selected_y == 4 && !view->toolbar.hidden, "selected block must reappear after scrolling back");
    fixture_screen.search_history_added++;
    [view refresh:&fixture_screen scale:1];
    require_true(view->has_selection && view->selected_start == 3, "raw selection must follow history additions");
    fixture_end++;
    [view refresh:&fixture_screen scale:1];
    require_true(view->has_selection, "ordinary running output must retain identity");
    fixture_screen.command_blocks_generation++;
    [view refresh:&fixture_screen scale:1];
    require_true(!view->has_selection && view->selected_y == INT_MIN && view->toolbar.hidden, "generation invalidation must clear controls");

    reset_fixture(view);
    [view activateRow:4 screen:&fixture_screen];
    observe(view, NSEventTypeLeftMouseDown, NSMakePoint(100, 165), 1, 0);
    require_true(view->pending_content_click, "input invalidation fixture must start with pending click");
    fixture_screen.command_input_generation++;
    [view refresh:&fixture_screen scale:1];
    require_true(!view->has_selection && !view->pending_content_click && view->toolbar.hidden && NSIsEmptyRect(view->selection_rect),
        "user input generation must clear both native selection and pending content click");
    observe(view, NSEventTypeLeftMouseUp, NSMakePoint(100, 165), 1, 0);
    require_true(!view->has_selection, "mouse release after user input must not resurrect selection");
    [view activateRow:4 screen:&fixture_screen];
    fixture_end++; fixture_cursor.y++;
    [view refresh:&fixture_screen scale:1];
    require_true(view->has_selection, "output-only updates after input clearing must retain a fresh selection");

    reset_fixture(view);
    [view activateRow:0 screen:&fixture_screen];
    fixture_history.count = 3;
    [view refresh:&fixture_screen scale:1];
    require_true(!view->has_selection && view->toolbar.hidden, "evicted prompt identity must not attach to surviving output");
    reset_fixture(view);
    fixture_screen.search_history_added = 2;
    [view refresh:&fixture_screen scale:1];
    [view activateRow:2 screen:&fixture_screen];
    fixture_screen.search_history_added = 1;
    [view refresh:&fixture_screen scale:1];
    require_true(!view->has_selection, "history counter reset must invalidate selection");
}

static void probe_geometry(KittyCommandBlocks *view) {
    reset_fixture(view);
    Window pane = {0};
    pane.render_data.geometry.spaces.left = 40;
    require_true(command_blocks_gutter_padding(&pane, 1) == 0,
        "large outer margin and border must not become marker gutter space");
    pane.padding.left = 12;
    require_true(command_blocks_gutter_padding(&pane, 1) == 9,
        "marker gutter must leave three points clear of the pane border");
    pane.padding.left = 20; pane.size_mismatch_padding.left = 4;
    require_true(command_blocks_gutter_padding(&pane, 2) == 9,
        "retina gutter uses real and compensatory padding in points");
    pane.padding.left = 60;
    require_true(command_blocks_gutter_padding(&pane, 2) == 14,
        "generous padding keeps the symbol next to its prompt rather than widening a sidebar");
    fixture_prompt_blank_rows = 2;
    [view refresh:&fixture_screen scale:1];
    require_true(NSMinY(view->markers[1].frame) == 120,
        "marker must skip leading blank prompt rows and align with the first printed prompt row");
    require_true(view->markers[1]->prompt_row == 4 && view->markers[1]->viewport_y == 4,
        "visible prompt alignment must not change command identity or click selection range");
    require_true(command_blocks_prompt_text_row(&fixture_screen, 4, 7) == 6,
        "multi-line prompt anchors to first printed row, not its command input continuation");
    fixture_flags[2] |= 1;
    [view refresh:&fixture_screen scale:1];
    require_true(NSMinY(view->markers[1].frame) == screen_command_row_to_visual(&fixture_screen, 6) * 20,
        "folded output must retain actual printed prompt alignment");
    fixture_indexed_prompt_whitespace = YES;
    [view refresh:&fixture_screen scale:1];
    require_true(NSMinY(view->markers[1].frame) == screen_command_row_to_visual(&fixture_screen, 6) * 20,
        "collapsed icon must skip cached whitespace on leading prompt lines");
    fixture_indexed_prompt_whitespace = NO;
    fixture_flags[2] &= ~1u;
    fixture_prompt_all_blank = YES;
    require_true(command_blocks_prompt_text_row(&fixture_screen, 4, 7) == 4,
        "empty editable prompt retains a clickable marker at its real boundary");
    fixture_prompt_all_blank = NO;
    fixture_screen.search_history_added = 6;
    require_true(command_blocks_prompt_text_row(&fixture_screen, -2, 1) == 0,
        "retained prompt leading blank lines must be skipped across history and live screen");
    reset_fixture(view);
    int start, output, end;
    require_true(screen_command_block_at(&fixture_screen, fixture_end, &start, &output, &end) &&
        start == fixture_end && output == end && end == fixture_end + 1, "editable fixture must expose prompt-only range");
    require_true(!screen_command_block_at(&fixture_screen, fixture_end + 1, &start, &output, &end),
        "trailing blank lookup must remain outside core command text");
    require_true(!screen_command_block_action(&fixture_screen, fixture_end, "fold"), "empty editable output must not fold");
    fixture_screen.scrolled_by = 4;
    require_true(!screen_command_block_at(&fixture_screen, -1, &start, &output, &end), "integer scrolling excludes row minus one");
    fixture_screen.pixel_scroll_offset_y = 8;
    require_true(!screen_command_block_at(&fixture_screen, -1, &start, &output, &end), "offset alone does not enable pixel row");
    global_state.opts.pixel_scroll = true;
    fixture_screen.pixel_scroll_offset_y = 0;
    require_true(!screen_command_block_at(&fixture_screen, -1, &start, &output, &end), "zero pixel offset excludes row minus one");
    fixture_screen.pixel_scroll_offset_y = 8;
    require_true(screen_command_block_at(&fixture_screen, -1, &start, &output, &end) && start == -8,
        "top partial row must resolve previous historical block");
    require_true(screen_command_block_at(&fixture_screen, 0, &start, &output, &end) && start == -4,
        "row zero must remain distinct from partial historical block");
    [view refresh:&fixture_screen scale:1];
    [view activateRow:0 screen:&fixture_screen];
    require_true(NSMinY(view->selection_rect) == 8, "row zero geometry must add positive pixel offset");
    require_true(NSMinY(view->markers[1].frame) == 8, "row zero marker must align with shifted terminal row");
    require_true(view->markers[0].hidden && [view hitTest:NSMakePoint(5, 4)] == nil,
        "offscreen historical prompt icon must not be pinned above a different visible prompt");
    require_true([view hitTest:NSMakePoint(5, 12)] == view->markers[1], "partial marker must not steal row zero marker clicks");
    [view activateRow:8 screen:&fixture_screen];
    click(view, NSMakePoint(100, 12), 1, 0);
    require_true(view->selected_start == -4 && view->selected_y == 0,
        "click below positive offset must activate row zero historical block");
    require_toolbar_contained(view);
    click(view, NSMakePoint(100, 4), 1, 0);
    require_true(view->has_selection && view->selected_start == -8 && view->selected_y == -1,
        "click in top partial row must activate previous block, not row zero");
    require_true(NSMinY(view->selection_rect) == 0 && NSHeight(view->selection_rect) == 8 && view->toolbar.hidden,
        "top sliver highlights only visible pixels and hides toolbar below eighteen points");
    require_true([view selectedScreen] == &fixture_screen, "partial row minus one remains an actionable block identity");
    fixture_screen.pixel_scroll_offset_y = 18;
    [view refresh:&fixture_screen scale:1];
    require_toolbar_contained(view);
    fixture_screen.cell_size.height = 40; fixture_screen.pixel_scroll_offset_y = 36;
    [view refresh:&fixture_screen scale:2];
    require_true(view->cell_height == 20 && view->pixel_offset == 18 && NSHeight(view->selection_rect) == 18,
        "retina geometry scales positive pixel offset and cell height together");
    reset_fixture(view);
    fixture_flags[0] |= 1;
    fixture_screen.scrolled_by = 7; fixture_screen.pixel_scroll_offset_y = 8;
    global_state.opts.pixel_scroll = true;
    [view refresh:&fixture_screen scale:1];
    KittyCommandMarker *partial_prompt = nil;
    for (KittyCommandMarker *marker in view->markers)
        if (marker->prompt_row == -8) partial_prompt = marker;
    require_true(partial_prompt && !partial_prompt.hidden && NSMinY(partial_prompt.frame) == 0,
        "a genuinely partially visible collapsed prompt retains its icon, unlike pinned output markers");

    reset_fixture(view);
    [view activateRow:4 screen:&fixture_screen];
    require_true(view->markers[1]->selected_block && !view->markers[0]->selected_block,
        "selection emphasis belongs only to the selected command marker");
    [view clearSelection];
    for (KittyCommandMarker *marker in view->markers)
        require_true(!marker->selected_block, "clearing selection removes every marker accent");
    [view activateRow:4 screen:&fixture_screen];
    fixture_flags[4] |= 4;
    [view refresh:&fixture_screen scale:1];
    [view activateRow:fixture_end screen:&fixture_screen];
    require_true(NSMaxY(view->selection_rect) == (fixture_end + 1) * 20,
        "historical no-output block must not grow into the new shell input area");
    require_true(command_blocks_editing_row(&fixture_screen) == INT_MIN,
        "historical prompt is never the editable live prompt");
    fixture_flags[4] &= ~4u;
    [view activateRow:4 screen:&fixture_screen];
    require_true(screen_command_block_action(&fixture_screen, view->selected_y, "fold"), "fold fixture must accept selected block");
    [view refresh:&fixture_screen scale:1];
    require_true(view->selected_start == 4 && NSHeight(view->selection_rect) == 20, "folded output leaves a one-row active prompt");
    require_toolbar_contained(view);
    require_true(view->selected_y == screen_command_row_to_visual(&fixture_screen, 4), "fold selection must use projected prompt row");
    KittyCommandMarker *folded_marker = nil;
    for (KittyCommandMarker *marker in view->markers) if (!marker.hidden && marker->prompt_row == 4) folded_marker = marker;
    require_true(folded_marker && (folded_marker->block_flags & 1) &&
        [folded_marker.accessibilityLabel isEqualToString:@"Select collapsed command block"],
        "collapsed marker must expose distinct accessible selection label");
    NSImage *collapsed_image = folded_marker.image;
    require_true(screen_command_block_action(&fixture_screen, view->selected_y, "expand"), "expand fixture must accept folded prompt");
    [view refresh:&fixture_screen scale:1];
    require_true(NSHeight(view->selection_rect) == 80, "expanding restores complete command geometry");
    require_true([folded_marker.accessibilityLabel isEqualToString:@"Select command block"] && !(folded_marker->block_flags & 1),
        "expanded marker must restore ordinary accessible selection label");
    if (@available(macOS 11.0, *))
        require_true(collapsed_image && folded_marker.image && collapsed_image != folded_marker.image,
            "collapsed and expanded markers must use distinct system symbols");
    view.frame = NSMakeRect(0, 0, 760, 170);
    [view activateRow:8 screen:&fixture_screen];
    require_true(NSHeight(view->selection_rect) == 10 && view->toolbar.hidden, "bottom sliver must not show toolbar outside active block");
}
static void probe_settings(KittyCommandBlocks *view) {
    reset_fixture(view);
    [view activateRow:4 screen:&fixture_screen];
    NSMenu *menu = [view settingsMenu];
    require_true(menu.numberOfItems == 1, "settings must contain only command selection toggle");
    NSMenuItem *item = menu.itemArray[0];
    require_true([item.title isEqualToString:@"Command selection"] && item.state == NSControlStateValueOn &&
        item.target == view && item.action == @selector(toggleControls:), "enabled setting must reflect live state and toggle action");
    [view toggleControls:item];
    require_true(!fixture_screen.command_blocks_enabled && !command_blocks_available(&fixture_screen),
        "disabled command selection must not expose native controls");
    require_true(!view->has_selection && NSIsEmptyRect(view->selection_rect) && view->toolbar.hidden && view.hidden,
        "disabling must hide the complete overlay, not leave a floating settings button");
    for (KittyCommandMarker *marker in view->markers) require_true(marker.hidden, "disabled selection must hide command markers");
    require_true([view hitTest:NSMakePoint(NSWidth(view.bounds) - 12, 12)] == nil,
        "disabled top-right settings area must pass all clicks through");
    click(view, NSMakePoint(100, 85), 1, 0);
    require_true(!view->has_selection, "disabled content clicks must not activate command blocks");
    screen_set_command_blocks_enabled(&fixture_screen, true);
    [view refresh:&fixture_screen scale:1];
    require_true(fixture_screen.command_blocks_enabled && !view.hidden && !view->has_selection && view->toolbar.hidden,
        "external shortcut/config re-enable must restore overlay without inventing an active block");
    require_true(!view->markers[1].hidden, "re-enabling restores the actual visible prompt marker, not offscreen output markers");
    click(view, NSMakePoint(100, 85), 1, 0);
    require_true(view->has_selection && view->selected_start == 4, "content selection must work after settings re-enable");
    require_toolbar_contained(view);
}

static NSTextField *info_field(NSView *view, NSString *identifier) {
    if ([view isKindOfClass:NSTextField.class] && [view.identifier isEqualToString:identifier]) return (NSTextField *)view;
    for (NSView *child in view.subviews) {
        NSTextField *field = info_field(child, identifier);
        if (field) return field;
    }
    return nil;
}

static void require_info_contained(NSView *view) {
    for (NSView *child in view.subviews) {
        require_true(NSContainsRect(view.bounds, child.frame), "compact info rows and controls must remain within parent bounds");
        require_info_contained(child);
    }
}

static void render_info(NSView *view, BOOL light, NSString *path) {
    view.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    NSInteger width = NSWidth(view.bounds), height = NSHeight(view.bounds);
    NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:height
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0] autorelease];
    NSGraphicsContext *bitmap_context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithCGContext:bitmap_context.CGContext flipped:YES];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
    [(light ? NSColor.whiteColor : [NSColor colorWithCalibratedWhite:0.12 alpha:1]) setFill]; NSRectFill(view.bounds);
    NSAffineTransform *flip = [NSAffineTransform transform];
    [flip translateXBy:0 yBy:height]; [flip scaleXBy:1 yBy:-1]; [flip concat];
    draw_windowless_view(view);
    [NSGraphicsContext restoreGraphicsState];
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    require_true([png writeToFile:path atomically:YES], "write compact info in-memory render");
}

static void probe_info(KittyCommandBlocks *target, NSString *prefix) {
    NSString *command = @"printf '你好 🌍\\n' && printf '%s\\n' 'a deliberately long command whose full text remains available for copying after compact visual truncation'";
    NSMutableDictionary *info = [@{@"command":command, @"cwd":@"/Users/example/工作/project", @"output_bytes":@4097,
        @"output_lines":@23, @"exit_status":@0, @"duration":@1.25, @"started_at":@1735689600, @"state":@"finished"} mutableCopy];
    NSView *finished = [[[KittyCommandInfoView alloc] initWithInfo:info target:target] autorelease];
    require_true(NSWidth(finished.bounds) == 400 && NSHeight(finished.bounds) == 218,
        "command info must remain a compact fixed-size field panel");
    for (NSString *identifier in @[@"command", @"cwd", @"output", @"status", @"duration", @"started_at"])
        require_true(info_field(finished, identifier) != nil, "info panel must expose every user-facing metadata field");
    require_true([info_field(finished, @"command").stringValue isEqualToString:command],
        "long Unicode command must retain exact text despite visual truncation");
    require_true([info_field(finished, @"cwd").stringValue isEqualToString:info[@"cwd"]],
        "info cwd must come from selected command metadata");
    require_true([info_field(finished, @"output").stringValue isEqualToString:@"4097 bytes (23 lines)"],
        "info output must display recorded byte and logical-line counts");
    require_true([info_field(finished, @"duration").stringValue isEqualToString:@"0:01.250"],
        "info duration must format recorded seconds at millisecond precision");
    require_true([info_field(finished, @"started_at").stringValue hasPrefix:@"Started "],
        "recorded start timestamp must display a start time");
    require_true([info_field(finished, @"status").stringValue containsString:@"0"], "successful command info must display recorded zero exit status");
    require_info_contained(finished);
    NSMutableArray *copy_actions = [NSMutableArray array];
    for (NSView *child in finished.subviews) if ([child isKindOfClass:NSButton.class]) {
        NSButton *button = (NSButton *)child;
        require_true(button.target == target, "info copy controls must preserve selected native target");
        [copy_actions addObject:NSStringFromSelector(button.action)];
    }
    require_true(copy_actions.count == 2 && [copy_actions containsObject:NSStringFromSelector(@selector(copyCommandInfo:))] &&
        [copy_actions containsObject:NSStringFromSelector(@selector(copyOutput:))], "info must offer only decoded command and output copy actions");
    render_info(finished, NO, [prefix stringByAppendingString:@"-info-finished-dark.png"]);
    render_info(finished, YES, [prefix stringByAppendingString:@"-info-finished-light.png"]);

    info[@"exit_status"] = @127;
    NSView *failed = [[[KittyCommandInfoView alloc] initWithInfo:info target:target] autorelease];
    require_true([info_field(failed, @"status").stringValue containsString:@"127"], "failure info must preserve nonzero exit status");
    require_info_contained(failed);
    render_info(failed, NO, [prefix stringByAppendingString:@"-info-failed-dark.png"]);

    for (NSString *key in @[@"cwd", @"exit_status", @"duration", @"started_at"]) info[key] = NSNull.null;
    NSView *unknown = [[[KittyCommandInfoView alloc] initWithInfo:info target:target] autorelease];
    for (NSString *identifier in @[@"cwd", @"status", @"duration"])
        require_true([info_field(unknown, identifier).stringValue isEqualToString:@"Not recorded"],
            "missing historical metadata must be unknown, never fabricated from current pane");
    require_true([info_field(unknown, @"started_at").stringValue isEqualToString:@"Start time not recorded"],
        "missing start timestamp must remain explicitly unknown");
    render_info(unknown, YES, [prefix stringByAppendingString:@"-info-unknown-light.png"]);

    info[@"state"] = @"running";
    NSView *running = [[[KittyCommandInfoView alloc] initWithInfo:info target:target] autorelease];
    require_true([info_field(running, @"status").stringValue isEqualToString:@"Running"], "unfinished command must show running, not success");
    require_info_contained(running);
    render_info(running, NO, [prefix stringByAppendingString:@"-info-running-dark.png"]);
    info[@"state"] = @"editing"; info[@"command"] = @"~/工作 $ "; info[@"output_bytes"] = @0; info[@"output_lines"] = @0;
    NSView *editing = [[[KittyCommandInfoView alloc] initWithInfo:info target:target] autorelease];
    require_true([info_field(editing, @"status").stringValue isEqualToString:@"Editing"], "live prompt must show editing, not success");
    require_true([info_field(editing, @"output").stringValue isEqualToString:@"0 bytes (0 lines)"],
        "editable command must display empty output without fake rows");
    require_info_contained(editing);
    render_info(editing, NO, [prefix stringByAppendingString:@"-info-editing-dark.png"]);
    [info release];
}

static void render(KittyCommandBlocks *view, CGFloat width, BOOL light, NSString *path) {
    fixture_colors.overridden.default_bg.rgb = light ? 0xf6f3ed : 0x16191f;
    fixture_colors.configured.default_bg = fixture_colors.overridden.default_bg;
    view.frame = NSMakeRect(0, 0, width, 320);
    [view refresh:&fixture_screen scale:1];
    require_toolbar_contained(view);
    NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:320
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0] autorelease];
    NSGraphicsContext *bitmap_context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithCGContext:bitmap_context.CGContext flipped:YES];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:bitmap_context];
    [[NSColor colorWithCalibratedWhite:light ? 0.965 : 0.09 alpha:1] setFill]; NSRectFill(view.bounds);
    NSDictionary *attributes = @{NSFontAttributeName:[NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular],
        NSForegroundColorAttributeName:light ? NSColor.blackColor : NSColor.whiteColor};
    NSArray *terminal = @[@"retained output — prompt above viewport", @"output continues", @"done", @"", @"~/work $ printf hello", @"hello", @"", @"", @"~/work $ tail -f service.log", @"service ready", @"request accepted", @"response sent", @"waiting for more output…", @"~/work $ "];
    if (fixture_prompt_blank_rows)
        terminal = @[@"previous output", @"previous output", @"done", @"", @"", @"", @"anhoder @ ~", @"hello", @"~/work $ next"];
    int first_y = pixel_scroll_enabled(&fixture_screen) && rendered_pixel_scroll_offset_y(&fixture_screen) > 0 ? -1 : 0;
    for (int y = first_y; y < (int)fixture_screen.lines; ++y) {
        const int row = screen_command_visual_to_row(&fixture_screen, y) + fixture_shift(&fixture_screen);
        NSString *text = row >= 0 && (NSUInteger)row < terminal.count ? terminal[row] : (row < 0 ? @"historical command output" : @"");
        CGFloat row_top = y * 20 + view->pixel_offset;
        [text drawAtPoint:NSMakePoint(view->text_left, 320 - view->text_top - row_top - 16) withAttributes:attributes];
    }
    [NSGraphicsContext restoreGraphicsState];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
    NSAffineTransform *view_flip = [NSAffineTransform transform];
    [view_flip translateXBy:0 yBy:320]; [view_flip scaleXBy:1 yBy:-1]; [view_flip concat];
    draw_windowless_view(view);
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:bitmap_context];
    NSColor *left_edge = [bitmap colorAtX:0 y:200];
    require_true(left_edge.alphaComponent > 0.99 && fabs(left_edge.redComponent - left_edge.blueComponent) < 0.02,
        "native selection must not draw an accent rail over the pane border");
    [NSGraphicsContext restoreGraphicsState];
    [NSGraphicsContext restoreGraphicsState];
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    require_true([png writeToFile:path atomically:YES], "write native in-memory render");
}
static void probe_padded_cover(KittyCommandBlocks *view) {
    reset_fixture(view);
    Window pane = {0};
    NSRect bounds = NSMakeRect(5, 7, 800, 380);
    for (unsigned scale = 1; scale <= 2; ++scale) {
        pane.render_data.geometry = (WindowGeometry){.left = 40 * scale, .top = 30 * scale,
            .right = 720 * scale, .bottom = 290 * scale, .spaces = {80, 80, 80, 80}};
        pane.padding.left = 20 * scale; pane.padding.top = 10 * scale;
        pane.padding.right = 16 * scale; pane.padding.bottom = 14 * scale;
        pane.size_mismatch_padding.left = 2 * scale; pane.size_mismatch_padding.top = 3 * scale;
        pane.size_mismatch_padding.right = 4 * scale; pane.size_mismatch_padding.bottom = 2 * scale;
        NSRect frame = command_blocks_frame(view, &pane, bounds, YES, scale);
        require_true(NSEqualRects(frame, NSMakeRect(23, 24, 722, 289)),
            "cover frame includes all four padding and compensatory edges but excludes outer spaces at either scale");
        require_true(view->text_left == 22 && view->text_top == 13,
            "expanded cover retains the terminal text origin in points");
        frame = command_blocks_frame(view, &pane, bounds, NO, scale);
        require_true(NSEqualRects(frame, NSMakeRect(23, 81, 722, 289)),
            "unflipped content uses the same padded pane bounds");
        frame = command_blocks_frame(view, &pane, NSMakeRect(0, 0, 730, 300), YES, scale);
        require_true(NSMaxX(frame) == 730 && NSMaxY(frame) == 300,
            "cover clips padding to the content view rather than overflowing into other UI");
    }
    reset_fixture(view);
    pane.render_data.geometry = (WindowGeometry){.left = 22, .top = 13, .right = 740, .bottom = 293};
    pane.padding.left = 20; pane.padding.top = 10; pane.padding.right = 16; pane.padding.bottom = 23;
    pane.size_mismatch_padding.left = 2; pane.size_mismatch_padding.top = 3;
    pane.size_mismatch_padding.right = 4; pane.size_mismatch_padding.bottom = 4;
    view.frame = command_blocks_frame(view, &pane, view.bounds, YES, 1);
    fixture_screen.lines = 14;
    [view refresh:&fixture_screen scale:1];
    [view activateRow:4 screen:&fixture_screen];
    require_true(NSMinY(view->selection_rect) == 93 && NSMaxY(view->selection_rect) == 173 &&
        NSMinY(view->markers[1].frame) == 93, "padding shifts markers and selection together without changing row height");
    click(view, NSMakePoint(100, 94), 1, 0);
    require_true(!view->has_selection, "click at padded text origin resolves the visible selected prompt");
    click(view, NSMakePoint(100, 85), 1, 0);
    require_true(view->has_selection && view->selected_start == -4,
        "click above padded prompt boundary still selects the preceding block");
    require_true(NSMinY(view->selection_rect) == 0, "first visible selected block includes top padding");
    click(view, NSMakePoint(100, 319), 1, 0);
    require_true(view->selected_start == fixture_end && NSMaxY(view->selection_rect) == 320,
        "bottom padding clicks select editable prompt and leave its entire blank area uncovered");
    [view activateRow:4 screen:&fixture_screen];
    NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:760 pixelsHigh:320
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0] autorelease];
    memset(bitmap.bitmapData, 0, bitmap.bytesPerRow * bitmap.pixelsHigh);
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
    NSAffineTransform *flip = [NSAffineTransform transform];
    [flip translateXBy:0 yBy:320]; [flip scaleXBy:1 yBy:-1]; [flip concat];
    [view.effectiveAppearance performAsCurrentDrawingAppearance:^{ [view drawRect:view.bounds]; }];
    [NSGraphicsContext restoreGraphicsState];
    for (int y = 0; y < 320; ++y) {
        if (abs(y - 93) <= 1 || abs(y - 173) <= 1) continue;
        BOOL covered = y < 93 || y >= 173;
        for (int x = 0; x < 760; ++x)
            require_true(([bitmap colorAtX:x y:y].alphaComponent > 0.01) == covered,
                "every nonselected pixel including gutter and all padding is covered; selected pixels remain clear");
    }
    NSString *prefix = @"/tmp/command-blocks-padded-cover";
    render(view, 760, NO, [prefix stringByAppendingString:@"-dark.png"]);
    render(view, 760, YES, [prefix stringByAppendingString:@"-light.png"]);
    global_state.opts.pixel_scroll = true;
    fixture_screen.scrolled_by = 4; fixture_screen.pixel_scroll_offset_y = 8;
    [view refresh:&fixture_screen scale:1];
    [view activateRow:0 screen:&fixture_screen];
    require_true(NSMinY(view->selection_rect) == 21, "partial scroll boundary includes top padding and pixel offset");
    click(view, NSMakePoint(100, 20), 1, 0);
    require_true(view->selected_y == -1 && NSMinY(view->selection_rect) == 0 && NSMaxY(view->selection_rect) == 21,
        "top padding and partial row belong to the clipped historical block");
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        method_setImplementation(class_getClassMethod(NSApplication.class, @selector(sharedApplication)), (IMP)forbidden_application);
        method_setImplementation(class_getClassMethod(NSUserDefaults.class, @selector(standardUserDefaults)), (IMP)isolated_preferences);
        forbid_allocations(NSApplication.class);
        forbid_allocations(NSWindow.class);
        forbid_allocations(NSUserDefaults.class);
        fixture_osw.id = 1; fixture_osw.handle = (void *)1; fixture_osw.tabs = &fixture_tab; fixture_osw.num_tabs = 1;
        fixture_tab.windows = &fixture_pane; fixture_tab.num_windows = 1;
        fixture_pane.id = 2; fixture_pane.visible = true; fixture_pane.render_data.screen = &fixture_screen;
        KittyCommandBlocks *view = [[[KittyCommandBlocks alloc] initWithFrame:NSMakeRect(0, 0, 760, 320)] autorelease];
        ProbeRootView *root = [[[ProbeRootView alloc] initWithFrame:NSMakeRect(0, 0, 760, 320)] autorelease];
        [root addSubview:view];
        view->os_window_id = 1; view->pane_id = 2;
        reset_fixture(view);
        require_true(view->markers.count == 4, "markers include clipped retained command and editable live prompt");
        require_true([view hitTest:NSMakePoint(100, 65)] == nil, "terminal text must remain mouse target");
        require_true(view->markers[0].hidden && [view hitTest:NSMakePoint(5, 5)] == nil,
            "retained output does not invent a visible prompt marker");
        probe_clicks(view);
        probe_identity(view);
        probe_geometry(view);
        probe_settings(view);

        probe_padded_cover(view);
        reset_fixture(view);
        [view activateRow:4 screen:&fixture_screen];
        NSString *prefix = argc > 1 ? [NSString stringWithUTF8String:argv[1]] : @"/tmp/command-blocks-native";
        probe_info(view, prefix);
        render(view, 760, NO, [prefix stringByAppendingString:@"-wide-dark.png"]);
        fixture_prompt_blank_rows = 2;
        render(view, 760, NO, [prefix stringByAppendingString:@"-leading-blank-prompt.png"]);
        screen_command_block_action(&fixture_screen, view->selected_y, "fold");
        fixture_indexed_prompt_whitespace = YES;
        render(view, 760, NO, [prefix stringByAppendingString:@"-collapsed-leading-blank-prompt.png"]);
        screen_command_block_action(&fixture_screen, view->selected_y, "expand");
        fixture_indexed_prompt_whitespace = NO;
        fixture_prompt_blank_rows = 0;
        render(view, 760, YES, [prefix stringByAppendingString:@"-wide-light.png"]);
        render(view, 240, YES, [prefix stringByAppendingString:@"-narrow-light.png"]);
        render(view, 120, NO, [prefix stringByAppendingString:@"-compact-dark.png"]);
        render(view, 80, NO, [prefix stringByAppendingString:@"-tiny-dark.png"]);
        require_true(!view->info_button.hidden && view->toolbar.subviews.count == 4,
            "compact mode must retain all four command actions including information");
        screen_command_block_action(&fixture_screen, view->selected_y, "fold");
        render(view, 760, NO, [prefix stringByAppendingString:@"-folded-dark.png"]);
        // Zero configured padding reserves 12pt icon + 2pt prompt gap + 3pt border clearance.
        Window zero_padding_pane = {0};
        zero_padding_pane.padding.left = 17;
        view->gutter_width = view->text_left = command_blocks_gutter_padding(&zero_padding_pane, 1);
        render(view, 760, NO, [prefix stringByAppendingString:@"-zero-configured-padding.png"]);
        require_true(!view->markers[1].hidden && NSWidth(view->markers[1].frame) == 12 &&
            view->text_left - NSMaxX(view->markers[1].frame) == 2 && view->markers[1].image,
            "command symbol must sit immediately before the prompt with a two-point gap");
        screen_command_block_action(&fixture_screen, view->selected_y, "expand");
        render(view, 760, NO, [prefix stringByAppendingString:@"-zero-padding-expanded.png"]);
        require_true(!view->markers[1].hidden && NSWidth(view->markers[1].frame) == 12 &&
            view->text_left - NSMaxX(view->markers[1].frame) == 2 && view->markers[1].image,
            "expanded symbol must retain prompt-adjacent placement without changing terminal text");
        reset_fixture(view);
        global_state.opts.pixel_scroll = true;
        fixture_screen.scrolled_by = 4; fixture_screen.pixel_scroll_offset_y = 18;
        [view refresh:&fixture_screen scale:1];
        [view activateRow:-1 screen:&fixture_screen];
        render(view, 760, NO, [prefix stringByAppendingString:@"-partial-scroll-dark.png"]);
        fixture_screen.modes.mouse_tracking_mode = BUTTON_MODE;
        require_true(!command_blocks_available(&fixture_screen), "mouse grabbing must suppress native controls");
        require_true(selection_calls == 0, "native focus and content clicks must never synthesize core text selection");
        printf("native command rendering, toggles, input clearing, editable prompts, settings, info, partial rows and containment probes passed\n");
    }
    return 0;
}
