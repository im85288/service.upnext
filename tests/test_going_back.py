# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Going back to a video whose popup was already handled, without stopping playback in between"""

import pytest
import monitor
import player
from test_playbackmanager import Stub

FIRST, SECOND, CLIP = 'first.mkv', 'second.mkv', 'clip.mkv'
START, END = 10.0, 1190.0  # positions in videos of 1200 seconds, with the popup 30 seconds before the end


@pytest.fixture
def popups(monkeypatch):
    """Play (file, position) ticks through the service loop and the real player callbacks, and return the
    files that got a popup. A tick can name the callbacks Kodi sends before it"""
    def run(*ticks):
        shown = []
        now = {'tick': -1}

        def current():
            return ticks[min(max(now['tick'], 0), len(ticks) - 1)]

        class Player(player.UpNextPlayer):
            def __init__(self):  # pylint: disable=super-init-not-called
                self.state = Stub(last_file=None, track=False, pause=False, queued=False, playing_next=False,
                                  played_in_a_row=1, current_tv_show_id=None, check_video_at=None)
                self.api = Stub(has_addon_data=lambda: {}, reset_addon_data=lambda: None)

            def isPlaying(self):  # pylint: disable=invalid-name
                return current()[0] is not None

            isPlayingVideo = isPlaying

            def getPlayingFile(self):  # pylint: disable=invalid-name
                if current()[0] is None:
                    raise RuntimeError('Kodi is not playing any media file')
                return current()[0]

            def getTotalTime(self):  # pylint: disable=invalid-name
                return 1200.0

            def getTime(self):  # pylint: disable=invalid-name
                return current()[1]

            def isExternalPlayer(self):  # pylint: disable=invalid-name
                return False

        class Monitor(monitor.UpNextMonitor):
            def __init__(self):  # pylint: disable=super-init-not-called
                self.player = Player()
                self.api = Stub(data={}, encoding='base64', has_addon_data=lambda: {}, notification_time=lambda total_time: 30)
                self.playback_manager = Stub(
                    popup_shown=True, return_count=None, launch_up_next=lambda: shown.append(current()[0]), check_previous_watched=lambda: None,
                    resume_next_episode=lambda: None, demo=Stub(hide=lambda: None))
                self.skipper = Stub(update=lambda *args: None, hide=lambda: None, reset=lambda: None)
                self._sleep_state = self._playback_state = self._waiting_for = None
                self._wake_retries = 0

            def abortRequested(self):  # pylint: disable=invalid-name
                return False

            def waitForAbort(self, timeout):  # pylint: disable=invalid-name
                now['tick'] += 1
                if now['tick'] >= len(ticks):
                    return True
                for callback in current()[2:]:
                    getattr(self.player, callback)()
                return False

            def log(self, msg, level=1):
                pass

        # Up Next follows everything here but the clip
        monkeypatch.setattr(player, 'getCondVisibility', lambda condition: current()[0] != CLIP and 'episodes' in condition)
        monkeypatch.setattr(player, 'get_setting_bool', lambda key: False)
        monkeypatch.setattr(player, 'monotonic', lambda: 10 * now['tick'])
        monkeypatch.setattr(monitor, 'get_property', lambda name: '')
        monkeypatch.setattr(monitor, 'get_setting_bool', lambda name: False)
        Monitor().run()
        return shown
    return run


@pytest.mark.parametrize('between', [SECOND, CLIP])
def test_going_back_shows_the_popup_again(popups, between):
    # Kodi sends no stop or end when another video replaces the playing one
    assert popups(
        (FIRST, START, 'onAVStarted'), (FIRST, END),
        (between, START, 'onAVStarted'), (between, 600.0),
        (FIRST, START, 'onAVStarted'), (FIRST, END),
    ) == [FIRST, FIRST]


def test_both_videos_get_their_popup(popups):
    assert popups(
        (FIRST, START, 'onAVStarted'), (FIRST, END),
        (SECOND, START, 'onAVStarted'), (SECOND, 600.0), (SECOND, END),
        (FIRST, START, 'onAVStarted'), (FIRST, 600.0), (FIRST, END),
    ) == [FIRST, SECOND, FIRST]


def test_a_handled_popup_does_not_return_after_a_pause(popups):
    assert popups(
        (FIRST, START, 'onAVStarted'), (FIRST, END),
        (FIRST, END, 'onPlayBackPaused'), (FIRST, END, 'onPlayBackResumed'), (FIRST, END + 1),
    ) == [FIRST]


def test_a_late_start_callback_does_not_bring_the_popup_back(popups):
    # An add-on's data can start the tracking before Kodi's own callback for the same video arrives
    assert popups(
        (FIRST, END, 'enable_tracking'),
        (FIRST, END, 'onAVStarted'), (FIRST, END + 1),
    ) == [FIRST]


def test_a_start_callback_after_playback_ended_is_harmless(popups):
    assert popups((FIRST, START, 'onAVStarted'), (FIRST, END), (None, 0, 'onAVStarted')) == [FIRST]
