# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2009, 2012 Lukáš Lalinský
# Copyright (C) 2007 Javier Kohen
# Copyright (C) 2008-2011, 2014-2015, 2018-2024, 2026 Philipp Wolfer
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009 Nikolai Prokoschenko
# Copyright (C) 2011-2012 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2012 stephen
# Copyright (C) 2012, 2014, 2017, 2021 Wieland Hoffmann
# Copyright (C) 2013-2014, 2017-2026 Laurent Monin
# Copyright (C) 2014, 2017, 2021 Sophist-UK
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2016-2017 Ville Skyttä
# Copyright (C) 2017-2018 Antonio Larrosa
# Copyright (C) 2018 Calvin Walton
# Copyright (C) 2018 virusMac
# Copyright (C) 2020-2022 Bob Swift
# Copyright (C) 2021 Adam James
# Copyright (C) 2024 Arnab Chakraborty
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


from collections import namedtuple
import datetime
from functools import reduce
import operator
import re
import unicodedata

from PyQt6.QtCore import QLocale

from picard.config import get_config
from picard.const.countries import RELEASE_COUNTRIES
from picard.const.language_names import LANGUAGE_NAMES
from picard.const.language_rules import (
    DEFAULT_PREFIXES,
    LANGUAGE_PREFIXES,
    LOCALE_TO_ISO_639_3,
    TITLECASE_LOWERCASE_WORDS,
)
from picard.extension_points.script_functions import (
    ScriptExample,
    ScriptFunctionCategory as Category,
    Since,
    script_function,
)
from picard.i18n import (
    N_,
    gettext_countries,
    gettext_languages,
)
from picard.metadata import MULTI_VALUED_JOINER
from picard.script.parser import (
    MultiValue,
    ScriptRuntimeError,
    normalize_tagname,
)
from picard.util import (
    pattern_as_regex,
    titlecase,
    uniqify,
)


# Maximum length of the string returned by $pad(), prevents memory exhaustion
# with huge values (e.g. coming from corrupted tags)
PAD_MAX_LENGTH = 1000


class SharedDoc:
    """Texts of documentation shared by several script functions.

    The paragraphs, the notes and the examples descriptions are in their own namespaces.
    They are translated once, whatever the number of functions using them.
    """

    class Note:
        """Explanations of the arguments taking the same kind of value, passed as ``notes``."""

        NAME = N_("`name` is the variable name, written without percent signs (%).")
        NEW_OLD = N_("`new` and `old` are variable names, written without percent signs (%).")
        MULTI = N_(
            "`multi` is a multi-value, usually a variable written as `%name%`. "
            "A literal value representing a multi-value can be used instead: it is split on `separator` "
            '(or a semicolon followed by a space, "; ", if not passed) to make a proper multi-value.'
        )
        MULTI_NO_SEPARATOR = N_(
            "`multi` is a multi-value, usually a variable written as `%name%`. "
            "A literal value representing a multi-value can be used instead: it is split on "
            'a semicolon followed by a space, "; ", to make a proper multi-value.'
        )

    class Warning:
        """Cautions shown after the documentation, passed as ``warnings``."""

        WHITESPACE = N_(
            "Formatting the code using characters such as spaces, tabs or newlines can affect the result of the function."
        )
        STRFTIME_PORTABILITY = N_(
            "Platform-specific formatting codes should be avoided to help ensure the "
            "portability of scripts across the different platforms. These codes include: "
            "remove zero-padding (e.g. `%-d` and `%-m` on Linux or macOS, and their "
            "equivalent `%#d` and `%#m` on Windows); element length specifiers (e.g. "
            "`%3Y`); and hanging '%' at the end of the format string."
        )

    class Example:
        """Descriptions shared by the examples, used in ``ScriptExample``."""

        # The functions taking a literal multi-value, with a separator
        SEPARATOR = N_("A literal value, with `|` as `separator`.")
        # The functions taking a multi-value, given a variable set with $set()
        SINGLE_VALUE = N_("`$set` makes a single value, not a multi-value, even if it contains semicolons.")
        # $get_new() and $get_original()
        NEW_ORIGINAL = N_('If the original value of the `foo` tag is "bar", and its new value is "baz".')

    class Paragraph:
        """Paragraphs used in the ``documentation`` sequence of script_function()."""

        COMPARE_TYPE = N_(
            "`type` controls how the values are compared:\n"
            "\n"
            "- `int`: compare as whole numbers\n"
            "- `float`: compare as decimal numbers\n"
            "- `text`: compare as text (case-sensitive)\n"
            "- `nocase`: compare as text (case-insensitive)\n"
            "- `auto` (default): try `int`, then `float`, then `text`\n"
            "\n"
            "If `type` is unknown, or if `int`/`float` is requested but a value cannot be converted, "
            "the result is false (empty string)."
        )
        EXTRACT_TYPE = N_(
            "`type` controls how values are compared: `int`, `float`, `text` (case-sensitive), "
            "`nocase` (case-insensitive), or `auto` (default).\n"
            "`auto` tries `int`, then `float`, then `text`."
        )
        EXTRACT_ARGUMENTS = N_(
            "`type` is required, but you can leave it empty to use `auto`.\n"
            "You can pass two or more values. Multi-value arguments are expanded automatically.\n"
            "If the values cannot be compared using the requested numeric type, or if `type` is unknown, "
            "an empty string is returned."
        )
        TWO_OR_MORE_ARGUMENTS = N_("Can be used with two or more arguments.")
        ARITHMETIC_ARGUMENTS = N_(
            "Can be used with two or more arguments.\nIf any argument is not a valid integer, an empty string is returned."
        )
        DIVISION_ARGUMENTS = N_(
            "Can be used with two or more arguments.\n"
            "If any argument is not a valid integer, or if you divide by zero, an empty string is returned."
        )
        FILE_NAMING_ONLY = N_("**Only works in File Naming scripts.**")
        PREFIX_MATCHING = N_(
            "Matching is case-sensitive.\n"
            'If no prefixes are given, "A" and "The" are used by default.\n'
            "Leading and trailing whitespace is removed from `text`."
        )
        PREFIX_LANG_MATCHING = N_(
            "Matching is case-sensitive.\n"
            'Supports language-specific articles (including "An" in English and apostrophe prefixes such as French '
            '"L\'" and "L’").\n'
            "If no languages are given, `%language%` and `%_releaselanguage%` (`_metadata`) are used, falling back "
            "to English (`eng`) if no supported language is found.\n"
            "If explicit languages are given and none are supported, no prefixes are matched.\n"
            "Language arguments can be ISO 639-3 codes (such as `eng`, `fra`, `deu`), locale codes "
            "(such as `fr`, `de_DE`), or special keywords:\n\n"
            "- `_metadata`: languages from `%language%` and `%_releaselanguage%`\n"
            "- `_auto`: the user interface language (or system locale if unset)\n"
            "- `_all`: all defined languages (if `_all` appears anywhere in the list, all defined languages are used)\n\n"
            "Caution: Using `_all` can cause false matches when a prefix in one language is an ordinary word in "
            'another (for example, German "Die" or Italian "I" in English titles).\n'
            "The built-in language prefix tables are best-effort.\n"
            "Leading and trailing whitespace is removed from `text`."
        )
        DATE_PART = N_(
            "`date_order` can be `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month "
            "and `d` is the day of the month. The date is split on any non-digit characters.\n"
            "This function does not check whether the date is real. "
            "If the requested part is missing, an empty string is returned."
        )
        LENGTH_NOT_INTEGER = N_("If `length` is not a valid integer, an empty string is returned.")
        NO_VALUES_FALSE = N_("If no comparison values are given, the result is false (empty string).")
        NO_VALUES_TRUE = N_("If no comparison values are given, the result is true (1).")
        NAME_LOOKUP = N_(
            "The code is not case-sensitive.\n"
            "If the code is not recognized, an empty string is returned.\n"
            "If `translate` is not empty, the name is translated into Picard's current language."
        )
        WHITESPACE = N_("Whitespace includes spaces, tabs, line breaks, and other Unicode whitespace characters.")
        LOOP_VALUES = N_(
            "Before each run, the current element is stored in `_loop_value` and the current count (starting at 1) "
            "is stored in `_loop_count`.\n"
            "You can use `%_loop_value%` and `%_loop_count%` inside `code`."
        )


def _is_invisible(char):
    return char.isspace() or unicodedata.category(char) in {'Cc', 'Cf'}


def _strip_invisible(value):
    start, end = 0, len(value)
    while start < end and _is_invisible(value[start]):
        start += 1
    while end > start and _is_invisible(value[end - 1]):
        end -= 1
    return value[start:end]


def _compute_int(operation, *args):
    return str(reduce(operation, map(int, map(_strip_invisible, args))))


def _compute_logic(operation, *args):
    return operation(args)


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$if(condition,then[,else])"),
    documentation=N_(
        """If `condition` is not empty, returns `then`. Otherwise, returns `else`.

If `else` is not given, it is treated as an empty string.

In addition to returning a value, `then` and `else` can also run other functions conditionally."""
    ),
    examples=(
        ScriptExample('$if(a,b,c)', result='b'),
        ScriptExample('$if(,b,c)', result='c'),
        ScriptExample('$if(,b)', result=''),
        ScriptExample('$if( ,True,False)', result='True'),
        ScriptExample('$set(bar,)\n$if(%bar%,%bar%,No bar)', result='No bar'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_if(parser, _if, _then, _else=None):
    if _if.eval(parser):
        return _then.eval(parser)
    elif _else:
        return _else.eval(parser)
    return ''


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$if2(value1,value2,…)"),
    documentation=N_(
        "Returns the first argument that is not empty. If all arguments are empty, returns an empty string."
    ),
    examples=(
        ScriptExample('$if2(,,a,b)', result='a'),
        ScriptExample('$if2(, ,b)', result=' '),
        ScriptExample('$if2(,,)', result=''),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_if2(parser, *args):
    for arg in args:
        arg = arg.eval(parser)
        if arg:
            return arg
    return ''


@script_function(
    category=Category.MISCELLANEOUS,
    eval_args=False,
    documentation=N_("Does nothing and returns an empty string. Useful for comments or for disabling a block of code."),
    examples=(ScriptExample('$noop( A comment. )', result=''),),
)
def func_noop(parser, *args):
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$left(text,number)"),
    documentation=N_(
        """Returns the first `number` characters from `text`.
The start is the first character in reading order, so it is displayed on the right
for right-to-left scripts, despite the name of the function.

If `number` is less than 0, it counts from the end instead (for example, `$left(abcd,-1)` returns `abc`).
If `number` is not a valid integer, or is a negative number larger than the length of `text`, an empty string is returned."""
    ),
    examples=(
        ScriptExample('$left(abcd,2)', result='ab'),
        ScriptExample('$left(abcd,-1)', result='abc'),
        ScriptExample('$left(ABC,4)', result='ABC'),
        ScriptExample('$left(ABC,-4)', result=''),
        ScriptExample('$left(ABC,0)', result=''),
    ),
)
def func_left(parser, text, length):
    try:
        return text[: int(length)]
    except ValueError:
        return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$right(text,number)"),
    documentation=N_(
        """Returns the last `number` characters from `text`.
The end is the last character in reading order, so it is displayed on the left
for right-to-left scripts, despite the name of the function.

If `number` is less than 0, it removes that many characters from the start instead (for example, `$right(abcd,-1)` returns `bcd`).
If `number` is not a valid integer, or is a negative number larger than the length of `text`, an empty string is returned."""
    ),
    examples=(
        ScriptExample('$right(abcd,2)', result='cd'),
        ScriptExample('$right(abcd,-1)', result='bcd'),
        ScriptExample('$right(abcd,-5)', result=''),
        ScriptExample('$right(abcd,)', result=''),
    ),
)
def func_right(parser, text, length):
    try:
        length = int(length)
        return text[-length:] if length else ''
    except ValueError:
        return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$lower(text)"),
    documentation=N_("Returns `text` with all letters converted to lower case."),
    examples=(ScriptExample('$lower(tHe houR is upOn uS)', result='the hour is upon us'),),
)
def func_lower(parser, text):
    return text.lower()


@script_function(
    category=Category.TEXT,
    signature=N_("$upper(text)"),
    documentation=N_("Returns `text` with all letters converted to upper case."),
    examples=(ScriptExample('$upper(This text is UPPER case)', result='THIS TEXT IS UPPER CASE'),),
)
def func_upper(parser, text):
    return text.upper()


@script_function(
    category=Category.TEXT,
    signature=N_("$pad(text,length,character[,mode])"),
    documentation=(
        N_("Adds copies of `character` to the beginning of `text`, one for each character missing to reach `length`."),
        N_(
            """`length` is limited to 1000 characters.
`character` is expected to be a single character. A longer value is added in full for each missing character, so the result is longer than `length` (for example, `$pad(abc,5,xy)` returns `xyxyabc`: two characters are missing, so `xy` is added twice)."""
        ),
        N_(
            """If `character` is a string of more than one character, the default behavior can be overridden by the optional `mode` parameter. Valid values for `mode` are '-', '=' and '+'."""
        ),
        N_(
            """If `mode` is '-', copies of `character` are added to the beginning of `text` such that the total length does not exceed `length` (it can be shorter)."""
        ),
        N_(
            """If `mode` is '=', copies of `character` (in full or partially) are added to the beginning of `text` such that the total length is exactly `length`."""
        ),
        N_(
            """If `mode` is '+', copies of `character` are added to the beginning of `text` such that the total length is at least `length` (it can be longer)."""
        ),
        N_("""If `mode` is not specified or is not valid, the default behavior is used."""),
        SharedDoc.Paragraph.LENGTH_NOT_INTEGER,
    ),
    examples=(
        ScriptExample('$pad(7,3,0)', result='007'),
        ScriptExample('$pad(abc,5,xy)', result='xyxyabc'),
        ScriptExample('$pad(abc,5,+)', result='++abc'),
        ScriptExample('$pad(abc,0,+)', result='abc'),
        ScriptExample('$pad(abc,5,)', result='abc'),
        ScriptExample('$pad(abc,x,+)', result=''),
        ScriptExample('$pad(abc,6,xy,-)', result='xyabc'),
        ScriptExample('$pad(abc,6,xy,+)', result='xyxyabc'),
        ScriptExample('$pad(abc,6,xy,=)', result='xyxabc'),
    ),
    since=Since(comment=N_('`mode` parameter added in Picard 3.1')),
)
def func_pad(parser, text, length, character, mode=None):
    try:
        missing = min(int(length), PAD_MAX_LENGTH) - len(text)
    except ValueError:
        return ''

    # Default historical behavior.
    if len(character) < 2 or mode not in {'-', '=', '+'}:
        return character * missing + text

    if mode == '-':
        # Pad with full copies of character, but don't exceed length.
        return character * (missing // len(character)) + text

    if mode == '+':
        # Pad with full copies of character, but allow exceeding length.
        return character * (missing // len(character) + (1 if missing % len(character) > 0 else 0)) + text

    # Pad with full or partial copies of character, such that the total length is exactly `length`.
    return (character * (missing // len(character) + 1))[:missing] + text


@script_function(
    category=Category.TEXT,
    signature=N_("$strip(text)"),
    documentation=(
        N_("Replaces all whitespace in `text` with a single space, and removes spaces from the beginning and end."),
        SharedDoc.Paragraph.WHITESPACE,
    ),
    examples=(ScriptExample('$strip(  a   b  )', result='a b'),),
)
def func_strip(parser, text):
    return re.sub(r"\s+", " ", text).strip()


@script_function(
    category=Category.TEXT,
    signature=N_("$replace(text,search,replace)"),
    documentation=N_("Replaces every occurrence of `search` in `text` with `replace`, and returns the result."),
    examples=(
        ScriptExample('$replace(abcabc,b,x)', result='axcaxc'),
        ScriptExample('$replace(I like cats the best,pig,dog)', result='I like cats the best'),
        ScriptExample('$replace(I like cats the best,cat,)', result='I like s the best'),
        ScriptExample('$replace(Bad replace,,_)', result='_B_a_d_ _r_e_p_l_a_c_e_'),
    ),
)
def func_replace(parser, text, old, new):
    return text.replace(old, new)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$replacemulti(multi,search,replace[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Replaces each element in the multi-value `multi` that exactly matches `search` with `replace`, and returns the resulting multi-value.

Empty elements are kept.

An empty or missing separator, or missing `search`/`replace`, returns `multi` unchanged."""
    ),
    examples=(
        ScriptExample('$setmulti(test,a; b; a)\n$replacemulti(%test%,a,x)', result='x; b; x'),
        ScriptExample('$replacemulti(One; Two; Three,Four,Five)', result='One; Two; Three'),
        ScriptExample('$replacemulti(a|b|a,a,x,|)', result='x|b|x', description=SharedDoc.Example.SEPARATOR),
    ),
    since='2.6.1',
)
def func_replacemulti(parser, multi, search, replace, separator=MULTI_VALUED_JOINER):
    if not multi or not search or replace is None or not separator:
        return multi.eval(parser)

    search = search.eval(parser)
    replace = replace.eval(parser)
    multi_value = MultiValue(parser, multi, separator)
    for n, value in enumerate(multi_value):
        if value == search:
            multi_value[n] = replace

    return str(multi_value)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$in(text,substring)"),
    documentation=N_("Returns true (1) if `text` contains `substring`, otherwise returns an empty string."),
    warnings=(SharedDoc.Warning.WHITESPACE,),
    examples=(
        ScriptExample('$in(ABCDE,CDE)', result='1'),
        ScriptExample('$in(ABCDE,CE)', result=''),
        ScriptExample('$in(ABCDE,cde)', result=''),
        ScriptExample('$in(ABCDE,)', result='1'),
    ),
)
def func_in(parser, text, needle):
    if needle in text:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$inmulti(multi,value[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns true (1) if the multi-value `multi` contains an element that exactly matches `value`, otherwise returns an empty string.

The comparison is case-sensitive."""
    ),
    examples=(
        ScriptExample('$inmulti(a; b; c,b)', result='1'),
        ScriptExample('$inmulti(a; b; c,d)', result=''),
        ScriptExample('$setmulti(foo,One; Two; Three)\n$inmulti(%foo%,two)', result=''),
        ScriptExample('$setmulti(foo,One; Two; Three)\n$inmulti(%foo%,w)', result=''),
        ScriptExample('$inmulti(a|b|c,b,|)', result='1', description=SharedDoc.Example.SEPARATOR),
    ),
    since='1.0',
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_inmulti(parser, haystack, needle, separator=MULTI_VALUED_JOINER):
    """Searches for ``needle`` in ``haystack``, supporting a list variable for
    ``haystack``. If a string is used instead, then a ``separator`` can be
    used to split it. In both cases, it returns true if the resulting list
    contains exactly ``needle`` as a member."""

    needle = needle.eval(parser)
    return func_in(parser, MultiValue(parser, haystack, separator), needle)


@script_function(
    category=Category.TEXT,
    signature=N_("$rreplace(text,pattern,replace)"),
    documentation=N_(
        """Replaces matches of the [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) `pattern` in `text` with `replace`.

If `pattern` is not a valid regular expression, `text` is returned unchanged."""
    ),
    examples=(
        ScriptExample(r'$rreplace(a1b22,\\d+,#)', result='a#b#'),
        ScriptExample('$rreplace(test,[t,)', result='test'),
    ),
)
def func_rreplace(parser, text, old, new):
    try:
        return re.sub(old, new, text)
    except re.error:
        return text


@script_function(
    category=Category.TEXT,
    signature=N_("$rsearch(text,pattern[,group])"),
    documentation=N_(
        """Searches `text` using the [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) `pattern` and returns a matching part.

If `group` is not given or is empty, returns the first capture group that matched something (including an empty match), or the whole match if there are no capture groups.

If `group` is an integer, return the capture group in the position matching this integer.
If `group` is a name, returns the named capture group with that name.

If `pattern` is not a valid regular expression, if it does not match, or if the requested group does not exist, an empty string is returned."""
    ),
    examples=(
        ScriptExample(r'$rsearch(a: 1,a: \(\\d+\))', result='1'),
        ScriptExample(r'$rsearch(a: 2,\(\\w+\): \(\\d+\),1)', result='a'),
        ScriptExample(r'$rsearch(a: 3,\(\\w+\): \(\\d+\),2)', result='3'),
        ScriptExample(r'$rsearch(a: 4,a: \(?P<n>\\d+\),n)', result='4'),
        ScriptExample(r'$rsearch(a: none,a\(: \\d+\)?)', result='a'),
        ScriptExample(r'$rsearch(a: /5,a: \(\\d+\)?/\\d+,1)', result=''),
        ScriptExample('$rsearch(test,x)', result=''),
        ScriptExample(r'$rsearch(test,\(e\).*s)', result='e'),
    ),
    since=Since(comment=N_('`group` parameter added in Picard 3.0')),
)
def func_rsearch(parser, text, pattern, group=None):
    try:
        match_ = re.search(pattern, text)
    except re.error:
        return ''
    if match_:
        if group:
            try:
                group = int(group)
            except ValueError:
                group = group.strip()

            try:
                return match_.group(group) or ''
            except IndexError:
                return ''
        else:
            for value in match_.groups():
                if value is not None:
                    return value
            return match_.group(0)
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$num(number,length)"),
    documentation=(
        N_("Returns `number` formatted as a number with at least `length` digits, adding leading zeros if needed."),
        N_(
            """`length` is limited to 20 digits.
If `number` is not a valid integer, it is treated as 0.
If `length` is negative, no padding is added."""
        ),
        SharedDoc.Paragraph.LENGTH_NOT_INTEGER,
    ),
    examples=(
        ScriptExample('$num(7,3)', result='007'),
        ScriptExample('$num(12,1)', result='12'),
        ScriptExample('$num(123,5)', result='00123'),
        ScriptExample('$num(a,5)', result='00000'),
        ScriptExample('$num(1.23,5)', result='00000'),
        ScriptExample('$num(123,)', result=''),
    ),
)
def func_num(parser, text, length):
    try:
        format_ = "%%0%dd" % max(0, min(int(length), 20))
    except ValueError:
        return ''
    try:
        value = int(_strip_invisible(text))
    except ValueError:
        value = 0
    return format_ % value


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$unset(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Removes the variable `name`, so it no longer has a value.

Wildcards are supported for some tag families: `performer:*`, `comment:*`, and `lyrics:*`.
For example, `$unset(performer:*)` unsets all performer tags."""
    ),
    examples=(ScriptExample('$set(a,x)\n$unset(a)\n$len(%a%)', result='0'),),
)
def func_unset(parser, name):
    name = normalize_tagname(name)
    # Allow wild-card unset for certain keys
    if name in {'performer:*', 'comment:*', 'lyrics:*'}:
        name = name[:-1]
        for key in list(parser.context.keys()):
            if key.startswith(name):
                parser.context.unset(key)
        return ''
    parser.context.unset(name)
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$delete(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Unsets the variable `name` and marks the tag for deletion.

This is like `$unset(name)`, but it also tells Picard to remove the tag from the file when saving.
For example, `$delete(genre)` removes the genre tag from the file."""
    ),
    since='2.1',
)
def func_delete(parser, name):
    parser.context.delete(normalize_tagname(name))
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$set(name,value)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Sets the variable `name` to `value`.

If `value` is empty, the variable is unset (same as `$unset(name)`).

To create a variable that can be used in file naming but will not be written as a tag, start its name with an underscore.
For example, `%something%` creates a "something" tag, but `%_something%` does not."""
    ),
    examples=(
        ScriptExample(
            '$set(a,x)\n$set(a,)\n$len(%a%)',
            result='0',
            description=N_('An empty value unsets the variable.'),
        ),
    ),
)
def func_set(parser, name, value):
    if value:
        parser.context[normalize_tagname(name)] = value
    else:
        func_unset(parser, name)
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$setmulti(name,value[,separator])"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Sets the variable `name` to `value` as a multi-value tag.

The text in `value` is split using `separator` (or "; " if not given), so you can work on a multi-value as plain text and then store it back as separate values."""
    ),
    examples=(ScriptExample('$set(test,A; B)\n$setmulti(test,$lower(%test%))\n$getmulti(%test%,1)', result='b'),),
    since='1.0',
)
def func_setmulti(parser, name, value, separator=MULTI_VALUED_JOINER):
    return func_set(parser, name, value.split(separator) if value and separator else value)


@script_function(
    category=Category.TEXT,
    signature=N_("$get(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Returns the value of the variable `name`. This is the same as writing `%name%`.

If `name` does not exist, an empty string is returned.
If `name` contains another variable (for example `%other%`), that variable's value is used as the name to look up."""
    ),
    examples=(
        ScriptExample(
            '$set(a,b)\n$set(b,c)\n$get(%a%)',
            result='c',
            description=N_('`%a%` is `b`, so this returns the value of the variable `b`.'),
        ),
        ScriptExample('$set(foo,This is foo)\n$get(foo)', result='This is foo'),
        ScriptExample('$get(baz)', result=''),
    ),
)
def func_get(parser, name):
    """Returns the variable ``name`` (equivalent to ``%name%``)."""
    return parser.context.get(normalize_tagname(name), "")


@script_function(
    category=Category.TEXT,
    signature=N_("$get_new(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Returns the value of the variable `name` from the new metadata only (from MusicBrainz or set by a script).

Values that exist only in the file's original tags are ignored.

This is useful when you need to know whether MusicBrainz (or a script) actually provided a value.
If a file is matched to a track, `%name%` may still return a value from the file's existing tags even when MusicBrainz did not provide one."""
    ),
    examples=(
        ScriptExample(
            '$if($get_new(composer),,$set(composer,$if2(%lyricist%,%writer%,%arranger%)))',
            description=N_(
                'Set the composer from other fields only if MusicBrainz did not provide one, regardless of what composer tag the file originally had.'
            ),
        ),
        ScriptExample('$get_new(foo)', result='baz', description=SharedDoc.Example.NEW_ORIGINAL, no_test=True),
    ),
    since='3.0',
)
def func_get_new(parser, name):
    """Returns the variable from new (primary/track) metadata only."""
    return parser.context.get_new(normalize_tagname(name), "")


@script_function(
    category=Category.TEXT,
    signature=N_("$get_original(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Returns the value of the variable `name` from the file's original metadata only.

Values from MusicBrainz or from scripts are ignored.

This is useful when you want to use the file's existing tag value, no matter what MusicBrainz provided."""
    ),
    examples=(
        ScriptExample('$set(original_artist,$get_original(artist))'),
        ScriptExample('$get_original(foo)', result='bar', description=SharedDoc.Example.NEW_ORIGINAL, no_test=True),
    ),
    since='3.0',
)
def func_get_original(parser, name):
    """Returns the variable from original (file) metadata only."""
    return parser.context.get_original(normalize_tagname(name), "")


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$copy(new,old)"),
    notes=(SharedDoc.Note.NEW_OLD,),
    documentation=N_(
        """Copies the value of variable `old` to variable `new`.

Unlike `$set(new,%old%)`, this keeps multi-value tags as separate values instead of flattening them into one string."""
    ),
    examples=(
        ScriptExample('$setmulti(a,x; y)\n$copy(b,a)\n$lenmulti(%b%)', result='2'),
        ScriptExample('$set(target,old)\n$set(source,new)\n$copy(target,source)\n%target%', result='new'),
    ),
    since='0.9',
)
def func_copy(parser, new, old):
    new = normalize_tagname(new)
    old = normalize_tagname(old)
    parser.context[new] = parser.context.getall(old)[:]
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$copymerge(new,old[,keep_duplicates])"),
    notes=(SharedDoc.Note.NEW_OLD,),
    documentation=N_(
        """Merges the values from variable `old` into variable `new`.

The values from `old` are added to the end of `new`, and duplicates are removed while keeping the original order.
Like `$copy`, this keeps multi-value tags as separate values. Both `new` and `old` are handled as multi-value variables.

If `keep_duplicates` is set to any non-empty value (including "0"), duplicates are kept."""
    ),
    examples=(
        ScriptExample('$setmulti(a,x; y)\n$setmulti(b,y; z)\n$copymerge(a,b)\n%a%', result='x; y; z'),
        ScriptExample(
            '$set(target,zero)\n$setmulti(source,one; two)\n$copymerge(target,source)\n%target%',
            result='zero; one; two',
        ),
        ScriptExample(
            '$setmulti(a,x; y)\n$setmulti(b,y; z)\n$copymerge(a,b,1)\n%a%',
            result='x; y; y; z',
            description=N_('Keep the duplicates.'),
        ),
    ),
    since='1.0',
)
def func_copymerge(parser, new, old, keep_duplicates=False):
    new = normalize_tagname(new)
    old = normalize_tagname(old)
    newvals = parser.context.getall(new)
    oldvals = parser.context.getall(old)
    parser.context[new] = newvals + oldvals if keep_duplicates else uniqify(newvals + oldvals)
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$trim(text[,characters])"),
    documentation=(
        N_("Removes leading and trailing characters from `text`."),
        N_(
            """The optional second parameter `characters` specifies the characters to trim instead of whitespaces.
Each of them is removed from both ends of `text`, whatever their order in `characters`."""
        ),
        N_("If `characters` is not given, whitespace is removed."),
        SharedDoc.Paragraph.WHITESPACE,
    ),
    examples=(
        ScriptExample('$trim(  a )', result='a'),
        ScriptExample('$trim(--a-,-)', result='a'),
        ScriptExample('$trim(x__Trimmed__y,_x)', result='Trimmed__y'),
    ),
)
def func_trim(parser, text, characters=None):
    if characters:
        return text.strip(characters)
    else:
        return text.strip()


@script_function(
    category=Category.MATHEMATICAL,
    signature=N_("$add(x,y,…)"),
    documentation=(
        N_("Adds numbers together."),
        SharedDoc.Paragraph.ARITHMETIC_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$add(1,2,3)', result='6', description=N_('This is `1 + 2 + 3`.')),
        ScriptExample('$add(20,-15)', result='5'),
        ScriptExample('$add(20,10,3,)', result=''),
        ScriptExample('$add(20,10,3.5)', result=''),
    ),
)
def func_add(parser, x, y, *args):
    try:
        return _compute_int(operator.add, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    signature=N_("$sub(x,y,…)"),
    documentation=(
        N_("Subtracts numbers in order."),
        SharedDoc.Paragraph.ARITHMETIC_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$sub(10,3,2)', result='5', description=N_('This is `10 - 3 - 2`.')),
        ScriptExample('$sub(20,-15)', result='35'),
        ScriptExample('$sub(20,10,3,)', result=''),
        ScriptExample('$sub(20,10,3.5)', result=''),
    ),
)
def func_sub(parser, x, y, *args):
    try:
        return _compute_int(operator.sub, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    signature=N_("$div(x,y,…)"),
    documentation=(
        N_("Divides numbers in order and returns the integer result (rounded down)."),
        SharedDoc.Paragraph.DIVISION_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$div(10,3,2)', result='1', description=N_('This is `(10 / 3) / 2`, so `3 / 2`.')),
        ScriptExample('$div(10,-3)', result='-4'),
        ScriptExample('$div(10,2,0)', result=''),
        ScriptExample('$div(10,2,1.5)', result=''),
    ),
)
def func_div(parser, x, y, *args):
    try:
        return _compute_int(operator.floordiv, x, y, *args)
    except ValueError:
        return ''
    except ZeroDivisionError:
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    signature=N_("$mod(x,y,…)"),
    documentation=(
        N_("Returns the remainder after dividing numbers in order."),
        SharedDoc.Paragraph.DIVISION_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$mod(34,20,6)', result='2', description=N_("This is `((34 % 20) % 6)`, so `14 % 6`.")),
        ScriptExample('$mod(10,-3)', result='-2'),
        ScriptExample('$mod(-13,10)', result='7'),
        ScriptExample('$mod(51,3,0)', result=''),
        ScriptExample('$mod(10,3.5)', result=''),
    ),
)
def func_mod(parser, x, y, *args):
    try:
        return _compute_int(operator.mod, x, y, *args)
    except (ValueError, ZeroDivisionError):
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    signature=N_("$mul(x,y,…)"),
    documentation=(
        N_("Multiplies numbers together."),
        SharedDoc.Paragraph.ARITHMETIC_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$mul(2,3,4)', result='24', description=N_('This is `2 * 3 * 4`.')),
        ScriptExample('$mul(1,-2,3)', result='-6'),
        ScriptExample('$mul(1,2,0)', result='0'),
        ScriptExample('$mul(1,2.5)', result=''),
        ScriptExample('$mul(1,2,)', result=''),
    ),
)
def func_mul(parser, x, y, *args):
    try:
        return _compute_int(operator.mul, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$or(x,y,…)"),
    documentation=(
        N_("Returns true (1) if any argument is not empty. Otherwise returns an empty string."),
        SharedDoc.Paragraph.TWO_OR_MORE_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$or(,0)', result='1'),
        ScriptExample('$or(,)', result=''),
        ScriptExample('$or(,$lt(4,5))', result='1'),
        ScriptExample('$or(,, )', result='1'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_or(parser, x, y, *args):
    if _compute_logic(any, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$and(x,y,…)"),
    documentation=(
        N_("Returns true (1) if all arguments are not empty. Otherwise returns an empty string."),
        SharedDoc.Paragraph.TWO_OR_MORE_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$and(a,0)', result='1'),
        ScriptExample('$and(a,)', result=''),
        ScriptExample('$and(a,$lt(4,5))', result='1'),
        ScriptExample('$and(a,$gt(4,5))', result=''),
        ScriptExample('$and(a, )', result='1'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_and(parser, x, y, *args):
    if _compute_logic(all, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$not(x)"),
    documentation=N_("Returns true (1) if `x` is empty. Otherwise returns an empty string."),
    examples=(
        ScriptExample('$not(0)', result='', description=N_('Only an empty value is false: `0` is not empty.')),
        ScriptExample('$not(%a%)', result='1', description=N_('A variable which is not set is empty.')),
        ScriptExample('$not( )', result=''),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_not(parser, x):
    if not x:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq(x,y)"),
    documentation=N_("Returns true (1) if `x` is exactly equal to `y`. Otherwise returns an empty string."),
    examples=(
        ScriptExample('$eq(a,a)', result='1'),
        ScriptExample('$eq(a,)', result=''),
        ScriptExample('$eq(a,A)', result='', description=N_('The comparison is case-sensitive.')),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_eq(parser, x, y):
    if x == y:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne(x,y)"),
    documentation=N_("Returns true (1) if `x` is not equal to `y`. Otherwise returns an empty string."),
    examples=(
        ScriptExample('$ne(a,A)', result='1', description=N_('The comparison is case-sensitive.')),
        ScriptExample('$ne(a,a)', result=''),
        ScriptExample('$ne(a,)', result='1'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_ne(parser, x, y):
    if x != y:
        return '1'
    else:
        return ''


def _cmp(op, x, y, _type):
    """Compare x vs y using op method and specified _type
    op is expected to be a method from operator module
    """
    if not _type:
        _type = 'auto'
    _typer = None
    if _type == 'auto':
        _type = 'text'
        for _test_type in (int, float):
            try:
                _type = (_test_type(_strip_invisible(x)), _test_type(_strip_invisible(y)))
                _type = _test_type.__name__
                break
            except ValueError:
                pass
    if _type == 'text':
        return '1' if op(x, y) else ""
    elif _type == 'nocase':
        return '1' if op(x.lower(), y.lower()) else ""
    elif _type == 'float':
        _typer = float
    elif _type == 'int':
        _typer = int
    if _typer is not None:
        try:
            if op(_typer(_strip_invisible(x)), _typer(_strip_invisible(y))):
                return '1'
        except ValueError:
            pass
    return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$lt(x,y[,type])"),
    documentation=(
        N_("Returns true (1) if `x` is less than `y`. Otherwise returns an empty string."),
        SharedDoc.Paragraph.COMPARE_TYPE,
    ),
    examples=(
        ScriptExample('$lt(2,10)', result='1'),
        ScriptExample('$lt(6,6)', result=''),
        ScriptExample('$lt(6.5,6.6)', result='1'),
        ScriptExample('$lt(6,a)', result='1'),
        ScriptExample('$lt(4,6.1,int)', result=''),
        ScriptExample('$lt(4,4.1,float)', result='1'),
        ScriptExample('$lt(A,a,text)', result='1'),
        ScriptExample('$lt(a,B,nocase)', result='1'),
        ScriptExample('$lt(2,10,text)', result='', description=N_('Compare as text: "10" is before "2".')),
    ),
)
def func_lt(parser, x, y, _type=None):
    return _cmp(operator.lt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$lte(x,y[,type])"),
    documentation=(
        N_("Returns true (1) if `x` is less than or equal to `y`. Otherwise returns an empty string."),
        SharedDoc.Paragraph.COMPARE_TYPE,
    ),
    examples=(
        ScriptExample('$lte(2,10)', result='1'),
        ScriptExample('$lte(6,6)', result='1'),
        ScriptExample('$lte(6.5,6.6)', result='1'),
        ScriptExample('$lte(6,a)', result='1'),
        ScriptExample('$lte(4,6.1,int)', result=''),
        ScriptExample('$lte(4,4.1,float)', result='1'),
        ScriptExample('$lte(A,a,text)', result='1'),
        ScriptExample('$lte(a,B,nocase)', result='1'),
        ScriptExample('$lte(2,10,text)', result='', description=N_('Compare as text: "10" is before "2".')),
    ),
)
def func_lte(parser, x, y, _type=None):
    return _cmp(operator.le, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gt(x,y[,type])"),
    documentation=(
        N_("Returns true (1) if `x` is greater than `y`. Otherwise returns an empty string."),
        SharedDoc.Paragraph.COMPARE_TYPE,
    ),
    examples=(
        ScriptExample('$gt(10,9)', result='1'),
        ScriptExample('$gt(6,6)', result=''),
        ScriptExample('$gt(6.6,6.5)', result='1'),
        ScriptExample('$gt(a,6)', result='1'),
        ScriptExample('$gt(6.1,4,int)', result=''),
        ScriptExample('$gt(4.1,4,float)', result='1'),
        ScriptExample('$gt(a,A,text)', result='1'),
        ScriptExample('$gt(B,a,nocase)', result='1'),
        ScriptExample('$gt(10,9,text)', result='', description=N_('Compare as text: "10" is before "9".')),
    ),
)
def func_gt(parser, x, y, _type=None):
    return _cmp(operator.gt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gte(x,y[,type])"),
    documentation=(
        N_("Returns true (1) if `x` is greater than or equal to `y`. Otherwise returns an empty string."),
        SharedDoc.Paragraph.COMPARE_TYPE,
    ),
    examples=(
        ScriptExample('$gte(a,A,nocase)', result='1', description=N_('Compare as text, ignoring case.')),
        ScriptExample('$gte(a,B,nocase)', result=''),
        ScriptExample('$gte(6,6)', result='1'),
        ScriptExample('$gte(6.6,6.5)', result='1'),
        ScriptExample('$gte(a,6)', result='1'),
        ScriptExample('$gte(6.1,4,int)', result=''),
        ScriptExample('$gte(4.1,4,float)', result='1'),
        ScriptExample('$gte(A,a,text)', result=''),
    ),
)
def func_gte(parser, x, y, _type=None):
    return _cmp(operator.ge, x, y, _type)


@script_function(
    category=Category.TEXT,
    signature=N_("$len(text)"),
    documentation=N_("Returns the number of characters in `text`."),
    examples=(
        ScriptExample('$len(ABC)', result='3'),
        ScriptExample('$len(%foo%)', result='0'),
    ),
)
def func_len(parser, text):
    return str(len(text))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$lenmulti(multi[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_("""Returns the number of elements in the multi-value `multi`."""),
    examples=(
        ScriptExample('$lenmulti(A; B; C)', result='3'),
        ScriptExample('$lenmulti(A:A; B:B; C:C,:)', result='4'),
        ScriptExample('$lenmulti(,)', result='0'),
        ScriptExample('$lenmulti(a|b|c,|)', result='3', description=SharedDoc.Example.SEPARATOR),
        ScriptExample('$set(foo,A; B; C)\n$lenmulti(%foo%)', result='1', description=SharedDoc.Example.SINGLE_VALUE),
    ),
)
def func_lenmulti(parser, multi, separator=MULTI_VALUED_JOINER):
    return str(len(MultiValue(parser, multi, separator)))


@script_function(
    category=Category.MULTI_VALUE,
    signature=N_("$performer([pattern[,join]])"),
    documentation=N_(
        """Returns the performers whose performance type matches `pattern`, joined together with `join`.
If `join` is not given, the performers are joined with ", ".

You can use a regular expression in the form `/pattern/flags`. `flags` is optional.
Currently the only supported flag is `i` (ignore case).

For example, `$performer(/^guitars?\\$/i)` matches "guitar" or "Guitars", but not "bass guitar".
In a script, `$` must be escaped as `\\$`."""
    ),
    examples=(
        ScriptExample(
            '$set(performer:guitar,A)\n$set(performer:bass guitar,B)\n$performer(guitar)',
            result='A, B',
            description=N_('Without slashes, `pattern` matches anywhere in the performance type.'),
        ),
        ScriptExample(
            '$set(performer:guitar,A)\n$set(performer:bass guitar,B)\n$performer(/^guitars?\\$/i)',
            result='A',
            description=N_('A regular expression can match the whole performance type: "bass guitar" is ignored.'),
        ),
        ScriptExample('$set(performer:guitar,A)\n$set(performer:bass guitar,B)\n$performer(guitar,; )', result='A; B'),
        ScriptExample('$set(performer:guitar,A)\n$set(performer:bass guitar,B)\n$performer(Guitar)', result=''),
        ScriptExample('$set(performer:guitar,A)\n$set(performer:bass guitar,B)\n$performer(/Guitar/i)', result='A, B'),
    ),
    since='0.10',
)
def func_performer(parser, pattern="", join=", "):
    values = []
    try:
        regex = pattern_as_regex(pattern, allow_wildcards=False)
    except re.error:
        return ''
    for name, value in parser.context.items():
        if name.startswith("performer:"):
            name, performance = name.split(':', 1)
            if regex.search(performance):
                values.append(value)
    return join.join(values)


@script_function(
    category=Category.INFORMATION,
    eval_args=False,
    documentation=(
        N_("Returns the number of tracks in the release that are matched to files."),
        SharedDoc.Paragraph.FILE_NAMING_ONLY,
    ),
    since='0.12',
    examples=(
        ScriptExample(
            '$matchedtracks()',
            result='3',
            description=N_('When three tracks of the album have files.'),
            no_test=True,
        ),
    ),
)
def func_matchedtracks(parser):
    # only works in file naming scripts, always returns zero in tagging scripts
    file = parser.file
    if file and file.parent_item and getattr(file.parent_item, 'album', None):
        return str(parser.file.parent_item.album.get_num_matched_tracks())
    return '0'


@script_function(
    category=Category.CONDITIONAL,
    documentation=(
        N_("Returns true (1) if every track in the album is matched to a single file."),
        SharedDoc.Paragraph.FILE_NAMING_ONLY,
    ),
    examples=(
        ScriptExample(
            '$is_complete()',
            result='1',
            description=N_('When each track of the album has exactly one file.'),
            no_test=True,
        ),
    ),
)
def func_is_complete(parser):
    # only works in file naming scripts, always returns zero in tagging scripts
    file = parser.file
    if (
        file
        and file.parent_item
        and hasattr(file.parent_item, 'album')
        and file.parent_item.album
        and file.parent_item.album.is_complete()
    ):
        return '1'
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$firstalphachar(text[,nonalpha])"),
    documentation=N_(
        """Returns the first character of `text`, converted to upper case if it is a letter.

If `text` is empty or its first character is not a letter, `nonalpha` is returned instead.
If `nonalpha` is not given, "#" is used."""
    ),
    examples=(
        ScriptExample('$firstalphachar(abc)', result='A'),
        ScriptExample('$firstalphachar(1abc)', result='#'),
        ScriptExample('$firstalphachar(1abc,0)', result='0'),
        ScriptExample('$firstalphachar(***,)', result=''),
        ScriptExample('$firstalphachar(***,non-alpha)', result='non-alpha'),
    ),
    since='0.12',
)
def func_firstalphachar(parser, text, nonalpha="#"):
    if not text:
        return nonalpha
    firstchar = text[0]
    if firstchar.isalpha():
        return firstchar.upper()
    else:
        return nonalpha


@script_function(
    category=Category.TEXT,
    signature=N_("$initials(text[,include_numbers])"),
    documentation=N_(
        """Returns the first letter of each word in `text`.

By default, only alphabetic characters are kept.
If `include_numbers` is set to any non-empty value, numeric words are also kept in full."""
    ),
    examples=(
        ScriptExample('$initials(ab cd ef)', result='ace'),
        ScriptExample('$initials(This is a 123 test)', result='Tiat'),
        ScriptExample('$initials(This is a 123 test,1)', result='Tia123t'),
        ScriptExample('$initials(Some album volume 20,1)', result='Sav20'),
    ),
    since='0.12',
)
def func_initials(parser, text, include_numbers=""):
    if include_numbers:
        return ''.join(a if a.isdigit() else a[:1] for a in text.split(" ") if a.isdigit() or a[:1].isalpha())
    return ''.join(a[:1] for a in text.split(" ") if a[:1].isalpha())


@script_function(
    category=Category.TEXT,
    signature=N_("$firstwords(text,length)"),
    documentation=(
        N_("Shortens `text` to whole words, so the result is no longer than `length` characters."),
        N_(
            """If `length` is positive, the result is taken from the beginning of `text`.
If `length` is negative, that many characters are removed from the end, and any cut-off word at the new end is also removed."""
        ),
        SharedDoc.Paragraph.LENGTH_NOT_INTEGER,
    ),
    examples=(
        ScriptExample('$firstwords(ab cd ef,5)', result='ab cd'),
        ScriptExample('$firstwords(ab cd ef,4)', result='ab'),
        ScriptExample('$firstwords(Once upon a time,3)', result=''),
        ScriptExample('$firstwords(Once upon a time,7)', result='Once'),
        ScriptExample('$firstwords(Once upon a time,-3)', result='Once upon a'),
    ),
    since='0.12',
)
def func_firstwords(parser, text, length):
    try:
        length = int(length)
    except ValueError:
        length = 0
    if len(text) <= length:
        return text
    else:
        try:
            if text[length] == ' ':
                return text[:length].rstrip()
            return text[:length].rpartition(' ')[0].rstrip()
        except IndexError:
            return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$startswith(text,prefix)"),
    documentation=N_("""Returns true (1) if `text` starts with `prefix`. Otherwise returns an empty string."""),
    since='1.4',
    warnings=(SharedDoc.Warning.WHITESPACE,),
    examples=(
        ScriptExample('$startswith(The time is now.,The time)', result='1'),
        ScriptExample('$startswith(The time is now.,The TIME)', result=''),
        ScriptExample('$startswith(The time is now.,)', result='1'),
    ),
)
def func_startswith(parser, text, prefix):
    if text.startswith(prefix):
        return '1'
    return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$endswith(text,suffix)"),
    documentation=N_("""Returns true (1) if `text` ends with `suffix`. Otherwise returns an empty string."""),
    since='1.4',
    warnings=(SharedDoc.Warning.WHITESPACE,),
    examples=(
        ScriptExample('$endswith(The time is now,is now)', result='1'),
        ScriptExample('$endswith(The time is now,is NOW)', result=''),
        ScriptExample('$endswith(The time is now,)', result='1'),
    ),
)
def func_endswith(parser, text, suffix):
    if text.endswith(suffix):
        return '1'
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$truncate(text,length)"),
    documentation=N_(
        """Shortens `text` to at most `length` characters.

Any spaces at the end of the result are removed.
If `length` is negative, that many characters are removed from the end instead.
If `length` is not a valid integer, `text` is returned unchanged."""
    ),
    examples=(
        ScriptExample('$truncate(abcdef,3)', result='abc'),
        ScriptExample('$truncate(ab cd,3)', result='ab'),
        ScriptExample('$truncate(Once upon a time,-3)', result='Once upon a t'),
        ScriptExample('$truncate(Once upon a time,0)', result=''),
    ),
    since='0.12',
)
def func_truncate(parser, text, length):
    try:
        length = int(length)
    except ValueError:
        length = None
    return text[:length].rstrip()


@script_function(
    category=Category.TEXT,
    signature=N_("$swapprefix(text[,prefix1,prefix2,…])"),
    documentation=(
        N_("Moves a matching prefix from the beginning of `text` to the end."),
        N_(
            "If `text` starts with one of the listed prefixes followed by a space, "
            'that prefix is moved to the end (for example, "The Artist" becomes "Artist, The").'
        ),
        SharedDoc.Paragraph.PREFIX_MATCHING,
    ),
    examples=(
        ScriptExample('$swapprefix(a b,a,c)', result='b, a'),
        ScriptExample('$swapprefix(The Beatles)', result='Beatles, The'),
        ScriptExample('$set(albumartist,Le Butcherettes)\n$swapprefix(%albumartist%)', result='Le Butcherettes'),
        ScriptExample(
            '$set(albumartist,Le Butcherettes)\n$swapprefix(%albumartist%,A,An,The,Le)',
            result='Butcherettes, Le',
        ),
    ),
    since=Since('1.3', N_('previously as a plugin since Picard 0.13')),
)
def func_swapprefix(parser, text, *prefixes):
    # Inspired by the swapprefix plugin by Philipp Wolfer.

    text, prefix = _delete_prefix(parser, text, *prefixes)
    if prefix != '':
        return text + ', ' + prefix
    return text


@script_function(
    category=Category.TEXT,
    signature=N_("$delprefix(text[,prefix1,prefix2,…])"),
    documentation=(
        N_("Removes a matching prefix from the beginning of `text`."),
        N_("If `text` starts with one of the listed prefixes followed by a space, that prefix is removed."),
        SharedDoc.Paragraph.PREFIX_MATCHING,
    ),
    examples=(
        ScriptExample('$delprefix(a b,a,c)', result='b'),
        ScriptExample('$delprefix(The Beatles)', result='Beatles'),
        ScriptExample('$delprefix(THE Beatles)', result='THE Beatles'),
        ScriptExample('$delprefix(THE Beatles,THE)', result='Beatles'),
    ),
    since='1.3',
)
def func_delprefix(parser, text, *prefixes):
    # Inspired by the swapprefix plugin by Philipp Wolfer.

    return _delete_prefix(parser, text, *prefixes)[0]


@script_function(
    category=Category.TEXT,
    signature=N_("$swapprefix_lang(text[,lang1,lang2,…])"),
    documentation=(
        N_("Moves a language-specific prefix from the beginning of `text` to the end."),
        SharedDoc.Paragraph.PREFIX_LANG_MATCHING,
    ),
    examples=(
        ScriptExample('$swapprefix_lang(Le Monde,fra)', result='Monde, Le'),
        ScriptExample('$swapprefix_lang(L’Étranger,fra)', result='Étranger, L’'),
        ScriptExample('$swapprefix_lang(Der Spiegel,_all)', result='Spiegel, Der'),
        ScriptExample('$swapprefix_lang(An Example,eng)', result='Example, An'),
    ),
    since='3.1',
)
def func_swapprefix_lang(parser, text, *langs):
    text, prefix = _delete_prefix_for_langs(parser, text, *langs)
    if prefix != '':
        return text + ', ' + prefix
    return text


@script_function(
    category=Category.TEXT,
    signature=N_("$delprefix_lang(text[,lang1,lang2,…])"),
    documentation=(
        N_("Removes a language-specific prefix from the beginning of `text`."),
        SharedDoc.Paragraph.PREFIX_LANG_MATCHING,
    ),
    examples=(
        ScriptExample('$delprefix_lang(Le Monde,fra)', result='Monde'),
        ScriptExample('$delprefix_lang(L’Étranger,fra)', result='Étranger'),
        ScriptExample('$delprefix_lang(Der Spiegel,_all)', result='Spiegel'),
        ScriptExample('$delprefix_lang(An Example,eng)', result='Example'),
    ),
    since='3.1',
)
def func_delprefix_lang(parser, text, *langs):
    return _delete_prefix_for_langs(parser, text, *langs)[0]


def _delete_prefix(parser, text, *prefixes):
    """
    Worker function to delete the specified prefixes.
    Returns remaining string and deleted part separately.
    If no prefix is specified 'A' and 'The' are used.
    """
    # Inspired by the swapprefix plugin by Philipp Wolfer.

    if not prefixes:
        prefixes = DEFAULT_PREFIXES
    text = text.strip()
    rx = '(' + r'\s+)|('.join(map(re.escape, prefixes)) + r'\s+)'
    match_ = re.match(rx, text)
    if match_:
        pref = match_.group()
        return text[len(pref) :], pref.strip()
    return text, ''


def _prefix_pattern(prefix):
    escaped = re.escape(prefix)
    if prefix.endswith(("'", "’")):
        return f'({escaped}\\s*(?=\\w))'
    return f'({escaped}\\s+)'


def _split_script_values(values):
    items = []
    for value in values:
        for part in str(value).split(';'):
            part = part.strip()
            if part:
                items.append(part)
    return items


def _normalize_language_code(value):
    code = str(value).strip().lower().replace('-', '_')
    if not code:
        return ''
    if code in LOCALE_TO_ISO_639_3:
        return LOCALE_TO_ISO_639_3[code]
    primary = code.split('_', 1)[0]
    if primary in LOCALE_TO_ISO_639_3:
        return LOCALE_TO_ISO_639_3[primary]
    return code


def _ui_locale_language():
    locale = ''
    try:
        config = get_config()
    except RuntimeError:
        config = None
    if config is not None:
        locale = config.setting['ui_language'] or ''
    if not locale:
        locale = QLocale.system().name()
    return _normalize_language_code(locale)


def _metadata_languages(parser):
    codes = []
    for tag in ('language', '~releaselanguage'):
        for value in parser.context.getall(tag):
            code = _normalize_language_code(value)
            if code:
                codes.append(code)
    return uniqify(codes)


def _resolve_lang_codes(parser, langs, valid_codes):
    if not langs:
        codes = [c for c in _metadata_languages(parser) if c in valid_codes]
        return codes or ['eng']
    resolved = []
    for lang in _split_script_values(langs):
        keyword = lang.lower()
        if keyword == '_all':
            return list(valid_codes)
        if keyword == '_metadata':
            resolved.extend(c for c in _metadata_languages(parser) if c in valid_codes)
        elif keyword == '_auto':
            ui_lang = _ui_locale_language()
            if ui_lang in valid_codes:
                resolved.append(ui_lang)
        else:
            code = _normalize_language_code(lang)
            if code in valid_codes:
                resolved.append(code)
    return uniqify(resolved)


def _delete_prefix_lang_with_list(text, prefixes):
    text = text.strip()
    prefixes = tuple(p for p in prefixes if p)
    if not text or not prefixes:
        return text, ''
    rx = '|'.join(_prefix_pattern(p) for p in prefixes)
    match_ = re.match(rx, text)
    if match_:
        pref = match_.group()
        return text[len(pref) :], pref.strip()
    return text, ''


def _delete_prefix_for_langs(parser, text, *langs):
    codes = _resolve_lang_codes(parser, langs, LANGUAGE_PREFIXES)
    prefixes = []
    for code in codes:
        prefixes.extend(LANGUAGE_PREFIXES[code])
    return _delete_prefix_lang_with_list(text, uniqify(prefixes))


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq_any(x,a1,a2,…)"),
    documentation=(
        N_("Returns true (1) if `x` is equal to any one of `a1`, `a2`, and so on. Otherwise returns an empty string."),
        N_("This is the same as checking equality against each value with `$or($eq(x,a1),$eq(x,a2),…)`."),
        SharedDoc.Paragraph.NO_VALUES_FALSE,
    ),
    examples=(
        ScriptExample('$eq_any(a,b,a)', result='1'),
        ScriptExample('$eq_any(a,b,c)', result=''),
        ScriptExample('$eq_any(A,a,b,c)', result=''),
        ScriptExample('$eq_any(,,,)', result='1'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_eq_any(parser, x, *args):
    # Inspired by the eq2 plugin by Brian Schweitzer.
    return '1' if x in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne_all(x,a1,a2,…)"),
    documentation=(
        N_("Returns true (1) if `x` is not equal to any of `a1`, `a2`, and so on. Otherwise returns an empty string."),
        N_("This is the same as checking inequality against each value with `$and($ne(x,a1),$ne(x,a2),…)`."),
        SharedDoc.Paragraph.NO_VALUES_TRUE,
    ),
    examples=(
        ScriptExample('$ne_all(a,b,c)', result='1'),
        ScriptExample('$ne_all(a,b,a)', result=''),
        ScriptExample('$ne_all(A,a,a,a)', result='1'),
        ScriptExample('$ne_all(,,,)', result=''),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_ne_all(parser, x, *args):
    # Inspired by the ne2 plugin by Brian Schweitzer.
    return '1' if x not in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq_all(x,a1,a2,…)"),
    documentation=(
        N_(
            "Returns true (1) if `x` is equal to every value (`a1`, `a2`, and so on). Otherwise returns an empty string."
        ),
        N_("This is the same as checking equality against each value with `$and($eq(x,a1),$eq(x,a2),…)`."),
        SharedDoc.Paragraph.NO_VALUES_TRUE,
    ),
    examples=(
        ScriptExample('$eq_all(a,a,a)', result='1'),
        ScriptExample('$eq_all(a,a,b)', result=''),
        ScriptExample('$eq_all(A,a,A,A)', result=''),
        ScriptExample('$eq_all(,,,)', result='1'),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_eq_all(parser, x, *args):
    for i in args:
        if x != i:
            return ''
    return '1'


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne_any(x,a1,a2,…)"),
    documentation=(
        N_(
            "Returns true (1) if `x` is different from at least one of `a1`, `a2`, and so on. Otherwise returns an empty string."
        ),
        N_("This is the same as checking inequality against each value with `$or($ne(x,a1),$ne(x,a2),…)`."),
        SharedDoc.Paragraph.NO_VALUES_FALSE,
    ),
    examples=(
        ScriptExample('$ne_any(a,a,b)', result='1'),
        ScriptExample('$ne_any(a,a,a)', result=''),
        ScriptExample('$ne_any(A,a,A,A)', result='1'),
        ScriptExample('$ne_any(,,,)', result=''),
    ),
    warnings=(SharedDoc.Warning.WHITESPACE,),
)
def func_ne_any(parser, x, *args):
    return func_not(parser, func_eq_all(parser, x, *args))


@script_function(
    category=Category.TEXT,
    signature=N_("$title(text[,word1,word2,…])"),
    documentation=N_(
        """Returns `text` with the first letter of every word capitalized.

Other characters are left unchanged.

If optional `word1, word2, …` arguments are given, those words are kept lowercase when they are not the first or last word of a title or major punctuation segment (`:`, `?`, `!`, `—`, `：`, `？`, `！`)."""
    ),
    examples=(
        ScriptExample('$title(aBc deF ghi)', result='ABc DeF Ghi'),
        ScriptExample('$title(the lord of the rings,of,the)', result='The Lord of the Rings'),
        ScriptExample('$set(album,$title(%album%))'),
        ScriptExample('$title(THIS TEXT IS ALL CAPITALS)', result='THIS TEXT IS ALL CAPITALS'),
        ScriptExample('$title($lower(THIS TEXT IS ALL CAPITALS))', result='This Text Is All Capitals'),
    ),
    since='2.1',
)
def func_title(parser, text, *lowercase_words):
    words = _split_script_values(lowercase_words) if lowercase_words else None
    return titlecase(text, words)


def _lowercase_words_for_languages(codes):
    words = set()
    for code in codes:
        if code in TITLECASE_LOWERCASE_WORDS:
            words.update(TITLECASE_LOWERCASE_WORDS[code])
    return words


@script_function(
    category=Category.TEXT,
    signature=N_("$title_lang(text[,lang1,lang2,…])"),
    documentation=N_(
        """Returns `text` converted to title case using language-specific rules for minor words.

Language arguments can be ISO 639-3 codes (such as `eng`, `fra`, `deu`), locale codes (such as `fr`, `de_DE`), or special keywords:

- `_metadata`: languages from `%language%` and `%_releaselanguage%`
- `_auto`: the user interface language (or system locale if unset)
- `_all`: all defined languages (if `_all` appears anywhere in the list, all defined languages are used)

If no languages are given, `_metadata` is used, falling back to English (`eng`) if no supported language is found.
If explicit languages are given and none are supported, no minor-word lowercase rules are applied (matching `$title()`).

For all supported Latin-script languages, words are kept lowercase only between the first and last words of a title or major punctuation segment (`:`, `?`, `!`, `—`, `：`, `？`, `！`).
Unicase scripts (such as Japanese and Chinese) are left unchanged.
Quoted segments and part-of-speech distinctions (such as prepositions used as adverbs like "Plug In Baby") are not detected automatically.
Elided articles with an apostrophe (such as French `l'amour` or Italian `dell'amore`) are treated as a single word and are not split or lowercased mid-title.

Note: The built-in minor-word lists are best-effort. Matching also checks unaccented forms for accented minor words (to support ASCII-converted tags), which increases the risk of false matches across languages when using `_all` or combining multiple languages."""
    ),
    examples=(
        ScriptExample('$title_lang(the lord of the rings,eng)', result='The Lord of the Rings'),
        ScriptExample('$title_lang(le seigneur des anneaux,fra)', result='Le Seigneur des Anneaux'),
        ScriptExample('$title_lang(live: the best of it,eng)', result='Live: The Best of It'),
        ScriptExample('$title_lang(voyage a paris,fra)', result='Voyage a Paris'),
    ),
    since='3.1',
)
def func_title_lang(parser, text, *langs):
    codes = _resolve_lang_codes(parser, langs, TITLECASE_LOWERCASE_WORDS)
    return titlecase(text, _lowercase_words_for_languages(codes))


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true (1) if the file being processed is an audio file. Otherwise returns an empty string."""
    ),
    since='2.2',
    examples=(ScriptExample('$is_audio()', result='1', description=N_('For an audio file.'), no_test=True),),
)
def func_is_audio(parser):
    if func_is_video(parser) == "1":
        return ''
    else:
        return '1'


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true (1) if the file being processed is a video file. Otherwise returns an empty string."""
    ),
    since='2.2',
    examples=(ScriptExample('$is_video()', result='1', description=N_('For a video file.'), no_test=True),),
)
def func_is_video(parser):
    if parser.context['~video'] and parser.context['~video'] != '0':
        return '1'
    else:
        return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$find(haystack,needle)"),
    documentation=N_(
        """Returns the position of the first occurrence of `needle` within `haystack`.

Positions start at 0. If `needle` is not found, an empty string is returned.
If `needle` is empty, 0 is returned.

Before Picard 2.3.2, this function returned "-1" when `needle` was not found."""
    ),
    examples=(
        ScriptExample('$find(abcd,c)', result='2'),
        ScriptExample('$find(abcd,x)', result=''),
        ScriptExample('$find(abcdef,cd)', result='2'),
        ScriptExample('$find(abcdef,B)', result=''),
    ),
    since='2.3',
)
def func_find(parser, haystack, needle):
    index = haystack.find(needle)
    if index < 0:
        return ''
    return str(index)


@script_function(
    category=Category.TEXT,
    signature=N_("$reverse(text)"),
    documentation=N_("Returns `text` with its characters in reverse order."),
    examples=(ScriptExample('$reverse(abcde)', result='edcba'),),
)
def func_reverse(parser, text):
    return text[::-1]


@script_function(
    category=Category.TEXT,
    signature=N_("$substr(text,start[,end])"),
    documentation=N_(
        """Returns part of `text` from index `start` up to (but not including) index `end`.

Indexes start at 0. Negative numbers count from the end of the string.
If `start` or `end` is missing, empty, or not a valid integer, that end of the range defaults to the start or end of the string respectively."""
    ),
    examples=(
        ScriptExample('$substr(abcdef,1,3)', result='bc'),
        ScriptExample('$substr(abcdef,-2)', result='ef'),
        ScriptExample('$substr(abcdefg,,3)', result='abc'),
        ScriptExample('$substr(abcdefg,-6,3)', result='bc'),
        ScriptExample('$substr(abcdefg,-10,3)', result='abc'),
        ScriptExample('$substr(abcdefg,3,1)', result=''),
    ),
    since='2.3',
)
def func_substr(parser, text, start_index, end_index=None):
    try:
        start = int(start_index) if start_index else None
    except ValueError:
        start = None
    try:
        end = int(end_index) if end_index else None
    except ValueError:
        end = None
    return text[start:end]


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$getmulti(multi,index[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns the element at position `index` from the multi-value `multi`.

Indexes start at 0. Negative numbers count from the end of the list.
If `index` is missing, empty, not a valid integer, or out of range, an empty string is returned."""
    ),
    examples=(
        ScriptExample('$getmulti(a; b; c,1)', result='b'),
        ScriptExample('$getmulti(a; b; c,-1)', result='c'),
        ScriptExample('$getmulti(A:1; B:2; C:3,1,:)', result='1; B'),
        ScriptExample('$getmulti(a; b; c,10)', result=''),
        ScriptExample('$getmulti(a; b; c,a)', result=''),
        ScriptExample('$getmulti(a|b|c,1,|)', result='b', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,A; B; C)\n$getmulti(%foo%,0)',
            result='A; B; C',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.3',
)
def func_getmulti(parser, multi, item_index, separator=MULTI_VALUED_JOINER):
    if not item_index:
        return ''
    try:
        index = int(item_index.eval(parser))
        multi_value = MultiValue(parser, multi, separator)
        return str(multi_value[index])
    except (ValueError, IndexError):
        return ''


@script_function(
    category=Category.LOOP,
    eval_args=False,
    signature=N_("$foreach(multi,code[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=(
        N_("Runs `code` once for each element in the multi-value `multi`."),
        SharedDoc.Paragraph.LOOP_VALUES,
        N_("This function always returns an empty string."),
    ),
    examples=(
        ScriptExample('$foreach(a; b,$set(_t,%_t%%_loop_count%%_loop_value%))\n%_t%', result='1a2b'),
        ScriptExample(
            '$foreach(a|b,$set(_t,%_t%%_loop_value%),|)\n%_t%', result='ab', description=SharedDoc.Example.SEPARATOR
        ),
    ),
    since='2.3',
)
def func_foreach(parser, multi, loop_code, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    for loop_count, value in enumerate(multi_value, 1):
        func_set(parser, '_loop_count', str(loop_count))
        func_set(parser, '_loop_value', str(value))
        loop_code.eval(parser)
    func_unset(parser, '_loop_count')
    func_unset(parser, '_loop_value')
    return ''


@script_function(
    category=Category.LOOP,
    eval_args=False,
    signature=N_("$while(condition,code)"),
    documentation=N_(
        """Runs `code` repeatedly as long as `condition` is not empty.

Before each run, the loop count (starting at 1) is stored in `_loop_count`, so you can use `%_loop_count%` inside `code`.
To prevent accidental infinite loops, the loop stops after 1000 runs.
This function always returns an empty string."""
    ),
    examples=(ScriptExample('$set(_n,0)\n$while($lt(%_n%,3),$set(_n,$add(%_n%,1)))\n%_n%', result='3'),),
    since='2.3',
)
def func_while(parser, condition, loop_code):
    if condition and loop_code:
        runaway_check = 1000
        loop_count = 0
        while condition.eval(parser) and loop_count < runaway_check:
            loop_count += 1
            func_set(parser, '_loop_count', str(loop_count))
            loop_code.eval(parser)
        func_unset(parser, '_loop_count')
    return ''


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$map(multi,code[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=(
        N_(
            "Runs `code` for each element in the multi-value `multi`, and returns a new multi-value containing the results."
        ),
        SharedDoc.Paragraph.LOOP_VALUES,
        N_("Empty elements are kept."),
    ),
    examples=(
        ScriptExample('$map(a:x; b:y,$upper(%_loop_count%=%_loop_value%))', result='1=A:X; 2=B:Y'),
        ScriptExample('$map(a|b,$upper(%_loop_value%),|)', result='A|B', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,First:A; Second:B)\n$map(%foo%,$upper(%_loop_count%=%_loop_value%))',
            result='1=FIRST:A; SECOND:B',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.3',
)
def func_map(parser, multi, loop_code, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    for loop_count, value in enumerate(multi_value, 1):
        func_set(parser, '_loop_count', str(loop_count))
        func_set(parser, '_loop_value', str(value))
        # Make changes in-place
        multi_value[loop_count - 1] = str(loop_code.eval(parser))
    func_unset(parser, '_loop_count')
    func_unset(parser, '_loop_value')
    return str(multi_value)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$join(multi,text[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_("Joins all elements in `multi` into a single string, placing `text` between each element."),
    examples=(
        ScriptExample('$join(a; b; c,-)', result='a-b-c'),
        ScriptExample('$join(First:A; Second:B, >> ,:)', result='First >> A; Second >> B'),
        ScriptExample('$join(a; b; c,)', result='abc'),
        ScriptExample('$join(a|b|c,-,|)', result='a-b-c', description=SharedDoc.Example.SEPARATOR),
    ),
    since='2.3',
)
def func_join(parser, multi, join_phrase, separator=MULTI_VALUED_JOINER):
    join_phrase = str(join_phrase.eval(parser))
    multi_value = MultiValue(parser, multi, separator)
    return join_phrase.join(multi_value)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$slice(multi,start[,end[,separator]])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a multi-value containing elements from `multi` starting at `start` and going up to (but not including) `end`.

Indexes start at 0. Negative numbers count from the end of the list.
If `start` or `end` is missing, empty, or not a valid integer, that end of the range defaults to the start or end of the list respectively.

The following examples return all the artists in `%artists%` except the first
(and the last one for the second example), which can be used to create a "feat." list."""
    ),
    examples=(
        ScriptExample('$setmulti(artists,A; B; C; D)\n$slice(%artists%,1)', result='B; C; D'),
        ScriptExample('$setmulti(artists,A; B; C; D)\n$slice(%artists%,1,-1)', result='B; C'),
        ScriptExample('$slice(A; B; C; D; E,,3)', result='A; B; C'),
        ScriptExample('$slice(A; B; C; D; E,-4,4)', result='B; C; D'),
        ScriptExample('$slice(a|b|c|d,1,3,|)', result='b|c', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,A; B; C; D; E)\n$slice(%foo%,1)',
            result='',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.3',
)
def func_slice(parser, multi, start_index, end_index=None, separator=MULTI_VALUED_JOINER):
    try:
        start = int(start_index.eval(parser)) if start_index else None
    except ValueError:
        start = None
    try:
        end = int(end_index.eval(parser)) if end_index else None
    except ValueError:
        end = None
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(multi_value[start:end])


@script_function(
    category=Category.INFORMATION,
    signature=N_("$datetime([format])"),
    documentation=(
        N_(
            """Returns the current date and time as text.

If `format` is given, it uses Python `strftime` [format codes](https://strftime.org/).
If `format` is missing or empty, the default format `%Y-%m-%d %H:%M:%S` is used.
In a script, each `%` of `format` must be escaped as `\\%`, otherwise it is read as the start of a variable (e.g. `\\%Y-\\%m-\\%d`)."""
        ),
    ),
    examples=(
        ScriptExample(
            r'$datetime(\%Y)',
            description=N_('Returns the current year. The result depends on the current date, so it is not checked.'),
        ),
        ScriptExample('$datetime()', result='2020-02-15 14:26:32', no_test=True),
    ),
    since='2.3',
    warnings=(SharedDoc.Warning.STRFTIME_PORTABILITY,),
)
def func_datetime(parser, format=None):
    # Handle case where format evaluates to ''
    if not format:
        format = '%Y-%m-%d %H:%M:%S'
    try:
        return datetime.datetime.now().astimezone().strftime(format)
    except ValueError as e:
        stackitem = parser._function_stack.get()
        raise ScriptRuntimeError(stackitem, "Unsupported format code") from e


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$sortmulti(multi[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with its elements sorted in ascending (alphabetical) order."""
    ),
    examples=(
        ScriptExample('$sortmulti(B; A; C)', result='A; B; C'),
        ScriptExample('$sortmulti(b|c|a,|)', result='a|b|c', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,B; C; A)\n$sortmulti(%foo%)',
            result='B; C; A',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.3.1',
)
def func_sortmulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(sorted(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$reversemulti(multi[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with its elements in reverse order.

This can be used with `$sortmulti` to sort in descending order."""
    ),
    examples=(
        ScriptExample('$reversemulti($sortmulti(B; A; C))', result='C; B; A'),
        ScriptExample('$reversemulti(A:A; B:B; C:C,:)', result='C:B; C:A; B:A'),
        ScriptExample('$reversemulti(a|b|c,|)', result='c|b|a', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,A; B; C)\n$reversemulti(%foo%)',
            result='A; B; C',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.3.1',
)
def func_reversemulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(reversed(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$unique(multi[,case_sensitive[,separator]])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with duplicate elements removed.

The result is sorted in ascending order.
By default, comparisons ignore case. If `case_sensitive` is not empty, comparisons are case-sensitive.

When ignoring case, if values differ only by case, the last one seen is kept."""
    ),
    examples=(
        ScriptExample('$setmulti(foo,a; A; B; b; cd; Cd; cD; CD; a; A; b)\n$unique(%foo%)', result='A; CD; b'),
        ScriptExample('$setmulti(foo,a; A; B; b; a; b; A; B; cd)\n$unique(%foo%,1)', result='A; B; a; b; cd'),
        ScriptExample('$unique(a|A|b,,|)', result='A|b', description=SharedDoc.Example.SEPARATOR),
        ScriptExample(
            '$set(foo,a; A; b)\n$unique(%foo%)',
            result='a; A; b',
            description=SharedDoc.Example.SINGLE_VALUE,
        ),
    ),
    since='2.6.1',
)
def func_unique(parser, multi, case_sensitive="", separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    if not case_sensitive:
        multi_value._multi = list({v.lower(): v for v in multi_value}.values())
    return multi_value.separator.join(sorted(set(multi_value)))


@script_function(
    category=Category.INFORMATION,
    signature=N_("$countryname(country_code[,translate])"),
    documentation=(
        N_("Returns the country name for the given two-letter country code."),
        SharedDoc.Paragraph.NAME_LOOKUP,
    ),
    examples=(
        ScriptExample('$countryname(fr)', result='France'),
        ScriptExample('$countryname(xx)', result=''),
    ),
    since='2.7',
)
def func_countryname(parser, country_code, translate=""):
    name = RELEASE_COUNTRIES.get(country_code.strip().upper(), "")
    if translate:
        return gettext_countries(name)
    return name


@script_function(
    category=Category.INFORMATION,
    signature=N_("$languagename(language_code[,translate])"),
    documentation=(
        N_(
            "Returns the language name for the given three-letter ISO 639-3 language code. The returned name is in English."
        ),
        SharedDoc.Paragraph.NAME_LOOKUP,
    ),
    examples=(
        ScriptExample('$languagename(fra)', result='French'),
        ScriptExample('$languagename(xxx)', result=''),
    ),
    since='3.1',
)
def func_languagename(parser, language_code, translate=""):
    name = LANGUAGE_NAMES.get(language_code.strip().lower(), "")
    if name and translate:
        return gettext_languages(name)
    return name


DateTuple = namedtuple('DateTuple', ('year', 'month', 'day'))


def _split_date(date_to_parse, date_order="ymd"):
    """Split the specified date into parts.

    Args:
        date_to_parse (str): Date string to parse
        date_order (str, optional): Order of date elements. Can be "ymd", "mdy" or "dmy". Defaults to "ymd".

    Returns:
        tuple: Tuple of the date parts as (year, month, day)
    """

    parts = re.split(r'\D+', date_to_parse.strip())
    parts.extend(['', '', ''])
    date_order = date_order.lower()
    if date_order == 'dmy':
        return DateTuple(parts[2], parts[1], parts[0])
    elif date_order == 'mdy':
        return DateTuple(parts[2], parts[0], parts[1])
    else:
        return DateTuple(parts[0], parts[1], parts[2])


@script_function(
    category=Category.INFORMATION,
    signature=N_("$year(date[,date_order])"),
    documentation=(
        N_("Returns the year part of `date`."),
        SharedDoc.Paragraph.DATE_PART,
    ),
    examples=(
        ScriptExample('$year(2020-02-05)', result='2020'),
        ScriptExample('$year(20-7-21)', result='20'),
        ScriptExample('$year(2020 07 21)', result='2020'),
        ScriptExample('$year(07-21,mdy)', result=''),
    ),
    since='2.7',
)
def func_year(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).year


@script_function(
    category=Category.INFORMATION,
    signature=N_("$month(date[,date_order])"),
    documentation=(
        N_("Returns the month part of `date`."),
        SharedDoc.Paragraph.DATE_PART,
    ),
    examples=(
        ScriptExample('$month(05/02/2020,dmy)', result='02'),
        ScriptExample('$month(2020-7-21)', result='7'),
        ScriptExample('$month(2020 07 21)', result='07'),
        ScriptExample('$month(,)', result=''),
    ),
    since='2.7',
)
def func_month(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).month


@script_function(
    category=Category.INFORMATION,
    signature=N_("$day(date[,date_order])"),
    documentation=(
        N_("Returns the day part of `date`."),
        SharedDoc.Paragraph.DATE_PART,
    ),
    examples=(
        ScriptExample('$day(02/05/2020,mdy)', result='05'),
        ScriptExample('$day(2020-07-2)', result='2'),
        ScriptExample('$day(,)', result=''),
    ),
    since='2.7',
)
def func_day(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).day


@script_function(
    category=Category.INFORMATION,
    signature=N_("$dateformat(date[,format[,date_order]])"),
    documentation=(
        N_(
            """Returns `date` formatted using `format`.

`format` uses Python `strftime` [format codes](https://strftime.org/). If `format` is missing or empty, `%Y-%m-%d` is used.
In a script, each `%` of `format` must be escaped as `\\%`, otherwise it is read as the start of a variable (e.g. `\\%Y-\\%m-\\%d`).
`date_order` tells Picard how to read the input date: `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month and `d` is the day of the month.

If the date or format is invalid, an empty string is returned."""
        ),
    ),
    examples=(
        ScriptExample(
            r'$dateformat(05/02/2020,\%Y-\%m-\%d,dmy)',
            result='2020-02-05',
            description=N_('The date is read as day, month, year.'),
        ),
        ScriptExample(
            r'$dateformat(02-05-2020,\%d.\%m.\%Y,mdy)',
            result='05.02.2020',
            description=N_('The date is read as month, day, year.'),
        ),
        ScriptExample('$dateformat(2021-7-21)', result='2021-07-21'),
        ScriptExample(r'$dateformat(2021-7-21,\%B \%d\, \%Y)', result='July 21, 2021'),
        ScriptExample('$dateformat(2021-07-21,,dmy)', result=''),
        ScriptExample('$dateformat(2021-July-21)', result=''),
    ),
    since='2.7',
    warnings=(SharedDoc.Warning.STRFTIME_PORTABILITY,),
)
def func_dateformat(parser, date_to_parse, date_format=None, date_order='ymd'):
    # Handle case where format evaluates to ''
    if not date_format:
        date_format = '%Y-%m-%d'
    yr, mo, da = _split_date(date_to_parse, date_order)
    try:
        date_object = datetime.date(int(yr), int(mo), int(da))
    except ValueError:
        return ''
    try:
        return date_object.strftime(date_format)
    except ValueError:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$is_multi(multi)"),
    notes=(SharedDoc.Note.MULTI_NO_SEPARATOR,),
    documentation=N_(
        """Returns true (1) if `multi` is a multi-value with more than one element. Otherwise returns an empty string."""
    ),
    examples=(
        ScriptExample('$setmulti(artists,A; B)\n$is_multi(%artists%)', result='1'),
        ScriptExample('$setmulti(artists,A)\n$is_multi(%artists%)', result=''),
    ),
    since='2.7',
)
def func_is_multi(parser, multi):
    multi_value = MultiValue(parser, multi, MULTI_VALUED_JOINER)
    return '' if len(multi_value) < 2 else '1'


@script_function(
    category=Category.MULTI_VALUE,
    signature=N_("$cleanmulti(name)"),
    notes=(SharedDoc.Note.NAME,),
    documentation=N_(
        """Removes all empty elements from the multi-value variable `name`.

The variable is updated in place, and the function returns an empty string.
If you want to keep the original variable unchanged, use `$removemulti`."""
    ),
    examples=(
        ScriptExample(
            '$setmulti(test,a; ; b; c)\n$cleanmulti(test)\n$lenmulti(%test%)',
            result='3',
            description=N_('Remove the empty element from `test`, which then has three elements.'),
        ),
    ),
    since='2.8',
)
def func_cleanmulti(parser, multi):
    name = normalize_tagname(multi)
    values = [str(value) for value in parser.context.getall(name) if value or value == 0]
    parser.context[name] = values
    return ''


def _filter_multi(parser, multi, pattern, separator, keep):
    """Return a copy of a multi-value with elements filtered by a regular expression.

    Args:
        parser: Script parser
        multi: Unevaluated multi-value argument
        pattern: Regular expression, or None to drop empty elements
        separator: Separator of the elements
        keep: If True keep only the elements matching `pattern`, otherwise remove them

    Returns:
        str: The remaining elements joined with the separator
    """
    multi_value = MultiValue(parser, multi, separator)
    if pattern is None:
        values = [value for value in multi_value if value]
    elif not pattern:
        # An empty pattern matches everything, don't filter at all
        values = list(multi_value)
    else:
        try:
            regex = re.compile(pattern)
        except re.error:
            values = list(multi_value)
        else:
            values = [value for value in multi_value if bool(regex.search(value)) == keep]
    return multi_value.separator.join(values)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$removemulti(multi[,pattern[,separator]])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with elements that match `pattern` removed.

`pattern` is a [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax).
If `pattern` is missing or empty, empty elements are removed.
The pattern can match anywhere in an element; use `^` and `$` to match the whole element.
Use `(?i)` at the start of the pattern for case-insensitive matching.
If `pattern` is not a valid regular expression, nothing is removed.
The original variable is not changed."""
    ),
    examples=(
        ScriptExample(
            '$setmulti(test,a; ; b; AB; c)\n$removemulti(%test%)',
            result='a; b; AB; c',
            description=N_("Remove the empty elements."),
        ),
        ScriptExample(
            '$setmulti(test,a; ; b; AB; c)\n$removemulti(%test%,^a\\$)',
            result='; b; AB; c',
            description=N_("Remove the elements which are exactly \"a\"."),
        ),
        ScriptExample(
            '$setmulti(test,a; ; b; AB; c)\n$removemulti(%test%,\\(?i\\)b)',
            result='a; ; c',
            description=N_("Remove the elements containing \"b\", ignoring case."),
        ),
        ScriptExample(r'$removemulti(a|b|c,^b\$,|)', result='a|c', description=SharedDoc.Example.SEPARATOR),
    ),
    since='3.1',
)
def func_removemulti(parser, multi, pattern=None, separator=MULTI_VALUED_JOINER):
    pattern = pattern.eval(parser) if pattern is not None else ''
    return _filter_multi(parser, multi, pattern or None, separator, keep=False)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$keepmulti(multi,pattern[,separator])"),
    notes=(SharedDoc.Note.MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` containing only elements that match `pattern`.

`pattern` is a [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax).
The pattern can match anywhere in an element; use `^` and `$` to match the whole element.
Use `(?i)` at the start of the pattern for case-insensitive matching.
If `pattern` is empty or not a valid regular expression, everything is kept.
The original variable is not changed."""
    ),
    examples=(
        ScriptExample(
            '$setmulti(test,a; b; ab; c)\n$keepmulti(%test%,^\\(a|b\\)\\$)',
            result='a; b',
            description=N_("Keep only the elements which are exactly \"a\" or \"b\"."),
        ),
        ScriptExample(
            '$setmulti(test,a; b; ab; c)\n$keepmulti(%test%,a)',
            result='a; ab',
            description=N_("Keep only the elements containing \"a\"."),
        ),
        ScriptExample(r'$keepmulti(a|b|c,^b\$,|)', result='b', description=SharedDoc.Example.SEPARATOR),
    ),
    since='3.1',
)
def func_keepmulti(parser, multi, pattern, separator=MULTI_VALUED_JOINER):
    return _filter_multi(parser, multi, pattern.eval(parser), separator, keep=True)


def _type_args(_type, *args):
    haystack = set()
    # Automatically expand multi-value arguments
    for item in args:
        haystack = haystack.union(set(x for x in item.split(MULTI_VALUED_JOINER)))
    if not _type:
        _type = 'auto'
    _typer = None
    if _type == 'auto':
        _type = 'text'
        for _test_type in (int, float):
            try:
                _type = set(_test_type(_strip_invisible(item)) for item in haystack)
                _type = _test_type.__name__
                break
            except ValueError:
                pass
    _typer = None
    if _type == 'int':
        _typer = int
    elif _type == 'float':
        _typer = float
    elif _type in {'text', 'nocase'}:
        pass
    else:
        # Unknown processing type
        raise ValueError
    if _typer is not None:
        haystack = set(_typer(_strip_invisible(item)) for item in haystack)
    return haystack


def _extract(_func, _type, *args):
    try:
        haystack = _type_args(_type, *args)
    except ValueError:
        return ''

    if _type == 'nocase':
        op = operator.lt if _func == min else operator.gt
        val = None
        for item in haystack:
            if val is None or op(item.lower(), val.lower()):
                val = item
        return str(val)

    return str(_func(haystack))


@script_function(
    category=Category.INFORMATION,
    signature=N_("$min(type,x,…)"),
    documentation=(
        N_("Returns the smallest value from the given arguments."),
        SharedDoc.Paragraph.EXTRACT_TYPE,
        SharedDoc.Paragraph.EXTRACT_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$min(,2,10)', result='2'),
        ScriptExample('$min(text,2,10)', result='10'),
        ScriptExample('$min(text,abc,abcd,ac)', result='abc'),
        ScriptExample('$min(text,A,a)', result='A'),
        ScriptExample('$min(int,1,2,3.1)', result=''),
        ScriptExample('$min(float,1.1,2,3)', result='1.1'),
        ScriptExample('$min(nocase,a,B,c)', result='a'),
        ScriptExample('$min(int,5,4; 6; 3)', result='3'),
        ScriptExample('$min(,1,2.1)', result='1.0'),
        ScriptExample('$min(,1,2.1,a)', result='1'),
    ),
    since='2.9',
)
def func_min(parser, _type, x, *args):
    return _extract(min, _type, x, *args)


@script_function(
    category=Category.INFORMATION,
    signature=N_("$max(type,x,…)"),
    documentation=(
        N_("Returns the largest value from the given arguments."),
        SharedDoc.Paragraph.EXTRACT_TYPE,
        SharedDoc.Paragraph.EXTRACT_ARGUMENTS,
    ),
    examples=(
        ScriptExample('$max(,2,10)', result='10'),
        ScriptExample('$max(text,2,10)', result='2'),
        ScriptExample('$max(text,abc,abcd,ac)', result='ac'),
        ScriptExample('$max(text,A,a)', result='a'),
        ScriptExample('$max(int,1,2,3.1)', result=''),
        ScriptExample('$max(float,1,2,3.1)', result='3.1'),
        ScriptExample('$max(nocase,a,B,c)', result='c'),
        ScriptExample('$max(int,5,4; 6; 3)', result='6'),
        ScriptExample('$max(,1.1,2)', result='2.0'),
        ScriptExample('$max(,1,2.1,a)', result='a'),
    ),
    since='2.9',
)
def func_max(parser, _type, x, *args):
    return _extract(max, _type, x, *args)
