# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2020-2021 Philipp Wolfer
# Copyright (C) 2020-2022, 2025 Laurent Monin
# Copyright (C) 2024 Giorgio Fontanive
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


from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.coverart.providers.caa import (
    CoverArtProviderCaa,
    caa_image_types_accepted,
    caa_url_fallback_list,
)


class CoverArtImageProviderCaaTest(PicardTestCase):
    def test_caa_url_fallback_list(self):
        def do_tests(sizes, expectations):
            # we create a dummy url named after matching size
            thumbnails = {size: "url %s" % size for size in sizes}
            msgfmt = "for size %s, with sizes %r, got %r, expected %r"
            for size, expect in expectations.items():
                result = [thumbnail.url for thumbnail in caa_url_fallback_list(size, thumbnails)]
                self.assertEqual(result, expect, msg=msgfmt % (size, sizes, result, expect))

        # For historical reasons, caa web service returns 2 identical urls,
        # for 2 different keys (250/small, 500/large)
        # Here is an example of the json relevant part:
        # "thumbnails": {
        #   "250": "http://coverartarchive.org/release/d20247ad-940e-486d-948f-be4c17024ab9/24885128253-250.jpg",
        #   "500": "http://coverartarchive.org/release/d20247ad-940e-486d-948f-be4c17024ab9/24885128253-500.jpg",
        #   "1200": "http://coverartarchive.org/release/d20247ad-940e-486d-948f-be4c17024ab9/24885128253-1200.jpg",
        #   "large": "http://coverartarchive.org/release/d20247ad-940e-486d-948f-be4c17024ab9/24885128253-500.jpg",
        #   "small": "http://coverartarchive.org/release/d20247ad-940e-486d-948f-be4c17024ab9/24885128253-250.jpg"
        # },
        sizes = ("250", "500", "1200", "large", "small")
        expectations = {
            50: [],
            250: ['url 250'],
            400: ['url 250'],
            500: ['url 500', 'url 250'],
            600: ['url 500', 'url 250'],
            1200: ['url 1200', 'url 500', 'url 250'],
            1500: ['url 1200', 'url 500', 'url 250'],
        }
        do_tests(sizes, expectations)

        # Some older releases have no 1200px thumbnail
        sizes = ("250", "500", "large", "small")
        expectations = {
            50: [],
            250: ['url 250'],
            400: ['url 250'],
            500: ['url 500', 'url 250'],
            600: ['url 500', 'url 250'],
            1200: ['url 500', 'url 250'],
            1500: ['url 500', 'url 250'],
        }
        do_tests(sizes, expectations)

        # In the future, large and small might be removed or new size added
        # test if we can handle that (through size aliases)
        sizes = ("small", "large", "1200", "2000", "unknownsize")
        expectations = {
            50: [],
            250: ['url small'],
            400: ['url small'],
            500: ['url large', 'url small'],
            600: ['url large', 'url small'],
            1200: ['url 1200', 'url large', 'url small'],
            1500: ['url 1200', 'url large', 'url small'],
        }
        do_tests(sizes, expectations)

        # Identical urls are only listed once, for the biggest size
        thumbnails = {'1200': 'same', '500': 'other', '250': 'same'}
        self.assertEqual(caa_url_fallback_list(1200, thumbnails), [('same', 1200), ('other', 500)])

        with self.assertRaises(TypeError):
            caa_url_fallback_list("not_an_integer", {"250": "url 250"})

        with self.assertRaises(AttributeError):
            caa_url_fallback_list(250, 666)


class CaaImageTypesAcceptedTest(PicardTestCase):
    """Regression tests for the CAA include/exclude type filtering.

    Contract (as described in the CAA types selector dialog):
      - An image with at least one type in the 'Include' list is a candidate,
        UNLESS it ALSO has any type found in the 'Exclude' list.
      - Images with a type in the 'Exclude' list are NEVER used (exclude wins).
      - Types in neither list are ignored when deciding.

    See https://community.metabrainz.org/t/artwork-downloads-from-caa/815842/
    The historical bug accepted images like ['front', 'booklet'] or
    ['back', 'spine'] even when 'booklet'/'spine' were in the exclude list,
    because the exclude set was subtracted from the include intersection rather
    than tested against the image's full type set.
    """

    def test_included_only(self):
        self.assertTrue(caa_image_types_accepted(['front'], {'front', 'back'}, set()))
        self.assertTrue(caa_image_types_accepted(['back'], {'front', 'back'}, set()))

    def test_not_included(self):
        # No matching include type -> rejected
        self.assertFalse(caa_image_types_accepted(['medium'], {'front', 'back'}, set()))
        self.assertFalse(caa_image_types_accepted(['booklet'], {'front', 'back'}, set()))

    def test_exclude_overrides_include(self):
        # These are the exact cases from the bug report: an image that has both
        # an included and an excluded type must be REJECTED.
        included = {'front', 'back'}
        excluded = {'booklet', 'spine', 'sticker', 'obi', 'raw/unedited', 'watermark'}
        self.assertFalse(caa_image_types_accepted(['front', 'booklet'], included, excluded))
        self.assertFalse(caa_image_types_accepted(['back', 'spine'], included, excluded))

    def test_pure_excluded(self):
        # Only an excluded type (and nothing included) -> rejected
        self.assertFalse(caa_image_types_accepted(['sticker'], {'front'}, {'sticker'}))

    def test_included_without_excluded_type(self):
        # Included type, and the image carries no excluded type -> accepted
        self.assertTrue(caa_image_types_accepted(['front'], {'front'}, {'booklet', 'spine'}))

    def test_exclude_not_in_include(self):
        # Exclude must veto even when the excluded type is not part of the
        # include list at all (the default exclude list contains such types).
        self.assertFalse(caa_image_types_accepted(['front', 'watermark'], {'front'}, {'watermark'}))

    def test_unknown_pseudo_type(self):
        # Images with no type get the pseudo type 'unknown'; accepted only if
        # 'unknown' is included and not excluded.
        self.assertTrue(caa_image_types_accepted(['unknown'], {'unknown'}, set()))
        self.assertFalse(caa_image_types_accepted(['unknown'], {'front'}, set()))


class CaaFallbackUrlsTest(PicardTestCase):
    """Tests for the sizes to try if the selected one does not exist (PICARD-2033)."""

    def _queued_images(self, image_size=1200, filename='1.jpg', save_images_to_files=False, fallback=True):
        self.set_config_values(
            {
                'caa_approved_only': False,
                'caa_image_size': image_size,
                'caa_image_size_fallback': fallback,
                'caa_restrict_image_types': False,
                'save_images_to_files': save_images_to_files,
                'save_only_one_front_image': False,
            }
        )
        coverart = Mock()
        coverart.metadata = {'musicbrainz_albumid': 'mbid'}
        url = 'https://example.org/'
        data = {
            'images': [
                {
                    'image': url + filename,
                    'types': ['Front'],
                    'front': True,
                    'approved': True,
                    'comment': '',
                    'thumbnails': {size: f'{url}1-{size}.jpg' for size in ('250', '500', '1200')},
                }
            ]
        }
        CoverArtProviderCaa(coverart)._caa_json_downloaded(data, Mock(), None)
        coverart.next_in_queue.assert_called_once_with()
        return [
            [url.fileName() for url in (image.url, *(url for url, _width in image.fallback_urls))]
            for (image,), _kwargs in coverart.queue_put.call_args_list
        ]

    def test_smaller_sizes_are_used_as_fallback(self):
        self.assertEqual(self._queued_images(1200), [['1-1200.jpg', '1-500.jpg', '1-250.jpg']])
        self.assertEqual(self._queued_images(500), [['1-500.jpg', '1-250.jpg']])
        self.assertEqual(self._queued_images(250), [['1-250.jpg']])

    def test_no_fallback_if_disabled(self):
        self.assertEqual(self._queued_images(1200, fallback=False), [['1-1200.jpg']])
        self.assertEqual(
            self._queued_images(500, filename='1.pdf', save_images_to_files=True, fallback=False),
            [['1-500.jpg'], ['1.pdf']],
        )

    def test_full_size_has_no_fallback(self):
        self.assertEqual(self._queued_images(-1), [['1.jpg']])

    def test_only_the_selected_size_is_filtered(self):
        """The smaller sizes are only filtered once they are needed."""
        with patch('picard.coverart.providers.caa.run_image_metadata_filters', return_value=True) as run_filters:
            self.assertEqual(self._queued_images(1200), [['1-1200.jpg', '1-500.jpg', '1-250.jpg']])
        run_filters.assert_called_once_with({'width': 1200, 'height': -1})

    def test_pdf_thumbnail_has_fallback(self):
        self.assertEqual(
            self._queued_images(500, filename='1.pdf', save_images_to_files=True),
            [['1-500.jpg', '1-250.jpg'], ['1.pdf']],
        )
