# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""The popup shows what Kodi's playlist plays next, even when the user changed the playlist after an
add-on sent its data (issue #409)"""

import pytest
import api
import playitem
from playitem import same_episode
from test_library_episodes import FakeKodi, library_api
from test_playbackmanager import Stub

EPISODE_2 = {'episodeid': 2, 'tvshowid': 7, 'title': 'Episode 2', 'season': 1, 'episode': 2, 'showtitle': 'Show',
             'art': {'thumb': 'provider.jpg'}}
CURRENT = {'episodeid': 1, 'tvshowid': 7}


def plain(name):
    """A file in the playlist without video details, as in the issue's reproduction"""
    return {'label': name + '.mkv', 'file': '/videos/%s.mkv' % name, 'title': '', 'season': -1, 'episode': -1}


def detailed(number, title=None, show='Show'):
    return {'label': 'x', 'file': 'plugin://provider/?id=%d' % number, 'title': title or 'Episode %d' % number,
            'season': 1, 'episode': number, 'showtitle': show}


@pytest.fixture
def kodi(monkeypatch):
    fake = FakeKodi()
    monkeypatch.setattr(api, 'jsonrpc', fake)
    monkeypatch.setattr(api, 'wait_for_abort', lambda seconds: False)
    # The first item is playing
    playlist = Stub(getposition=lambda: 0, size=lambda: len(fake.playlist_items))
    monkeypatch.setattr(playitem, 'PlayList', lambda playlistid: playlist)
    return fake


def play_item(addon_data=None):
    instance = object.__new__(playitem.PlayItem)
    instance.__dict__ = {}
    instance.api = library_api(addon_data)
    instance.player = Stub(get_last_file=lambda: None)
    instance.state = Stub(current_episode_id=None, current_tv_show_id=7, played_in_a_row=1, include_watched=True)
    instance.log = lambda *args, **kwargs: None
    return instance


def addon_data(play_url='/videos/2.mkv', next_episode=None):
    return {'current_episode': CURRENT, 'next_episode': next_episode or EPISODE_2, 'play_url': play_url}


@pytest.mark.parametrize('item,episode,play_url,expected', [
    ({'file': 'plugin://emby/?id=2'}, {}, 'plugin://emby/?id=2', True),             # the add-on's own URL
    (detailed(2), EPISODE_2, None, True),                                          # same season and episode
    (detailed(2), dict(EPISODE_2, season='1', episode='2'), None, True),           # numbers may be strings
    (detailed(2, show='SHOW '), EPISODE_2, None, True),                            # show titles ignore case
    (detailed(2, show=''), EPISODE_2, None, True),                                 # no show title to compare
    (detailed(2, show='Other show'), EPISODE_2, None, False),                      # same numbers, another show
    (detailed(3), EPISODE_2, 'plugin://provider/?id=2', False),                    # another episode
    (dict(plain('x'), title='episode 2 '), EPISODE_2, None, True),                 # only titles to compare
    (dict(plain('x'), title='Episode 3'), EPISODE_2, None, False),
    (plain('3'), EPISODE_2, '/videos/2.mkv', False),                               # another file, nothing else
    (plain('3'), {'episodeid': 2}, None, None),                                    # nothing tells them apart
    (dict(detailed(2), season=-1), EPISODE_2, None, True),                         # no season: the titles decide
])
def test_same_episode(item, episode, play_url, expected):
    assert same_episode(item, episode, play_url) is expected


def test_issue_409_inserted_item_is_shown_instead_of_the_add_ons_episode(kodi):
    # The add-on announced episode 2, then the user put episode 3 after the playing episode
    kodi.playlist_items = [plain('1'), plain('3'), plain('2')]
    episode, source = play_item(addon_data()).get_next()
    assert source == 'playlist'
    assert episode['title'] == '3.mkv' and episode['file'] == '/videos/3.mkv'
    assert episode['from_playlist'] is True


def test_unchanged_playlist_keeps_the_add_ons_details(kodi):
    kodi.playlist_items = [plain('1'), plain('2')]
    episode, source = play_item(addon_data()).get_next()
    assert (episode, source) == (EPISODE_2, 'playlist')


@pytest.mark.parametrize('next_item,title,from_addon', [
    (detailed(2, title='Different title'), 'Episode 2', True),   # the same season and episode: the add-on's details
    (detailed(3), 'Episode 3', False),                           # another episode: the playlist item
])
def test_playlist_items_with_details_are_matched_by_season_and_episode(kodi, next_item, title, from_addon):
    kodi.playlist_items = [detailed(1), next_item]
    episode, _ = play_item(addon_data(play_url='plugin://provider/play')).get_next()
    assert (episode['title'], episode is EPISODE_2) == (title, from_addon)


def test_add_on_episode_is_kept_when_nothing_can_be_compared(kodi):
    # Nothing to compare with: keep showing what the add-on sent, as before
    kodi.playlist_items = [plain('1'), plain('3')]
    episode, _ = play_item(addon_data(play_url=None, next_episode={'episodeid': 2, 'art': {}})).get_next()
    assert episode == {'episodeid': 2, 'art': {}}


def test_playlist_without_add_on_data_shows_its_next_item(kodi):
    kodi.playlist_items = [plain('1'), detailed(5)]
    episode, source = play_item().get_next()
    assert (episode['title'], episode['season'], source) == ('Episode 5', 1, 'playlist')


def test_edit_after_the_popup_opened_is_noticed_once(kodi):
    kodi.playlist_items = [plain('1'), plain('2')]
    instance = play_item(addon_data())
    assert instance.get_next() == (EPISODE_2, 'playlist')
    assert instance.updated_playlist_episode() is None          # nothing changed
    kodi.playlist_items = [plain('1'), plain('3'), plain('2')]
    assert instance.updated_playlist_episode()['title'] == '3.mkv'
    assert instance.updated_playlist_episode() is None          # already shown
    kodi.playlist_items = [plain('1'), plain('2'), plain('3')]  # the add-on's episode is next again
    assert instance.updated_playlist_episode() == EPISODE_2


def test_edit_of_a_plain_playlist_is_noticed(kodi):
    kodi.playlist_items = [detailed(1), detailed(2)]
    instance = play_item()
    assert instance.get_next()[0]['title'] == 'Episode 2'
    kodi.playlist_items = [detailed(1), detailed(4), detailed(2)]
    assert instance.updated_playlist_episode()['title'] == 'Episode 4'


def test_last_item_left_in_the_playlist_changes_nothing(kodi):
    kodi.playlist_items = [plain('1'), plain('2')]
    instance = play_item(addon_data())
    instance.get_next()
    kodi.playlist_items = [plain('1')]   # the user removed what came next
    assert instance.updated_playlist_episode() is None
