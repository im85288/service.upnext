# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)
"""Translations must load in Kodi and keep the English label formatting"""

import re
from pathlib import Path

import polib
import pytest

LANGUAGES = Path(__file__).resolve().parent.parent / 'resources' / 'language'
# Kodi only reads a folder named after one of its language add-ons (resource.language.<id>).
# Add a new translation's id here after checking Kodi has that language add-on.
KODI_LANGUAGES = {
    'cs_cz', 'de_de', 'el_gr', 'en_gb', 'es_es', 'fi_fi', 'fr_fr', 'hi_in', 'hr_hr', 'hu_hu', 'it_it',
    'ja_jp', 'ko_kr', 'nl_nl', 'pl_pl', 'pt_br', 'ro_ro', 'ru_ru', 'sk_sk', 'sv_se', 'uk_ua', 'zh_cn', 'zh_tw',
}
# Kodi label tags and info labels; a missing closing tag runs its formatting into the rest of the label
MARKUP = re.compile(r'\$INFO\[[^\]]*\]|\$ADDON\[[^\]]*\]|\[/?(?:B|I|UPPERCASE|LOWERCASE|CAPITALIZE)\]|\[/?COLOR[^\]]*\]|\{\d\}')
FOLDERS = sorted(path for path in LANGUAGES.iterdir() if path.is_dir())


def strings(folder):
    # polib also reads entries whose msgid or msgstr is wrapped over several lines
    return {entry.msgctxt: (entry.msgid, entry.msgstr) for entry in polib.pofile(str(folder / 'strings.po'))}


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_folder_is_a_kodi_language(folder):
    assert folder.name.startswith('resource.language.')
    assert folder.name[len('resource.language.'):] in KODI_LANGUAGES


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_strings_are_separated_by_an_empty_line(folder):
    # Kodi ends a string at an empty line, so it skips one that follows a line with only a space. polib doesn't mind.
    blocks = (folder / 'strings.po').read_text(encoding='utf-8').split('\n\n')
    joined = [ids for ids in (re.findall(r'^msgctxt "#(\d+)"', block, re.MULTILINE) for block in blocks) if len(ids) > 1]
    assert not joined


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_translations_keep_the_label_markup(folder):
    english = strings(LANGUAGES / 'resource.language.en_gb')
    different = [msgctxt for msgctxt, (_, msgstr) in strings(folder).items()
                 if msgstr and msgctxt in english
                 and sorted(MARKUP.findall(msgstr)) != sorted(MARKUP.findall(english[msgctxt][0]))]
    assert not different


@pytest.mark.parametrize('folder', FOLDERS, ids=lambda folder: folder.name)
def test_popup_style_help_names_every_style(folder):
    texts = strings(folder)
    help_text = texts['#30900'][1] or texts['#30900'][0]
    for style in ('#30038', '#30039', '#30045'):  # Simple, Fancy, Classic
        name = texts[style][1] or texts[style][0]
        assert name[:4].lower() in help_text.lower(), '%s is missing from #30900' % name  # the ending can differ
