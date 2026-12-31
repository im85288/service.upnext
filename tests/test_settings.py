# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""resources/settings.xml (Kodi's version 1 settings format) against the strings and the code"""

import glob
import re
from xml.etree import ElementTree
import polib
import pytest
from skip import AUTO_SKIP_SETTINGS

ROOT = ElementTree.parse('resources/settings.xml').getroot()
SETTINGS = ROOT.findall('.//setting')
IDS = [setting.get('id') for setting in SETTINGS]
ENGLISH = {int(entry.msgctxt[1:]): entry.msgid
           for entry in polib.pofile('resources/language/resource.language.en_gb/strings.po')}


def is_visible(setting, values):
    """Return whether Kodi shows a setting, given the values of the others"""
    def holds(condition):
        if condition.tag in ('and', 'or'):
            return (all if condition.tag == 'and' else any)(holds(part) for part in condition)
        return values[condition.get('setting')] == condition.text

    return all(holds(dependency[0] if len(dependency) else dependency)
               for dependency in setting.iter('dependency') if dependency.get('type') == 'visible')


def test_new_settings_format():
    assert ROOT.get('version') == '1'
    assert [section.get('id') for section in ROOT.findall('section')] == ['service.upnext']
    assert len(IDS) == len(set(IDS))


@pytest.mark.parametrize('setting', SETTINGS, ids=IDS)
def test_every_setting_has_a_label_and_help_in_english(setting):
    # Kodi shows the help in the settings window's help area, which was empty in the old format (#395)
    assert int(setting.get('label')) in ENGLISH
    assert int(setting.get('help')) in ENGLISH


def test_category_group_and_option_labels_exist():
    labels = [element.get('label') for element in ROOT.iter() if element.tag in ('category', 'group', 'option')]
    missing = [label for label in labels if label and int(label) not in ENGLISH]
    assert not missing


def test_labels_stay_short():
    # Skins such as Arctic Fuse 3 cut long labels off; the explanation belongs in the help text
    long_labels = {setting.get('id'): ENGLISH[int(setting.get('label'))] for setting in SETTINGS
                   if len(re.sub(r'\[/?COLOR[^\]]*\]', '', ENGLISH[int(setting.get('label'))])) > 36}
    assert not long_labels


def test_the_list_of_saved_shows_opens_in_binge_mode():
    # Kodi also greys out a setting whose parent is disabled, as "Show a Skip button" is in Binge mode
    setting = ROOT.find('.//setting[@id="keptIntros"]')
    assert setting.get('parent') is None
    assert not [dependency for dependency in setting.iter('dependency') if dependency.get('type') == 'enable']


@pytest.mark.parametrize('path', glob.glob('resources/language/*/strings.po'))
def test_category_names_fit_their_button(path):
    names = {entry.msgctxt: entry.msgstr or entry.msgid for entry in polib.pofile(path)}
    categories = [names['#' + category.get('label')] for category in ROOT.iter('category')]
    assert len(categories) <= 6  # what fits on a page in Kodi's own skin
    assert not [name for name in categories if len(name) > 26]


@pytest.mark.parametrize('category', ROOT.findall('.//category'), ids=lambda category: category.get('id'))
def test_a_category_fits_on_one_page(category):
    # The Skip settings were hard to find on row 24 of a category. The expert category only has test buttons below
    defaults = {setting.get('id'): setting.findtext('default') for setting in SETTINGS}
    rows = [setting.get('id') for setting in category.iter('setting')
            if category.get('id') != 'expert' and is_visible(setting, defaults)]
    assert len(rows) <= 10  # rows on a page in Kodi's own skin


def test_dependencies_and_parents_name_real_settings():
    for setting in SETTINGS:
        assert setting.get('parent') in (None, *IDS)
        for dependency in setting.iter('dependency'):
            assert dependency.get('type') in ('enable', 'visible')
            conditions = list(dependency.iter('condition')) or [dependency]
            assert all(condition.get('setting') in IDS and condition.text in ('true', 'false') for condition in conditions)


@pytest.mark.parametrize('switched_on,shown', [
    ('', ''),
    ('enableSkipSegments', 'autoSkipIntro autoSkipRecap'),
    ('enableSkipSegments autoSkipRecap', 'autoSkipIntro autoSkipRecap noteBeforeSkip'),
    ('enableSkipSegments autoSkipIntro', 'autoSkipIntro autoSkipRecap noteBeforeSkip playFirstIntro keptIntros'),
    ('autoSkipIntro autoSkipRecap', ''),
    ('bingeMode', 'keptIntros'),  # it plays the intros of these shows as well
    ('bingeMode enableSkipSegments', 'autoSkipIntro autoSkipRecap keptIntros'),
])
def test_skip_settings_show_when_they_apply(switched_on, shown):
    category = ROOT.find('.//category[@id="skip"]')
    values = {setting.get('id'): str(setting.get('id') in switched_on.split()).lower() for setting in SETTINGS}
    assert [setting.get('id') for setting in category.iter('setting') if setting.get('id') != 'enableSkipSegments'
            and is_visible(setting, values)] == shown.split()


def test_every_setting_the_code_reads_exists():
    used = set()
    for path in glob.glob('resources/lib/*.py'):
        with open(path, encoding='utf-8') as handle:
            used.update(re.findall(r"get_setting(?:_bool|_int)?\('(\w+)'", handle.read()))
    # skip.py reads the auto-skip settings through a lookup table
    used.update(AUTO_SKIP_SETTINGS.values())
    assert used and not used - set(IDS)


def test_translations_keep_label_markup_out_of_help():
    # 30651 was a grey separator label and is now Binge mode's help text
    for path in glob.glob('resources/language/*/strings.po'):
        for entry in polib.pofile(path):
            if entry.msgctxt == '#30651':
                assert '[COLOR' not in entry.msgid + entry.msgstr, path
