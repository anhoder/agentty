// Standalone in-memory renderer for the production live command NSView.
// clang -fno-objc-arc -framework Cocoa $(dependencies/darwin-arm64/bin/python3-config --includes) \
//   $(PKG_CONFIG_PATH=dependencies/darwin-arm64/lib/pkgconfig pkg-config --cflags harfbuzz) \
//   gui_tests/command_blocks_native_probe.m $(dependencies/darwin-arm64/bin/python3-config --embed --ldflags) \
//   -o /tmp/command-blocks-native-probe
// /tmp/command-blocks-native-probe /tmp/command-blocks-native
// Does not initialize Python, NSApplication, windows, pasteboards, menus, or persistent preferences.
#include "../kitty/state.h"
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
static unsigned fixture_flags[3];
static int fixture_end = 15;
static unsigned selection_calls;

OSWindow *os_window_for_id(id_type ident) { return ident == fixture_osw.id ? &fixture_osw : NULL; }
DynamicColor colorprofile_to_color(const ColorProfile *self, DynamicColor entry, DynamicColor fallback) {
    (void)self; (void)fallback; return entry;
}
static int fixture_shift(Screen *screen) { return (int)screen->search_history_added; }
static int fixture_start(Screen *screen, int index) {
    const int starts[] = {-2, 4, 8}; return starts[index] - fixture_shift(screen);
}
static int fixture_output(Screen *screen, int index) {
    const int outputs[] = {0, 5, 9}; return outputs[index] - fixture_shift(screen);
}
static int fixture_limit(Screen *screen, int index) {
    return (index < 2 ? fixture_start(screen, index + 1) : fixture_end - fixture_shift(screen));
}
int screen_command_visual_to_row(Screen *screen, int y) {
    int visual = 0;
    for (int row = -(int)screen->scrolled_by; row < (int)screen->lines; ++row) {
        BOOL hidden = NO;
        for (int i = 0; i < 3; ++i)
            if ((fixture_flags[i] & 1) && row >= fixture_output(screen, i) && row < fixture_limit(screen, i)) hidden = YES;
        if (!hidden && visual++ == y) return row;
    }
    return (int)screen->lines;
}
int screen_command_row_to_visual(Screen *screen, int row) {
    if (row < -(int)screen->scrolled_by) return -1;
    for (unsigned y = 0; y < screen->lines; ++y)
        if (screen_command_visual_to_row(screen, (int)y) == row) return (int)y;
    return (int)screen->lines;
}
bool screen_command_block_at(Screen *screen, int y, int *start, int *output, int *end) {
    int row = screen_command_visual_to_row(screen, y);
    for (int i = 0; i < 3; ++i) if (row >= fixture_start(screen, i) && row < fixture_limit(screen, i)) {
        *start = fixture_start(screen, i); *output = fixture_output(screen, i); *end = fixture_limit(screen, i); return true;
    }
    return false;
}
unsigned screen_command_block_flags(Screen *screen, int start) {
    for (int i = 0; i < 3; ++i) if (start == fixture_start(screen, i)) return fixture_flags[i];
    return 0;
}
bool screen_command_block_action(Screen *screen, int y, const char *action) {
    int start, output, end;
    if (!screen_command_block_at(screen, y, &start, &output, &end)) return false;
    for (int i = 0; i < 3; ++i) if (start == fixture_start(screen, i)) {
        if (strcmp(action, "select") == 0) ++selection_calls;
        else if (strcmp(action, "fold") == 0) fixture_flags[i] ^= 1;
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
    // Clipboard/sharing intentionally never run in this rendering-only fixture.
    abort();
}
#include "../kitty/command_blocks_native.h"

static void require_true(BOOL condition, const char *message) {
    if (!condition) { fprintf(stderr, "FAIL: %s\n", message); exit(1); }
}
static id forbidden_application(id self, SEL selector) {
    (void)self; (void)selector; fprintf(stderr, "FAIL: application initialization forbidden\n"); abort();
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

static void render(KittyCommandBlocks *view, CGFloat width, BOOL light, NSString *path) {
    fixture_colors.overridden.default_bg.rgb = light ? 0xf6f3ed : 0x16191f;
    fixture_colors.configured.default_bg = fixture_colors.overridden.default_bg;
    view.frame = NSMakeRect(0, 0, width, 320);
    [view refresh:&fixture_screen scale:1];
    require_true(!view->toolbar.hidden, "selected toolbar must be visible");
    require_true(NSMaxX(view->toolbar.frame) <= width, "toolbar must stay inside narrow pane");
    for (NSView *control in view->toolbar.subviews)
        if (!control.hidden) require_true(NSMaxX(control.frame) <= NSWidth(view->toolbar.bounds), "toolbar control must not overflow");
    NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:320
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0] autorelease];
    NSGraphicsContext *bitmap_context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithCGContext:bitmap_context.CGContext flipped:YES];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:bitmap_context];
    [[NSColor colorWithCalibratedWhite:light ? 0.965 : 0.09 alpha:1] setFill]; NSRectFill(view.bounds);
    NSDictionary *attributes = @{NSFontAttributeName:[NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular],
        NSForegroundColorAttributeName:light ? NSColor.blackColor : NSColor.whiteColor};
    NSArray *terminal = @[@"retained output — prompt above viewport", @"output continues", @"done", @"", @"~/work $ printf hello", @"hello", @"", @"", @"~/work $ tail -f service.log", @"service ready", @"request accepted", @"response sent", @"waiting for more output…"];
    for (unsigned y = 0; y < fixture_screen.lines; ++y) {
        const int row = screen_command_visual_to_row(&fixture_screen, (int)y) + fixture_shift(&fixture_screen);
        if (row >= 0 && (NSUInteger)row < terminal.count)
            [terminal[row] drawAtPoint:NSMakePoint(view->text_left, 320 - y * 20 - 16) withAttributes:attributes];
    }
    [NSGraphicsContext restoreGraphicsState];
    [NSGraphicsContext saveGraphicsState]; [NSGraphicsContext setCurrentContext:context];
    NSAffineTransform *view_flip = [NSAffineTransform transform];
    [view_flip translateXBy:0 yBy:320]; [view_flip scaleXBy:1 yBy:-1]; [view_flip concat];
    draw_windowless_view(view);
    [NSGraphicsContext restoreGraphicsState];
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    require_true([png writeToFile:path atomically:YES], "write native in-memory render");
}
int main(int argc, const char **argv) {
    @autoreleasepool {
        method_setImplementation(class_getClassMethod(NSApplication.class, @selector(sharedApplication)), (IMP)forbidden_application);
        method_setImplementation(class_getClassMethod(NSUserDefaults.class, @selector(standardUserDefaults)), (IMP)isolated_preferences);
        Class window_meta = object_getClass(NSWindow.class);
        Method allocation = class_getClassMethod(NSWindow.class, @selector(allocWithZone:));
        class_addMethod(window_meta, @selector(allocWithZone:), (IMP)forbidden_window, method_getTypeEncoding(allocation));
        fixture_osw.id = 1; fixture_osw.handle = (void *)1; fixture_osw.tabs = &fixture_tab; fixture_osw.num_tabs = 1;
        fixture_tab.windows = &fixture_pane; fixture_tab.num_windows = 1;
        fixture_pane.id = 2; fixture_pane.visible = true; fixture_pane.render_data.screen = &fixture_screen;
        fixture_screen.lines = 16; fixture_screen.columns = 80; fixture_screen.cell_size.height = 20;
        fixture_screen.cell_size.width = 9; fixture_screen.command_blocks_enabled = true;
        fixture_screen.main_linebuf = fixture_screen.linebuf = (LineBuf *)1;
        fixture_screen.historybuf = &fixture_history; fixture_history.count = 40;
        fixture_screen.color_profile = &fixture_colors;
        fixture_flags[0] = 2;
        KittyCommandBlocks *view = [[[KittyCommandBlocks alloc] initWithFrame:NSMakeRect(0, 0, 760, 320)] autorelease];
        ProbeRootView *root = [[[ProbeRootView alloc] initWithFrame:NSMakeRect(0, 0, 760, 320)] autorelease];
        [root addSubview:view];
        view->os_window_id = 1; view->pane_id = 2; view->gutter_width = view->text_left = 18;
        [view refresh:&fixture_screen scale:1];
        require_true(view->markers.count == 3, "markers include clipped retained command start");
        require_true([view hitTest:NSMakePoint(100, 65)] == nil, "terminal text must remain mouse target");
        require_true([view hitTest:NSMakePoint(5, 5)] == view->markers[0], "clipped marker must be clickable");
        // Rendering has no Python interpreter: select the same raw identity that the real marker action records.
        view->has_selection = YES; view->selected_start = 4;
        NSString *prefix = argc > 1 ? [NSString stringWithUTF8String:argv[1]] : @"/tmp/command-blocks-native";
        render(view, 760, NO, [prefix stringByAppendingString:@"-wide-dark.png"]);
        render(view, 240, YES, [prefix stringByAppendingString:@"-narrow-light.png"]);
        render(view, 120, NO, [prefix stringByAppendingString:@"-compact-dark.png"]);
        require_true(view->info_button.hidden && view->share_button.hidden, "compact mode must overflow secondary actions");
        screen_command_block_action(&fixture_screen, view->selected_y, "fold");
        [view refresh:&fixture_screen scale:1];
        require_true(fixture_flags[1] & 1, "fold action must reach core fixture");
        render(view, 760, NO, [prefix stringByAppendingString:@"-folded-dark.png"]);
        fixture_screen.search_history_added++;
        [view refresh:&fixture_screen scale:1];
        require_true(view->has_selection && view->selected_start == 3, "raw selection must follow history additions");
        fixture_end++;
        [view refresh:&fixture_screen scale:1];
        require_true(view->has_selection, "ordinary running output must retain identity");
        fixture_screen.command_blocks_generation++;
        [view refresh:&fixture_screen scale:1];
        require_true(!view->has_selection && view->toolbar.hidden, "identity generation invalidation must clear controls");
        fixture_screen.modes.mouse_tracking_mode = BUTTON_MODE;
        require_true(!command_blocks_available(&fixture_screen), "mouse grabbing must suppress native controls");
        require_true(selection_calls == 0, "rendering probe must not synthesize production selections");
        printf("native inline command rendering, compact layout, hit testing and identity probes passed\n");
    }
    return 0;
}
