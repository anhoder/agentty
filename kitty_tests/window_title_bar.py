#!/usr/bin/env python
# License: GPL v3 Copyright: 2026, kitty contributors

from unittest.mock import patch

from kitty.types import WindowGeometry
from kitty.window import Window
from kitty.window_title_bar import WindowTitleBarScreen, WindowTitleData

from .base import BaseTest


class TestWindowTitleBar(BaseTest):
    def title_bar(self, columns: int, **options: object) -> WindowTitleBarScreen:
        self.set_options({'window_title_template': '{title}', **options})
        bar = WindowTitleBarScreen(1, 10, 20)
        bar.layout(WindowGeometry(100, 40, 100 + columns * 10, 60, columns, 1))
        return bar

    def render(self, bar: WindowTitleBarScreen, title: str) -> str:
        # Never consult the user's custom title renderer or configuration files.
        with patch('kitty.window_title_bar._get_custom_draw_result', return_value=None):
            return bar.render(WindowTitleData(title, True, 1, 1), '')

    def test_titlebar_controls_preserve_title_alignment_and_hits(self):
        for alignment in ('left', 'center', 'right'):
            bar = self.title_bar(20, window_title_bar_align=alignment)
            self.render(bar, 'shell')
            line = str(bar.screen.line(0))
            self.assertTrue(line.startswith('::'))
            self.ae(line[17:20], ' … ')
            expected_start = {'left': 2, 'center': 7, 'right': 12}[alignment]
            self.ae(line.index('shell'), expected_start)
            for x, expected in ((100, 'handle'), (119, 'handle'), (120, 'title'), (269, 'title'), (270, 'menu'), (299, 'menu')):
                self.ae(bar.control_at(x, 50), expected)
            for x, y in ((99, 50), (300, 50), (150, 39), (150, 60)):
                self.assertIsNone(bar.control_at(x, y))
            window = object.__new__(Window)
            window._title_bar_screen = bar
            self.ae(window.title_bar_control_at(280, 50), 'menu')

    def test_titlebar_long_styled_wide_title_cannot_overwrite_controls(self):
        bar = self.title_bar(12)
        self.render(bar, '\x1b[1;31m界界界界界界界界')
        line = str(bar.screen.line(0))
        self.assertTrue(line.startswith('::'))
        self.assertTrue(line.rstrip().endswith(' …'))
        self.assertIn('…', line[2:-2])
        self.assertFalse(bar.screen.line(0).cursor_from(0).bold)
        self.assertFalse(bar.screen.line(0).cursor_from(10).bold)
        self.ae(bar.control_at(195, 50), 'menu')
        # Redrawing a short title removes all of the previous clipped title.
        self.render(bar, 'x')
        self.assertNotIn('界', str(bar.screen.line(0)))

    def test_titlebar_narrow_panes_keep_menu_reachable(self):
        for columns in range(1, 7):
            bar = self.title_bar(columns)
            geometry = bar.geometry
            self.render(bar, 'long title')
            self.ae(bar.screen.columns, columns)
            self.ae(bar.control_at(100 + columns * 10 - 1, 50), 'menu')
            self.ae(bar.geometry, geometry)
            self.assertIn('…', str(bar.screen.line(0)))

    def test_titlebar_empty_template_remains_hidden(self):
        bar = self.title_bar(20, window_title_template='')
        self.ae(self.render(bar, 'shell'), '')
        self.assertIsNone(bar.control_at(280, 50))
        self.ae(str(bar.screen.line(0)).strip(), '')
