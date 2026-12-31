# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Users post their Kodi log for help, so file paths, art and an add-on's play data must stay out of it"""

import pytest
import api
import monitor
import playbackmanager
import utils
from playitem import PlayItem
from test_playbackmanager import PlayerStub, Stub

SECRET = 'hunter2'
FILE = 'smb://viewer:%s@nas.example/Show/episode.mkv' % SECRET
EPISODE = {
    'episodeid': 12, 'showtitle': 'Example Show', 'season': 1, 'episode': 2, 'title': 'Second', 'file': FILE,
    # Kodi keeps the path URL-encoded in the art
    'art': {'thumb': 'image://video@smb%%3a%%2f%%2fviewer%%3a%s%%40nas.example%%2fepisode.mkv/' % SECRET},
}


@pytest.fixture
def logged(monkeypatch):
    """Everything that reaches Kodi's log with debug logging on"""
    lines = []
    monkeypatch.setattr(utils, 'getCondVisibility', lambda condition: True)
    monkeypatch.setattr(utils, 'xlog', lambda msg, level: lines.append(msg))
    return lines


def assert_private(lines, *expected):
    text = '\n'.join(lines)
    assert SECRET not in text and 'nas.example' not in text
    for part in expected:
        assert part in text


def make_api(monkeypatch, data):
    monkeypatch.setattr(api, 'jsonrpc', lambda **kwargs: {})
    monkeypatch.setattr(api, 'event', lambda **kwargs: None)
    instance = object.__new__(api.Api)
    instance.__dict__ = {'data': data, 'encoding': 'base64'}
    return instance


@pytest.mark.parametrize('play', [
    {'play_url': 'plugin://plugin.video.example/play?token=%s' % SECRET}, {'play_info': {'token': SECRET}},
], ids=['play_url', 'play_info'])
def test_addon_data(monkeypatch, logged, play):
    instance = make_api(monkeypatch, {})
    instance.addon_data_received(dict(play, id='example_play_action', current_episode=EPISODE, next_episode=EPISODE))
    # What Up Next uses is still complete
    assert instance.handle_addon_lookup_of_current_episode() is EPISODE
    assert instance.handle_addon_lookup_of_next_episode() is EPISODE
    instance.play_addon_item()
    assert_private(logged, list(play)[0], 'Example Show', 'Second')
    assert len(logged) == 4


def test_playlist_item(monkeypatch, logged):
    item = object.__new__(PlayItem)
    item.__dict__ = {'api': make_api(monkeypatch, {})}
    episode = item._episode_for_playlist_item(dict(EPISODE, id=12, type='episode'), None)  # pylint: disable=protected-access
    assert episode['file'] == FILE
    assert_private(logged, 'Next item in playlist', 'Second')


@pytest.mark.parametrize('addon_episode', [None, {'title': 'Other', 'season': 3, 'episode': 4}])
def test_url_as_label(monkeypatch, logged, addon_episode):
    """Kodi uses the whole URL as the label of an item queued without a list item"""
    monkeypatch.setattr(api, 'localize', lambda number: 'Next Episode' if number == 30049 else '')
    item = object.__new__(PlayItem)
    item.__dict__ = {'api': make_api(monkeypatch, {})}
    episode = item._episode_for_playlist_item(  # pylint: disable=protected-access
        {'id': -1, 'type': 'unknown', 'title': '', 'label': FILE, 'file': FILE, 'season': 1, 'episode': 2}, addon_episode)
    assert episode['title'] == 'Next Episode'  # the popup shows it
    assert_private(logged, 'Next item in playlist', 'Next Episode', *(['Other'] if addon_episode else []))


@pytest.mark.parametrize('label', ['Example.Show.S01E02.mkv', 'Part 1: The Start', ''])
def test_other_labels_stay(label):
    assert api.playlist_item_as_episode({'title': '', 'label': label})['title'] == label


def test_now_playing(monkeypatch, logged):
    instance = make_api(monkeypatch, {})
    playing = {'result': {'item': {'id': 12, 'type': 'episode', 'label': FILE}}}
    monkeypatch.setattr(api, 'jsonrpc', lambda method, **kwargs: {'result': [{'playerid': 1}]} if 'Active' in method else playing)
    assert instance.get_now_playing() is playing
    assert_private(logged, 'episode 12')


def test_next_episode(monkeypatch, logged):
    def no_playback():
        raise RuntimeError('Kodi is not playing any media file')

    manager = object.__new__(playbackmanager.PlaybackManager)
    manager.__dict__ = {
        'play_item': Stub(get_next=lambda: (EPISODE, 'library')), 'player': PlayerStub(getPlayingFile=no_playback),
        'state': Stub(playing_next=False),
    }
    monkeypatch.setattr(playbackmanager, 'get_setting_bool', lambda name: False)
    assert manager.launch_up_next() is False
    assert_private(logged, 'episode details', 'Second')


def make_monitor(**values):
    service = object.__new__(monitor.UpNextMonitor)
    service.__dict__ = values
    return service


def test_late_addon_data(logged):
    files = []
    service = make_monitor(_handled_without_data=FILE, player=PlayerStub(
        getPlayingFile=lambda: FILE, get_last_file=lambda: FILE, set_last_file=files.append))
    service.forget_file_handled_without_data()
    assert files == [None]
    assert_private(logged, 'Add-on data arrived')


def test_unreadable_addon_data(monkeypatch, logged):
    monkeypatch.setattr(monitor, 'decode_json', lambda data: (None, None))
    make_monitor().onNotification('plugin.video.example.SIGNAL', 'Other.upnext_data', '["%s"]' % SECRET)
    assert_private(logged, 'plugin.video.example', 'not JSON')


def test_summary_of_something_else():
    assert utils.episode_summary(None) is None
    assert utils.episode_summary(FILE) is None
