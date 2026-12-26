# Picard, the next-generation MusicBrainz tagger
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

from types import SimpleNamespace

from picard.ui.options.interface_other_versions import OtherVersionsOptionsPage


def test_other_versions_settings_round_trip_and_restore_defaults(qapp, monkeypatch):
    config = SimpleNamespace(
        setting={
            'other_versions_columns': ['barcode', 'year'],
            'other_versions_auto_disambiguate': False,
        }
    )
    monkeypatch.setattr('picard.ui.options.interface_other_versions.get_config', lambda: config)
    monkeypatch.setattr('picard.releasegroup.get_config', lambda: config)
    monkeypatch.setattr('picard.ui.options.tagger_instance', lambda: None)
    page = OtherVersionsOptionsPage()
    page.load()
    assert page.columns.selected_keys() == ['barcode', 'year']
    assert not page.auto_disambiguate.isChecked()
    page.columns.set_selected_keys(['year', 'packaging', 'barcode'])
    page.auto_disambiguate.setChecked(True)
    page.save()
    assert config.setting['other_versions_columns'] == ['year', 'packaging', 'barcode']
    assert config.setting['other_versions_auto_disambiguate']
    page.restore_defaults()
    assert page.columns.selected_keys() == ['tracks', 'year', 'country', 'format', 'label', 'catnum']
    assert page.auto_disambiguate.isChecked()
