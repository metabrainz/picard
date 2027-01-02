# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2020-2022, 2025-2026 Laurent Monin
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2025 João Sousa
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


from types import MappingProxyType

import mutagen

from test.picardtestcase import subtest_cases

from picard.metadata import Metadata

from .common import (
    CommonTests,
    load_metadata,
    load_raw,
    save_and_load_metadata,
    save_metadata,
    save_raw,
    skipUnlessTestfile,
)
from .coverart import CommonCoverArtTests


# Work atoms in a file and the work Picard loads from them. ©wrk is an MP4
# atom, the other names are freeform atoms.
WORK_ATOM_CASES = {
    'WORK and ©wrk': ({'WORK': 'Work', '©wrk': 'Work'}, 'Work'),
    'only WORK': ({'WORK': 'Work'}, 'Work'),
    'only work': ({'work': 'Work'}, 'Work'),
    'only Work': ({'Work': 'Work'}, 'Work'),
    'work before WORK': ({'work': 'Old', 'WORK': 'Work'}, 'Work'),
    'work after WORK': ({'work': 'Longer work', 'WORK': 'Work'}, 'Work'),
    '©wrk wins over WORK': ({'WORK': 'Old', '©wrk': 'New'}, 'New'),
    'empty ©wrk': ({'WORK': 'Work', '©wrk': ''}, 'Work'),
    'empty ©wrk and only work': ({'work': 'Work', '©wrk': ''}, 'Work'),
    'empty ©wrk and work': ({'work': 'Longer work', 'WORK': 'Work', '©wrk': ''}, 'Work'),
}


def save_work_atoms(filename, atoms):
    tags = mutagen.mp4.MP4Tags()
    for name, value in atoms.items():
        if name == '©wrk':
            tags[name] = [value]
        else:
            tags['----:com.apple.iTunes:' + name] = [value.encode()]
    save_raw(filename, tags)


def load_work_atoms(filename):
    return {
        name: list(values)
        for name, values in load_raw(filename).tags.items()
        if name == '©wrk' or name.lower() == '----:com.apple.itunes:work'
    }


# prevent unittest to run tests in those classes
class CommonMP4Tests:
    class MP4TestCase(CommonTests.TagFormatsTestCase):
        @skipUnlessTestfile
        def test_lyrics_aliases_preserve_all_values(self):
            cases = (
                (
                    {
                        'lyrics:eng:original': 'English text',
                        'lyrics:spa:translation': 'Spanish text',
                    },
                    ['English text', 'Spanish text'],
                ),
                (
                    {
                        'lyrics:spa:translation': 'Spanish text',
                        'lyrics:eng:original': 'English text',
                    },
                    ['Spanish text', 'English text'],
                ),
                (
                    {
                        'lyrics': 'English text',
                        'lyrics:spa:translation': 'Spanish text',
                    },
                    ['English text', 'Spanish text'],
                ),
                (
                    {
                        'lyrics': ['English text', 'Spanish text'],
                    },
                    ['English text', 'Spanish text'],
                ),
            )

            for tags, expected in cases:
                with self.subTest(tags=tags):
                    metadata = Metadata(tags)

                    for _unused in range(2):
                        loaded = save_and_load_metadata(
                            self.format_registry,
                            self.filename,
                            metadata,
                        )
                        self.assertEqual(
                            loaded.getall('lyrics'),
                            expected,
                        )

        @skipUnlessTestfile
        def test_reapplying_lyrics_tag_after_reload_does_not_duplicate(self):
            metadata = Metadata()

            for i in range(4):
                metadata['lyrics:eng'] = 'English text'

                metadata = save_and_load_metadata(
                    self.format_registry,
                    self.filename,
                    metadata,
                )

                with self.subTest(save=i + 1):
                    self.assertEqual(
                        metadata.getall('lyrics'),
                        ['English text'],
                    )

        def test_supports_tag(self):
            fmt = self.format_registry.extension_to_formats(self.testfile_ext)[0]
            self.assertTrue(fmt.supports_tag('copyright'))
            self.assertTrue(fmt.supports_tag('compilation'))
            self.assertTrue(fmt.supports_tag('bpm'))
            self.assertTrue(fmt.supports_tag('djmixer'))
            self.assertTrue(fmt.supports_tag('discnumber'))
            self.assertTrue(fmt.supports_tag('lyrics:lead'))
            self.assertTrue(fmt.supports_tag('Custom'))
            self.assertTrue(fmt.supports_tag('äöüéß\0'))  # Latin 1 is supported
            self.assertFalse(fmt.supports_tag('Б'))  # Unsupported custom tags
            for tag in self.replaygain_tags.keys():
                with self.subTest(tag=tag):
                    self.assertTrue(fmt.supports_tag(tag))

        def test_format(self):
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertIn('AAC LC', metadata['~format'])

        @skipUnlessTestfile
        def test_replaygain_tags_case_insensitive(self):
            tags = mutagen.mp4.MP4Tags()
            tags['----:com.apple.iTunes:replaygain_album_gain'] = [b'-6.48 dB']
            tags['----:com.apple.iTunes:Replaygain_Album_Peak'] = [b'0.978475']
            tags['----:com.apple.iTunes:replaygain_album_range'] = [b'7.84 dB']
            tags['----:com.apple.iTunes:replaygain_track_gain'] = [b'-6.16 dB']
            tags['----:com.apple.iTunes:REPLAYGAIN_track_peak'] = [b'0.976991']
            tags['----:com.apple.iTunes:REPLAYGAIN_TRACK_RANGE'] = [b'8.22 dB']
            tags['----:com.apple.iTunes:replaygain_reference_loudness'] = [b'-18.00 LUFS']
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            for key, value in self.replaygain_tags.items():
                with self.subTest(tag=key):
                    self.assertEqual(loaded_metadata[key], value, '%s: %r != %r' % (key, loaded_metadata[key], value))

        @skipUnlessTestfile
        def test_ci_tags_preserve_case(self):
            # Ensure values are not duplicated on repeated save and are saved
            # case preserving.
            for name in ('Replaygain_Album_Peak', 'Label', 'Custom', 'äöüéß\0'):
                tags = mutagen.mp4.MP4Tags()
                tags['----:com.apple.iTunes:' + name] = [b'foo']
                save_raw(self.filename, tags)
                loaded_metadata = load_metadata(self.format_registry, self.filename)
                loaded_metadata[name.lower()] = 'bar'
                save_metadata(self.format_registry, self.filename, loaded_metadata)
                raw_metadata = load_raw(self.filename)
                self.assertIn('----:com.apple.iTunes:' + name, raw_metadata)
                self.assertEqual(
                    raw_metadata['----:com.apple.iTunes:' + name][0].decode('utf-8'), loaded_metadata[name.lower()]
                )
                self.assertEqual(1, len(raw_metadata['----:com.apple.iTunes:' + name]))
                self.assertNotIn('----:com.apple.iTunes:' + name.upper(), raw_metadata)

        @skipUnlessTestfile
        def test_freeform_tags_of_known_tags_are_not_duplicated(self):
            # PICARD-1977: Some converters copy tags into freeform atoms that
            # Picard stores elsewhere, e.g. copyright in cprt or acoustid_id
            # in "Acoustid Id". Those must not be read in addition, else each
            # save adds the value again.
            tags = mutagen.mp4.MP4Tags()
            tags['cprt'] = ['2020 Label']
            tags['----:com.apple.iTunes:COPYRIGHT'] = [b'2020 Label']
            tags['----:com.apple.iTunes:Acoustid Id'] = [b'fa428b28-5c56-4d3f-a9ec-bb7295debc4c']
            tags['----:com.apple.iTunes:ACOUSTID_ID'] = [b'fa428b28-5c56-4d3f-a9ec-bb7295debc4c']
            save_raw(self.filename, tags)
            for _unused in range(2):
                metadata = load_metadata(self.format_registry, self.filename)
                self.assertEqual(['2020 Label'], metadata.getall('copyright'))
                self.assertEqual(['fa428b28-5c56-4d3f-a9ec-bb7295debc4c'], metadata.getall('acoustid_id'))
                save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertEqual(['2020 Label'], raw_metadata['cprt'])
            self.assertEqual(
                [b'fa428b28-5c56-4d3f-a9ec-bb7295debc4c'], raw_metadata['----:com.apple.iTunes:Acoustid Id']
            )

        @skipUnlessTestfile
        @subtest_cases("atoms,expected", WORK_ATOM_CASES)
        def test_work_is_not_duplicated(self, atoms, expected):
            # PICARD-2193: Picard stores work in ©wrk, old versions used WORK
            filename = self.copy_of_original_testfile()
            save_work_atoms(filename, atoms)
            for _unused in range(3):
                metadata = load_metadata(self.format_registry, filename)
                self.assertEqual([expected], metadata.getall('work'))
                save_metadata(self.format_registry, filename, metadata)
                self.assertEqual({'©wrk': [expected]}, load_work_atoms(filename))

        @skipUnlessTestfile
        @subtest_cases("atoms,expected", WORK_ATOM_CASES)
        def test_delete_work(self, atoms, expected):
            filename = self.copy_of_original_testfile()
            save_work_atoms(filename, atoms)
            metadata = load_metadata(self.format_registry, filename)
            self.assertEqual([expected], metadata.getall('work'))
            metadata.delete('work')
            loaded_metadata = save_and_load_metadata(self.format_registry, filename, metadata)
            self.assertEqual({}, load_work_atoms(filename))
            self.assertEqual([], loaded_metadata.getall('work'))

        @skipUnlessTestfile
        def test_work_atoms_are_kept_if_work_is_not_saved(self):
            save_work_atoms(self.filename, {'WORK': 'Work', 'work': 'Longer work', '©wrk': 'New'})
            atoms = load_work_atoms(self.filename)
            save_metadata(self.format_registry, self.filename, Metadata())
            self.assertEqual(atoms, load_work_atoms(self.filename))

        @skipUnlessTestfile
        def test_work_edit_is_saved_if_wrk_is_empty(self):
            tags = mutagen.mp4.MP4Tags()
            tags['©wrk'] = ['']
            tags['----:com.apple.iTunes:WORK'] = [b'Work']
            tags['----:com.apple.iTunes:work'] = [b'Longer work']
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['work'] = 'New work'
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(['New work'], loaded_metadata.getall('work'))
            self.assertEqual(['New work'], load_raw(self.filename)['©wrk'])

        @skipUnlessTestfile
        def test_freeform_tag_in_another_case_is_not_duplicated(self):
            # LABEL is where Picard stores label; Label only differs in case.
            tags = mutagen.mp4.MP4Tags()
            tags['----:com.apple.iTunes:LABEL'] = [b'Warp']
            tags['----:com.apple.iTunes:Label'] = [b'Warp']
            save_raw(self.filename, tags)
            for _unused in range(2):
                metadata = load_metadata(self.format_registry, self.filename)
                self.assertEqual(['Warp'], metadata.getall('label'))
                save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertEqual([b'Warp'], raw_metadata['----:com.apple.iTunes:LABEL'])

        @skipUnlessTestfile
        def test_freeform_total_is_read_if_the_atom_has_no_total(self):
            tags = mutagen.mp4.MP4Tags()
            tags['trkn'] = [(3, 0)]
            tags['disk'] = [(1, 0)]
            tags['----:com.apple.iTunes:TOTALTRACKS'] = [b'10']
            tags['----:com.apple.iTunes:TOTALDISCS'] = [b'2']
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(['3'], metadata.getall('tracknumber'))
            self.assertEqual(['10'], metadata.getall('totaltracks'))
            self.assertEqual(['2'], metadata.getall('totaldiscs'))

        @skipUnlessTestfile
        def test_freeform_tag_of_a_known_tag_is_read_if_alone(self):
            tags = mutagen.mp4.MP4Tags()
            tags['----:com.apple.iTunes:COPYRIGHT'] = [b'2020 Label']
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(['2020 Label'], metadata.getall('copyright'))

        @skipUnlessTestfile
        def test_delete_freeform_tags(self):
            metadata = Metadata()
            metadata['foo'] = 'bar'
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual('bar', original_metadata['foo'])
            del metadata['foo']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('foo', new_metadata)

        @skipUnlessTestfile
        def test_albumartists(self):
            metadata = Metadata({'albumartists': ['Artist1', 'Artist2']})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(loaded_metadata.getall('albumartists'), ['Artist1', 'Artist2'])

        @skipUnlessTestfile
        def test_invalid_track_and_discnumber(self):
            metadata = Metadata(
                {
                    'discnumber': 'notanumber',
                    'tracknumber': 'notanumber',
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('discnumber', loaded_metadata)
            self.assertNotIn('tracknumber', loaded_metadata)

        @skipUnlessTestfile
        def test_invalid_total_tracks_and_discs(self):
            metadata = Metadata(
                {
                    'discnumber': '1',
                    'totaldiscs': 'notanumber',
                    'tracknumber': '2',
                    'totaltracks': 'notanumber',
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['discnumber'], loaded_metadata['discnumber'])
            self.assertEqual('', loaded_metadata['totaldiscs'])
            self.assertEqual(metadata['tracknumber'], loaded_metadata['tracknumber'])
            self.assertEqual('', loaded_metadata['totaltracks'])

        @skipUnlessTestfile
        @subtest_cases(
            "tag",
            [
                'bpm',
                'movementnumber',
                'movementtotal',
                'showmovement',
            ],
        )
        def test_invalid_int_tag(self, tag):
            metadata = Metadata({tag: 'notanumber'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn(tag, loaded_metadata)

        @skipUnlessTestfile
        def test_podcast_tags_atoms(self):
            metadata = Metadata(
                {
                    'podcast': '1',
                    'podcastcategory': 'Technology',
                    'podcastdesc': 'Foo description',
                    'podcastid': 'foo-guid',
                    'podcastkeywords': 'foo',
                    'podcasturl': 'http://example.com/feed.xml',
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            for name, value in metadata.items():
                with self.subTest(tag=name):
                    self.assertEqual(value, loaded_metadata[name])
            raw_metadata = load_raw(self.filename)
            self.assertTrue(raw_metadata['pcst'])
            self.assertEqual(['Technology'], raw_metadata['catg'])
            self.assertEqual(['Foo description'], raw_metadata['ldes'])
            self.assertEqual(['foo-guid'], raw_metadata['egid'])
            self.assertEqual(['foo'], raw_metadata['keyw'])
            self.assertEqual(['http://example.com/feed.xml'], raw_metadata['purl'])

        @skipUnlessTestfile
        def test_delete_podcast_tags(self):
            metadata = Metadata({'podcastcategory': 'Technology', 'podcastdesc': 'Foo', 'podcastid': 'Foo'})
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            for atom in ('catg', 'ldes', 'egid'):
                self.assertIn(atom, raw_metadata)
            metadata = Metadata()
            for name in ('podcastcategory', 'podcastdesc', 'podcastid'):
                metadata.delete(name)
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            for atom in ('catg', 'ldes', 'egid'):
                self.assertNotIn(atom, raw_metadata)
            for name in metadata.deleted_tags:
                self.assertNotIn(name, loaded_metadata)


class M4ATest(CommonMP4Tests.MP4TestCase):
    testfile = 'test.m4a'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 106,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '14.376',
            '~bits_per_sample': '16',
            '~filesize': '2559',
        }
    )
    unexpected_info = ('~video',)

    def test_hdvd_tag_considered_video(self):
        tags = mutagen.mp4.MP4Tags()
        tags['hdvd'] = [1]
        save_raw(self.filename, tags)
        metadata = load_metadata(self.format_registry, self.filename)
        self.assertEqual('1', metadata["~video"])


class M4VTest(CommonMP4Tests.MP4TestCase):
    testfile = 'test.m4v'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 106,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '108.043',
            '~bits_per_sample': '16',
            '~video': '1',
            '~filesize': '4065',
        }
    )


class Mp4CoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.m4a'
