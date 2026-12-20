# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019, 2023-2026 Philipp Wolfer
# Copyright (C) 2023-2026 Laurent Monin
# Copyright (C) 2025 Bob Swift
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


import importlib
import os
import shutil
import struct
import tempfile
import unittest
from unittest.mock import (
    call,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.i18n import (
    N_,
    get_default_localedir,
    get_locale_bcp47,
    get_translations_generation,
    gettext as _,
    gettext_constants,
    gettext_constants_for_languages,
    gettext_countries,
    gettext_languages,
    has_translation,
    ngettext,
    pgettext_attributes,
    setup_i18n,
    sort_key,
)
from picard.i18n.gettext import (
    _bcp47_to_locale,
    _locale_to_bcp47,
    _try_encodings,
    _try_locales,
)


# setup.py build_locales writes catalogs to picard/locale/<lang>/LC_MESSAGES/.
localedir = os.path.join(os.path.dirname(__file__), '..', 'picard', 'locale')


class TestI18n(PicardTestCase):
    def tearDown(self):
        setup_i18n(None, 'C')

    def test_missing_locales(self):
        tmplocaledir = tempfile.mkdtemp()

        def cleanup_tmplocale():
            shutil.rmtree(tmplocaledir)

        self.addCleanup(cleanup_tmplocale)
        locale_de = os.path.join(tmplocaledir, 'de', 'LC_MESSAGES', 'picard.mo')
        self.assertFalse(os.path.exists(locale_de), 'unexpected file %s' % locale_de)
        setup_i18n(tmplocaledir, 'de')
        self.assertEqual('foo', _('foo'))
        self.assertEqual('Country', _('Country'))
        self.assertEqual('Country', N_('Country'))
        self.assertEqual('%i image', ngettext('%i image', '%i images', 1))
        self.assertEqual('%i images', ngettext('%i image', '%i images', 2))
        self.assertEqual('Cassette', pgettext_attributes('medium_format', 'Cassette'))
        self.assertEqual('French', gettext_constants('French'))
        self.assertEqual(
            'script_language_rules.prefixes',
            gettext_constants_for_languages('script_language_rules.prefixes', ('fr',)),
        )
        self.assertEqual('France', gettext_countries('France'))
        self.assertEqual('English', gettext_languages('English'))

    @unittest.skipUnless(
        os.path.exists(os.path.join(localedir, 'de')),
        'Test requires locales to be built with "python setup.py build_locales"',
    )
    def test_existing_locales(self):
        mo_files = (
            'picard.mo',
            'picard-attributes.mo',
            'picard-constants.mo',
            'picard-countries.mo',
            'picard-languages.mo',
        )
        missing = [f for f in mo_files if not os.path.exists(os.path.join(localedir, 'de', 'LC_MESSAGES', f))]
        self.assertFalse(
            missing,
            'Locales are outdated, missing %s. Run "python setup.py build_locales".' % ', '.join(missing),
        )

        setup_i18n(localedir, 'de')

        self.assertEqual('foo', _('foo'))
        self.assertEqual('Land', _('Country'))
        self.assertEqual('Country', N_('Country'))
        self.assertEqual('%i Bild', ngettext('%i image', '%i images', 1))
        self.assertEqual('%i Bilder', ngettext('%i image', '%i images', 2))
        self.assertEqual('Kassette', pgettext_attributes('medium_format', 'Cassette'))
        # self.assertEqual('Französisch', gettext_constants('French'))
        self.assertIn("L'", gettext_constants_for_languages('script_language_rules.prefixes', ('fr',)))
        self.assertEqual('Frankreich', gettext_countries('France'))
        self.assertEqual('Englisch', gettext_languages('English'))

    def test_gettext_handles_empty_string(self):
        setup_i18n(localedir, 'fr')
        self.assertEqual('', _(''))

    def test_sort_key(self):
        setup_i18n(localedir, 'de')
        self.assertLess(sort_key('äb'), sort_key('ac'))
        self.assertLess(sort_key('foo002'), sort_key('foo1'))
        self.assertLess(sort_key('002 foo'), sort_key('1 foo'))
        self.assertLess(sort_key('1'), sort_key('C'))
        self.assertLess(sort_key(''), sort_key('0'))
        self.assertLess(sort_key('\0'), sort_key('0'))
        self.assertLess(sort_key('0'), sort_key('00'))
        self.assertLess(sort_key('foo1', numeric=True), sort_key('foo002', numeric=True))
        self.assertLess(sort_key('004', numeric=True), sort_key('5', numeric=True))
        self.assertLess(sort_key('0042', numeric=True), sort_key('50', numeric=True))
        self.assertLess(sort_key('5', numeric=True), sort_key('0042', numeric=True))
        self.assertLess(sort_key('99', numeric=True), sort_key('100', numeric=True))

    def test_sort_key_numbers_different_scripts(self):
        setup_i18n(localedir, 'en')
        for four in ('4', '𝟜', '٤', '๔'):
            self.assertLess(
                sort_key('3', numeric=True),
                sort_key(four, numeric=True),
                msg=f'3 < {four}',
            )
            self.assertLess(
                sort_key(four, numeric=True),
                sort_key('5', numeric=True),
                msg=f'{four} < 5',
            )


@patch('locale.getpreferredencoding', autospec=True)
class TestTryEncodingsLocales(PicardTestCase):
    def test_try_encodings_iso(self, locale_getpreferredencoding_mock):
        locale_getpreferredencoding_mock.return_value = 'ISO-8859-1'
        result = tuple(_try_encodings())
        expected = ('UTF-8', 'ISO-8859-1', None)
        self.assertEqual(expected, result)
        locale_getpreferredencoding_mock.assert_called_once()

    def test_try_encodings_utf8(self, locale_getpreferredencoding_mock):
        locale_getpreferredencoding_mock.return_value = 'UTF-8'
        result = tuple(_try_encodings())
        expected = ('UTF-8', None)
        self.assertEqual(expected, result)
        locale_getpreferredencoding_mock.assert_called_once()

    @patch('locale.normalize', autospec=True)
    def test_try_locales_utf8_en(self, locale_nomalize_mock, locale_getpreferredencoding_mock):
        locale_getpreferredencoding_mock.return_value = 'UTF-8'
        locale_nomalize_mock.return_value = 'en_US.UTF-8'
        result = tuple(_try_locales('en'))
        expected = ('en_US.UTF-8', 'en')
        self.assertEqual(expected, result)
        locale_getpreferredencoding_mock.assert_called_once()
        calls = [call('en.UTF-8')]
        locale_nomalize_mock.assert_has_calls(calls)

    @patch('locale.normalize', autospec=True)
    def test_try_locales_with_existing_encoding(self, locale_nomalize_mock, locale_getpreferredencoding_mock):
        locale_getpreferredencoding_mock.return_value = 'ISO-8859-1'
        locale_nomalize_mock.return_value = 'en_US.ISO-8859-1'
        result = tuple(_try_locales('en_US.UTF-8'))
        expected = ('en_US.UTF-8', 'en_US.ISO-8859-1', 'en_US')
        self.assertEqual(expected, result)

    @patch('locale.normalize', autospec=True)
    def test_try_locales_iso_en(self, locale_nomalize_mock, locale_getpreferredencoding_mock):
        locale_getpreferredencoding_mock.return_value = 'ISO-8859-1'
        locale_nomalize_mock.side_effect = lambda x: x.lower()
        result = tuple(_try_locales('EN'))
        expected = ('en.utf-8', 'en.iso-8859-1', 'EN')
        self.assertEqual(expected, result)
        locale_getpreferredencoding_mock.assert_called_once()
        calls = [call('EN.UTF-8'), call('EN.ISO-8859-1')]
        locale_nomalize_mock.assert_has_calls(calls)


class TestBcp47ToLocale(PicardTestCase):
    def test_language_with_region(self):
        self.assertEqual('en_US', _bcp47_to_locale('en-US'))
        self.assertEqual('en_GB', _bcp47_to_locale('en-GB'))
        self.assertEqual('pt_BR', _bcp47_to_locale('pt-BR'))

    def test_language_with_script_and_region(self):
        self.assertEqual('zh_CN', _bcp47_to_locale('zh-Hans-CN'))
        self.assertEqual('zh_TW', _bcp47_to_locale('zh-Hant-TW'))

    @patch('locale.normalize', autospec=True)
    def test_bare_language_normalizes(self, locale_normalize_mock):
        locale_normalize_mock.return_value = 'en_US.ISO8859-1'
        self.assertEqual('en_US', _bcp47_to_locale('en'))
        locale_normalize_mock.assert_called_once_with('en')

    @patch('locale.normalize', autospec=True)
    def test_bare_language_no_mapping(self, locale_normalize_mock):
        # locale.normalize returns input unchanged if no mapping exists
        locale_normalize_mock.return_value = 'xx'
        self.assertEqual('xx', _bcp47_to_locale('xx'))
        locale_normalize_mock.assert_called_once_with('xx')

    def test_numeric_region(self):
        # UN M.49 numeric region codes (3 digits)
        self.assertEqual('es_419', _bcp47_to_locale('es-419'))


class GetLocaleBcp47Test(PicardTestCase):
    def test_language_and_region(self):
        self.assertEqual('fr-FR', _locale_to_bcp47('fr_FR'))
        self.assertEqual('pt-BR', _locale_to_bcp47('pt_BR'))

    def test_language_only(self):
        self.assertEqual('de', _locale_to_bcp47('de'))

    def test_c_locale_is_empty(self):
        self.assertEqual('', _locale_to_bcp47('C'))

    def test_posix_locale_is_empty(self):
        self.assertEqual('', _locale_to_bcp47('POSIX'))

    def test_none_or_empty_is_empty(self):
        self.assertEqual('', _locale_to_bcp47(None))
        self.assertEqual('', _locale_to_bcp47(''))

    @patch('locale.getlocale', autospec=True)
    def test_reads_current_locale(self, getlocale_mock):
        getlocale_mock.return_value = ('fr_FR', 'UTF-8')
        self.assertEqual('fr-FR', get_locale_bcp47())


class TranslationFilesTest(PicardTestCase):
    def test_default_localedir(self):
        self.assertEqual(os.path.realpath(localedir), os.path.realpath(get_default_localedir()))

    def test_default_localedir_when_frozen(self):
        # picard.i18n.gettext is the function in the namespace of picard.i18n, get the module
        gettext_module = importlib.import_module('picard.i18n.gettext')
        with (
            patch.object(gettext_module, 'IS_FROZEN', True),
            patch.object(gettext_module, 'FROZEN_TEMP_PATH', os.path.join('some', 'bundle')),
        ):
            self.assertEqual(os.path.join('some', 'bundle', 'locale'), get_default_localedir())

    def test_has_translation(self):
        tmpdir = self.mktmpdir()
        catalog_dir = os.path.join(tmpdir, 'fr', 'LC_MESSAGES')
        os.makedirs(catalog_dir)
        open(os.path.join(catalog_dir, 'picard.mo'), 'wb').close()
        self.assertTrue(has_translation(tmpdir, 'fr'))
        # a regional variant falls back to the language
        self.assertTrue(has_translation(tmpdir, 'fr_CA'))
        self.assertFalse(has_translation(tmpdir, 'de'))
        self.assertFalse(has_translation(tmpdir, 'xx'))

    def test_gettext_constants_for_languages_independent_of_ui_and_cached(self):
        def write_mo(path, messages):
            entries = {'': 'Content-Type: text/plain; charset=UTF-8\nContent-Transfer-Encoding: 8bit\n'}
            entries.update(messages)
            keys = sorted(entries)
            ids = b''.join(k.encode('utf-8') + b'\x00' for k in keys)
            strs = b''.join(entries[k].encode('utf-8') + b'\x00' for k in keys)
            n = len(keys)
            keystart = 28 + 16 * n
            valstart = keystart + len(ids)
            offsets = []
            koff, voff = keystart, valstart
            for k in keys:
                kb = k.encode('utf-8')
                vb = entries[k].encode('utf-8')
                offsets.append((len(kb), koff))
                koff += len(kb) + 1
                voffsets_item = (len(vb), voff)
                voff += len(vb) + 1
                offsets.append(voffsets_item)
            koffsets = offsets[0::2]
            voffsets = offsets[1::2]
            out = bytearray(struct.pack('<7I', 0x950412DE, 0, n, 28, 28 + 8 * n, 0, 0))
            for length, offset in koffsets + voffsets:
                out.extend(struct.pack('<2I', length, offset))
            out.extend(ids)
            out.extend(strs)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(out)

        tmpdir = self.mktmpdir()
        write_mo(
            os.path.join(tmpdir, 'fr', 'LC_MESSAGES', 'picard-constants.mo'),
            {'script_language_rules.prefixes': 'L’, La, Le'},
        )
        write_mo(
            os.path.join(tmpdir, 'pt', 'LC_MESSAGES', 'picard-constants.mo'),
            {'script_language_rules.prefixes': 'A, O'},
        )
        gen_before = get_translations_generation()
        setup_i18n(tmpdir, 'en')
        self.assertGreater(get_translations_generation(), gen_before)
        self.assertEqual('L’, La, Le', gettext_constants_for_languages('script_language_rules.prefixes', ('fr',)))
        self.assertEqual('A, O', gettext_constants_for_languages('script_language_rules.prefixes', ('pt_BR', 'pt')))
        setup_i18n(self.mktmpdir(), 'en')
        self.assertEqual(
            'script_language_rules.prefixes',
            gettext_constants_for_languages('script_language_rules.prefixes', ('fr',)),
        )

    def test_gettext_constants_for_languages_skips_missing_catalog_without_logging(self):
        gettext_module = importlib.import_module('picard.i18n.gettext')
        logged = []
        gettext_module.setup_gettext(self.mktmpdir(), 'en', logger=lambda *args: logged.append(args))
        logged.clear()
        with patch.object(gettext_module.module_gettext, 'translation') as mock_translation:
            self.assertEqual(
                'script_language_rules.prefixes',
                gettext_constants_for_languages('script_language_rules.prefixes', ('zz_ZZ', 'zz')),
            )
            self.assertEqual(
                'script_language_rules.prefixes',
                gettext_constants_for_languages('script_language_rules.prefixes', ('zz_ZZ', 'zz')),
            )
            mock_translation.assert_not_called()
        self.assertEqual([], logged)
