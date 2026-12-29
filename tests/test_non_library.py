# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Tracking videos that aren't library episodes when they play from a playlist (issue #278)"""

import pytest
import player
import state
from test_playbackmanager import Stub


def make_player(monkeypatch, episode_content=False, playlist_setting=True, position=0, size=3, addon_data=False, video=True):
    playlists = []

    class Playlist:
        def __init__(self, playlistid):
            playlists.append(playlistid)

        @staticmethod
        def getposition():
            return position

        @staticmethod
        def size():
            return size

    class Player(player.UpNextPlayer):
        def __init__(self):  # pylint: disable=super-init-not-called
            self.state = Stub(pause=True, track=False, last_file=None, check_video_at=None)
            self.api = Stub(has_addon_data=lambda: addon_data, get_playlistid=lambda playlistid_cache: 1)

        def isPlayingVideo(self):  # pylint: disable=invalid-name
            return video

    monkeypatch.setattr(player, 'getCondVisibility', lambda condition: episode_content)
    monkeypatch.setattr(player, 'get_setting_bool', lambda key: playlist_setting if key == 'enablePlaylist' else False)
    monkeypatch.setattr(player, 'PlayList', Playlist)
    clock = Stub(time=100.0)
    monkeypatch.setattr(player, 'monotonic', lambda: clock.time)
    instance = Player()
    instance.clock = clock
    instance.playlists = playlists
    return instance


def start_video(instance):
    """Let a video start, and pass the time Kodi may take to know what it is"""
    instance.onAVStarted()
    instance.clock.time += player.VIDEO_CHECK_DELAY
    assert instance.check_started_video()


@pytest.mark.parametrize('episode_content,playlist_setting,position,size,expected', [
    (True, False, -1, 0, True),     # library episodes are always tracked
    (False, True, 0, 3, True),      # a file with a next item in the playlist
    (False, True, 1, 3, True),
    (False, True, 2, 3, False),     # the last item has nothing to play next
    (False, True, 0, 1, False),     # a single file
    (False, True, -1, 0, False),    # no playlist at all, e.g. a movie played on its own
    (False, False, 0, 3, False),    # playlist integration off: unchanged behaviour
])
def test_is_trackable(monkeypatch, episode_content, playlist_setting, position, size, expected):
    instance = make_player(monkeypatch, episode_content, playlist_setting, position, size)
    assert instance.is_trackable() is expected


def test_music_playlist_is_not_tracked(monkeypatch):
    # A song with another track queued must not get the video popup
    instance = make_player(monkeypatch, video=False)
    assert not instance.is_trackable()
    start_video(instance)
    instance.onPlayBackResumed()
    assert instance.state.track is False
    assert instance.playlists == []


def test_playlist_is_only_read_when_needed(monkeypatch):
    instance = make_player(monkeypatch, episode_content=True)
    assert instance.is_trackable()
    assert instance.playlists == []
    instance = make_player(monkeypatch, playlist_setting=False)
    assert not instance.is_trackable()
    assert instance.playlists == []


@pytest.mark.parametrize('size,expected', [(3, True), (1, False)])
def test_non_library_playlist_item_starts_tracking(monkeypatch, size, expected):
    instance = make_player(monkeypatch, size=size)
    start_video(instance)
    assert instance.state.track is expected
    assert instance.playlists == [1]


@pytest.mark.parametrize('size,expected', [(3, True), (1, False)])
def test_resume_rearms_a_non_library_playlist_item(monkeypatch, size, expected):
    instance = make_player(monkeypatch, size=size)
    instance.onPlayBackResumed()
    assert instance.state.pause is False
    assert instance.is_tracking() is expected


def test_started_video_is_checked_later_without_waiting(monkeypatch):
    # Kodi runs the callback on the service's own thread: waiting in it stops the service, and the Skip button
    instance = make_player(monkeypatch, episode_content=True)
    assert instance.check_started_video()  # nothing started
    instance.onAVStarted()
    instance.clock.time += player.VIDEO_CHECK_DELAY - 0.5
    assert not instance.check_started_video()
    assert not instance.is_tracking()
    instance.clock.time += 0.5
    assert instance.check_started_video()
    assert instance.is_tracking()


def test_stopping_early_cancels_the_check(monkeypatch):
    monkeypatch.setattr(state.State, '_shared_state', {})
    instance = make_player(monkeypatch, episode_content=True)
    instance.state = state.State()
    instance.api = Stub(reset_addon_data=lambda: None)
    instance.onAVStarted()
    instance.onPlayBackStopped()
    instance.clock.time += player.VIDEO_CHECK_DELAY
    assert instance.check_started_video()
    assert not instance.is_tracking()
