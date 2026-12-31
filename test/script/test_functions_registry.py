#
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

"""Consistency checks between the documented signature and the registered
argument count of every script function."""

import re

from test.picardtestcase import PicardTestCase

from picard.extension_points.script_functions import (
    DEFAULT_CATEGORY,
    ScriptExample,
    ScriptFunctionCategory,
    ext_point_script_functions,
)
from picard.metadata import Metadata
from picard.script import ScriptParser
from picard.script.functions import (
    SharedDoc,
)


CORE_MODULE = 'picard.script.functions'


# Functions whose implementation accepts fewer arguments than the signature
# documents: the missing arguments default to an empty string.
LENIENT_MINIMUM = {'firstalphachar', 'initials', 'len'}

# Core functions which really are in the default category
MISCELLANEOUS_FUNCTIONS = {'noop'}

SIGNATURE_RE = re.compile(r'^\$(?P<name>\w+)\((?P<args>.*)\)$', re.DOTALL)
ELLIPSIS = {'…', '...'}


def parse_signature(signature):
    """Return (name, required, optional, variadic) from a function signature.

    Every ``[`` in the signature introduces one optional argument.
    """
    match = SIGNATURE_RE.match(signature)
    if not match:
        raise ValueError(f"Unparsable signature: {signature!r}")
    args = match.group('args')
    required_part = args.split('[')[0]
    names = [name.strip() for name in required_part.split(',') if name.strip()]
    required = len([name for name in names if name not in ELLIPSIS])
    variadic = any(ellipsis in args for ellipsis in ELLIPSIS)
    return match.group('name'), required, args.count('['), variadic


class FunctionSignatureTest(PicardTestCase):
    def _functions(self):
        # Other tests may register extra functions, only check the core ones
        return sorted((name, item) for name, item in ext_point_script_functions if item.module == CORE_MODULE)

    def test_all_functions_have_signature_and_documentation(self):
        for name, item in self._functions():
            with self.subTest(function=name):
                self.assertTrue(item.signature)
                self.assertTrue(item.documentation)

    @staticmethod
    def _shared_texts(namespace):
        """The shared texts of a namespace of SharedDoc: its string attributes, by name."""
        return {
            name: value
            for name, value in vars(namespace).items()
            if isinstance(value, str) and not (name.startswith('__') and name.endswith('__'))
        }

    def test_shared_documentation_paragraphs(self):
        shared = {
            'ARITHMETIC_ARGUMENTS': ('add', 'sub', 'mul'),
            'COMPARE_TYPE': ('lt', 'lte', 'gt', 'gte'),
            'DATE_PART': ('year', 'month', 'day'),
            'DIVISION_ARGUMENTS': ('div', 'mod'),
            'EXTRACT_ARGUMENTS': ('min', 'max'),
            'EXTRACT_TYPE': ('min', 'max'),
            'FILE_NAMING_ONLY': ('is_complete', 'matchedtracks'),
            'LENGTH_NOT_INTEGER': ('firstwords', 'num', 'pad'),
            'LOOP_VALUES': ('foreach', 'map'),
            'NAME_LOOKUP': ('countryname', 'languagename'),
            'NO_VALUES_FALSE': ('eq_any', 'ne_any'),
            'NO_VALUES_TRUE': ('eq_all', 'ne_all'),
            'PREFIX_LANG_MATCHING': ('delprefix_lang', 'swapprefix_lang'),
            'PREFIX_MATCHING': ('delprefix', 'swapprefix'),
            'TWO_OR_MORE_ARGUMENTS': ('and', 'or'),
            'WHITESPACE': ('strip', 'trim'),
        }
        paragraphs = self._shared_texts(SharedDoc.Paragraph)
        # A new paragraph has to be listed here
        self.assertEqual(set(shared), set(paragraphs))
        items = dict(self._functions())
        for attribute, names in shared.items():
            paragraph = paragraphs[attribute]
            with self.subTest(paragraph=attribute):
                # Shared means used by more than one function, and by all of them
                self.assertGreater(len(names), 1)
                for name in names:
                    self.assertIn(paragraph, items[name].documentation)
                users = {name for name, item in items.items() if paragraph in item.documentation_paragraphs}
                self.assertEqual(set(names), users)

    def test_shared_example_descriptions(self):
        items = dict(self._functions())
        for attribute, description in self._shared_texts(SharedDoc.Example).items():
            users = {
                name
                for name, item in items.items()
                if any(example.description == description for example in item.examples)
            }
            with self.subTest(example=attribute):
                self.assertGreater(len(users), 1)

    def test_shared_notes(self):
        items = dict(self._functions())
        for attribute, note in self._shared_texts(SharedDoc.Note).items():
            users = {name for name, item in items.items() if note in item.notes}
            with self.subTest(note=attribute):
                self.assertGreater(len(users), 0)

    def test_shared_warnings(self):
        shared = {
            'STRFTIME_PORTABILITY': ('datetime', 'dateformat'),
            'WHITESPACE': (
                'and endswith eq eq_all eq_any if if2 in inmulti ne ne_all ne_any not or startswith'.split()
            ),
        }
        warnings = self._shared_texts(SharedDoc.Warning)
        # A new warning has to be listed here
        self.assertEqual(set(shared), set(warnings))
        items = dict(self._functions())
        for attribute, names in shared.items():
            users = {name for name, item in items.items() if warnings[attribute] in item.warnings}
            with self.subTest(warning=attribute):
                self.assertEqual(set(names), users)

    def test_signature_name_matches_function_name(self):
        for name, item in self._functions():
            with self.subTest(function=name):
                self.assertEqual(name, parse_signature(item.signature)[0])

    def test_signature_matches_registered_argument_count(self):
        for name, item in self._functions():
            with self.subTest(function=name):
                self.assertIsNotNone(item.argcount, "argument count is not checked")
                _unused, required, optional, variadic = parse_signature(item.signature)
                if variadic:
                    # Names such as "a1,a2,…" are examples of repeated arguments,
                    # so only the upper bound can be checked reliably.
                    self.assertIsNone(item.argcount.upper)
                    self.assertLessEqual(item.argcount.lower, required)
                    continue
                if name not in LENIENT_MINIMUM:
                    self.assertEqual(required, item.argcount.lower)
                self.assertEqual(required + optional, item.argcount.upper)


class FunctionArgumentNamingTest(PicardTestCase):
    """Argument names in signatures follow one convention, explained by a note.

    - `name`: a bare variable name, written without percent signs
    - `new`, `old`: bare variable names
    - `multi`: a multi-value, a variable (`%name%`) or a literal value
    """

    @staticmethod
    def _functions():
        return sorted((name, item) for name, item in ext_point_script_functions if item.module == CORE_MODULE)

    @staticmethod
    def _arguments(signature):
        args = SIGNATURE_RE.match(signature).group('args')
        return [arg.split('=')[0].strip(' ]') for arg in re.split(r'[\[,]', args) if arg.strip(' ]')]

    def test_signatures_do_not_contain_variables(self):
        # strftime formats such as %Y are fine, variables such as %x% are not
        for name, item in self._functions():
            with self.subTest(function=name):
                self.assertNotRegex(item.signature, r'%\w+%')

    def test_multi_argument_has_note(self):
        for name, item in self._functions():
            if 'multi' in self._arguments(item.signature):
                with self.subTest(function=name):
                    self.assertEqual(len(item.notes), 1)
                    self.assertIn(item.notes[0], {SharedDoc.Note.MULTI, SharedDoc.Note.MULTI_NO_SEPARATOR})
                    # The separator is only mentioned when there is one
                    self.assertEqual(
                        'separator' in self._arguments(item.signature), item.notes[0] == SharedDoc.Note.MULTI
                    )

    def test_name_argument_has_note(self):
        for name, item in self._functions():
            if 'name' in self._arguments(item.signature):
                with self.subTest(function=name):
                    self.assertEqual(item.notes, (SharedDoc.Note.NAME,))

    def test_new_old_arguments_have_note(self):
        for name, item in self._functions():
            if {'new', 'old'}.issubset(self._arguments(item.signature)):
                with self.subTest(function=name):
                    self.assertEqual(item.notes, (SharedDoc.Note.NEW_OLD,))

    def test_other_functions_have_no_note(self):
        for name, item in self._functions():
            if not {'name', 'multi', 'new', 'old'}.intersection(self._arguments(item.signature)):
                with self.subTest(function=name):
                    self.assertEqual(item.notes, ())


class FunctionCategoryTest(PicardTestCase):
    def test_all_core_functions_have_a_category(self):
        for name, item in sorted(
            (name, item) for name, item in ext_point_script_functions if item.module == CORE_MODULE
        ):
            with self.subTest(function=name):
                self.assertIsInstance(item.category, ScriptFunctionCategory)
                # the core functions must choose their category
                if name not in MISCELLANEOUS_FUNCTIONS:
                    self.assertNotEqual(DEFAULT_CATEGORY, item.category)

    def test_categories_have_unique_ids_and_titles(self):
        self.assertEqual(len(ScriptFunctionCategory), len({category.id for category in ScriptFunctionCategory}))
        self.assertEqual(len(ScriptFunctionCategory), len({category.title for category in ScriptFunctionCategory}))


class FunctionExamplesTest(PicardTestCase):
    def _examples(self):
        return [
            (name, example)
            for name, item in sorted(ext_point_script_functions, key=lambda entry: entry[0])
            if item.module == CORE_MODULE
            for example in item.examples
        ]

    def test_examples_run_and_give_documented_result(self):
        examples = self._examples()
        self.assertTrue(examples)
        for name, example in examples:
            if example.no_test:
                continue
            with self.subTest(function=name, script=example.script):
                result = ScriptParser().eval(example.source, Metadata())
                if example.result is not None:
                    self.assertEqual(example.result, result)

    def test_untested_examples_show_a_result(self):
        """an example is only excluded from the tests to show a result which cannot be verified"""
        for name, example in self._examples():
            if example.no_test:
                with self.subTest(function=name, script=example.script):
                    self.assertIsNotNone(example.result)

    def test_examples_use_the_function_they_document(self):
        for name, example in self._examples():
            with self.subTest(function=name, script=example.script):
                self.assertIn(f'${name}(', example.script)


class ScriptExampleTest(PicardTestCase):
    def test_source_joins_lines(self):
        example = ScriptExample('$set(a,b)\n$get(a)')
        self.assertEqual('$set(a,b)$get(a)', example.source)

    def test_only_script_is_positional(self):
        with self.assertRaises(TypeError):
            ScriptExample('$upper(a)', 'A')

    def test_no_test_is_keyword_only_and_false_by_default(self):
        self.assertFalse(ScriptExample('$upper(a)').no_test)
        self.assertTrue(ScriptExample('$upper(a)', result='A', no_test=True).no_test)

    def test_is_immutable(self):
        example = ScriptExample('$upper(a)', result='A')
        with self.assertRaises(AttributeError):
            example.result = 'B'

    def test_markdown(self):
        self.assertEqual('    $upper(a)', ScriptExample('$upper(a)').markdown())
        self.assertEqual('    $upper(a)\n    => "A"', ScriptExample('$upper(a)', result='A').markdown())
        self.assertEqual(
            'Text\n\n    $set(a,b)\n    $get(a)\n    => "b"',
            ScriptExample('$set(a,b)\n$get(a)', result='b', description='Text').markdown(),
        )
        self.assertEqual('    $get(a)\n    => ""', ScriptExample('$get(a)', result='').markdown())
