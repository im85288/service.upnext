# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Handing over from one episode to the next (issue #352)"""

import pytest
import api
import monitor
import player
from test_playbackmanager import Stub

EPISODE_1, EPISODE_2 = 'episode1.mkv', 'episode2.mkv'
NEXT_DATA = {'current_episode': {'episodeid': 2}, 'next_episode': {'episodeid': 3}}


class FakeApi:
    """Like Api: addon_data_received() replaces data, launching a popup resets it"""

    def __init__(self, data=None):
        self.data = dict(data or {})
        self.encoding = 'base64'

    is_before_popup = api.Api.is_before_popup

    def notification_time(self, total_time=None, data=None):  # pylint: disable=unused-argument
        return 70

    def reset_addon_data(self):
        self.data = {}

    def has_addon_data(self):
        return self.data

    def addon_data_received(self, data, encoding='base64'):
        self.data = data
        self.encoding = encoding


def run_ticks(monkeypatch, ticks, addon_data=None, library=False, events=None, back=False, settled=True):
    """Run the service loop over (file, total time, play time) ticks. A tick can also have what Kodi knows of the
    playing video: (show, season, episode, title).

    events maps a tick number to a function called with the monitor before that tick, e.g. to
    re-enable tracking or to deliver upnext_data. With back, the viewer closes every popup with Back. Returns the
    monitor; its popups attribute lists (file, play time) for every popup that was actually shown."""
    events = events or {}
    position = {'tick': -1}

    def current():
        return ticks[min(max(position['tick'], 0), len(ticks) - 1)]

    class Player:
        tracking = True
        last_file = None
        asked_while_idle = 0
        state = Stub(played_in_a_row=1, current_tv_show_id=None)

        def is_tracking(self):
            return self.tracking

        def disable_tracking(self):
            self.tracking = False

        def enable_tracking(self):
            self.tracking = True

        def isExternalPlayer(self):  # pylint: disable=invalid-name
            return False

        def get_last_file(self):
            return self.last_file

        def set_last_file(self, filename):
            self.last_file = filename

        playing_file = player.UpNextPlayer.playing_file

        def isPlaying(self):  # pylint: disable=invalid-name
            return current()[0] is not None

        def getPlayingFile(self):  # pylint: disable=invalid-name
            if current()[0] is None:
                self.asked_while_idle += 1  # Kodi logs an error each time
                raise RuntimeError
            return current()[0]

        def video_details(self):
            return current()[3] if len(current()) > 3 else None

        def getTotalTime(self):  # pylint: disable=invalid-name
            return current()[1]

        def getTime(self):  # pylint: disable=invalid-name
            return current()[2]

        def reset_queue(self):
            pass

        def check_started_video(self):
            return settled

    class Monitor(monitor.UpNextMonitor):
        def __init__(self):  # pylint: disable=super-init-not-called
            self.player = Player()
            self.api = FakeApi(addon_data)
            self.playback_manager = Stub(launch_up_next=self.launch_up_next, popup_shown=False, return_count=None, check_previous_watched=lambda: None,
                                         resume_next_episode=lambda: None, demo=Stub(hide=lambda: None), handle_demo=lambda: None)
            self.skips, self.skip_ids = [], []
            self.skipper = Stub(update=self.update_skipper, hide=lambda: None, reset=lambda: None)
            self._sleep_state = None
            self._wake_retries = 0
            self._playback_state = None
            self._waiting_for = None
            self.messages = []
            self.popups = []

        def update_skipper(self, data, play_time):
            self.skips.append(play_time)
            self.skip_ids.append(data.get('id'))

        def launch_up_next(self):
            # Like PlaybackManager: a popup needs add-on data, or a library episode to look up
            shown = bool(self.api.data.get('next_episode')) or library
            self.playback_manager.popup_shown = shown
            if shown:
                self.popups.append((current()[0], current()[2]))
                if back:
                    self.playback_manager.return_count = self.player.state.played_in_a_row
                    self.player.state.played_in_a_row += 1
                else:
                    self.api.data = {}
            return False

        def abortRequested(self):  # pylint: disable=invalid-name
            return False

        def waitForAbort(self, timeout):  # pylint: disable=invalid-name
            position['tick'] += 1
            if position['tick'] >= len(ticks):
                return True
            if position['tick'] in events:
                events[position['tick']](self)
            return False

        def log(self, msg, level=1):
            self.messages.append(msg)

    monkeypatch.setattr(monitor, 'monotonic', lambda: 1000 + position['tick'])  # the loop runs once a second
    monkeypatch.setattr(monitor, 'get_property', lambda name: '')
    monkeypatch.setattr(monitor, 'get_setting_bool', lambda name: False)
    monkeypatch.setattr(monitor, 'decode_json', lambda raw: (dict(raw or NEXT_DATA), 'base64'))
    instance = Monitor()
    instance.run()
    return instance


def track(instance):
    """Kodi re-enables tracking for the next episode (e.g. onAVStarted)"""
    instance.player.tracking = True


def send_addon_data(instance):
    """The add-on sends upnext_data for the playing file"""
    instance.onNotification('plugin.video.example.SIGNAL', 'Other.upnext_data', '')


def test_new_file_with_the_previous_files_timing_is_not_acted_on(monkeypatch):
    # Issue #352: episode 1's popup, then Kodi reports episode 2 with episode 1's timing for a few seconds
    instance = run_ticks(monkeypatch, [
        (EPISODE_1, 2679.0, 2600.0),
        (EPISODE_1, 2679.0, 2610.0),         # 69 s left: popup for episode 1
        (EPISODE_2, 2679.0, 2620.0),         # episode 2 reported, with episode 1's timing
        (EPISODE_2, 2679.0, 2621.0),
        (EPISODE_2, 1800.0, 2.0),            # episode 2's own timing, then its add-on data
        (EPISODE_2, 1800.0, 1000.0),
        (EPISODE_2, 1800.0, 1750.0),         # 50 s left: popup for episode 2
    ], addon_data=NEXT_DATA, events={2: track, 5: send_addon_data})
    assert instance.popups == [(EPISODE_1, 2610.0), (EPISODE_2, 1750.0)]
    assert any("own position and duration" in message for message in instance.messages)


def test_same_length_file_resumed_further_in_is_accepted_after_waiting(monkeypatch):
    ticks = [(EPISODE_1, 2679.0, 1000.0), (EPISODE_2, 2679.0, 1500.0)]
    ticks += [(EPISODE_2, 2679.0, 1500.0 + tick) for tick in range(1, monitor.STALE_TIMING_WAIT + 2)]
    ticks += [(EPISODE_2, 2679.0, 2650.0)]
    instance = run_ticks(monkeypatch, ticks, library=True)
    assert instance.popups == [(EPISODE_2, 2650.0)]


def test_a_new_file_from_the_start_is_not_delayed(monkeypatch):
    instance = run_ticks(monkeypatch, [
        (EPISODE_1, 2679.0, 1000.0),
        (EPISODE_2, 2679.0, 0.0),            # same length, but starting from the beginning
        (EPISODE_2, 2679.0, 2650.0),
    ], library=True)
    assert instance.popups == [(EPISODE_2, 2650.0)]


def test_addon_data_arriving_after_an_empty_attempt_gets_the_popup(monkeypatch):
    # Episode 2 is checked before its add-on data arrives: nothing to show yet
    instance = run_ticks(monkeypatch, [
        (EPISODE_2, 1800.0, 1750.0),         # no add-on data, not in the library: no popup
        (EPISODE_2, 1800.0, 1751.0),
        (EPISODE_2, 1800.0, 1752.0),         # the add-on's data arrives, the file is checked again: popup
        (EPISODE_2, 1800.0, 1753.0),
        (EPISODE_2, 1800.0, 1754.0),
    ], events={2: send_addon_data})
    assert instance.popups == [(EPISODE_2, 1752.0)]


def test_addon_data_resent_after_a_popup_does_not_reopen_it(monkeypatch):
    instance = run_ticks(monkeypatch, [
        (EPISODE_2, 1800.0, 1750.0),         # popup with add-on data, then dismissed
        (EPISODE_2, 1800.0, 1751.0),
        (EPISODE_2, 1800.0, 1752.0),         # the add-on sends its data again
        (EPISODE_2, 1800.0, 1753.0),
        (EPISODE_2, 1800.0, 1754.0),
    ], addon_data=NEXT_DATA, events={2: send_addon_data})
    assert instance.popups == [(EPISODE_2, 1750.0)]


def test_addon_data_after_a_library_popup_does_not_reopen_it(monkeypatch):
    # A library popup is shown without add-on data; add-on data arriving later must not repeat it
    instance = run_ticks(monkeypatch, [
        (EPISODE_2, 1800.0, 1750.0),
        (EPISODE_2, 1800.0, 1751.0),
        (EPISODE_2, 1800.0, 1752.0),
        (EPISODE_2, 1800.0, 1753.0),
        (EPISODE_2, 1800.0, 1754.0),
    ], library=True, events={2: send_addon_data})
    assert instance.popups == [(EPISODE_2, 1750.0)]


def test_addon_data_for_another_file_keeps_the_handled_mark(monkeypatch):
    instance = run_ticks(monkeypatch, [(EPISODE_1, 2679.0, 2620.0)] * 2)
    assert instance.popups == []
    instance.player.last_file = EPISODE_2  # a different file is now marked handled
    send_addon_data(instance)
    assert instance.player.get_last_file() == EPISODE_2


BACK_THEN_REWIND = [(EPISODE_1, 1800.0, 1750.0), (EPISODE_1, 1800.0, 1760.0), (EPISODE_1, 1800.0, 600.0),
                    (EPISODE_1, 1800.0, 1750.0)]


@pytest.mark.parametrize('addon_data,library', [(NEXT_DATA, False), (None, True)])
def test_popup_closed_with_back_returns_after_rewinding(monkeypatch, addon_data, library):
    instance = run_ticks(monkeypatch, BACK_THEN_REWIND, addon_data=addon_data, library=library, back=True)
    assert instance.popups == [(EPISODE_1, 1750.0)] * 2


def test_popup_closed_with_a_button_does_not_return(monkeypatch):
    instance = run_ticks(monkeypatch, BACK_THEN_REWIND, addon_data=NEXT_DATA)
    assert instance.popups == [(EPISODE_1, 1750.0)]


def test_returning_popup_keeps_the_episodes_in_a_row(monkeypatch):
    # One episode must not count twice towards the "Are you still watching?" limit
    counts = []
    events = {tick: lambda instance: counts.append(instance.player.state.played_in_a_row) for tick in (0, 1, 3)}
    run_ticks(monkeypatch, BACK_THEN_REWIND, addon_data=NEXT_DATA, back=True, events=events)
    assert counts == [1, 2, 1]


@pytest.mark.parametrize('position', [1735.0, 1727.0])  # after the popup's time, and just before it
def test_popup_does_not_return_without_going_back_far_enough(monkeypatch, position):
    ticks = [(EPISODE_1, 1800.0, 1750.0), (EPISODE_1, 1800.0, position), (EPISODE_1, 1800.0, 1760.0)]
    instance = run_ticks(monkeypatch, ticks, addon_data=NEXT_DATA, back=True)
    assert instance.popups == [(EPISODE_1, 1750.0)]


def test_kept_addon_data_does_not_reach_another_video(monkeypatch):
    kept = []
    events = {1: lambda instance: kept.append(instance.api.data), 3: lambda instance: instance.player.enable_tracking()}
    ticks = [(EPISODE_1, 1800.0, 1750.0), (EPISODE_1, 1800.0, 1755.0), (EPISODE_2, 1800.0, 5.0), (EPISODE_2, 1800.0, 1750.0),
             (EPISODE_1, 1800.0, 5.0), (EPISODE_1, 1800.0, 1750.0)]
    instance = run_ticks(monkeypatch, ticks, addon_data=NEXT_DATA, back=True, events=events)
    assert kept == [{}]
    assert instance.popups == [(EPISODE_1, 1750.0)]


def test_returning_popup_uses_addon_data_sent_since(monkeypatch):
    ids = []
    events = {1: send_addon_data, 3: lambda instance: ids.append(instance.api.data.get('id'))}
    instance = run_ticks(monkeypatch, BACK_THEN_REWIND, addon_data=NEXT_DATA, back=True, events=events)
    assert ids == ['plugin.video.example_play_action']  # only the data sent later has one
    assert instance.popups == [(EPISODE_1, 1750.0)] * 2


@pytest.mark.parametrize('settled,popups', [(False, []), (True, [(EPISODE_1, 1750.0)])])
def test_skip_button_works_before_the_popup_may_open(monkeypatch, settled, popups):
    # A recap can start at 0:00. The popup waits until Kodi surely reports the new video's own times
    instance = run_ticks(monkeypatch, [(EPISODE_1, 1800.0, 1750.0)], addon_data=NEXT_DATA, settled=settled)
    assert instance.skips == [1750.0]
    assert instance.popups == popups


def test_replaying_a_stopped_video_is_not_a_rewind(monkeypatch):
    # Stopped and started again between two passes of the service loop, so the same file is back at its start
    events = {2: lambda instance: instance.onNotification('xbmc', 'Player.OnStop', '{}')}
    instance = run_ticks(monkeypatch, BACK_THEN_REWIND, addon_data=NEXT_DATA, back=True, events=events)
    assert instance.popups == [(EPISODE_1, 1750.0)]
    assert instance.api.data == {}


def sent_by(name, data=''):
    """An event: this add-on sends upnext_data"""
    return lambda instance: instance.onNotification('plugin.video.%s.SIGNAL' % name, 'Other.upnext_data', data)


def test_skip_times_of_the_previous_video_are_not_used(monkeypatch):
    # Next was pressed before the popup, so Kodi sends no stop. The add-on's data for episode 2 arrives 3 s later
    ticks = [(EPISODE_1, 1500.0, 400.0 + tick) for tick in range(10)] + [(EPISODE_2, 1500.0, 1.0 + tick) for tick in range(5)]
    instance = run_ticks(monkeypatch, ticks, events={0: sent_by('first'), 13: sent_by('second')})
    first, second = 'plugin.video.first_play_action', 'plugin.video.second_play_action'
    assert instance.skip_ids == [first] * 10 + [None] * 3 + [second] * 2


@pytest.mark.parametrize('opening', [0, 8])  # seconds in which Kodi reports no playing file
def test_skip_times_sent_just_before_the_video_starts_are_used(monkeypatch, opening):
    ticks = ([(EPISODE_1, 1500.0, 400.0 + tick) for tick in range(10)] + [(None, 0, 0)] * opening
             + [(EPISODE_2, 1500.0, 1.0), (EPISODE_2, 1500.0, 2.0)])
    instance = run_ticks(monkeypatch, ticks, events={1: sent_by('first'), 8: sent_by('second')})
    assert instance.skip_ids[-2:] == ['plugin.video.second_play_action'] * 2


def test_skip_times_stay_when_the_same_video_plays_on(monkeypatch):
    ticks = [(EPISODE_1, 1500.0, 1.0 + tick) for tick in range(30)]
    instance = run_ticks(monkeypatch, ticks, events={1: sent_by('first')})
    assert instance.skip_ids == [None] + ['plugin.video.first_play_action'] * 29


@pytest.mark.parametrize('library,popups', [(False, []), (True, [(EPISODE_2, 1480.0)])])
def test_popup_does_not_use_the_previous_videos_data(monkeypatch, library, popups):
    # The add-on sends nothing for its last episode, so the popup would offer that episode while it plays.
    # A library episode still gets its popup
    data = []
    ticks = [(EPISODE_1, 1500.0, 400.0 + tick) for tick in range(10)] + [(EPISODE_2, 1500.0, 1.0 + tick) for tick in range(9)] + [(EPISODE_2, 1500.0, 1480.0)]
    events = {0: sent_by('first'), 19: lambda instance: data.append(instance.api.data)}
    instance = run_ticks(monkeypatch, ticks, library=library, events=events)
    assert data == [{}]
    assert instance.popups == popups


def test_popup_uses_data_sent_for_the_new_video(monkeypatch):
    ticks = [(EPISODE_1, 1500.0, 400.0 + tick) for tick in range(10)] + [(EPISODE_2, 1500.0, 1.0 + tick) for tick in range(9)] + [(EPISODE_2, 1500.0, 1480.0)]
    ids = []
    events = {0: sent_by('first'), 12: sent_by('second'), 19: lambda instance: ids.append(instance.api.data['id'])}
    instance = run_ticks(monkeypatch, ticks, events=events)
    assert ids == ['plugin.video.second_play_action']
    assert instance.popups == [(EPISODE_2, 1480.0)]


DETAILS_1, DETAILS_2 = ('Example Show', 1, 1, 'One'), ('Example Show', 1, 2, 'Two')
OTHER_NUMBERS = ('Example Show', 2024, 102, 'Part two')  # Kodi's details of episode 2, unlike the add-on's
FIRST, SECOND = 'plugin.video.first_play_action', 'plugin.video.second_play_action'


def data_for(details):
    """An add-on's data for the video with these details"""
    current = dict(zip(('showtitle', 'season', 'episode', 'title'), details))
    return {'current_episode': current, 'next_episode': {'title': 'Next'}}


def switch(details, before=20, after=12):
    """Ticks of episode 1, then of episode 2, of which Kodi has these details (the last ones stay)"""
    ticks = [(EPISODE_1, 1500.0, 400.0 + tick, DETAILS_1) for tick in range(before)]
    return ticks + [(EPISODE_2, 1500.0, 1.0 + tick, details[min(tick, len(details) - 1)]) for tick in range(after)]


def test_data_sent_long_before_its_video_starts_is_used(monkeypatch):
    # The add-on sends its data, then looks for a stream for 10 s while episode 1 still plays
    ticks = switch([DETAILS_2]) + [(EPISODE_2, 1500.0, 1480.0, DETAILS_2)]
    instance = run_ticks(monkeypatch, ticks, events={10: sent_by('second', data_for(DETAILS_2))})
    assert instance.skip_ids[20:] == [SECOND] * 13
    assert instance.popups == [(EPISODE_2, 1480.0)]


def test_data_of_the_previous_video_is_not_used_after_a_quick_switch(monkeypatch):
    # Next was pressed 2 s after the data for episode 1 arrived
    ticks = switch([DETAILS_2]) + [(EPISODE_2, 1500.0, 1480.0, DETAILS_2)]
    instance = run_ticks(monkeypatch, ticks, events={18: sent_by('first', data_for(DETAILS_1))})
    assert instance.skip_ids[18:] == [FIRST] * 2 + [None] * 13
    assert instance.popups == []


@pytest.mark.parametrize('at_first', [DETAILS_1, None, ('', -1, -1, '')])  # the previous video's details, or none yet
@pytest.mark.parametrize('sender,details,used', [('first', DETAILS_1, None), ('second', DETAILS_2, SECOND)])
def test_data_waits_until_kodi_has_the_new_videos_details(monkeypatch, sender, details, used, at_first):
    instance = run_ticks(monkeypatch, switch([at_first] * 3 + [DETAILS_2]), events={10: sent_by(sender, data_for(details))})
    assert instance.skip_ids[20:] == [None] * 3 + [used] * 9


def test_popup_waits_until_it_is_clear_which_video_the_data_is_for(monkeypatch):
    ticks = switch([DETAILS_1], after=0) + [(EPISODE_2, 1520.0, 1480.0 + tick, DETAILS_1 if tick < 3 else DETAILS_2) for tick in range(5)]
    instance = run_ticks(monkeypatch, ticks, events={10: sent_by('second', data_for(DETAILS_2))})
    assert instance.popups == [(EPISODE_2, 1483.0)]


@pytest.mark.parametrize('sent,used', [(10, None), (17, SECOND)])  # 10 s and 3 s before episode 2 starts
@pytest.mark.parametrize('details', [OTHER_NUMBERS, ('', -1, -1, ''), None])
def test_when_the_data_arrived_decides_without_matching_details(monkeypatch, details, sent, used):
    instance = run_ticks(monkeypatch, switch([details]), events={sent: sent_by('second', data_for(DETAILS_2))})
    assert instance.skip_ids[20:] == [used] * 12


def test_a_moment_without_a_playing_file_is_not_another_video(monkeypatch):
    # The data for episode 1 is only 2 s old: its details are what tells that it isn't for episode 2
    ticks = switch([DETAILS_2]) + [(EPISODE_2, 1500.0, 1480.0, DETAILS_2)]
    ticks.insert(20, ('', 0, 0, ('', -1, -1, '')))
    instance = run_ticks(monkeypatch, ticks, events={18: sent_by('first', data_for(DETAILS_1))})
    assert instance.skip_ids[18:] == [FIRST] * 2 + [None] * 13
    assert instance.popups == []


def test_the_wait_for_new_details_ends(monkeypatch):
    # Kodi has the same details for both videos, and the data names neither
    same = ('', -1, -1, 'Play')
    ticks = [(EPISODE_1, 1500.0, 400.0 + tick, same) for tick in range(20)] + switch([same], before=0)
    instance = run_ticks(monkeypatch, ticks, events={17: sent_by('second', data_for(DETAILS_2))})
    assert instance.skip_ids[20:] == [None] * monitor.VIDEO_CHECK_DELAY + [SECOND] * (12 - monitor.VIDEO_CHECK_DELAY)


def test_the_same_episode_from_another_source_keeps_its_data(monkeypatch):
    ticks = switch([DETAILS_1]) + [(EPISODE_2, 1500.0, 1480.0, DETAILS_1)]
    instance = run_ticks(monkeypatch, ticks, events={2: sent_by('first', data_for(DETAILS_1))})
    assert instance.popups == [(EPISODE_2, 1480.0)]


def test_data_that_arrives_during_the_wait_is_used_at_once(monkeypatch):
    events = {10: sent_by('first', data_for(DETAILS_1)), 21: sent_by('second', data_for(DETAILS_2))}
    instance = run_ticks(monkeypatch, switch([DETAILS_1] * 4 + [DETAILS_2]), events=events)
    assert instance.skip_ids[20:] == [None] + [SECOND] * 11


@pytest.mark.parametrize('video,details,expected', [
    ({'showtitle': 'Example Show', 'season': 1, 'episode': 2}, DETAILS_2, True),
    ({'showtitle': ' example show', 'season': '1', 'episode': '2', 'title': 'Another title'}, DETAILS_2, True),
    ({'season': 1, 'episode': 2, 'title': 'Two'}, DETAILS_2, True),
    ({'showtitle': 'Example Show', 'title': 'Two'}, DETAILS_2, True),
    ({'title': 'Example Movie'}, ('', -1, -1, 'Example Movie'), True),
    ({'showtitle': 'Example Show', 'season': 1, 'episode': 1, 'title': 'Two'}, DETAILS_2, False),
    ({'showtitle': 'Another Show', 'season': 1, 'episode': 2, 'title': 'Two'}, DETAILS_2, False),
    ({'season': 1, 'episode': 2}, DETAILS_2, False),  # any show has one
    ({'showtitle': 'Example Show'}, DETAILS_2, False),
    ({'showtitle': None, 'season': None, 'episode': 'x', 'title': None}, ('', -1, -1, ''), False),
    ({}, DETAILS_2, False),
    ({'title': 'Two'}, None, False),
    (None, DETAILS_2, False),
    ('Two', DETAILS_2, False),
])
def test_names_video(video, details, expected):
    assert api.names_video({'current_episode': video}, details) is expected


def test_data_for_a_movie_names_it():
    data = {'current_movie': {'title': 'Example Movie'}}
    assert api.names_video(data, ('', -1, -1, 'Example Movie'))
    assert not api.names_video(data, DETAILS_1)


def test_video_details_come_from_kodi(monkeypatch):
    tag = Stub(getTVShowTitle=lambda: 'Example Show', getSeason=lambda: 1, getEpisode=lambda: 2, getTitle=lambda: 'Two')
    instance = player.UpNextPlayer()
    monkeypatch.setattr(instance, 'getVideoInfoTag', lambda: tag, raising=False)
    assert instance.video_details() == DETAILS_2

    def not_playing():
        raise RuntimeError('Kodi is not playing any videofile')
    monkeypatch.setattr(instance, 'getVideoInfoTag', not_playing, raising=False)
    assert instance.video_details() is None
