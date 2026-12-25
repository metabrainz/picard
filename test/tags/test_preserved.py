# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2020 Philipp Wolfer
# Copyright (C) 2020-2022 Laurent Monin
# Copyright (C) 2025 Bob Swift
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


from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard import config
from picard.tags.preserved import UserPreservedTags


class PreservedTagsTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        config.setting[UserPreservedTags.opt_name] = ["tag1", "tag2"]

    def test_load_and_contains(self):
        preserved = UserPreservedTags()
        self.assertIn("tag1", preserved)
        self.assertIn("tag2", preserved)
        self.assertIn("TAG1", preserved)
        self.assertIn(" tag1", preserved)

    def test_add(self):
        preserved = UserPreservedTags()
        self.assertNotIn("tag3", preserved)
        preserved.add("tag3")
        self.assertIn("tag3", preserved)
        # Add must persists the change
        self.assertIn("tag3", UserPreservedTags())

    def test_add_case_insensitive(self):
        preserved = UserPreservedTags()
        self.assertNotIn("tag3", preserved)
        preserved.add("TAG3")
        self.assertIn("tag3", preserved)

    def test_discard(self):
        preserved = UserPreservedTags()
        self.assertIn("tag1", preserved)
        preserved.discard("tag1")
        self.assertNotIn("tag1", preserved)
        # Discard must persists the change
        self.assertNotIn("tag1", UserPreservedTags())

    def test_discard_case_insensitive(self):
        preserved = UserPreservedTags()
        self.assertIn("tag1", preserved)
        preserved.discard("TAG1")
        self.assertNotIn("tag1", preserved)

    def test_order(self):
        preserved = UserPreservedTags()
        preserved.add('tag3')
        preserved.add('tag2')
        preserved.add('tag1')
        preserved.discard('tag2')
        self.assertEqual(config.setting[UserPreservedTags.opt_name], ['tag1', 'tag3'])

    @subtest_cases(
        'preserved_tag,email,expected',
        [
            ('rating', '', True),
            ('rating', 'user@example.com', True),
            ('rating:User@example.com', 'user@example.com', True),
            ('rating:other', 'user@example.com', False),
            ('rating:', '', False),
            ('rating:', ' ', False),
            ('rating:', 'user@example.com', False),
        ],
    )
    def test_has_rating(self, preserved_tag, email, expected):
        self.set_config_values({UserPreservedTags.opt_name: [preserved_tag]})
        self.assertIs(expected, UserPreservedTags().has_rating(email))
