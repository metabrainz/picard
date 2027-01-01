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
# Copyright (C) 2020-2022, 2025-2026 Bob Swift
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


import datetime
from inspect import getfullargspec
import re
from unittest import mock
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.cluster import Cluster
from picard.const.defaults import DEFAULT_FILE_NAMING_FORMAT
from picard.extension_points.script_functions import (
    Bound,
    FunctionRegistryItem,
    generate_function_signature,
    register_script_function,
    script_function,
)
from picard.metadata import (
    MULTI_VALUED_JOINER,
    Metadata,
    MultiMetadataProxy,
)
from picard.plugin import ExtensionPoint
from picard.script import (
    MultiValue,
    ScriptEndOfFile,
    ScriptError,
    ScriptExpression,
    ScriptFunction,
    ScriptParser,
    ScriptRuntimeError,
    ScriptSyntaxError,
    ScriptUnicodeError,
    ScriptUnknownFunction,
)


try:
    from markdown import markdown  # type: ignore[unresolved-import]
except ImportError:
    markdown = None


class _TestTimezone(datetime.tzinfo):
    def utcoffset(self, dt):
        # Set to GMT+2
        return datetime.timedelta(hours=2)

    def dst(self, dt):
        d = datetime.datetime(dt.year, 4, 1)
        self.dston = d - datetime.timedelta(days=d.weekday() + 1)
        d = datetime.datetime(dt.year, 11, 1)
        self.dstoff = d - datetime.timedelta(days=d.weekday() + 1)
        if self.dston <= dt.replace(tzinfo=None) < self.dstoff:
            return datetime.timedelta(hours=1)
        else:
            return datetime.timedelta(0)

    def tzname(self, dt):
        return "TZ Test"


class _DateTime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.datetime(2020, 1, 2, hour=12, minute=34, second=56, microsecond=789, tzinfo=tz)

    def astimezone(self, tz=None):
        # Ignore tz passed to the method and force use of test timezone.
        tz = _TestTimezone()
        utc = (self - tz.utcoffset(datetime.timedelta())).replace(tzinfo=tz)
        # Convert from UTC to tz's local time.
        return tz.fromutc(utc)


class ScriptParserTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(
            {
                'enabled_plugins': '',
            }
        )

        self.parser = ScriptParser()

        # ensure we start on clean registry
        ScriptParser._cache = {}

    def assertScriptResultEquals(self, script, expected, context=None, file=None):
        """Asserts that evaluating `script` returns `expected`.


        Args:
            script: The tagger script
            expected: The expected result
            context: A Metadata object with pre-set tags or None
        """
        actual = self.parser.eval(script, context=context, file=file)
        self.assertEqual(actual, expected, "'%s' evaluated to '%s', expected '%s'" % (script, actual, expected))

    def test_function_registry_item(self):
        def somefunc():
            return 'x'

        item = FunctionRegistryItem(somefunc, True, Bound(0, None), 'doc', signature='$somefunc()')
        self.assertEqual(item.function, somefunc)
        self.assertEqual(item.eval_args, True)
        self.assertEqual(item.argcount, Bound(0, None))
        self.assertEqual(item.signature, '$somefunc()')
        self.assertEqual(item.documentation, 'doc')

        regex = (
            r'^'
            + re.escape(r'FunctionRegistryItem(<function ')
            + r'[^ ]+'
            + re.escape(r'.somefunc at ')
            + r'[^>]+'
            + re.escape(r'>, True, Bound(lower=0, upper=None), $somefunc(), """doc""", None, None)')
            + r'$'
        )

        self.assertRegex(repr(item), regex)

    def test_script_unicode_char(self):
        self.assertScriptResultEquals("\\u6e56", "湖")
        self.assertScriptResultEquals("foo\\u6e56bar", "foo湖bar")
        self.assertScriptResultEquals("\\uFFFF", "\uffff")

    def test_script_unicode_char_eof(self):
        areg = r"^\d+:\d+: Unexpected end of script"
        with self.assertRaisesRegex(ScriptEndOfFile, areg):
            self.parser.eval("\\u")
        with self.assertRaisesRegex(ScriptEndOfFile, areg):
            self.parser.eval("\\uaff")

    def test_script_unicode_char_err(self):
        areg = r"^\d+:\d+: Invalid unicode character '\\ufffg'"
        with self.assertRaisesRegex(ScriptUnicodeError, areg):
            self.parser.eval("\\ufffg")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_default(self):
        # test default decorator and default prefix
        @script_function()
        def func_somefunc(parser):
            return "x"

        self.assertScriptResultEquals("$somefunc()", "x")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_no_prefix(self):
        # function without prefix
        @script_function()
        def somefunc(parser):
            return "x"

        self.assertScriptResultEquals("$somefunc()", "x")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_arg(self):
        # function with argument
        @script_function()
        def somefunc(parser, arg):
            return arg

        @script_function()
        def title(parser, arg):
            return arg.upper()

        self.assertScriptResultEquals("$somefunc($title(x))", "X")
        areg = r"^\d+:\d+:\$somefunc: Wrong number of arguments for \$somefunc: Expected exactly 1"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$somefunc()")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_argcount(self):
        # ignore argument count
        @script_function(check_argcount=False)
        def somefunc(parser, *arg):
            return str(len(arg))

        self.assertScriptResultEquals("$somefunc(a,b,c)", "3")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_altname(self):
        # alternative name
        @script_function(name="otherfunc")
        def somefunc4(parser):
            return "x"

        self.assertScriptResultEquals("$otherfunc()", "x")
        areg = r"^\d+:\d+:\$somefunc: Unknown function '\$somefunc'"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$somefunc()")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_altprefix(self):
        # alternative prefix
        @script_function(prefix='theprefix_')
        def theprefix_somefunc(parser):
            return "x"

        self.assertScriptResultEquals("$somefunc()", "x")

    @patch('picard.extension_points.script_functions.ext_point_script_functions', ExtensionPoint(label='test_script'))
    def test_script_function_decorator_eval_args(self):
        # disable argument evaluation
        @script_function(eval_args=False)
        def somefunc(parser, arg):
            return arg.eval(parser)

        @script_function()
        def title(parser, arg):
            return arg.upper()

        self.assertScriptResultEquals("$somefunc($title(x))", "X")

    def _assert_function_signature(self, expected_signature, name, function):
        argspec = getfullargspec(function)
        self.assertEqual(expected_signature, generate_function_signature('my_func', argspec))

    def test_generate_function_signature(self):
        self._assert_function_signature('$my_func()', 'my_func', lambda: None)
        self._assert_function_signature('$my_func()', 'my_func', lambda p: None)
        self._assert_function_signature('$my_func(foo)', 'my_func', lambda p, foo: None)
        self._assert_function_signature('$my_func([foo])', 'my_func', lambda p, foo=None: None)
        self._assert_function_signature('$my_func([foo=a])', 'my_func', lambda p, foo="a": None)
        self._assert_function_signature('$my_func(foo,bar)', 'my_func', lambda p, foo, bar: None)
        self._assert_function_signature('$my_func(foo[,bar])', 'my_func', lambda p, foo, bar=None: None)
        self._assert_function_signature('$my_func(foo[,bar=a])', 'my_func', lambda p, foo, bar="a": None)
        self._assert_function_signature(
            '$my_func(foo[,bar=a[,baz]])',
            'my_func',
            lambda p, foo, bar="a", baz=None: None,
        )
        self._assert_function_signature('$my_func(…)', 'my_func', lambda p, *args: None)
        self._assert_function_signature('$my_func(foo,…)', 'my_func', lambda p, foo, *args: None)
        self._assert_function_signature('$my_func(foo[,bar,…])', 'my_func', lambda p, foo, bar=None, *args: None)

    def test_unknown_function(self):
        areg = r"^\d+:\d+:\$unknownfunction: Unknown function '\$unknownfunction'"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$unknownfunction()")

    def test_noname_function(self):
        areg = r"^\d+:\d+:\$: Unknown function '\$'"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$()")

    def test_unexpected_end_of_script(self):
        areg = r"^\d+:\d+: Unexpected end of script"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$noop(")
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$")

    def test_unexpected_character(self):
        areg = r"^\d+:\d+: Unexpected character '\^'"
        with self.assertRaisesRegex(ScriptError, areg):
            self.parser.eval("$^noop()")

    def test_scriptfunction_unknown(self):
        parser = ScriptParser()
        parser.parse('')
        areg = r"^\d+:\d+:\$x: Unknown function '\$x'"
        with self.assertRaisesRegex(ScriptError, areg):
            ScriptFunction('x', '', parser)
        areg = r"^\d+:\d+:\$noop: Unknown function '\$noop'"
        with self.assertRaisesRegex(ScriptError, areg):
            f = ScriptFunction('noop', '', parser)
            del parser.functions['noop']
            f.eval(parser)

    def test_cmd_noop(self):
        self.assertScriptResultEquals("$noop()", "")
        self.assertScriptResultEquals("$noop(abcdefg)", "")

    @subtest_cases(
        "expression,expected",
        [
            ("$left(abcd,2)", "ab"),
            ("$left(abcd,0)", ""),
            ("$left(abcd,4)", "abcd"),
            ("$left(abcd,10)", "abcd"),
            ("$left(abcd,-1)", "abc"),
            ("$left(abcd,-10)", ""),
            ("$left(abcd,x)", ""),
            ("$left(abcd,)", ""),
            ("$left(,2)", ""),
        ],
    )
    def test_cmd_left(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            ("$right(abcd,2)", "cd"),
            ("$right(abcd,0)", ""),
            ("$right(abcd,4)", "abcd"),
            ("$right(abcd,10)", "abcd"),
            ("$right(abcd,-1)", "bcd"),
            ("$right(abcd,-10)", ""),
            ("$right(abcd,x)", ""),
            ("$right(abcd,)", ""),
            ("$right(,2)", ""),
        ],
    )
    def test_cmd_right(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "length",
        [(length,) for length in ("-10", "-5", "-4", "-1", "0", "1", "2", "4", "5", "10", "x", "")],
    )
    def test_cmd_left_right_are_symmetric(self, length):
        # $right() works on the end of the text like $left() works on the start of it
        text = "abcd"
        left = self.parser.eval(f"$left({text},{length})")
        right_of_reversed = self.parser.eval(f"$right($reverse({text}),{length})")
        self.assertEqual(right_of_reversed[::-1], left)

    def test_cmd_set(self):
        context = Metadata()
        self.assertScriptResultEquals("$set(test,aaa)%test%", "aaa", context)
        self.assertEqual(context['test'], 'aaa')

    def test_cmd_set_empty(self):
        self.assertScriptResultEquals("$set(test,)%test%", "")

    def test_cmd_set_multi_valued(self):
        context = Metadata()
        context["source"] = ["multi", "valued"]
        self.parser.eval("$set(test,%source%)", context)
        self.assertEqual(context.getall("test"), ["multi; valued"])  # list has only a single value

    def test_cmd_setmulti_multi_valued(self):
        context = Metadata()
        context["source"] = ["multi", "valued"]
        self.assertEqual("", self.parser.eval("$setmulti(test,%source%)", context))  # no return value
        self.assertEqual(context.getall("source"), context.getall("test"))

    def test_cmd_setmulti_multi_valued_wth_spaces(self):
        context = Metadata()
        context["source"] = ["multi, multi", "valued, multi"]
        self.assertEqual("", self.parser.eval("$setmulti(test,%source%)", context))  # no return value
        self.assertEqual(context.getall("source"), context.getall("test"))

    def test_cmd_setmulti_not_multi_valued(self):
        context = Metadata()
        context["source"] = "multi, multi"
        self.assertEqual("", self.parser.eval("$setmulti(test,%source%)", context))  # no return value
        self.assertEqual(context.getall("source"), context.getall("test"))

    def test_cmd_setmulti_will_keep_empty_items(self):
        context = Metadata()
        context["source"] = ["", "multi", ""]
        self.assertEqual("", self.parser.eval("$setmulti(test,%source%)", context))  # no return value
        self.assertEqual(["", "multi", ""], context.getall("test"))

    def test_cmd_setmulti_custom_splitter_string(self):
        context = Metadata()
        self.assertEqual("", self.parser.eval("$setmulti(test,multi##valued##test##,##)", context))  # no return value
        self.assertEqual(["multi", "valued", "test", ""], context.getall("test"))

    def test_cmd_setmulti_empty_splitter_does_nothing(self):
        context = Metadata()
        self.assertEqual("", self.parser.eval("$setmulti(test,multi; valued,)", context))  # no return value
        self.assertEqual(["multi; valued"], context.getall("test"))

    def test_cmd_get(self):
        context = Metadata()
        context["test"] = "aaa"
        self.assertScriptResultEquals("$get(test)", "aaa", context)
        context["test2"] = ["multi", "valued"]
        self.assertScriptResultEquals("$get(test2)", "multi; valued", context)

    @subtest_cases(
        "expression,expected",
        [
            ("$num(3,3)", "003"),
            ("$num(03,3)", "003"),
            ("$num(123,2)", "123"),
            ("$num(123,a)", ""),
            ("$num(a,2)", "00"),
            ("$num(123,-1)", "123"),
            ("$num(123,35)", "00000000000000000123"),
            # non-integer number is handled as 0, negative number keeps its sign
            ("$num(1.5,3)", "000"),
            ("$num(-5,3)", "-05"),
            # empty length is invalid
            ("$num(5,)", ""),
        ],
    )
    def test_cmd_num(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_trim(self):
        self.assertScriptResultEquals("$trim( \\t test \\n )", "test")
        self.assertScriptResultEquals("$trim(test,t)", "es")
        self.assertScriptResultEquals("$trim(test,ts)", "e")

    @subtest_cases(
        "expression,expected",
        [
            # $if
            ("$if(1,a,b)", "a"),
            ("$if(,a,b)", "b"),
            # $if2
            ("$if2(,a,b)", "a"),
            ("$if2($noop(),b)", "b"),
            ("$if2()", ""),
            ("$if2(,)", ""),
        ],
    )
    def test_conditional_functions(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            # $add
            ("$add(1,2)", "3"),
            ("$add(1,2,3)", "6"),
            ("$add(a,2)", ""),
            ("$add(2,a)", ""),
            # $sub
            ("$sub(1,2)", "-1"),
            ("$sub(2,1)", "1"),
            ("$sub(4,2,1)", "1"),
            ("$sub(a,2)", ""),
            ("$sub(2,a)", ""),
            # $mul
            ("$mul(9,3)", "27"),
            ("$mul(10,3)", "30"),
            ("$mul(2,5,3)", "30"),
            ("$mul(2,a)", ""),
            ("$mul(2,5,a)", ""),
            # $div
            ("$div(9,3)", "3"),
            ("$div(10,3)", "3"),
            ("$div(30,3,3)", "3"),
            ("$div(-7,2)", "-4"),
            ("$div(30,0)", ""),
            ("$div(30,a)", ""),
            # $mod
            ("$mod(9,3)", "0"),
            ("$mod(10,3)", "1"),
            ("$mod(10,6,3)", "1"),
            ("$mod(a,3)", ""),
            ("$mod(10,a)", ""),
            ("$mod(10,0)", ""),
        ],
    )
    def test_arithmetic_functions(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            (expression.format(char=char), expected)
            for char in ("\u200b", "\ufeff", "\u200e", "\u200f", "\u200d", "\u2060", "\u00ad", "\u2066")
            for expression, expected in (
                ("$add({char}5,3{char})", "8"),
                ("$num({char}5,3)", "005"),
                ("$lt({char}5,10)", "1"),
                ("$gt(10{char},9)", "1"),
                ("$min(auto,{char}5,10)", "5"),
                ("$max(auto,10{char},9)", "10"),
            )
        ],
    )
    def test_number_functions_ignore_invisible_chars(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            # $or
            ("$or(,)", ""),
            ("$or(,,)", ""),
            ("$or(,q)", "1"),
            ("$or(q,)", "1"),
            ("$or(q,q)", "1"),
            ("$or(q,,)", "1"),
            # $and
            ("$and(,)", ""),
            ("$and(,q)", ""),
            ("$and(q,)", ""),
            ("$and(q,q,)", ""),
            ("$and(q,q)", "1"),
            ("$and(q,q,q)", "1"),
            # $not
            ("$not($noop())", "1"),
            ("$not(q)", ""),
            # $eq
            ("$eq(,)", "1"),
            ("$eq(,$noop())", "1"),
            ("$eq(,q)", ""),
            ("$eq(q,q)", "1"),
            ("$eq(q,)", ""),
            # $ne
            ("$ne(,)", ""),
            ("$ne(,$noop())", ""),
            ("$ne(,q)", "1"),
            ("$ne(q,q)", ""),
            ("$ne(q,)", "1"),
        ],
    )
    def test_logic_functions(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_lower(self):
        self.assertScriptResultEquals("$lower(AbeCeDA)", "abeceda")

    def test_cmd_upper(self):
        self.assertScriptResultEquals("$upper(AbeCeDA)", "ABECEDA")

    @subtest_cases(
        "expression,expected",
        [
            ("$pad(abc de,10,-)", "----abc de"),
            ("$pad(abc de,e,-)", ""),
            ("$pad(abc de,6,-)", "abc de"),
            ("$pad(abc de,3,-)", "abc de"),
            ("$pad(abc de,0,-)", "abc de"),
            ("$pad(abc de,-3,-)", "abc de"),
            ("$pad(,3,0)", "000"),
            ("$pad(abc,5,)", "abc"),
            ("$pad(abc,6,xy)", "xyxyxyabc"),
            ("$pad(abc,6,xy,)", "xyxyxyabc"),
            ("$pad(abc,6,xy,x)", "xyxyxyabc"),
            ("$pad(abc,6,xy,-)", "xyabc"),
            ("$pad(abc,7,xy,-)", "xyxyabc"),
            ("$pad(abc,6,xy,+)", "xyxyabc"),
            ("$pad(abc,7,xy,+)", "xyxyabc"),
            ("$pad(abc,6,xy,=)", "xyxabc"),
            ("$pad(abc,7,xy,=)", "xyxyabc"),
            ("$pad(abcdef,3,xy,=)", "abcdef"),
            ("$pad(abc,0,xy,-)", "abc"),
            ("$pad(abc,5,,-)", "abc"),
            ("$pad(abc,x,xy,-)", ""),
        ],
    )
    def test_cmd_pad(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_pad_length_is_capped(self):
        # Huge lengths (e.g. coming from bad tag data) must not exhaust memory
        self.assertScriptResultEquals("$pad(a,1000,-)", "-" * 999 + "a")
        self.assertScriptResultEquals("$pad(a,1001,-)", "-" * 999 + "a")
        self.assertScriptResultEquals("$pad(a,999999999999,-)", "-" * 999 + "a")
        self.assertScriptResultEquals("$pad(,999999999999,-)", "-" * 1000)
        self.assertScriptResultEquals("$pad(a,999999999999,xy,=)", "xy" * 499 + "xa")

    def test_cmd_replace(self):
        self.assertScriptResultEquals("$replace(abc ab abd a,ab,test)", "testc test testd a")

    def test_cmd_replacemulti(self):
        context = Metadata()
        context["genre"] = ["Electronic", "Idm", "Techno"]
        self.assertScriptResultEquals("$replacemulti(%genre%,Idm,IDM)", "Electronic; IDM; Techno", context)
        # The source variable is not modified
        self.assertScriptResultEquals("%genre%", "Electronic; Idm; Techno", context)

        context["genre"] = ["Electronic", "Jungle", "Bardcore"]
        self.assertScriptResultEquals(
            "$replacemulti(%genre%,Bardcore,Hardcore)", "Electronic; Jungle; Hardcore", context
        )

        context["test"] = ["One", "Two", "Three"]
        self.assertScriptResultEquals("$replacemulti(%test%,Two,)", "One; ; Three", context)

        context["test"] = ["One", "Two", "Three"]
        self.assertScriptResultEquals("$replacemulti(%test%,Four,Five)", "One; Two; Three", context)

        context["test"] = ["Four", "Five", "Six"]
        self.assertScriptResultEquals("$replacemulti(%test%,Five,)", "Four; ; Six", context)

        context['test'] = ['a', '', 'c', 'd']
        self.assertScriptResultEquals("$replacemulti(%test%,c,C)", "a; ; C; d", context)

        self.assertScriptResultEquals("$replacemulti(a; b,,,)", "a; b")
        self.assertScriptResultEquals("$setmulti(foo,a; b)$replacemulti(%foo%,,,)", "a; b")

    def test_cmd_strip(self):
        self.assertScriptResultEquals("$strip(  \t abc  de \n f  )", "abc de f")

    def test_cmd_rreplace(self):
        self.assertScriptResultEquals(r'''$rreplace(test \(disc 1\),\\s\\\(disc \\d+\\\),)''', "test")
        self.assertScriptResultEquals(r'''$rreplace(test,[t,)''', "test")

    @subtest_cases(
        "expression,expected",
        [
            (r"$rsearch(test \(disc 1\),\\\(disc \(\\d+\)\\\))", "1"),
            (r"$rsearch(test \(disc 1\),\\\(disc \\d+\\\))", "(disc 1)"),
            (r"$rsearch(test,x)", ""),
            (r'''$rsearch(test,[t)''', ""),
            (r'$rsearch(foo,foo|\(bar\))', "foo"),
            (r'$rsearch(quux,foo|\(bar\)|\(baz\)|quux)', "quux"),
            (r'$rsearch(foobar,foo\(?:\(baz\)|\(bar\)\))', "bar"),
            (r'$rsearch(test \(disc 1\),\(?:\(?P<name>.+\)\\s+\)?\\\(disc \(?P<disc>\\d+\)\\\), disc)', "1"),
            (r'$rsearch(test \(disc 1\),\(?:\(?P<name>.+\)\\s+\)?\\\(disc \(?P<disc>\\d+\)\\\), name)', "test"),
            (r'$rsearch(\(disc 1\),\(?:\(?P<name>.+\)\\s+\)?\\\(disc \(?P<disc>\\d+\)\\\))', "1"),
            (r'$rsearch(\(disc 1\),\(?:\(?P<name>.+\)\\s+\)?\\\(disc \(?P<disc>\\d+\)\\\), name)', ""),
            # a group which does not exist gives an empty string
            (r"$rsearch(test \(disc 1\),\\\(disc \(\\d+\)\\\),2)", ""),
            (r"$rsearch(test \(disc 1\),\\\(disc \(\\d+\)\\\),nope)", ""),
        ],
    )
    def test_cmd_rsearch(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_arguments(self):
        self.assertTrue(self.parser.eval(r"$set(bleh,$rsearch(test \(disc 1\),\\\(disc \(\\d+\)\\\)))) $set(wer,1)"))

    def _assert_arg_count_errors(self, func, expected, scripts):
        """Check that ``func`` rejects each script with a wrong-argument-count error.

        ``expected`` is the count phrase used in the message, e.g. 'exactly 2' or
        'between 2 and 3'. Each script is checked as its own subtest.
        """
        areg = rf"^\d+:\d+:\${func}: Wrong number of arguments for \${func}: Expected {expected}, "
        for script in scripts:
            with self.subTest(script=script):
                with self.assertRaisesRegex(ScriptError, areg):
                    self.parser.eval(script)

    def _assert_comparison_arg_count_errors(self, func):
        """Check that comparison function ``func`` rejects wrong argument counts."""
        self._assert_arg_count_errors(func, 'between 2 and 3', (f"${func}()", f"${func}(1)", f"${func}(foo,bar,text,)"))

    @subtest_cases(
        "expression,expected",
        [
            # Default processing
            ("$gt(10,4)", "1"),
            ("$gt(6,6)", ""),
            ("$gt(6,7)", ""),
            ("$gt(6.5,4)", "1"),
            ("$gt(6.5,4.5)", "1"),
            ("$gt(6.5,6.5)", ""),
            ("$gt(a,b)", ""),
            ("$gt(b,a)", "1"),
            ("$gt(a,6)", "1"),
            ("$gt(a,6.5)", "1"),
            ("$gt(6,a)", ""),
            ("$gt(6.5,a)", ""),
            # "int" processing
            ("$gt(10,4,int)", "1"),
            ("$gt(6,4,int)", "1"),
            ("$gt(6.5,4,int)", ""),
            ("$gt(6,7,int)", ""),
            ("$gt(6,6,int)", ""),
            ("$gt(a,b,int)", ""),
            # "float" processing
            ("$gt(1.2,1,float)", "1"),
            ("$gt(1.2,1.1,float)", "1"),
            ("$gt(1.2,1.3,float)", ""),
            ("$gt(1.2,1.2,float)", ""),
            ("$gt(a,b,float)", ""),
            # Date type arguments with "text" processing
            ("$gt(2020-01-01,2020-01-02,text)", ""),
            ("$gt(2020-01-02,2020-01-01,text)", "1"),
            ("$gt(2020-01-01,2020-02,text)", ""),
            ("$gt(2020-02,2020-01-01,text)", "1"),
            ("$gt(2020-01-01,2020-01-01,text)", ""),
            # Text type arguments with "text" processing
            ("$gt(abc,abcd,text)", ""),
            ("$gt(abcd,abc,text)", "1"),
            ("$gt(abc,ac,text)", ""),
            ("$gt(ac,abc,text)", "1"),
            ("$gt(abc,abc,text)", ""),
            # Empty arguments (default processing)
            ("$gt(,1)", ""),
            ("$gt(1,)", "1"),
            ("$gt(,)", ""),
            # Empty arguments ("int" processing)
            ("$gt(,1,int)", ""),
            ("$gt(1,,int)", ""),
            ("$gt(,,int)", ""),
            # Empty arguments ("float" processing)
            ("$gt(,1.1,float)", ""),
            ("$gt(1.1,,float)", ""),
            ("$gt(,,float)", ""),
            # Empty arguments ("text" processing)
            ("$gt(,a,text)", ""),
            ("$gt(a,,text)", "1"),
            ("$gt(,,text)", ""),
            # Case sensitive arguments ("text" processing)
            ("$gt(A,a,text)", ""),
            ("$gt(a,A,text)", "1"),
            # Case insensitive arguments ("nocase" processing)
            ("$gt(a,B,nocase)", ""),
            ("$gt(A,b,nocase)", ""),
            ("$gt(B,a,nocase)", "1"),
            ("$gt(b,A,nocase)", "1"),
            # Unknown processing type
            ("$gt(2,1,unknown)", ""),
        ],
    )
    def test_cmd_gt(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            # Default processing
            ("$gte(10,9)", "1"),
            ("$gte(10,10)", "1"),
            ("$gte(10,11)", ""),
            ("$gte(10.1,10)", "1"),
            ("$gte(10.1,10.1)", "1"),
            ("$gte(10.1,10.2)", ""),
            ("$gte(a,b)", ""),
            ("$gte(b,a)", "1"),
            ("$gte(a,a)", "1"),
            ("$gte(a,6)", "1"),
            ("$gte(a,6.5)", "1"),
            ("$gte(6,a)", ""),
            ("$gte(6.5,a)", ""),
            # "int" processing
            ("$gte(10,10.1,int)", ""),
            ("$gte(10,10,int)", "1"),
            ("$gte(10,4,int)", "1"),
            ("$gte(6,4,int)", "1"),
            ("$gte(6,7,int)", ""),
            ("$gte(a,b,int)", ""),
            # "float" processing
            ("$gte(10.2,10.1,float)", "1"),
            ("$gte(10.2,10.2,float)", "1"),
            ("$gte(6,4,float)", "1"),
            ("$gte(10,10.1,float)", ""),
            ("$gte(10.2,10.3,float)", ""),
            ("$gte(6,7,float)", ""),
            ("$gte(a,b,float)", ""),
            # Date type arguments ("text" processing)
            ("$gte(2020-01-01,2020-01-02,text)", ""),
            ("$gte(2020-01-02,2020-01-01,text)", "1"),
            ("$gte(2020-01-01,2020-02,text)", ""),
            ("$gte(2020-02,2020-01-01,text)", "1"),
            ("$gte(2020-01-01,2020-01-01,text)", "1"),
            # Text type arguments ("text" processing)
            ("$gte(abc,abcd,text)", ""),
            ("$gte(abcd,abc,text)", "1"),
            ("$gte(abc,ac,text)", ""),
            ("$gte(ac,abc,text)", "1"),
            ("$gte(abc,abc,text)", "1"),
            # Empty arguments (default processing)
            ("$gte(,1)", ""),
            ("$gte(1,)", "1"),
            ("$gte(,)", "1"),
            # Empty arguments ("int" processing)
            ("$gte(,1,int)", ""),
            ("$gte(1,,int)", ""),
            ("$gte(,,int)", ""),
            # Empty arguments ("float" processing)
            ("$gte(,1,float)", ""),
            ("$gte(1,,float)", ""),
            ("$gte(,,float)", ""),
            # Empty arguments ("text" processing)
            ("$gte(,a,text)", ""),
            ("$gte(a,,text)", "1"),
            ("$gte(,,text)", "1"),
            # Case sensitive arguments ("text" processing)
            ("$gte(A,a,text)", ""),
            ("$gte(a,A,text)", "1"),
            # Case insensitive arguments ("nocase" processing)
            ("$gte(a,B,nocase)", ""),
            ("$gte(A,b,nocase)", ""),
            ("$gte(B,a,nocase)", "1"),
            ("$gte(b,A,nocase)", "1"),
            ("$gte(a,A,nocase)", "1"),
            ("$gte(A,a,nocase)", "1"),
            # Unknown processing type
            ("$gte(2,1,unknown)", ""),
        ],
    )
    def test_cmd_gte(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            # Default processing
            ("$lt(10,4)", ""),
            ("$lt(6,6)", ""),
            ("$lt(6,7)", "1"),
            ("$lt(6.5,4)", ""),
            ("$lt(6.5,4.5)", ""),
            ("$lt(6.5,6.5)", ""),
            ("$lt(6.5,6.6)", "1"),
            ("$lt(a,b)", "1"),
            ("$lt(b,a)", ""),
            ("$lt(a,6)", ""),
            ("$lt(a,6.5)", ""),
            ("$lt(6,a)", "1"),
            ("$lt(6.5,a)", "1"),
            # "int" processing
            ("$lt(4,6,int)", "1"),
            ("$lt(4,6.1,int)", ""),
            ("$lt(4,3,int)", ""),
            ("$lt(4,4.1,int)", ""),
            ("$lt(4.1,4.2,int)", ""),
            ("$lt(4,4,int)", ""),
            ("$lt(a,b,int)", ""),
            # "float" processing
            ("$lt(4,4.1,float)", "1"),
            ("$lt(4.1,4.2,float)", "1"),
            ("$lt(4,6,float)", "1"),
            ("$lt(4.2,4.1,float)", ""),
            ("$lt(4.1,4.1,float)", ""),
            ("$lt(a,b,float)", ""),
            # Date type arguments ("text" processing)
            ("$lt(2020-01-01,2020-01-02,text)", "1"),
            ("$lt(2020-01-02,2020-01-01,text)", ""),
            ("$lt(2020-01-01,2020-02,text)", "1"),
            ("$lt(2020-02,2020-01-01,text)", ""),
            ("$lt(2020-01-01,2020-01-01,text)", ""),
            # Text type arguments ("text" processing)
            ("$lt(abc,abcd,text)", "1"),
            ("$lt(abcd,abc,text)", ""),
            ("$lt(abc,ac,text)", "1"),
            ("$lt(ac,abc,text)", ""),
            ("$lt(abc,abc,text)", ""),
            # Empty arguments (default processing)
            ("$lt(,1)", "1"),
            ("$lt(1,)", ""),
            ("$lt(,)", ""),
            # Empty arguments ("int" processing)
            ("$lt(,1,int)", ""),
            ("$lt(1,,int)", ""),
            ("$lt(,,int)", ""),
            # Empty arguments ("float" processing)
            ("$lt(,1,float)", ""),
            ("$lt(1,,float)", ""),
            ("$lt(,,float)", ""),
            # Empty arguments ("text" processing)
            ("$lt(,a,text)", "1"),
            ("$lt(a,,text)", ""),
            ("$lt(,,text)", ""),
            # Case sensitive arguments ("text" processing)
            ("$lt(A,a,text)", "1"),
            ("$lt(a,A,text)", ""),
            # Case insensitive arguments ("nocase" processing)
            ("$lt(a,B,nocase)", "1"),
            ("$lt(A,b,nocase)", "1"),
            ("$lt(B,a,nocase)", ""),
            ("$lt(b,A,nocase)", ""),
            # Unknown processing type
            ("$lt(1,2,unknown)", ""),
        ],
    )
    def test_cmd_lt(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            # Default processing
            ("$lte(10,4)", ""),
            ("$lte(6,6)", "1"),
            ("$lte(6,7)", "1"),
            ("$lte(6.5,4)", ""),
            ("$lte(6.5,4.5)", ""),
            ("$lte(6.5,6.5)", "1"),
            ("$lte(6.5,6.6)", "1"),
            ("$lte(a,b)", "1"),
            ("$lte(a,a)", "1"),
            ("$lte(b,a)", ""),
            ("$lte(a,6)", ""),
            ("$lte(a,6.5)", ""),
            ("$lte(6,a)", "1"),
            ("$lte(6.5,a)", "1"),
            # "int" processing
            ("$lte(10,10,int)", "1"),
            ("$lte(10.1,10.2,int)", ""),
            ("$lte(4,10,int)", "1"),
            ("$lte(4,3,int)", ""),
            ("$lte(a,b,int)", ""),
            # "float" processing
            ("$lte(10,10,float)", "1"),
            ("$lte(10.1,10.1,float)", "1"),
            ("$lte(10.1,10.2,float)", "1"),
            ("$lte(10.2,10.1,float)", ""),
            ("$lte(4,3,float)", ""),
            ("$lte(a,b,float)", ""),
            # Date type arguments ("text" processing)
            ("$lte(2020-01-01,2020-01-02,text)", "1"),
            ("$lte(2020-01-02,2020-01-01,text)", ""),
            ("$lte(2020-01-01,2020-02,text)", "1"),
            ("$lte(2020-02,2020-01-01,text)", ""),
            ("$lte(2020-01-01,2020-01-01,text)", "1"),
            # Text type arguments ("text" processing)
            ("$lte(abc,abcd,text)", "1"),
            ("$lte(abcd,abc,text)", ""),
            ("$lte(abc,ac,text)", "1"),
            ("$lte(ac,abc,text)", ""),
            ("$lte(abc,abc,text)", "1"),
            # Empty arguments (default processing)
            ("$lte(,1)", "1"),
            ("$lte(1,)", ""),
            ("$lte(,)", "1"),
            # Empty arguments ("int" processing)
            ("$lte(,1,int)", ""),
            ("$lte(1,,int)", ""),
            ("$lte(,,int)", ""),
            # Empty arguments ("float" processing)
            ("$lte(,1,float)", ""),
            ("$lte(1,,float)", ""),
            ("$lte(,,float)", ""),
            # Empty arguments ("text" processing)
            ("$lte(,a,text)", "1"),
            ("$lte(a,,text)", ""),
            ("$lte(,,text)", "1"),
            # Case sensitive arguments ("text" processing)
            ("$lte(A,a,text)", "1"),
            ("$lte(a,A,text)", ""),
            # Case insensitive arguments ("nocase" processing)
            ("$lte(a,B,nocase)", "1"),
            ("$lte(A,b,nocase)", "1"),
            ("$lte(B,a,nocase)", ""),
            ("$lte(b,A,nocase)", ""),
            ("$lte(a,A,nocase)", "1"),
            ("$lte(A,a,nocase)", "1"),
            # Unknown processing type
            ("$lte(1,2,unknown)", ""),
        ],
    )
    def test_cmd_lte(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases("func", ['gt', 'gte', 'lt', 'lte'])
    def test_cmd_comparison_arg_count_errors(self, func):
        self._assert_comparison_arg_count_errors(func)

    def test_cmd_len(self):
        self.assertScriptResultEquals("$len(abcdefg)", "7")
        self.assertScriptResultEquals("$len(0)", "1")
        self.assertScriptResultEquals("$len(%unknown%)", "0")
        self._assert_arg_count_errors('len', 'exactly 1', ("$len()", "$len(abc,def)"))

    @subtest_cases(
        "expression,expected",
        [
            ("$firstalphachar(abc)", "A"),
            ("$firstalphachar(Abc)", "A"),
            ("$firstalphachar(1abc)", "#"),
            ("$firstalphachar(...abc)", "#"),
            ("$firstalphachar(1abc,_)", "_"),
            ("$firstalphachar(...abc,_)", "_"),
            ("$firstalphachar(%unknown%)", "#"),
            ("$firstalphachar(,_)", "_"),
            ("$firstalphachar( abc)", "#"),
        ],
    )
    def test_cmd_firstalphachar(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_firstalphachar_arg_count(self):
        self._assert_arg_count_errors(
            'firstalphachar', 'between 1 and 2', ("$firstalphachar()", "$firstalphachar(abc,_,extra)")
        )

    @subtest_cases(
        "expression,expected",
        [
            ("$initials(Abc def Ghi)", "AdG"),
            ("$initials(Abc #def Ghi)", "AG"),
            ("$initials(Abc 1def Ghi)", "AG"),
            ("$initials(Abc)", "A"),
            ("$initials(%unknown%)", ""),
            ("$initials(  a  b)", "ab"),
            ("$initials(Some album volume 20)", "Sav"),
            ("$initials(Some album volume 20,)", "Sav"),
            ("$initials(Some album volume 20,1)", "Sav20"),
            ("$initials(Some album volume 20,0)", "Sav20"),
            ("$initials(This is a 123 test,1)", "Tia123t"),
            ("$initials(Abc 1def Ghi,1)", "AG"),
            ("$initials(Abc #def 42 Ghi,1)", "A42G"),
            ("$initials(  a  42  b,1)", "a42b"),
        ],
    )
    def test_cmd_initials(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_initials_arg_count(self):
        self._assert_arg_count_errors('initials', 'between 1 and 2', ("$initials()", "$initials(abc,1,extra)"))

    @subtest_cases(
        "expression,expected",
        [
            ("$firstwords(Once upon a time,3)", ""),
            ("$firstwords(Once upon a time,4)", "Once"),
            ("$firstwords(Abc Def Ghi,11)", "Abc Def Ghi"),
            ("$firstwords(Abc Def Ghi,12)", "Abc Def Ghi"),
            ("$firstwords(Abc Def Ghi,7)", "Abc Def"),
            ("$firstwords(Abc Def Ghi,8)", "Abc Def"),
            ("$firstwords(Abc Def Ghi,6)", "Abc"),
            ("$firstwords(Abc Def Ghi,0)", ""),
            ("$firstwords(Abc Def Ghi,NaN)", ""),
            ("$firstwords(Abc Def Ghi,)", ""),
            ("$firstwords(,5)", ""),
            # consecutive spaces between words don't leave trailing spaces
            ("$firstwords(Abc  Def,4)", "Abc"),
            ("$firstwords(Abc  Def,5)", "Abc"),
            ("$firstwords(Abc   Def Ghi,9)", "Abc   Def"),
            ("$firstwords(Abc Def Ghi,-2)", "Abc Def"),
            ("$firstwords(Abc Def Ghi,-4)", "Abc Def"),
            ("$firstwords(Abc Def Ghi,-5)", "Abc"),
            ("$firstwords(Abc Def Ghi,-50)", ""),
        ],
    )
    def test_cmd_firstwords(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            ("$startswith(abc,a)", "1"),
            ("$startswith(abc,abc)", "1"),
            ("$startswith(abc,)", "1"),
            ("$startswith(abc,b)", ""),
            ("$startswith(abc,Ab)", ""),
        ],
    )
    def test_cmd_startswith(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            ("$endswith(abc,c)", "1"),
            ("$endswith(abc,abc)", "1"),
            ("$endswith(abc,)", "1"),
            ("$endswith(abc,b)", ""),
            ("$endswith(abc,bC)", ""),
        ],
    )
    def test_cmd_endswith(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "expression,expected",
        [
            ("$truncate(abcdefg,0)", ""),
            ("$truncate(abcdefg,7)", "abcdefg"),
            ("$truncate(abcdefg,3)", "abc"),
            ("$truncate(abcdefg,10)", "abcdefg"),
            ("$truncate(abcdefg,)", "abcdefg"),
            ("$truncate(abcdefg,NaN)", "abcdefg"),
            ("$truncate(abcdefg,-1)", "abcdef"),
            ("$truncate(abcdefg,-10)", ""),
            ("$truncate(abc def,4)", "abc"),
            ("$truncate(abc   ,10)", "abc"),
        ],
    )
    def test_cmd_truncate(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_copy(self):
        context = Metadata()
        tagsToCopy = ["tag1", "tag2"]
        context["source"] = tagsToCopy
        context["target"] = ["will", "be", "overwritten"]
        self.parser.eval("$copy(target,source)", context)
        self.assertEqual(self.parser.context.getall("target"), tagsToCopy)

    def _eval_and_check_copymerge(self, context, expected):
        self.parser.eval("$copymerge(target,source)", context)
        self.assertEqual(self.parser.context.getall("target"), expected)

    def test_cmd_copymerge_notarget(self):
        context = Metadata()
        tagsToCopy = ["tag1", "tag2"]
        context["source"] = tagsToCopy
        self._eval_and_check_copymerge(context, tagsToCopy)

    def test_cmd_copymerge_nosource(self):
        context = Metadata()
        target = ["tag1", "tag2"]
        context["target"] = target
        self._eval_and_check_copymerge(context, target)

    def test_cmd_copymerge_removedupes(self):
        context = Metadata()
        context["target"] = ["tag1", "tag2", "tag1"]
        context["source"] = ["tag2", "tag3", "tag2"]
        self._eval_and_check_copymerge(context, ["tag1", "tag2", "tag3"])

    def test_cmd_copymerge_nonlist(self):
        context = Metadata()
        context["target"] = "targetval"
        context["source"] = "sourceval"
        self._eval_and_check_copymerge(context, ["targetval", "sourceval"])

    def test_cmd_copymerge_empty_keepdupes(self):
        context = Metadata()
        context["target"] = ["tag1", "tag2", "tag1"]
        context["source"] = ["tag2", "tag3", "tag2"]
        self.parser.eval("$copymerge(target,source,)", context)
        self.assertEqual(self.parser.context.getall("target"), ["tag1", "tag2", "tag3"])

    def test_cmd_copymerge_keepdupes(self):
        context = Metadata()
        context["target"] = ["tag1", "tag2", "tag1"]
        context["source"] = ["tag2", "tag3", "tag2"]
        self.parser.eval("$copymerge(target,source,keep)", context)
        self.assertEqual(self.parser.context.getall("target"), ["tag1", "tag2", "tag1", "tag2", "tag3", "tag2"])

    def test_cmd_copymerge_keepdupes_any_non_empty_value(self):
        # any non-empty value counts as set, including "0"
        for value in ("0", "keep"):
            with self.subTest(value=value):
                context = Metadata()
                context["target"] = ["tag1"]
                context["source"] = ["tag1"]
                self.parser.eval("$copymerge(target,source,%s)" % value, context)
                self.assertEqual(self.parser.context.getall("target"), ["tag1", "tag1"])

    def test_cmd_copymerge_nonlist_keepdupes(self):
        context = Metadata()
        context["target"] = "targetval"
        context["source"] = "targetval"
        self.parser.eval("$copymerge(target,source,keep)", context)
        self.assertEqual(self.parser.context.getall("target"), ["targetval", "targetval"])

    @subtest_cases(
        "expression,expected",
        [
            # $eq_any
            ("$eq_any(abc,def,ghi,jkl)", ""),
            ("$eq_any(abc,def,ghi,jkl,abc)", "1"),
            ("$eq_any(abc)", ""),
            # $ne_all
            ("$ne_all(abc,def,ghi,jkl)", "1"),
            ("$ne_all(abc,def,ghi,jkl,abc)", ""),
            ("$ne_all(abc)", "1"),
            # $eq_all
            ("$eq_all(abc,abc,abc,abc)", "1"),
            ("$eq_all(abc,abc,def,ghi)", ""),
            ("$eq_all(abc)", "1"),
            # $ne_any
            ("$ne_any(abc,abc,abc,abc)", ""),
            ("$ne_any(abc,abc,def,ghi)", "1"),
            ("$ne_any(abc)", ""),
        ],
    )
    def test_any_all_comparison_functions(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    @subtest_cases(
        "func",
        [
            'delprefix',
            'delprefix_lang',
            'swapprefix',
            'swapprefix_lang',
            'title',
            'title_lang',
            'eq_any',
            'eq_all',
            'ne_any',
            'ne_all',
        ],
    )
    def test_variadic_cmd_requires_first_argument(self, func):
        self._assert_arg_count_errors(func, 'at least 1', (f"${func}()",))

    @subtest_cases(
        "expression,expected",
        [
            ("$title(abc Def g)", "Abc Def G"),
            ("$title(Abc Def G)", "Abc Def G"),
            ("$title(abc def g)", "Abc Def G"),
            ("$title(#1abc 4def - g)", "#1abc 4def - G"),
            (r"$title(abcd \(efg hi jkl mno\))", "Abcd (Efg Hi Jkl Mno)"),
            ("$title(...abcd)", "...Abcd"),
            ("$title(a)", "A"),
            ("$title(’a)", "’a"),
            ("$title('a)", "'a"),
            ("$title(l'a)", "L'a"),
            ("$title(2'a)", "2'A"),
            # other characters are left unchanged
            ("$title(hELLO wORLD)", "HELLO WORLD"),
            (r"$title(%empty%)", ""),
            # optional lowercase word list
            ("$title(the lord of the rings,of,the)", "The Lord of the Rings"),
            ("$title(The Lord Of The Rings,of; the)", "The Lord of the Rings"),
            ("$title(in the end,in,the)", "In the End"),
            ("$title(the end of the,of,the)", "The End of The"),
            ("$title(voyage à paris,à)", "Voyage à Paris"),
            ("$title(voyage a paris,à)", "Voyage a Paris"),
            # escaped commas in literal text are not treated as extra parameters
            (r"$title(hello\, world of music)", "Hello, World Of Music"),
            (r"$title(hello\, world of music,of)", "Hello, World of Music"),
        ],
    )
    def test_cmd_title(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_title_with_commas_and_semicolon_lists(self):
        context = Metadata(
            {
                'string': 'the good, the bad, and the ugly',
                'words_str': 'on; the',
                'words_nospace': 'on;the',
                'words_multi': ['on', 'the'],
            }
        )
        self.assertScriptResultEquals("$title(%string%)", "The Good, The Bad, And The Ugly", context)
        self.assertScriptResultEquals("$title(%string%,and,the)", "The Good, the Bad, and the Ugly", context)
        self.assertScriptResultEquals("$title(THE CAT SAT ON THE HAT,%words_str%)", "THE CAT SAT on the HAT", context)
        self.assertScriptResultEquals(
            "$title(THE CAT SAT ON THE HAT,%words_nospace%)", "THE CAT SAT on the HAT", context
        )
        self.assertScriptResultEquals("$title(THE CAT SAT ON THE HAT,%words_multi%)", "THE CAT SAT on the HAT", context)

    @subtest_cases(
        "expression,context_data,ui_language,expected",
        [
            # Positive cases across all supported languages
            ("$title_lang(die man in die straat,afr)", {}, 'en', "Die Man in die Straat"),
            ("$title_lang(el senyor dels anells,cat)", {}, 'en', "El Senyor dels Anells"),
            ("$title_lang(manden på broen,dan)", {}, 'en', "Manden på Broen"),
            ("$title_lang(der herr der ringe,deu)", {}, 'en', "Der Herr der Ringe"),
            ("$title_lang(the lord of the rings,eng)", {}, 'en', "The Lord of the Rings"),
            ("$title_lang(le seigneur des anneaux,fra)", {}, 'en', "Le Seigneur des Anneaux"),
            ("$title_lang(o señor dos aneis,glg)", {}, 'en', "O Señor dos Aneis"),
            ("$title_lang(kenyér és bor,hun)", {}, 'en', "Kenyér és Bor"),
            ("$title_lang(il signore degli anelli,ita)", {}, 'en', "Il Signore degli Anelli"),
            (
                "$title_lang(storia dei viaggi nelle isole sullo stretto,ita)",
                {},
                'en',
                "Storia dei Viaggi nelle Isole sullo Stretto",
            ),
            ("$title_lang(de man van het huis,nld)", {}, 'en', "De Man van het Huis"),
            ("$title_lang(mannen på brua,nno)", {}, 'en', "Mannen på Brua"),
            ("$title_lang(mannen på broen,nob)", {}, 'en', "Mannen på Broen"),
            ("$title_lang(mannen på broen,nor)", {}, 'en', "Mannen på Broen"),
            ("$title_lang(o senhor dos anéis,por)", {}, 'en', "O Senhor dos Anéis"),
            ("$title_lang(el señor de los anillos,spa)", {}, 'en', "El Señor de los Anillos"),
            ("$title_lang(sagan om ringen,swe)", {}, 'en', "Sagan om Ringen"),
            # Accents omitted / NFD decomposed accents
            ("$title_lang(voyage à paris,fra)", {}, 'en', "Voyage à Paris"),
            ("$title_lang(voyage a paris,fra)", {}, 'en', "Voyage a Paris"),
            ("$title_lang(lied fur elise,deu)", {}, 'en', "Lied fur Elise"),
            ("$title_lang(lied fu\u0308r elise,deu)", {}, 'en', "Lied fu\u0308r Elise"),
            ("$title_lang(kenyér es bor,hun)", {}, 'en', "Kenyér es Bor"),
            # Locale codes and '_all'
            ("$title_lang(le seigneur des anneaux,fr_CA)", {}, 'en', "Le Seigneur des Anneaux"),
            ("$title_lang(voyage à paris of the year,_all)", {}, 'en', "Voyage à Paris of the Year"),
            # Punctuation segments and MusicBrainz English minor words
            ("$title_lang(live: the best of it,eng)", {}, 'en', "Live: The Best of It"),
            (
                "$title_lang(le seigneur des anneaux: la communauté,fra)",
                {},
                'en',
                "Le Seigneur des Anneaux: La Communauté",
            ),
            ("$title_lang(ライブ：the best of it,eng)", {}, 'en', "ライブ：The Best of It"),
            ("$title_lang(千本桜,jpn)", {}, 'en', "千本桜"),
            ("$title_lang(夜曲,zho)", {}, 'en', "夜曲"),
            ("$title_lang(a walk via the park,eng)", {}, 'en', "A Walk via the Park"),
            ("$title_lang(up and down yet still on,eng)", {}, 'en', "Up and Down Yet Still On"),
            # Hyphenated compounds keep each part capitalized
            ("$title_lang(the re-entry plan,eng)", {}, 'en', "The Re-Entry Plan"),
            ("$title_lang(the up-tempo song,eng)", {}, 'en', "The Up-Tempo Song"),
            ("$title_lang(a re-release of the hits,eng)", {}, 'en', "A Re-Release of the Hits"),
            ("$title_lang(the re\u2010entry plan,eng)", {}, 'en', "The Re\u2010Entry Plan"),
            ("$title_lang(the up\u2011tempo song,eng)", {}, 'en', "The Up\u2011Tempo Song"),
            ("$title_lang(Live at the Bowl,eng)", {}, 'en', "Live at the Bowl"),
            # Default uses %language% / %_releaselanguage% (NOT UI language), falling back to eng
            ("$title_lang(le seigneur des anneaux)", {}, 'fr', "Le Seigneur Des Anneaux"),
            ("$title_lang(le seigneur des anneaux)", {'language': 'fra'}, 'en', "Le Seigneur des Anneaux"),
            ("$title_lang(der herr der ringe)", {'~releaselanguage': 'DEU'}, 'en', "Der Herr der Ringe"),
            ("$title_lang(the lord of the rings)", {'language': 'jpn'}, 'fr', "The Lord of the Rings"),
            # Explicit _auto / _metadata keywords
            ("$title_lang(le seigneur des anneaux,_auto)", {}, 'fr', "Le Seigneur des Anneaux"),
            (
                "$title_lang(le seigneur des anneaux,_metadata,_auto)",
                {'language': 'eng'},
                'fr',
                "Le Seigneur des Anneaux",
            ),
            # Negative cases: non-minor words stay capitalized, explicit unsupported codes apply no rules
            ("$title_lang(der herr der ringe,eng)", {}, 'en', "Der Herr Der Ringe"),
            ("$title_lang(the lord of the rings,jpn)", {}, 'en', "The Lord Of The Rings"),
            ("$title_lang(born in the usa,xx)", {}, 'en', "Born In The Usa"),
            ("$title_lang(born in the usa,all)", {}, 'en', "Born In The Usa"),
            ("$title_lang(the quick brown fox,eng)", {}, 'en', "The Quick Brown Fox"),
        ],
    )
    def test_cmd_title_lang(self, expression, context_data, ui_language, expected):
        self.set_config_values({'ui_language': ui_language})
        context = Metadata(context_data)
        self.assertScriptResultEquals(expression, expected, context)

    @subtest_cases(
        "expression,expected",
        [
            # $swapprefix (100% backwards compatible)
            ("$swapprefix(A stitch in time)", "stitch in time, A"),
            ("$swapprefix(An Example)", "An Example"),
            ("$swapprefix(The quick brown fox)", "quick brown fox, The"),
            ("$swapprefix(How now brown cow)", "How now brown cow"),
            ("$swapprefix(When the red red robin)", "When the red red robin"),
            ("$swapprefix(A stitch in time,How,When,Who)", "A stitch in time"),
            ("$swapprefix(The quick brown fox,How,When,Who)", "The quick brown fox"),
            ("$swapprefix(How now brown cow,How,When,Who)", "now brown cow, How"),
            ("$swapprefix(When the red red robin,How,When,Who)", "the red red robin, When"),
            # prefixes are case-sensitive and must be followed by whitespace
            ("$swapprefix(the Beatles)", "the Beatles"),
            ("$swapprefix(Theatre)", "Theatre"),
            # leading and trailing whitespace is removed
            ("$swapprefix(  The Beatles  )", "Beatles, The"),
            # $delprefix
            ("$delprefix(A stitch in time)", "stitch in time"),
            ("$delprefix(An Example)", "An Example"),
            ("$delprefix(The quick brown fox)", "quick brown fox"),
            ("$delprefix(How now brown cow)", "How now brown cow"),
            ("$delprefix(When the red red robin)", "When the red red robin"),
            ("$delprefix(A stitch in time,How,When,Who)", "A stitch in time"),
            ("$delprefix(The quick brown fox,How,When,Who)", "The quick brown fox"),
            ("$delprefix(How now brown cow,How,When,Who)", "now brown cow"),
            ("$delprefix(When the red red robin,How,When,Who)", "the red red robin"),
            ("$delprefix(the Beatles)", "the Beatles"),
            ("$delprefix(Theatre)", "Theatre"),
            ("$delprefix(  The Beatles  )", "Beatles"),
        ],
    )
    def test_prefix_functions(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_prefix_functions_backwards_compatible_with_language_metadata(self):
        context = Metadata({'language': 'fra', '~releaselanguage': 'deu'})
        self.assertScriptResultEquals("$swapprefix(Le Monde)", "Le Monde", context)
        self.assertScriptResultEquals("$delprefix(Der Spiegel)", "Der Spiegel", context)
        self.assertScriptResultEquals("$swapprefix(L'amour,L')", "L'amour", context)

    @subtest_cases(
        "expression,context_data,ui_language,expected",
        [
            # Positive cases for every supported language (including straight and typographic apostrophes)
            ("$swapprefix_lang('n Man,afr)", {}, 'en', "Man, 'n"),
            ("$swapprefix_lang(’n Man,afr)", {}, 'en', "Man, ’n"),
            ("$swapprefix_lang(L'Home,cat)", {}, 'en', "Home, L'"),
            ("$swapprefix_lang(L’Home,cat)", {}, 'en', "Home, L’"),
            ("$swapprefix_lang(Den Lille,dan)", {}, 'en', "Lille, Den"),
            ("$swapprefix_lang(Der Spiegel,deu)", {}, 'en', "Spiegel, Der"),
            ("$swapprefix_lang(Ο Κόσμος,ell)", {}, 'en', "Κόσμος, Ο"),
            ("$swapprefix_lang(An Example,eng)", {}, 'en', "Example, An"),
            ("$swapprefix_lang(The Beatles,eng)", {}, 'en', "Beatles, The"),
            ("$swapprefix_lang(Le Monde,fra)", {}, 'en', "Monde, Le"),
            ("$swapprefix_lang(L'Étranger,fra)", {}, 'en', "Étranger, L'"),
            ("$swapprefix_lang(L’Étranger,fra)", {}, 'en', "Étranger, L’"),
            ("$swapprefix_lang(O Tempo,glg)", {}, 'en', "Tempo, O"),
            ("$swapprefix_lang(Az Élet,hun)", {}, 'en', "Élet, Az"),
            ("$swapprefix_lang(Gli Anni,ita)", {}, 'en', "Anni, Gli"),
            ("$swapprefix_lang(L’Isola,ita)", {}, 'en', "Isola, L’"),
            ("$swapprefix_lang(Un'altra Vita,ita)", {}, 'en', "altra Vita, Un'"),
            ("$swapprefix_lang(Un’altra Vita,ita)", {}, 'en', "altra Vita, Un’"),
            ("$swapprefix_lang(Het Huis,nld)", {}, 'en', "Huis, Het"),
            ("$swapprefix_lang(Dei Gamle,nno)", {}, 'en', "Gamle, Dei"),
            ("$swapprefix_lang(Det Beste,nob)", {}, 'en', "Beste, Det"),
            ("$swapprefix_lang(Ei Tid,nor)", {}, 'en', "Tid, Ei"),
            ("$swapprefix_lang(Os Dias,por)", {}, 'en', "Dias, Os"),
            ("$swapprefix_lang(Los Lobos,spa)", {}, 'en', "Lobos, Los"),
            ("$swapprefix_lang(Ett Liv,swe)", {}, 'en', "Liv, Ett"),
            ("$delprefix_lang(An Example,eng)", {}, 'en', "Example"),
            ("$delprefix_lang(L'amour,fra)", {}, 'en', "amour"),
            ("$delprefix_lang(L’amour,fra)", {}, 'en', "amour"),
            ("$delprefix_lang(Der Spiegel,deu)", {}, 'en', "Spiegel"),
            # NFD decomposed Unicode preserves original characters
            ("$swapprefix_lang(L'E\u0301tranger,fra)", {}, 'en', "E\u0301tranger, L'"),
            # Locale codes and '_all'
            ("$swapprefix_lang(Les Misérables, fr_CA )", {}, 'en', "Misérables, Les"),
            ("$swapprefix_lang(Der Spiegel,_all)", {}, 'en', "Spiegel, Der"),
            ("$delprefix_lang(Le Monde,_all)", {}, 'en', "Monde"),
            # Defaults use %language% / %_releaselanguage% (NOT UI language), falling back to eng
            ("$swapprefix_lang(O Brother Where Art Thou)", {'language': 'eng'}, 'pt_BR', "O Brother Where Art Thou"),
            ("$swapprefix_lang(Les Paul Trio)", {'language': 'eng'}, 'fr', "Les Paul Trio"),
            ("$swapprefix_lang(Die Hard)", {'language': 'eng'}, 'de', "Die Hard"),
            ("$swapprefix_lang(Le Monde)", {}, 'fr', "Le Monde"),
            ("$swapprefix_lang(The Beatles)", {'language': 'jpn'}, 'fr', "Beatles, The"),
            ("$swapprefix_lang(Der Spiegel)", {'language': 'deu'}, 'en', "Spiegel, Der"),
            ("$swapprefix_lang(Los Lobos)", {'~releaselanguage': 'SPA'}, 'en', "Lobos, Los"),
            ("$swapprefix_lang(Les Misérables,%language%)", {'language': ['eng', 'fra']}, 'en', "Misérables, Les"),
            # Explicit _auto and _metadata keywords
            ("$swapprefix_lang(Le Monde,_auto)", {}, 'fr', "Monde, Le"),
            ("$swapprefix_lang(Le Monde,_metadata,_auto)", {'language': 'eng'}, 'fr', "Monde, Le"),
            ("$swapprefix_lang(Der Spiegel,_metadata)", {'language': 'deu'}, 'en', "Spiegel, Der"),
            # Negative cases: non-matching words, wrong language, standalone apostrophe, lowercase, ISO 639-3 'all'
            ("$swapprefix_lang(Die Hard)", {}, 'en', "Die Hard"),
            ("$swapprefix_lang(Die Hard,eng)", {}, 'en', "Die Hard"),
            ("$swapprefix_lang(Der Spiegel,fra)", {}, 'en', "Der Spiegel"),
            ("$swapprefix_lang(Der Spiegel,all)", {}, 'en', "Der Spiegel"),
            ("$swapprefix_lang(The Beatles,fra)", {}, 'en', "The Beatles"),
            ("$swapprefix_lang(Theatre,eng)", {}, 'en', "Theatre"),
            ("$swapprefix_lang(the Beatles,eng)", {}, 'en', "the Beatles"),
            ("$swapprefix_lang(L',fra)", {}, 'en', "L'"),
            ("$swapprefix_lang(L’,fra)", {}, 'en', "L’"),
            ("$swapprefix_lang(L'\\, Something,fra)", {}, 'en', "L', Something"),
            ("$swapprefix_lang(%title%,fra)", {'title': "L', Something"}, 'en', "L', Something"),
            ("$swapprefix_lang(L'?,fra)", {}, 'en', "L'?"),
            ("$swapprefix_lang(%title%,fra)", {'title': "L'(live)"}, 'en', "L'(live)"),
            ("$swapprefix_lang(L’?,fra)", {}, 'en', "L’?"),
            ("$delprefix_lang(%title%,fra)", {'title': "L'(live)"}, 'en', "L'(live)"),
            ("$swapprefix_lang(À Paris,eng)", {}, 'en', "À Paris"),
            ("$swapprefix_lang(  Le Monde  ,xxx)", {}, 'en', "Le Monde"),
            ("$delprefix_lang(  Le Monde  ,jpn)", {}, 'en', "Le Monde"),
        ],
    )
    def test_prefix_lang_functions(self, expression, context_data, ui_language, expected):
        self.set_config_values({'ui_language': ui_language})
        context = Metadata(context_data)
        self.assertScriptResultEquals(expression, expected, context)

    def test_prefix_lang_auto_uses_system_locale_when_ui_language_empty(self):
        self.set_config_values({'ui_language': ''})
        with mock.patch('picard.script.functions.QLocale') as mock_qlocale:
            mock_qlocale.system.return_value.name.return_value = 'fr_FR'
            # Default without _auto does not depend on system locale
            self.assertScriptResultEquals("$swapprefix_lang(Le Monde)", "Le Monde", Metadata())
            # Explicit _auto reads system locale when ui_language is empty
            self.assertScriptResultEquals("$swapprefix_lang(Le Monde,_auto)", "Monde, Le", Metadata())
            self.assertScriptResultEquals(
                "$title_lang(le seigneur des anneaux,_auto)", "Le Seigneur des Anneaux", Metadata()
            )

    def test_lang_functions_commas_semicolons_and_all_combinations(self):
        self.set_config_values({'ui_language': 'en'})
        context = Metadata(
            {
                'string': 'The Good, The Bad',
                'title_comma': 'the good, the bad, and the ugly',
                'langs_str': 'fra; deu',
                'langs_nospace': 'fra;deu',
                'langs_multi': ['eng', 'fra'],
            }
        )
        # Strings containing commas must remain a single argument
        self.assertScriptResultEquals("$swapprefix_lang(%string%,eng)", "Good, The Bad, The", context)
        self.assertScriptResultEquals("$delprefix_lang(%string%,eng)", "Good, The Bad", context)
        self.assertScriptResultEquals("$title_lang(%title_comma%,eng)", "The Good, the Bad, and the Ugly", context)
        # Semicolon-separated string and multi-value metadata variables
        self.assertScriptResultEquals("$swapprefix_lang(Der Spiegel,%langs_str%)", "Spiegel, Der", context)
        self.assertScriptResultEquals("$delprefix_lang(Le Monde,%langs_nospace%)", "Monde", context)
        self.assertScriptResultEquals(
            "$title_lang(voyage à paris of the year,%langs_multi%)", "Voyage à Paris of the Year", context
        )
        self.assertScriptResultEquals(
            "$title_lang(THE CAT SAT ON THE HAT,%langs_multi%)", "THE CAT SAT on the HAT", context
        )
        # '_all' combined with other language codes resolves to all defined languages
        self.assertScriptResultEquals("$swapprefix_lang(Der Spiegel,_all,en,fr)", "Spiegel, Der", context)
        self.assertScriptResultEquals("$swapprefix_lang(Der Spiegel,en,fra,_all,deu,kli)", "Spiegel, Der", context)
        self.assertScriptResultEquals(
            "$title_lang(voyage à paris of the year,en,fra,_all,deu,kli)", "Voyage à Paris of the Year", context
        )

    def test_default_filenaming(self):
        context = Metadata()
        context['albumartist'] = 'albumartist'
        context['artist'] = 'artist'
        context['album'] = 'album'
        context['totaldiscs'] = 2
        context['discnumber'] = 1
        context['tracknumber'] = 8
        context['title'] = 'title'
        result = self.parser.eval(DEFAULT_FILE_NAMING_FORMAT, context)
        self.assertEqual(result, 'albumartist/\nalbum/\n1-08 title')
        context['~multiartist'] = '1'
        result = self.parser.eval(DEFAULT_FILE_NAMING_FORMAT, context)
        self.assertEqual(result, 'albumartist/\nalbum/\n1-08 artist - title')

    def test_default_NAT_filenaming(self):
        context = Metadata()
        context['artist'] = 'artist'
        context['album'] = '[standalone recordings]'
        context['title'] = 'title'
        result = self.parser.eval(DEFAULT_FILE_NAMING_FORMAT, context)
        self.assertEqual(result, 'artist/\n\ntitle')

    def test_cmd_with_not_arguments(self):
        def func_noargstest(parser):
            return ""

        register_script_function(func_noargstest, "noargstest")
        self.parser.eval("$noargstest()")

    def test_cmd_with_wrong_argcount_or(self):
        # $or() requires at least 2 arguments
        self._assert_arg_count_errors('or', 'at least 2', ('$or(0)',))

    def test_cmd_with_wrong_argcount_eq(self):
        # $eq() requires exactly 2 arguments
        self._assert_arg_count_errors('eq', 'exactly 2', ('$eq(0)', '$eq(0,0,0)'))

    def test_cmd_with_wrong_argcount_if(self):
        # $if() requires 2 or 3 arguments
        self._assert_arg_count_errors('if', 'between 2 and 3', ('$if(1)', '$if(1,a,b,c)'))

    def test_cmd_unset_simple(self):
        context = Metadata()
        context['title'] = 'Foo'
        context['album'] = 'Foo'
        context['artist'] = 'Foo'
        self.parser.eval("$unset(album)", context)
        self.assertNotIn('album', context)

    def test_cmd_unset_prefix(self):
        context = Metadata()
        context['title'] = 'Foo'
        context['~rating'] = '4'
        self.parser.eval("$unset(_rating)", context)
        self.assertNotIn('~rating', context)

    def test_cmd_unset_multi(self):
        context = Metadata()
        context['performer:foo'] = 'Foo'
        context['performer:bar'] = 'Foo'
        self.parser.eval("$unset(performer:*)", context)
        self.assertNotIn('performer:bar', context)
        self.assertNotIn('performer:foo', context)

    def test_cmd_unset(self):
        context = Metadata()
        context['title'] = 'Foo'
        self.parser.eval("$unset(title)", context)
        self.assertNotIn('title', context)
        self.assertNotIn('title', context.deleted_tags)

    def test_cmd_delete(self):
        context = Metadata()
        context['title'] = 'Foo'
        self.parser.eval("$delete(title)", context)
        self.assertNotIn('title', context)
        self.assertIn('title', context.deleted_tags)

    def test_cmd_inmulti(self):
        context = Metadata()

        # Test with single-value string
        context["foo"] = "First:A; Second:B; Third:C"
        # Tests with $in for comparison purposes
        self.assertScriptResultEquals("$in(%foo%,Second:B)", "1", context)
        self.assertScriptResultEquals("$in(%foo%,irst:A; Second:B; Thi)", "1", context)
        self.assertScriptResultEquals("$in(%foo%,First:A; Second:B; Third:C)", "1", context)
        # Base $inmulti tests
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,irst:A; Second:B; Thi)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C)", "1", context)
        # Test separator override but with existing separator - results should be same as base
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B,; )", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,irst:A; Second:B; Thi,; )", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C,; )", "1", context)
        # Test separator override
        self.assertScriptResultEquals("$inmulti(%foo%,First:A,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,Third:C,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,A; Second,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,B; Third,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,C,:)", "1", context)
        # Test no separator
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C,)", "1", context)

        # Test with multi-values
        context["foo"] = ["First:A", "Second:B", "Third:C"]
        # Tests with $in for comparison purposes
        self.assertScriptResultEquals("$in(%foo%,Second:B)", "1", context)
        self.assertScriptResultEquals("$in(%foo%,irst:A; Second:B; Thi)", "1", context)
        self.assertScriptResultEquals("$in(%foo%,First:A; Second:B; Third:C)", "1", context)
        # Base $inmulti tests
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,irst:A; Second:B; Thi)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C)", "", context)
        # Test separator override but with existing separator - results should be same as base
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B,; )", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,irst:A; Second:B; Thi,; )", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C,; )", "", context)
        # Test separator override
        self.assertScriptResultEquals("$inmulti(%foo%,First:A,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,Second:B,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,Third:C,:)", "", context)
        self.assertScriptResultEquals("$inmulti(%foo%,First,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,A; Second,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,B; Third,:)", "1", context)
        self.assertScriptResultEquals("$inmulti(%foo%,C,:)", "1", context)
        # Test no separator
        self.assertScriptResultEquals("$inmulti(%foo%,First:A; Second:B; Third:C,)", "1", context)

    def test_cmd_lenmulti(self):
        context = Metadata()
        context["foo"] = "First:A; Second:B; Third:C"
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        # Tests with $len for comparison purposes
        self.assertScriptResultEquals("$len(%foo%)", "26", context)
        self.assertScriptResultEquals("$len(%bar%)", "26", context)
        # Base $lenmulti tests
        self.assertScriptResultEquals("$lenmulti(%foo%)", "1", context)
        self.assertScriptResultEquals("$lenmulti(%bar%)", "3", context)
        self.assertScriptResultEquals("$lenmulti(%foo%.)", "3", context)
        # Test separator override but with existing separator - results should be same as base
        self.assertScriptResultEquals("$lenmulti(%foo%,; )", "1", context)
        self.assertScriptResultEquals("$lenmulti(%bar%,; )", "3", context)
        self.assertScriptResultEquals("$lenmulti(%foo%.,; )", "3", context)
        # Test separator override
        self.assertScriptResultEquals("$lenmulti(%foo%,:)", "4", context)
        self.assertScriptResultEquals("$lenmulti(%bar%,:)", "4", context)
        self.assertScriptResultEquals("$lenmulti(%foo%.,:)", "4", context)
        # Test no separator
        self.assertScriptResultEquals("$lenmulti(%foo%,)", "1", context)
        self.assertScriptResultEquals("$lenmulti(%bar%,)", "1", context)
        # Test blank name
        context["baz"] = ""
        self.assertScriptResultEquals("$lenmulti(%baz%)", "0", context)
        self.assertScriptResultEquals("$lenmulti(%baz%,:)", "0", context)
        # Test empty multi-value
        context["baz"] = []
        self.assertScriptResultEquals("$lenmulti(%baz%)", "0", context)
        self.assertScriptResultEquals("$lenmulti(%baz%,:)", "0", context)
        # Test empty multi-value elements
        context["baz"] = ["one", "", "three"]
        self.assertScriptResultEquals("$lenmulti(%baz%)", "3", context)
        # Test missing name
        self.assertScriptResultEquals("$lenmulti(,)", "0", context)
        self.assertScriptResultEquals("$lenmulti(,:)", "0", context)

    def test_cmd_performer(self):
        context = Metadata()
        context['performer:guitar'] = 'Foo1'
        context['performer:rhythm-guitar'] = ['Foo2', 'Foo3']
        context['performer:drums'] = 'Drummer'
        # Matches pattern
        result = self.parser.eval("$performer(guitar)", context=context)
        self.assertEqual({'Foo1', 'Foo2', 'Foo3'}, set(result.split(', ')))
        # Empty pattern returns all performers
        result = self.parser.eval("$performer()", context=context)
        self.assertEqual({'Foo1', 'Foo2', 'Foo3', 'Drummer'}, set(result.split(', ')))
        self.assertScriptResultEquals("$performer(perf)", "", context)

    def test_cmd_performer_regex(self):
        context = Metadata()
        context['performer:guitar'] = 'Foo1'
        context['performer:guitars'] = 'Foo2'
        context['performer:rhythm-guitar'] = 'Foo3'
        context['performer:drums (drum kit)'] = 'Drummer'
        result = self.parser.eval(r"$performer(/^guitar/)", context=context)
        self.assertEqual({'Foo1', 'Foo2'}, set(result.split(', ')))
        result = self.parser.eval(r"$performer(/^guitar\$/)", context=context)
        self.assertEqual({'Foo1'}, set(result.split(', ')))

    def test_cmd_performer_regex_invalid(self):
        context = Metadata()
        context['performer:drums (drum kit)'] = 'Drummer'
        self.assertScriptResultEquals(r"$performer(/drums \(/)", "", context)
        self.assertScriptResultEquals(r"$performer(drums \()", "Drummer", context)

    def test_cmd_performer_regex_ignore_case(self):
        context = Metadata()
        context['performer:guitar'] = 'Foo1'
        context['performer:GUITARS'] = 'Foo2'
        context['performer:rhythm-guitar'] = 'Foo3'
        result = self.parser.eval(r"$performer(/^guitars?/i)", context=context)
        self.assertEqual({'Foo1', 'Foo2'}, set(result.split(', ')))

    def test_cmd_performer_custom_join(self):
        context = Metadata()
        context['performer:guitar'] = 'Foo1'
        context['performer:rhythm-guitar'] = 'Foo2'
        context['performer:drums'] = 'Drummer'
        result = self.parser.eval("$performer(guitar, / )", context=context)
        self.assertEqual({'Foo1', 'Foo2'}, set(result.split(' / ')))

    def test_cmd_performer_multi_colons(self):
        context = Metadata()
        context['performer:CV:松井栞里'] = '仁奈(CV:大出千夏)'
        result = self.parser.eval("$performer(CV:松井栞里)", context=context)
        self.assertEqual('仁奈(CV:大出千夏)', result)

    def test_cmd_matchedtracks(self):
        file = MagicMock()
        file.parent_item.album.get_num_matched_tracks.return_value = 42
        self.assertScriptResultEquals("$matchedtracks()", "42", file=file)
        self.assertScriptResultEquals("$matchedtracks()", "0")
        # The function no longer accepts an argument (opposed to Picard 2)
        with self.assertRaises(ScriptSyntaxError):
            self.parser.eval("$matchedtracks(arg)")

    def test_cmd_matchedtracks_with_cluster(self):
        file = MagicMock()
        cluster = Cluster(name="Test")
        cluster.files.append(file)
        file.parent_item = cluster
        self.assertScriptResultEquals("$matchedtracks()", "0", file=file)

    def test_cmd_is_complete(self):
        file = MagicMock()
        file.parent_item.album.is_complete.return_value = True
        self.assertScriptResultEquals("$is_complete()", "1", file=file)
        file.parent_item.album.is_complete.return_value = False
        self.assertScriptResultEquals("$is_complete()", "", file=file)
        self.assertScriptResultEquals("$is_complete()", "")

    def test_cmd_is_complete_with_cluster(self):
        file = MagicMock()
        cluster = Cluster(name="Test")
        cluster.files.append(file)
        file.parent_item = cluster
        self.assertScriptResultEquals("$is_complete()", "", file=file)

    def test_cmd_is_video(self):
        context = Metadata({'~video': '1'})
        self.assertScriptResultEquals("$is_video()", "1", context=context)
        context = Metadata({'~video': '0'})
        self.assertScriptResultEquals("$is_video()", "", context=context)
        self.assertScriptResultEquals("$is_video()", "")

    def test_cmd_is_audio(self):
        context = Metadata({'~video': '1'})
        self.assertScriptResultEquals("$is_audio()", "", context=context)
        context = Metadata({'~video': '0'})
        self.assertScriptResultEquals("$is_audio()", "1", context=context)
        self.assertScriptResultEquals("$is_audio()", "1")

    def test_required_kwonly_parameters(self):
        def func(a, *, required_kwarg):
            pass

        with self.assertRaises(TypeError, msg="Functions with required keyword-only parameters are not supported"):
            register_script_function(func)

    @staticmethod
    def test_optional_kwonly_parameters():
        def func(a, *, optional_kwarg=1):
            pass

        register_script_function(func)

    def test_char_escape(self):
        self.assertScriptResultEquals(r"\n\t\$\%\(\)\,\\", "\n\t$%(),\\")

    def test_char_escape_unexpected_char(self):
        self.assertRaises(ScriptSyntaxError, self.parser.eval, r'\x')

    def test_char_escape_end_of_file(self):
        self.assertRaises(ScriptEndOfFile, self.parser.eval, 'foo\\')

    def test_raise_unknown_function(self):
        self.assertRaises(ScriptUnknownFunction, self.parser.eval, '$unknownfn()')

    def test_raise_end_of_file(self):
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '$noop(')
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '%var')

    @subtest_cases(
        "script,expected",
        [
            ("$noop($unknown_function)", ""),
            ("$noop(some text, more text)", ""),
            (r"$noop(\), \\)", ""),
            ("$noop(%nonexistent_var%)", ""),
            ("$noop($set(a,b))", ""),
            ("$noop($if(%a%,x))", ""),
            ("$noop($if($eq(a,b),$set(c,d)))", ""),
            ("$noop(a $unknown(1) b)", ""),
            ("$noop(a)$noop(b)", ""),
            (r"$noop(\x \d+ \u12)", ""),
            ("a$noop($set(x,1))b", "ab"),
        ],
    )
    def test_noop_skips_parsing_and_evaluation(self, script, expected):
        self.assertScriptResultEquals(script, expected)

    def test_noop_unbalanced_paren_raises_eof(self):
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '$noop(()')
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '$noop($foo')
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '$noop(\\)')
        self.assertRaises(ScriptEndOfFile, self.parser.eval, '$noop(\\')

    def test_raise_syntax_error(self):
        self.assertRaises(ScriptSyntaxError, self.parser.eval, '%var()%')
        self.assertRaises(ScriptSyntaxError, self.parser.eval, '$lower(()')
        self.assertRaises(ScriptSyntaxError, self.parser.eval, r'\x')

    @staticmethod
    def _find_context():
        context = Metadata()
        context["foo"] = "First:A; Second:B; Third:C"
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        context["baz"] = "Second"
        context["err"] = "Forth"
        return context

    @subtest_cases(
        "expression,expected",
        [
            # Tests with context
            ("$find(%foo%,%baz%)", "9"),
            ("$find(%bar%,%baz%)", "9"),
            ("$find(%foo%,%bar%)", "0"),
            ("$find(%bar%,%foo%)", "0"),
            ("$find(%foo%,%err%)", ""),
            # Tests with static input
            ("$find(abcdef,c)", "2"),
            ("$find(abcdef,cd)", "2"),
            ("$find(abcdef,g)", ""),
            # Tests ends of string
            ("$find(abcdef,a)", "0"),
            ("$find(abcdef,ab)", "0"),
            ("$find(abcdef,f)", "5"),
            ("$find(abcdef,ef)", "4"),
            # Tests case sensitivity
            ("$find(abcdef,C)", ""),
            # Tests no characters processed as wildcards
            ("$find(abcdef,.f)", ""),
            ("$find(abcdef,?f)", ""),
            ("$find(abcdef,*f)", ""),
            ("$find(abc.ef,cde)", ""),
            ("$find(abc?ef,cde)", ""),
            ("$find(abc*ef,cde)", ""),
            # Tests missing inputs
            ("$find(,c)", ""),
            ("$find(abcdef,)", "0"),
        ],
    )
    def test_cmd_find(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._find_context())

    def test_cmd_find_arg_count(self):
        self._assert_arg_count_errors('find', 'exactly 2', ("$find(abcdef)",))

    def test_cmd_reverse(self):
        context = Metadata()
        context["foo"] = "One; Two; Three"
        context["bar"] = ["One", "Two", "Three"]
        # Tests with context
        self.assertScriptResultEquals("$reverse(%foo%)", "eerhT ;owT ;enO", context)
        self.assertScriptResultEquals("$reverse(%bar%)", "eerhT ;owT ;enO", context)
        # Tests with static input
        self.assertScriptResultEquals("$reverse(One; Two; Three)", "eerhT ;owT ;enO", context)
        # Tests with missing input
        self._assert_arg_count_errors('reverse', 'exactly 1', ("$reverse()",))

    @staticmethod
    def _substr_context():
        context = Metadata()
        context["foo"] = "One; Two; Three"
        context["bar"] = ["One", "Two", "Three"]
        context["start"] = '5'
        context["end"] = '9'
        return context

    @subtest_cases(
        "expression,expected",
        [
            # Tests with context
            ("$substr(%foo%,%start%,%end%)", "Two;"),
            ("$substr(%bar%,%start%,%end%)", "Two;"),
            # Tests with static input
            ("$substr(One; Two; Three,5,9)", "Two;"),
            # Tests ends of string
            ("$substr(One; Two; Three,0,4)", "One;"),
            # Tests non-integer indexes, handled as if they were blank
            ("$substr(One; Two; Three,x)", "One; Two; Three"),
            ("$substr(One; Two; Three,0,x)", "One; Two; Three"),
            ("$substr(One; Two; Three,10,15)", "Three"),
            # Tests negative index inputs
            ("$substr(One; Two; Three,-15,4)", "One;"),
            ("$substr(One; Two; Three,-5,15)", "Three"),
            ("$substr(One; Two; Three,-10,8)", "Two"),
            ("$substr(One; Two; Three,5,-7)", "Two"),
            # Tests overrun ends of string
            ("$substr(One; Two; Three,10,25)", "Three"),
            ("$substr(One; Two; Three,-25,4)", "One;"),
            ("$substr(One; Two; Three,-5,25)", "Three"),
            # Tests invalid ranges (end < start, end = start)
            ("$substr(One; Two; Three,10,9)", ""),
            ("$substr(One; Two; Three,10,10)", ""),
            # Tests invalid index inputs
            ("$substr(One; Two; Three,10-1,4)", "One;"),
            ("$substr(One; Two; Three,10,4+2)", "Three"),
            ("$substr(One; Two; Three,10-1,4+2)", "One; Two; Three"),
            ("$substr(One; Two; Three,a,4)", "One;"),
            ("$substr(One; Two; Three,0,b)", "One; Two; Three"),
            ("$substr(One; Two; Three,a,b)", "One; Two; Three"),
            # # Tests with missing input
            ("$substr(One; Two; Three,,4)", "One;"),
            ("$substr(One; Two; Three,10)", "Three"),
            ("$substr(One; Two; Three,10,)", "Three"),
            ("$substr(One; Two; Three,)", "One; Two; Three"),
            ("$substr(One; Two; Three,,)", "One; Two; Three"),
            # Tests with missing input
        ],
    )
    def test_cmd_substr(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._substr_context())

    def test_cmd_substr_arg_count(self):
        self._assert_arg_count_errors('substr', 'between 2 and 3', ("$substr()", "$substr(abc)", "$substr(abc,0,,)"))

    @staticmethod
    def _getmulti_context():
        context = Metadata()
        context["foo"] = ["First:A", "Second:B", "Third:C"]
        context["index"] = "1"
        return context

    @subtest_cases(
        "expression,expected",
        [
            # Tests with context
            ("$getmulti(%foo%,%index%)", "Second:B"),
            # Tests with static inputs
            ("$getmulti(First:A; Second:B; Third:C,0)", "First:A"),
            ("$getmulti(First:A; Second:B; Third:C,1)", "Second:B"),
            # Tests separator override
            ("$getmulti(%foo%,1,:)", "A; Second"),
            ("$getmulti(First:A; Second:B; Third:C,1,:)", "A; Second"),
            # Tests negative index values
            ("$getmulti(First:A; Second:B; Third:C,-1)", "Third:C"),
            ("$getmulti(First:A; Second:B; Third:C,-2)", "Second:B"),
            ("$getmulti(First:A; Second:B; Third:C,-3)", "First:A"),
            # Tests out of range index values
            ("$getmulti(First:A; Second:B; Third:C,10)", ""),
            ("$getmulti(First:A; Second:B; Third:C,-4)", ""),
            # Tests invalid index values
            ("$getmulti(,0)", ""),
            ("$getmulti(First:A; Second:B; Third:C,)", ""),
            ("$getmulti(First:A; Second:B; Third:C,10+1)", ""),
            ("$getmulti(First:A; Second:B; Third:C,a)", ""),
            # Tests with missing inputs
            ("$getmulti(,0)", ""),
            ("$getmulti(First:A; Second:B; Third:C,)", ""),
        ],
    )
    def test_cmd_getmulti(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._getmulti_context())

    def test_cmd_getmulti_arg_count(self):
        self._assert_arg_count_errors(
            'getmulti', 'between 2 and 3', ("$getmulti()", "$getmulti(abc)", "$getmulti(abc,0,; ,extra)")
        )

    def test_cmd_foreach(self):
        context = Metadata()
        context["foo"] = "First:A; Second:B; Third:C"
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        foo_output = "Output: 1=First:A; Second:B; Third:C"
        loop_output = "Output: 1=First:A 2=Second:B 3=Third:C"
        alternate_output = "Output: 1=First 2=A; Second 3=B; Third 4=C"
        # Tests with context
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(%foo%,$set(output,%output% %_loop_count%=%_loop_value%))%output%",
            foo_output,
            context,
        )
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(%bar%,$set(output,%output% %_loop_count%=%_loop_value%))%output%",
            loop_output,
            context,
        )
        # Tests with static inputs
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(First:A; Second:B; Third:C,$set(output,%output% %_loop_count%=%_loop_value%))%output%",
            loop_output,
            context,
        )
        # Tests with missing inputs
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(,$set(output,%output% %_loop_count%=%_loop_value%))%output%",
            "Output:",
            context,
        )
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(First:A; Second:B; Third:C,)%output%",
            "Output:",
            context,
        )
        # Tests with separator override
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$foreach(First:A; Second:B; Third:C,$set(output,%output% %_loop_count%=%_loop_value%),:)%output%",
            alternate_output,
            context,
        )
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'foreach', 'between 2 and 3', ("$foreach()", "$foreach(abc;def)", "$foreach(abc:def,$noop(),:,extra)")
        )

    def test_cmd_while(self):
        context = Metadata()
        context["max_value"] = '5'
        loop_output = "Output: 1 2 3 4 5"
        # Tests with context
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$set(_loop_count,1)$while($lt(%_loop_count%,%max_value%,int),$set(output,%output% %_loop_count%))%output%",
            loop_output,
            context,
        )
        # Tests with static inputs
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$set(_loop_count,1)$while($lt(%_loop_count%,5,int),$set(output,%output% %_loop_count%))%output%",
            loop_output,
            context,
        )
        # Tests with invalid conditional input
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$while($lt(%_loop_count%,5,int),$set(output,%output% %_loop_count%))%output%",
            "Output:",
            context,
        )
        # Tests with forced conditional (runaway condition)
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$while(1,$set(output,%output% %_loop_count%))$right(%output%,4)",
            "1000",
            context,
        )
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$while(0,$set(output,%output% %_loop_count%))$right(%output%,4)",
            "1000",
            context,
        )
        # Tests with missing inputs
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$while($lt(%_loop_count%,5,int),)%output%",
            "Output:",
            context,
        )
        context["output"] = "Output:"
        self.assertScriptResultEquals(
            "$while(,$set(output,%output% %_loop_count%))%output%",
            "Output:",
            context,
        )
        # Tests with invalid number of arguments
        self._assert_arg_count_errors('while', 'exactly 2', ("$while()", "$while(a)", "$while(a,$noop(),extra)"))

    def test_cmd_map(self):
        context = Metadata()
        foo_output = "1=FIRST:A; SECOND:B; THIRD:C"
        loop_output = "1=FIRST:A; 2=SECOND:B; 3=THIRD:C"
        alternate_output = "1=FIRST:2=A; SECOND:3=B; THIRD:4=C"
        # Tests with context
        context["foo"] = "First:A; Second:B; Third:C"
        self.assertScriptResultEquals(
            "$map(%foo%,$upper(%_loop_count%=%_loop_value%))",
            foo_output,
            context,
        )
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        self.assertScriptResultEquals(
            "$map(%bar%,$upper(%_loop_count%=%_loop_value%))",
            loop_output,
            context,
        )
        # Tests with static inputs
        self.assertScriptResultEquals(
            "$map(First:A; Second:B; Third:C,$upper(%_loop_count%=%_loop_value%))",
            loop_output,
            context,
        )
        # Tests for removing empty elements
        context["baz"] = ["First:A", "Second:B", "Remove", "Third:C"]
        test_output = "1=FIRST:A; 2=SECOND:B; ; 4=THIRD:C"
        self.assertScriptResultEquals(
            "$lenmulti(%baz%)",
            "4",
            context,
        )
        self.assertScriptResultEquals(
            "$map(%baz%,$if($eq(%_loop_count%,3),,$upper(%_loop_count%=%_loop_value%)))",
            test_output,
            context,
        )
        # The source variable is not modified
        self.assertScriptResultEquals("%baz%", "First:A; Second:B; Remove; Third:C", context)
        self.assertScriptResultEquals(
            "$setmulti(baz,$map(%baz%,$if($eq(%_loop_count%,3),,$upper(%_loop_count%=%_loop_value%))))%baz%",
            test_output,
            context,
        )
        self.assertScriptResultEquals(
            "$lenmulti(%baz%)",
            "4",
            context,
        )
        self.assertScriptResultEquals(
            "%baz%",
            test_output,
            context,
        )
        # Tests with missing inputs
        self.assertScriptResultEquals(
            "$map(,$upper(%_loop_count%=%_loop_value%))",
            "",
            context,
        )
        context['missing'] = ['a', '', 'c', 'd']
        self.assertScriptResultEquals(
            "$map(%missing%,$upper(%_loop_count%=%_loop_value%))",
            "1=A; 2=; 3=C; 4=D",
            context,
        )
        self.assertScriptResultEquals(
            "$cleanmulti(missing)$map(%missing%,$upper(%_loop_count%=%_loop_value%))",
            "1=A; 2=C; 3=D",
            context,
        )
        self.assertScriptResultEquals(
            "$map(First:A; Second:B; Third:C,)",
            "; ; ",
            context,
        )
        self.assertScriptResultEquals(
            "$cleanmulti($map(First:A; Second:B; Third:C,))",
            "",
            context,
        )
        # Tests with separator override
        self.assertScriptResultEquals(
            "$map(First:A; Second:B; Third:C,$upper(%_loop_count%=%_loop_value%),:)",
            alternate_output,
            context,
        )
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'map', 'between 2 and 3', ("$map()", "$map(abc; def)", "$map(abc:def,$noop(),:,extra)")
        )

    def test_cmd_joinmulti(self):
        context = Metadata()
        context["foo"] = "First:A; Second:B; Third:C"
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        context["joiner"] = " ==> "
        foo_output = "First:A; Second:B; Third:C"
        bar_output = "First:A ==> Second:B ==> Third:C"
        alternate_output = "First ==> A; Second ==> B; Third ==> C"
        # Tests with context
        self.assertScriptResultEquals(
            "$join(%foo%,%joiner%)",
            foo_output,
            context,
        )
        self.assertScriptResultEquals(
            "$join(%bar%,%joiner%)",
            bar_output,
            context,
        )
        # Tests with static inputs
        self.assertScriptResultEquals(
            "$join(First:A; Second:B; Third:C, ==> )",
            bar_output,
            context,
        )
        # Tests with missing inputs
        self.assertScriptResultEquals(
            "$join(, ==> )",
            "",
            context,
        )
        self.assertScriptResultEquals(
            "$join(First:A; Second:B; Third:C,)",
            "First:ASecond:BThird:C",
            context,
        )
        # Tests with separator override
        self.assertScriptResultEquals(
            "$join(First:A; Second:B; Third:C, ==> ,:)",
            alternate_output,
            context,
        )
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'join', 'between 2 and 3', ("$join()", "$join(abc; def)", "$join(abc:def, ==> ,:,extra)")
        )

    def test_cmd_slice(self):
        context = Metadata()
        context["foo"] = "First:A; Second:B; Third:C"
        context["bar"] = ["First:A", "Second:B", "Third:C"]
        context["zero"] = '0'
        context["one"] = '1'
        context["two"] = '2'
        context["three"] = '3'
        output_0_1 = "First:A"
        output_0_2 = "First:A; Second:B"
        output_0_3 = "First:A; Second:B; Third:C"
        output_1_2 = "Second:B"
        output_1_3 = "Second:B; Third:C"
        output_2_3 = "Third:C"
        alternate_output = "A; Second:B; Third"
        # Tests with context
        self.assertScriptResultEquals("$slice(%foo%,%zero%,%one%)", output_0_3, context)
        self.assertScriptResultEquals("$slice(%bar%,%zero%,%one%)", output_0_1, context)
        self.assertScriptResultEquals("$slice(%bar%,%zero%,%two%)", output_0_2, context)
        self.assertScriptResultEquals("$slice(%bar%,%zero%,%three%)", output_0_3, context)
        # Tests with static inputs
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,0,1)", output_0_1, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,0,2)", output_0_2, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,0,3)", output_0_3, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,2)", output_1_2, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,3)", output_1_3, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,2,3)", output_2_3, context)
        # Tests with negative inputs
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,-3,1)", output_0_1, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,0,-1)", output_0_2, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,-2,2)", output_1_2, context)
        # Tests with missing inputs
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,,1)", output_0_1, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1)", output_1_3, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,)", output_1_3, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,,)", output_0_3, context)
        # Tests with invalid inputs (end < start)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,0)", "", context)
        # Tests with invalid inputs (non-numeric end and/or start)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,a,1)", output_0_1, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,b)", output_1_3, context)
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,a,b)", output_0_3, context)
        # Tests with separator override
        self.assertScriptResultEquals("$slice(First:A; Second:B; Third:C,1,3,:)", alternate_output, context)
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'slice', 'between 2 and 4', ("$slice()", "$slice(abc; def)", "$slice(abc; def),0,1,:,extra")
        )

    def test_cmd_datetime(self):
        with patch('datetime.datetime', _DateTime):
            context = Metadata()
            context["foo"] = "%Y%m%d%H%M%S.%f"
            # Tests with context
            self.assertScriptResultEquals("$datetime(%foo%)", "20200102123456.000789", context)
            self.assertScriptResultEquals("$datetime($initials(%unknown%))", "2020-01-02 12:34:56", context)
            # Tests with static input
            self.assertScriptResultEquals(r"$datetime(\%Y\%m\%d\%H\%M\%S.\%f)", "20200102123456.000789", context)
            # Tests with timezones
            self.assertScriptResultEquals(r"$datetime(\%H\%M\%S \%z \%Z)", "123456 +0200 TZ Test", context)
            # Tests with missing input
            self.assertScriptResultEquals("$datetime()", "2020-01-02 12:34:56", context)
            # Tests with invalid format
            self.assertScriptResultEquals("$datetime(xxx)", "xxx", context)
            # Tests with invalid number of arguments
            self._assert_arg_count_errors('datetime', 'between 0 and 1', ("$datetime(abc,def)",))

    def test_cmd_datetime_platform_dependent(self):
        # Platform dependent testing because different platforms (both os and Python version)
        # support some format arguments differently.
        possible_tests = (
            '%',  # Hanging % at end of format
            '%-d',  # Non zero-padded day
            '%-m',  # Non zero-padded month
            '%3Y',  # Length specifier shorter than string
        )
        tests_to_run = []
        # Get list of tests for unsupported format codes
        for test_case in possible_tests:
            try:
                datetime.datetime.now().strftime(test_case)
            except ValueError:
                tests_to_run.append(test_case)
        if not tests_to_run:
            self.skipTest('datetime module supports all test cases')

        with patch('datetime.datetime', _DateTime):
            areg = r"^\d+:\d+:\$datetime: Unsupported format code"
            # Tests with invalid format code (platform dependent tests)
            for test_case in tests_to_run:
                with self.assertRaisesRegex(ScriptRuntimeError, areg):
                    self.parser.eval(r'$datetime(\{})'.format(test_case))

    def test_scriptruntimeerror(self):
        # Platform dependent testing because different platforms (both os and Python version)
        # support some format arguments differently.  Use $datetime function to generate exceptions.
        possible_tests = (
            '%',  # Hanging % at end of format
            '%-d',  # Non zero-padded day
            '%-m',  # Non zero-padded month
            '%3Y',  # Length specifier shorter than string
        )
        test_to_run = ''
        # Get list of tests for unsupported format codes
        for test_case in possible_tests:
            try:
                datetime.datetime.now().strftime(test_case)
            except ValueError:
                test_to_run = test_case
                break
        if not test_to_run:
            self.skipTest('no test found to generate ScriptRuntimeError')
        # Save original datetime object and substitute one returning
        # a fixed now() value for testing.
        original_datetime = datetime.datetime
        datetime.datetime = _DateTime

        try:
            # Test that the correct position number is passed
            areg = r"^\d+:7:\$datetime: Unsupported format code"
            with self.assertRaisesRegex(ScriptRuntimeError, areg):
                self.parser.eval(r'$noop()$datetime(\{})'.format(test_to_run))
            # Test that the function stack is returning the correct name (nested functions)
            areg = r"^\d+:\d+:\$datetime: Unsupported format code"
            with self.assertRaisesRegex(ScriptRuntimeError, areg):
                self.parser.eval(r'$set(foo,$datetime($if(,,\{})))'.format(test_to_run))
            # Test that the correct line number is passed
            areg = r"^2:\d+:\$datetime: Unsupported format code"
            with self.assertRaisesRegex(ScriptRuntimeError, areg):
                self.parser.eval('$noop(\n)$datetime($if(,,\\{})))'.format(test_to_run))
        finally:
            # Restore original datetime object
            datetime.datetime = original_datetime

    def test_multivalue_1(self):
        self.parser.context = Metadata({'foo': ':', 'bar': 'x:yz', 'empty': ''})
        expr = self.parser.parse('a:bc; d:ef')
        self.assertIsInstance(expr, ScriptExpression)

        mv = MultiValue(self.parser, expr, MULTI_VALUED_JOINER)
        self.assertEqual(mv._multi, ['a:bc', 'd:ef'])
        self.assertEqual(mv.separator, MULTI_VALUED_JOINER)
        self.assertEqual(len(mv), 2)
        del mv[0]
        self.assertEqual(len(mv), 1)
        mv.insert(0, 'x')
        self.assertEqual(mv[0], 'x')
        mv[0] = 'y'
        self.assertEqual(mv[0], 'y')
        self.assertEqual(str(mv), 'y; d:ef')
        self.assertTrue(repr(mv).startswith('MultiValue('))

        mv = MultiValue(self.parser, expr, ':')
        self.assertEqual(mv._multi, ['a', 'bc; d', 'ef'])
        self.assertEqual(mv.separator, ':')

        expr = self.parser.parse('a:bc; d:ef')
        self.assertIsInstance(expr, ScriptExpression)
        sep = self.parser.parse('%foo%')
        self.assertIsInstance(sep, ScriptExpression)
        mv = MultiValue(self.parser, expr, sep)
        self.assertEqual(mv._multi, ['a', 'bc; d', 'ef'])

        expr = self.parser.parse('%bar%; d:ef')
        self.assertIsInstance(expr, ScriptExpression)
        sep = self.parser.parse('%foo%')
        self.assertIsInstance(sep, ScriptExpression)
        mv = MultiValue(self.parser, expr, sep)
        self.assertEqual(mv._multi, ['x', 'yz; d', 'ef'])

        expr = self.parser.parse('%bar%')
        self.assertIsInstance(expr, ScriptExpression)
        mv = MultiValue(self.parser, expr, MULTI_VALUED_JOINER)
        self.assertEqual(mv._multi, ['x:yz'])

        expr = self.parser.parse('%bar%; d:ef')
        self.assertIsInstance(expr, ScriptExpression)
        sep = self.parser.parse('%empty%')
        self.assertIsInstance(sep, ScriptExpression)
        mv = MultiValue(self.parser, expr, sep)
        self.assertEqual(mv._multi, ['x:yz; d:ef'])

        expr = self.parser.parse('')
        self.assertIsInstance(expr, ScriptExpression)
        mv = MultiValue(self.parser, expr, MULTI_VALUED_JOINER)
        self.assertEqual(mv._multi, [])

    def test_cmd_sortmulti(self):
        context = Metadata()
        context["foo"] = ['B', 'D', 'E', 'A', 'C']
        context["bar"] = ['B:AB', 'D:C', 'E:D', 'A:A', 'C:X']
        context['baz'] = "B; D; E; A; C"
        # Tests with context
        self.assertScriptResultEquals("$sortmulti(%foo%)", "A; B; C; D; E", context)
        self.assertScriptResultEquals("$sortmulti(%bar%)", "A:A; B:AB; C:X; D:C; E:D", context)
        self.assertScriptResultEquals("$sortmulti(%baz%)", "B; D; E; A; C", context)
        # Tests with static inputs
        self.assertScriptResultEquals("$sortmulti(B; D; E; A; C)", "A; B; C; D; E", context)
        self.assertScriptResultEquals("$sortmulti(B:AB; D:C; E:D; A:A; C:X)", "A:A; B:AB; C:X; D:C; E:D", context)
        # Tests with separator override
        self.assertScriptResultEquals("$sortmulti(B:AB; D:C; E:D; A:A; C:X,:)", "A; C:AB; D:B:C; E:D; A:X", context)
        # Tests with missing inputs
        self.assertScriptResultEquals("$sortmulti(,)", "", context)
        self.assertScriptResultEquals("$sortmulti(,:)", "", context)
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'sortmulti', 'between 1 and 2', ("$sortmulti()", "$sortmulti(B:AB; D:C; E:D; A:A; C:X,:,extra)")
        )

    def test_cmd_reversemulti(self):
        context = Metadata()
        context["foo"] = ['B', 'D', 'E', 'A', 'C']
        context["bar"] = ['B:AB', 'D:C', 'E:D', 'A:A', 'C:X']
        context['baz'] = "B; D; E; A; C"
        # Tests with context
        self.assertScriptResultEquals("$reversemulti(%foo%)", "C; A; E; D; B", context)
        self.assertScriptResultEquals("$reversemulti(%bar%)", "C:X; A:A; E:D; D:C; B:AB", context)
        self.assertScriptResultEquals("$reversemulti(%baz%)", "B; D; E; A; C", context)
        # Tests with static inputs
        self.assertScriptResultEquals("$reversemulti(B; D; E; A; C)", "C; A; E; D; B", context)
        self.assertScriptResultEquals("$reversemulti(B:AB; D:C; E:D; A:A; C:X)", "C:X; A:A; E:D; D:C; B:AB", context)
        # Tests with separator override
        self.assertScriptResultEquals("$reversemulti(B:AB; D:C; E:D; A:A; C:X,:)", "X:A; C:D; A:C; E:AB; D:B", context)
        # Tests with missing inputs
        self.assertScriptResultEquals("$reversemulti(,)", "", context)
        self.assertScriptResultEquals("$reversemulti(,:)", "", context)
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'reversemulti', 'between 1 and 2', ("$reversemulti()", "$reversemulti(B:AB; D:C; E:D; A:A; C:X,:,extra)")
        )

    def test_cmd_unique_documented_examples(self):
        self.assertScriptResultEquals(
            "$setmulti(foo,a; A; B; b; cd; Cd; cD; CD; a; A; b)$unique(%foo%)",
            "A; CD; b",
        )
        self.assertScriptResultEquals(
            "$setmulti(foo,a; A; B; b; a; b; A; B; cd)$unique(%foo%,True)",
            "A; B; a; b; cd",
        )

    def test_cmd_unique(self):
        context = Metadata()
        context["foo"] = ['a', 'A', 'B', 'b', 'cd', 'Cd', 'cD', 'CD', 'a', 'A', 'b']
        context["bar"] = "a; A; B; b; cd; Cd; cD; CD; a; A; b"
        # Tests with context
        self.assertScriptResultEquals("$unique(%foo%)", "A; CD; b", context)
        self.assertScriptResultEquals("$unique(%bar%)", "a; A; B; b; cd; Cd; cD; CD; a; A; b", context)
        # Tests with static inputs
        self.assertScriptResultEquals("$unique(a; A; B; b; cd; Cd; cD; CD; a; A; b)", "A; CD; b", context)
        # Tests with separator override
        self.assertScriptResultEquals("$unique(a: A: B: b: cd: Cd: cD: CD: a: A: b,,: )", "A: CD: b", context)
        # Tests with case-sensitive comparison
        self.assertScriptResultEquals("$unique(%foo%,1)", "A; B; CD; Cd; a; b; cD; cd", context)
        # Tests with missing inputs
        self.assertScriptResultEquals("$unique(,)", "", context)
        self.assertScriptResultEquals("$unique(,,)", "", context)
        self.assertScriptResultEquals("$unique(,:)", "", context)
        # Tests with invalid number of arguments
        self._assert_arg_count_errors(
            'unique', 'between 1 and 3', ("$unique()", "$unique(B:AB; D:C; E:D; A:A; C:X,1,:,extra)")
        )

    def test_cmd_countryname(self):
        context = Metadata()
        context["foo"] = "ca"
        context["bar"] = ""
        context["baz"] = "INVALID"

        # Mock function to simulate English locale.
        def mock_gettext_countries_en(arg):
            return arg

        # Mock function to simulate Russian locale.
        def mock_gettext_countries_ru(arg):
            return "Канада" if arg == 'Canada' else arg

        # Test with Russian locale
        with mock.patch('picard.script.functions.gettext_countries', mock_gettext_countries_ru):
            self.assertScriptResultEquals("$countryname(ca)", "Canada", context)
            self.assertScriptResultEquals("$countryname(ca,)", "Canada", context)
            self.assertScriptResultEquals("$countryname(ca, )", "Канада", context)
            self.assertScriptResultEquals("$countryname(ca,yes)", "Канада", context)
            self.assertScriptResultEquals("$countryname(INVALID,yes)", "", context)
            # Test for unknown translation of correct code
            self.assertScriptResultEquals("$countryname(fr,yes)", "France", context)

        # Reset locale to English for remaining tests
        with mock.patch('picard.script.functions.gettext_countries', mock_gettext_countries_en):
            self.assertScriptResultEquals("$countryname(ca,)", "Canada", context)
            self.assertScriptResultEquals("$countryname(ca,yes)", "Canada", context)
            self.assertScriptResultEquals("$countryname(ca)", "Canada", context)
            self.assertScriptResultEquals("$countryname(CA)", "Canada", context)
            self.assertScriptResultEquals("$countryname(%foo%)", "Canada", context)
            self.assertScriptResultEquals("$countryname(%bar%)", "", context)
            self.assertScriptResultEquals("$countryname(%baz%)", "", context)
            self.assertScriptResultEquals("$countryname(INVALID)", "", context)

        # Tests with invalid number of arguments
        self._assert_arg_count_errors('countryname', 'between 1 and 2', ("$countryname()", "$countryname(CA,,Extra)"))

    @staticmethod
    def _languagename_context():
        context = Metadata()
        context["foo"] = "eng"
        context["bar"] = ""
        context["baz"] = "INVALID"
        context["language"] = ["eng", "jpn"]
        return context

    @subtest_cases(
        "expression,expected",
        [
            ("$languagename(eng)", "English"),
            ("$languagename(eng,)", "English"),
            ("$languagename(eng, )", "Englisch"),
            ("$languagename(eng,yes)", "Englisch"),
            ("$languagename(INVALID,yes)", ""),
            ("$languagename(ENG,yes)", "Englisch"),
            ("$languagename( eng ,yes)", "Englisch"),
            ("$languagename(,yes)", ""),
            # Unknown translation of a correct code
            ("$languagename(fra,yes)", "French"),
        ],
    )
    def test_cmd_languagename_translated(self, expression, expected):
        def mock_gettext_languages_de(arg):
            return 'Englisch' if arg == 'English' else arg

        with mock.patch('picard.script.functions.gettext_languages', mock_gettext_languages_de):
            self.assertScriptResultEquals(expression, expected, self._languagename_context())

    @subtest_cases(
        "expression,expected",
        [
            ("$languagename(eng,)", "English"),
            ("$languagename(eng,yes)", "English"),
            ("$languagename(eng)", "English"),
            ("$languagename(ENG)", "English"),
            ("$languagename( eng )", "English"),
            ("$languagename(,)", ""),
            # Names containing commas and brackets are returned unchanged
            ("$languagename(ang)", "English, Old (ca.450-1100)"),
            ("$languagename(mul)", "[Multiple languages]"),
            ("$languagename(%foo%)", "English"),
            ("$languagename(%bar%)", ""),
            ("$languagename(%baz%)", ""),
            ("$languagename(INVALID)", ""),
            # Language families have no ISO 639-3 code ("iso_code_3:null")
            ("$languagename(nul)", ""),
            ("$languagename(zxx)", "[No linguistic content]"),
            ("$languagename(%language%)", ""),
            ("$map(%language%,$languagename(%_loop_value%))", "English; Japanese"),
        ],
    )
    def test_cmd_languagename_english(self, expression, expected):
        with mock.patch('picard.script.functions.gettext_languages', lambda arg: arg):
            self.assertScriptResultEquals(expression, expected, self._languagename_context())

    def test_cmd_languagename_arg_count(self):
        self._assert_arg_count_errors(
            'languagename', 'between 1 and 2', ("$languagename()", "$languagename(eng,,Extra)")
        )

    @staticmethod
    def _date_context():
        context = Metadata()
        context["foo"] = "07.21.2021"
        context["bar"] = "mdy"
        context["format"] = "%Y.%m.%d"
        return context

    @subtest_cases(
        "expression,expected",
        [
            # Test with default values
            ("$year(2021 07 21)", "2021"),
            ("$year(2021.07.21)", "2021"),
            ("$year(2021-07-21)", "2021"),
            ("$year(21-07-21)", "21"),
            # Test with overrides specified
            ("$year(%foo%,%bar%)", "2021"),
            # Test with invalid overrides
            ("$year(2021-07-21,myd)", "2021"),
            # Test missing elements
            ("$year(,)", ""),
            ("$year(07-21,mdy)", ""),
            ("$year(21-07,dmy)", ""),
            # the date is split on non-digits but not validated
            ("$year(2020-13-45)", "2020"),
            ("$year(abc)", ""),
            ("$year(foo)", ""),
        ],
    )
    def test_cmd_year(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._date_context())

    def test_cmd_year_arg_count(self):
        self._assert_arg_count_errors('year', 'between 1 and 2', ("$year()", "$year(2021-07-21,,)"))

    @subtest_cases(
        "expression,expected",
        [
            # Test with default values
            ("$month(2021 07 21)", "07"),
            ("$month(2021.07.21)", "07"),
            ("$month(2021-07-21)", "07"),
            ("$month(2021-7-21)", "7"),
            # Test with overrides specified
            ("$month(%foo%,%bar%)", "07"),
            # Test with invalid overrides
            ("$month(2021-07-21,myd)", "07"),
            # Test missing elements
            ("$month(,)", ""),
            ("$month(-21-2021,mdy)", ""),
            # The date is split on non-digits but not validated
            ("$month(2020-13-45)", "13"),
            ("$month(2000)", ""),
        ],
    )
    def test_cmd_month(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._date_context())

    def test_cmd_month_arg_count(self):
        self._assert_arg_count_errors('month', 'between 1 and 2', ("$month()", "$month(2021-07-21,,)"))

    @subtest_cases(
        "expression,expected",
        [
            # Test with default values
            ("$day(2021 07 21)", "21"),
            ("$day(2021.07.21)", "21"),
            ("$day(2021-07-21)", "21"),
            ("$day(2021-07-2)", "2"),
            # Test with overrides specified
            ("$day(%foo%,%bar%)", "21"),
            # Test with invalid overrides
            ("$day(2021-07-21,myd)", "21"),
            # Test missing elements
            ("$day(,)", ""),
            ("$day(-07-2021,dmy)", ""),
            # The date is split on non-digits but not validated
            ("$day(2020-13-45)", "45"),
            ("$day(2020)", ""),
            ("$day(foo)", ""),
            ("$day(2000-01-aa)", ""),
        ],
    )
    def test_cmd_day(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._date_context())

    def test_cmd_day_arg_count(self):
        self._assert_arg_count_errors('day', 'between 1 and 2', ("$day()", "$day(2021-07-21,,)"))

    @subtest_cases(
        "expression,expected",
        [
            # Test with default values
            ("$dateformat(2021 07 21)", "2021-07-21"),
            ("$dateformat(2021.07.21)", "2021-07-21"),
            ("$dateformat(2021-07-21)", "2021-07-21"),
            ("$dateformat(2021-7-21)", "2021-07-21"),
            # Test with overrides specified
            ("$dateformat(%foo%,%format%,%bar%)", "2021.07.21"),
            # Test with invalid overrides
            ("$dateformat(2021-07-21,,myd)", "2021-07-21"),
            ("$dateformat(2021-07-21,,dmy)", ""),
            ("$dateformat(2021-07-21,,mdy)", ""),
            ("$dateformat(2021-July-21)", ""),
            ("$dateformat(2021)", ""),
            ("$dateformat(2021-07)", ""),
            # Test missing elements
            ("$dateformat(,)", ""),
        ],
    )
    def test_cmd_dateformat(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._date_context())

    def test_cmd_dateformat_arg_count(self):
        self._assert_arg_count_errors('dateformat', 'between 1 and 3', ("$dateformat()", "$dateformat(2021-07-21,,,)"))

    def test_cmd_is_multi(self):
        context = Metadata()
        context["foo"] = "a; b; c"
        context["bar"] = ""

        self.assertScriptResultEquals("$is_multi(%foo%)", "", context)
        self.assertScriptResultEquals("$is_multi(%bar%)", "", context)
        self.assertScriptResultEquals("$setmulti(baz,a)$is_multi(%baz%)", "", context)
        self.assertScriptResultEquals("$setmulti(baz,a; b; c)$is_multi(%baz%)", "1", context)
        self.assertScriptResultEquals("$is_multi(a; b; c)", "1", context)
        self.assertScriptResultEquals("$is_multi(a)", "", context)

        # Tests with invalid number of arguments
        self._assert_arg_count_errors('is_multi', 'exactly 1', ("$is_multi()", "$is_multi(a,)"))

    def test_cmd_cleanmulti(self):
        context = Metadata()
        context["foo"] = ["", "one", "two"]
        context["bar"] = ["one", "", "two"]
        context["baz"] = ["one", "two", ""]

        # Confirm initial values
        self.assertScriptResultEquals("%foo%", "; one; two", context)
        self.assertScriptResultEquals("%bar%", "one; ; two", context)
        self.assertScriptResultEquals("%baz%", "one; two; ", context)
        # Test cleaned values
        self.assertScriptResultEquals("$cleanmulti(foo)%foo%", "one; two", context)
        self.assertScriptResultEquals("$cleanmulti(bar)%bar%", "one; two", context)
        self.assertScriptResultEquals("$cleanmulti(baz)%baz%", "one; two", context)

    def test_cmd_cleanmulti_with_hidden_var(self):
        context = Metadata()
        context["~foo"] = ["one", "", "two"]

        # Confirm initial values
        self.assertScriptResultEquals("%_foo%", "one; ; two", context)
        # Test cleaned values
        self.assertScriptResultEquals("$cleanmulti(_foo)%_foo%", "one; two", context)

    def test_cmd_cleanmulti_only_empty_strings(self):
        context = Metadata()
        context["foo"] = ["", "", ""]

        # Confirm initial values
        self.assertScriptResultEquals("%foo%", "; ; ", context)
        # Test cleaned values
        self.assertScriptResultEquals("$cleanmulti(foo)%foo%", "", context)

    def test_cmd_cleanmulti_indirect_argument(self):
        context = Metadata()
        context["foo"] = ["", "one", "two"]
        context["bar"] = "foo"

        # Confirm initial values
        self.assertScriptResultEquals("%foo%", "; one; two", context)
        # Test cleaned values
        self.assertScriptResultEquals("$cleanmulti(%bar%)%foo%", "one; two", context)

    def test_cmd_cleanmulti_non_multi_argument(self):
        context = Metadata()
        context["foo"] = "one"
        context["bar"] = "one; ; two"
        context["baz"] = ""

        # Confirm initial values
        self.assertScriptResultEquals("%foo%", "one", context)
        self.assertScriptResultEquals("%bar%", "one; ; two", context)
        self.assertScriptResultEquals("%baz%", "", context)
        # Test cleaned values
        self.assertScriptResultEquals("$cleanmulti(foo)%foo%", "one", context)
        self.assertScriptResultEquals("$cleanmulti(bar)%bar%", "one; ; two", context)
        self.assertScriptResultEquals("$cleanmulti(baz)%baz%", "", context)

    def test_cmd_cleanmulti_invalid_number_of_arguments(self):
        self._assert_arg_count_errors('cleanmulti', 'exactly 1', ("$cleanmulti()", "$cleanmulti(foo,)"))

    @subtest_cases(
        "expression,expected",
        [
            ("$removemulti(%foo%)", "one; two"),
            ("$removemulti(%bar%)", "one; two"),
            ("$removemulti(%baz%)", "one; two"),
            ("$removemulti(%empty%)", ""),
            ("$removemulti(%unknown%)", ""),
            ("$removemulti(a|b||c,,|)", "a|b|c"),
            ("$lenmulti($removemulti(%bar%))", "2"),
            ("$set(r,$removemulti(%foo%))%foo%", "; one; two"),
            ("$removemulti(%genre%,^Pop\\$)", "Rock; Pop Punk; Jazz"),
            ("$removemulti(%genre%,Pop)", "Rock; Jazz"),
            ("$removemulti(%genre%,pop)", "Pop; Rock; Pop Punk; Jazz"),
            ("$removemulti(%genre%,\\(?i\\)pop)", "Rock; Jazz"),
            ("$removemulti(%genre%,^\\(Pop|Jazz\\)\\$)", "Rock; Pop Punk"),
            ("$removemulti(%genre%,nomatch)", "Pop; Rock; Pop Punk; Jazz"),
            ("$removemulti(%genre%,.)", ""),
            ("$removemulti(%foo%,^\\$)", "one; two"),
            ("$removemulti(%foo%,one)", "; two"),
            ("$removemulti(%genre%,)", "Pop; Rock; Pop Punk; Jazz"),
            ("$removemulti(%foo%,)", "one; two"),
            ("$removemulti(%genre%,\\()", "Pop; Rock; Pop Punk; Jazz"),
            ("$removemulti(%unknown%,x)", ""),
            ("$removemulti(a|x1|b,^x,|)", "a|b"),
            ("$set(r,$removemulti(%genre%,Pop))%genre%", "Pop; Rock; Pop Punk; Jazz"),
        ],
    )
    def test_cmd_removemulti(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._filter_context())

    @subtest_cases(
        "expression,expected",
        [
            ("$keepmulti(%genre%,^Pop\\$)", "Pop"),
            ("$keepmulti(%genre%,Pop)", "Pop; Pop Punk"),
            ("$keepmulti(%genre%,pop)", ""),
            ("$keepmulti(%genre%,\\(?i\\)pop)", "Pop; Pop Punk"),
            ("$keepmulti(%genre%,^\\(Rock|Jazz\\)\\$)", "Rock; Jazz"),
            ("$keepmulti(%genre%,nomatch)", ""),
            ("$keepmulti(%foo%,^\\$)", ""),
            ("$keepmulti(%foo%,.)", "one; two"),
            ("$keepmulti(%genre%,)", "Pop; Rock; Pop Punk; Jazz"),
            ("$keepmulti(%genre%,\\()", "Pop; Rock; Pop Punk; Jazz"),
            ("$keepmulti(%unknown%,x)", ""),
            ("$keepmulti(a|x1|b|x2,^x,|)", "x1|x2"),
            ("$set(r,$keepmulti(%genre%,Pop))%genre%", "Pop; Rock; Pop Punk; Jazz"),
        ],
    )
    def test_cmd_keepmulti(self, expression, expected):
        self.assertScriptResultEquals(expression, expected, self._filter_context())

    def test_cmd_filter_multi_invalid_number_of_arguments(self):
        self._assert_arg_count_errors('removemulti', 'between 1 and 3', ("$removemulti()", "$removemulti(a,b,c,d)"))
        self._assert_arg_count_errors('keepmulti', 'between 2 and 3', ("$keepmulti(a)", "$keepmulti(a,b,c,d)"))

    @staticmethod
    def _filter_context():
        context = Metadata()
        context["foo"] = ["", "one", "two"]
        context["bar"] = ["one", "", "two"]
        context["baz"] = ["one", "two", ""]
        context["empty"] = ["", ""]
        context["genre"] = ["Pop", "Rock", "Pop Punk", "Jazz"]
        return context

    @subtest_cases(
        "expression,expected",
        [
            # Test "text" processing
            ("$min(text,abc)", "abc"),
            ("$min(text,abc,abcd,ac)", "abc"),
            ("$min(text,ac,abcd,abc)", "abc"),
            ("$min(text,,a)", ""),
            ("$min(text,a,)", ""),
            ("$min(text,,)", ""),
            # Test date type arguments using "text" processing
            ("$min(text,2020-01-01)", "2020-01-01"),
            ("$min(text,2020-01-01,2020-01-02,2020-02)", "2020-01-01"),
            ("$min(text,2020-02,2020-01-02,2020-01-01)", "2020-01-01"),
            # Test "int" processing
            ("$min(int,1)", "1"),
            ("$min(int,2,3)", "2"),
            ("$min(int,2,1,3)", "1"),
            ("$min(int,2,1,3.1)", ""),
            ("$min(int,2,1,a)", ""),
            ("$min(int,2,,1)", ""),
            ("$min(int,2,1,)", ""),
            # Test "float" processing
            ("$min(float,1)", "1.0"),
            ("$min(float,2,3)", "2.0"),
            ("$min(float,2,1,3)", "1.0"),
            ("$min(float,2,1.1,3)", "1.1"),
            ("$min(float,1.11,1.1,1.111)", "1.1"),
            ("$min(float,2,1,a)", ""),
            ("$min(float,2,,1)", ""),
            ("$min(float,2,1,)", ""),
            # Test 'nocase' processing
            ("$min(nocase,a,B)", "a"),
            ("$min(nocase,c,A,b)", "A"),
            # Test case sensitive arguments with 'text' processing
            ("$min(text,A,a)", "A"),
            ("$min(text,a,B)", "B"),
            # Test multi-value arguments
            ("$setmulti(mv,y; z; x)$min(text,%mv%)", "x"),
            ("$setmulti(mv,y; z; x)$min(text,a,%mv%)", "a"),
            ("$min(text,y; z; x)", "x"),
            ("$min(text,a,y; z; x)", "a"),
            ("$min(int,5,4; 6; 3)", "3"),
            ("$min(float,5.9,4.2; 6; 3.35)", "3.35"),
            # Test 'auto' processing
            ("$min(,1,2)", "1"),
            ("$min(,2,1)", "1"),
            ("$min(auto,1,2)", "1"),
            ("$min(auto,2,1)", "1"),
            ("$min(,1,2.1)", "1.0"),
            ("$min(,2.1,1)", "1.0"),
            ("$min(auto,1,2.1)", "1.0"),
            ("$min(auto,2.1,1)", "1.0"),
            ("$min(,2.1,1,a)", "1"),
            ("$min(auto,2.1,1,a)", "1"),
            ("$min(,a,A)", "A"),
            ("$min(,A,a)", "A"),
            ("$min(auto,a,A)", "A"),
            ("$min(auto,A,a)", "A"),
            # Test invalid processing types
            ("$min(unknown,a,B)", ""),
        ],
    )
    def test_cmd_min(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_min_arg_count(self):
        self._assert_arg_count_errors('min', 'at least 2', ("$min()", "$min(text)"))

    @subtest_cases(
        "expression,expected",
        [
            # Test "text" processing
            ("$max(text,abc)", "abc"),
            ("$max(text,abc,abcd,ac)", "ac"),
            ("$max(text,ac,abcd,abc)", "ac"),
            ("$max(text,,a)", "a"),
            ("$max(text,a,)", "a"),
            ("$max(text,,)", ""),
            # Test date type arguments using "text" processing
            ("$max(text,2020-01-01)", "2020-01-01"),
            ("$max(text,2020-01-01,2020-01-02,2020-02)", "2020-02"),
            ("$max(text,2020-02,2020-01-02,2020-01-01)", "2020-02"),
            # Test "int" processing
            ("$max(int,1)", "1"),
            ("$max(int,2,3)", "3"),
            ("$max(int,2,1,3)", "3"),
            ("$max(int,2,1,3.1)", ""),
            ("$max(int,2,1,a)", ""),
            ("$max(int,2,,1)", ""),
            ("$max(int,2,1,)", ""),
            # Test "float" processing
            ("$max(float,1)", "1.0"),
            ("$max(float,2,3)", "3.0"),
            ("$max(float,2,1.1,3)", "3.0"),
            ("$max(float,2,1,3.1)", "3.1"),
            ("$max(float,2.1,2.11,2.111)", "2.111"),
            ("$max(float,2,1,a)", ""),
            ("$max(float,2,,1)", ""),
            ("$max(float,2,1,)", ""),
            # Test 'nocase' processing
            ("$max(nocase,a,B)", "B"),
            ("$max(nocase,c,a,B)", "c"),
            # Test case sensitive arguments with 'text' processing
            ("$max(text,A,a)", "a"),
            ("$max(text,a,B)", "a"),
            # Test multi-value arguments
            ("$setmulti(mv,y; z; x)$max(text,%mv%)", "z"),
            ("$setmulti(mv,y; z; x)$max(text,a,%mv%)", "z"),
            ("$max(text,y; z; x)", "z"),
            ("$max(text,a,y; z; x)", "z"),
            ("$max(int,5,4; 6; 3)", "6"),
            ("$max(float,5.9,4.2; 6; 3.35)", "6.0"),
            # Test 'auto' processing
            ("$max(,1,2)", "2"),
            ("$max(,2,1)", "2"),
            ("$max(auto,1,2)", "2"),
            ("$max(auto,2,1)", "2"),
            ("$max(,1.1,2)", "2.0"),
            ("$max(,2,1.1)", "2.0"),
            ("$max(auto,1.1,2)", "2.0"),
            ("$max(auto,2,1.1)", "2.0"),
            ("$max(,2.1,1,a)", "a"),
            ("$max(auto,2.1,1,a)", "a"),
            ("$max(,a,A)", "a"),
            ("$max(,A,a)", "a"),
            ("$max(auto,a,A)", "a"),
            ("$max(auto,A,a)", "a"),
            # Test invalid processing types
            ("$max(unknown,a,B)", ""),
        ],
    )
    def test_cmd_max(self, expression, expected):
        self.assertScriptResultEquals(expression, expected)

    def test_cmd_max_arg_count(self):
        self._assert_arg_count_errors('max', 'at least 2', ("$max()", "$max(text)"))


class TestGetNewFunction(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values({'enabled_plugins': ''})
        self.parser = ScriptParser()
        ScriptParser._cache = {}

    def test_get_new_with_proxy_tag_in_track_metadata(self):
        """$get_new returns value when tag exists in track/MB metadata."""
        track_metadata = Metadata()
        track_metadata['composer'] = 'MB Composer'

        file_metadata = Metadata()

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_new(composer)", proxy)
        self.assertEqual(result, "MB Composer")

    def test_get_new_with_proxy_tag_only_in_file(self):
        """$get_new returns empty when tag only exists in file metadata."""
        track_metadata = Metadata()

        file_metadata = Metadata()
        file_metadata['composer'] = 'Old File Composer'

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_new(composer)", proxy)
        self.assertEqual(result, "")

    def test_get_new_with_proxy_tag_in_both(self):
        """$get_new returns track value when tag exists in both."""
        track_metadata = Metadata()
        track_metadata['composer'] = 'MB Composer'

        file_metadata = Metadata()
        file_metadata['composer'] = 'Old File Composer'

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_new(composer)", proxy)
        self.assertEqual(result, "MB Composer")

    def test_get_new_with_proxy_tag_nowhere(self):
        """$get_new returns empty when tag doesn't exist anywhere."""
        track_metadata = Metadata()
        file_metadata = Metadata()

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_new(composer)", proxy)
        self.assertEqual(result, "")

    def test_get_new_with_plain_metadata(self):
        """$get_new on plain Metadata returns value (same as %name%)."""
        metadata = Metadata()
        metadata['composer'] = 'Some Composer'

        result = self.parser.eval("$get_new(composer)", metadata)
        self.assertEqual(result, "Some Composer")

    def test_get_new_used_in_if_condition(self):
        """$get_new works in $if for the user's use case."""
        track_metadata = Metadata()
        track_metadata['lyricist'] = 'Some Lyricist'

        file_metadata = Metadata()
        file_metadata['composer'] = 'Old File Composer'

        metadata = Metadata(track_metadata)
        proxy = MultiMetadataProxy(metadata, file_metadata)

        script = '$if($get_new(composer),,$set(composer,$if2(%lyricist%,%writer%,%arranger%)))'
        self.parser.eval(script, proxy)

        # Script fires because $get_new(composer) is empty
        self.assertEqual(metadata['composer'], 'Some Lyricist')


class TestGetOriginalFunction(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values({'enabled_plugins': ''})
        self.parser = ScriptParser()
        ScriptParser._cache = {}

    def test_get_original_with_proxy_tag_in_file(self):
        """$get_original returns file's value."""
        track_metadata = Metadata()
        track_metadata['composer'] = 'MB Composer'

        file_metadata = Metadata()
        file_metadata['composer'] = 'Old File Composer'

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_original(composer)", proxy)
        self.assertEqual(result, "Old File Composer")

    def test_get_original_with_proxy_tag_only_in_track(self):
        """$get_original returns empty when tag only exists in track metadata."""
        track_metadata = Metadata()
        track_metadata['composer'] = 'MB Composer'

        file_metadata = Metadata()

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_original(composer)", proxy)
        self.assertEqual(result, "")

    def test_get_original_with_proxy_tag_nowhere(self):
        """$get_original returns empty when tag doesn't exist anywhere."""
        track_metadata = Metadata()
        file_metadata = Metadata()

        proxy = MultiMetadataProxy(Metadata(track_metadata), file_metadata)
        result = self.parser.eval("$get_original(composer)", proxy)
        self.assertEqual(result, "")

    def test_get_original_with_plain_metadata(self):
        """$get_original on plain Metadata returns value (same as %name%)."""
        metadata = Metadata()
        metadata['composer'] = 'Some Composer'

        result = self.parser.eval("$get_original(composer)", metadata)
        self.assertEqual(result, "Some Composer")

    def test_get_original_use_in_script(self):
        """$get_original can be used to reference file's original value."""
        track_metadata = Metadata()
        track_metadata['artist'] = 'MB Artist'

        file_metadata = Metadata()
        file_metadata['artist'] = 'File Artist'

        metadata = Metadata(track_metadata)
        proxy = MultiMetadataProxy(metadata, file_metadata)

        script = '$set(comment,Original: $get_original(artist))'
        self.parser.eval(script, proxy)

        self.assertEqual(metadata['comment'], 'Original: File Artist')
