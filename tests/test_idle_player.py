# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Kodi writes an error to its log each time it is asked for the playing file while nothing plays (issue #434)"""
from __future__ import absolute_import, division, print_function, unicode_literals
import pytest
import player
from test_file_handoff import EPISODE_1, EPISODE_2, NEXT_DATA, run_ticks, send_addon_data
from test_playbackmanager import Stub

IDLE = (None, 0, 0)


def make_player(asked, playing=True, video=True, file='episode.mkv'):
    """A player that notes what Kodi is asked for, and answers like Kodi does"""
    def answer(name, available, value):
        asked.append(name)
        if not available or isinstance(value, Exception):
            raise value if isinstance(value, Exception) else RuntimeError('Kodi is not playing any file')
        return value

    instance = object.__new__(player.UpNextPlayer)
    instance.__dict__ = {
        'isPlaying': lambda: playing, 'isPlayingVideo': lambda: playing and video,
        'getPlayingFile': lambda: answer('file', playing, file),
        'getVideoInfoTag': lambda: answer('details', playing and video, Stub(
            getTVShowTitle=lambda: 'Example Show', getSeason=lambda: 1, getEpisode=lambda: 2, getTitle=lambda: 'Second')),
    }
    return instance


@pytest.mark.parametrize('values,expected,questions', [
    ({'playing': False}, None, []),
    ({}, 'episode.mkv', ['file']),
    ({'file': ''}, None, ['file']),  # while a video starts
    ({'file': RuntimeError('Kodi is not playing any file')}, None, ['file']),  # it stopped between the two calls
])
def test_playing_file(values, expected, questions):
    asked = []
    assert make_player(asked, **values).playing_file() == expected
    assert asked == questions


@pytest.mark.parametrize('values,expected,questions', [
    ({'playing': False}, None, []),
    ({'video': False}, None, []),  # music
    ({}, ('Example Show', 1, 2, 'Second'), ['details']),
])
def test_video_details(values, expected, questions):
    asked = []
    assert make_player(asked, **values).video_details() == expected
    assert asked == questions


def test_data_that_arrives_after_the_video_stopped(monkeypatch):
    # It starts the tracking with nothing to track, which lasts until another video has been played and stopped
    ticks = [(EPISODE_1, 1500.0, 400.0)] * 3 + [IDLE] * 30

    def stop(instance):
        instance.player.disable_tracking()

    instance = run_ticks(monkeypatch, ticks, events={3: stop, 6: send_addon_data})
    assert instance.player.is_tracking()
    assert instance.player.asked_while_idle == 0
    assert sum('waiting for' in message for message in instance.messages) == 1


def test_the_next_video_still_gets_its_popup(monkeypatch):
    ticks = [IDLE] * 30 + [(EPISODE_2, 1800.0, 1000.0 + tick) for tick in range(10)] + [(EPISODE_2, 1800.0, 1750.0)]
    instance = run_ticks(monkeypatch, ticks, addon_data=NEXT_DATA)
    assert instance.popups == [(EPISODE_2, 1750.0)]
    assert instance.player.asked_while_idle == 0


def test_waking_up_without_a_video(monkeypatch):
    def sleep_and_wake(instance):
        instance.remember_for_sleep()
        instance._wake_retries = 30  # pylint: disable=protected-access

    ticks = [(EPISODE_1, 1500.0, 400.0)] * 3 + [IDLE] * 40
    instance = run_ticks(monkeypatch, ticks, addon_data=NEXT_DATA, events={3: sleep_and_wake})
    assert instance._wake_retries == 0  # pylint: disable=protected-access
    assert instance.player.asked_while_idle == 0
