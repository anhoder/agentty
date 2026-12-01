#!/usr/bin/env python
# License: GPL v3

from time import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kitty.window import Window

from .base import BaseTest, parse_bytes


class TestCommandBlocks(BaseTest):
    def screen(self, cols=40, lines=12, scrollback=40, pixel_scroll=False):
        s = self.create_screen(cols=cols, lines=lines, scrollback=scrollback, options={'pixel_scroll': pixel_scroll})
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

    def test_unmarked_output_is_not_a_command_but_editing_prompt_is(self):
        s = self.screen()
        self.emit(s, 'unmarked output\r\n\x1b]133;A\a$ editing')
        self.assertIsNone(s.command_block_at(0))
        self.ae(s.command_block_at(1), (1, 2, 2))
        self.assertIsNone(s.command_block_at(2))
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
        self.assertFalse(s.command_block_action(0, 'fold'))
        self.assertFalse(s.command_block_action(1, 'fold'))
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

    def test_partial_top_command_selection_copy_and_folding(self):
        for folded in (False, True):
            with self.subTest(folded=folded):
                s = self.screen(lines=4, pixel_scroll=True)
                self.command(s, 'one', 'earlier\r\n')
                self.command(s, 'two')
                self.command(s, 'three', 'later\r\n')
                self.live_prompt(s)
                first = -s.historybuf.count
                if folded:
                    s.scroll_to_absolute(s.historybuf.count)
                    self.assertTrue(s.command_block_action(0, 'fold'))
                s.scroll_to_absolute(s.historybuf.count - 2 + 0.5)
                self.ae(s.pixel_scroll_offset_y, 10)
                # The clipped row belongs to a different command than row zero.
                self.ae(s.command_visual_to_row(-1), first if folded else first + 1)
                self.ae(s.command_visual_to_row(0), first + 2)
                self.ae(s.command_block_at(0), (first + 2, first + 3, first + 5))
                block = s.command_block_at(-1)
                self.ae(block, (first, first + 1, first + 2))
                start, output, end = block
                self.ae(s.command_block_text(start, output), '$ one\n')
                self.ae(s.command_block_text(output, end), 'earlier\n')
                self.ae(s.command_block_text(start, end), '$ one\nearlier\n')
                self.assertTrue(s.command_block_action(-1, 'select'))
                self.ae(''.join(s.text_for_selection()).rstrip('\n'), '$ one\nearlier')
                self.assertTrue(s.command_block_action(-1, 'expand' if folded else 'fold'))
                self.ae(s.command_block_flags(first) & 1, 0 if folded else 1)
                self.ae(s.command_block_flags(first + 2) & 1, 0)
                self.ae(s.command_block_text(start, end), '$ one\nearlier\n')

    def test_partial_top_command_bounds_and_paused_rendering(self):
        s = self.screen(lines=4, pixel_scroll=True)
        for name in ('one', 'two', 'three'):
            self.command(s, name, f'{name}-output\r\n')
        self.live_prompt(s)
        top = s.historybuf.count - 2
        for offset in (0, 0.5):
            with self.subTest(offset=offset):
                s.scroll_to_absolute(top + offset)
                self.ae(s.pixel_scroll_offset_y, 20 * offset)
                self.assertIsNotNone(s.command_block_at(0))
                outside = (-2, s.lines, s.lines + 1) if offset else (-2, -1, s.lines, s.lines + 1)
                for y in outside:
                    with self.subTest(y=y):
                        self.assertIsNone(s.command_block_at(y))
                        self.assertFalse(s.command_block_action(y, 'select'))
                        self.assertFalse(s.command_block_action(y, 'fold'))

        self.assertIsNotNone(s.command_block_at(-1))
        self.assertTrue(s.pause_rendering(True, 5000))
        for y in (-1, 0, s.lines - 1):
            with self.subTest(paused_y=y):
                self.assertIsNone(s.command_block_at(y))
                self.assertFalse(s.command_block_action(y, 'select'))
                self.assertFalse(s.command_block_action(y, 'fold'))
        self.assertTrue(s.pause_rendering(False))
        self.assertIsNotNone(s.command_block_at(-1))

        # A retained offset alone does not make the extra row visible.
        self.set_options({'pixel_scroll': False})
        self.ae(s.pixel_scroll_offset_y, 10)
        self.assertIsNone(s.command_block_at(-1))
        self.assertFalse(s.command_block_action(-1, 'select'))
        self.assertFalse(s.command_block_action(-1, 'fold'))
        self.assertIsNotNone(s.command_block_at(0))
        s.scroll_to_absolute(top + 0.5)
        self.ae(s.pixel_scroll_offset_y, 0)
        self.assertIsNone(s.command_block_at(-1))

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
        from functools import partial

        tab = SimpleNamespace(relayout=Mock())
        window = SimpleNamespace(screen=s, os_window_id=7, id=11, update_effective_padding=Mock(), tabref=lambda: tab)
        window.set_command_selection = partial(Window.set_command_selection, window)
        with patch('kitty.window.is_macos', True), patch('kitty.fast_data_types.cocoa_update_command_blocks', create=True) as update:
            Window.show_command_blocks(window)
            self.assertFalse(s.command_blocks_enabled)
            Window.show_command_blocks(window)
            self.assertTrue(s.command_blocks_enabled)
        self.ae(update.call_args_list[0].args, (7, 11))
        self.ae(tab.relayout.call_count, 2)
        self.ae(window.update_effective_padding.call_count, 2)

    def test_configuration_reenables_selection_without_launching(self):
        from kitty.config import load_config

        s = self.screen()
        self.command(s)
        self.live_prompt(s)
        window = SimpleNamespace(screen=s, os_window_id=7, id=11, update_effective_padding=lambda: None, tabref=lambda: None)
        for enabled in (False, True):
            opts = load_config(overrides=(f'command_selection {"yes" if enabled else "no"}',))
            with patch('kitty.window.is_macos', True), patch('kitty.window.get_options', return_value=opts), \
                    patch('kitty.fast_data_types.cocoa_update_command_blocks', create=True) as update:
                Window.apply_options(window, True)
            self.ae(s.command_blocks_enabled, enabled)
            self.ae(s.command_block_at(0), (0, 1, 3) if enabled else None)
            update.assert_called_once_with(7, 11)

    def test_command_icons_reserve_padding_when_configured_padding_is_zero(self):
        from kitty.config import load_config
        from kitty.window import EdgeWidths

        s = self.screen()
        for scale in (1, 2):
            for explicit, single, configured in ((None, -1, 0), (0, -1, 0), (None, 0, 8), (30, 0, 0)):
                opts = load_config(overrides=(f'window_padding_width {configured}', f'single_window_padding_width {single}'))
                padding = EdgeWidths()
                padding.left = explicit
                window = SimpleNamespace(screen=s, os_window_id=7, padding=padding,
                                         tabref=lambda: SimpleNamespace(has_single_window_visible=lambda: True))
                with patch('kitty.window.is_macos', True), patch('kitty.window.get_options', return_value=opts), \
                        patch('kitty.window.pt_to_px', side_effect=lambda value, _: round(value * scale)):
                    s.set_command_blocks_enabled(True)
                    self.ae(Window.effective_padding(window, 'left'), max(17, explicit or 0) * scale)
                    s.set_command_blocks_enabled(False)
                    expected = explicit if explicit is not None else single if single >= 0 else configured
                    self.ae(Window.effective_padding(window, 'left'), expected * scale)

    def test_editable_empty_wrapped_and_secondary_prompt_ranges(self):
        s = self.screen(cols=8)
        self.emit(s, '\x1b]133;A\a')
        self.ae(s.command_block_at(0), (0, 1, 1))
        self.ae(s.command_block_info(0), {
            'command': '', 'cwd': None, 'output_bytes': 0, 'output_lines': 0,
            'exit_status': None, 'duration': None, 'started_at': None, 'state': 'editing',
        })
        self.assertFalse(s.command_block_action(0, 'fold'))
        self.emit(s, '$ 界界abcd\r\n\x1b]133;A;k=s\a> next')
        for y in range(3):
            self.ae(s.command_block_at(y), (0, 3, 3))
        self.assertIsNone(s.command_block_at(3))
        self.ae(s.command_block_info(2)['command'], '$ 界界abcd\n> next')
        self.emit(s, '\r\n')
        self.assertIsNone(s.command_block_at(3))
        self.ae(s.command_block_at(0), (0, 3, 3))
        s = self.screen(cols=8)
        self.emit(s, '\x1b]133;A\a12345678')
        self.ae(s.command_block_at(0), (0, 1, 1))
        self.assertIsNone(s.command_block_at(1))
        self.emit(s, '9')
        self.ae(s.command_block_at(1), (0, 2, 2))
        self.ae(s.command_block_info(1)['command'], '123456789')

    def test_user_input_generation_excludes_output_and_device_replies(self):
        s = self.screen()
        generation = s.command_input_generation
        self.command(s)
        self.emit(s, '\x1b[5n\x1b[6n\x1b[c\x1b[?1004h')
        s.focus_changed(True)
        self.ae(s.command_input_generation, generation)
        s.paste_bytes(b'')
        self.ae(s.command_input_generation, generation)
        for enter in (lambda: s.paste_bytes(b'x'), lambda: s.paste(b'\xc3\xa9'),
                      lambda: s.test_update_overlay_text('字'), s.mark_command_input):
            enter()
            self.assertGreater(s.command_input_generation, generation)
            generation = s.command_input_generation
        s.test_update_overlay_text('')
        self.emit(s, 'child output\r\n\x1b]133;D;0\a')
        self.ae(s.command_input_generation, generation)

    def test_window_user_write_marks_input_without_launching(self):
        s = self.screen()
        window = SimpleNamespace(screen=s, id=11)
        generation = s.command_input_generation
        with patch('kitty.window.get_boss') as boss:
            needs_write = boss.return_value.child_monitor.needs_write
            needs_write.return_value = True
            Window.write_to_child(window, '')
            self.ae(s.command_input_generation, generation)
            needs_write.assert_not_called()
            Window.write_to_child(window, '界')
            needs_write.assert_called_once_with(11, '界'.encode())
            self.assertGreater(s.command_input_generation, generation)
            generation = s.command_input_generation
            data = memoryview(b'raw')
            Window.write_to_child(window, data)
            self.assertIs(needs_write.call_args.args[1], data)
            self.assertGreater(s.command_input_generation, generation)

    def test_command_info_counts_unicode_logical_output_lines(self):
        s = self.screen(cols=8)
        output = 'e\u0301😀界abcdefgh\ntail'
        self.command(s, output=output.replace('\n', '\r\n'))
        info = s.command_block_info(0)
        self.ae(info['command'], '$ one\n')
        self.ae(info['output_bytes'], len(output.encode()))
        self.ae(info['output_lines'], 2)
        self.ae(info['state'], 'running')
        self.assertIsNone(info['exit_status'])
        self.assertGreaterEqual(info['duration'], 0)
        self.assertGreater(info['started_at'], time() - 60)
        self.emit(s, '\r\n\x1b]133;D;7\a\x1b]133;A\a$ live')
        info = s.command_block_info(0)
        self.ae(info['output_bytes'], len((output + '\n').encode()))
        self.ae(info['output_lines'], 2)
        self.ae(info['exit_status'], 7)
        self.ae(info['state'], 'finished')
        self.ae(s.command_block_info(0)['duration'], info['duration'])

    def test_command_info_retains_decoded_command_and_historical_cwd(self):
        s = self.screen()
        self.emit(s, '\x1b]7;file://localhost/old%20dir/%E7%95%8C\a')
        self.emit(s, '\x1b]133;A\a$ shown\r\n\x1b]133;C;cmdline_url=echo%20%E7%95%8C\aout\r\n')
        self.emit(s, '\x1b]133;D;23\a\x1b]7;file://localhost/new\a')
        self.emit(s, '\x1b]133;A\a$ shown\r\n\x1b]133;C;cmdline="echo \\"quoted\\""\atwo\r\n')
        self.live_prompt(s)
        first = s.command_block_info(0)
        second = s.command_block_info(2)
        self.ae(first['command'], 'echo 界')
        self.ae(first['cwd'], '/old dir/界')
        self.ae(first['exit_status'], 23)
        self.ae(second['command'], 'echo "quoted"')
        self.ae(second['cwd'], '/new')
        self.ae(second['exit_status'], 0)
        self.ae(s.command_block_info(4)['cwd'], '/new')

    def test_command_info_unknown_status_and_unstarted_times_stay_unknown(self):
        s = self.screen()
        self.emit(s, '\x1b]133;A\a$ no output\r\n\x1b]133;D\a\x1b]133;A\a$ next')
        info = s.command_block_info(0)
        self.ae(info['state'], 'finished')
        for field in ('cwd', 'exit_status', 'duration', 'started_at'):
            self.assertIsNone(info[field])
        self.emit(s, '\r\n\x1b]133;C;cmdline_url=next\aout\r\n\x1b]133;D;invalid\a')
        info = s.command_block_info(1)
        self.assertIsNone(info['exit_status'])
        self.ae(info['state'], 'finished')
        self.assertGreaterEqual(info['duration'], 0)
        self.emit(s, '\x1b]133;A\a$ next')
        self.assertIsNone(s.command_block_info(1)['exit_status'])

    def test_command_info_scroll_eviction_clear_resize_and_reset_safety(self):
        s = self.screen(cols=20, lines=3, scrollback=3)
        self.emit(s, '\x1b]7;file://localhost/old\a')
        self.command(s, 'old', 'old\r\n')
        self.live_prompt(s)
        self.emit(s, '\r\n')
        s.scroll_to_absolute(s.historybuf.count)
        self.ae(s.command_block_info(0)['cwd'], '/old')
        for i in range(8):
            self.emit(s, f'\x1b]7;file://localhost/new{i}\a')
            self.command(s, str(i), f'out{i}\r\n')
            self.emit(s, '\x1b]133;D;0\a')
        self.emit(s, '\x1b]133;A\a$ live')
        s.scroll_to_absolute(s.historybuf.count)
        for y in range(s.lines):
            info = s.command_block_info(y)
            if info is not None:
                self.assertNotEqual(info['cwd'], '/old')
        s.scroll_to_absolute(0)
        s.clear_scrollback()
        s.resize(4, 10)
        for y in range(s.lines):
            info = s.command_block_info(y)
            if info is not None:
                self.assertIsNone(info['cwd'])
                self.assertIsNone(info['exit_status'])
        s.reset()
        self.assertIsNone(s.command_block_info(0))
        self.command(s, 'fresh', 'fresh\r\n')
        self.ae(s.command_block_info(0)['command'], '$ fresh\n')
        self.assertIsNone(s.command_block_info(0)['cwd'])
