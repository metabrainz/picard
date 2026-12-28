# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Mrityunjay Singh
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.

from unittest.mock import (
    Mock,
    patch,
)

from picard import log
from picard.config import get_config
from picard.file import File

import pytest

from picard.ui.scripteditor.examples import ScriptEditorExamples


UNKNOWN_FUNCTION = '$plugin_gone(%title%)'
SYNTAX_ERROR = '$set(title'
VALID = '$set(title,Changed)'


@pytest.fixture()
def make_examples():
    setting = get_config().setting
    setting['rename_files'] = True
    setting['move_files'] = False
    setting['enable_tagger_scripts'] = True

    def _make_examples(*scripts, naming_script='%title%', filenames=('song.flac',)):
        tagger = Mock()
        tagger.window.selected_objects = []
        tagger.files = {}
        for filename in filenames:
            # Tagger scripts only run for files with unchanged tags, which the default examples are not
            file = File(filename)
            file.metadata['title'] = 'Title'
            file.orig_metadata.copy(file.metadata)
            tagger.files[file.filename] = file
        setting['list_of_scripts'] = [(pos, name, True, content) for pos, (name, content) in enumerate(scripts)]
        examples = ScriptEditorExamples(tagger)
        examples.script_text = naming_script
        examples.update_sample_example_files()
        return examples

    return _make_examples


@pytest.fixture()
def example_names(make_examples):
    def _example_names(*scripts, **kwargs):
        return make_examples(*scripts, **kwargs).get_examples()

    return _example_names


@pytest.mark.parametrize('broken', [UNKNOWN_FUNCTION, SYNTAX_ERROR], ids=['unknown-function', 'syntax-error'])
def test_broken_tagger_script_keeps_example(example_names, broken):
    assert example_names(('broken', broken)) == [('song.flac', 'Title.flac')]


@pytest.mark.parametrize(
    'contents',
    [(UNKNOWN_FUNCTION, VALID), (VALID, UNKNOWN_FUNCTION)],
    ids=['broken-first', 'broken-last'],
)
def test_other_tagger_scripts_still_apply(example_names, contents):
    scripts = [(f'script {pos}', content) for pos, content in enumerate(contents)]

    assert example_names(*scripts) == [('song.flac', 'Changed.flac')]


def test_tagger_script_runtime_error_keeps_earlier_changes(example_names):
    # Which format codes strftime rejects depends on the platform
    with patch('picard.script.functions.datetime') as fake_datetime:
        fake_datetime.datetime.now().astimezone().strftime.side_effect = ValueError
        assert example_names(('runtime error', '$set(title,Partial)$datetime()')) == [('song.flac', 'Partial.flac')]


def test_broken_tagger_script_is_logged(example_names):
    with patch.object(log, 'warning') as warning:
        example_names(('Removed plugin', UNKNOWN_FUNCTION))

    warning.assert_called_once()
    message, *args = warning.call_args.args
    logged = message % tuple(args)
    assert 'Removed plugin' in logged
    assert 'song.flac' in logged
    assert "Unknown function '$plugin_gone'" in logged


def test_broken_tagger_script_is_logged_once_per_sample(make_examples):
    with patch.object(log, 'warning') as warning:
        examples = make_examples(('Removed plugin', UNKNOWN_FUNCTION), filenames=('one.flac', 'two.flac'))
        examples.update_examples()
        examples.update_examples()

    warning.assert_called_once()


def test_new_sample_logs_broken_tagger_script_again(make_examples):
    with patch.object(log, 'warning') as warning:
        examples = make_examples(('Removed plugin', UNKNOWN_FUNCTION))
        examples.update_sample_example_files()

    assert warning.call_count == 2


@pytest.mark.parametrize(
    'scripts',
    [
        (('first', UNKNOWN_FUNCTION), ('second', UNKNOWN_FUNCTION)),
        (('same name', UNKNOWN_FUNCTION), ('same name', SYNTAX_ERROR)),
    ],
    ids=['same-error', 'same-name'],
)
def test_each_tagger_script_failure_is_logged(make_examples, scripts):
    with patch.object(log, 'warning') as warning:
        make_examples(*scripts, filenames=('one.flac', 'two.flac'))

    assert [call.args[1] for call in warning.call_args_list] == [name for name, _content in scripts]


def test_broken_naming_script_gives_blank_example(example_names):
    assert example_names(naming_script=UNKNOWN_FUNCTION) == [('', '')]
