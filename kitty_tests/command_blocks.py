#!/usr/bin/env python
# License: GPL v3

from types import SimpleNamespace
from unittest.mock import patch

from kitty.window import Window

from .base import BaseTest, parse_bytes


class TestCommandBlocks(BaseTest):
    def screen(self, cols=40, lines=12, scrollback=40):
        s = self.create_screen(cols=cols, lines=lines, scrollback=scrollback, options={'pixel_scroll': False})
        s.set_command_blocks_enabled(True)
        return s

    def emit(self, s, text):
        parse_bytes(s, text.encode())

    def command(self, s, name='one', output='alpha\r\nbeta\r\n'):
        self.emit(s, f'\x1b]133;A\a$ {name}\r\n\x1b]133;C\a{output}')

    def live_prompt(self, s):
        self.emit(s, '\x1b]133;D;0\a\x1b]133;A\a$ live')

    def visible_rows(self, s):
        return [s.command_visual_to_row(y) for y in range(s.lines)]

    def test_unmarked_output_and_editing_prompt_are_not_commands(self):
        s = self.screen()
        self.emit(s, 'unmarked output\r\n\x1b]133;A\a$ editing')
        self.assertIsNone(s.command_block_at(0))
        self.assertIsNone(s.command_block_at(1))
        self.assertFalse(s.command_block_action(1, 'fold'))
        self.assertFalse(s.command_block_action(0, 'bookmark'))

    def test_copy_ranges_reject_evicted_and_reversed_rows(self):
        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        for start, end in ((-1, 1), (0, s.lines + 1), (3, 1)):
            with self.subTest(start=start, end=end), self.assertRaises(IndexError):
                s.command_block_text(start, end)
        self.ae(s.command_block_text(1, 1), '')

    def test_block_boundaries_and_exact_copy(self):
        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        self.ae(s.command_block_at(0), (0, 1, 3))
        self.ae(s.command_block_at(2), (0, 1, 3))
        self.ae(s.command_block_text(0, 1), '$ one\n')
        self.ae(s.command_block_text(1, 3), 'alpha\nbeta\n')
        self.ae(s.command_block_text(0, 3), '$ one\nalpha\nbeta\n')
        self.assertTrue(s.command_block_action(0, 'select'))
        self.ae(''.join(s.text_for_selection()).rstrip('\n'), '$ one\nalpha\nbeta')

    def test_no_output_and_duplicate_commands_stay_distinct(self):
        s = self.screen()
        self.emit(s, '\x1b]133;A\a$ cd\r\n\x1b]133;A\a$ cd\r\n')
        self.command(s, 'cd', 'done\r\n')
        self.live_prompt(s)
        self.ae(s.command_block_at(0), (0, 1, 1))
        self.ae(s.command_block_at(1), (1, 2, 2))
        self.assertTrue(s.command_block_action(0, 'bookmark'))
        self.ae(s.command_block_flags(0) & 2, 2)
        self.ae(s.command_block_flags(1) & 2, 0)
        self.ae(s.command_block_flags(2) & 2, 0)
        self.assertTrue(s.command_block_action(0, 'bookmark'))
        self.ae(s.command_block_flags(0) & 2, 0)

    def test_fold_preserves_original_text_and_row_mapping(self):
        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        before = s.command_block_text(0, 3)
        self.assertTrue(s.command_block_action(0, 'fold'))
        self.ae(s.command_block_flags(0) & 1, 1)
        self.ae(str(s.visual_line(s.command_row_to_visual(0))), '$ one')
        self.assertNotIn(1, self.visible_rows(s))
        self.assertNotIn(2, self.visible_rows(s))
        self.ae(s.command_block_text(0, 3), before)
        for y, row in enumerate(self.visible_rows(s)):
            if -s.historybuf.count <= row < s.lines:
                self.ae(s.command_row_to_visual(row), y)
        self.assertTrue(s.command_block_action(s.command_row_to_visual(0), 'select'))
        self.ae(''.join(s.text_for_selection()).rstrip('\n'), before.rstrip('\n'))
        self.assertTrue(s.command_block_action(s.command_row_to_visual(0), 'expand'))
        self.ae(s.command_block_flags(0) & 1, 0)
        self.ae([str(s.visual_line(y)) for y in range(4)], ['$ one', 'alpha', 'beta', '$ live'])

    def test_running_output_remains_folded_and_copyable(self):
        s = self.screen()
        self.command(s, output='first\r\n')
        self.assertTrue(s.command_block_action(0, 'fold'))
        self.emit(s, 'second\r\nthird\r\n')
        self.live_prompt(s)
        self.ae(s.command_block_at(s.command_row_to_visual(0)), (0, 1, 4))
        self.assertFalse({1, 2, 3}.intersection(self.visible_rows(s)))
        self.ae(s.command_block_text(1, 4), 'first\nsecond\nthird\n')
        prompt_y = s.command_row_to_visual(4)
        self.assertTrue(0 <= prompt_y < s.lines)
        self.ae(str(s.visual_line(prompt_y)), '$ live')

    def test_wrapped_unicode_and_secondary_prompt(self):
        s = self.screen(cols=8)
        self.emit(s, '\x1b]133;A\a$ 界界abcd\r\n\x1b]133;A;k=s\a> next\r\n\x1b]133;C\ae\u0301😀\r\n')
        self.live_prompt(s)
        block = s.command_block_at(0)
        self.assertIsNotNone(block)
        start, output, end = block
        self.ae(s.command_block_text(start, output), '$ 界界abcd\n> next\n')
        self.ae(s.command_block_text(output, end), 'e\u0301😀\n')
        self.assertTrue(s.command_block_action(0, 'fold'))
        self.assertTrue(s.command_row_to_visual(output) < 0 or s.command_row_to_visual(output) >= s.lines)

    def test_normal_selection_and_search_follow_folded_rows(self):
        s = self.screen()
        self.command(s)
        self.command(s, 'two', 'visible\r\n')
        self.live_prompt(s)
        self.assertTrue(s.command_block_action(0, 'fold'))
        y = s.command_row_to_visual(4)
        self.assertTrue(0 <= y < s.lines)
        s.start_selection(0, y)
        s.update_selection(7, y)
        self.ae(''.join(s.text_for_selection()), 'visible')
        selection = s.current_selections()
        self.assertTrue(all(cell & 1 for cell in selection[y * s.columns:y * s.columns + 7]))
        # Navigating search to hidden output must reveal it, not highlight a different row.
        s.set_search_matches(((1, 0, 1, 5),), current=0)
        self.ae(s.command_block_flags(0) & 1, 0)
        y = s.command_row_to_visual(1)
        self.ae(str(s.visual_line(y)), 'alpha')
        selection = s.current_selections()
        self.assertTrue(all(cell & 96 for cell in selection[y * s.columns:y * s.columns + 5]))


    def test_mouse_tracking_temporarily_restores_terminal_coordinates(self):
        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        self.assertTrue(s.command_block_action(0, 'fold'))
        self.emit(s, '\x1b[?1000h')
        self.ae(self.visible_rows(s), list(range(s.lines)))
        self.ae(str(s.visual_line(1)), 'alpha')
        self.emit(s, '\x1b[?1000l')
        self.assertNotIn(1, self.visible_rows(s))
        s.reset()
        self.assertFalse(any(s.command_block_flags(row) & 3 for row in range(-s.historybuf.count, s.lines)))
        self.ae(self.visible_rows(s), list(range(s.lines)))

    def test_scrolled_block_selection_and_bookmark_navigation(self):
        s = self.screen(lines=4)
        for i in range(5):
            self.command(s, str(i), f'o{i}\r\n')
        self.live_prompt(s)
        s.scroll_to_absolute(s.historybuf.count)
        block = s.command_block_at(0)
        self.assertIsNotNone(block)
        start, output, end = block
        self.ae(s.command_block_text(start, end), '$ 0\no0\n')
        self.assertTrue(s.command_block_action(0, 'bookmark'))
        s.scroll_to_absolute(0)
        self.assertTrue(s.command_next_bookmark(-1))
        y = s.command_row_to_visual(start)
        self.assertTrue(0 <= y < s.lines)
        self.assertTrue(s.command_block_action(y, 'select'))
        self.ae(''.join(s.text_for_selection()).rstrip('\n'), '$ 0\no0')
        self.ae(s.command_block_flags(start) & 2, 2)

    def test_flags_follow_resize_and_scrolling_not_command_text(self):
        s = self.screen(cols=20, lines=6)
        self.command(s, 'same', 'long enough to wrap after resizing\r\n')
        self.command(s, 'same', 'other\r\n')
        self.live_prompt(s)
        s.scroll_to_absolute(s.historybuf.count)
        first = s.command_block_at(0)
        self.assertIsNotNone(first)
        self.assertTrue(s.command_block_action(0, 'bookmark'))
        self.assertTrue(s.command_block_action(0, 'fold'))
        s.resize(6, 10)
        s.scroll_to_absolute(s.historybuf.count)
        marked = []
        for row in range(-s.historybuf.count, s.lines):
            if s.command_block_flags(row) & 2:
                marked.append(row)
        self.ae(len(marked), 1)
        self.ae(s.command_block_flags(marked[0]) & 3, 3)
        self.assertIn('$ same', s.command_block_text(marked[0], marked[0] + 1))

    def test_eviction_does_not_attach_flags_to_new_commands(self):
        s = self.screen(lines=3, scrollback=3)
        self.command(s, 'old', 'old-output\r\n')
        self.assertTrue(s.command_block_action(0, 'bookmark'))
        self.assertTrue(s.command_block_action(0, 'fold'))
        for i in range(10):
            self.command(s, str(i), f'new{i}\r\n')
        self.live_prompt(s)
        self.assertFalse(any(s.command_block_flags(row) & 3 for row in range(-s.historybuf.count, s.lines)))
        self.assertFalse(s.command_next_bookmark(-1))
        s.scroll_to_absolute(s.historybuf.count)
        self.assertNotIn('old-output', ''.join(str(s.visual_line(y)) for y in range(s.lines)))

    def test_disabled_and_alternate_screen_do_not_project_rows(self):
        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        self.assertTrue(s.command_block_action(0, 'fold'))
        s.set_command_blocks_enabled(False)
        self.ae(self.visible_rows(s), list(range(s.lines)))
        self.ae(str(s.visual_line(1)), 'alpha')
        s.set_command_blocks_enabled(True)
        s.toggle_alt_screen()
        s.draw('application')
        self.ae(self.visible_rows(s), list(range(s.lines)))
        self.assertIsNone(s.command_block_at(0))
        self.ae(str(s.visual_line(0)), 'application')
        s.toggle_alt_screen()
        self.assertNotIn(1, self.visible_rows(s))

    def test_window_action_toggles_inline_controls_without_launching(self):
        s = self.screen()
        window = SimpleNamespace(screen=s, os_window_id=7, id=11)
        with patch('kitty.window.is_macos', True), patch('kitty.fast_data_types.cocoa_update_command_blocks', create=True) as update:
            Window.show_command_blocks(window)
            self.assertFalse(s.command_blocks_enabled)
            Window.show_command_blocks(window)
            self.assertTrue(s.command_blocks_enabled)
        self.ae(update.call_args_list[0].args, (7, 11))
