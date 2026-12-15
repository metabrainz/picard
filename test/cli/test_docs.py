# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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

"""Tests for the `picard-cli docs` subcommand.

The topics, the formatters and the command handlers are tested in-process.
The end-to-end tests run the CLI as a subprocess: the command builds a
HeadlessTagger (a QCoreApplication), and only one Qt application may exist per
process, so it cannot run alongside the suite's QApplication.
"""

from io import (
    BytesIO,
    StringIO,
    TextIOWrapper,
)
import json
import os
from types import SimpleNamespace
from typing import NamedTuple
import unittest
from unittest.mock import patch

from test.cli.test_tag import _run_cli
from test.picardtestcase import PicardTestCase
from test.script.helpers import OTHER_CATEGORY

from picard.cli.base import ExitCode
from picard.cli.doc_formatters import (
    FORMATTERS,
    DocFormatError,
    markdown,
    render_console,
    render_html,
    render_json,
    render_markdown,
)
from picard.cli.doc_topics import (
    DOC_TOPICS,
    DocEntry,
    DocNotFoundError,
    DocTopic,
    ScriptFunctionsTopic,
    ScriptVariablesTopic,
    get_topic,
)
from picard.cli.docs import (
    _setup_locale,
    cmd_list,
    cmd_show,
)
from picard.cli.output import CliOutput
from picard.extension_points.script_functions import (
    DEFAULT_CATEGORY,
    FunctionRegistryItem,
    ScriptFunctionCategory,
    ext_point_script_functions,
)
from picard.tags.tagvar import TagVar


class FakeTopic(DocTopic):
    def __init__(self):
        super().__init__(name='fake', title='Fake topic', help='a fake topic')

    def entries(self):
        return [
            DocEntry(
                'alpha',
                '$alpha(x)',
                'Does **alpha** with `x`.\nSee [the docs](https://example.org/a) and \\* stars.\n\n'
                '    $alpha(one)\n\n    $alpha(two)\n\nResult: `\\$`\n\n_Since Picard 9.9_',
                code_title=True,
            ),
            DocEntry('beta', 'Beta', 'Plain text.'),
        ]


class CoreCategory(NamedTuple):
    """The category of a core function, as registered.

    The categories of the functions are read from the registry, so that the tests
    don't depend on them.
    """

    category: ScriptFunctionCategory
    names: list[str]  # the names of the functions in the category
    outsider: str  # the name of a function which is not in the category


def _core_category(name):
    """The category of the function `name`."""
    functions = dict(ext_point_script_functions)
    category = functions[name].category
    names = sorted(function for function, item in functions.items() if item.category == category)
    outsider = next(function for function, item in sorted(functions.items()) if item.category != category)
    return CoreCategory(category, names, outsider)


class CategoryTopic(FakeTopic):
    def categories(self):
        return [('first', 'First'), ('second', 'Second')]

    def entries(self):
        return [
            DocEntry('alpha', 'Alpha', 'A.', category='first'),
            DocEntry('beta', 'Beta', 'B.', category='second'),
            DocEntry('gamma', 'Gamma', 'C.', category='first'),
        ]


def _args(**kwargs):
    """The arguments of the handlers of the docs commands."""
    defaults = {'topic': 'fake', 'names': [], 'category': None, 'format': 'markdown', 'output': None, 'yes': False}
    return SimpleNamespace(**{**defaults, **kwargs})


def _make_output(color=False):
    stdout = StringIO()
    stderr = StringIO()
    return CliOutput(stdout=stdout, stderr=stderr, color=color), stdout, stderr


def _function_item(name, signature, documentation, module='picard.script.functions', category=DEFAULT_CATEGORY):
    return FunctionRegistryItem(
        lambda parser: '',
        True,
        None,
        documentation=documentation,
        name=name,
        module=module,
        signature=signature,
        category=category,
    )


class DocTopicTest(PicardTestCase):
    def test_select_all(self):
        entries = FakeTopic().select()
        self.assertEqual(['alpha', 'beta'], [entry.name for entry in entries])

    def test_select_keeps_topic_order_and_ignores_duplicates(self):
        entries = FakeTopic().select(['beta', 'alpha', 'beta'])
        self.assertEqual(['alpha', 'beta'], [entry.name for entry in entries])

    def test_select_unknown_names(self):
        with self.assertRaises(DocNotFoundError) as cm:
            FakeTopic().select(['alpha', 'zeta', 'gamma'])
        self.assertEqual(('gamma', 'zeta'), cm.exception.names)

    def test_select_by_category(self):
        topic = CategoryTopic()
        self.assertEqual(['alpha', 'gamma'], [entry.name for entry in topic.select(categories=['first'])])
        self.assertEqual(
            ['alpha', 'beta', 'gamma'], [entry.name for entry in topic.select(categories=['first', 'second'])]
        )
        self.assertEqual([], FakeTopic().categories())

    def test_select_names_in_categories(self):
        topic = CategoryTopic()
        self.assertEqual(['gamma'], [entry.name for entry in topic.select(['gamma'], ['first'])])
        with self.assertRaises(DocNotFoundError) as cm:
            topic.select(['alpha', 'beta'], ['first'])
        self.assertEqual(('beta',), cm.exception.names)

    def test_registry_names_are_unique_and_found(self):
        names = [topic.name for topic in DOC_TOPICS]
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertEqual(name, get_topic(name).name)

    def test_get_topic_unknown(self):
        with self.assertRaises(KeyError):
            get_topic('nosuchtopic')


class ScriptFunctionsTopicTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        items = [
            ('zed', _function_item('zed', '$zed(x)', 'Last one.')),
            ('alpha', _function_item('alpha', '$alpha()', '  First one.  \n')),
            ('nodoc', _function_item('nodoc', '$nodoc()', None)),
            ('fromplugin', _function_item('fromplugin', '$fromplugin()', 'Plugin.', 'picard.plugins.my_plugin')),
            ('frommodule', _function_item('frommodule', '$frommodule()', 'Module.', 'some.module')),
        ]
        patcher = patch('picard.cli.doc_topics.ext_point_script_functions', items)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.topic = ScriptFunctionsTopic()

    def test_entries_are_sorted_with_title_and_body(self):
        entries = self.topic.entries()
        self.assertEqual(['alpha', 'frommodule', 'fromplugin', 'nodoc', 'zed'], [entry.name for entry in entries])
        alpha = entries[0]
        self.assertEqual('$alpha()', alpha.title)
        self.assertEqual(f'_Category: {DEFAULT_CATEGORY.title}_\n\nFirst one.', alpha.body)
        self.assertTrue(alpha.code_title)
        self.assertEqual('nodoc', entries[3].name)
        self.assertEqual(f'_Category: {DEFAULT_CATEGORY.title}_', entries[3].body)

    def test_origin(self):
        entries = {entry.name: entry for entry in self.topic.entries()}
        # Picard's own functions have no origin
        self.assertEqual(('', None), (entries['alpha'].origin, entries['alpha'].plugin_id))
        self.assertEqual(
            ('Plugin: my_plugin', 'my_plugin'), (entries['fromplugin'].origin, entries['fromplugin'].plugin_id)
        )
        # Same as the script editor: the module is shown if there is no plugin
        self.assertEqual(('some.module', None), (entries['frommodule'].origin, entries['frommodule'].plugin_id))

    def test_categories_and_entry_category(self):
        self.assertEqual(
            [(category.id, category.title) for category in ScriptFunctionCategory], self.topic.categories()
        )
        items = [
            ('loopfn', _function_item('loopfn', '$loopfn()', 'Loops.', category=OTHER_CATEGORY)),
            ('other', _function_item('other', '$other()', 'No category.')),
        ]
        with patch('picard.cli.doc_topics.ext_point_script_functions', items):
            entries = {entry.name: entry for entry in self.topic.entries()}
            # a function without category is in the default one
            self.assertEqual(
                (OTHER_CATEGORY.id, DEFAULT_CATEGORY.id), (entries['loopfn'].category, entries['other'].category)
            )
            self.assertEqual(['loopfn'], [entry.name for entry in self.topic.select(categories=[OTHER_CATEGORY.id])])
            self.assertEqual(['other'], [entry.name for entry in self.topic.select(categories=[DEFAULT_CATEGORY.id])])

    def test_select_accepts_leading_dollar(self):
        entries = self.topic.select(['$zed', 'alpha'])
        self.assertEqual(['alpha', 'zed'], [entry.name for entry in entries])

    def test_select_unknown_function(self):
        with self.assertRaises(DocNotFoundError):
            self.topic.select(['$nosuchfunction'])


class ScriptVariablesTopicTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        hidden = TagVar(name='hidden_var', longdesc='A hidden one.', is_hidden=True, is_multi_value=True)
        visible = TagVar(name='visible_var', longdesc='A **visible** one.')
        self.plugin_var = TagVar(name='plugin_var', longdesc='From a plugin.', plugin_id='my_plugin')
        patcher = patch(
            'picard.cli.doc_topics.documented_script_variables', return_value=[hidden, visible, self.plugin_var]
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.topic = ScriptVariablesTopic()

    def test_entries(self):
        hidden, visible, _plugin = self.topic.entries()
        self.assertEqual(
            DocEntry('_hidden_var', '%_hidden_var%', 'A hidden one.\n\n**Notes:** multi-value variable.', True), hidden
        )
        self.assertEqual(DocEntry('visible_var', '%visible_var%', 'A **visible** one.', True), visible)

    def test_origin(self):
        _hidden, visible, plugin = self.topic.entries()
        self.assertEqual(('', None), (visible.origin, visible.plugin_id))
        self.assertEqual(('Plugin: my_plugin', 'my_plugin'), (plugin.origin, plugin.plugin_id))

    def test_select_accepts_percent_signs(self):
        entries = self.topic.select(['%visible_var%', '_hidden_var'])
        self.assertEqual(['_hidden_var', 'visible_var'], [entry.name for entry in entries])

    def test_select_unknown_variable(self):
        with self.assertRaises(DocNotFoundError):
            self.topic.select(['%hidden_var%'])


class DocFormattersTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.topic = FakeTopic()
        self.entries = self.topic.entries()

    def test_formats_are_registered(self):
        self.assertEqual({'console', 'markdown', 'html', 'json'}, set(FORMATTERS))

    def test_markdown(self):
        output, _stdout, _stderr = _make_output()
        text = render_markdown(self.topic, self.entries, output)
        self.assertTrue(text.startswith('# Fake topic\n\n## `$alpha(x)`\n\nDoes **alpha**'))
        self.assertIn('\n\n## Beta\n\nPlain text.\n', text)
        self.assertTrue(text.endswith('\n'))

    def test_json(self):
        output, _stdout, _stderr = _make_output()
        data = json.loads(render_json(self.topic, self.entries, output))
        self.assertEqual('fake', data['topic'])
        self.assertEqual('Fake topic', data['title'])
        self.assertEqual(['alpha', 'beta'], [entry['name'] for entry in data['entries']])
        alpha = data['entries'][0]
        self.assertEqual('$alpha(x)', alpha['title'])
        self.assertTrue(alpha['code_title'])
        self.assertTrue(alpha['body'].startswith('Does **alpha**'))
        self.assertFalse(data['entries'][1]['code_title'])

    def test_origin(self):
        output, _stdout, _stderr = _make_output()
        entries = [
            DocEntry('gamma', '$gamma()', 'From a plugin.', True, 'Plugin: my_plugin', 'my_plugin'),
            DocEntry('delta', '$delta()', '', True, 'Plugin: my_plugin', 'my_plugin'),
        ]
        markdown_text = render_markdown(self.topic, entries, output)
        self.assertIn('## `$gamma()`\n\nFrom a plugin.\n\n_Plugin: my_plugin_\n', markdown_text)
        # no empty paragraph before the origin if there is no documentation
        self.assertIn('## `$delta()`\n\n_Plugin: my_plugin_\n', markdown_text)
        console_text = render_console(self.topic, entries, output, width=80)
        self.assertIn('$gamma()\n\nFrom a plugin.\n\n_Plugin: my_plugin_', console_text)
        data = json.loads(render_json(self.topic, entries, output))
        # the body is left untouched in JSON, the origin is a separate field
        self.assertEqual('From a plugin.', data['entries'][0]['body'])
        self.assertEqual(
            ('Plugin: my_plugin', 'my_plugin'), (data['entries'][0]['origin'], data['entries'][0]['plugin_id'])
        )

    def test_origin_is_italic_in_console(self):
        output, _stdout, _stderr = _make_output(color=True)
        entries = [DocEntry('gamma', '$gamma()', 'From a plugin.', True, 'Plugin: my_plugin', 'my_plugin')]
        text = render_console(self.topic, entries, output, width=80)
        self.assertIn(output.italic('Plugin: my_plugin'), text)

    @unittest.skipUnless(markdown, "markdown module missing")
    def test_origin_in_html(self):
        output, _stdout, _stderr = _make_output()
        entries = [DocEntry('gamma', '$gamma()', 'From a plugin.', True, 'Plugin: my_plugin', 'my_plugin')]
        self.assertIn('<em>Plugin: my_plugin</em>', render_html(self.topic, entries, output))

    def test_json_without_origin(self):
        output, _stdout, _stderr = _make_output()
        data = json.loads(render_json(self.topic, self.entries, output))
        self.assertEqual(('', None), (data['entries'][0]['origin'], data['entries'][0]['plugin_id']))

    def test_console_without_color_keeps_markers(self):
        output, _stdout, _stderr = _make_output(color=False)
        text = render_console(self.topic, self.entries, output)
        self.assertNotIn('\033', text)
        self.assertTrue(text.startswith('$alpha(x)\n\nDoes **alpha** with `x`.'))
        # links show the target, escapes are removed outside of code
        self.assertIn('See the docs (https://example.org/a) and * stars.', text)
        # code blocks and code spans are kept as is
        self.assertIn('\n    $alpha(one)\n\n    $alpha(two)\n', text)
        self.assertIn('Result: `\\$`', text)
        # emphasis markers are kept
        self.assertIn('\n_Since Picard 9.9_\n', text)
        self.assertIn('\n\nBeta\n\nPlain text.\n', text)

    def test_console_with_color(self):
        output, _stdout, _stderr = _make_output(color=True)
        text = render_console(self.topic, self.entries, output)
        self.assertIn(output.d_command('$alpha(x)'), text)
        self.assertIn(output.bold('alpha'), text)
        self.assertIn(output.cyan('x'), text)
        self.assertIn(output.cyan('\\$'), text)
        self.assertIn(output.dim('    $alpha(one)'), text)
        # a line made only of emphasized text is italic, without its markers, unlike the dimmed code blocks
        self.assertIn(output.italic('Since Picard 9.9'), text)
        self.assertNotIn(output.dim('Since Picard 9.9'), text)
        self.assertNotIn('_Since', text)
        # non-code titles are not styled as commands
        self.assertIn(output.d_name('Beta'), text)

    def test_console_keeps_list_items_apart(self):
        output, _stdout, _stderr = _make_output(color=False)
        entries = [
            DocEntry(
                'x', 'X', 'Intro:\n\n- `a`: first\n- `b`: a second item which is long enough to be wrapped\n\nEnd.'
            )
        ]
        text = render_console(self.topic, entries, output, width=30)
        self.assertEqual(
            'X\n\nIntro:\n\n- `a`: first\n- `b`: a second item which is\n  long enough to be wrapped\n\nEnd.\n', text
        )

    def test_console_reflows_paragraphs(self):
        output, _stdout, _stderr = _make_output(color=False)
        body = (
            'Short line\nand its `inline code` continuation, then a much longer sentence that has\n'
            'to be wrapped somewhere.\n\n    $code(not,wrapped,even,if,this,line,is,longer,than,the,width)'
        )
        entries = [DocEntry('x', 'X', body)]
        text = render_console(self.topic, entries, output, width=30)
        lines = text.splitlines()
        self.assertEqual('X', lines[0])
        self.assertEqual(
            [
                'Short line and its',
                '`inline code` continuation,',
                'then a much longer sentence',
                'that has to be wrapped',
                'somewhere.',
            ],
            lines[2:7],
        )
        # code blocks are not wrapped
        self.assertIn('    $code(not,wrapped,even,if,this,line,is,longer,than,the,width)', lines)

    @unittest.skipUnless(markdown, "markdown module missing")
    def test_html(self):
        output, _stdout, _stderr = _make_output()
        text = render_html(self.topic, self.entries, output)
        self.assertTrue(text.startswith('<!DOCTYPE html>'))
        self.assertIn('<title>Fake topic</title>', text)
        self.assertIn('<h2><code>$alpha(x)</code></h2>', text)
        self.assertIn('<strong>alpha</strong>', text)
        self.assertIn('<a href="https://example.org/a">the docs</a>', text)
        self.assertIn('<h2>Beta</h2>', text)

    @unittest.skipUnless(markdown, "markdown module missing")
    def test_html_sections_and_entry_html(self):
        output, _stdout, _stderr = _make_output()

        class OwnHtmlTopic(FakeTopic):
            def html_body(self, entry):
                return '<p>Own HTML</p>' if entry.name == 'gamma' else None

        entries = [
            DocEntry('gamma', '$gamma()', 'From **body**.', True, 'Plugin: my_plugin', 'my_plugin'),
            DocEntry('delta', 'Delta', 'Plain.'),
        ]
        text = render_html(OwnHtmlTopic(), entries, output)
        self.assertIn(
            '<section class="entry" id="gamma">\n<h2><code>$gamma()</code></h2>\n<p>Own HTML</p>\n'
            '<p class="origin"><em>Plugin: my_plugin</em></p>\n</section>',
            text,
        )
        self.assertNotIn('<strong>body</strong>', text)
        self.assertIn('<section class="entry" id="delta">\n<h2>Delta</h2>\n<p>Plain.</p>\n</section>', text)

    def test_html_without_markdown_module(self):
        output, _stdout, _stderr = _make_output()
        with patch('picard.cli.doc_formatters.markdown', None):
            with self.assertRaises(DocFormatError):
                render_html(self.topic, self.entries, output)


class DocsCommandTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        patcher = patch('picard.cli.docs.get_topic', return_value=FakeTopic())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmpdir = self.mktmpdir()

    def test_list_topics(self):
        output, stdout, _stderr = _make_output()
        self.assertEqual(ExitCode.SUCCESS, cmd_list(_args(topic=None), output))
        for topic in DOC_TOPICS:
            self.assertIn(topic.name, stdout.getvalue())

    def test_list_entries(self):
        output, stdout, _stderr = _make_output()
        self.assertEqual(ExitCode.SUCCESS, cmd_list(_args(), output))
        self.assertEqual('alpha\nbeta\n', stdout.getvalue())

    def test_show_to_stdout(self):
        output, stdout, _stderr = _make_output()
        self.assertEqual(ExitCode.SUCCESS, cmd_show(_args(names=['beta']), output))
        self.assertEqual('# Fake topic\n\n## Beta\n\nPlain text.\n', stdout.getvalue())

    def test_show_unknown_entry(self):
        output, stdout, stderr = _make_output()
        self.assertEqual(ExitCode.NOT_FOUND, cmd_show(_args(names=['nosuch']), output))
        self.assertEqual('', stdout.getvalue())
        self.assertIn('nosuch', stderr.getvalue())

    def test_show_format_error(self):
        output, _stdout, stderr = _make_output()
        with patch('picard.cli.doc_formatters.markdown', None):
            self.assertEqual(ExitCode.ERROR, cmd_show(_args(format='html'), output))
        self.assertIn('markdown', stderr.getvalue())

    def test_show_to_file_is_not_colored(self):
        path = os.path.join(self.tmpdir, 'out.txt')
        output, stdout, _stderr = _make_output(color=True)
        self.assertEqual(ExitCode.SUCCESS, cmd_show(_args(format='console', output=path), output))
        with open(path, encoding='utf-8') as f:
            self.assertNotIn('\033', f.read())
        self.assertIn(path, stdout.getvalue())

    def test_show_to_file_asks_before_overwriting(self):
        path = os.path.join(self.tmpdir, 'out.md')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('existing')
        output, _stdout, _stderr = _make_output()
        with patch.object(CliOutput, 'yesno', return_value=False) as yesno:
            self.assertEqual(ExitCode.SUCCESS, cmd_show(_args(output=path), output))
        yesno.assert_called_once()
        with open(path, encoding='utf-8') as f:
            self.assertEqual('existing', f.read())

    def test_show_to_file_overwrites_with_yes(self):
        path = os.path.join(self.tmpdir, 'out.md')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('existing')
        output, _stdout, _stderr = _make_output()
        self.assertEqual(ExitCode.SUCCESS, cmd_show(_args(output=path, yes=True), output))
        with open(path, encoding='utf-8') as f:
            self.assertTrue(f.read().startswith('# Fake topic'))

    def test_show_to_unwritable_file(self):
        output, _stdout, stderr = _make_output()
        path = os.path.join(self.tmpdir, 'nosuchdir', 'out.md')
        self.assertEqual(ExitCode.ERROR, cmd_show(_args(output=path), output))
        self.assertIn('Cannot write file', stderr.getvalue())


class DocsLocaleTest(PicardTestCase):
    """Loading the translations for the --locale option."""

    def setUp(self):
        super().setUp()
        self.localedir = self.mktmpdir()
        # gettext only looks for the catalog file, its content is not read here
        for language in ('fr', 'pt_BR'):
            catalog_dir = os.path.join(self.localedir, language, 'LC_MESSAGES')
            os.makedirs(catalog_dir)
            open(os.path.join(catalog_dir, 'picard.mo'), 'wb').close()
        patcher = patch('picard.cli.docs.get_default_localedir', return_value=self.localedir)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('picard.cli.docs.setup_gettext')
        self.setup_gettext = patcher.start()
        self.addCleanup(patcher.stop)

    def test_known_locales(self):
        for name, language in (('fr', 'fr'), ('pt_BR', 'pt_BR'), ('pt-BR', 'pt_BR')):
            with self.subTest(locale=name):
                self.setup_gettext.reset_mock()
                output, _stdout, stderr = _make_output()
                self.assertTrue(_setup_locale(name, output))
                self.setup_gettext.assert_called_once()
                self.assertEqual((self.localedir, language), self.setup_gettext.call_args.args[:2])
                self.assertEqual('', stderr.getvalue())

    def test_english_needs_no_catalog(self):
        for name in ('en', 'en_GB', 'en-US'):
            with self.subTest(locale=name):
                output, _stdout, stderr = _make_output()
                self.assertTrue(_setup_locale(name, output))
                self.assertEqual('', stderr.getvalue())

    def test_unknown_locale(self):
        output, _stdout, stderr = _make_output()
        self.assertFalse(_setup_locale('xx', output))
        self.assertIn("No translation found for locale 'xx'", stderr.getvalue())
        self.setup_gettext.assert_not_called()


class DocsCommandCategoryTest(PicardTestCase):
    """The handlers with the real topics, selecting entries by category."""

    def test_list_by_category(self):
        while_category = _core_category('while')
        output, stdout, _stderr = _make_output()
        self.assertEqual(
            ExitCode.SUCCESS, cmd_list(_args(topic='script-functions', category=[while_category.category.id]), output)
        )
        self.assertEqual(''.join(f'{name}\n' for name in while_category.names), stdout.getvalue())

    def test_show_by_category(self):
        output, stdout, _stderr = _make_output()
        args = _args(topic='script-functions', category=[_core_category('while').category.id], names=['$while'])
        self.assertEqual(ExitCode.SUCCESS, cmd_show(args, output))
        titles = [line for line in stdout.getvalue().splitlines() if line.startswith('## ')]
        self.assertEqual(['## `$while(condition,code)`'], titles)

    def test_show_name_not_in_category(self):
        while_category = _core_category('while')
        output, _stdout, stderr = _make_output()
        args = _args(topic='script-functions', category=[while_category.category.id], names=[while_category.outsider])
        self.assertEqual(ExitCode.NOT_FOUND, cmd_show(args, output))
        self.assertIn(while_category.outsider, stderr.getvalue())

    def test_category_of_topic_without_categories(self):
        for handler in (cmd_list, cmd_show):
            with self.subTest(handler=handler.__name__):
                output, _stdout, stderr = _make_output()
                args = _args(topic='script-variables', category=[OTHER_CATEGORY.id])
                self.assertEqual(ExitCode.ERROR, handler(args, output))
                self.assertIn('no categories', stderr.getvalue())


class DocsCliTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        # Isolated, writable config file so the command never touches the
        # developer's real configuration.
        self.config_file = os.path.join(self.mktmpdir(), 'config.ini')

    def test_list_script_functions(self):
        result = _run_cli('docs', 'list', 'script-functions', config_file=self.config_file)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('sortmulti', result.stdout.splitlines())

    def test_show_markdown(self):
        result = _run_cli(
            'docs',
            'show',
            'script-functions',
            '-n',
            '$sortmulti',
            '-n',
            'unique',
            '-f',
            'markdown',
            config_file=self.config_file,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(result.stdout.startswith('# Script functions\n\n## `$sortmulti(multi[,separator])`\n'))
        self.assertIn('## `$unique(multi[,case_sensitive[,separator]])`', result.stdout)
        self.assertNotIn('$cleanmulti', result.stdout)

    def test_options_in_any_order(self):
        category = _core_category('while').category.id
        for args in (
            ('-f', 'json', '-c', category, '-n', '$while'),
            ('-n', '$while', '-c', category, '-f', 'json'),
            ('-c', category, '-f', 'json', '-n', 'while'),
        ):
            with self.subTest(args=args):
                result = _run_cli('docs', 'show', 'script-functions', *args, config_file=self.config_file)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(['while'], [entry['name'] for entry in json.loads(result.stdout)['entries']])

    def test_list_category(self):
        while_category = _core_category('while')
        result = _run_cli(
            'docs', 'list', 'script-functions', '-c', while_category.category.id, config_file=self.config_file
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(''.join(f'{name}\n' for name in while_category.names), result.stdout)

    def test_unknown_category(self):
        result = _run_cli('docs', 'list', 'script-functions', '-c', 'bogus', config_file=self.config_file)
        self.assertEqual(2, result.returncode)
        self.assertIn('invalid choice', result.stderr)

    def test_show_json_fields(self):
        result = _run_cli('docs', 'show', 'script-functions', '-n', '$mod', '-f', 'json', config_file=self.config_file)
        self.assertEqual(0, result.returncode, result.stderr)
        fields = json.loads(result.stdout)['entries'][0]['fields']
        self.assertEqual(
            {
                'script': '$mod(34,20,6)',
                'result': '2',
                'description': fields['examples'][0]['description'],
                'no_test': False,
            },
            fields['examples'][0],
        )
        self.assertEqual([], fields['notes'])
        self.assertEqual([], fields['warnings'])
        self.assertIsNone(fields['since'])
        category = _core_category('mod').category
        self.assertEqual({'id': category.id, 'title': category.title}, fields['category'])
        self.assertTrue(fields['description'].startswith('Returns the remainder'))
        self.assertEqual('Category: {category}', fields['labels']['category'])
        self.assertEqual('Examples:', fields['labels']['examples'])
        self.assertEqual('Since Picard {version}', fields['labels']['since'])

    def test_show_json_warnings(self):
        result = _run_cli('docs', 'show', 'script-functions', '-n', '$if', '-f', 'json', config_file=self.config_file)
        self.assertEqual(0, result.returncode, result.stderr)
        entry = json.loads(result.stdout)['entries'][0]
        self.assertEqual(1, len(entry['fields']['warnings']))
        self.assertNotIn('Warning:', entry['fields']['warnings'][0])
        self.assertIn('Warning: ' + entry['fields']['warnings'][0], entry['body'])

    def test_show_json_since(self):
        result = _run_cli(
            'docs', 'show', 'script-functions', '-n', '$swapprefix', '-f', 'json', config_file=self.config_file
        )
        self.assertEqual(0, result.returncode, result.stderr)
        entry = json.loads(result.stdout)['entries'][0]
        self.assertEqual(
            {'version': '1.3', 'comment': 'previously as a plugin since Picard 0.13'}, entry['fields']['since']
        )
        self.assertNotIn('Since Picard', entry['fields']['description'])
        self.assertTrue(entry['body'].endswith('_Since Picard 1.3, previously as a plugin since Picard 0.13_'))

    def test_show_json_untested_example(self):
        result = _run_cli(
            'docs', 'show', 'script-functions', '-n', '$is_video', '-f', 'json', config_file=self.config_file
        )
        self.assertEqual(0, result.returncode, result.stderr)
        examples = json.loads(result.stdout)['entries'][0]['fields']['examples']
        self.assertEqual([True], [example['no_test'] for example in examples])

    def test_show_machine_formats_are_utf8(self):
        """json, markdown and html are written as UTF-8, even if the output uses another encoding"""
        for output_format in ('json', 'markdown', 'html'):
            if output_format == 'html' and markdown is None:
                continue
            with self.subTest(format=output_format):
                raw = BytesIO()
                stream = TextIOWrapper(raw, encoding='cp1252')
                output = CliOutput(stdout=stream, stderr=StringIO(), color=False)
                args = _args(topic='script-functions', names=['$mod'], format=output_format)
                self.assertEqual(ExitCode.SUCCESS, cmd_show(args, output))
                stream.flush()
                # "…" is in the signature, and 0x85 in cp1252
                self.assertIn('$mod(x,y,…)', raw.getvalue().decode('utf-8'))

    @unittest.skipUnless(markdown, "markdown module missing")
    def test_show_html_example_classes(self):
        result = _run_cli('docs', 'show', 'script-functions', '-n', '$mod', '-f', 'html', config_file=self.config_file)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('<pre><code class="script">$mod(34,20,6)</code>', result.stdout)
        self.assertIn('<code class="result">⇒ "2"</code>', result.stdout)
        title = _core_category('mod').category.title
        self.assertIn(f'<div class="category">\n<p><em>Category: {title}</em></p>\n</div>', result.stdout)

    def test_show_script_variable(self):
        result = _run_cli(
            'docs', 'show', 'script-variables', '-n', '%album%', '-f', 'markdown', config_file=self.config_file
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('# Script variables\n\n## `%album%`\n\nThe title of the release.\n', result.stdout)

    def test_show_unknown_locale(self):
        result = _run_cli('docs', 'show', 'script-functions', '-n', '$mod', '-l', 'xx', config_file=self.config_file)
        self.assertEqual(ExitCode.ERROR, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn("No translation found for locale 'xx'", result.stderr)

    def test_show_english_locale(self):
        """English is the language of the source strings, with or without the option"""
        args = ('docs', 'show', 'script-functions', '-n', '$mod', '-f', 'markdown')
        default = _run_cli(*args, config_file=self.config_file)
        english = _run_cli(*args, '--locale', 'en', config_file=self.config_file)
        self.assertEqual(0, english.returncode, english.stderr)
        self.assertEqual(default.stdout, english.stdout)

    def test_show_unknown_function(self):
        result = _run_cli('docs', 'show', 'script-functions', '-n', 'nosuchfunction', config_file=self.config_file)
        self.assertEqual(ExitCode.NOT_FOUND, result.returncode)
        self.assertIn('nosuchfunction', result.stderr)
