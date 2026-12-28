# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Stopping at the end of a season, for library episodes and add-ons"""

import pytest
import api
import playbackmanager
import playitem
from test_library_episodes import episode, kodi, library_api, make_play_item  # noqa: F401  pylint: disable=unused-import
from test_playbackmanager import Stub

# In Kodi's order, with a special between the seasons and one inside season 2
SHOW = [episode(1, 1, 1), episode(2, 1, 2), episode(3, 0, 1), episode(4, 2, 1), episode(5, 0, 2), episode(6, 2, 2)]


@pytest.fixture
def setting(monkeypatch):
    def switch(enabled=True):
        for module in (api, playitem):
            monkeypatch.setattr(module, 'get_setting_bool', lambda key: enabled if key == 'stopAtSeasonEnd' else False)
    return switch


def next_id(fake, current_id, episodes, include_watched=True):
    fake.episodes = episodes
    found = library_api().handle_kodi_lookup_of_episode(10, 'playing.mkv', include_watched, current_id)
    return (found or {}).get('episodeid')


@pytest.mark.parametrize('current_id,enabled,expected', [
    (1, True, 2),
    (2, True, 3),      # a special isn't a season's end
    (3, True, None),   # after it, season 1 is over
    (3, False, 4),
    (4, True, 5),      # a special in the middle of a season
    (5, True, 6),
])
def test_library_with_specials(kodi, setting, current_id, enabled, expected):  # noqa: F811  pylint: disable=redefined-outer-name
    setting(enabled)
    assert next_id(kodi, current_id, SHOW) == expected


@pytest.mark.parametrize('enabled,expected', [(True, None), (False, 4)])
def test_library_season_end(kodi, setting, enabled, expected):  # noqa: F811  pylint: disable=redefined-outer-name
    setting(enabled)
    assert next_id(kodi, 2, [item for item in SHOW if item['season']]) == expected


def test_library_season_end_after_watched_episodes(kodi, setting):  # noqa: F811  pylint: disable=redefined-outer-name
    # Only watched episodes are left in this season, so the next unwatched one is in the next season
    setting()
    episodes = [episode(1, 1, 1), episode(2, 1, 2, playcount=1), episode(4, 2, 1)]
    assert next_id(kodi, 1, episodes, include_watched=False) is None
    assert next_id(kodi, 1, episodes, include_watched=True) == 2


def test_specials_before_the_first_season(kodi, setting):  # noqa: F811  pylint: disable=redefined-outer-name
    setting()
    assert next_id(kodi, 9, [episode(9, 0, 1), episode(1, 1, 1)]) == 1


@pytest.mark.parametrize('current,upcoming,stops', [
    ({'season': 1}, {'season': 2}, True),
    ({'season': '1'}, {'season': '2'}, True),   # numbers can arrive as text
    ({'season': 1}, {'season': 1}, False),
    ({'season': 2}, {'season': 1}, False),
    ({'season': 1}, {'season': 0}, False),      # specials
    ({'season': 0}, {'season': 2}, False),
    ({}, {'season': 2}, False),                 # unknown seasons
    ({'season': 1}, {}, False),
    ({'season': ''}, {'season': 2}, False),
    ({'season': 'one'}, {'season': 2}, False),
    (None, {'season': 2}, False),
])
@pytest.mark.parametrize('enabled', [True, False])
def test_add_on_data(monkeypatch, setting, current, upcoming, stops, enabled):
    setting(enabled)
    data = {'current_episode': current, 'next_episode': dict(upcoming, episodeid=8), 'notification_offset': 100}
    found, source = make_play_item(monkeypatch, library_api(data)).get_next()
    assert source == 'addon'
    assert (found is None) is (stops and enabled)


def test_playlists_carry_on(monkeypatch, setting):
    setting()
    data = {'current_episode': {'season': 1}, 'next_episode': {'season': 2, 'episode': 1, 'title': 'New start'}}
    monkeypatch.setattr(playitem, 'playlist_item', lambda position: {'season': 2, 'episode': 1, 'title': 'New start', 'file': 'b.mkv'})
    found, source = make_play_item(monkeypatch, library_api(data), playlist_size=2).get_next()
    assert (found['title'], source) == ('New start', 'playlist')


@pytest.mark.parametrize('binge', [True, False])
@pytest.mark.parametrize('from_addon', [True, False])
def test_no_popup_and_nothing_queued_at_the_season_end(monkeypatch, kodi, setting, binge, from_addon):  # noqa: F811,E501  pylint: disable=redefined-outer-name
    setting()
    monkeypatch.setattr(api, 'binge_mode', lambda: binge)
    kodi.episodes = [episode(2, 1, 2), episode(4, 2, 1)]
    kodi.playing = {'type': 'episode', 'tvshowid': 10, 'season': 1, 'episode': 2, 'showtitle': 'Show'}
    data = {'current_episode': {'season': 1}, 'next_episode': {'season': 2}, 'notification_offset': 100} if from_addon else {}
    manager = object.__new__(playbackmanager.PlaybackManager)
    actions = []
    # The last episode was started by Up Next, and has nothing after it now
    manager.__dict__ = {
        'play_item': make_play_item(monkeypatch, library_api(data)), 'log': lambda *args: None,
        'state': Stub(playing_next=True, include_watched=True, play_mode=0),
        'player': Stub(stop=lambda: actions.append('stop')), 'api': library_api(data),
        'launch_popup': lambda *args: actions.append('popup'),
    }
    monkeypatch.setattr(playbackmanager, 'get_setting_bool', lambda key: False)
    assert manager.launch_up_next() is False
    assert actions == [] and not manager.popup_shown
    assert not [call for call in kodi.calls if call[0] == 'Playlist.Add']
    # So the player clears this episode's state and add-on data when it ends
    assert manager.state.playing_next is False
