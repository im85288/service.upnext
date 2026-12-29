# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

import sys
from importlib import import_module
from threading import Timer
from time import monotonic

import xbmc


def test_script():
    import_module('script_entry')


def test_service():
    # The service runs until Kodi asks it to stop. Kodi then ends it by force after 5 seconds
    kodi_stops = xbmc.Monitor._aborted  # pylint: disable=protected-access
    sys.modules.pop('service_entry', None)
    timer = Timer(3, kodi_stops.set)
    started = monotonic()
    timer.start()
    try:
        import_module('service_entry')
        assert 2.9 < monotonic() - started < 3 + 5
    finally:
        timer.cancel()
        kodi_stops.clear()
