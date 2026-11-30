// Live terminal command controls. Included by cocoa_window.m; no text/model snapshots.
static const void *kitty_command_blocks_key = &kitty_command_blocks_key;

@class KittyCommandBlocks;
@interface KittyCommandMarker : KittySearchButton {
@public
    int prompt_row, viewport_y;
    BOOL edge_marker;
    unsigned block_flags;
}
@end
@implementation KittyCommandMarker
- (void)drawRect:(NSRect)dirtyRect {
    if (!edge_marker) { [super drawRect:dirtyRect]; return; }
    [[NSColor.labelColor colorWithAlphaComponent:self.cell.highlighted ? 1 : 0.72] setFill];
    NSRectFill(NSInsetRect(self.bounds, 0, MAX(1, NSHeight(self.bounds) / 4)));
}
- (BOOL)acceptsFirstResponder { return NO; }
@end

@interface KittyCommandToolbar : NSView
@end
@implementation KittyCommandToolbar
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    [[NSColor.controlBackgroundColor colorWithAlphaComponent:0.96] setFill];
    [[NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:7 yRadius:7] fill];
    [[NSColor.separatorColor colorWithAlphaComponent:0.6] setStroke];
    [[NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds, 0.5, 0.5) xRadius:7 yRadius:7] stroke];
}
@end

@interface KittyCommandBlocks : NSView {
@public
    id_type os_window_id, pane_id;
    NSMutableArray<KittyCommandMarker *> *markers;
    KittyCommandToolbar *toolbar;
    NSButton *fold_button, *info_button, *share_button, *bookmark_button, *copy_button, *settings_button;
    NSPopover *info_popover;
    NSSharingServicePicker *share_picker;
    Screen *identity_screen; // Compared only; each operation resolves the live pane again.
    unsigned long long history_added, identity_generation;
    unsigned columns, lines;
    int selected_start, selected_output, selected_end, selected_y;
    BOOL has_selection;
    CGFloat cell_height, pixel_offset, gutter_width, text_left;
    BOOL theme_known, dark_theme;
    NSRect selection_rect;
    unsigned selected_flags;
}
- (void)refresh:(Screen *)screen scale:(CGFloat)scale;
- (void)clearSelection;
- (void)selectMarker:(id)sender;
- (void)toggleFold:(id)sender;
- (void)showInfo:(id)sender;
- (void)share:(id)sender;
- (void)toggleBookmark:(id)sender;
- (void)showCopyMenu:(id)sender;
- (void)showSettings:(id)sender;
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

@implementation KittyCommandBlocks
- (id)initWithFrame:(NSRect)frame {
    if ((self = [super initWithFrame:frame])) {
        selected_y = -1;
        markers = [[NSMutableArray alloc] init];
        toolbar = [[KittyCommandToolbar alloc] initWithFrame:NSZeroRect];
        toolbar.hidden = YES;
        fold_button = [command_blocks_button(@"Collapse output", @"rectangle.compress.vertical", self, @selector(toggleFold:)) retain];
        info_button = [command_blocks_button(@"Command information", @"info.circle", self, @selector(showInfo:)) retain];
        share_button = [command_blocks_button(@"Share command block", @"square.and.arrow.up", self, @selector(share:)) retain];
        bookmark_button = [command_blocks_button(@"Bookmark command", @"bookmark", self, @selector(toggleBookmark:)) retain];
        copy_button = [command_blocks_button(@"Copy command text…", @"doc.on.doc", self, @selector(showCopyMenu:)) retain];
        settings_button = [command_blocks_button(@"Command controls and bookmarks…", @"gearshape", self, @selector(showSettings:)) retain];
        for (NSButton *button in @[fold_button, info_button, share_button, bookmark_button, copy_button, settings_button])
            [toolbar addSubview:button];
        [self addSubview:toolbar];
        self.accessibilityLabel = @"Live terminal command controls";
    }
    return self;
}
- (BOOL)isFlipped { return YES; }
- (BOOL)isOpaque { return NO; }
- (BOOL)acceptsFirstResponder { return NO; }
- (void)dealloc {
    [info_popover close]; [info_popover release]; [share_picker release];
    [markers release]; [toolbar release];
    [fold_button release]; [info_button release]; [share_button release];
    [bookmark_button release]; [copy_button release]; [settings_button release];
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
    has_selection = NO; selected_y = -1; selection_rect = NSZeroRect;
    toolbar.hidden = YES;
    [info_popover close];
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
    if (!has_selection || selected_y < 0) return NULL;
    int start, output, end;
    if (!screen_command_block_at(screen, selected_y, &start, &output, &end) || start != selected_start) {
        [self clearSelection]; return NULL;
    }
    selected_output = output; selected_end = end;
    return screen;
}
- (void)refresh:(Screen *)screen scale:(CGFloat)scale {
    if (identity_screen != screen || columns != screen->columns || lines != screen->lines ||
        identity_generation != screen->command_blocks_generation || screen->search_history_added < history_added) {
        [self clearSelection];
    } else if (has_selection) {
        unsigned long long delta = screen->search_history_added - history_added;
        if (delta > INT_MAX || (long long)selected_start - (long long)delta < -(long long)screen->historybuf->count)
            [self clearSelection];
        else selected_start -= (int)delta;
    }
    identity_screen = screen; columns = screen->columns; lines = screen->lines;
    identity_generation = screen->command_blocks_generation; history_added = screen->search_history_added;
    const ColorProfile *profile = screen->color_profile;
    color_type background = colorprofile_to_color(profile, profile->overridden.default_bg, profile->configured.default_bg).rgb;
    BOOL dark = 0.299 * ((background >> 16) & 255) + 0.587 * ((background >> 8) & 255) + 0.114 * (background & 255) < 128;
    if (!theme_known || dark != dark_theme) {
        dark_theme = dark; theme_known = YES;
        self.appearance = [NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
    }
    cell_height = screen->cell_size.height / scale;
    pixel_offset = rendered_pixel_scroll_offset_y(screen) / scale;
    selected_y = -1;
    NSRect old_rect = selection_rect;
    selection_rect = NSZeroRect;
    NSUInteger used = 0;
    for (unsigned y = 0; y < screen->lines;) {
        int start, output, end;
        if (!screen_command_block_at(screen, (int)y, &start, &output, &end)) { ++y; continue; }
        unsigned next = y + 1;
        while (next < screen->lines && screen_command_visual_to_row(screen, (int)next) < end) ++next;
        if (has_selection && start == selected_start) {
            selected_y = (int)y; selected_output = output; selected_end = end;
            CGFloat top = MAX(0, y * cell_height - pixel_offset);
            CGFloat bottom = MIN(NSHeight(self.bounds), next * cell_height - pixel_offset);
            selection_rect = NSMakeRect(text_left + 1, top, MAX(0, NSWidth(self.bounds) - text_left - 2), MAX(0, bottom - top));
        }
        // Use the projection, not scrolled_by: folded rows have no visual height.
        int visual = screen_command_row_to_visual(screen, start);
        if (visual < 0) visual = (int)y; // A retained prompt clipped above the viewport.
        if (visual >= (int)screen->lines) { y = next; continue; }
        KittyCommandMarker *marker;
        if (used == markers.count) {
            marker = (KittyCommandMarker *)command_blocks_button(@"Select whole command block", @"chevron.right", self, @selector(selectMarker:));
            marker->block_flags = UINT_MAX;
            [markers addObject:marker];
            [self addSubview:marker positioned:NSWindowBelow relativeTo:toolbar];
        } else marker = markers[used];
        ++used;
        marker->prompt_row = start; marker->viewport_y = (int)y;
        unsigned flags = screen_command_block_flags(screen, start);
        if (marker->block_flags != flags) {
            NSString *label = flags & 2 ? @"Select bookmarked command block" : @"Select whole command block";
            command_blocks_symbol(marker, label, flags & 2 ? @"bookmark.fill" : @"chevron.right");
            marker->block_flags = flags;
        }
        marker->edge_marker = gutter_width < 12;
        CGFloat marker_y = MAX(0, visual * cell_height - pixel_offset);
        marker.frame = NSMakeRect(0, marker_y, MIN(gutter_width, NSWidth(self.bounds)), MIN(MAX(16, cell_height), MAX(0, NSHeight(self.bounds) - marker_y)));
        marker.hidden = NO;
        y = next;
    }
    for (NSUInteger i = used; i < markers.count; ++i) markers[i].hidden = YES;
    if (has_selection && selected_y < 0) {
        // Offscreen identities can survive scrolling, but no control may act on them.
        int visual = screen_command_row_to_visual(screen, selected_start);
        if (visual >= 0 && visual < (int)screen->lines) [self clearSelection];
    }
    toolbar.hidden = !has_selection || selected_y < 0 || NSIsEmptyRect(selection_rect);
    if (!toolbar.hidden) {
        unsigned flags = screen_command_block_flags(screen, selected_start);
        if (flags != selected_flags || !fold_button.toolTip.length) selected_flags = flags;
        command_blocks_symbol(fold_button, flags & 1 ? @"Expand output" : @"Collapse output", flags & 1 ? @"rectangle.expand.vertical" : @"rectangle.compress.vertical");
        command_blocks_symbol(bookmark_button, flags & 2 ? @"Remove command bookmark" : @"Bookmark command", flags & 2 ? @"bookmark.fill" : @"bookmark");
        fold_button.enabled = selected_output < selected_end;
        CGFloat available = MAX(0, NSWidth(self.bounds) - 22);
        BOOL compact = available < 196;
        info_button.hidden = share_button.hidden = bookmark_button.hidden = compact;
        CGFloat button_width = MIN(30, MAX(1, (available - 8) / (compact ? 3 : 6)));
        CGFloat width = MIN(available, button_width * (compact ? 3 : 6) + 8);
        CGFloat height = MIN(30, NSHeight(self.bounds));
        CGFloat top = MIN(NSMinY(selection_rect), MAX(0, NSHeight(self.bounds) - height));
        toolbar.frame = NSMakeRect(MAX(0, NSWidth(self.bounds) - width - 2), top, width, height);
        CGFloat x = 4;
        for (NSButton *button in toolbar.subviews) if (!button.hidden) {
            button.frame = NSMakeRect(x, 2, button_width, MAX(0, height - 4)); x += button_width;
        }
    }
    if (!NSEqualRects(old_rect, selection_rect)) self.needsDisplay = YES;
}
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    if (NSIsEmptyRect(selection_rect)) return;
    [[NSColor.labelColor colorWithAlphaComponent:0.4] setStroke];
    NSBezierPath *path = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(selection_rect, 0.5, 0.5) xRadius:3 yRadius:3];
    path.lineWidth = 1; [path stroke];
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
    if (screen_command_block_action(screen, marker->viewport_y, "select")) {
        has_selection = YES; selected_start = start; selected_output = output; selected_end = end;
        [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
        OSWindow *osw = os_window_for_id(os_window_id);
        if (osw) osw->needs_render = true;
        request_tick_callback();
    }
    PyGILState_Release(gil);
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
- (void)toggleBookmark:(id)sender { (void)sender; [self performBlockAction:"bookmark"]; }
- (void)copyPart:(NSInteger)part {
    Screen *screen = [self selectedScreen];
    if (!screen) return;
    NSString *text = command_blocks_text(screen, part == 1 ? selected_output : selected_start, part == 0 ? selected_output : selected_end);
    if (text) { [NSPasteboard.generalPasteboard clearContents]; [NSPasteboard.generalPasteboard setString:text forType:NSPasteboardTypeString]; }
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
    [info_popover close]; [info_popover release]; info_popover = [[NSPopover alloc] init];
    info_popover.behavior = NSPopoverBehaviorTransient;
    NSViewController *controller = [[[NSViewController alloc] init] autorelease];
    NSTextField *label = [[[NSTextField alloc] initWithFrame:NSMakeRect(12, 12, 286, 210)] autorelease];
    label.editable = NO; label.selectable = YES; label.bezeled = NO; label.drawsBackground = NO;
    label.font = [NSFont systemFontOfSize:12]; label.textColor = NSColor.labelColor;
    label.lineBreakMode = NSLineBreakByWordWrapping; label.maximumNumberOfLines = 0;
    label.stringValue = [NSString stringWithFormat:@"Retained rows %d through %d\nPrompt + input: %d terminal rows\nOutput: %d terminal rows\nScrollback retained: %u rows\n\nRow 0 is the live screen top; negative rows are scrollback. Exit status and duration are not available.",
        selected_start, selected_end - 1, selected_output - selected_start, selected_end - selected_output, screen->historybuf->count];
    NSView *content = [[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 310, 234)] autorelease];
    [content addSubview:label]; controller.view = content; info_popover.contentViewController = controller;
    NSView *anchor = info_button.hidden ? settings_button : info_button;
    [info_popover showRelativeToRect:anchor.bounds ofView:anchor preferredEdge:NSMaxYEdge];
}
- (void)share:(id)sender {
    (void)sender;
    Screen *screen = [self selectedScreen];
    if (!screen) return;
    NSString *text = command_blocks_text(screen, selected_start, selected_end);
    if (!text) return;
    [share_picker release]; share_picker = [[NSSharingServicePicker alloc] initWithItems:@[text]];
    NSView *anchor = share_button.hidden ? settings_button : share_button;
    [share_picker showRelativeToRect:anchor.bounds ofView:anchor preferredEdge:NSMaxYEdge];
}
- (void)navigateBookmark:(int)direction {
    PyGILState_STATE gil = PyGILState_Ensure();
    Screen *screen = [self liveScreen];
    if (screen && screen_command_next_bookmark(screen, direction)) {
        [self clearSelection];
        int start, output, end;
        if (screen_command_block_at(screen, 0, &start, &output, &end)) {
            has_selection = YES; selected_start = start; selected_output = output; selected_end = end;
            screen_command_block_action(screen, 0, "select");
        }
        [self refresh:screen scale:MAX(1, self.window.backingScaleFactor)];
        OSWindow *osw = os_window_for_id(os_window_id);
        if (osw) osw->needs_render = true;
        request_tick_callback();
    }
    PyGILState_Release(gil);
}
- (void)previousBookmark:(id)sender { (void)sender; [self navigateBookmark:-1]; }
- (void)nextBookmark:(id)sender { (void)sender; [self navigateBookmark:1]; }
- (void)hideControls:(id)sender {
    (void)sender;
    Screen *screen = [self liveScreen];
    if (screen) {
        PyGILState_STATE gil = PyGILState_Ensure();
        screen_set_command_blocks_enabled(screen, false);
        PyGILState_Release(gil);
        OSWindow *osw = os_window_for_id(os_window_id);
        if (osw) osw->needs_render = true;
        request_tick_callback();
    }
    [self clearSelection]; self.hidden = YES;
}
- (void)showSettings:(id)sender {
    if (![self selectedScreen]) return;
    NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"Command controls"] autorelease];
    if (info_button.hidden) {
        [self addMenuItem:menu title:@"Command information" action:@selector(showInfo:)];
        [self addMenuItem:menu title:@"Share command block…" action:@selector(share:)];
        [self addMenuItem:menu title:selected_flags & 2 ? @"Remove command bookmark" : @"Bookmark command" action:@selector(toggleBookmark:)];
        [menu addItem:NSMenuItem.separatorItem];
    }
    [self addMenuItem:menu title:@"Previous bookmarked command" action:@selector(previousBookmark:)];
    [self addMenuItem:menu title:@"Next bookmarked command" action:@selector(nextBookmark:)];
    [menu addItem:NSMenuItem.separatorItem];
    [self addMenuItem:menu title:@"Hide command controls" action:@selector(hideControls:)];
    NSView *anchor = sender;
    [menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0, NSHeight(anchor.bounds)) inView:anchor];
}
@end

static NSMutableDictionary<NSNumber *, KittyCommandBlocks *> *
command_blocks_for_window(NSWindow *window) {
    return objc_getAssociatedObject(window, kitty_command_blocks_key);
}

static void
position_command_blocks(OSWindow *osw) {
    if (!osw || !osw->handle) return;
    NSWindow *window = glfwGetCocoaWindow(osw->handle);
    NSMutableDictionary<NSNumber *, KittyCommandBlocks *> *overlays = command_blocks_for_window(window);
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
        const WindowGeometry *g = &pane->render_data.geometry;
        NSRect bounds = window.contentView.bounds;
        CGFloat padding = MIN(18, g->spaces.left / scale);
        CGFloat left = MAX(NSMinX(bounds), NSMinX(bounds) + g->left / scale - padding);
        overlay->text_left = NSMinX(bounds) + g->left / scale - left;
        overlay->gutter_width = overlay->text_left > 0 ? overlay->text_left : 3;
        CGFloat right = MIN(NSMaxX(bounds), NSMinX(bounds) + g->right / scale);
        CGFloat top = MAX(0, g->top / scale), bottom = MIN(NSHeight(bounds), g->bottom / scale);
        CGFloat height = MAX(0, bottom - top);
        if (right <= left || height <= 0) { overlay.hidden = YES; continue; }
        CGFloat y = window.contentView.isFlipped ? NSMinY(bounds) + top : NSMaxY(bounds) - top - height;
        NSRect frame = NSMakeRect(left, y, right - left, height);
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
