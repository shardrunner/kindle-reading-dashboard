#!/usr/bin/env python
"""
Kindle Reading Dashboard — Calibre plugin.

Pulls the reading metadata a Kindle stores on-device over SSH (reading time,
pace/WPM, pace consistency std dev, percent progress, furthest page, words read,
vocabulary lookups, clippings count, book origin, read status) and writes it into
Calibre custom columns. Also syncs highlights to Calibre's annotations database
and launches the web dashboard.
"""
from calibre.customize import InterfaceActionBase

__license__ = "MIT"
__copyright__ = "zevisvei"


class KindleReadingPlugin(InterfaceActionBase):
    name = "Kindle Reading Dashboard"
    description = ("Import Kindle on-device reading metadata (time, pace, "
                   "progress, vocab lookups, clippings, read status) into custom "
                   "columns, sync highlights, and launch the web dashboard.")
    supported_platforms = ["windows", "osx", "linux"]
    author = "zevisvei"
    version = (1, 1, 0)
    minimum_calibre_version = (5, 0, 0)

    # the InterfaceAction lives in ui.py
    actual_plugin = "calibre_plugins.kindle_reading.ui:KindleReadingAction"

    def is_customizable(self):
        return True

    def config_widget(self):
        from calibre_plugins.kindle_reading.config import ConfigWidget
        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save_settings()
