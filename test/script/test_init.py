# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2007 Lukáš Lalinský
# Copyright (C) 2010, 2014, 2018-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2013 Michael Wiencek
# Copyright (C) 2013, 2017-2022, 2024-2026 Laurent Monin
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Antonio Larrosa
# Copyright (C) 2017-2018, 2021 Wieland Hoffmann
# Copyright (C) 2018 virusMac
# Copyright (C) 2020-2022, 2025 Bob Swift
# Copyright (C) 2021 Adam James
# Copyright (C) 2025 Thuna-Cing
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


import unittest
from unittest.mock import patch

from test.picardtestcase import PicardTestCase
from test.script.helpers import OTHER_CATEGORY

from picard.const.defaults import (
    DEFAULT_FILE_NAMING_FORMAT,
    DEFAULT_NAMING_PRESET_ID,
)
from picard.extension_points import script_functions
from picard.extension_points.script_functions import (
    DEFAULT_CATEGORY,
    FunctionRegistryItem,
    script_function,
)
from picard.plugin import ExtensionPoint
from picard.script import (
    ScriptFunctionDocError,
    get_file_naming_script,
    get_file_naming_script_presets,
    iter_unknown_script_functions,
    script_function_documentation,
    script_function_documentation_all,
    script_function_names,
)


try:
    from markdown import markdown  # type: ignore[unresolved-import]
except ImportError:
    markdown = None


# The category shown for the functions which don't have one
CATEGORY_MD = f'_Category: {DEFAULT_CATEGORY.title}_'
CATEGORY_HTML = f'<div class="category">\n<p><em>Category: {DEFAULT_CATEGORY.title}</em></p>\n</div>'


class ScriptFunctionDocumentationTest(PicardTestCase):
    @staticmethod
    def assertStartswith(text, expect):
        if not text.startswith(expect):
            raise AssertionError("do not start with %r but with %r" % (expect, text[: len(expect)]))

    @staticmethod
    def assertEndswith(text, expect):
        if not text.endswith(expect):
            raise AssertionError("do not end with %r but with %r" % (expect, text[-len(expect) :]))

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_nodoc(self):
        """test script_function_documentation() with a function without documentation"""

        @script_function()
        def func_nodocfunc(parser):
            return ""

        doc = script_function_documentation('nodocfunc', 'markdown')
        self.assertEqual(doc, f'`$nodocfunc()`\n\n{CATEGORY_MD}')

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_title_and_body(self):
        """the Markdown title and body are the two parts of the Markdown documentation"""

        @script_function(documentation='some doc')
        def func_somefunc(parser):
            return "x"

        @script_function()
        def func_nodocfunc(parser):
            return ""

        functions = dict(script_functions.ext_point_script_functions)
        somefunc = functions['somefunc']
        self.assertEqual(somefunc.markdown_title(), '`$somefunc()`')
        self.assertEqual(somefunc.markdown_body(), f'{CATEGORY_MD}\n\nsome doc')
        self.assertEqual(somefunc.markdowndoc(), f'{somefunc.markdown_title()}\n\n{somefunc.markdown_body()}')
        nodoc = functions['nodocfunc']
        self.assertEqual(nodoc.markdown_title(), '`$nodocfunc()`')
        self.assertEqual(nodoc.markdown_body(), CATEGORY_MD)
        nosignature = FunctionRegistryItem(lambda parser: '', True, None, documentation='only doc')
        self.assertEqual(nosignature.markdown_title(), '')
        self.assertEqual(nosignature.markdowndoc(), f'{CATEGORY_MD}\n\nonly doc')

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_examples(self):
        """examples follow the documentation, the "Since" line is last"""

        @script_function(
            documentation='some doc',
            examples=(script_functions.ScriptExample('$somefunc()', result='x'),),
            since='3.1',
        )
        def func_somefunc(parser):
            return "x"

        @script_function(
            documentation='other doc',
            examples=(
                script_functions.ScriptExample('$otherfunc(1)', result='x', description='first'),
                script_functions.ScriptExample('$otherfunc(2)'),
            ),
        )
        def func_otherfunc(parser):
            return "x"

        functions = dict(script_functions.ext_point_script_functions)
        self.assertEqual(
            f'{CATEGORY_MD}\n\nsome doc\n\nExample:\n\n    $somefunc()\n    => "x"\n\n_Since Picard 3.1_',
            functions['somefunc'].markdown_body(),
        )
        self.assertEqual(
            f'{CATEGORY_MD}\n\nother doc\n\nExamples:\n\nfirst\n\n    $otherfunc(1)\n    => "x"\n\n    $otherfunc(2)',
            functions['otherfunc'].markdown_body(),
        )

    @unittest.skipUnless(script_functions.markdown, "markdown module missing")
    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_htmldoc_examples(self):
        """in HTML, the examples are not rendered from Markdown: the result has its own class"""

        @script_function(
            documentation='some doc',
            examples=(
                script_functions.ScriptExample('$somefunc(<a>)', result='x & y', description='described'),
                script_functions.ScriptExample('$somefunc(b)'),
            ),
            since='3.1',
        )
        def func_somefunc(parser, a):
            return "x"

        html = dict(script_functions.ext_point_script_functions)['somefunc'].htmldoc()
        self.assertEqual(
            f'<p><code>$somefunc(a)</code></p>\n{CATEGORY_HTML}\n'
            '<p>some doc</p>\n'
            '<div class="examples">\n<p>Examples:</p>\n'
            '<div class="example">\n<div class="description"><p>described</p></div>\n'
            '<pre><code class="script">$somefunc(&lt;a&gt;)</code>\n<code class="result">⇒ "x &amp; y"</code></pre>\n</div>\n'
            '<div class="example">\n<pre><code class="script">$somefunc(b)</code></pre>\n</div>\n'
            '</div>\n'
            '<div class="since">\n<p><em>Since Picard 3.1</em></p>\n</div>',
            html,
        )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_examples_title_is_plural_aware(self):
        """the title of the examples is translated with the number of examples, as translations may have several plural forms"""

        @script_function(
            documentation='some doc',
            examples=(script_functions.ScriptExample('$somefunc()'), script_functions.ScriptExample('$somefunc(1)')),
        )
        def func_somefunc(parser, a=''):
            return "x"

        item = dict(script_functions.ext_point_script_functions)['somefunc']
        with patch(
            'picard.extension_points.script_functions.ngettext',
            side_effect=lambda singular, plural, n: f'{singular}|{plural}|{n}',
        ):
            self.assertIn('\n\nExample:|Examples:|2\n\n', item.markdown_body())

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_parts(self):
        """the documentation is available as separate parts"""

        @script_function(
            documentation='first\n\nsecond',
            notes=('some note',),
            warnings=('some warning',),
            since=script_functions.Since('3.1', 'some comment'),
            examples=(script_functions.ScriptExample('$somefunc()', result='x', description='described'),),
        )
        def func_somefunc(parser):
            return "x"

        parts = dict(script_functions.ext_point_script_functions)['somefunc'].documentation_parts()
        self.assertEqual('first\n\nsecond', parts.description)
        self.assertEqual(('some note',), parts.notes)
        self.assertEqual(('some warning',), parts.warnings)
        self.assertIn('first\n\nsecond\n\nWarning: some warning', parts.text.replace('some note\n\n', ''))
        self.assertEqual('_Since Picard 3.1, some comment_', parts.since.markdown())
        self.assertEqual('_only a comment_', script_functions.Since(comment='only a comment').markdown())
        self.assertEqual(
            (script_functions.ScriptExample('$somefunc()', result='x', description='described'),), parts.examples
        )
        fields = parts.fields()
        self.assertEqual({'version': '3.1', 'comment': 'some comment'}, fields['since'])
        self.assertEqual(['some warning'], fields['warnings'])
        self.assertEqual(
            [{'script': '$somefunc()', 'result': 'x', 'description': 'described', 'no_test': False}], fields['examples']
        )
        self.assertEqual({'id': parts.category.id, 'title': parts.category.title}, fields['category'])
        self.assertEqual(
            {'category': 'Category: {category}', 'examples': 'Example:', 'since': 'Since Picard {version}'},
            fields['labels'],
        )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_notes(self):
        """notes are paragraphs following the first paragraph of the documentation"""

        @script_function(documentation='first\nparagraph\n\nsecond paragraph', notes=('note 1', 'note 2'))
        def func_somefunc(parser):
            return "x"

        @script_function(documentation='only one paragraph', notes=('note',))
        def func_onepara(parser):
            return "x"

        @script_function(notes=('note',))
        def func_nodoc(parser):
            return "x"

        self.assertEqual(
            script_function_documentation('somefunc', 'markdown'),
            f'`$somefunc()`\n\n{CATEGORY_MD}\n\nfirst\nparagraph\n\nnote 1\n\nnote 2\n\nsecond paragraph',
        )
        self.assertEqual(
            script_function_documentation('onepara', 'markdown'),
            f'`$onepara()`\n\n{CATEGORY_MD}\n\nonly one paragraph\n\nnote',
        )
        self.assertEqual(script_function_documentation('nodoc', 'markdown'), f'`$nodoc()`\n\n{CATEGORY_MD}\n\nnote')

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_sequence(self):
        """a sequence of strings is documented as paragraphs, notes follow the first one"""

        @script_function(documentation=('first', 'second\nline', '', 'third'), notes=('note',))
        def func_somefunc(parser):
            return "x"

        @script_function(documentation=['only one'])
        def func_onepara(parser):
            return "x"

        @script_function(documentation=())
        def func_empty(parser):
            """from the docstring"""
            return "x"

        self.assertEqual(
            script_function_documentation('somefunc', 'markdown'),
            f'`$somefunc()`\n\n{CATEGORY_MD}\n\nfirst\n\nnote\n\nsecond\nline\n\nthird',
        )
        self.assertEqual(
            script_function_documentation('onepara', 'markdown'), f'`$onepara()`\n\n{CATEGORY_MD}\n\nonly one'
        )
        self.assertEqual(
            script_function_documentation('empty', 'markdown'), f'`$empty()`\n\n{CATEGORY_MD}\n\nfrom the docstring'
        )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_sequence_translated_separately(self):
        """each string of a sequence is translated on its own"""
        translations = {'first': 'premier', 'second': 'deuxième'}

        @script_function(documentation=('first', 'second'))
        def func_somefunc(parser):
            return "x"

        with patch.object(script_functions, '_', side_effect=lambda text: translations.get(text, text)):
            self.assertEqual(
                script_function_documentation('somefunc', 'markdown'),
                f'`$somefunc()`\n\n{CATEGORY_MD}\n\npremier\n\ndeuxième',
            )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_invalid_sequence(self):
        def func_somefunc(parser):
            return "x"

        with self.assertRaisesRegex(TypeError, 'documentation'):
            script_functions.register_script_function(func_somefunc, documentation=('text', 1))

    @unittest.skipUnless(markdown, "markdown module missing")
    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_nodoc_html(self):
        """test script_function_documentation() with a function without documentation"""

        @script_function()
        def func_nodocfunc(parser):
            return ""

        doc = script_function_documentation('nodocfunc', 'html')
        self.assertEqual(doc, f'<p><code>$nodocfunc()</code></p>\n{CATEGORY_HTML}')

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation(self):
        """test script_function_documentation() with a function with documentation"""
        # the documentation used to test includes backquotes
        expected_doc = f'`$somefunc()`\n\n{CATEGORY_MD}\n\nsome doc'

        @script_function(documentation='some doc')
        def func_somefunc(parser):
            return "x"

        doc = script_function_documentation('somefunc', 'markdown')
        self.assertEqual(doc, expected_doc)
        areg = r"^no such documentation format: unknownformat"
        with self.assertRaisesRegex(ScriptFunctionDocError, areg):
            script_function_documentation('somefunc', 'unknownformat')

    @unittest.skipUnless(markdown, "markdown module missing")
    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_html(self):
        """test script_function_documentation() with a function with documentation"""
        # get html code as generated by markdown
        pre, post = markdown('`XXX`').split('XXX')

        # the documentation used to test includes backquotes
        expected_doc = f'<p><code>$somefunc()</code></p>\n{CATEGORY_HTML}\n<p>some doc</p>'

        @script_function(documentation='some doc')
        def func_somefunc(parser):
            return "x"

        doc = script_function_documentation('somefunc', 'html')
        self.assertEqual(doc, expected_doc)

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_unknown_function(self):
        """test script_function_documentation() with an unknown function"""
        areg = r"^no such function: unknownfunc"
        with self.assertRaisesRegex(ScriptFunctionDocError, areg):
            script_function_documentation('unknownfunc', 'html')

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_all(self):
        """test script_function_documentation_all() with markdown format"""

        @script_function(documentation='somedoc2')
        def func_somefunc2(parser):
            return "x"

        @script_function(documentation='somedoc1')
        def func_somefunc1(parser):
            return "x"

        docall = script_function_documentation_all()
        self.assertEqual(
            docall,
            f'`$somefunc1()`\n\n{CATEGORY_MD}\n\nsomedoc1\n`$somefunc2()`\n\n{CATEGORY_MD}\n\nsomedoc2',
        )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_category(self):
        """the category is shown first, functions without one are in the "Miscellaneous" category"""

        text = OTHER_CATEGORY

        @script_function(documentation='doc a', category=text)
        def func_a(parser):
            return ""

        @script_function(documentation='doc b', category=text)
        def func_b(parser):
            return ""

        @script_function(documentation='doc c')
        def func_c(parser):
            return ""

        self.assertEqual(
            f'_Category: {text.title}_\n\ndoc a', dict(script_functions.ext_point_script_functions)['a'].markdown_body()
        )
        self.assertEqual(
            f'{CATEGORY_MD}\n\ndoc c', dict(script_functions.ext_point_script_functions)['c'].markdown_body()
        )
        self.assertEqual(['a', 'b', 'c'], list(script_function_names()))
        self.assertEqual(['a', 'b'], list(script_function_names(category=text)))
        self.assertEqual(['c'], list(script_function_names(category=DEFAULT_CATEGORY)))
        self.assertEqual(
            f'`$a()`\n\n_Category: {text.title}_\n\ndoc a\n`$b()`\n\n_Category: {text.title}_\n\ndoc b',
            script_function_documentation_all(category=text),
        )

    @unittest.skipUnless(markdown, "markdown module missing")
    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_documentation_all_html(self):
        """test script_function_documentation_all() with html format"""
        # get html code as generated by markdown
        pre, post = markdown('XXX').split('XXX')

        @script_function(documentation='somedoc')
        def func_somefunc(parser):
            return "x"

        def postprocessor(data, function):
            return 'w' + data + function.name + 'y'

        docall = script_function_documentation_all(
            fmt='html',
            pre='<div id="test">',
            post="</div>\n",
            postprocessor=postprocessor,
        )

        self.assertStartswith(docall, '<div id="test">w' + pre)
        self.assertEndswith(docall, post + 'somefuncy</div>\n')


class GetFileNamingScriptTest(PicardTestCase):
    """Which file naming script is used, including when none is configured."""

    @staticmethod
    def _settings(scripts=None, selected=''):
        return {
            'file_renaming_scripts': scripts or {},
            'active_file_naming_script_id': selected,
        }

    def test_selected_script_of_the_user(self):
        settings = self._settings({'a': {'script': 'first'}, 'b': {'script': 'second'}}, selected='b')
        self.assertEqual('second', get_file_naming_script(settings))

    def test_selected_preset(self):
        preset = next(p for p in get_file_naming_script_presets() if p['id'] != DEFAULT_NAMING_PRESET_ID)
        settings = self._settings(selected=preset['id'])
        self.assertEqual(str(preset['script']), get_file_naming_script(settings))

    def test_nothing_configured_uses_the_default_script(self):
        # A configuration the GUI never saw (e.g. a new one used from the
        # command line) has no scripts and no active one.
        with patch('picard.script.log') as mock_log:
            self.assertEqual(DEFAULT_FILE_NAMING_FORMAT, get_file_naming_script(self._settings()))
        mock_log.error.assert_not_called()
        mock_log.warning.assert_not_called()

    def test_no_selection_uses_the_first_script_of_the_user(self):
        settings = self._settings({'a': {'script': 'first'}, 'b': {'script': 'second'}})
        self.assertEqual('first', get_file_naming_script(settings))

    def test_unknown_selection_falls_back_and_says_so(self):
        with patch('picard.script.log') as mock_log:
            self.assertEqual(DEFAULT_FILE_NAMING_FORMAT, get_file_naming_script(self._settings(selected='gone')))
        mock_log.warning.assert_called_once()
        self.assertIn('gone', mock_log.warning.call_args.args[1])

    def test_unknown_selection_prefers_the_first_script_of_the_user(self):
        settings = self._settings({'a': {'script': 'first'}}, selected='gone')
        self.assertEqual('first', get_file_naming_script(settings))


class UnknownScriptFunctionsTest(PicardTestCase):
    def test_active_scripts(self):
        self.set_config_values(
            setting={
                'enable_tagger_scripts': True,
                'list_of_scripts': [
                    (0, 'Broken syntax', True, '%'),
                    (1, 'Missing plugin', True, '$missingtagger()'),
                    (2, 'Disabled', False, '$disabledfunc()'),
                    (3, 'Valid', True, '$lower(%artist%)'),
                ],
                'rename_files': True,
                'move_files': False,
                'file_renaming_scripts': {
                    'unused': {'script': '$unusedfunc()'},
                    'active': {'script': '$missingnaming()'},
                },
                'active_file_naming_script_id': 'active',
                'save_images_to_files': True,
                'cover_image_filename': '$missingcover()',
            }
        )
        self.assertEqual(
            [
                ('scripting', 'Missing plugin', '$missingtagger'),
                ('filerenaming', 'File naming script', '$missingnaming'),
                ('cover', 'Cover art naming script', '$missingcover'),
            ],
            list(iter_unknown_script_functions()),
        )

    def test_inactive_scripts(self):
        self.set_config_values(
            setting={
                'enable_tagger_scripts': False,
                'list_of_scripts': [(0, 'Disabled', True, '$missingtagger()')],
                'rename_files': False,
                'move_files': False,
                'file_renaming_scripts': {'active': {'script': '$missingnaming()'}},
                'active_file_naming_script_id': 'active',
                'save_images_to_files': False,
                'cover_image_filename': '$missingcover()',
            }
        )
        self.assertEqual([], list(iter_unknown_script_functions()))

    def test_move_only(self):
        self.set_config_values(
            setting={
                'rename_files': False,
                'move_files': True,
                'file_renaming_scripts': {'active': {'script': '$missingnaming()'}},
                'active_file_naming_script_id': 'active',
            }
        )
        self.assertEqual(
            [('filerenaming', 'File naming script', '$missingnaming')],
            list(iter_unknown_script_functions()),
        )

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_plugin_function_is_not_executed(self):
        @script_function()
        def func_testplugin(parser):
            self.fail('Script must be parsed without evaluating functions')

        self.set_config_values(
            setting={
                'enable_tagger_scripts': True,
                'list_of_scripts': [(0, 'Plugin', True, '$testplugin()')],
                'rename_files': False,
                'move_files': False,
                'save_images_to_files': False,
            }
        )
        self.assertEqual([], list(iter_unknown_script_functions()))
