# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2009, 2012 Lukáš Lalinský
# Copyright (C) 2007 Javier Kohen
# Copyright (C) 2008-2011, 2014-2015, 2018-2021, 2023-2024 Philipp Wolfer
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009 Nikolai Prokoschenko
# Copyright (C) 2011-2012 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2012 stephen
# Copyright (C) 2012, 2014, 2017 Wieland Hoffmann
# Copyright (C) 2013-2014, 2017-2021, 2023-2026 Laurent Monin
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2016-2017 Ville Skyttä
# Copyright (C) 2017-2018 Antonio Larrosa
# Copyright (C) 2018 Calvin Walton
# Copyright (C) 2018 virusMac
# Copyright (C) 2020-2021, 2023 Bob Swift
# Copyright (C) 2025 Khoa Nguyen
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


from picard import log
from picard.config import get_config
from picard.const.defaults import (
    DEFAULT_FILE_NAMING_FORMAT,
    DEFAULT_NAMING_PRESET_ID,
)
from picard.extension_points import script_functions
from picard.i18n import (
    N_,
    gettext as _,
)

# Those imports are required to actually parse the code and interpret decorators
import picard.script.functions  # noqa: F401 # pylint: disable=unused-import
from picard.script.parser import (  # noqa: F401 # pylint: disable=unused-import
    MultiValue,
    ScriptEndOfFile,
    ScriptError,
    ScriptExpression,
    ScriptFunction,
    ScriptParseError,
    ScriptParser,
    ScriptRuntimeError,
    ScriptSyntaxError,
    ScriptText,
    ScriptUnicodeError,
    ScriptUnknownFunction,
    ScriptVariable,
)
from picard.script.serializer import FileNamingScriptInfo


class TaggingScriptSetting:
    def __init__(self, pos=0, name="", enabled=False, content=""):
        self.pos = pos
        self.name = name
        self.enabled = enabled
        self.content = content


def iter_tagging_scripts_from_config(config=None):
    if config is None:
        config = get_config()
    yield from iter_tagging_scripts_from_tuples(config.setting['list_of_scripts'])


def iter_tagging_scripts_from_tuples(tuples):
    for pos, name, enabled, content in tuples:
        yield TaggingScriptSetting(pos=pos, name=name, enabled=enabled, content=content)


def save_tagging_scripts_to_config(scripts, config=None):
    if config is None:
        config = get_config()
    config.setting['list_of_scripts'] = [(s.pos, s.name, s.enabled, s.content) for s in scripts]


def iter_active_tagging_scripts(config=None):
    """Returns an iterator over the enabled and not empty tagging scripts."""
    if config is None:
        config = get_config()
    if not config.setting['enable_tagger_scripts']:
        return
    for script in iter_tagging_scripts_from_config(config=config):
        if script.enabled and script.content:
            yield script


def iter_unknown_script_functions(config=None):
    """Yield the options page, script name and first unknown function of each active script."""
    if config is None:
        config = get_config()
    settings = config.setting
    scripts = [
        ('scripting', script.name or _("Tagging script"), script.content)
        for script in iter_active_tagging_scripts(config)
    ]
    if settings['rename_files'] or settings['move_files']:
        scripts.append(('filerenaming', _("File naming script"), get_file_naming_script(settings)))
    if settings['save_images_to_files']:
        scripts.append(('cover', _("Cover art naming script"), settings['cover_image_filename']))

    parser = ScriptParser()
    for page, name, content in scripts:
        try:
            parser.parse(content)
        except ScriptUnknownFunction as error:
            yield page, name, error.function_name
        except ScriptParseError:
            # Other errors are handled by the script editors. Keep checking the other scripts.
            continue


class ScriptFunctionDocError(Exception):
    pass


class ScriptFunctionDocUnknownFunctionError(ScriptFunctionDocError):
    pass


class ScriptFunctionDocNoDocumentationError(ScriptFunctionDocError):
    pass


def script_function_documentation(name, fmt, functions=None, postprocessor=None):
    if functions is None:
        functions = dict(script_functions.ext_point_script_functions)
    if name not in functions:
        raise ScriptFunctionDocUnknownFunctionError(
            "no such function: %s (known functions: %r)" % (name, [name for name in functions])
        )

    if fmt == 'html':
        return functions[name].htmldoc(postprocessor)
    elif fmt == 'markdown':
        return functions[name].markdowndoc(postprocessor)
    else:
        raise ScriptFunctionDocNoDocumentationError(
            "no such documentation format: %s (known formats: html, markdown)" % fmt
        )


def script_function_names(functions=None, category=None):
    """Names of the script functions, sorted. Only those of `category` if it is given."""
    if functions is None:
        functions = dict(script_functions.ext_point_script_functions)
    for name in sorted(functions):
        if category is None or functions[name].category == category:
            yield name


def script_function_documentation_all(fmt='markdown', pre='', post='', postprocessor=None, category=None):
    functions = dict(script_functions.ext_point_script_functions)
    doc_elements = []
    for name in script_function_names(functions, category):
        doc_element = script_function_documentation(name, fmt, functions=functions, postprocessor=postprocessor)
        if doc_element:
            doc_elements.append(pre + doc_element + post)
    return "\n".join(doc_elements)


def get_file_naming_script(settings):
    """Retrieve the file naming script.

    Args:
        settings (ConfigSection): Object containing the user settings

    Returns:
        str: The text of the selected file naming script. If none is selected,
            or the selected one cannot be found, the first configured script,
            or else the default one: the same fallback the GUI applies when it
            starts, so a configuration it has never seen (e.g. a new one used
            from the command line) names files properly rather than not at all.
    """
    # Self-import for forward reference to presets defined later in this module
    from picard.script import get_file_naming_script_presets

    scripts = settings['file_renaming_scripts']
    selected_id = settings['active_file_naming_script_id']
    if selected_id:
        if scripts and selected_id in scripts:
            return scripts[selected_id]['script']
        for item in get_file_naming_script_presets():
            if item['id'] == selected_id:
                return str(item['script'])
        log.warning("File naming script '%s' not found, using a fallback", selected_id)
    if scripts:
        return next(iter(scripts.values()))['script']
    return DEFAULT_FILE_NAMING_FORMAT


def get_file_naming_script_presets():
    """Generator of preset example file naming script objects.

    Yields:
        FileNamingScriptInfo: the next example FileNamingScriptInfo object
    """
    AUTHOR = "MusicBrainz Picard Development Team"
    DESCRIPTION = _(
        "This preset example file naming script does not require any special settings, tagging scripts or plugins."
    )
    LICENSE = "GNU Public License version 2"

    def preset_title(number, title):
        return _("Preset %(number)d: %(title)s") % {
            'number': number,
            'title': _(title),
        }

    yield FileNamingScriptInfo(
        id=DEFAULT_NAMING_PRESET_ID,
        title=preset_title(1, N_("Default file naming script")),
        script=DEFAULT_FILE_NAMING_FORMAT,
        author=AUTHOR,
        description=DESCRIPTION,
        version="1.0",
        license=LICENSE,
        last_updated="2019-08-05 13:40:00 UTC",
        script_language_version="1.0",
    )

    yield FileNamingScriptInfo(
        id="Preset 2",
        title=preset_title(2, N_("[album artist]/[album]/[track #]. [title]")),
        script="%albumartist%/\n%album%/\n%tracknumber%. %title%",
        author=AUTHOR,
        description=DESCRIPTION,
        version="1.0",
        license=LICENSE,
        last_updated="2021-04-12 21:30:00 UTC",
        script_language_version="1.0",
    )

    yield FileNamingScriptInfo(
        id="Preset 3",
        title=preset_title(3, N_("[album artist]/[album]/[disc and track #] [artist] - [title]")),
        script=(
            "$if2(%albumartist%,%artist%)/\n"
            "$if(%albumartist%,%album%/,)\n"
            "$if($gt(%totaldiscs%,1),%discnumber%-,)\n"
            "$if($and(%albumartist%,%tracknumber%),$num(%tracknumber%,2) ,)\n"
            "$if(%_multiartist%,%artist% - ,)\n"
            "%title%"
        ),
        author=AUTHOR,
        description=DESCRIPTION,
        version="1.0",
        license=LICENSE,
        last_updated="2021-04-12 21:30:00 UTC",
        script_language_version="1.0",
    )
