# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Jatin Sharma
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.


import os
import struct
import unittest
from unittest.mock import patch

from test.picardtestcase import PicardTestCase

from picard.const.language_rules import (
    ISO_639_3_TO_LOCALES,
    LANGUAGE_PREFIXES,
    SCRIPT_PREFIXES_KEY,
    SCRIPT_TITLECASE_LOWERCASE_KEY,
    TITLECASE_LOWERCASE_WORDS,
    get_language_prefixes,
    get_supported_prefix_languages,
    get_supported_titlecase_languages,
    get_titlecase_lowercase_words,
)
from picard.i18n import setup_i18n
from picard.metadata import Metadata
from picard.script import ScriptParser


localedir = os.path.join(os.path.dirname(__file__), '..', 'picard', 'locale')


def _write_mo(path: str, messages: dict[str, str]) -> None:
    entries = {'': 'Content-Type: text/plain; charset=UTF-8\nContent-Transfer-Encoding: 8bit\n'}
    entries.update(messages)
    keys = sorted(entries)
    ids = b''.join(k.encode('utf-8') + b'\x00' for k in keys)
    strs = b''.join(entries[k].encode('utf-8') + b'\x00' for k in keys)
    n = len(keys)
    keystart = 28 + 16 * n
    valstart = keystart + len(ids)
    koffsets = []
    voffsets = []
    koff = keystart
    voff = valstart
    for key in keys:
        kb = key.encode('utf-8')
        vb = entries[key].encode('utf-8')
        koffsets.append((len(kb), koff))
        voffsets.append((len(vb), voff))
        koff += len(kb) + 1
        voff += len(vb) + 1
    out = bytearray(struct.pack('<7I', 0x950412DE, 0, n, 28, 28 + 8 * n, 0, 0))
    for length, offset in koffsets + voffsets:
        out.extend(struct.pack('<2I', length, offset))
    out.extend(ids)
    out.extend(strs)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(out)


class TranslatableLanguageRulesTest(PicardTestCase):
    def tearDown(self):
        setup_i18n(None, 'C')
        super().tearDown()

    def test_fallback_to_builtin_defaults_without_catalogs(self):
        empty_localedir = self.mktmpdir()
        setup_i18n(empty_localedir, 'en')
        self.assertEqual(LANGUAGE_PREFIXES['fra'], get_language_prefixes('fra'))
        self.assertEqual(LANGUAGE_PREFIXES['afr'], get_language_prefixes('afr'))
        self.assertEqual(TITLECASE_LOWERCASE_WORDS['eng'], get_titlecase_lowercase_words('eng'))
        self.assertEqual(TITLECASE_LOWERCASE_WORDS['ita'], get_titlecase_lowercase_words('ita'))
        self.assertIn('afr', get_supported_prefix_languages())
        self.assertNotIn('pol', get_supported_prefix_languages())

    def test_catalog_overrides_rules_while_ui_stays_english(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'fr', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: 'Du, Des',
                SCRIPT_TITLECASE_LOWERCASE_KEY: 'sur',
            },
        )
        setup_i18n(tmpdir, 'en')
        self.assertEqual(('Du', 'Des'), get_language_prefixes('fra'))
        self.assertEqual(frozenset({'sur'}), get_titlecase_lowercase_words('fra'))

        parser = ScriptParser()
        # Overridden French catalog rules apply while English UI/defaults stay intact
        self.assertEqual('Monde, Du', parser.eval('$swapprefix_lang(Du Monde,fra)', Metadata()))
        self.assertEqual('Le Monde', parser.eval('$swapprefix_lang(Le Monde,fra)', Metadata()))
        self.assertEqual('Voyage sur Mer', parser.eval('$title_lang(voyage sur mer,fra)', Metadata()))
        self.assertEqual('Le Seigneur Des Anneaux', parser.eval('$title_lang(le seigneur des anneaux,fra)', Metadata()))
        self.assertEqual(
            'Lord of the Rings, The', parser.eval('$swapprefix_lang(The Lord of the Rings,eng)', Metadata())
        )

    def test_new_catalog_language_works_without_code_changes(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'pl', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: 'Ten, Ta',
                SCRIPT_TITLECASE_LOWERCASE_KEY: 'i, w, z',
            },
        )
        setup_i18n(tmpdir, 'en')
        self.assertIn('pol', get_supported_prefix_languages())
        self.assertIn('pol', get_supported_titlecase_languages())
        parser = ScriptParser()
        self.assertEqual('Dom, Ten', parser.eval('$swapprefix_lang(Ten Dom,pol)', Metadata()))
        self.assertEqual('Dom', parser.eval('$delprefix_lang(Ten Dom)', Metadata({'language': 'pol'})))
        self.assertEqual('Księga z Lasu', parser.eval('$title_lang(księga z lasu,pl)', Metadata()))
        self.assertEqual('Droga i Las', parser.eval('$title_lang(droga i las,_all)', Metadata()))

    def test_locale_fallback_chain_for_norwegian(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'nb_NO', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: 'Den, Det',
                SCRIPT_TITLECASE_LOWERCASE_KEY: 'av, på',
            },
        )
        setup_i18n(tmpdir, 'en')
        self.assertEqual(('Den', 'Det'), get_language_prefixes('nob'))
        self.assertEqual(('Den', 'Det'), get_language_prefixes('nor'))
        self.assertEqual(frozenset({'av', 'på'}), get_titlecase_lowercase_words('nob'))
        self.assertEqual(frozenset({'av', 'på'}), get_titlecase_lowercase_words('nor'))

    def test_locale_fallback_chain_for_chinese(self):
        self.assertEqual(('zh_Hans', 'zh_CN', 'zh_Hant', 'zh_TW', 'zh'), ISO_639_3_TO_LOCALES['zho'])
        for locale_name in ('zh_Hans', 'zh_CN', 'zh_Hant', 'zh_TW'):
            tmpdir = self.mktmpdir()
            _write_mo(
                os.path.join(tmpdir, locale_name, 'LC_MESSAGES', 'picard-constants.mo'),
                {
                    SCRIPT_PREFIXES_KEY: '第',
                },
            )
            setup_i18n(tmpdir, 'en')
            self.assertEqual(('第',), get_language_prefixes('zho'))

    def test_non_ascii_commas_are_split(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'ar', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: 'A، B, ,C',
                SCRIPT_TITLECASE_LOWERCASE_KEY: 'a、b，c',
            },
        )
        setup_i18n(tmpdir, 'en')
        self.assertEqual(('A', 'B', 'C'), get_language_prefixes('ara'))
        self.assertEqual(frozenset({'a', 'b', 'c'}), get_titlecase_lowercase_words('ara'))

    def test_empty_or_all_comma_translation_logs_debug_and_falls_back(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'fr', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: ' , ، , ',
                SCRIPT_TITLECASE_LOWERCASE_KEY: '   ',
            },
        )
        setup_i18n(tmpdir, 'en')
        with (
            patch('picard.const.language_rules._logged_invalid_translations', set()),
            patch('picard.log.debug') as mock_debug,
        ):
            self.assertEqual(LANGUAGE_PREFIXES['fra'], get_language_prefixes('fra'))
            self.assertEqual(LANGUAGE_PREFIXES['fra'], get_language_prefixes('fra'))
            self.assertEqual(TITLECASE_LOWERCASE_WORDS['fra'], get_titlecase_lowercase_words('fra'))
            self.assertEqual(TITLECASE_LOWERCASE_WORDS['fra'], get_titlecase_lowercase_words('fra'))
        self.assertEqual(2, mock_debug.call_count)

    def test_longest_prefix_matches_first(self):
        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'fr', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: "L', L'e",
            },
        )
        setup_i18n(tmpdir, 'en')
        parser = ScriptParser()
        self.assertEqual("Monde, L'e", parser.eval("$swapprefix_lang(L'e Monde,fra)", Metadata()))
        self.assertEqual('Monde', parser.eval("$delprefix_lang(L'e Monde,fra)", Metadata()))

    def test_supported_languages_memoized_and_cleared_on_setup(self):
        empty_localedir = self.mktmpdir()
        setup_i18n(empty_localedir, 'en')
        expected_calls = len(dict.fromkeys((*LANGUAGE_PREFIXES, *ISO_639_3_TO_LOCALES))) + len(
            dict.fromkeys((*TITLECASE_LOWERCASE_WORDS, *ISO_639_3_TO_LOCALES))
        )
        with patch('picard.const.language_rules._translated_items', return_value=None) as mock_translated:
            first_prefixes = get_supported_prefix_languages()
            first_titlecase = get_supported_titlecase_languages()
            call_count_after_first = mock_translated.call_count
            second_prefixes = get_supported_prefix_languages()
            second_titlecase = get_supported_titlecase_languages()
        self.assertIs(first_prefixes, second_prefixes)
        self.assertIs(first_titlecase, second_titlecase)
        self.assertEqual(call_count_after_first, expected_calls)
        self.assertEqual(mock_translated.call_count, expected_calls)

        tmpdir = self.mktmpdir()
        _write_mo(
            os.path.join(tmpdir, 'pl', 'LC_MESSAGES', 'picard-constants.mo'),
            {
                SCRIPT_PREFIXES_KEY: 'Ten',
                SCRIPT_TITLECASE_LOWERCASE_KEY: 'i',
            },
        )
        setup_i18n(tmpdir, 'en')
        self.assertIn('pol', get_supported_prefix_languages())
        self.assertIn('pol', get_supported_titlecase_languages())

    @unittest.skipUnless(
        os.path.exists(os.path.join(localedir, 'fr', 'LC_MESSAGES', 'picard-constants.mo')),
        'Test requires locales to be built with "python setup.py build_locales"',
    )
    def test_seeded_compiled_catalogs_match_builtin_rules(self):
        setup_i18n(localedir, 'en')
        for code in LANGUAGE_PREFIXES:
            locales = ISO_639_3_TO_LOCALES.get(code, ())
            has_catalog = any(
                os.path.exists(os.path.join(localedir, loc, 'LC_MESSAGES', 'picard-constants.mo')) for loc in locales
            )
            if has_catalog:
                self.assertEqual(LANGUAGE_PREFIXES[code], get_language_prefixes(code))
        for code in TITLECASE_LOWERCASE_WORDS:
            locales = ISO_639_3_TO_LOCALES.get(code, ())
            has_catalog = any(
                os.path.exists(os.path.join(localedir, loc, 'LC_MESSAGES', 'picard-constants.mo')) for loc in locales
            )
            if has_catalog:
                self.assertEqual(TITLECASE_LOWERCASE_WORDS[code], get_titlecase_lowercase_words(code))
