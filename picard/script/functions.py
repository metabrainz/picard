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

from picard.const.countries import RELEASE_COUNTRIES
from picard.const.language_names import LANGUAGE_NAMES
from picard.extension_points.script_functions import (
    ScriptFunctionCategory as Category,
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

# Notes shared by the functions taking the same kind of argument, see script_function()
NOTE_NAME = N_("`name` is the variable name, written without percent signs (%).")
NOTE_NEW_OLD = N_("`new` and `old` are variable names, written without percent signs (%).")
NOTE_MULTI = N_(
    "`multi` is a multi-value, usually a variable written as `%name%`. "
    "A literal value representing a multi-value can be used instead: it is split on `separator` "
    '(or a semicolon followed by a space, "; ", if not passed) to make a proper multi-value.'
)
NOTE_MULTI_NO_SEPARATOR = N_(
    "`multi` is a multi-value, usually a variable written as `%name%`. "
    "A literal value representing a multi-value can be used instead: it is split on "
    'a semicolon followed by a space, "; ", to make a proper multi-value.'
)


def _compute_int(operation, *args):
    return str(reduce(operation, map(int, args)))


def _compute_logic(operation, *args):
    return operation(args)


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$if(condition,then[,else])"),
    documentation=N_(
        """If `condition` is not empty, returns `then`. Otherwise, returns `else`.

If `else` is not given, it is treated as an empty string.

In addition to returning a value, `then` and `else` can also run other functions conditionally.

Examples:

    $if(a,b,c)
    => "b"

    $if(,b,c)
    => "c"

    $if(,b)
    => "\""""
    ),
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
        """Returns the first argument that is not empty. If all arguments are empty, returns an empty string.

Example:

    $if2(,,a,b)
    => "a\""""
    ),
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
If `number` is not a valid integer, or is a negative number larger than the length of `text`, an empty string is returned.

Examples:

    $left(abcd,2)
    => "ab"

    $left(abcd,-1)
    => "abc\""""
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
If `number` is not a valid integer, or is a negative number larger than the length of `text`, an empty string is returned.

Examples:

    $right(abcd,2)
    => "cd"

    $right(abcd,-1)
    => "bcd\""""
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
)
def func_lower(parser, text):
    return text.lower()


@script_function(
    category=Category.TEXT,
    signature=N_("$upper(text)"),
    documentation=N_("Returns `text` with all letters converted to upper case."),
)
def func_upper(parser, text):
    return text.upper()


@script_function(
    category=Category.TEXT,
    signature=N_("$pad(text,length,character)"),
    documentation=N_(
        """Adds copies of `character` to the beginning of `text`, one for each character missing to reach `length`.

`length` is limited to 1000 characters.
`character` is expected to be a single character. A longer value is added in full for each missing character, so the result is longer than `length` (for example, `$pad(abc,5,xy)` returns `xyxyabc`: two characters are missing, so `xy` is added twice).
If `length` is not a valid integer, an empty string is returned.

Examples:

    $pad(7,3,0)
    => "007"

    $pad(abc,5,xy)
    => "xyxyabc\""""
    ),
)
def func_pad(parser, text, length, character):
    try:
        length = min(int(length), PAD_MAX_LENGTH)
        return character * (length - len(text)) + text
    except ValueError:
        return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$strip(text)"),
    documentation=N_(
        """Replaces all whitespace in `text` with a single space, and removes spaces from the beginning and end.

Whitespace includes spaces, tabs, line breaks, and other Unicode whitespace characters.

Example:

    $strip(  a   b  )
    => "a b\""""
    ),
)
def func_strip(parser, text):
    return re.sub(r"\s+", " ", text).strip()


@script_function(
    category=Category.TEXT,
    signature=N_("$replace(text,search,replace)"),
    documentation=N_(
        """Replaces every occurrence of `search` in `text` with `replace`, and returns the result.

Example:

    $replace(abcabc,b,x)
    => "axcaxc\""""
    ),
)
def func_replace(parser, text, old, new):
    return text.replace(old, new)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$replacemulti(multi,search,replace[,separator])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Replaces each element in the multi-value `multi` that exactly matches `search` with `replace`, and returns the resulting multi-value.

Empty elements are kept.

An empty or missing separator, or missing `search`/`replace`, returns `multi` unchanged.

Examples:

    $setmulti(test,a; b; a)
    $replacemulti(%test%,a,x)
    => "x; b; x"

A literal value, with `|` as `separator`.

    $replacemulti(a|b|a,a,x,|)
    => "x|b|x\""""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns true (1) if the multi-value `multi` contains an element that exactly matches `value`, otherwise returns an empty string.

The comparison is case-sensitive.

Examples:

    $inmulti(a; b; c,b)
    => "1"

    $inmulti(a; b; c,d)
    => ""

A literal value, with `|` as `separator`.

    $inmulti(a|b|c,b,|)
    => "1"

_Since Picard 1.0_"""
    ),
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

If `pattern` is not a valid regular expression, `text` is returned unchanged.

Example:

    $rreplace(a1b22,\\\\d+,#)
    => "a#b#\""""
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

If `pattern` is not a valid regular expression, if it does not match, or if the requested group does not exist, an empty string is returned.

Examples:

    $rsearch(a: 1,a: \\(\\\\d+\\))
    => "1"

    $rsearch(a: 2,\\(\\\\w+\\): \\(\\\\d+\\),1)
    => "a"

    $rsearch(a: 3,\\(\\\\w+\\): \\(\\\\d+\\),2)
    => "3"

    $rsearch(a: 4,a: \\(?P<n>\\\\d+\\),n)
    => "4"

    $rsearch(a: none,a\\(: \\\\d+\\)?)
    => "a"

    $rsearch(a: /5,a: \\(\\\\d+\\)?/\\\\d+,1)
    => ""

_`group` parameter added in Picard 3.0_"""
    ),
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
    documentation=N_(
        """Returns `number` formatted as a number with at least `length` digits, adding leading zeros if needed.

`length` is limited to 20 digits.
If `number` is not a valid integer, it is treated as 0.
If `length` is negative, no padding is added.
If `length` is not a valid integer, an empty string is returned.

Examples:

    $num(7,3)
    => "007"

    $num(12,1)
    => "12\""""
    ),
)
def func_num(parser, text, length):
    try:
        format_ = "%%0%dd" % max(0, min(int(length), 20))
    except ValueError:
        return ''
    try:
        value = int(text)
    except ValueError:
        value = 0
    return format_ % value


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$unset(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Removes the variable `name`, so it no longer has a value.

Wildcards are supported for some tag families: `performer:*`, `comment:*`, and `lyrics:*`.
For example, `$unset(performer:*)` unsets all performer tags.

Example:

    $set(a,x)
    $unset(a)
    $len(%a%)
    => "0\""""
    ),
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
    notes=(NOTE_NAME,),
    documentation=N_(
        """Unsets the variable `name` and marks the tag for deletion.

This is like `$unset(name)`, but it also tells Picard to remove the tag from the file when saving.
For example, `$delete(genre)` removes the genre tag from the file.

_Since Picard 2.1_"""
    ),
)
def func_delete(parser, name):
    parser.context.delete(normalize_tagname(name))
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$set(name,value)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Sets the variable `name` to `value`.

If `value` is empty, the variable is unset (same as `$unset(name)`).

To create a variable that can be used in file naming but will not be written as a tag, start its name with an underscore.
For example, `%something%` creates a "something" tag, but `%_something%` does not.

Example:

An empty value unsets the variable.

    $set(a,x)
    $set(a,)
    $len(%a%)
    => "0\""""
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
    notes=(NOTE_NAME,),
    documentation=N_(
        """Sets the variable `name` to `value` as a multi-value tag.

The text in `value` is split using `separator` (or "; " if not given), so you can work on a multi-value as plain text and then store it back as separate values.

Example:

    $set(test,A; B)
    $setmulti(test,$lower(%test%))
    $getmulti(%test%,1)
    => "b"

_Since Picard 1.0_"""
    ),
)
def func_setmulti(parser, name, value, separator=MULTI_VALUED_JOINER):
    return func_set(parser, name, value.split(separator) if value and separator else value)


@script_function(
    category=Category.TEXT,
    signature=N_("$get(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Returns the value of the variable `name`. This is the same as writing `%name%`.

If `name` does not exist, an empty string is returned.
If `name` contains another variable (for example `%other%`), that variable's value is used as the name to look up.

Example:

`%a%` is `b`, so this returns the value of the variable `b`.

    $set(a,b)
    $set(b,c)
    $get(%a%)
    => "c\""""
    ),
)
def func_get(parser, name):
    """Returns the variable ``name`` (equivalent to ``%name%``)."""
    return parser.context.get(normalize_tagname(name), "")


@script_function(
    category=Category.TEXT,
    signature=N_("$get_new(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Returns the value of the variable `name` from the new metadata only (from MusicBrainz or set by a script).

Values that exist only in the file's original tags are ignored.

This is useful when you need to know whether MusicBrainz (or a script) actually provided a value.
If a file is matched to a track, `%name%` may still return a value from the file's existing tags even when MusicBrainz did not provide one.

Example:

Set the composer from other fields only if MusicBrainz did not provide one, regardless of what composer tag the file originally had.

    $if($get_new(composer),,$set(composer,$if2(%lyricist%,%writer%,%arranger%)))

_Since Picard 3.0_"""
    ),
)
def func_get_new(parser, name):
    """Returns the variable from new (primary/track) metadata only."""
    return parser.context.get_new(normalize_tagname(name), "")


@script_function(
    category=Category.TEXT,
    signature=N_("$get_original(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Returns the value of the variable `name` from the file's original metadata only.

Values from MusicBrainz or from scripts are ignored.

This is useful when you want to use the file's existing tag value, no matter what MusicBrainz provided.

Example:

    $set(original_artist,$get_original(artist))

_Since Picard 3.0_"""
    ),
)
def func_get_original(parser, name):
    """Returns the variable from original (file) metadata only."""
    return parser.context.get_original(normalize_tagname(name), "")


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$copy(new,old)"),
    notes=(NOTE_NEW_OLD,),
    documentation=N_(
        """Copies the value of variable `old` to variable `new`.

Unlike `$set(new,%old%)`, this keeps multi-value tags as separate values instead of flattening them into one string.

Example:

    $setmulti(a,x; y)
    $copy(b,a)
    $lenmulti(%b%)
    => "2"

_Since Picard 0.9_"""
    ),
)
def func_copy(parser, new, old):
    new = normalize_tagname(new)
    old = normalize_tagname(old)
    parser.context[new] = parser.context.getall(old)[:]
    return ''


@script_function(
    category=Category.ASSIGNMENT,
    signature=N_("$copymerge(new,old[,keep_duplicates])"),
    notes=(NOTE_NEW_OLD,),
    documentation=N_(
        """Merges the values from variable `old` into variable `new`.

The values from `old` are added to the end of `new`, and duplicates are removed while keeping the original order.
Like `$copy`, this keeps multi-value tags as separate values. Both `new` and `old` are handled as multi-value variables.

If `keep_duplicates` is set to any non-empty value (including "0"), duplicates are kept.

Examples:

    $setmulti(a,x; y)
    $setmulti(b,y; z)
    $copymerge(a,b)
    %a%
    => "x; y; z"

Keep the duplicates.

    $setmulti(a,x; y)
    $setmulti(b,y; z)
    $copymerge(a,b,1)
    %a%
    => "x; y; y; z"

_Since Picard 1.0_"""
    ),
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
    documentation=N_(
        """Removes leading and trailing characters from `text`.

The optional second parameter `characters` specifies the characters to trim instead of whitespaces.
Each of them is removed from both ends of `text`, whatever their order in `characters`.

If `characters` is not given, whitespace is removed.
Whitespace includes spaces, tabs, line breaks, and other Unicode whitespace characters.

Examples:

    $trim(  a )
    => "a"

    $trim(--a-,-)
    => "a\""""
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
    documentation=N_(
        """Adds numbers together.

Can be used with two or more arguments.
If any argument is not a valid integer, an empty string is returned.

Example:

This is `1 + 2 + 3`.

    $add(1,2,3)
    => "6\""""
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
    documentation=N_(
        """Subtracts numbers in order.

Can be used with two or more arguments.
If any argument is not a valid integer, an empty string is returned.

Example:

This is `10 - 3 - 2`.

    $sub(10,3,2)
    => "5\""""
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
    documentation=N_(
        """Divides numbers in order and returns the integer result (rounded down).

Can be used with two or more arguments.
If any argument is not a valid integer, or if you divide by zero, an empty string is returned.

Example:

This is `(10 / 3) / 2`, so `3 / 2`.

    $div(10,3,2)
    => "1\""""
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
    documentation=N_(
        """Returns the remainder after dividing numbers in order.

Can be used with two or more arguments.
If any argument is not a valid integer, or if you divide by zero, an empty string is returned.

Example:

This is `((34 % 20) % 6)`, so `14 % 6`.

    $mod(34,20,6)
    => "2\""""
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
    documentation=N_(
        """Multiplies numbers together.

Can be used with two or more arguments.
If any argument is not a valid integer, an empty string is returned.

Example:

This is `2 * 3 * 4`.

    $mul(2,3,4)
    => "24\""""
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
    documentation=N_(
        """Returns true (1) if any argument is not empty. Otherwise returns an empty string.

Can be used with two or more arguments.

Examples:

    $or(,0)
    => "1"

    $or(,)
    => "\""""
    ),
)
def func_or(parser, x, y, *args):
    if _compute_logic(any, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$and(x,y,…)"),
    documentation=N_(
        """Returns true (1) if all arguments are not empty. Otherwise returns an empty string.

Can be used with two or more arguments.

Examples:

    $and(a,0)
    => "1"

    $and(a,)
    => "\""""
    ),
)
def func_and(parser, x, y, *args):
    if _compute_logic(all, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$not(x)"),
    documentation=N_(
        """Returns true (1) if `x` is empty. Otherwise returns an empty string.

Examples:

Only an empty value is false: `0` is not empty.

    $not(0)
    => ""

A variable which is not set is empty.

    $not(%a%)
    => "1\""""
    ),
)
def func_not(parser, x):
    if not x:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq(x,y)"),
    documentation=N_(
        """Returns true (1) if `x` is exactly equal to `y`. Otherwise returns an empty string.

Examples:

    $eq(a,a)
    => "1"

The comparison is case-sensitive.

    $eq(a,A)
    => "\""""
    ),
)
def func_eq(parser, x, y):
    if x == y:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne(x,y)"),
    documentation=N_(
        """Returns true (1) if `x` is not equal to `y`. Otherwise returns an empty string.

Examples:

The comparison is case-sensitive.

    $ne(a,A)
    => "1"

    $ne(a,a)
    => "\""""
    ),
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
                _type = (_test_type(x), _test_type(y))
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
            if op(_typer(x), _typer(y)):
                return '1'
        except ValueError:
            pass
    return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$lt(x,y[,type])"),
    documentation=N_(
        """Returns true (1) if `x` is less than `y`. Otherwise returns an empty string.

`type` controls how the values are compared:

- `int`: compare as whole numbers
- `float`: compare as decimal numbers
- `text`: compare as text (case-sensitive)
- `nocase`: compare as text (case-insensitive)
- `auto` (default): try `int`, then `float`, then `text`

If `type` is unknown, or if `int`/`float` is requested but a value cannot be converted, the result is false (empty string).

Examples:

    $lt(2,10)
    => "1"

Compare as text: "10" is before "2".

    $lt(2,10,text)
    => "\""""
    ),
)
def func_lt(parser, x, y, _type=None):
    return _cmp(operator.lt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$lte(x,y[,type])"),
    documentation=N_(
        """Returns true (1) if `x` is less than or equal to `y`. Otherwise returns an empty string.

`type` controls how the values are compared:

- `int`: compare as whole numbers
- `float`: compare as decimal numbers
- `text`: compare as text (case-sensitive)
- `nocase`: compare as text (case-insensitive)
- `auto` (default): try `int`, then `float`, then `text`

If `type` is unknown, or if `int`/`float` is requested but a value cannot be converted, the result is false (empty string).

Examples:

    $lte(2,10)
    => "1"

Compare as text: "10" is before "2".

    $lte(2,10,text)
    => "\""""
    ),
)
def func_lte(parser, x, y, _type=None):
    return _cmp(operator.le, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gt(x,y[,type])"),
    documentation=N_(
        """Returns true (1) if `x` is greater than `y`. Otherwise returns an empty string.

`type` controls how the values are compared:

- `int`: compare as whole numbers
- `float`: compare as decimal numbers
- `text`: compare as text (case-sensitive)
- `nocase`: compare as text (case-insensitive)
- `auto` (default): try `int`, then `float`, then `text`

If `type` is unknown, or if `int`/`float` is requested but a value cannot be converted, the result is false (empty string).

Examples:

    $gt(10,9)
    => "1"

Compare as text: "10" is before "9".

    $gt(10,9,text)
    => "\""""
    ),
)
def func_gt(parser, x, y, _type=None):
    return _cmp(operator.gt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gte(x,y[,type])"),
    documentation=N_(
        """Returns true (1) if `x` is greater than or equal to `y`. Otherwise returns an empty string.

`type` controls how the values are compared:

- `int`: compare as whole numbers
- `float`: compare as decimal numbers
- `text`: compare as text (case-sensitive)
- `nocase`: compare as text (case-insensitive)
- `auto` (default): try `int`, then `float`, then `text`

If `type` is unknown, or if `int`/`float` is requested but a value cannot be converted, the result is false (empty string).

Examples:

Compare as text, ignoring case.

    $gte(a,A,nocase)
    => "1"

    $gte(a,B,nocase)
    => "\""""
    ),
)
def func_gte(parser, x, y, _type=None):
    return _cmp(operator.ge, x, y, _type)


@script_function(
    category=Category.TEXT,
    signature=N_("$len(text)"),
    documentation=N_("Returns the number of characters in `text`."),
)
def func_len(parser, text):
    return str(len(text))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$lenmulti(multi[,separator])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns the number of elements in the multi-value `multi`.

Examples:

    $lenmulti(A; B; C)
    => "3"

A literal value, with `|` as `separator`.

    $lenmulti(a|b|c,|)
    => "3\""""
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
In a script, `$` must be escaped as `\\$`.

Examples:

Without slashes, `pattern` matches anywhere in the performance type.

    $set(performer:guitar,A)
    $set(performer:bass guitar,B)
    $performer(guitar)
    => "A, B"

A regular expression can match the whole performance type: "bass guitar" is ignored.

    $set(performer:guitar,A)
    $set(performer:bass guitar,B)
    $performer(/^guitars?\\$/i)
    => "A"

    $set(performer:guitar,A)
    $set(performer:bass guitar,B)
    $performer(guitar,; )
    => "A; B"

_Since Picard 0.10_"""
    ),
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
    documentation=N_(
        """Returns the number of tracks in the release that are matched to files.

**Only works in File Naming scripts.**

_Since Picard 0.12_"""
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
    documentation=N_(
        """Returns true (1) if every track in the album is matched to a single file.

**Only works in File Naming scripts.**"""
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
If `nonalpha` is not given, "#" is used.

Examples:

    $firstalphachar(abc)
    => "A"

    $firstalphachar(1abc)
    => "#"

    $firstalphachar(1abc,0)
    => "0"

_Since Picard 0.12_"""
    ),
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
    signature=N_("$initials(text)"),
    documentation=N_(
        """Returns the first letter of each word in `text`.

Only alphabetic characters are kept.

Example:

    $initials(ab cd ef)
    => "ace"

_Since Picard 0.12_"""
    ),
)
def func_initials(parser, text):
    return ''.join(a[:1] for a in text.split(" ") if a[:1].isalpha())


@script_function(
    category=Category.TEXT,
    signature=N_("$firstwords(text,length)"),
    documentation=N_(
        """Shortens `text` to whole words, so the result is no longer than `length` characters.

If `length` is positive, the result is taken from the beginning of `text`.
If `length` is negative, that many characters are removed from the end, and any cut-off word at the new end is also removed.
If `length` is not a valid integer, an empty string is returned.

Examples:

    $firstwords(ab cd ef,5)
    => "ab cd"

    $firstwords(ab cd ef,4)
    => "ab"

_Since Picard 0.12_"""
    ),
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
    documentation=N_(
        """Returns true (1) if `text` starts with `prefix`. Otherwise returns an empty string.

_Since Picard 1.4_"""
    ),
)
def func_startswith(parser, text, prefix):
    if text.startswith(prefix):
        return '1'
    return ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$endswith(text,suffix)"),
    documentation=N_(
        """Returns true (1) if `text` ends with `suffix`. Otherwise returns an empty string.

_Since Picard 1.4_"""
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
If `length` is not a valid integer, `text` is returned unchanged.

Examples:

    $truncate(abcdef,3)
    => "abc"

    $truncate(ab cd,3)
    => "ab"

_Since Picard 0.12_"""
    ),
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
    documentation=N_(
        """Moves a matching prefix from the beginning of `text` to the end.

If `text` starts with one of the listed prefixes followed by a space, that prefix is moved to the end (for example, "The Artist" becomes "Artist, The").
Matching is case-sensitive.
If no prefixes are given, "A" and "The" are used by default.
Leading and trailing whitespace is removed from `text`.

Example:

    $swapprefix(a b,a,c)
    => "b, a"

_Since Picard 1.3, previously as a plugin since Picard 0.13_"""
    ),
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
    documentation=N_(
        """Removes a matching prefix from the beginning of `text`.

If `text` starts with one of the listed prefixes followed by a space, that prefix is removed.
Matching is case-sensitive.
If no prefixes are given, "A" and "The" are used by default.
Leading and trailing whitespace is removed from `text`.

Example:

    $delprefix(a b,a,c)
    => "b"

_Since Picard 1.3_"""
    ),
)
def func_delprefix(parser, text, *prefixes):
    # Inspired by the swapprefix plugin by Philipp Wolfer.

    return _delete_prefix(parser, text, *prefixes)[0]


def _delete_prefix(parser, text, *prefixes):
    """
    Worker function to deletes the specified prefixes.
    Returns remaining string and deleted part separately.
    If no prefix is specified 'A' and 'The' used.
    """
    # Inspired by the swapprefix plugin by Philipp Wolfer.

    if not prefixes:
        prefixes = ('A', 'The')
    text = text.strip()
    rx = '(' + r'\s+)|('.join(map(re.escape, prefixes)) + r'\s+)'
    match_ = re.match(rx, text)
    if match_:
        pref = match_.group()
        return text[len(pref) :], pref.strip()
    return text, ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq_any(x,a1,a2,…)"),
    documentation=N_(
        """Returns true (1) if `x` is equal to any one of `a1`, `a2`, and so on. Otherwise returns an empty string.

This is the same as checking equality against each value with `$or($eq(x,a1),$eq(x,a2),…)`.
If no comparison values are given, the result is false (empty string).

Examples:

    $eq_any(a,b,a)
    => "1"

    $eq_any(a,b,c)
    => "\""""
    ),
)
def func_eq_any(parser, x, *args):
    # Inspired by the eq2 plugin by Brian Schweitzer.
    return '1' if x in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne_all(x,a1,a2,…)"),
    documentation=N_(
        """Returns true (1) if `x` is not equal to any of `a1`, `a2`, and so on. Otherwise returns an empty string.

This is the same as checking inequality against each value with `$and($ne(x,a1),$ne(x,a2),…)`.
If no comparison values are given, the result is true (1).

Examples:

    $ne_all(a,b,c)
    => "1"

    $ne_all(a,b,a)
    => "\""""
    ),
)
def func_ne_all(parser, x, *args):
    # Inspired by the ne2 plugin by Brian Schweitzer.
    return '1' if x not in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq_all(x,a1,a2,…)"),
    documentation=N_(
        """Returns true (1) if `x` is equal to every value (`a1`, `a2`, and so on). Otherwise returns an empty string.

This is the same as checking equality against each value with `$and($eq(x,a1),$eq(x,a2),…)`.
If no comparison values are given, the result is true (1).

Examples:

    $eq_all(a,a,a)
    => "1"

    $eq_all(a,a,b)
    => "\""""
    ),
)
def func_eq_all(parser, x, *args):
    for i in args:
        if x != i:
            return ''
    return '1'


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne_any(x,a1,a2,…)"),
    documentation=N_(
        """Returns true (1) if `x` is different from at least one of `a1`, `a2`, and so on. Otherwise returns an empty string.

This is the same as checking inequality against each value with `$or($ne(x,a1),$ne(x,a2),…)`.
If no comparison values are given, the result is false (empty string).

Examples:

    $ne_any(a,a,b)
    => "1"

    $ne_any(a,a,a)
    => "\""""
    ),
)
def func_ne_any(parser, x, *args):
    return func_not(parser, func_eq_all(parser, x, *args))


@script_function(
    category=Category.TEXT,
    signature=N_("$title(text)"),
    documentation=N_(
        """Returns `text` with the first letter of every word capitalized.

Other characters are left unchanged.

Examples:

    $title(aBc deF ghi)
    => "ABc DeF Ghi"

    $set(album,$title(%album%))

_Since Picard 2.1_"""
    ),
)
def func_title(parser, text):
    return titlecase(text)


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true (1) if the file being processed is an audio file. Otherwise returns an empty string.

_Since Picard 2.2_"""
    ),
)
def func_is_audio(parser):
    if func_is_video(parser) == "1":
        return ''
    else:
        return '1'


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true (1) if the file being processed is a video file. Otherwise returns an empty string.

_Since Picard 2.2_"""
    ),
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

Note: before Picard 2.3.2, this function returned "-1" when `needle` was not found.

Examples:

    $find(abcd,c)
    => "2"

    $find(abcd,x)
    => ""

_Since Picard 2.3_"""
    ),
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
)
def func_reverse(parser, text):
    return text[::-1]


@script_function(
    category=Category.TEXT,
    signature=N_("$substr(text,start[,end])"),
    documentation=N_(
        """Returns part of `text` from index `start` up to (but not including) index `end`.

Indexes start at 0. Negative numbers count from the end of the string.
If `start` or `end` is missing, empty, or not a valid integer, that end of the range defaults to the start or end of the string respectively.

Examples:

    $substr(abcdef,1,3)
    => "bc"

    $substr(abcdef,-2)
    => "ef\""""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns the element at position `index` from the multi-value `multi`.

Indexes start at 0. Negative numbers count from the end of the list.
If `index` is missing, empty, not a valid integer, or out of range, an empty string is returned.

Examples:

    $getmulti(a; b; c,1)
    => "b"

    $getmulti(a; b; c,-1)
    => "c"

A literal value, with `|` as `separator`.

    $getmulti(a|b|c,1,|)
    => "b\""""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Runs `code` once for each element in the multi-value `multi`.

Before each run, the current element is stored in `_loop_value` and the current count (starting at 1) is stored in `_loop_count`.
You can use `%_loop_value%` and `%_loop_count%` inside `code`.
This function always returns an empty string.

Examples:

    $foreach(a; b,$set(_t,%_t%%_loop_count%%_loop_value%))
    %_t%
    => "1a2b"

A literal value, with `|` as `separator`.

    $foreach(a|b,$set(_t,%_t%%_loop_value%),|)
    %_t%
    => "ab\""""
    ),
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
This function always returns an empty string.

Example:

    $set(_n,0)
    $while($lt(%_n%,3),$set(_n,$add(%_n%,1)))
    %_n%
    => "3\""""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Runs `code` for each element in the multi-value `multi`, and returns a new multi-value containing the results.

Before each run, the current element is stored in `_loop_value` and the current count (starting at 1) is stored in `_loop_count`.
You can use `%_loop_value%` and `%_loop_count%` inside `code`.
Empty elements are kept.

Examples:

    $map(a:x; b:y,$upper(%_loop_count%=%_loop_value%))
    => "1=A:X; 2=B:Y"

A literal value, with `|` as `separator`.

    $map(a|b,$upper(%_loop_value%),|)
    => "A|B\""""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Joins all elements in `multi` into a single string, placing `text` between each element.

Examples:

    $join(a; b; c,-)
    => "a-b-c"

A literal value, with `|` as `separator`.

    $join(a|b|c,-,|)
    => "a-b-c\""""
    ),
)
def func_join(parser, multi, join_phrase, separator=MULTI_VALUED_JOINER):
    join_phrase = str(join_phrase.eval(parser))
    multi_value = MultiValue(parser, multi, separator)
    return join_phrase.join(multi_value)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$slice(multi,start[,end[,separator]])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a multi-value containing elements from `multi` starting at `start` and going up to (but not including) `end`.

Indexes start at 0. Negative numbers count from the end of the list.
If `start` or `end` is missing, empty, or not a valid integer, that end of the range defaults to the start or end of the list respectively.

The following examples return all the artists in `%artists%` except the first
(and the last one for the second example), which can be used to create a "feat." list.

Examples:

    $setmulti(artists,A; B; C; D)
    $slice(%artists%,1)
    => "B; C; D"

    $setmulti(artists,A; B; C; D)
    $slice(%artists%,1,-1)
    => "B; C"

A literal value, with `|` as `separator`.

    $slice(a|b|c|d,1,3,|)
    => "b|c\""""
    ),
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
    documentation=N_(
        """Returns the current date and time as text.

If `format` is given, it uses Python `strftime` [format codes](https://strftime.org/).
If `format` is missing or empty, the default format `%Y-%m-%d %H:%M:%S` is used.
In a script, each `%` of `format` must be escaped as `\\%`, otherwise it is read as the start of a variable (e.g. `\\%Y-\\%m-\\%d`).

Note: Platform-specific formatting codes should be avoided to help ensure the
portability of scripts across the different platforms. These codes include:
remove zero-padding (e.g. `%-d` and `%-m` on Linux or macOS, and their
equivalent `%#d` and `%#m` on Windows); element length specifiers (e.g.
`%3Y`); and hanging '%' at the end of the format string.

Example:

Returns the current year. The result depends on the current date, so it is not checked.

    $datetime(\\%Y)"""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with its elements sorted in ascending (alphabetical) order.

Examples:

    $sortmulti(B; A; C)
    => "A; B; C"

A literal value, with `|` as `separator`.

    $sortmulti(b|c|a,|)
    => "a|b|c\""""
    ),
)
def func_sortmulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(sorted(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$reversemulti(multi[,separator])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with its elements in reverse order.

This can be used with `$sortmulti` to sort in descending order.

Examples:

    $reversemulti($sortmulti(B; A; C))
    => "C; B; A"

A literal value, with `|` as `separator`.

    $reversemulti(a|b|c,|)
    => "c|b|a\""""
    ),
)
def func_reversemulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(reversed(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$unique(multi[,case_sensitive[,separator]])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with duplicate elements removed.

The result is sorted in ascending order.
By default, comparisons ignore case. If `case_sensitive` is not empty, comparisons are case-sensitive.

When ignoring case, if values differ only by case, the last one seen is kept.

Examples:

    $setmulti(foo,a; A; B; b; cd; Cd; cD; CD; a; A; b)
    $unique(%foo%)
    => "A; CD; b"

    $setmulti(foo,a; A; B; b; a; b; A; B; cd)
    $unique(%foo%,1)
    => "A; B; a; b; cd"

A literal value, with `|` as `separator`.

    $unique(a|A|b,,|)
    => "A|b\""""
    ),
)
def func_unique(parser, multi, case_sensitive="", separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    if not case_sensitive:
        multi_value._multi = list({v.lower(): v for v in multi_value}.values())
    return multi_value.separator.join(sorted(set(multi_value)))


@script_function(
    category=Category.INFORMATION,
    signature=N_("$countryname(country_code[,translate])"),
    documentation=N_(
        """Returns the country name for the given two-letter country code. The code is not case-sensitive.

If the code is not recognized, an empty string is returned.
If `translate` is not empty, the name is translated into Picard's current language.

Examples:

    $countryname(fr)
    => "France"

    $countryname(xx)
    => "\""""
    ),
)
def func_countryname(parser, country_code, translate=""):
    name = RELEASE_COUNTRIES.get(country_code.strip().upper(), "")
    if translate:
        return gettext_countries(name)
    return name


@script_function(
    category=Category.INFORMATION,
    signature=N_("$languagename(language_code[,translate])"),
    documentation=N_(
        """Returns the language name for the given three-letter ISO 639-3 language code. The code is not case-sensitive.

If the code is not recognized, an empty string is returned.
The returned name is in English.
If `translate` is not empty, the name is translated into Picard's current language.

Examples:

    $languagename(fra)
    => "French"

    $languagename(xxx)
    => ""

_Since Picard 3.1_"""
    ),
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
    documentation=N_(
        """Returns the year part of `date`.

`date_order` can be `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month and `d` is the day of the month. The date is split on any non-digit characters.
This function does not check whether the date is real. If no year is found, an empty string is returned.

Example:

    $year(2020-02-05)
    => "2020"

_Since Picard 2.7_"""
    ),
)
def func_year(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).year


@script_function(
    category=Category.INFORMATION,
    signature=N_("$month(date[,date_order])"),
    documentation=N_(
        """Returns the month part of `date`.

`date_order` can be `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month and `d` is the day of the month. The date is split on any non-digit characters.
This function does not check whether the date is real. If no month is found, an empty string is returned.

Example:

    $month(05/02/2020,dmy)
    => "02"

_Since Picard 2.7_"""
    ),
)
def func_month(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).month


@script_function(
    category=Category.INFORMATION,
    signature=N_("$day(date[,date_order])"),
    documentation=N_(
        """Returns the day part of `date`.

`date_order` can be `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month and `d` is the day of the month. The date is split on any non-digit characters.
This function does not check whether the date is real. If no day is found, an empty string is returned.

Example:

    $day(02/05/2020,mdy)
    => "05"

_Since Picard 2.7_"""
    ),
)
def func_day(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).day


@script_function(
    category=Category.INFORMATION,
    signature=N_("$dateformat(date[,format[,date_order]])"),
    documentation=N_(
        """Returns `date` formatted using `format`.

`format` uses Python `strftime` [format codes](https://strftime.org/). If `format` is missing or empty, `%Y-%m-%d` is used.
In a script, each `%` of `format` must be escaped as `\\%`, otherwise it is read as the start of a variable (e.g. `\\%Y-\\%m-\\%d`).
`date_order` tells Picard how to read the input date: `ymd` (default), `mdy`, or `dmy`, where `y` is the year, `m` is the month and `d` is the day of the month.

If the date or format is invalid, an empty string is returned.

Note: Platform-specific formatting codes should be avoided to help ensure the
portability of scripts across the different platforms. These codes include:
remove zero-padding (e.g. `%-d` and `%-m` on Linux or macOS, and their
equivalent `%#d` and `%#m` on Windows); element length specifiers (e.g.
`%3Y`); and hanging '%' at the end of the format string.

Examples:

The date is read as day, month, year.

    $dateformat(05/02/2020,\\%Y-\\%m-\\%d,dmy)
    => "2020-02-05"

The date is read as month, day, year.

    $dateformat(02-05-2020,\\%d.\\%m.\\%Y,mdy)
    => "05.02.2020"

_Since Picard 2.7_"""
    ),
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
    notes=(NOTE_MULTI_NO_SEPARATOR,),
    documentation=N_(
        """Returns true (1) if `multi` is a multi-value with more than one element. Otherwise returns an empty string.

Examples:

    $setmulti(artists,A; B)
    $is_multi(%artists%)
    => "1"

    $setmulti(artists,A)
    $is_multi(%artists%)
    => ""

_Since Picard 2.7_"""
    ),
)
def func_is_multi(parser, multi):
    multi_value = MultiValue(parser, multi, MULTI_VALUED_JOINER)
    return '' if len(multi_value) < 2 else '1'


@script_function(
    category=Category.MULTI_VALUE,
    signature=N_("$cleanmulti(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Removes all empty elements from the multi-value variable `name`.

The variable is updated in place, and the function returns an empty string.
If you want to keep the original variable unchanged, use `$removemulti`.

Example:

Remove the empty element from `test`, which then has three elements.

    $setmulti(test,a; ; b; c)
    $cleanmulti(test)
    $lenmulti(%test%)
    => "3"

_Since Picard 2.8_"""
    ),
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
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with elements that match `pattern` removed.

`pattern` is a [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax).
If `pattern` is missing or empty, empty elements are removed.
The pattern can match anywhere in an element; use `^` and `$` to match the whole element.
Use `(?i)` at the start of the pattern for case-insensitive matching.
If `pattern` is not a valid regular expression, nothing is removed.
The original variable is not changed.

Examples:

Remove the empty elements.

    $setmulti(test,a; ; b; AB; c)
    $removemulti(%test%)
    => "a; b; AB; c"

Remove the elements which are exactly "a".

    $setmulti(test,a; ; b; AB; c)
    $removemulti(%test%,^a\\$)
    => "; b; AB; c"

Remove the elements containing "b", ignoring case.

    $setmulti(test,a; ; b; AB; c)
    $removemulti(%test%,\\(?i\\)b)
    => "a; ; c"

A literal value, with `|` as `separator`.

    $removemulti(a|b|c,^b\\$,|)
    => "a|c"

_Since Picard 3.1_"""
    ),
)
def func_removemulti(parser, multi, pattern=None, separator=MULTI_VALUED_JOINER):
    pattern = pattern.eval(parser) if pattern is not None else ''
    return _filter_multi(parser, multi, pattern or None, separator, keep=False)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$keepmulti(multi,pattern[,separator])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` containing only elements that match `pattern`.

`pattern` is a [regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax).
The pattern can match anywhere in an element; use `^` and `$` to match the whole element.
Use `(?i)` at the start of the pattern for case-insensitive matching.
If `pattern` is empty or not a valid regular expression, everything is kept.
The original variable is not changed.

Examples:

Keep only the elements which are exactly "a" or "b".

    $setmulti(test,a; b; ab; c)
    $keepmulti(%test%,^\\(a|b\\)\\$)
    => "a; b"

Keep only the elements containing "a".

    $setmulti(test,a; b; ab; c)
    $keepmulti(%test%,a)
    => "a; ab"

A literal value, with `|` as `separator`.

    $keepmulti(a|b|c,^b\\$,|)
    => "b"

_Since Picard 3.1_"""
    ),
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
                _type = set(_test_type(item) for item in haystack)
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
        haystack = set(_typer(item) for item in haystack)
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
    documentation=N_(
        """Returns the smallest value from the given arguments.

`type` controls how values are compared: `int`, `float`, `text` (case-sensitive), `nocase` (case-insensitive), or `auto` (default).
`auto` tries `int`, then `float`, then `text`.

`type` is required, but you can leave it empty to use `auto`.
You can pass two or more values. Multi-value arguments are expanded automatically.
If the values cannot be compared using the requested numeric type, or if `type` is unknown, an empty string is returned.

Examples:

    $min(,2,10)
    => "2"

    $min(text,2,10)
    => "10"

_Since Picard 2.9_"""
    ),
)
def func_min(parser, _type, x, *args):
    return _extract(min, _type, x, *args)


@script_function(
    category=Category.INFORMATION,
    signature=N_("$max(type,x,…)"),
    documentation=N_(
        """Returns the largest value from the given arguments.

`type` controls how values are compared: `int`, `float`, `text` (case-sensitive), `nocase` (case-insensitive), or `auto` (default).
`auto` tries `int`, then `float`, then `text`.

`type` is required, but you can leave it empty to use `auto`.
You can pass two or more values. Multi-value arguments are expanded automatically.
If the values cannot be compared using the requested numeric type, or if `type` is unknown, an empty string is returned.

Examples:

    $max(,2,10)
    => "10"

    $max(text,2,10)
    => "2"

_Since Picard 2.9_"""
    ),
)
def func_max(parser, _type, x, *args):
    return _extract(max, _type, x, *args)
