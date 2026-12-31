# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Automatic skipping: the note before it, the first intro of a season and shows that keep their intro"""

import pytest
import keptintros
import script
import skip
from test_skip import Button, Player

SKIP, NOTE, KEEP = 'Skip intro', 'Skipping intro', 'Always play this intro'
TEXTS = {30052: SKIP, 30053: 'Skip recap', 30062: NOTE, 30063: 'Skipping recap', 30064: KEEP, 30065: 'None yet', 30665: 'Shows'}


def episode(number=2, season=1, show='Example Show', kind='intro', start=0, end=90):
    return {'current_episode': {'showtitle': show, 'season': season, 'episode': number},
            'skip_segments': [{'kind': kind, 'start': start, 'end': end}]}


@pytest.fixture
def skipper(monkeypatch, tmp_path):
    settings = {'enableSkipSegments': True, 'autoSkipIntro': True, 'autoSkipRecap': True}
    monkeypatch.setattr(skip, 'get_setting_bool', lambda key, default=None: settings.get(key, default))
    monkeypatch.setattr(skip, 'binge_mode', lambda: settings.get('bingeMode', False))
    monkeypatch.setattr(keptintros, 'translatePath', lambda path: str(tmp_path / 'service.upnext'))
    for module in (skip, keptintros):
        monkeypatch.setattr(module, 'localize', TEXTS.get)
    buttons = []
    result = skip.Skipper(Player(), button_factory=lambda label, on_skip: buttons.append(Button(label, on_skip)) or buttons[-1])
    result.settings, result.buttons = settings, buttons
    return result


def play(skipper, data, seconds, start=0):
    """Play on from a position, one look a second"""
    for time in range(start, start + seconds):
        skipper.player.time = time
        skipper.update(data, time)


def back(skipper):
    skipper.buttons[-1].dismissed = True


def labels(skipper):
    return [button.label for button in skipper.buttons]


def test_a_skip_stays_silent_without_the_new_settings(skipper):
    play(skipper, episode(1), 1)
    assert skipper.player.seeks == [90.0] and not skipper.buttons


@pytest.mark.parametrize('kind,label', [('intro', NOTE), ('recap', 'Skipping recap')])
def test_the_note_comes_first(skipper, kind, label):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(kind=kind), 3)
    assert labels(skipper) == [label] and not skipper.player.seeks
    play(skipper, episode(kind=kind), 3, start=3)
    assert skipper.player.seeks == [90.0] and skipper.buttons[0].closed


def test_ok_on_the_note_skips_at_once(skipper):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(), 2)
    skipper.buttons[0].press()
    play(skipper, episode(), 5, start=2)
    assert skipper.player.seeks == [90.0] and labels(skipper) == [NOTE]


def test_the_note_waits_while_paused(skipper):
    skipper.settings['noteBeforeSkip'] = True
    for _ in range(20):
        skipper.update(episode(), 1)
    assert labels(skipper) == [NOTE] and not skipper.player.seeks


def test_no_note_for_a_range_that_is_nearly_over(skipper):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(end=4), 1)
    assert skipper.player.seeks == [4.0] and not skipper.buttons


def test_back_on_the_note_plays_the_intro(skipper):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(), 2)
    back(skipper)
    play(skipper, episode(), 80, start=2)
    play(skipper, episode(), 80)  # rewound: not again
    assert not skipper.player.seeks and labels(skipper) == [NOTE, KEEP]
    assert skipper.buttons[1].closed and keptintros.load() == []


def test_a_show_can_keep_its_intro(skipper):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(), 2)
    back(skipper)
    play(skipper, episode(), 1, start=2)
    skipper.buttons[1].press()
    play(skipper, episode(), 80, start=3)
    assert keptintros.load() == ['Example Show'] and not skipper.player.seeks
    skipper.reset()
    play(skipper, episode(3, show='example show '), 80)
    assert not skipper.player.seeks and labels(skipper) == [NOTE, KEEP, SKIP]
    skipper.reset()
    play(skipper, episode(3, show='Another Show'), 5)
    assert skipper.player.seeks == [90.0]


def test_back_on_the_offer_closes_it(skipper):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(), 2)
    back(skipper)
    play(skipper, episode(), 1, start=2)
    back(skipper)
    play(skipper, episode(), 10, start=3)
    assert labels(skipper) == [NOTE, KEEP] and keptintros.load() == [] and not skipper.player.seeks


@pytest.mark.parametrize('data', [episode(kind='recap'), episode(show=''), episode(show=None),
                                  {'skip_segments': episode()['skip_segments']}])
def test_no_offer_for_a_recap_or_without_a_show(skipper, data):
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, data, 2)
    back(skipper)
    play(skipper, data, 10, start=2)
    assert len(skipper.buttons) == 1 and not skipper.player.seeks


@pytest.mark.parametrize('season,number,skipped', [
    (1, 1, False), ('3', '1', False), (1, 2, True),
    (0, 1, True),  # a special
    (None, 1, True), (1, None, True), ('', '', True),
])
def test_the_first_intro_of_a_season(skipper, season, number, skipped):
    skipper.settings['playFirstIntro'] = True
    play(skipper, episode(number, season), 5)
    assert skipper.player.seeks == ([90.0] if skipped else [])
    assert labels(skipper) == ([] if skipped else [SKIP])


def test_the_first_recap_of_a_season_is_skipped(skipper):
    skipper.settings['playFirstIntro'] = True
    play(skipper, episode(1, kind='recap'), 1)
    assert skipper.player.seeks == [90.0]


def test_binge_mode_skips_all_but_the_intros_a_show_keeps(skipper):
    skipper.settings.update(bingeMode=True, noteBeforeSkip=True, playFirstIntro=True, enableSkipSegments=False)
    play(skipper, episode(1), 1)
    assert skipper.player.seeks == [90.0] and not skipper.buttons
    keptintros.add('Example Show')
    skipper.reset()
    play(skipper, episode(2), 80)
    assert skipper.player.seeks == [90.0] and not skipper.buttons  # the button is off


def test_hiding_ends_the_note(skipper):
    # The Up Next popup closes the button
    skipper.settings['noteBeforeSkip'] = True
    play(skipper, episode(), 1)
    skipper.hide()
    play(skipper, episode(), 1, start=60)
    assert labels(skipper) == [NOTE, NOTE] and not skipper.player.seeks


def test_shows_are_kept_once_and_survive_a_damaged_file(skipper, tmp_path):
    for show in ('Zoë', 'example', 'Example', 'zoË'):
        keptintros.add(show)
    assert keptintros.load() == ['example', 'Zoë'] and skipper
    for text in ('', '{"a": 1}', '["Example", 5'):
        (tmp_path / 'service.upnext' / 'kept_intros.json').write_text(text, encoding='utf-8')
        assert keptintros.load() == []
    (tmp_path / 'service.upnext' / 'kept_intros.json').write_text('["Example", 5]', encoding='utf-8')
    assert keptintros.load() == ['Example']


def test_a_failed_save_does_not_stop_the_service(skipper, monkeypatch):
    def full(*args, **kwargs):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(keptintros.os, 'replace', full)
    keptintros.add('Example')
    assert keptintros.load() == [] and skipper


@pytest.mark.parametrize('ticked,left', [([1], ['B']), ([], []), ([0, 1], ['A', 'B']), (None, ['A', 'B'])])
def test_the_list_in_the_settings(skipper, monkeypatch, ticked, left):
    asked = []

    class Dialog:
        def multiselect(self, heading, options, preselect):
            asked.append((heading, options, preselect))
            return ticked

    monkeypatch.setattr(keptintros, 'Dialog', Dialog)
    keptintros.save(['B', 'A'])
    script.run(['service.upnext', 'kept_intros'])
    assert asked == [('Shows', ['A', 'B'], [0, 1])]
    assert keptintros.load() == left and skipper


def test_the_empty_list_explains_itself(skipper, monkeypatch):
    shown = []
    monkeypatch.setattr(keptintros.Dialog, 'ok', lambda *args: shown.append(args[-2:]))
    keptintros.edit()
    assert shown == [('Shows', 'None yet')] and skipper
