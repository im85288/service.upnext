# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Each popup style opens its own pair of windows, and every window the settings name exists"""

import os
import re
import xml.etree.ElementTree as ET
import pytest
from playbackmanager import POPUP_STYLES, popup_windows

SKIN = os.path.join('resources', 'skins', 'default', '1080i')
SETTINGS = ET.parse(os.path.join('resources', 'settings.xml')).getroot()


def setting(setting_id):
    return next(node for node in SETTINGS.iter('setting') if node.get('id') == setting_id)


@pytest.mark.parametrize('style, windows', [
    (0, ('script-upnext-upnext-simple.xml', 'script-upnext-stillwatching-simple.xml')),
    (1, ('script-upnext-upnext.xml', 'script-upnext-stillwatching.xml')),
    (2, ('script-upnext-upnext-classic.xml', 'script-upnext-stillwatching-classic.xml')),
])
def test_each_style_opens_its_windows(style, windows):
    assert popup_windows(style) == windows


def test_an_unknown_style_falls_back_to_fancy():
    assert popup_windows(7) == popup_windows(1)


def test_every_style_in_the_settings_has_windows_on_disk():
    values = [int(option.text) for option in setting('simpleMode').iter('option')]
    assert sorted(values) == sorted(POPUP_STYLES)
    for value in values:
        for window in popup_windows(value):
            assert os.path.isfile(os.path.join(SKIN, window)), window


def test_the_default_style_stays_fancy():
    # Saved settings keep their number, so a new style must not renumber the old ones
    assert setting('simpleMode').findtext('default') == '1'


def test_every_test_button_opens_a_window_on_disk():
    windows = [re.search(r'test_window,([^)]+)\)', node.findtext('data')).group(1)
               for node in SETTINGS.iter('setting') if node.get('type') == 'action' and node.get('id').startswith('test')]
    assert 'script-upnext-upnext-classic.xml' in windows and 'script-upnext-stillwatching-classic.xml' in windows
    for window in windows:
        assert os.path.isfile(os.path.join(SKIN, window)), window
