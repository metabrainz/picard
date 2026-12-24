# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Indraneel Rananaware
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

"""Tests for `MainWindow.set_statusbar_message`."""

from unittest.mock import (
    Mock,
    patch,
)

from picard.ui.mainwindow import MainWindow


def make_mainwindow():
    """A MainWindow stand-in with the real `set_statusbar_message` bound to it."""
    mainwindow = Mock(spec=MainWindow)
    mainwindow.statusBar.return_value = Mock()
    return mainwindow


def set_statusbar_message(mainwindow, message, *args, **kwargs):
    """Call the real method on `mainwindow`, returning the patched `thread.to_main`."""
    with patch('picard.ui.mainwindow.thread.to_main') as to_main:
        MainWindow.set_statusbar_message(mainwindow, message, *args, **kwargs)
    return to_main


def test_translate_gets_the_untranslated_template():
    """The gettext lookup must see the template, not the finished message."""
    mainwindow = make_mainwindow()
    translated = []

    def translate(message):
        translated.append(message)
        return message

    to_main = set_statusbar_message(
        mainwindow,
        'Loading album %(id)s …',
        {'id': 'abc'},
        echo=None,
        translate=translate,
        history=None,
    )

    assert translated == ['Loading album %(id)s …']
    to_main.assert_called_once_with(mainwindow.statusBar().showMessage, 'Loading album abc …', 0)


def test_the_translated_message_is_formatted_after_translation():
    mainwindow = make_mainwindow()
    templates = []

    def translate(message):
        templates.append(message)
        return "Chargement de l'album %(id)s …"

    to_main = set_statusbar_message(
        mainwindow,
        'Loading album %(id)s …',
        {'id': 'abc'},
        echo=None,
        translate=translate,
        history=None,
    )

    assert templates == ['Loading album %(id)s …']
    to_main.assert_called_once_with(mainwindow.statusBar().showMessage, "Chargement de l'album abc …", 0)


def test_echo_gets_the_formatted_untranslated_message():
    mainwindow = make_mainwindow()
    echo = Mock()

    set_statusbar_message(
        mainwindow,
        'Loading album %(id)s …',
        {'id': 'abc'},
        echo=echo,
        translate=None,
        history=None,
    )

    echo.assert_called_once_with('Loading album abc …')


def test_a_message_with_a_literal_percent_sign_is_not_formatted_again():
    """The path of the original crash: a finished message holding a `%` (PICARD-3636)."""
    mainwindow = make_mainwindow()

    to_main = set_statusbar_message(
        mainwindow,
        'Calculating ReplayGain for 100% Hits…',
        echo=None,
        translate=None,
        history=None,
    )

    to_main.assert_called_once_with(mainwindow.statusBar().showMessage, 'Calculating ReplayGain for 100% Hits…', 0)
