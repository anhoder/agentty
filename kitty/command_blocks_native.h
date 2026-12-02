#include "lineops.h"

// Live terminal command controls. Included by cocoa_window.m; no text/model snapshots.
static const void *kitty_command_blocks_key = &kitty_command_blocks_key;

@class KittyCommandBlocks;
@interface KittyCommandMarker : KittySearchButton {
@public
    int prompt_row, viewport_y;
    BOOL selected_block;
    unsigned block_flags;
}
@end
@implementation KittyCommandMarker
- (void)drawRect:(NSRect)dirtyRect {
    [NSGraphicsContext saveGraphicsState];
    NSRectClip(self.bounds);
    [super drawRect:dirtyRect];
    [NSGraphicsContext restoreGraphicsState];
}
- (BOOL)acceptsFirstResponder { return NO; }
@end

@interface KittyCommandToolbar : NSView
@end
@implementation KittyCommandToolbar
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    NSBezierPath *shape = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds, 0.5, 0.5)
        xRadius:NSHeight(self.bounds) / 2 yRadius:NSHeight(self.bounds) / 2];
    [[NSColor.controlBackgroundColor colorWithAlphaComponent:0.88] setFill];
    [shape fill];
    [[NSColor.separatorColor colorWithAlphaComponent:0.72] setStroke];
    shape.lineWidth = 1; [shape stroke];
}
@end

@interface KittyCommandBlocks : NSView {
@public
    id_type os_window_id, pane_id;
    NSMutableArray<KittyCommandMarker *> *markers;
    KittyCommandToolbar *toolbar;
    NSButton *fold_button, *info_button, *copy_button, *settings_button;
    NSPopover *info_popover;
    Screen *identity_screen; // Compared only; each operation resolves the live pane again.
    unsigned long long history_added, identity_generation;
    unsigned long long input_generation;
    unsigned columns, lines;
    int selected_start, selected_output, selected_end, selected_y;
    BOOL has_selection;
    CGFloat cell_height, pixel_offset, gutter_width, text_left, text_top;
    BOOL theme_known, dark_theme;
    NSRect selection_rect;
    unsigned selected_flags;
    id terminal_event_monitor;
    NSPoint pointer_down;
    Screen *pending_screen;
    int pending_y, pending_start;
    unsigned long long pending_generation, pending_history;
    unsigned long long pending_input_generation;
    unsigned pending_scrolled_by, pending_pixel_offset;
    BOOL pending_content_click;
}
- (void)refresh:(Screen *)screen scale:(CGFloat)scale;
- (void)clearSelection;
- (void)activateRow:(int)y screen:(Screen *)screen;
- (void)toggleRow:(int)y screen:(Screen *)screen;
- (void)observeTerminalEvent:(NSEvent *)event atPoint:(NSPoint)point;
- (void)selectMarker:(id)sender;
- (void)toggleFold:(id)sender;
- (void)showInfo:(id)sender;
- (void)showCopyMenu:(id)sender;
- (void)showSettings:(id)sender;
- (NSMenu *)settingsMenu;
@end

static Window *
command_blocks_pane(OSWindow *osw, id_type pane_id, BOOL *visible) {
    for (unsigned t = 0; t < osw->num_tabs; ++t) {
        Tab *tab = osw->tabs + t;
        for (unsigned i = 0; i < tab->num_windows; ++i) {
            Window *pane = tab->windows + i;
            if (pane->id == pane_id) {
                *visible = t == osw->active_tab && pane->visible && pane->render_data.screen;
                return pane;
            }
        }
    }
    *visible = NO;
    return NULL;
}

static BOOL
command_blocks_available(Screen *screen) {
    return screen && screen->command_blocks_enabled && screen->linebuf == screen->main_linebuf &&
        screen->modes.mouse_tracking_mode == NO_TRACKING && !screen->paused_rendering.expires_at;
}

static CGFloat
command_blocks_gutter_padding(const Window *pane, CGFloat scale) {
    // spaces.left includes margins and borders. Only real padding belongs to the pane interior.
    CGFloat padding = ((CGFloat)pane->padding.left + pane->size_mismatch_padding.left) / scale;
    return MIN(14, MAX(0, padding - 3));
}

static int
command_blocks_prompt_text_row(Screen *screen, int start, int output) {
    Line line = {.text_cache = screen->text_cache};
    for (int row = start; row < output; ++row) {
        if (row < 0) historybuf_init_line(screen->historybuf, -(row + 1), &line);
        else linebuf_init_line_at(screen->main_linebuf, (index_type)row, &line);
        for (index_type x = 0; x < line.xnum; ++x) {
            const CPUCell *cell = line.cpu_cells + x;
            char_type ch = cell_first_char(cell, screen->text_cache);
            if (ch && ch != ' ' && ch != '\t' && ch != 0xa0 && ch != 0x200b && ch != 0x200c && ch != 0x200d && ch != 0xfeff) return row;
        }
    }
    return start; // An empty editable prompt still needs its marker.
}

static int
command_blocks_editing_row(Screen *screen) {
    int y = screen_command_row_to_visual(screen, (int)screen->cursor->y);
    if (y < 0 || y >= (int)screen->lines) return INT_MIN;
    for (; y >= 0; --y) {
        int start, output, end;
        if (screen_command_block_at(screen, y, &start, &output, &end))
            return output == end && !(screen_command_block_flags(screen, start) & 4) ? y : INT_MIN;
    }
    return INT_MIN;
}

static int
command_blocks_click_row(Screen *screen, int y) {
    int start, output, end;
    if (y < 0 || y >= (int)screen->lines || screen_command_block_at(screen, y, &start, &output, &end)) return y;
    int editing_y = command_blocks_editing_row(screen);
    return editing_y != INT_MIN && y >= editing_y ? editing_y : y;
}

static NSButton *
command_blocks_button(NSString *title, NSString *symbol, id target, SEL action) {
    KittyCommandMarker *button = [[[KittyCommandMarker alloc] initWithFrame:NSZeroRect] autorelease];
    button.title = title; button.target = target; button.action = action;
    button.bordered = NO; button.bezelStyle = NSBezelStyleRegularSquare;
    button.toolTip = title; button.accessibilityLabel = title;
    button.font = [NSFont systemFontOfSize:11];
    if (@available(macOS 11.0, *)) {
        button.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:title];
        button.imagePosition = NSImageOnly;
    }
    [button setRefusesFirstResponder:YES];
    return button;
}

static void
command_blocks_symbol(NSButton *button, NSString *title, NSString *symbol) {
    if ([button.toolTip isEqualToString:title]) return;
    button.toolTip = title; button.accessibilityLabel = title;
    if (@available(macOS 11.0, *)) button.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:title];
    else button.title = title;
}

static NSString *
command_blocks_text(Screen *screen, int start, int end) {
    PyGILState_STATE gil = PyGILState_Ensure();
    PyObject *text = screen_command_block_text(screen, start, end);
    NSString *result = nil;
    if (text) {
        Py_ssize_t size;
        const char *utf8 = PyUnicode_AsUTF8AndSize(text, &size);
        if (utf8) result = [[[NSString alloc] initWithBytes:utf8 length:(NSUInteger)size encoding:NSUTF8StringEncoding] autorelease];
        Py_DECREF(text);
    }
    if (PyErr_Occurred()) { PyErr_Print(); }
    PyGILState_Release(gil);
    return result;
}

static NSDictionary *
command_blocks_info(Screen *screen, int y) {
    PyGILState_STATE gil = PyGILState_Ensure();
    PyObject *info = screen_command_block_info(screen, y);
    NSMutableDictionary *result = nil;
    if (info && PyDict_Check(info)) {
        result = [NSMutableDictionary dictionaryWithCapacity:9];
        PyObject *key, *value; Py_ssize_t position = 0;
        while (PyDict_Next(info, &position, &key, &value)) {
            const char *name = PyUnicode_AsUTF8(key);
            if (!name) break;
            id converted = NSNull.null;
            if (PyUnicode_Check(value)) {
                Py_ssize_t size;
                const char *utf8 = PyUnicode_AsUTF8AndSize(value, &size);
                if (!utf8) break;
                converted = [[[NSString alloc] initWithBytes:utf8 length:(NSUInteger)size encoding:NSUTF8StringEncoding] autorelease];
            } else if (PyLong_Check(value)) converted = @(PyLong_AsLongLong(value));
            else if (PyFloat_Check(value)) converted = @(PyFloat_AsDouble(value));
            result[@(name)] = converted;
        }
    }
    Py_XDECREF(info);
    if (PyErr_Occurred()) { PyErr_Print(); result = nil; }
    PyGILState_Release(gil);
    return result;
}

@interface KittyCommandInfoView : NSView
- (id)initWithInfo:(NSDictionary *)info target:(id)target;
@end
@implementation KittyCommandInfoView
- (BOOL)isFlipped { return YES; }
- (NSTextField *)field:(NSString *)value identifier:(NSString *)identifier frame:(NSRect)frame {
    NSTextField *field = [[[NSTextField alloc] initWithFrame:frame] autorelease];
    field.identifier = identifier; field.stringValue = value;
    field.editable = NO; field.selectable = YES; field.bezeled = NO; field.drawsBackground = NO;
    field.font = [NSFont systemFontOfSize:12]; field.textColor = NSColor.labelColor;
    field.lineBreakMode = NSLineBreakByTruncatingMiddle; field.toolTip = value;
    [self addSubview:field];
    return field;
}
- (void)row:(NSString *)label value:(NSString *)value identifier:(NSString *)identifier y:(CGFloat)y copy:(SEL)action target:(id)target {
    NSTextField *title = [self field:label identifier:nil frame:NSMakeRect(20, y, 84, 20)];
    title.font = [NSFont systemFontOfSize:12 weight:NSFontWeightSemibold]; title.selectable = NO;
    [self field:value identifier:identifier frame:NSMakeRect(104, y, action ? 242 : 276, 20)];
    if (action) {
        NSButton *button = command_blocks_button([@"Copy " stringByAppendingString:label.lowercaseString], @"doc.on.doc", target, action);
        button.frame = NSMakeRect(352, y - 3, 26, 24); [self addSubview:button];
    }
}
- (id)initWithInfo:(NSDictionary *)info target:(id)target {
    if ((self = [super initWithFrame:NSMakeRect(0, 0, 400, 218)])) {
        NSString *command = [info[@"command"] isKindOfClass:NSString.class] ? info[@"command"] : @"Not recorded";
        NSString *cwd = [info[@"cwd"] isKindOfClass:NSString.class] ? info[@"cwd"] : @"Not recorded";
        [self row:@"Command" value:command identifier:@"command" y:18 copy:@selector(copyCommandInfo:) target:target];
        [self row:@"Directory" value:cwd identifier:@"cwd" y:50 copy:NULL target:target];
        NSString *output = [NSString stringWithFormat:@"%@ bytes (%@ lines)", info[@"output_bytes"], info[@"output_lines"]];
        [self row:@"Output" value:output identifier:@"output" y:82 copy:@selector(copyOutput:) target:target];
        NSString *state = info[@"state"];
        id status = info[@"exit_status"], duration = info[@"duration"], started = info[@"started_at"];
        NSString *status_text = [state isEqualToString:@"editing"] ? @"Editing" :
            [state isEqualToString:@"running"] ? @"Running" : [status isKindOfClass:NSNumber.class] ? [status stringValue] : @"Not recorded";
        [self row:@"Return code" value:status_text identifier:@"status" y:114 copy:NULL target:target];
        if ([status isKindOfClass:NSNumber.class] && [state isEqualToString:@"finished"])
            ((NSTextField *)[self.subviews objectAtIndex:self.subviews.count - 1]).textColor =
                [status longLongValue] == 0 ? NSColor.systemGreenColor : NSColor.systemRedColor;
        NSString *elapsed = @"Not recorded";
        if ([duration isKindOfClass:NSNumber.class]) {
            unsigned long long milliseconds = (unsigned long long)llround(MAX(0, [duration doubleValue]) * 1000);
            elapsed = [NSString stringWithFormat:@"%llu:%02llu.%03llu", milliseconds / 60000, milliseconds / 1000 % 60, milliseconds % 1000];
        }
        [self row:@"Duration" value:elapsed identifier:@"duration" y:146 copy:NULL target:target];
        NSString *start_text = @"Start time not recorded";
        if ([started isKindOfClass:NSNumber.class]) {
            NSDateFormatter *formatter = [[[NSDateFormatter alloc] init] autorelease];
            formatter.dateStyle = NSDateFormatterMediumStyle; formatter.timeStyle = NSDateFormatterMediumStyle;
            start_text = [@"Started " stringByAppendingString:[formatter stringFromDate:[NSDate dateWithTimeIntervalSince1970:[started doubleValue]]]];
        }
        NSTextField *start = [self field:start_text identifier:@"started_at" frame:NSMakeRect(20, 184, 360, 20)];
        start.alignment = NSTextAlignmentCenter; start.font = [NSFont systemFontOfSize:11];
    }
    return self;
}
@end

@implementation KittyCommandBlocks
- (id)initWithFrame:(NSRect)frame {
    if ((self = [super initWithFrame:frame])) {
        selected_y = pending_y = INT_MIN;
        markers = [[NSMutableArray alloc] init];
        toolbar = [[KittyCommandToolbar alloc] initWithFrame:NSZeroRect];
        toolbar.hidden = YES;
        fold_button = [command_blocks_button(@"Collapse output", @"rectangle.compress.vertical", self, @selector(toggleFold:)) retain];
        info_button = [command_blocks_button(@"Command information", @"info.circle", self, @selector(showInfo:)) retain];
        copy_button = [command_blocks_button(@"Copy command text…", @"doc.on.doc", self, @selector(showCopyMenu:)) retain];
        settings_button = [command_blocks_button(@"Command selection settings…", @"gearshape", self, @selector(showSettings:)) retain];
        for (NSButton *button in @[fold_button, info_button, copy_button, settings_button])
            [toolbar addSubview:button];
        [self addSubview:toolbar];
        self.accessibilityLabel = @"Live terminal command controls";
    }
    return self;
}
- (BOOL)isFlipped { return YES; }
- (BOOL)isOpaque { return NO; }
- (BOOL)acceptsFirstResponder { return NO; }
- (void)viewDidMoveToWindow {
    [super viewDidMoveToWindow];
    if (terminal_event_monitor) { [NSEvent removeMonitor:terminal_event_monitor]; terminal_event_monitor = nil; }
    if (!self.window) return;
    __block KittyCommandBlocks *view = self;
    terminal_event_monitor = [NSEvent addLocalMonitorForEventsMatchingMask:
        NSEventMaskLeftMouseDown | NSEventMaskLeftMouseUp | NSEventMaskLeftMouseDragged | NSEventMaskScrollWheel
        handler:^NSEvent *(NSEvent *event) {
            if (!view || view.hidden || event.window != view.window) return event;
            NSPoint point = [view convertPoint:event.locationInWindow fromView:nil];
            if (event.type == NSEventTypeLeftMouseDown) {
                NSView *content = view.window.contentView;
                NSPoint root_point = [content.superview convertPoint:event.locationInWindow fromView:nil];
                if ([content hitTest:root_point] != view.superview) return event;
            }
            if (event.type == NSEventTypeLeftMouseDown || view->pending_content_click)
                [view observeTerminalEvent:event atPoint:point];
            return event;
        }];
}
- (void)dealloc {
    if (terminal_event_monitor) [NSEvent removeMonitor:terminal_event_monitor];
    [info_popover close]; [info_popover release];
    [markers release]; [toolbar release];
    [fold_button release]; [info_button release];
    [copy_button release]; [settings_button release];
    [super dealloc];
}
- (NSView *)hitTest:(NSPoint)point {
    if (self.hidden) return nil;
    NSPoint local = [self convertPoint:point fromView:self.superview];
    if (!NSPointInRect(local, self.bounds)) return nil;
    if (!toolbar.hidden && NSPointInRect(local, toolbar.frame)) return [super hitTest:point];
    for (KittyCommandMarker *marker in markers)
        if (!marker.hidden && NSPointInRect(local, marker.frame)) return marker;
    return nil;
}
- (void)clearSelection {
    has_selection = pending_content_click = NO;
    selected_y = pending_y = INT_MIN; selection_rect = NSZeroRect;
    toolbar.hidden = YES;
    [info_popover close];
    for (KittyCommandMarker *marker in markers) {
        marker->selected_block = NO;
        if (@available(macOS 10.14, *)) marker.contentTintColor = nil;
        marker.needsDisplay = YES;
    }
    self.needsDisplay = YES;
}
- (Screen *)liveScreen {
    OSWindow *osw = os_window_for_id(os_window_id);
    BOOL visible = NO;
    Window *pane = osw && osw->handle ? command_blocks_pane(osw, pane_id, &visible) : NULL;
    Screen *screen = pane && visible ? pane->render_data.screen : NULL;
    return command_blocks_available(screen) ? screen : NULL;
}
- (Screen *)selectedScreen {
    Screen *screen = [self liveScreen];
    if (!screen) { [self clearSelection]; return NULL; }
    CGFloat scale = self.window.backingScaleFactor;
    [self refresh:screen scale:scale > 0 ? scale : 1];
    if (!has_selection || selected_y == INT_MIN) return NULL;
    int start, output, end;
    if (!screen_command_block_at(screen, selected_y, &start, &output, &end) || start != selected_start) {
        [self clearSelection]; return NULL;
    }
    selected_output = output; selected_end = end;
    return screen;
}
- (void)refresh:(Screen *)screen scale:(CGFloat)scale {
    self.hidden = !screen->command_blocks_enabled;
    if (identity_screen != screen || columns != screen->columns || lines != screen->lines ||
        identity_generation != screen->command_blocks_generation || screen->search_history_added < history_added ||
        input_generation != screen->command_input_generation) {
        [self clearSelection];
    } else if (has_selection) {
        unsigned long long delta = screen->search_history_added - history_added;
        if (delta > INT_MAX || (long long)selected_start - (long long)delta < -(long long)screen->historybuf->count)
            [self clearSelection];
        else selected_start -= (int)delta;
    }
    identity_screen = screen; columns = screen->columns; lines = screen->lines;
    identity_generation = screen->command_blocks_generation; history_added = screen->search_history_added;
    input_generation = screen->command_input_generation;
    const ColorProfile *profile = screen->color_profile;
    color_type background = colorprofile_to_color(profile, profile->overridden.default_bg, profile->configured.default_bg).rgb;
    BOOL dark = 0.299 * ((background >> 16) & 255) + 0.587 * ((background >> 8) & 255) + 0.114 * (background & 255) < 128;
    if (!theme_known || dark != dark_theme) {
        dark_theme = dark; theme_known = YES;
        self.appearance = [NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
    }
    cell_height = screen->cell_size.height / scale;
    pixel_offset = pixel_scroll_enabled(screen) ? rendered_pixel_scroll_offset_y(screen) / scale : 0;
    selected_y = INT_MIN;
    NSRect old_rect = selection_rect;
    selection_rect = NSZeroRect;
    if (!screen->command_blocks_enabled) {
        [self clearSelection];
        for (KittyCommandMarker *marker in markers) marker.hidden = YES;
        toolbar.hidden = YES;
        return;
    }
    NSUInteger used = 0;
    for (int y = pixel_offset > 0 ? -1 : 0; y < (int)screen->lines;) {
        int start, output, end;
        if (!screen_command_block_at(screen, y, &start, &output, &end)) { ++y; continue; }
        int next = y + 1;
        while (next < (int)screen->lines && screen_command_visual_to_row(screen, next) < end) ++next;
        if (has_selection && start == selected_start) {
            selected_y = y; selected_output = output; selected_end = end;
            CGFloat top = y < 0 || (y == 0 && pixel_offset == 0) ? 0 : text_top + y * cell_height + pixel_offset;
            CGFloat bottom = next == (int)screen->lines ? NSHeight(self.bounds) :
                MIN(NSHeight(self.bounds), text_top + next * cell_height + pixel_offset);
            int editing_y = output == end ? command_blocks_editing_row(screen) : INT_MIN;
            if (editing_y >= y && editing_y < next)
                bottom = NSHeight(self.bounds);
            selection_rect = NSMakeRect(0, top, NSWidth(self.bounds), MAX(0, bottom - top));
        }
        // Use the projection, not scrolled_by: folded rows have no visual height.
        int prompt_text_row = command_blocks_prompt_text_row(screen, start, output);
        int visual = screen_command_row_to_visual(screen, prompt_text_row);
        // An offscreen prompt must not acquire a new anchor in its visible output.
        if (visual >= (int)screen->lines) { y = next; continue; }
        KittyCommandMarker *marker;
        if (used == markers.count) {
            marker = (KittyCommandMarker *)command_blocks_button(@"Select command block", @"chevron.right", self, @selector(selectMarker:));
            marker->block_flags = UINT_MAX;
            [markers addObject:marker];
            [self addSubview:marker positioned:NSWindowBelow relativeTo:toolbar];
        } else marker = markers[used];
        ++used;
        marker->prompt_row = start; marker->viewport_y = y;
        unsigned flags = screen_command_block_flags(screen, start);
        if (marker->block_flags != flags) {
            NSString *label = flags & 1 ? @"Select collapsed command block" : @"Select command block";
            command_blocks_symbol(marker, label, flags & 1 ? @"ellipsis.rectangle" : @"chevron.right");
            marker->block_flags = flags;
            marker.needsDisplay = YES;
        }
        BOOL selected = has_selection && start == selected_start;
        if (marker->selected_block != selected) {
            marker->selected_block = selected;
            if (@available(macOS 10.14, *)) marker.contentTintColor = selected ? NSColor.controlAccentColor : nil;
            marker.needsDisplay = YES;
        }
        CGFloat marker_top = text_top + visual * cell_height + pixel_offset;
        CGFloat marker_y = MAX(0, marker_top);
        CGFloat marker_bottom = MIN(NSHeight(self.bounds), MIN(text_top + next * cell_height + pixel_offset, marker_top + MAX(16, cell_height)));
        CGFloat marker_width = MIN(12, NSWidth(self.bounds));
        CGFloat marker_x = MAX(0, text_left - marker_width - 2);
        marker.frame = NSMakeRect(marker_x, marker_y, marker_width, MAX(0, marker_bottom - marker_y));
        marker.hidden = NSHeight(marker.frame) <= 0;
        y = next;
    }
    for (NSUInteger i = used; i < markers.count; ++i) markers[i].hidden = YES;
    if (has_selection && selected_y == INT_MIN) {
        // Offscreen identities can survive scrolling, but no control may act on them.
        int visual = screen_command_row_to_visual(screen, selected_start);
        if (visual >= 0 && visual < (int)screen->lines) [self clearSelection];
    }
    toolbar.hidden = !has_selection || selected_y == INT_MIN || NSHeight(selection_rect) < 18;
    if (!toolbar.hidden) {
        unsigned flags = screen_command_block_flags(screen, selected_start);
        if (flags != selected_flags || !fold_button.toolTip.length) selected_flags = flags;
        command_blocks_symbol(fold_button, flags & 1 ? @"Expand output" : @"Collapse output", flags & 1 ? @"rectangle.expand.vertical" : @"rectangle.compress.vertical");
        fold_button.enabled = selected_output < selected_end;
        fold_button.hidden = info_button.hidden = copy_button.hidden = settings_button.hidden = NO;
        CGFloat available = MAX(0, NSWidth(self.bounds) - 22);
        CGFloat button_width = MIN(30, MAX(0, (available - 8) / 4));
        CGFloat width = MIN(available, button_width * 4 + 8);
        CGFloat height = MIN(30, NSHeight(selection_rect));
        CGFloat top = NSMinY(selection_rect);
        toolbar.frame = NSMakeRect(MAX(0, NSWidth(self.bounds) - width - 2), top, width, height);
        CGFloat x = 4;
        for (NSButton *button in toolbar.subviews) if (!button.hidden) {
            button.frame = NSMakeRect(x, 2, button_width, MAX(0, height - 4)); x += button_width;
        }
    }
    if (!NSEqualRects(old_rect, selection_rect)) { [info_popover close]; self.needsDisplay = YES; }
}
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    if (NSIsEmptyRect(selection_rect)) return;
    [[NSColor.labelColor colorWithAlphaComponent:dark_theme ? 0.14 : 0.08] setFill];
    CGFloat top = NSMinY(selection_rect), bottom = NSMaxY(selection_rect);
    CGFloat width = NSWidth(self.bounds);
    if (top > 0) NSRectFillUsingOperation(NSMakeRect(0, 0, width, top), NSCompositingOperationSourceOver);
    if (bottom < NSHeight(self.bounds))
        NSRectFillUsingOperation(NSMakeRect(0, bottom, width, NSHeight(self.bounds) - bottom), NSCompositingOperationSourceOver);
    [[NSColor.separatorColor colorWithAlphaComponent:0.62] setStroke];
    NSBezierPath *rules = [NSBezierPath bezierPath];
    if (top > 0) { [rules moveToPoint:NSMakePoint(0, top + 0.5)]; [rules lineToPoint:NSMakePoint(width, top + 0.5)]; }
    if (bottom < NSHeight(self.bounds)) { [rules moveToPoint:NSMakePoint(0, bottom - 0.5)]; [rules lineToPoint:NSMakePoint(width, bottom - 0.5)]; }
    rules.lineWidth = 1; [rules stroke];
}
- (void)activateRow:(int)y screen:(Screen *)screen {
    int start, output, end;
    if (!screen_command_block_at(screen, y, &start, &output, &end)) return;
    if (has_selection && selected_start != start) [info_popover close];
    has_selection = YES; selected_start = start; selected_output = output; selected_end = end;
    [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
    OSWindow *osw = os_window_for_id(os_window_id);
    if (osw) osw->needs_render = true;
    request_tick_callback();
}
- (void)toggleRow:(int)y screen:(Screen *)screen {
    [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
    int start, output, end;
    if (!screen_command_block_at(screen, y, &start, &output, &end)) return;
    if (has_selection && selected_start == start) [self clearSelection];
    else [self activateRow:y screen:screen];
}
- (void)selectMarker:(id)sender {
    KittyCommandMarker *marker = sender;
    Screen *screen = [self liveScreen];
    if (!screen) return;
    // The marker's row is meaningful only in the generation that drew it.
    if (identity_screen != screen || identity_generation != screen->command_blocks_generation || history_added != screen->search_history_added) {
        [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)]; return;
    }
    int start, output, end;
    if (!screen_command_block_at(screen, marker->viewport_y, &start, &output, &end) || start != marker->prompt_row) return;
    PyGILState_STATE gil = PyGILState_Ensure();
    call_boss(switch_focus_to_in_active_tab, "K", (unsigned long long)pane_id);
    [self toggleRow:marker->viewport_y screen:screen];
    PyGILState_Release(gil);
}
- (int)rowAtPoint:(NSPoint)point screen:(Screen *)screen {
    int first = pixel_offset > 0 ? -1 : 0;
    int y = (int)floor((point.y - text_top - pixel_offset) / cell_height);
    return command_blocks_click_row(screen, MAX(first, MIN((int)screen->lines - 1, y)));
}
- (void)observeTerminalEvent:(NSEvent *)event atPoint:(NSPoint)point {
    if (event.type == NSEventTypeScrollWheel) { pending_content_click = NO; pending_y = INT_MIN; return; }
    if (event.type == NSEventTypeLeftMouseDragged) {
        CGFloat dx = point.x - pointer_down.x, dy = point.y - pointer_down.y;
        if (dx * dx + dy * dy > 9) { pending_content_click = NO; pending_y = INT_MIN; }
        return;
    }
    if (event.type == NSEventTypeLeftMouseDown) {
        pending_content_click = NO; pending_y = INT_MIN;
        NSEventModifierFlags modifiers = event.modifierFlags & (NSEventModifierFlagShift | NSEventModifierFlagControl |
            NSEventModifierFlagOption | NSEventModifierFlagCommand);
        if (event.clickCount != 1 || modifiers || !NSPointInRect(point, self.bounds)) return;
        Screen *screen = [self liveScreen];
        if (!screen || cell_height <= 0) return;
        [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
        int y = [self rowAtPoint:point screen:screen], start, output, end;
        if (!screen_command_block_at(screen, y, &start, &output, &end)) return;
        pointer_down = point; pending_y = y; pending_start = start; pending_screen = screen;
        pending_generation = screen->command_blocks_generation; pending_history = screen->search_history_added;
        pending_input_generation = screen->command_input_generation;
        pending_scrolled_by = screen->scrolled_by; pending_pixel_offset = screen->pixel_scroll_offset_y;
        pending_content_click = YES;
        return;
    }
    if (event.type != NSEventTypeLeftMouseUp || !pending_content_click) return;
    pending_content_click = NO;
    Screen *screen = [self liveScreen];
    int y = screen && cell_height > 0 ? [self rowAtPoint:point screen:screen] : INT_MIN;
    int start, output, end;
    CGFloat dx = point.x - pointer_down.x, dy = point.y - pointer_down.y;
    if (screen && screen == pending_screen && dx * dx + dy * dy <= 9 && NSPointInRect(point, self.bounds) &&
        pending_generation == screen->command_blocks_generation && pending_input_generation == screen->command_input_generation &&
        pending_history == screen->search_history_added && pending_scrolled_by == screen->scrolled_by &&
        pending_pixel_offset == screen->pixel_scroll_offset_y && y == pending_y &&
        screen_command_block_at(screen, y, &start, &output, &end) && start == pending_start)
        [self toggleRow:y screen:screen];
    pending_y = INT_MIN;
}
- (void)performBlockAction:(const char *)action {
    PyGILState_STATE gil = PyGILState_Ensure();
    Screen *screen = [self selectedScreen];
    if (screen && screen_command_block_action(screen, selected_y, action)) {
        [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
        OSWindow *osw = os_window_for_id(os_window_id);
        if (osw) osw->needs_render = true;
        request_tick_callback();
    }
    PyGILState_Release(gil);
}
- (void)toggleFold:(id)sender { (void)sender; [self performBlockAction:"fold"]; }
- (void)copyPart:(NSInteger)part {
    Screen *screen = [self selectedScreen];
    if (!screen) return;
    NSString *text = command_blocks_text(screen, part == 1 ? selected_output : selected_start, part == 0 ? selected_output : selected_end);
    if (text) { [NSPasteboard.generalPasteboard clearContents]; [NSPasteboard.generalPasteboard setString:text forType:NSPasteboardTypeString]; }
}
- (void)copyCommandInfo:(id)sender {
    (void)sender;
    Screen *screen = [self selectedScreen];
    if (!screen) return;
    NSString *command = command_blocks_info(screen, selected_y)[@"command"];
    if (command) { [NSPasteboard.generalPasteboard clearContents]; [NSPasteboard.generalPasteboard setString:command forType:NSPasteboardTypeString]; }
}
- (void)copyInput:(id)sender { (void)sender; [self copyPart:0]; }
- (void)copyOutput:(id)sender { (void)sender; [self copyPart:1]; }
- (void)copyWhole:(id)sender { (void)sender; [self copyPart:2]; }
- (void)addMenuItem:(NSMenu *)menu title:(NSString *)title action:(SEL)action {
    NSMenuItem *item = [menu addItemWithTitle:title action:action keyEquivalent:@""];
    item.target = self;
}
- (void)showCopyMenu:(id)sender {
    if (![self selectedScreen]) return;
    NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"Copy command text"] autorelease];
    [self addMenuItem:menu title:@"Copy prompt + input" action:@selector(copyInput:)];
    [self addMenuItem:menu title:@"Copy output" action:@selector(copyOutput:)];
    [self addMenuItem:menu title:@"Copy whole command block" action:@selector(copyWhole:)];
    NSView *anchor = sender;
    [menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, NSHeight(anchor.bounds)) inView:anchor];
}
- (void)showInfo:(id)sender {
    (void)sender;
    Screen *screen = [self selectedScreen];
    if (!screen) return;
    NSDictionary *info = command_blocks_info(screen, selected_y);
    if (!info) return;
    [info_popover close]; [info_popover release]; info_popover = [[NSPopover alloc] init];
    info_popover.behavior = NSPopoverBehaviorTransient;
    NSViewController *controller = [[[NSViewController alloc] init] autorelease];
    controller.view = [[[KittyCommandInfoView alloc] initWithInfo:info target:self] autorelease];
    info_popover.contentViewController = controller;
    [info_popover showRelativeToRect:info_button.bounds ofView:info_button preferredEdge:NSMaxYEdge];
}
- (void)toggleControls:(id)sender {
    (void)sender;
    Screen *screen = [self liveScreen];
    if (!screen) return;
    PyGILState_STATE gil = PyGILState_Ensure();
    call_boss(toggle_command_selection, "K", (unsigned long long)pane_id);
    PyGILState_Release(gil);
    [self clearSelection];
    [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
    OSWindow *osw = os_window_for_id(os_window_id);
    if (osw) osw->needs_render = true;
    request_tick_callback();
}
- (NSMenu *)settingsMenu {
    Screen *screen = [self liveScreen];
    NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"Command selection"] autorelease];
    [self addMenuItem:menu title:@"Command selection" action:@selector(toggleControls:)];
    menu.itemArray[0].state = screen && screen->command_blocks_enabled ? NSControlStateValueOn : NSControlStateValueOff;
    return menu;
}
- (void)showSettings:(id)sender {
    NSView *anchor = sender;
    [[self settingsMenu] popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, NSHeight(anchor.bounds)) inView:anchor];
}
@end

static NSMutableDictionary<NSNumber *, KittyCommandBlocks *> *
command_blocks_for_window(NSWindow *window) {
    return objc_getAssociatedObject(window, kitty_command_blocks_key);
}

static NSRect
command_blocks_frame(KittyCommandBlocks *overlay, const Window *pane, NSRect bounds, BOOL flipped, CGFloat scale) {
    const WindowGeometry *g = &pane->render_data.geometry;
    // Match the terminal's mouse bounds: include inner padding, never margins or borders.
    CGFloat left = MAX(NSMinX(bounds), NSMinX(bounds) +
        ((CGFloat)g->left - pane->padding.left - pane->size_mismatch_padding.left) / scale);
    CGFloat right = MIN(NSMaxX(bounds), NSMinX(bounds) +
        ((CGFloat)g->right + pane->padding.right + pane->size_mismatch_padding.right) / scale);
    CGFloat top = MAX(0, ((CGFloat)g->top - pane->padding.top - pane->size_mismatch_padding.top) / scale);
    CGFloat bottom = MIN(NSHeight(bounds),
        ((CGFloat)g->bottom + pane->padding.bottom + pane->size_mismatch_padding.bottom) / scale);
    overlay->text_left = NSMinX(bounds) + g->left / scale - left;
    overlay->text_top = g->top / scale - top;
    overlay->gutter_width = command_blocks_gutter_padding(pane, scale);
    CGFloat height = MAX(0, bottom - top);
    CGFloat y = flipped ? NSMinY(bounds) + top : NSMaxY(bounds) - top - height;
    return NSMakeRect(left, y, MAX(0, right - left), height);
}

static void
position_command_blocks(OSWindow *osw) {
    if (!osw || !osw->handle) return;
    NSWindow *window = glfwGetCocoaWindow(osw->handle);
    NSMutableDictionary<NSNumber *, KittyCommandBlocks *> *overlays = command_blocks_for_window(window);
    if (osw->pane_animation.active) {
        for (KittyCommandBlocks *overlay in overlays.objectEnumerator) {
            overlay.hidden = YES;
            overlay->pending_content_click = NO; overlay->pending_y = INT_MIN;
            [overlay->info_popover close];
        }
        return;
    }
    // Instantiate controls lazily for every enabled visible pane, not just the focused one.
    if (osw->active_tab < osw->num_tabs) {
        Tab *tab = osw->tabs + osw->active_tab;
        for (unsigned i = 0; i < tab->num_windows; ++i) {
            Window *pane = tab->windows + i;
            if (!pane->visible || !command_blocks_available(pane->render_data.screen)) continue;
            if (!overlays) {
                overlays = [NSMutableDictionary dictionary];
                objc_setAssociatedObject(window, kitty_command_blocks_key, overlays, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
            }
            if (!overlays[@(pane->id)]) {
                KittyCommandBlocks *overlay = [[[KittyCommandBlocks alloc] initWithFrame:NSZeroRect] autorelease];
                overlay->os_window_id = osw->id; overlay->pane_id = pane->id;
                overlays[@(pane->id)] = overlay;
                // Native controls sit above the terminal but below an open search bar.
                KittySearchOverlay *search = search_overlays_for_window(window)[@(pane->id)];
                [window.contentView addSubview:overlay positioned:(search ? NSWindowBelow : NSWindowAbove) relativeTo:search];
            }
        }
    }
    NSMutableArray *removed = nil;
    for (NSNumber *key in overlays) {
        KittyCommandBlocks *overlay = overlays[key];
        BOOL visible = NO;
        Window *pane = command_blocks_pane(osw, key.unsignedLongLongValue, &visible);
        if (!pane) {
            [overlay clearSelection]; [overlay removeFromSuperview];
            if (!removed) removed = [NSMutableArray array];
            [removed addObject:key]; continue;
        }
        Screen *screen = pane->render_data.screen;
        if (!visible || !command_blocks_available(screen)) {
            [overlay clearSelection]; overlay.hidden = YES; continue;
        }
        CGFloat scale = window.backingScaleFactor > 0 ? window.backingScaleFactor : 1;
        NSRect frame = command_blocks_frame(overlay, pane, window.contentView.bounds, window.contentView.isFlipped, scale);
        if (NSIsEmptyRect(frame)) { overlay.hidden = YES; continue; }
        if (!NSEqualRects(overlay.frame, frame)) overlay.frame = frame;
        overlay.hidden = NO;
        [overlay refresh:screen scale:scale];
    }
    if (removed) [overlays removeObjectsForKeys:removed];
}

void
cocoa_update_command_blocks(id_type os_window_id, id_type window_id) {
    OSWindow *osw = os_window_for_id(os_window_id);
    if (!osw || !osw->handle) return;
    BOOL visible = NO;
    if (!command_blocks_pane(osw, window_id, &visible)) return;
    position_command_blocks(osw);
    osw->needs_render = true;
    request_tick_callback();
}
