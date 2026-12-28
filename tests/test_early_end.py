# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""An episode that ends earlier than Kodi expected, while the popup is open"""

import pytest
import playbackmanager
import player
import state
from test_playbackmanager import Stub

NEXT = {'episodeid': 2, 'playcount': 0, 'title': 'Next', 'season': 1, 'episode': 4, 'art': {}, 'runtime': 1200}


class Page:
    """A popup nobody touches"""
    def __getattr__(self, name):
        return lambda *args, **kwargs: False


@pytest.fixture
def end_early(monkeypatch):
    def run(offered=NEXT):
        """End the third episode in a row, which Up Next started by itself, 10 seconds before its reported end"""
        monkeypatch.setattr(state.State, '_shared_state', {})
        monkeypatch.setattr(state.State, 'play_mode', 0)
        current = state.State()
        current.__dict__.update(playing_next=True, played_in_a_row=3, track=True, include_watched=True, current_episode_id=1)
        actions = []

        class Player(player.UpNextPlayer):
            position = 1170.0

            def __init__(self):  # pylint: disable=super-init-not-called
                self.state = current
                self.api = Stub(reset_addon_data=lambda: actions.append('forget add-on data'), reset_queue=lambda: None)

            def isPlaying(self):  # pylint: disable=invalid-name
                return self.position < 1190

            def getPlayingFile(self):  # pylint: disable=invalid-name
                if not self.isPlaying():
                    raise RuntimeError('Kodi is not playing any media file')
                return 'episode.mkv'

            def getTime(self):  # pylint: disable=invalid-name
                self.getPlayingFile()
                return self.position

            def getTotalTime(self):  # pylint: disable=invalid-name
                return 1200.0

        playing = Player()

        def wait(seconds):  # pylint: disable=unused-argument
            playing.position += 5
            if not playing.isPlaying():
                playing.onPlayBackEnded()  # Kodi calls it while the add-on waits
            return False

        for name, value in {
                'wait_for_abort': wait, 'popup_pages': lambda style: (Page(), Page()), 'close_if_highlighted': lambda page: False,
                'credits_autoplay_deadline': lambda *args: None, 'get_setting_int': lambda name: 0,
                'get_setting_bool': lambda name: False, 'event': lambda **kwargs: None,
                'set_property': lambda *args: None, 'clear_property': lambda *args: None}.items():
            monkeypatch.setattr(playbackmanager, name, value)
        manager = object.__new__(playbackmanager.PlaybackManager)
        manager.__dict__ = {
            'state': current, 'player': playing, '_kodi_stopping': False, '_popup_wake_pending': False, 'log': lambda *args: None,
            'api': Stub(has_addon_data=lambda: {}, queue_next_item=lambda episode: True, reset_addon_data=lambda: None),
            'play_item': Stub(get_next=lambda: (offered, 'library')), 'remember_watched_state': lambda *args: None,
            'remember_resume_point': lambda *args: None, '_play_next': lambda *args: actions.append('play next'),
        }
        manager.launch_up_next()
        if playing.isPlaying():
            playing.position = 1190
            playing.onPlayBackEnded()
        return playing.state, actions
    return run


def test_next_episode_plays_and_counts(end_early):
    result, actions = end_early()
    assert actions == ['play next']
    assert result.played_in_a_row == 4
    assert result.track and result.playing_next


def test_nothing_next_clears_the_state(end_early):
    result, actions = end_early(offered=None)
    assert actions == ['forget add-on data']
    assert result.played_in_a_row == 1
    assert not result.track and not result.playing_next
