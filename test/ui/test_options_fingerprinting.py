# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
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


from picard.config import get_config

from picard.ui.options.fingerprinting import FingerprintingOptionsPage


def test_fingerprinting_options_max_duration_diff_registered():
    assert FingerprintingOptionsPage.OPTIONS['acoustid_max_duration_diff'] == {
        'widgets': ['acoustid_max_duration_diff'],
    }


def test_fingerprinting_options_max_duration_diff_bounds_load_save(qapp, patch_tagger_instance, monkeypatch):
    patch_tagger_instance('picard.ui.options')
    config = get_config()
    config.setting['acoustid_max_duration_diff'] = 12
    monkeypatch.setattr(FingerprintingOptionsPage, '_acoustid_fpcalc_check', lambda self: None)

    page = FingerprintingOptionsPage()
    try:
        assert page.ui.acoustid_max_duration_diff.minimum() == 1
        assert page.ui.acoustid_max_duration_diff.maximum() == 30

        page.load()
        assert page.ui.acoustid_max_duration_diff.value() == 12

        page.ui.acoustid_max_duration_diff.setValue(25)
        page.save()
        assert config.setting['acoustid_max_duration_diff'] == 25
    finally:
        page.deleteLater()
