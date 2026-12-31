# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Offering the next movie in the playing movie's set: it only plays when the viewer chooses it"""

import xml.etree.ElementTree as ET
import pytest
import api
import movieset
import playbackmanager
import player
import upnext
from test_playbackmanager import PlayerStub, Stub


def movie(movieid, year, premiered='', playcount=0, setid=5, **details):
    return dict({'movieid': movieid, 'title': 'Movie %d' % movieid, 'year': year, 'premiered': premiered,
                 'playcount': playcount, 'setid': setid, 'runtime': 5460, 'mpaa': 'PG',
                 'art': {'thumb': 'poster.jpg', 'fanart': 'fanart.jpg'}}, **details)


class Library:
    def __init__(self, *movies):
        self.movies = {item['movieid']: item for item in movies}
        self.calls = []

    def __call__(self, method, params=None, **kwargs):
        self.calls.append((method, params))
        if method == 'VideoLibrary.GetMovieDetails':
            item = self.movies.get(params['movieid'])
            if not item:
                return {'error': {}}
            return {'result': {'moviedetails': {key: item[key] for key in ['movieid'] + params['properties'] if key in item}}}
        if method == 'VideoLibrary.GetMovieSetDetails':
            found = [{key: item[key] for key in ['movieid'] + params['movies']['properties']}
                     for item in self.movies.values() if item['setid'] == params['setid']]
            return {'result': {'setdetails': {'label': 'The Set', 'movies': found}}}
        assert method == 'Player.Open', method
        return {'result': 'OK'}

    def opened(self):
        return [params for method, params in self.calls if method == 'Player.Open']


@pytest.fixture
def library(monkeypatch):
    fake = Library(movie(3, 2003), movie(1, 2001), movie(2, 2002))
    monkeypatch.setattr(movieset, 'jsonrpc', fake)
    monkeypatch.setattr(movieset, 'localize', lambda string_id: 'Movie {0} of {1}')
    return fake


def next_id(movieid, include_watched=False):
    return (movieset.next_movie_in_set(movieid, include_watched) or {}).get('movieid')


def test_next_movie_follows_the_release_order(library):
    assert [next_id(movieid) for movieid in (1, 2, 3)] == [2, 3, None]


def test_movie_without_a_set_or_library_entry_has_no_next(library):
    library.movies[9] = movie(9, 2001, setid=0)
    assert next_id(9) is None
    assert next_id(404) is None
    assert not [call for call in library.calls if call[0] == 'VideoLibrary.GetMovieSetDetails']


@pytest.mark.parametrize('dates', [('2001-03-01', '2001-11-01'), ('', '')])
def test_two_movies_from_one_year(library, dates):
    library.movies = {1: movie(1, 2001, dates[0]), 2: movie(2, 2001, dates[1]), 3: movie(3, 2002)}
    assert [next_id(movieid) for movieid in (1, 2, 3)] == [2, 3, None]


@pytest.mark.parametrize('include_watched,expected', [(False, 3), (True, 2)])
def test_watched_movies_are_skipped_unless_included(library, include_watched, expected):
    library.movies[2]['playcount'] = 1
    assert next_id(1, include_watched) == expected


def test_popup_details(library):
    item = movieset.next_movie_in_set(1, False)
    assert (item['type'], item['movieset'], item['showtitle'], item['firstaired']) == ('movie', 'The Set', 'The Set', '2002')
    assert item['moviefacts'] == '2002  ·  1h 31m  ·  PG  ·  Movie 2 of 3'
    assert item['art']['thumb'] == 'fanart.jpg'
    assert 'episodeid' not in item


@pytest.mark.parametrize('data,playing,expected', [
    ({}, {'type': 'movie', 'id': 60}, 60),
    ({}, {'type': 'movie'}, None),                                          # not in the library
    ({}, {'type': 'episode', 'id': 60}, None),
    ({'current_movie': {'movieid': 60}}, {'type': 'unknown'}, 60),          # an add-on names the movie
    ({'current_movie': {'movieid': 'x'}}, {'type': 'movie', 'id': 7}, None),
    ({'next_episode': {'episodeid': 2}}, {'type': 'movie', 'id': 60}, None),
])
def test_playing_movie_id(data, playing, expected):
    assert movieset.playing_movie_id(data, lambda: {'result': {'item': playing}}) == expected


def test_nothing_playing_is_no_movie():
    assert movieset.playing_movie_id(None, lambda: None) is None


@pytest.fixture
def run(monkeypatch, library):
    def _run(action=None, data=None, settings=None, position=False, change=None, playing=None):
        events, pages, window = [], [], {}
        clock = Stub(time=100.0, file='movie1.mkv', rewound=False)
        # What the last episode left behind
        state = Stub(playing_next=True, queued=False, track=True, include_watched=False, pause=False, play_mode=0,
                     current_episode_id=42, current_tv_show_id=7, played_in_a_row=2,
                     watch_timer=Stub(observe=lambda *args: None))

        def playing_file():
            if clock.file is None:
                raise RuntimeError('No active playback')
            return clock.file

        class Page(upnext.UpNext):
            def __init__(self, window_file, *args):  # pylint: disable=super-init-not-called
                self.window_file, self.properties, self.open = window_file, {}, False
                pages.append(self)

            def show(self):
                self.open = True
                self.set_info()

            def close(self):
                self.open = False

            def getControl(self, control):  # pylint: disable=invalid-name
                return Stub(setPercent=lambda percent: None)

            def setProperty(self, key, value):  # pylint: disable=invalid-name
                self.properties[key] = value

        def tick(seconds):
            clock.time += 0.5
            if clock.time == 102:
                if change == 'abort':
                    return True
                if change == 'error':
                    raise ValueError('broken window')
                if change in ('replaced', 'stopped'):
                    clock.file = 'other.mkv' if change == 'replaced' else None
                if change == 'rewound' and not clock.rewound:
                    clock.time, clock.rewound = 20.0, True
                if action:
                    {'watch': lambda page: page.onClick(3012), 'close': lambda page: page.onClick(3013),
                     'back': lambda page: page.onAction(92)}[action](pages[0])
            assert clock.time < 200, 'The popup did not close'
            return False

        class Manager(playbackmanager.PlaybackManager):
            def __init__(self):  # pylint: disable=super-init-not-called
                self.state = state
                self.player = PlayerStub(getPlayingFile=playing_file, getTime=lambda: clock.time, getTotalTime=lambda: 110.0,
                                         isPlaying=lambda: True, stop=lambda: events.append('stop'))
                item = playing or {'type': 'movie', 'id': 1}
                self.api = Stub(has_addon_data=lambda: data or {}, get_now_playing=lambda: {'result': {'item': item}},
                                reset_addon_data=lambda: events.append('reset'),
                                is_before_popup=lambda play_time, total_time: total_time - play_time > 15)
                self.play_item = Stub(get_playlist_position=lambda: position, get_next=lambda: events.append('episodes') or (None, 'library'))

            def log(self, *args):
                pass

        values = dict({'nextMovieInSet': True}, **(settings or {}))
        monkeypatch.setattr(playbackmanager, 'get_setting_bool', lambda key, default=False: values.get(key, default))
        monkeypatch.setattr(playbackmanager, 'get_setting_int', lambda key, default=0: values.get(key, 1))
        monkeypatch.setattr(playbackmanager, 'getCondVisibility', lambda condition: False)
        monkeypatch.setattr(playbackmanager, 'addon_path', lambda: '')
        monkeypatch.setattr(playbackmanager, 'set_property', window.__setitem__)
        monkeypatch.setattr(playbackmanager, 'clear_property', lambda key: window.pop(key, None))
        monkeypatch.setattr(playbackmanager, 'wait_for_abort', tick)
        monkeypatch.setattr(playbackmanager, 'event', lambda **kwargs: events.append('signal'))
        monkeypatch.setattr(playbackmanager, 'mark_watched', lambda *args: events.append('marked'))
        monkeypatch.setattr(playbackmanager, 'UpNext', Page)
        monkeypatch.setattr('popup.localize_time', lambda time: time.strftime('%H:%M'))
        manager = Manager()
        try:
            manager.replaced = manager.launch_up_next()
        finally:
            assert not window, 'The dialog property was left set'
            assert not any(page.open for page in pages)
        return Stub(events=events, page=pages[0] if pages else None, manager=manager, state=state, clock=clock,
                    opened=library.opened())
    return _run


def test_watch_now_plays_the_movie(run):
    result = run('watch')
    assert result.opened == [{'item': {'movieid': 2}, 'options': {'resume': False}}]
    assert result.events == ['reset']
    assert result.state.playing_next is False


@pytest.mark.parametrize('settings', [
    {}, {'bingeMode': True, 'autoPlayCreditsTime': 5}, {'autoPlayMode': 1}, {'stopAfterClose': True},
])
@pytest.mark.parametrize('data', [None, {'current_movie': {'movieid': 1}, 'notification_offset': 90}])
def test_without_an_answer_the_movie_plays_to_its_end(run, settings, data):
    result = run(settings=settings, data=data)
    assert result.clock.time >= 109   # the popup stayed until the end, whatever the credits delay says
    assert result.opened == [] and result.events == ['reset']
    assert result.manager.popup_shown and result.manager.replaced is False


@pytest.mark.parametrize('action,stop_after_close,stopped', [
    ('close', False, False), ('close', True, True), ('back', True, False),
])
def test_close_and_back(run, action, stop_after_close, stopped):
    result = run(action, settings={'stopAfterClose': stop_after_close})
    assert result.opened == []
    assert ('stop' in result.events) is stopped


def test_the_last_episode_is_left_alone(run):
    state = run('watch').state
    assert (state.current_episode_id, state.current_tv_show_id, state.played_in_a_row) == (42, 7, 2)


@pytest.mark.parametrize('resume,setting,expected', [(600, True, True), (600, False, False), (0, True, False)])
def test_partly_watched_movie_resumes(run, library, resume, setting, expected):
    library.movies[2]['resume'] = {'position': resume, 'total': 5460}
    result = run('watch', settings={'resumeNextEpisode': setting})
    assert result.opened[0]['options'] == {'resume': expected}


def test_add_on_movie_plays_from_the_library(run):
    result = run('watch', data={'current_movie': {'movieid': 2}, 'notification_offset': 90}, playing={'type': 'unknown'})
    assert result.opened == [{'item': {'movieid': 3}, 'options': {'resume': False}}]


@pytest.mark.parametrize('change,replaced', [('replaced', True), ('stopped', False), ('abort', False)])
def test_other_endings_play_and_stop_nothing(run, change, replaced):
    result = run(change=change)
    assert result.opened == [] and 'stop' not in result.events
    assert result.manager.replaced is replaced


@pytest.mark.parametrize('action,change,returns', [(None, 'rewound', True), ('back', None, True), ('close', None, False)])
def test_popup_can_return_after_back_or_rewinding(run, action, change, returns):
    result = run(action, change=change)
    assert result.opened == [] and 'stop' not in result.events and result.manager.replaced is False
    assert result.manager.return_count == (2 if returns else None)
    assert ('reset' in result.events) is not returns  # the service loop needs the add-on's data for that


def test_an_error_closes_the_popup(run):
    with pytest.raises(ValueError):
        run(change='error')


def test_no_popup_after_the_last_movie(run):
    result = run(playing={'type': 'movie', 'id': 3})
    assert result.page is None and result.events == [] and not result.manager.popup_shown


@pytest.mark.parametrize('options', [
    {'settings': {'nextMovieInSet': False}},
    {'position': 1},                                 # the playlist's next item keeps priority
    {'playing': {'type': 'episode', 'id': 1}},
])
def test_other_videos_take_the_usual_path(run, options):
    result = run(**options)
    assert result.events == ['episodes'] and result.page is None


def test_popup_properties(run):
    properties = run('watch').page.properties
    assert (properties['movieset'], properties['tvshowtitle'], properties['title']) == ('The Set', 'The Set', 'Movie 2')
    assert (properties['seasonepisode'], properties['season'], properties['episode']) == ('', '', '')
    assert properties['year'] == '2002' and properties['credits_countdown'] == ''
    assert properties['remaining_time'] and properties['endtime']


@pytest.mark.parametrize('data,expected', [({'notification_offset': 6000}, 1200), ({}, 60)])
def test_popup_time(monkeypatch, data, expected):
    # The add-on's credits start, else the usual time for the movie's length
    monkeypatch.setattr(api, 'get_setting_bool', lambda key: True)
    monkeypatch.setattr(api, 'get_setting_int', lambda key: {'autoPlayTimeXL': 60}[key])
    instance = object.__new__(api.Api)
    instance.__dict__ = {'data': data}
    assert instance.notification_time(total_time=7200) == expected


@pytest.mark.parametrize('content,setting,expected', [('movies', True, True), ('movies', False, False), ('', True, False)])
def test_movies_are_only_tracked_with_the_setting(monkeypatch, content, setting, expected):
    monkeypatch.setattr(player, 'getCondVisibility', lambda condition: condition == 'videoplayer.content(%s)' % content)
    monkeypatch.setattr(player, 'get_setting_bool', lambda key: setting if key == 'nextMovieInSet' else False)
    assert player.UpNextPlayer.is_trackable(object.__new__(player.UpNextPlayer)) is expected


@pytest.mark.parametrize('style', ['', '-classic', '-simple'])
def test_windows_name_the_set_instead_of_counting_down(style):
    root = ET.parse('resources/skins/default/1080i/script-upnext-upnext%s.xml' % style).getroot()
    shown = {}
    for control in root.iter('control'):
        for number in ('30036', '30037', '30054', '30055', '30058'):
            if '[service.upnext %s]' % number in (control.findtext('label') or ''):
                shown.setdefault(number, []).append(control.findtext('visible'))
    assert shown.pop('30058') == ['!String.IsEmpty(Window.Property(movieset))']
    assert shown
    # Movies never have a credits countdown, so those labels stay hidden too
    for condition in sum(shown.values(), []):
        assert condition.startswith(('String.IsEmpty(Window.Property(movieset)) + ',
                                     'String.IsEqual(Window.Property(credits_countdown),true)'))


@pytest.mark.parametrize('binge,delay', [(True, 0), (False, 5)])
def test_movie_credits_are_never_cut_short(monkeypatch, binge, delay):
    # A movie in a followed playlist uses the usual popup, which can move on during an episode's credits
    monkeypatch.setattr(api, 'binge_mode', lambda: binge)
    monkeypatch.setattr(api, 'get_setting_int', lambda key: delay)
    data = {'notification_offset': 6000}
    assert api.credits_autoplay_deadline(data, 6000, 7200) == 6000 + (delay or api.BINGE_CREDITS_DELAY)
    assert api.credits_autoplay_deadline(dict(data, current_movie={'movieid': 1}), 6000, 7200) is None
