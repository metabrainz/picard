# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2009, 2012 Lukáš Lalinský
# Copyright (C) 2007 Javier Kohen
# Copyright (C) 2008-2011, 2014-2015, 2018-2021, 2023, 2025-2026 Philipp Wolfer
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
# Copyright (C) 2020-2023, 2025 Bob Swift
# Copyright (C) 2021 Adam James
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
from collections.abc import (
    Callable,
    Sequence,
)
from dataclasses import (
    dataclass,
    field,
)
from enum import Enum
from html import escape
from inspect import (
    FullArgSpec,
    getfullargspec,
)
from typing import NamedTuple

from picard.extension_points import (
    PLUGIN_MODULE_PREFIX,
    PLUGIN_MODULE_PREFIX_LEN,
)
from picard.i18n import (
    N_,
    gettext as _,
    ngettext,
)
from picard.plugin import ExtensionPoint


markdown: Callable[[str], str] | None = None

try:
    from markdown import markdown  # type: ignore[unresolved-import,no-redef]
except ImportError:
    pass


Bound = namedtuple('Bound', ['lower', 'upper'])


class ScriptFunctionCategory(Enum):
    """Category of a script function, as in the documentation.

    ``id`` is a stable identifier, ``title`` is the translated name.
    """

    ASSIGNMENT = 'assignment', N_("Assignment")
    TEXT = 'text', N_("Text")
    MULTI_VALUE = 'multi-value', N_("Multi-Value")
    MATHEMATICAL = 'mathematical', N_("Mathematical")
    CONDITIONAL = 'conditional', N_("Conditional")
    INFORMATION = 'information', N_("Information")
    LOOP = 'loop', N_("Loop")
    MISCELLANEOUS = 'miscellaneous', N_("Miscellaneous")

    def __init__(self, id: str, title: str) -> None:
        self.id = id
        self._title = title

    @property
    def title(self) -> str:
        return _(self._title)


# The result of an example is shown after this marker, in the code block (text) or in its own element (HTML)
RESULT_MARKER = '=>'
RESULT_MARKER_HTML = '⇒'


# Category of the functions which don't choose one, e.g. from plugins
DEFAULT_CATEGORY = ScriptFunctionCategory.MISCELLANEOUS


@dataclass(frozen=True, slots=True)
class ScriptExample:
    """Example of use of a script function, which can be verified by the tests.

    ``script`` is the example as it is shown to the user. It can span several lines,
    typically to set up variables first. The lines are joined without any separator
    before the script is evaluated, so only the output of the last function counts.

    ``result`` is the expected output of the script. If it is ``None`` the result
    is not shown and not verified (e.g. it depends on the current time or on a file),
    the script is only expected to run without error.

    ``description`` is an optional translatable text shown before the example.
    The script and its result are never translated.

    ``no_test`` excludes the example from the tests, for a ``result`` which cannot be
    verified without a context the tests don't have (e.g. a file, an album, the
    language of the user interface). The result is still shown.

    Only ``script`` can be given as a positional argument, so fields can be added
    later without breaking existing code.
    """

    script: str
    result: str | None = field(default=None, kw_only=True)
    description: str | None = field(default=None, kw_only=True)
    no_test: bool = field(default=False, kw_only=True)

    @property
    def source(self) -> str:
        """The script as it is evaluated."""
        return ''.join(self.script.splitlines())

    def markdown(self) -> str:
        """Translated example, in Markdown."""
        parts = []
        if self.description:
            parts.append(_(self.description))
        lines = self.script.splitlines()
        if self.result is not None:
            lines.append(f'{RESULT_MARKER} "{self.result}"')
        parts.append('\n'.join(f'    {line}' for line in lines))
        return '\n\n'.join(parts)

    def html(self) -> str:
        """Translated example, in HTML. The result has its own class, to style it."""
        code = f'<code class="script">{escape(self.script, quote=False)}</code>'
        if self.result is not None:
            code += f'\n<code class="result">{RESULT_MARKER_HTML} "{escape(self.result, quote=False)}"</code>'
        description = f'<div class="description">{markdown(_(self.description))}</div>\n' if self.description else ''
        return f'<div class="example">\n{description}<pre>{code}</pre>\n</div>'


class Since(NamedTuple):
    """Version of Picard which introduced a script function.

    ``version`` is the Picard version, e.g. "3.1", or ``None`` if only a
    ``comment`` is relevant. ``comment`` is an optional translatable text
    completing the version, e.g. "previously as a plugin since Picard 0.13".
    """

    version: str | None = None
    comment: str | None = None

    def markdown(self) -> str:
        """Translated text, in Markdown, e.g. "_Since Picard 3.1_"."""
        parts = []
        if self.version:
            parts.append(_("Since Picard {version}").format(version=self.version))
        if self.comment:
            parts.append(_(self.comment))
        return f'_{", ".join(parts)}_' if parts else ''


class FunctionDocumentation(NamedTuple):
    """Translated documentation of a script function, split into its parts, and its rendering.

    ``description`` is the documentation text, in Markdown. ``notes`` are shared
    explanations, in Markdown, shown after the first paragraph of ``description``.
    ``warnings`` are shared cautions, in Markdown, shown after the description.
    The category comes first, ``examples`` follow the description and the notes,
    and ``since`` is shown last.
    """

    description: str
    notes: tuple[str, ...]
    examples: tuple[ScriptExample, ...]
    since: Since | None
    category: ScriptFunctionCategory
    warnings: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        """Description, notes and warnings, in Markdown.

        The notes follow the first paragraph, and the warnings follow the description.
        """
        first, _separator, rest = self.description.partition('\n\n')
        if not self.notes:
            first, rest = self.description, ''
        warnings = (_("Warning: {warning}").format(warning=warning) for warning in self.warnings)
        return '\n\n'.join(part for part in (first, '\n\n'.join(self.notes), rest, *warnings) if part)

    @property
    def category_markdown(self) -> str:
        """Translated category, in Markdown, e.g. "_Category: Text_"."""
        return '_' + _("Category: {category}").format(category=self.category.title) + '_'

    @property
    def examples_title(self) -> str:
        return ngettext("Example:", "Examples:", len(self.examples))

    def markdown(self) -> str:
        """The documentation, in Markdown, without the title."""
        parts = [self.category_markdown, self.text]
        if self.examples:
            parts.append('\n\n'.join((self.examples_title, *(example.markdown() for example in self.examples))))
        if self.since:
            parts.append(self.since.markdown())
        return '\n\n'.join(part for part in parts if part)

    def html(self) -> str:
        """The documentation, in HTML, without the title. Requires the markdown module.

        The examples are not rendered from Markdown, to let their results be styled.
        """
        html = f'<div class="category">\n{markdown(self.category_markdown)}\n</div>\n{markdown(self.text)}'
        if self.examples:
            examples = '\n'.join(example.html() for example in self.examples)
            html += f'\n<div class="examples">\n<p>{self.examples_title}</p>\n{examples}\n</div>'
        if self.since:
            html += f'\n<div class="since">\n{markdown(self.since.markdown())}\n</div>'
        return html.strip()

    def fields(self) -> dict[str, object]:
        """The documentation, as separate fields for tools which format it themselves."""
        since = None
        if self.since:
            since = {'version': self.since.version, 'comment': _(self.since.comment) if self.since.comment else None}
        examples = [
            {
                'script': example.script,
                'result': example.result,
                'description': _(example.description) if example.description else None,
                'no_test': example.no_test,
            }
            for example in self.examples
        ]
        return {
            'description': self.description,
            'notes': list(self.notes),
            'warnings': list(self.warnings),
            'examples': examples,
            'since': since,
            'category': {'id': self.category.id, 'title': self.category.title},
            'labels': self.labels(),
        }

    def labels(self) -> dict[str, str | None]:
        """Translated labels used around the fields, for tools which format them themselves.

        ``category`` and ``since`` are templates, with ``{category}`` and ``{version}``
        placeholders left for the caller to fill. ``examples`` is ``None`` without examples.
        """
        return {
            'category': _("Category: {category}"),
            'examples': self.examples_title if self.examples else None,
            'since': _("Since Picard {version}"),
        }


class FunctionRegistryItem:
    def __init__(
        self,
        function: Callable,
        eval_args: bool,
        argcount: Bound | None,
        documentation: str | Sequence[str] | None = None,
        name: str | None = None,
        module: str | None = None,
        signature: str | None = None,
        notes: tuple[str, ...] = (),
        examples: tuple[ScriptExample, ...] = (),
        since: str | Since | None = None,
        category: ScriptFunctionCategory = DEFAULT_CATEGORY,
        warnings: tuple[str, ...] = (),
    ) -> None:
        self.function = function
        self.eval_args = eval_args
        self.argcount = argcount
        self.documentation = documentation
        self.name = name
        self.module = module
        self.signature = signature
        self.notes = notes
        self.warnings = warnings
        self.examples = examples
        self.category = category
        self.since = Since(since) if isinstance(since, str) else since
        self.plugin_id = None
        if module and module.startswith(PLUGIN_MODULE_PREFIX):
            self.plugin_id = module[PLUGIN_MODULE_PREFIX_LEN:]

    @property
    def documentation_paragraphs(self) -> tuple[str, ...]:
        """Untranslated documentation, as a tuple of translatable strings."""
        if not self.documentation:
            return ()
        if isinstance(self.documentation, str):
            return (self.documentation,)
        return tuple(self.documentation)

    def __repr__(self) -> str:
        doc = None
        if self.documentation:
            doc = '"""%s"""' % '\n\n'.join(self.documentation_paragraphs)
        return (
            f'{self.__class__.__name__}({self.function}, {self.eval_args}, {self.argcount}, '
            f'{self.signature}, {doc}, {self.name}, {self.module})'
        )

    def _postprocess(self, data: str, postprocessor: Callable | None) -> str:
        if postprocessor is not None:
            data = postprocessor(data, function=self)
        return data

    def markdown_title(self) -> str:
        """Translated signature, as Markdown code, or an empty string."""
        return f'`{_(self.signature)}`' if self.signature else ''

    def documentation_parts(self) -> FunctionDocumentation:
        """Translated documentation, split into its parts."""
        # Each string is translated on its own, and they are joined as paragraphs
        description = '\n\n'.join(_(text).strip() for text in self.documentation_paragraphs if text)
        notes = tuple(_(note) for note in self.notes)
        warnings = tuple(_(warning) for warning in self.warnings)
        return FunctionDocumentation(description, notes, tuple(self.examples), self.since, self.category, warnings)

    def markdown_body(self) -> str:
        """Translated documentation, notes and examples, in Markdown."""
        return self.documentation_parts().markdown()

    def markdowndoc(self, postprocessor: Callable | None = None) -> str:
        ret = ''
        if self.signature:
            ret = f'{self.markdown_title()}\n\n'
        ret += self.markdown_body()
        return self._postprocess(ret.strip(), postprocessor)

    def html_body(self) -> str:
        """Same as `markdown_body()`, in HTML, or an empty string without the markdown module."""
        return self.documentation_parts().html() if markdown is not None else ''

    def htmldoc(self, postprocessor: Callable | None = None) -> str:
        ret = ''
        if markdown is not None:
            ret = '\n'.join(part for part in (markdown(self.markdown_title()), self.html_body()) if part)
        return self._postprocess(ret, postprocessor)


ext_point_script_functions = ExtensionPoint[tuple[str, FunctionRegistryItem]](label='script_functions')


def register_script_function(
    function: Callable,
    name: str | None = None,
    eval_args: bool = True,
    check_argcount: bool = True,
    documentation: str | Sequence[str] | None = None,
    signature: str | None = None,
    notes: tuple[str, ...] = (),
    examples: tuple[ScriptExample, ...] = (),
    since: str | Since | None = None,
    category: ScriptFunctionCategory = DEFAULT_CATEGORY,
    warnings: tuple[str, ...] = (),
) -> None:
    """Registers a script function. If ``name`` is ``None``,
    ``function.__name__`` will be used.
    If ``eval_args`` is ``False``, the arguments will not be evaluated before being
    passed to ``function``.
    If ``check_argcount`` is ``False`` the number of arguments passed to the
    function will not be verified.
    If ``documentation`` is ``None``, ``function.__doc__`` will be used.
    ``documentation`` can be a sequence of strings, each one is translated on its
    own, and they are joined as paragraphs. It allows sharing a paragraph between
    functions.
    ``notes`` are translatable paragraphs added to the documentation, they allow
    sharing the same explanation between functions.
    ``warnings`` are translatable cautions shown after the documentation and the notes,
    they allow sharing the same warning between functions.
    ``examples`` are shown after the documentation and checked by the tests.
    ``since`` is the Picard version which introduced the function, as a string or a ``Since``.
    ``category`` is the ``ScriptFunctionCategory`` of the function, "Miscellaneous" by default."""

    if not isinstance(category, ScriptFunctionCategory):
        raise TypeError(f"Script function category must be a ScriptFunctionCategory, not {category!r}")
    if (
        documentation is not None
        and not isinstance(documentation, str)
        and not all(isinstance(text, str) for text in documentation)
    ):
        raise TypeError(
            f"Script function documentation must be a string or a sequence of strings, not {documentation!r}"
        )
    for example in examples:
        if not isinstance(example, ScriptExample):
            raise TypeError(f"Script function examples must be ScriptExample instances, not {example!r}")

    argspec = getfullargspec(function)

    required_kwonlyargs = len(argspec.kwonlyargs)
    if argspec.kwonlydefaults is not None:
        required_kwonlyargs -= len(argspec.kwonlydefaults.keys())
    if required_kwonlyargs:
        raise TypeError("Functions with required keyword-only parameters are not supported")

    args = len(argspec.args) - 1  # -1 for the parser
    varargs = argspec.varargs is not None
    defaults = len(argspec.defaults) if argspec.defaults else 0

    if check_argcount:
        argcount = Bound(args - defaults, args if not varargs else None)
    else:
        argcount = None

    if not documentation:
        documentation = function.__doc__

    if name is None:
        name = getattr(function, "__name__", str(function))

    if not signature:
        signature = generate_function_signature(name, argspec)

    ext_point_script_functions.register(
        function.__module__,
        (
            name,
            FunctionRegistryItem(
                function,
                eval_args,
                argcount,
                documentation=documentation,
                name=name,
                module=function.__module__,
                signature=signature,
                notes=notes,
                examples=examples,
                since=since,
                category=category,
                warnings=warnings,
            ),
        ),
    )


def script_function(
    name: str | None = None,
    eval_args: bool = True,
    check_argcount: bool = True,
    prefix: str = 'func_',
    documentation: str | Sequence[str] | None = None,
    signature: str | None = None,
    notes: tuple[str, ...] = (),
    examples: tuple[ScriptExample, ...] = (),
    since: str | Since | None = None,
    category: ScriptFunctionCategory = DEFAULT_CATEGORY,
    warnings: tuple[str, ...] = (),
) -> Callable:
    """Decorator helper to register script functions

    It calls ``register_script_function()`` and share same arguments
    Extra optional arguments:
        ``prefix``: define the prefix to be removed from defined function to name script function
                    By default, ``func_foo`` will create ``foo`` script function

    Example:
        @script_function(eval_args=False)
        def func_myscriptfunc():
            ...
    """

    def script_function_decorator(func):
        fname = func.__name__
        if name is None and prefix and fname.startswith(prefix):
            sname = fname[len(prefix) :]
        else:
            sname = name
        register_script_function(
            func,
            name=sname,
            eval_args=eval_args,
            check_argcount=check_argcount,
            documentation=documentation,
            signature=signature,
            notes=notes,
            examples=examples,
            since=since,
            category=category,
            warnings=warnings,
        )
        return func

    return script_function_decorator


class ParamSpec:
    class EmptyDefault:
        """Represents an empty script function parameter"""

        pass

    def __init__(self) -> None:
        self._params: list[tuple[str, object]] = []

    def append(self, name: str, default: object = None) -> None:
        self._params.append((name, default))

    def __str__(self) -> str:
        spec = ''

        default_depth = 0
        for i, (arg, default) in enumerate(self._params):
            if default:
                default_depth += 1
                spec += '['
            if i > 0:
                spec += ','
            spec += arg
            if default and not isinstance(default, ParamSpec.EmptyDefault):
                spec += f'={str(default)}'

        spec += ']' * default_depth
        return spec


def generate_function_signature(name: str, argspec: FullArgSpec) -> str:
    """Takes a callable and generates a description of the script function signature"""
    params = ParamSpec()
    if argspec.args:
        args = argspec.args[1:]  # ignore the first argument, it's the ScriptParser
        defaults = argspec.defaults
        default_count = len(defaults) if defaults else 0
        for arg in args[:-default_count] if default_count else args:
            params.append(arg)
        if defaults:
            for arg, default in zip(args[-default_count:], defaults, strict=True):
                params.append(arg, default or ParamSpec.EmptyDefault())
    if argspec.varargs:
        params.append('…')

    return f"${name}({str(params)})"
