# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

import pytest
import api
import playbackmanager
import popup as popup_module
import upnext
import watchtimer
from datetime import datetime, timedelta
from watchtimer import WatchTimer
from test_playbackmanager import PlayerStub, Stub


@pytest.mark.parametrize('offset,delay,play_time,total_time,expected', [
    (120, 6, 120, 200, 126),
    ('120', 6, 130, 200, 136),
    (150, 6, 120, 200, 156),
    (195, 6, 198, 200, 200),
    (120, 0, 120, 200, None),
    (None, 6, 120, 200, None),
    ('invalid', 6, 120, 200, None),
    (-1, 6, 120, 200, None),
    (0, 6, 120, 200, None),
    (200, 6, 120, 200, None),
    (float('nan'), 6, 120, 200, None),
    (float('inf'), 6, 120, 200, None),
])
def test_credits_deadline_requires_valid_metadata(monkeypatch, offset, delay, play_time, total_time, expected):
    instance = object.__new__(api.Api)
    instance.data = {'notification_offset': offset}
    monkeypatch.setattr(api, 'get_setting_int', lambda key: delay)
    assert api.credits_autoplay_deadline(instance.data, play_time, total_time) == expected


def test_notification_time_keeps_priority_without_changing_credits_start(monkeypatch):
    instance = object.__new__(api.Api)
    instance.data = {'notification_time': 80, 'notification_offset': 150}
    monkeypatch.setattr(api, 'get_setting_int', lambda key: 6)
    assert instance.notification_time(total_time=200) == 80
    assert api.credits_autoplay_deadline(instance.data, 120, 200) == 156


@pytest.fixture
def run_credits(monkeypatch):
    def run(action=None, offset=120, delay=6, mode=0, source='addon', queued=False, still=False, pause=False,
            replace=False, runtime=None, timed=False, late=None, pause_until_next=False, switched_mode=None,
            playlist_edit=None, focus=None, close_when_highlighted=False, stop_after_close=True, rewind=None):
        events, popups = [], []
        clock = Stub(time=120.0, ticks=0, active=True, file='current.mkv', replaced=None, window={}, error=None,
                     playlist_checks=[])
        state = Stub(playing_next=False, queued=False, track=True, include_watched=True,
                     current_episode_id='current', play_mode=mode, played_in_a_row=1, pause=False,
                     watch_timer=WatchTimer())
        if switched_mode is not None:
            # The play-next choice changes (Binge mode switched) after the popup read it
            first, reads = state.__dict__.pop('play_mode'), []

            class Switching(Stub):
                @property
                def play_mode(self):
                    reads.append(1)
                    return first if len(reads) == 1 else switched_mode

            state.__class__ = Switching
        if timed:
            state.watch_timer.elapsed = 61
        if late == 'time':
            state.watch_timer.elapsed = 59

        class Popup(upnext.UpNext):
            def __init__(self, *args):
                self.cancel = self.dismissed = self.watchnow = self.auto_advance = False
                self.current_progress_percent = 100
                self.progress_step_size = 0
                self.values = []
                self.properties = {}
                self.shown_properties = {}
                popups.append(self)

            def show(self):
                self.shown_properties = self.properties.copy()

            def close(self):
                events.append('close')

            def getFocusId(self):  # pylint: disable=invalid-name
                assert events.count('close') == 0, 'The focus was read after the popup closed'
                if focus is None:
                    raise RuntimeError('No control has the focus')
                return focus

            def getControl(self, control):  # pylint: disable=invalid-name
                return Stub(setPercent=lambda percent: None)

            def setProperty(self, key, value):  # pylint: disable=invalid-name
                self.properties[key] = value
                if key == 'remaining':
                    self.values.append(int(value))

        class StillPopup(Popup):
            stillwatching = False

            def show(self):
                if late:
                    events.append('still-shown')
                super().show()

            def is_still_watching(self):
                return self.stillwatching

            def update_progress_control(self, **kwargs):
                pass

        def sleep(milliseconds):
            clock.ticks += 1
            assert clock.ticks < 1000, 'Popup did not finish'
            state.pause = pause and 2 <= clock.ticks <= 5
            if not state.pause:
                clock.time += .5
            if late and 'still-shown' in events and action == 'watch':
                popups[1].stillwatching = True
            elif late and 'still-shown' in events and action == 'back':
                popups[1].onAction(92)
            elif late and 'still-shown' in events and action == 'stop':
                popups[1].onClick(3013)
            elif late and clock.ticks == 2 and action == 'watch-before-limit':
                popups[0].onClick(3012)
            if not late and clock.ticks == 2 and action in ('back', 'stop', 'watch'):
                if action == 'back':
                    popups[1 if still or timed else 0].onAction(92)
                elif action == 'watch' and (still or timed):
                    popups[1].stillwatching = True
                else:
                    popups[1 if still or timed else 0].onClick(3013 if action == 'stop' else 3012)
            if rewind is not None and clock.ticks == 2:
                clock.time = rewind
            if replace and clock.ticks == 2:
                # Another episode starts and keeps playing past the original credits deadline
                clock.file = 'replacement.mkv'
            if action == 'back-at-expiry' and clock.time >= 126:
                popups[0].onAction(92)
            return action == 'kodi-stops' and clock.ticks == 2

        player = PlayerStub(getTime=lambda: clock.time, getTotalTime=lambda: 200,
                            getPlayingFile=lambda: clock.file, isPlaying=lambda: clock.active and clock.time < 200,
                            stop=lambda: events.append('stop'), playnext=lambda: events.append('playlist-next'),
                            pause=lambda: events.append('pause'))

        class Api(api.Api):
            def __init__(self):
                self.data = {'notification_offset': offset}

            def queue_next_item(self, episode):
                return queued

            def dequeue_next_item(self):
                events.append('dequeue')
                return False

            def reset_addon_data(self):
                events.append('reset')

            def play_addon_item(self):
                events.append('addon-next')

        def updated_playlist_episode():
            # The user puts another item next in the playlist a little after the popup opened
            clock.playlist_checks.append(clock.time)
            if playlist_edit and clock.ticks >= 4 and not clock.window.get('edited'):
                clock.window['edited'] = True
                return playlist_edit
            return None

        class Manager(playbackmanager.PlaybackManager):
            def __init__(self):
                self.api, self.player, self.state = Api(), player, state
                self.play_item = Stub(get_next=lambda: ({'episodeid': 'next', 'playcount': 0, 'runtime': runtime}, source),
                                      updated_playlist_episode=updated_playlist_episode)

            def log(self, *args):
                pass

        def setting(key):
            return {'simpleMode': 0, 'playedInARow': 1 if still else 15, 'autoPlayCreditsTime': delay,
                    'stillWatchingMinutes': 1 if timed or late == 'time' else 0, 'bedtimeHour': 23, 'bedtimeMinute': 0}[key]

        monkeypatch.setattr(api, 'get_setting_int', setting)
        monkeypatch.setattr(playbackmanager, 'get_setting_int', setting)
        bools = {'bedtimeEnabled': late == 'bedtime', 'pauseUntilNext': pause_until_next, 'nextMovieInSet': False,
                 'closeWhenHighlighted': close_when_highlighted, 'stopAfterClose': stop_after_close}
        monkeypatch.setattr(playbackmanager, 'get_setting_bool', lambda key: bools.get(key, True))
        monkeypatch.setattr(playbackmanager, 'monotonic', lambda: clock.time)
        monkeypatch.setattr(playbackmanager, 'getCondVisibility', lambda condition: False)
        monkeypatch.setattr(watchtimer, 'monotonic', lambda: clock.time)
        if late == 'bedtime':
            monkeypatch.setattr(watchtimer, 'datetime', Stub(now=lambda: datetime(2026, 11, 1, 22, 59, 59) + timedelta(seconds=clock.time - 120)))
        monkeypatch.setattr(playbackmanager, 'addon_path', lambda: '')
        monkeypatch.setattr(playbackmanager, 'set_property', clock.window.__setitem__)
        monkeypatch.setattr(playbackmanager, 'clear_property', lambda key: clock.window.pop(key, None))
        monkeypatch.setattr(playbackmanager, 'event', lambda **kwargs: events.append('watched'))
        monkeypatch.setattr(playbackmanager, 'wait_for_abort', sleep)
        monkeypatch.setattr(playbackmanager, 'UpNext', Popup)
        monkeypatch.setattr(playbackmanager, 'StillWatching', StillPopup)
        manager = clock.manager = Manager()
        try:
            clock.replaced = manager.launch_up_next()
        except Exception as exc:  # pylint: disable=broad-exception-caught
            clock.error = exc
        return events, state, clock, popups[0]

    return run


@pytest.mark.parametrize('source,queued,expected', [
    ('addon', False, 'addon-next'),
    ('addon', True, 'playlist-next'),
    ('playlist', False, 'playlist-next'),
])
def test_credits_expiry_advances_once_and_keeps_still_watching_count(run_credits, source, queued, expected):
    events, state, clock, popup = run_credits(source=source, queued=queued)
    assert events.count(expected) == 1
    assert 'stop' not in events
    assert 126 <= clock.time <= 126.5
    assert popup.values[0] == 6 and popup.values[-1] == 0
    assert popup.shown_properties == {'credits_countdown': 'true', 'credits_remaining': '6', 'remaining': '06',
                                      'remaining_time': '0:06', 'remaining_icon': '06'}
    assert popup.properties['credits_remaining'] == '0'
    assert popup.is_auto_advance() and not popup.is_watch_now()
    assert state.played_in_a_row == 2
    assert 'service.upnext.dialog' not in clock.window


def test_credits_expiry_pauses_and_opens_a_queued_addon_item(run_credits):
    events, state, clock, _ = run_credits(queued=True, pause_until_next=True)
    # Paused once before the add-on starts the next episode, which is opened directly, not by the playlist
    assert [event for event in events if event in ('pause', 'addon-next', 'playlist-next')] == ['pause', 'addon-next']
    # Player.Open replaces the video playlist (TMSG_MEDIA_PLAY clears it), the queued entry with it:
    # nothing to dequeue, and reset_queue() must not remove the new item later
    assert not state.queued and 'dequeue' not in events
    assert 'stop' not in events
    assert 126 <= clock.time <= 126.5


@pytest.mark.parametrize('still', [False, True])
def test_kodi_stopping_closes_the_popup_and_leaves_playback_alone(run_credits, still):
    events, _, clock, _ = run_credits(action='kodi-stops', queued=True, still=still)
    assert clock.ticks == 2  # stopped waiting as soon as Kodi asked
    assert 'close' in events
    assert not any(event in events for event in ('stop', 'addon-next', 'playlist-next', 'watched'))
    assert 'service.upnext.dialog' not in clock.window


@pytest.mark.parametrize('action', ['back', 'back-at-expiry'])
def test_back_during_credits_keeps_video_and_does_not_advance(run_credits, action):
    events, _, _, _ = run_credits(action=action, queued=True)
    assert not any(event in events for event in ('stop', 'addon-next', 'playlist-next'))
    assert events.count('dequeue') == 1


def test_elapsed_viewing_time_uses_still_watching_and_resets_on_confirmation(run_credits):
    events, state, _, _ = run_credits(timed=True, action='watch')
    assert events.count('addon-next') == 1
    assert state.watch_timer.elapsed == 0
    assert state.played_in_a_row == 1


@pytest.mark.parametrize('late', ['time', 'bedtime'])
def test_limit_reached_during_next_popup_requires_confirmation_before_credits_advance(run_credits, late):
    events, state, _, _ = run_credits(late=late, action='watch', queued=True)
    assert 'still-shown' in events
    assert events.count('playlist-next') == 1
    assert events.index('still-shown') < events.index('playlist-next')
    assert state.watch_timer.elapsed == 0


@pytest.mark.parametrize('late', ['time', 'bedtime'])
def test_limit_reached_during_popup_does_not_auto_advance_without_confirmation(run_credits, late):
    events, _, _, _ = run_credits(late=late, queued=True)
    assert 'still-shown' in events
    assert 'playlist-next' not in events
    assert 'dequeue' in events


@pytest.mark.parametrize('action', ['back', 'stop'])
def test_back_and_stop_work_after_switching_to_still_watching(run_credits, action):
    events, _, _, _ = run_credits(late='time', action=action, queued=True)
    assert 'still-shown' in events
    assert 'playlist-next' not in events
    assert ('stop' in events) == (action == 'stop')


def test_explicit_watch_now_is_not_replaced_by_late_prompt(run_credits):
    events, _, _, _ = run_credits(late='time', action='watch-before-limit', queued=True)
    assert 'still-shown' not in events
    assert events.count('playlist-next') == 1


@pytest.mark.parametrize('delay', [6, 0])
@pytest.mark.parametrize('queued', [False, True])
def test_replacement_playback_closes_popup_without_advancing(run_credits, delay, queued):
    events, _, clock, popup = run_credits(delay=delay, queued=queued, replace=True)
    assert events == ['close']
    assert not popup.is_auto_advance()
    assert clock.time < 126
    assert clock.replaced is True
    assert 'service.upnext.dialog' not in clock.window


def test_error_while_popup_is_open_closes_it(run_credits):
    # A non-numeric runtime from an add-on makes the progress update raise after the popup is shown
    events, _, clock, _ = run_credits(delay=0, runtime='45')
    assert isinstance(clock.error, TypeError)
    assert events.count('close') == 2
    assert 'service.upnext.dialog' not in clock.window


def test_stop_during_credits_is_called_once_after_close(run_credits):
    events, _, _, _ = run_credits(action='stop', queued=True)
    assert events.count('stop') == 1
    assert events.index('close') < events.index('stop')
    assert not any(event in events for event in ('addon-next', 'playlist-next'))


def test_manual_watch_now_is_still_immediate(run_credits):
    events, state, clock, _ = run_credits(action='watch')
    assert events.count('addon-next') == 1
    assert clock.time < 126
    assert state.played_in_a_row == 1


@pytest.mark.parametrize('options', [{'offset': None}, {'delay': 0}, {'mode': 1}, {'still': True}])
def test_credits_timer_preserves_legacy_modes_and_missing_metadata(run_credits, options):
    _, _, clock, popup = run_credits(**options)
    assert clock.time >= 199
    assert not popup.is_auto_advance()
    assert popup.properties.get('credits_countdown', '') == ''


def test_pause_does_not_use_up_credits_countdown(run_credits):
    events, _, clock, popup = run_credits(pause=True)
    assert events.count('addon-next') == 1
    assert 126 <= clock.time <= 126.5 and clock.ticks == 17
    assert popup.values[-1] == 0


def test_disabling_credits_countdown_clears_previous_skin_properties():
    popup = object.__new__(upnext.UpNext)
    properties = {}
    popup.setProperty = properties.__setitem__
    popup.set_credits_countdown(6)
    popup.set_credits_countdown()
    assert properties['credits_countdown'] == properties['credits_remaining'] == ''


def test_switching_to_stop_during_the_credits_countdown_still_advances(run_credits):
    events, _, clock, _ = run_credits(mode=0, switched_mode=1)
    assert events.count('addon-next') == 1
    assert 'stop' not in events
    assert 126 <= clock.time <= 126.5


def test_playlist_edit_while_the_popup_is_open_shows_the_new_next_item(run_credits):
    inserted = {'title': 'Inserted episode', 'episodeid': -1, 'season': 1, 'episode': 3, 'playcount': 0}
    events, _, clock, popup = run_credits(source='playlist', playlist_edit=inserted)
    assert popup.item is inserted
    assert popup.properties['title'] == 'Inserted episode'
    assert events.count('playlist-next') == 1
    # About once a second, not on every pass of the popup's loop
    assert len(clock.playlist_checks) >= 3
    assert all(later - earlier >= 1 for earlier, later in zip(clock.playlist_checks, clock.playlist_checks[1:]))


@pytest.mark.parametrize('source', ['addon', 'library'])
def test_popup_only_follows_the_playlist_when_the_playlist_plays_next(run_credits, source):
    _, _, clock, popup = run_credits(source=source, playlist_edit={'title': 'Inserted episode'})
    assert clock.playlist_checks == []
    assert popup.item['episodeid'] == 'next'


@pytest.mark.parametrize('runtime,endtime', [(None, ''), (1500, '00:25')])
def test_playlist_edit_shows_the_new_items_end_time(run_credits, monkeypatch, runtime, endtime):
    # Without a credits countdown the popup shows when the next item would end if it started now
    monkeypatch.setattr(popup_module, 'datetime', Stub(now=lambda: datetime(2026, 12, 20)))
    monkeypatch.setattr(popup_module, 'localize_time', lambda time: time.strftime('%H:%M'))
    inserted = {'title': 'Inserted episode', 'episodeid': -1, 'playcount': 0, 'runtime': runtime}
    _, _, clock, popup = run_credits(source='playlist', playlist_edit=inserted, runtime=1800, delay=0)
    assert clock.error is None
    assert popup.item is inserted
    assert popup.properties['endtime'] == endtime


@pytest.mark.parametrize('delay,ends_at', [(6, 126), (0, 199)])   # the credits deadline, the end of the video
@pytest.mark.parametrize('queued', [False, True])
@pytest.mark.parametrize('stop_after_close', [False, True])
def test_highlighted_close_counts_as_pressed(run_credits, delay, ends_at, queued, stop_after_close):
    events, state, clock, popup = run_credits(focus=3013, close_when_highlighted=True, delay=delay, queued=queued,
                                              stop_after_close=stop_after_close)
    assert ends_at <= clock.time <= ends_at + .5
    assert popup.is_cancel() and not popup.is_auto_advance()
    assert not any(event in events for event in ('addon-next', 'playlist-next', 'watched'))
    # A queued episode has to go, or Kodi plays it by itself
    assert events.count('dequeue') == int(queued)
    assert events.count('stop') == int(stop_after_close)
    assert state.playing_next is False


@pytest.mark.parametrize('options', [
    {'focus': 3013, 'close_when_highlighted': False},
    {'focus': 3012}, {'focus': 9000}, {'focus': None},   # Watch now, a neutral control, nothing
])
@pytest.mark.parametrize('delay', [6, 0])
def test_other_highlights_play_the_next_episode(run_credits, options, delay):
    events, _, _, _ = run_credits(delay=delay, **dict({'close_when_highlighted': True}, **options))
    assert events.count('addon-next') == 1 and 'stop' not in events


def test_highlighted_watch_now_is_no_choice_when_set_to_stop(run_credits):
    events, _, _, _ = run_credits(focus=3012, close_when_highlighted=True, mode=1)
    assert 'addon-next' not in events and events.count('stop') == 1


def test_highlighted_close_keeps_the_video_when_set_to_stop(run_credits):
    # Pressing Close lets the video finish (unless Close stops), also when no answer would stop it
    events, _, _, _ = run_credits(focus=3013, close_when_highlighted=True, mode=1, stop_after_close=False)
    assert 'addon-next' not in events and 'stop' not in events


@pytest.mark.parametrize('action,expected', [('watch', 1), ('back', 0)])
def test_an_answer_wins_over_the_highlight(run_credits, action, expected):
    events, _, _, popup = run_credits(action=action, focus=3013, close_when_highlighted=True)
    assert events.count('addon-next') == expected and 'stop' not in events
    assert popup.is_dismissed() is (action == 'back')


def test_still_watching_ignores_the_highlight(run_credits):
    results = [run_credits(still=True, focus=3013, close_when_highlighted=enabled)[0] for enabled in (False, True)]
    assert results[0] == results[1] and 'addon-next' not in results[0]


@pytest.mark.parametrize('still', [False, True])
@pytest.mark.parametrize('queued', [False, True])
def test_rewinding_closes_the_popup_until_it_is_due_again(run_credits, still, queued):
    # The popup opened at 120 of 200 seconds
    events, state, clock, _ = run_credits(rewind=30.0, still=still, queued=queued)
    assert clock.replaced is False and clock.error is None
    assert clock.time < 32, 'The popup stayed open'
    assert 'close' in events and clock.window == {}
    assert not {'stop', 'addon-next', 'playlist-next', 'watched'} & set(events)
    assert events.count('dequeue') == int(queued)
    assert state.playing_next is False and state.played_in_a_row == 1
    # The service loop needs the add-on's data for when the popup returns
    assert clock.manager.return_count == 1 and 'reset' not in events


def test_going_back_a_little_keeps_the_popup(run_credits):
    # Two seconds before the popup's time: closing it to open it again right away would only flicker
    events, _, clock, _ = run_credits(rewind=118.0)
    assert clock.time >= 126
    assert events.count('addon-next') == 1 and clock.manager.return_count is None


@pytest.mark.parametrize('action,returns', [('back', True), ('stop', False), ('watch', False)])
@pytest.mark.parametrize('still', [False, True])
def test_only_back_lets_the_popup_return(run_credits, action, returns, still):
    events, _, clock, _ = run_credits(action=action, still=still, stop_after_close=False)
    assert clock.manager.return_count == (1 if returns else None)
    assert ('reset' in events) is not returns


@pytest.mark.parametrize('value,expected', [
    ('150', 150), (150.9, 150), ('150.5', 150),
    ('2:30', None), ('soon', None), ([150], None), ({'at': 150}, None), (float('nan'), None), (float('inf'), None),
])
@pytest.mark.parametrize('key', ['notification_time', 'notification_offset'])
def test_addon_times_that_are_not_numbers_are_ignored(monkeypatch, key, value, expected):
    # The service loop reads this every second: an error here stopped the service until Kodi restarted
    monkeypatch.setattr(api, 'get_setting_bool', lambda name: False)
    monkeypatch.setattr(api, 'get_setting_int', lambda name: 30)
    instance = object.__new__(api.Api)
    messages = []
    instance.log = lambda msg, level=2: messages.append(msg)
    instance.addon_data_received({key: value})
    if expected is None:
        assert instance.notification_time(total_time=200) == 30
        assert messages[-1] == "Ignoring the add-on's %s, as it is not a number of seconds" % key
    else:
        assert instance.notification_time(total_time=200) == (expected if key == 'notification_time' else 200 - expected)
        assert len(messages) == 1
