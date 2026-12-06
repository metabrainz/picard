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
    'A literal value is also accepted and is split on `separator` (or "; " if not passed).'
)
NOTE_MULTI_NO_SEPARATOR = N_(
    "`multi` is a multi-value, usually a variable written as `%name%`. "
    'A literal value is also accepted and is split on "; ".'
)


def _compute_int(operation, *args):
    return str(reduce(operation, map(int, args)))


def _compute_logic(operation, *args):
    return operation(args)


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$if(condition,then[,else])"),
    documentation=N_("If `condition` is not empty, it returns `then`, otherwise it returns `else`."),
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
    signature=N_("$if2(a1,a2,a3,…)"),
    documentation=N_("Returns first non empty argument."),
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
    documentation=N_("Does nothing (useful for comments or disabling a block of code)."),
)
def func_noop(parser, *args):
    return ''


@script_function(
    category=Category.TEXT,
    signature=N_("$left(text,number)"),
    documentation=N_(
        """Returns the `number` characters at the start of `text`.
The start is the first character in reading order, so it is displayed on the right
for right-to-left scripts, despite the name of the function.
A negative `number` removes that many characters from the end of `text` instead, e.g. `$left(abc,-1)` returns `ab`.
If `number` is not a valid integer, an empty string is returned."""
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
        """Returns the `number` characters at the end of `text`.
The end is the last character in reading order, so it is displayed on the left
for right-to-left scripts, despite the name of the function.
A negative `number` removes that many characters from the start of `text` instead, e.g. `$right(abc,-1)` returns `bc`.
If `number` is not a valid integer, an empty string is returned."""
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
    documentation=N_("Returns `text` in lower case."),
)
def func_lower(parser, text):
    return text.lower()


@script_function(
    category=Category.TEXT,
    signature=N_("$upper(text)"),
    documentation=N_("Returns `text` in upper case."),
)
def func_upper(parser, text):
    return text.upper()


@script_function(
    category=Category.TEXT,
    signature=N_("$pad(text,length,character)"),
    documentation=N_(
        "Pads the `text` to the `length` provided by adding as many copies of `character` as"
        " needed to the **beginning** of the string. `length` is limited to 1000 characters."
        " `character` is expected to be a single character: a longer value is repeated once for each"
        " missing character, so the result is longer than `length`"
        " (e.g. `$pad(abc,5,xy)` returns `xyxyabc`)."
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
        """Replaces all whitespace in `text` with a single space, and removes leading and trailing spaces.
Whitespace characters include multiple consecutive spaces, and various other unicode characters."""
    ),
)
def func_strip(parser, text):
    return re.sub(r"\s+", " ", text).strip()


@script_function(
    category=Category.TEXT,
    signature=N_("$replace(text,search,replace)"),
    documentation=N_(
        "Replaces occurrences of `search` in `text` with value of `replace` and returns the resulting string."
    ),
)
def func_replace(parser, text, old, new):
    return text.replace(old, new)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$replacemulti(multi,search,replace[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Replaces elements equal to `search` with `replace` in the multi-value `multi`.
Empty elements are kept.

Example:

    $replacemulti(%genre%,Idm,IDM)
"""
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
    signature=N_("$in(x,y)"),
    documentation=N_("Returns true, if `x` contains `y`."),
)
def func_in(parser, text, needle):
    if needle in text:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    eval_args=False,
    signature=N_("$inmulti(multi,value[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns true if the multi-value `multi` contains exactly `value` as one of its elements.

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
        "[Regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) replace."
        " If `pattern` is not a valid regular expression, `text` is returned unchanged."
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
        """[Regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) search.

If the optional `group` parameter is not provided or is empty, return the first
capture group which matched something (including the empty string) or the
entire match.

If `group` is an integer, return the capture group in the position matching this integer.
Otherwise, return the capture group named `group`, sans surrounding whitespace.

If `pattern` is not a valid regular expression, or does not match, or `group` does not exist,
an empty string is returned.

Examples:

    $rsearch(disc: 1,disc: \\(\\\\d+\\)) => "1"
    $rsearch(disc: 2,\\(\\\\w+\\): \\(\\\\d+\\),1) => "disc"
    $rsearch(disc: 3,\\(\\\\w+\\): \\(\\\\d+\\),2) => "3"
    $rsearch(disc: 4,disc: \\(?P<disc>\\\\d+\\),disc) => "4"
    $rsearch(disc: none,disc\\(: \\\\d+\\)?) => "disc"
    $rsearch(disc: /5,disc: \\(\\\\d+\\)?/\\\\d+,1) => ""

_group parameter since Picard 3.0_"""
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
        """Returns `number` formatted to `length` digits (maximum 20), padded with leading zeros.
If `number` is not an integer, it is handled as 0. If `length` is negative, no padding is added.
If `length` is not a valid integer, an empty string is returned."""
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
        """Unsets the variable `name`.
Allows for wildcards to unset certain tags (works with "performer:\\*", "comment:\\*", and "lyrics:\\*").
For example `$unset(performer:*)` would unset all performer tags."""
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
This is similar to `$unset(name)` but also marks the tag for deletion. E.g.
running `$delete(genre)` will actually remove the genre tag from a file when
saving.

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
        """Sets the variable `name` to `value`. If `value` is empty, the variable is unset
(see `$unset`).

Note: To create a variable which can be used for the file naming string, but
which will not be written as a tag in the file, prefix the variable name
with an underscore. `%something%` will create a "something" tag;
`%_something%` will not."""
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
    signature=N_("$setmulti(name,value[,separator=; ])"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Sets the variable `name` to `value`, using the separator (or "; " if not passed)
to coerce the value back into a proper multi-value. This can be used to
operate on multi-values as a string, and then set them back as proper
multi-values.

Example:

    $setmulti(genre,$lower(%genre%))

_Since Picard 1.0_"""
    ),
)
def func_setmulti(parser, name, value, separator=MULTI_VALUED_JOINER):
    return func_set(parser, name, value.split(separator) if value and separator else value)


@script_function(
    category=Category.TEXT,
    signature=N_("$get(name)"),
    notes=(NOTE_NAME,),
    documentation=N_("Returns the variable `name` (equivalent to `%name%`)."),
)
def func_get(parser, name):
    """Returns the variable ``name`` (equivalent to ``%name%``)."""
    return parser.context.get(normalize_tagname(name), "")


@script_function(
    category=Category.TEXT,
    signature=N_("$get_new(name)"),
    notes=(NOTE_NAME,),
    documentation=N_(
        """Returns the value of the variable `name` from the new metadata only
(from MusicBrainz or set by a script), ignoring values that only exist in the
file's original tags.

This is useful to check whether MusicBrainz actually provided a specific tag.
When a file is matched to a track, `%name%` may return a value from the file's
existing tags even if MusicBrainz did not provide one. `$get_new` only returns
the value if it was set by MusicBrainz or by a script.

Example:

    $if($get_new(composer),,$set(composer,$if2(%lyricist%,%writer%,%arranger%)))

This sets the composer from other fields only if MusicBrainz did not provide one,
regardless of what composer tag the file originally had.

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
        """Returns the value of the variable `name` from the file's original metadata
only, ignoring values from MusicBrainz or scripts.

This is useful to access the file's existing tag values regardless of what
MusicBrainz has provided.

Example:

    $set(comment,Original artist was: $get_original(artist))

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
        """Copies metadata from variable `old` to `new`.
The difference between `$set(new,%old%)` is that `$copy(new,old)` copies
multi-value variables without flattening them.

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
        """Merges metadata from variable `old` into `new`, removing duplicates and
appending to the end, so retaining the original ordering. Like `$copy`, this
will also copy multi-valued variables without flattening them.

If `keep_duplicates` is set (any non-empty value, including "0"), then the duplicates will not be removed from the result.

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
        """Trims all leading and trailing whitespaces from `text`.
The optional second parameter `characters` specifies the characters to trim instead of whitespaces:
each of them is removed from both ends of `text`, whatever their order in `characters`."""
    ),
)
def func_trim(parser, text, characters=None):
    if characters:
        return text.strip(characters)
    else:
        return text.strip()


@script_function(
    category=Category.MATHEMATICAL,
    documentation=N_(
        """Add `y` to `x`.
Can be used with an arbitrary number of arguments.

Example:

    $add(x,y,z) = ((x + y) + z)
"""
    ),
)
def func_add(parser, x, y, *args):
    try:
        return _compute_int(operator.add, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    documentation=N_(
        """Subtracts `y` from `x`.
Can be used with an arbitrary number of arguments.

Example:

    $sub(x,y,z) = ((x - y) - z)
"""
    ),
)
def func_sub(parser, x, y, *args):
    try:
        return _compute_int(operator.sub, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    documentation=N_(
        """Divides `x` by `y`, rounding the result down to an integer.
Can be used with an arbitrary number of arguments.

Example:

    $div(x,y,z) = ((x / y) / z)
"""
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
    documentation=N_(
        """Returns the remainder of `x` divided by `y`.
Can be used with an arbitrary number of arguments.

Example:

    $mod(x,y,z) = ((x % y) % z)
"""
    ),
)
def func_mod(parser, x, y, *args):
    try:
        return _compute_int(operator.mod, x, y, *args)
    except (ValueError, ZeroDivisionError):
        return ''


@script_function(
    category=Category.MATHEMATICAL,
    documentation=N_(
        """Multiplies `x` by `y`.
Can be used with an arbitrary number of arguments.

Example:

    $mul(x,y,z) = ((x * y) * z)
"""
    ),
)
def func_mul(parser, x, y, *args):
    try:
        return _compute_int(operator.mul, x, y, *args)
    except ValueError:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true if either `x` or `y` not empty.
Can be used with an arbitrary number of arguments.
The result is true if **any** of the arguments is not empty."""
    ),
)
def func_or(parser, x, y, *args):
    if _compute_logic(any, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true if both `x` and `y` are not empty.
Can be used with an arbitrary number of arguments.
The result is true if **all** of the arguments are not empty."""
    ),
)
def func_and(parser, x, y, *args):
    if _compute_logic(all, x, y, *args):
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_("Returns true if `x` is empty."),
)
def func_not(parser, x):
    if not x:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_("Returns true if `x` equals `y`."),
)
def func_eq(parser, x, y):
    if x == y:
        return '1'
    else:
        return ''


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_("Returns true if `x` does not equal `y`."),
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
        """Returns true if `x` is less than `y` using the comparison specified in `type`.
Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is not specified.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".
If `type` is not one of these values, or if an argument cannot be converted to the
requested "int" or "float" type, the result is false."""
    ),
)
def func_lt(parser, x, y, _type=None):
    return _cmp(operator.lt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$lte(x,y[,type])"),
    documentation=N_(
        """Returns true if `x` is less than or equal to `y` using the comparison specified in `type`.
Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is not specified.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".
If `type` is not one of these values, or if an argument cannot be converted to the
requested "int" or "float" type, the result is false."""
    ),
)
def func_lte(parser, x, y, _type=None):
    return _cmp(operator.le, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gt(x,y[,type])"),
    documentation=N_(
        """Returns true if `x` is greater than `y` using the comparison specified in `type`.
Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is not specified.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".
If `type` is not one of these values, or if an argument cannot be converted to the
requested "int" or "float" type, the result is false."""
    ),
)
def func_gt(parser, x, y, _type=None):
    return _cmp(operator.gt, x, y, _type)


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$gte(x,y[,type])"),
    documentation=N_(
        """Returns true if `x` is greater than or equal to `y` using the comparison specified in `type`.
Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is not specified.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".
If `type` is not one of these values, or if an argument cannot be converted to the
requested "int" or "float" type, the result is false."""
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
    signature=N_("$lenmulti(multi[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns the number of elements in the multi-value `multi`.

Example:

    $lenmulti(One; Two; Three) = 3
"""
    ),
)
def func_lenmulti(parser, multi, separator=MULTI_VALUED_JOINER):
    return str(len(MultiValue(parser, multi, separator)))


@script_function(
    category=Category.MULTI_VALUE,
    signature=N_("$performer([pattern[,join=, ]])"),
    documentation=N_(
        """Returns the performers where the performance type (e.g. "vocal") matches `pattern`, joined by `join`.
You can specify a regular expression in the format `/pattern/flags`. `flags` are optional. Currently
the only supported flag is "i" (ignore case). For example `$performer(/^guitars?$/i)` matches the
performance type "guitar" or "Guitars", but not e.g. "bass guitar".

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
        """Returns the number of matched tracks within a release.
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
        """Returns true if every track in the album is matched to a single file.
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
    signature=N_("$firstalphachar(text[,nonalpha=#])"),
    documentation=N_(
        """Returns the first character of `text`, in upper case.
If `text` does not begin with an alphabetic character, then `nonalpha` is returned instead. If `nonalpha` is not
specified, the default value "#" will be used.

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
        """Returns the first character of each word in `text`, if it is an alphabetic character.

_Since Picard 0.12_"""
    ),
)
def func_initials(parser, text):
    return ''.join(a[:1] for a in text.split(" ") if a[:1].isalpha())


@script_function(
    category=Category.TEXT,
    signature=N_("$firstwords(text,length)"),
    documentation=N_(
        """Truncates `text` to complete words, so that the result is at most `length` characters long.
If `length` is negative, it is counted from the end of `text`: the last `-length` characters are dropped,
and the words cut by that are dropped as well. If `length` is not a valid integer, an empty string is returned.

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
        """Returns true if `text` starts with `prefix`.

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
        """Returns true if `text` ends with `suffix`.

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
        """Truncates `text` to at most `length` characters, then removes trailing whitespace.
A negative `length` removes that many characters from the end of `text` instead.
If `length` is not a valid integer, `text` is returned without truncation.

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
    signature=N_("$swapprefix(text,prefix1,prefix2,…)"),
    documentation=N_(
        """Moves the specified prefixes from the beginning to the end of `text`. Multiple
prefixes can be specified as separate parameters. If no prefix is specified 'A'
and 'The' are used by default.
Prefixes are case-sensitive and must be followed by whitespace to match.
Leading and trailing whitespace is removed from `text`.

Example:

    $swapprefix(%albumartist%,A,An,The,La,Le,Les,Un,Une)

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
    signature=N_("$delprefix(text,prefix1,prefix2,…)"),
    documentation=N_(
        """Deletes the specified prefixes from the beginning of `text`. Multiple
prefixes can be specified as separate parameters.  If no prefix is specified 'A'
and 'The' are used by default.
Prefixes are case-sensitive and must be followed by whitespace to match.
Leading and trailing whitespace is removed from `text`.

Example:

    $delprefix(%albumartist%,A,An,The,La,Le,Les,Un,Une)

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
        """Returns true if `x` equals `a1` or `a2` or …
Functionally equivalent to `$or($eq(x,a1),$eq(x,a2),…)`.
Functionally equivalent to the eq2 plugin.
If no value to compare with is given, the result is false."""
    ),
)
def func_eq_any(parser, x, *args):
    # Inspired by the eq2 plugin by Brian Schweitzer.
    return '1' if x in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$ne_all(x,a1,a2,…)"),
    documentation=N_(
        """Returns true if `x` does not equal `a1` and `a2` and …
Functionally equivalent to `$and($ne(x,a1),$ne(x,a2),…)`.
Functionally equivalent to the ne2 plugin.
If no value to compare with is given, the result is true."""
    ),
)
def func_ne_all(parser, x, *args):
    # Inspired by the ne2 plugin by Brian Schweitzer.
    return '1' if x not in args else ''


@script_function(
    category=Category.CONDITIONAL,
    signature=N_("$eq_all(x,a1,a2,…)"),
    documentation=N_(
        """Returns true if `x` equals `a1` and `a2` and …
Functionally equivalent to `$and($eq(x,a1),$eq(x,a2),…)`.
If no value to compare with is given, the result is true.

Example:

    $if($eq_all(%albumartist%,%artist%,Justin Bieber),$set(engineer,Meat Loaf))
"""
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
        """Returns true if `x` does not equal `a1` or `a2` or …
Functionally equivalent to `$or($ne(x,a1),$ne(x,a2),…)`.
If no value to compare with is given, the result is false.

Example:

    $if($ne_any(%albumartist%,%trackartist%,%composer%),$set(lyricist,%composer%))
"""
    ),
)
def func_ne_any(parser, x, *args):
    return func_not(parser, func_eq_all(parser, x, *args))


@script_function(
    category=Category.TEXT,
    signature=N_("$title(text)"),
    documentation=N_(
        """Returns `text` in title case: the first character of every word is capitalized, and the other
characters are left unchanged (`$title(hELLO wORLD)` returns `HELLO WORLD`).

Example:

    $set(album,$title(%album%))
_Since Picard 2.1_"""
    ),
)
def func_title(parser, text):
    return titlecase(text)


@script_function(
    category=Category.CONDITIONAL,
    documentation=N_(
        """Returns true, if the file processed is an audio file.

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
        """Returns true, if the file processed is a video file.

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
        """Finds the location of one string within another.
Returns the index of the first occurrence of `needle` in `haystack`, or "" if `needle` was not found.
An empty `needle` is found at index 0.

_Since Picard 2.3_

Note that prior to Picard 2.3.2 `$find` returned "-1" if `needle` was not found."""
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
    documentation=N_("Returns `text` in reverse order."),
)
def func_reverse(parser, text):
    return text[::-1]


@script_function(
    category=Category.TEXT,
    signature=N_("$substr(text,start[,end])"),
    documentation=N_(
        """Returns the substring beginning with the character at the `start` index, up to
(but not including) the character at the `end` index. Indexes are
zero-based. Negative numbers will be counted back from the end of the
string. If the `start` or `end` indexes are left blank, they will default to
the start and end of the string respectively.
An index which is not an integer is handled as if it was left blank."""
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
    signature=N_("$getmulti(multi,index[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_("Gets the element at `index` from the multi-value `multi`."),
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
    signature=N_("$foreach(multi,code[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Iterates over each element found in the multi-value `multi`, executing
`code`. For each loop, the element value is first stored in the tag
`_loop_value` and the count is stored in the tag `_loop_count`. This allows
the element or count value to be accessed within the `code` script."""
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
        """Standard 'while' loop. Executes `code` repeatedly until `condition` no longer
evaluates to `True`. For each loop, the count is stored in the tag
`_loop_count`. This allows the count value to be accessed within the `code`
script. The function limits the maximum number of iterations to 1000 as a
safeguard against accidentally creating an infinite loop."""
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
    signature=N_("$map(multi,code[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Iterates over each element found in the multi-value `multi` and updates the
value of the element to the value returned by `code`, returning the updated
multi-value tag. For each loop, the element value is first stored in the tag
`_loop_value` and the count is stored in the tag `_loop_count`. This allows
the element or count value to be accessed within the `code` script.

Empty elements are kept.

Example:

    $map(First:A; Second:B,$upper(%_loop_count%=%_loop_value%))

Result: 1=FIRST:A; 2=SECOND:B
"""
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
    signature=N_("$join(multi,text[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        "Joins all elements in `multi`, placing `text` between each element, and returns the result as a string."
    ),
)
def func_join(parser, multi, join_phrase, separator=MULTI_VALUED_JOINER):
    join_phrase = str(join_phrase.eval(parser))
    multi_value = MultiValue(parser, multi, separator)
    return join_phrase.join(multi_value)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$slice(multi,start[,end[,separator=; ]])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a multi-value variable containing the elements between the `start` and
`end` indexes from the multi-value `multi`. Indexes are
zero based. Negative numbers will be counted back from the end of the list.
If the `start` or `end` indexes are left blank, they will default to the
start and end of the list respectively.
An index which is not an integer is handled as if it was left blank.

The following example will create a multi-value variable with all artists
in `%artists%` except the first, which can be used to create a "feat." list.

Examples:

    $setmulti(supporting_artists,$slice(%artists%,1))
    $setmulti(supporting_artists,$slice(%artists%,1,-1))
"""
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
    signature=N_("$datetime([format=%Y-%m-%d %H:%M:%S])"),
    documentation=N_(
        """Returns the current date and time in the specified `format`, which is based on
the standard Python `strftime` [format codes](https://strftime.org/). If no
`format` is specified the date/time will be returned in the form
`2020-02-05 14:26:32`.

Note: Platform-specific formatting codes should be avoided to help ensure the
portability of scripts across the different platforms.  These codes include:
remove zero-padding (e.g. `%-d` and `%-m` on Linux or macOS, and their
equivalent `%#d` and `%#m` on Windows); element length specifiers (e.g.
`%3Y`); and hanging '%' at the end of the format string."""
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
    signature=N_("$sortmulti(multi[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with the elements sorted in ascending order.

Example:

    $sortmulti(B; A; C)

Result: A; B; C
"""
    ),
)
def func_sortmulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(sorted(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$reversemulti(multi[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with the elements in reverse order.
This can be used in conjunction with the `$sortmulti` function to sort in
descending order.

Example:

    $reversemulti($sortmulti(B; A; C))

Result: C; B; A
"""
    ),
)
def func_reversemulti(parser, multi, separator=MULTI_VALUED_JOINER):
    multi_value = MultiValue(parser, multi, separator)
    return multi_value.separator.join(reversed(multi_value))


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$unique(multi[,case_sensitive[,separator=; ]])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with no duplicate elements, sorted in ascending order.
By default, a case-insensitive comparison of the elements is performed, and the
last of the elements differing only by case is kept.

Examples:

    $setmulti(foo,a; A; B; b; cd; Cd; cD; CD; a; A; b)
    $unique(%foo%)

Result: A; CD; b

    $setmulti(foo,a; A; B; b; a; b; A; B; cd)
    $unique(%foo%,True)

Result: A; B; a; b; cd
"""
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
        """Returns the name of the country for the specified country code. If the country code is invalid an empty string will be returned.
If `translate` is not blank, the output will be translated into the current locale language.
"""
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
        """Returns the name of the language for the specified three-character ISO 639-3 language code. If the language code is invalid an empty string will be returned.
The returned name is in English. For example, `$languagename(fra)` returns `French`.
If `translate` is not blank, that English name is translated into the current locale language.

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
    signature=N_("$year(date[,date_order=ymd])"),
    documentation=N_(
        """Returns the year portion of the specified date.  The default order is "ymd".  This can be changed by specifying
either "dmy" or "mdy".  The date is split on non-digit characters, so it must contain
the numbers in the expected order, e.g. `2020-02-05`. The numbers are not checked to form a real
date, e.g. the month `13` is returned as is. If the date does not contain a year, e.g. `foo`,
an empty string is returned.

_Since Picard 2.7_"""
    ),
)
def func_year(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).year


@script_function(
    category=Category.INFORMATION,
    signature=N_("$month(date[,date_order=ymd])"),
    documentation=N_(
        """Returns the month portion of the specified date.  The default order is "ymd".  This can be changed by specifying
either "dmy" or "mdy".  The date is split on non-digit characters, so it must contain
the numbers in the expected order, e.g. `2020-02-05`. The numbers are not checked to form a real
date, e.g. the month `13` is returned as is. If the date does not contain a month, e.g. `2000`,
an empty string is returned.

_Since Picard 2.7_"""
    ),
)
def func_month(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).month


@script_function(
    category=Category.INFORMATION,
    signature=N_("$day(date[,date_order=ymd])"),
    documentation=N_(
        """Returns the day portion of the specified date.  The default order is "ymd".  This can be changed by specifying
either "dmy" or "mdy".  The date is split on non-digit characters, so it must contain
the numbers in the expected order, e.g. `2020-02-05`. The numbers are not checked to form a real
date, e.g. the month `13` is returned as is. If the date does not contain a day, e.g. `2000-01-aa`,
an empty string is returned.

_Since Picard 2.7_"""
    ),
)
def func_day(parser, date_to_parse, date_order='ymd'):
    return _split_date(date_to_parse, date_order).day


@script_function(
    category=Category.INFORMATION,
    signature=N_("$dateformat(date[,format=%Y-%m-%d[,date_order=ymd]])"),
    documentation=N_(
        """Returns the input date in the specified `format`, which is based on the standard
Python `strftime` [format codes](https://strftime.org/). If no `format` is
specified the date will be returned in the form `2020-02-05`.  If the date or
format are invalid an empty string will be returned.

The default order for the input date is "ymd".  This can be changed by specifying
either "dmy" or "mdy".

Note: Platform-specific formatting codes should be avoided to help ensure the
portability of scripts across the different platforms.  These codes include:
remove zero-padding (e.g. `%-d` and `%-m` on Linux or macOS, and their
equivalent `%#d` and `%#m` on Windows); element length specifiers (e.g.
`%3Y`); and hanging '%' at the end of the format string.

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
        """Returns '1' if the argument is a multi-value tag and there are more than one elements, otherwise an empty string.

Example:

    $is_multi(%artists%)

Result: 1 if there is more than one artist, otherwise "".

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
        """Removes all empty string elements from the multi-value variable.
The original variable is updated.
Use `$removemulti` to get a copy without empty elements and leave the original variable unchanged.

Example:

    $setmulti(test,one; ; two; three)
    $cleanmulti(test)

Result: Returns "" and sets the value of 'test' to ["one", "two", "three"].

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
    signature=N_("$removemulti(multi[,pattern[,separator=; ]])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` without the elements matching the
[regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) `pattern`.
If `pattern` is omitted or empty, the empty elements are removed.
The pattern can match anywhere in an element, use `^` and `\\$` to match the whole element.
Use `\\(?i\\)` at the start of the pattern for a case-insensitive match.
An invalid pattern removes nothing. The original variable is not updated.

Examples:

    $setmulti(genre,Pop; ; Rock; Pop Punk; Jazz)
    $removemulti(%genre%)
    $removemulti(%genre%,^Pop\\$)
    $removemulti(%genre%,\\(?i\\)pop)

Results: "Pop; Rock; Pop Punk; Jazz", "; Rock; Pop Punk; Jazz" and "; Rock; Jazz"

_Since Picard 3.1_"""
    ),
)
def func_removemulti(parser, multi, pattern=None, separator=MULTI_VALUED_JOINER):
    pattern = pattern.eval(parser) if pattern is not None else ''
    return _filter_multi(parser, multi, pattern or None, separator, keep=False)


@script_function(
    category=Category.MULTI_VALUE,
    eval_args=False,
    signature=N_("$keepmulti(multi,pattern[,separator=; ])"),
    notes=(NOTE_MULTI,),
    documentation=N_(
        """Returns a copy of the multi-value `multi` with only the elements matching the
[regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax) `pattern`.
The pattern can match anywhere in an element, use `^` and `\\$` to match the whole element.
Use `\\(?i\\)` at the start of the pattern for a case-insensitive match.
An empty or invalid pattern keeps everything. The original variable is not updated.

Examples:

    $setmulti(genre,Pop; Rock; Pop Punk; Jazz)
    $keepmulti(%genre%,^\\(Rock|Jazz\\)\\$)
    $keepmulti(%genre%,Pop)

Results: "Rock; Jazz" and "Pop; Pop Punk"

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
        """Returns the minimum value using the comparison specified in `type`.

Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is empty.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".

`type` is required, but it can be left empty.

Can be used with an arbitrary number of arguments.  Multi-value arguments
will be expanded automatically.

_Since Picard 2.9_"""
    ),
)
def func_min(parser, _type, x, *args):
    return _extract(min, _type, x, *args)


@script_function(
    category=Category.INFORMATION,
    signature=N_("$max(type,x,…)"),
    documentation=N_(
        """Returns the maximum value using the comparison specified in `type`.

Possible values of `type` are "int" (integer), "float" (floating point), "text"
(case-sensitive text), "nocase" (case-insensitive text) and "auto" (automatically
determine the type of arguments provided), with "auto" used as the default
comparison method if `type` is empty.  The "auto" type will use the
first type that applies to both arguments in the following order of preference:
"int", "float" and "text".

`type` is required, but it can be left empty.

Can be used with an arbitrary number of arguments.  Multi-value arguments
will be expanded automatically.

_Since Picard 2.9_"""
    ),
)
def func_max(parser, _type, x, *args):
    return _extract(max, _type, x, *args)
