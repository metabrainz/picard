# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Philipp Wolfer
# Copyright (C) 2026 Laurent Monin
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

import pytest

from picard.ui.options.network import NetworkOptionsPage


@pytest.fixture()
def network_options_page(qapp, patch_tagger_instance):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.webservice.get_cache_size.return_value = 0
    tagger.webservice.get_valid_cache_size.return_value = 0
    page = NetworkOptionsPage()
    page.load()
    return page


def test_network_options_loads_and_saves_api_token(network_options_page):
    config = get_config()
    config.setting['browser_integration_api_token'] = 'initial-token'

    network_options_page.load()
    assert network_options_page.ui.browser_integration_api_token.text() == 'initial-token'

    network_options_page.ui.browser_integration_api_token.setText('  updated-token  ')
    network_options_page.save()
    assert config.setting['browser_integration_api_token'] == 'updated-token'


def test_network_options_generate_api_token(network_options_page):
    assert network_options_page.ui.browser_integration_api_token.text() == ''
    network_options_page.ui.browser_integration_api_token_generate.click()
    generated = network_options_page.ui.browser_integration_api_token.text()
    assert len(generated) >= 32

    network_options_page.save()
    assert get_config().setting['browser_integration_api_token'] == generated
