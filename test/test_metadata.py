# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2017 Sophist-UK
# Copyright (C) 2018, 2020 Wieland Hoffmann
# Copyright (C) 2018-2021, 2023, 2026 Philipp Wolfer
# Copyright (C) 2018-2026 Laurent Monin
# Copyright (C) 2020 dukeyin
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 David Kellner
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
    create_fake_png,
    create_image,
)

from picard.coverart.image import CoverArtImage
from picard.metadata import (
    MULTI_VALUED_JOINER,
    Metadata,
    MultiMetadataProxy,
)
from picard.options import StandardizeArtistNames
from picard.similarity import similarity2
from picard.tags import preserved_tag_names
from picard.util import linear_combination_of_weights
from picard.util.imagelist import ImageList


settings = {
    'write_id3v23': False,
    'id3v23_join_with': '/',
    'preferred_release_countries': [],
    'preferred_release_formats': [],
    "standardize_artist_names": StandardizeArtistNames.NONE,
    'standardize_instruments': False,
    'standardize_vocals': False,
    'translate_artist_names': False,
    'release_ars': True,
}


class CommonTests:
    class CommonMetadataTestCase(PicardTestCase):
        original = None
        tags = tuple()

        def setUp(self):
            super().setUp()
            self.set_config_values(settings)
            self.metadata = self.get_metadata_object()
            self.metadata.length = 242
            self.metadata["single1"] = "single1-value"
            self.metadata.add_unique("single2", "single2-value")
            self.metadata.add_unique("single2", "single2-value")
            self.multi1 = ["multi1-value1", "multi1-value1"]
            self.metadata.add("multi1", self.multi1[0])
            self.metadata.add("multi1", self.multi1[1])
            self.multi2 = ["multi2-value1", "multi2-value2"]
            self.metadata["multi2"] = self.multi2
            self.multi3 = ["multi3-value1", "multi3-value2"]
            self.metadata.set("multi3", self.multi3)
            self.metadata["~hidden"] = "hidden-value"

            self.metadata_d1 = Metadata({'a': 'b', 'c': 2, 'd': ['x', 'y'], 'x': ''})
            self.metadata_d2 = Metadata({'a': 'b', 'c': 2, 'd': ['x', 'y'], 'x': 'z'})
            self.metadata_d3 = Metadata({'c': 3, 'd': ['u', 'w'], 'x': 'p'})

        @staticmethod
        def get_metadata_object():
            pass

        def test_metadata_setitem(self):
            self.assertEqual(["single1-value"], self.metadata.getraw("single1"))
            self.assertEqual(["single2-value"], self.metadata.getraw("single2"))
            self.assertEqual(self.multi1, self.metadata.getraw("multi1"))
            self.assertEqual(self.multi2, self.metadata.getraw("multi2"))
            self.assertEqual(self.multi3, self.metadata.getraw("multi3"))
            self.assertEqual(["hidden-value"], self.metadata.getraw("~hidden"))

        def test_metadata_length_invalid(self):
            m = Metadata()
            with self.assertRaisesRegex(ValueError, r"^invalid literal"):
                m.length = 'x'

        def test_metadata_length_negative(self):
            m = Metadata()
            with self.assertRaisesRegex(ValueError, r"^negative value"):
                m.length = -1

        def test_metadata_set_all_values_as_string(self):
            for val in (0, 2, True):
                str_val = str(val)
                self.metadata.set('val1', val)
                self.assertEqual([str_val], self.metadata.getraw("val1"))
                self.metadata['val2'] = val
                self.assertEqual([str_val], self.metadata.getraw("val2"))
                del self.metadata['val3']
                self.metadata.add('val3', val)
                self.assertEqual([str_val], self.metadata.getraw("val3"))
                del self.metadata['val4']
                self.metadata.add_unique('val4', val)
                self.assertEqual([str_val], self.metadata.getraw("val4"))

        def test_metadata_get(self):
            self.assertEqual("single1-value", self.metadata["single1"])
            self.assertEqual("single1-value", self.metadata.get("single1"))
            self.assertEqual(["single1-value"], self.metadata.getall("single1"))
            self.assertEqual(["single1-value"], self.metadata.getraw("single1"))

            self.assertEqual(MULTI_VALUED_JOINER.join(self.multi1), self.metadata["multi1"])
            self.assertEqual(MULTI_VALUED_JOINER.join(self.multi1), self.metadata.get("multi1"))
            self.assertEqual(self.multi1, self.metadata.getall("multi1"))
            self.assertEqual(self.multi1, self.metadata.getraw("multi1"))

            self.assertEqual("", self.metadata["nonexistent"])
            self.assertEqual(None, self.metadata.get("nonexistent"))
            self.assertEqual([], self.metadata.getall("nonexistent"))
            self.assertRaises(KeyError, self.metadata.getraw, "nonexistent")

            # rawitems() always presents values as lists (its documented
            # contract), regardless of the internal single-value storage.
            raw = dict(self.metadata.rawitems())
            self.assertEqual(raw, {name: self.metadata.getall(name) for name in self.metadata})
            for _name, values in self.metadata.rawitems():
                self.assertIsInstance(values, list)
            metadata_items = [(x, z) for (x, y) in self.metadata.rawitems() for z in y]
            self.assertEqual(metadata_items, list(self.metadata.items()))

        def test_metadata_unset(self):
            self.metadata.unset("single1")
            self.assertNotIn("single1", self.metadata)
            self.assertNotIn("single1", self.metadata.deleted_tags)
            self.metadata.unset('unknown_tag')

        def test_single_value_no_char_join(self):
            # A multi-character single value must not be split/joined per char.
            self.metadata['solo'] = 'HelloWorld'
            self.assertEqual('HelloWorld', self.metadata['solo'])
            self.assertEqual('HelloWorld', self.metadata.get('solo'))
            self.assertEqual(['HelloWorld'], self.metadata.getall('solo'))
            self.assertEqual(['HelloWorld'], self.metadata.getraw('solo'))
            solo_items = [(k, v) for k, v in self.metadata.items() if k == 'solo']
            self.assertEqual([('solo', 'HelloWorld')], solo_items)

        def test_add_promotes_single_to_multi(self):
            self.metadata['g'] = 'Rock'
            self.assertEqual(['Rock'], self.metadata.getall('g'))
            self.metadata.add('g', 'Jazz')
            self.assertEqual(['Rock', 'Jazz'], self.metadata.getall('g'))
            self.metadata.add('g', 'Blues')
            self.assertEqual(['Rock', 'Jazz', 'Blues'], self.metadata.getall('g'))

        def test_add_first_value(self):
            self.metadata.add('newtag', 'OnlyValue')
            self.assertEqual(['OnlyValue'], self.metadata.getall('newtag'))
            self.assertEqual('OnlyValue', self.metadata['newtag'])

        def test_copy_preserves_single_and_multi(self):
            self.metadata['solo'] = 'JustOne'
            self.metadata['multi'] = ['A', 'B', 'C']
            other = self.get_metadata_object()
            other.copy(self.metadata)
            self.assertEqual('JustOne', other['solo'])
            self.assertEqual(['JustOne'], other.getall('solo'))
            self.assertEqual(['A', 'B', 'C'], other.getall('multi'))
            # Mutating the source multi-value must not affect the copy.
            self.metadata.add('multi', 'D')
            self.assertEqual(['A', 'B', 'C'], other.getall('multi'))

        def test_metadata_pop(self):
            self.metadata.pop("single1")
            self.assertNotIn("single1", self.metadata)
            self.assertIn("single1", self.metadata.deleted_tags)
            self.metadata.pop('unknown_tag')

        def test_metadata_delete(self):
            del self.metadata["single1"]
            self.assertNotIn("single1", self.metadata)
            self.assertIn("single1", self.metadata.deleted_tags)

        def test_metadata_legacy_delete(self):
            self.metadata.delete("single1")
            self.assertNotIn("single1", self.metadata)
            self.assertIn("single1", self.metadata.deleted_tags)

        def test_metadata_implicit_delete(self):
            self.metadata["single2"] = ""
            self.assertNotIn("single2", self.metadata)
            self.assertIn("single2", self.metadata.deleted_tags)

            self.metadata["unknown"] = ""
            self.assertNotIn("unknown", self.metadata)
            self.assertNotIn("unknown", self.metadata.deleted_tags)

        def test_metadata_undelete(self):
            self.metadata.delete("single1")
            self.assertNotIn("single1", self.metadata)
            self.assertIn("single1", self.metadata.deleted_tags)

            self.metadata["single1"] = "value1"
            self.assertIn("single1", self.metadata)
            self.assertNotIn("single1", self.metadata.deleted_tags)

        def test_normalize_tag(self):
            self.assertEqual('sometag', Metadata.normalize_tag('sometag'))
            self.assertEqual('sometag', Metadata.normalize_tag('sometag:'))
            self.assertEqual('sometag', Metadata.normalize_tag('sometag::'))
            self.assertEqual('sometag:desc', Metadata.normalize_tag('sometag:desc'))

        def test_metadata_tag_trailing_colon(self):
            self.metadata['tag:'] = 'Foo'
            self.assertIn('tag', self.metadata)
            self.assertIn('tag:', self.metadata)
            self.assertEqual('Foo', self.metadata['tag'])
            self.assertEqual('Foo', self.metadata['tag:'])
            del self.metadata['tag']
            self.assertNotIn('tag', self.metadata)
            self.assertNotIn('tag:', self.metadata)

        def test_metadata_copy(self):
            m = Metadata()
            m["old"] = "old-value"
            self.metadata.delete("single1")
            m.copy(self.metadata)
            self.assertEqual(self.metadata._store, m._store)
            self.assertEqual(self.metadata.deleted_tags, m.deleted_tags)
            self.assertEqual(self.metadata.length, m.length)
            self.assertEqual(self.metadata.images, m.images)

        def test_metadata_copy_without_images(self):
            m = Metadata()
            m.copy(self.metadata, copy_images=False)
            self.assertEqual(self.metadata._store, m._store)
            self.assertEqual(self.metadata.deleted_tags, m.deleted_tags)
            self.assertEqual(self.metadata.length, m.length)
            self.assertEqual(ImageList(), m.images)

        def test_metadata_init_with_existing_metadata(self):
            self.metadata.delete("single1")
            cover = CoverArtImage(url='file://file1', data=create_fake_png(b'a'))
            self.metadata.images.append(cover)
            m = Metadata(self.metadata)
            self.assertEqual(self.metadata.length, m.length)
            self.assertEqual(self.metadata.deleted_tags, m.deleted_tags)
            self.assertEqual(self.metadata.images, m.images)
            self.assertEqual(self.metadata._store, m._store)

        def test_metadata_update(self):
            m = Metadata()
            m["old"] = "old-value"
            self.metadata.delete("single1")
            cover = CoverArtImage(url='file://file1', data=create_fake_png(b'a'))
            self.metadata.images.append(cover)
            m.update(self.metadata)
            self.assertIn("old", m)
            self.assertNotIn("single1", m)
            self.assertIn("single1", m.deleted_tags)
            self.assertEqual("single2-value", m["single2"])
            self.assertEqual(self.metadata.length, m.length)
            self.assertEqual(self.metadata.deleted_tags, m.deleted_tags)
            self.assertEqual(self.metadata.images, m.images)
            self.metadata["old"] = "old-value"
            self.assertEqual(self.metadata._store, m._store)

        def test_metadata_diff(self):
            m1 = Metadata(
                {
                    "foo1": "bar1",
                    "foo2": "bar2",
                    "foo3": "bar3",
                }
            )
            m2 = Metadata(m1)
            m1["foo1"] = "baz"
            del m1["foo2"]
            diff = m1.diff(m2)
            self.assertEqual({"foo1": "baz"}, diff)
            self.assertEqual(set(["foo2"]), diff.deleted_tags)

        def test_metadata_clear(self):
            self.metadata.clear()
            self.assertEqual(0, len(self.metadata))

        def test_metadata_clear_deleted(self):
            self.metadata.delete("single1")
            self.assertIn("single1", self.metadata.deleted_tags)
            self.metadata.clear_deleted()
            self.assertNotIn("single1", self.metadata.deleted_tags)

        def test_metadata_applyfunc(self):
            def func(x):
                return x[1:]

            self.metadata.apply_func(func)

            self.assertEqual("ingle1-value", self.metadata["single1"])
            self.assertEqual("ingle1-value", self.metadata.get("single1"))
            self.assertEqual(["ingle1-value"], self.metadata.getall("single1"))

            self.assertEqual(MULTI_VALUED_JOINER.join(map(func, self.multi1)), self.metadata["multi1"])
            self.assertEqual(MULTI_VALUED_JOINER.join(map(func, self.multi1)), self.metadata.get("multi1"))
            self.assertEqual(list(map(func, self.multi1)), self.metadata.getall("multi1"))

        def test_metadata_applyfunc_preserve_tags(self):
            preserved_tag = next(preserved_tag_names())
            self.assertTrue(bool(preserved_tag))
            m = Metadata()
            m[preserved_tag] = 'value1'
            m['not_preserved'] = 'value2'

            def func(x):
                return x[1:]

            m.apply_func(func)

            self.assertEqual("value1", m[preserved_tag])
            self.assertEqual("alue2", m['not_preserved'])

        def test_metadata_applyfunc_delete_tags(self):
            def func(x):
                return None

            metadata = Metadata(self.metadata)
            metadata.apply_func(func)
            self.assertEqual(0, len(metadata.rawitems()))
            self.assertEqual(self.metadata.keys(), metadata.deleted_tags)

        def test_compare_is_equal(self):
            m1 = Metadata()
            m1["title"] = "title1"
            m1["tracknumber"] = "2"
            m1.length = 360
            m2 = Metadata()
            m2["title"] = "title1"
            m2["tracknumber"] = "2"
            m2.length = 360
            self.assertEqual(m1.compare(m2), m2.compare(m1))
            self.assertEqual(m1.compare(m2), 1)

        def test_compare_with_ignored(self):
            m1 = Metadata()
            m1["title"] = "title1"
            m1["tracknumber"] = "2"
            m1.length = 360
            m2 = Metadata()
            m2["title"] = "title1"
            m2["tracknumber"] = "3"
            m2.length = 300
            self.assertNotEqual(m1.compare(m2), 1)
            self.assertEqual(m1.compare(m2, ignored=['tracknumber', '~length']), 1)

        def test_compare_lengths(self):
            m1 = Metadata()
            m1.length = 360
            m2 = Metadata()
            m2.length = 300
            self.assertAlmostEqual(m1.compare(m2), 0.998)

        def test_compare_equal_length_counts_as_match(self):
            # Equal lengths must still contribute a perfect length score, so a
            # candidate with matching length scores higher than one that is
            # off by a small amount.
            m1 = Metadata()
            m1["title"] = "title1"
            m1.length = 200000
            equal = Metadata()
            equal["title"] = "titel1"
            equal.length = 200000
            off_by_a_bit = Metadata()
            off_by_a_bit["title"] = "titel1"
            off_by_a_bit.length = 201000
            self.assertGreater(m1.compare(equal), m1.compare(off_by_a_bit))

        def test_compare_tracknumber_difference(self):
            m1 = Metadata()
            m1["tracknumber"] = "1"
            m2 = Metadata()
            m2["tracknumber"] = "2"
            m3 = Metadata()
            m3["tracknumber"] = "2"
            self.assertEqual(m1.compare(m2), 0)
            self.assertEqual(m2.compare(m3), 1)

        def test_compare_discnumber_difference(self):
            m1 = Metadata()
            m1["discnumber"] = "1"
            m2 = Metadata()
            m2["discnumber"] = "2"
            m3 = Metadata()
            m3["discnumber"] = "2"
            self.assertEqual(m1.compare(m2), 0)
            self.assertEqual(m2.compare(m3), 1)

        def test_compare_deleted(self):
            m1 = Metadata()
            m1["artist"] = "TheArtist"
            m1["title"] = "title1"
            m2 = Metadata()
            m2["artist"] = "TheArtist"
            m2.delete("title")
            self.assertTrue(m1.compare(m2) < 1)

        def test_compare_ignores_absent_weighted_tag(self):
            # A weighted tag present on one side but merely *absent* (not
            # explicitly deleted) on the other must not be scored by compare().
            # Only a value mismatch or an explicit deletion penalizes the
            # score. This distinguishes "tag missing" (ignore) from "tag
            # deleted" (penalize) and is relied on by the matching pipeline
            # (Album._match_files), where a MB candidate that simply lacks a
            # tag the file carries should not be penalized.
            m1 = Metadata()
            m1["title"] = "title1"
            m1["album"] = "TheAlbum"
            m2 = Metadata()
            m2["title"] = "title1"
            # m2 has no "album" tag at all (absent, not deleted).
            self.assertEqual(m1.compare(m2), 1.0)
            self.assertEqual(m1.compare(m2), m2.compare(m1))

            # By contrast, explicitly deleting the tag on the other side does
            # lower the score (see test_compare_deleted).
            m3 = Metadata()
            m3["title"] = "title1"
            m3["album"] = "TheAlbum"
            m3.delete("album")
            self.assertTrue(m1.compare(m3) < 1.0)

        def _astropilot_track(self, title, length):
            # Mimics a file fully tagged before Picard 3: everything matches the
            # MB data except that the new ``albumartists`` tag gets added.
            orig = Metadata()
            new = Metadata()
            for m in (orig, new):
                m["title"] = title
                m["artist"] = "Astropilot"
                m["album"] = "Event Horizon: Original Fulldome Versions (2012-2014)"
                m["tracknumber"] = "3"
                m["totaltracks"] = "18"
                m["discnumber"] = "1"
                m["totaldiscs"] = "1"
                m.length = length
            new["albumartists"] = "Astropilot"
            return orig, new

        def test_compare_changes_identical(self):
            m1 = Metadata()
            m1["title"] = "title1"
            m1["tracknumber"] = "2"
            m1.length = 360
            m2 = Metadata()
            m2["title"] = "title1"
            m2["tracknumber"] = "2"
            m2.length = 360
            self.assertEqual(m1.compare_changes(m2), 1.0)
            self.assertEqual(m1.compare_changes(m2), m2.compare_changes(m1))

        def test_compare_changes_ignores_unchanged_fuzzy_jitter(self):
            # PICARD-3527: tracks differing only by an identical added tag must
            # report an identical similarity, regardless of per-track length or
            # title values of the *unchanged* fields.
            scores = set()
            for title, length in (
                ("Earth (Midgard-Earth) (ambient version)", 388000),
                ("Sun (Event Horizon)", 528000),
                ("Mars (Immersion)", 305000),
            ):
                orig, new = self._astropilot_track(title, length)
                scores.add(round(orig.compare_changes(new), 6))
            # All three tracks changed by the same single field -> one score.
            self.assertEqual(len(scores), 1)

        def test_compare_changes_only_scores_changed_tags(self):
            # A tiny length rounding difference on an otherwise unchanged field
            # must not drag the differ score below 1.0 when nothing else changed.
            m1 = Metadata()
            m1["title"] = "title1"
            m1.length = 360000
            m2 = Metadata()
            m2["title"] = "title1"
            m2.length = 360200
            self.assertEqual(m1.compare_changes(m2), 1.0)

        def test_compare_changes_reflects_real_difference(self):
            m1 = Metadata()
            m1["title"] = "title1"
            m2 = Metadata()
            m2["title"] = "completely different"
            self.assertLess(m1.compare_changes(m2), 1.0)

        def test_compare_changes_respects_ignored(self):
            m1 = Metadata()
            m1["title"] = "title1"
            m1["tracknumber"] = "2"
            m2 = Metadata()
            m2["title"] = "title1"
            m2["tracknumber"] = "3"
            self.assertLess(m1.compare_changes(m2), 1.0)
            self.assertEqual(m1.compare_changes(m2, ignored=["tracknumber"]), 1.0)

        def test_compare_changes_multivalue_unchanged(self):
            # Multi-valued tags are stored as lists internally; identical
            # multi-values must still count as unchanged (score 1.0).
            m1 = Metadata()
            m1["artist"] = ["A", "B"]
            m1["title"] = "t"
            m2 = Metadata()
            m2["artist"] = ["A", "B"]
            m2["title"] = "t"
            self.assertEqual(m1.compare_changes(m2), 1.0)

        def test_compare_changes_multivalue_changed(self):
            m1 = Metadata()
            m1["artist"] = ["A", "B"]
            m1["title"] = "t"
            m2 = Metadata()
            m2["artist"] = ["A", "C"]
            m2["title"] = "t"
            self.assertLess(m1.compare_changes(m2), 1.0)

        def _ripped_file_vs_release(self):
            # PICARD-3537: a freshly ripped file carries only a handful of basic
            # tags. All of them match the MB release track, but the lookup adds
            # many new tags (performers, MBIDs, label, barcode, ...). Those are
            # enrichment, not evidence of a wrong match.
            orig = Metadata()
            orig["title"] = "Good Times Bad Times"
            orig["artist"] = "Led Zeppelin"
            orig["album"] = "Boxed Set 2"
            orig["tracknumber"] = "1"
            orig["comment"] = "ExactAudioCopy v1.3"
            orig.length = 167000

            new = Metadata()
            new.copy(orig)
            # Enrichment tags added by the MB lookup (present on new only).
            new["albumartist"] = "Led Zeppelin"
            new["albumartists"] = "Led Zeppelin"
            new["artists"] = "Led Zeppelin"
            new["barcode"] = "075678247729"
            new["catalognumber"] = "7 82477-2"
            new["label"] = "Atlantic"
            new["musicbrainz_albumid"] = "c6ce30ec-ecfd-481c-b666-eea02373c66f"
            new["musicbrainz_artistid"] = "678d88b2-87b0-403b-b63d-5da7465aecc3"
            new["performer:guitar"] = "Jimmy Page"
            new["performer:lead vocals"] = "Robert Plant"
            new["releasecountry"] = "US"
            new["releasetype"] = ["album", "compilation"]
            new["script"] = "Latn"
            new["totaldiscs"] = "2"
            # The EAC comment will be removed on save.
            del new["comment"]
            return orig, new

        def test_compare_changes_ripped_file_added_tags_is_good_match(self):
            # PICARD-3537 regression: adding many enrichment tags to a correctly
            # matched, minimally tagged file must still read as a good match.
            # Added tags (present only on the target) are enrichment, not a
            # mismatch, so they must not drag the match indicator down.
            orig, new = self._ripped_file_vs_release()
            # Essential tags all match -> high confidence it is the right track.
            self.assertGreaterEqual(orig.compare_changes(new), 0.9)

        def test_compare_changes_added_tag_does_not_penalize(self):
            # A single added auxiliary tag on an otherwise identical file must
            # not be scored per-tag as a mismatch. It is capped at the
            # added-tags ceiling (just below a perfect match), not dragged down
            # proportionally.
            orig = Metadata()
            orig["title"] = "title1"
            orig["artist"] = "artist1"
            new = Metadata()
            new.copy(orig)
            new["albumartists"] = "artist1"
            self.assertEqual(orig.compare_changes(new), Metadata._ADDED_TAGS_CEILING)

        def test_compare_changes_no_change_is_perfect(self):
            # With no changes at all the score is a perfect 1.0 (solid green),
            # distinct from the added-tags ceiling below.
            orig = Metadata()
            orig["title"] = "title1"
            orig["artist"] = "artist1"
            new = Metadata()
            new.copy(orig)
            self.assertEqual(orig.compare_changes(new), 1.0)

        def test_compare_changes_added_tags_capped_below_perfect(self):
            # PICARD-3537 review follow-up: a change-set that consists solely of
            # added tags must not read as a fully solid-green (1.0) match, so it
            # is capped just below 1.0 -- but still clearly above a mismatch.
            orig = Metadata()
            orig["title"] = "title1"
            orig["artist"] = "artist1"
            new = Metadata()
            new.copy(orig)
            new["albumartists"] = "artist1"
            score = orig.compare_changes(new)
            self.assertLess(score, 1.0)
            self.assertEqual(score, Metadata._ADDED_TAGS_CEILING)

        def test_compare_changes_added_tags_ceiling_not_per_tag(self):
            # The ceiling is a single cap, NOT a per-tag penalty: adding many
            # tags must not score lower than adding one (that per-tag scaling is
            # exactly what regressed PICARD-3527).
            orig = Metadata()
            orig["title"] = "title1"
            orig["artist"] = "artist1"
            one = Metadata()
            one.copy(orig)
            one["albumartists"] = "artist1"
            many = Metadata()
            many.copy(orig)
            for i in range(20):
                many["aux%d" % i] = "value"
            self.assertEqual(orig.compare_changes(one), orig.compare_changes(many))

        def test_compare_changes_conflicting_tag_still_penalizes(self):
            # A tag present on both sides with *different* values is a genuine
            # conflict and must still lower the score, even outside the
            # weighted set.
            orig = Metadata()
            orig["title"] = "title1"
            orig["albumartist"] = "Wrong Artist"
            new = Metadata()
            new["title"] = "title1"
            new["albumartist"] = "Right Artist"
            self.assertLess(orig.compare_changes(new), 1.0)

        def test_compare_changes_removed_auxiliary_tag_penalizes(self):
            # Dropping an existing auxiliary file tag (present on the file,
            # absent on what will be written) is a real change and must lower
            # the score -- unlike a plain addition, which is enrichment.
            orig = Metadata()
            orig["title"] = "title1"
            orig["comment"] = "my note"
            new = Metadata()
            new["title"] = "title1"
            self.assertLess(orig.compare_changes(new), 1.0)

        def test_compare_changes_removed_weighted_tag_penalizes(self):
            # Dropping an existing *weighted* file tag must also register. This
            # guards the clear-existing-tags path (``penalize_removed``): the
            # match indicator still reflects that existing data is being lost.
            orig = Metadata()
            orig["title"] = "title1"
            orig["album"] = "AlbumA"
            new = Metadata()
            new["title"] = "title1"
            self.assertLess(orig.compare_changes(new), 1.0)

        def test_compare_changes_weighted_tag_not_double_counted(self):
            # A changed *weighted* tag must be scored exactly once, at its own
            # weight. It must NOT also be scored a second time by the auxiliary
            # (non-weighted) loop at ``_CHANGE_DEFAULT_WEIGHT``. Regression
            # guard: building the "already weighted" name set from
            # ``self.__weights`` must use the tag names, not the (name, weight)
            # pairs -- otherwise every weighted tag leaks into the auxiliary
            # loop and gets counted twice, skewing the differ score.
            m1 = Metadata()
            m1["title"] = "title1"
            m1["album"] = "AlbumA"
            m2 = Metadata()
            m2["title"] = "title1"
            m2["album"] = "AlbumB"

            # 'album' differs; 'title' is identical. The only parts scored
            # should be (title, 1.0) and (album, <album_score>) -- each once.
            weights = dict(Metadata._Metadata__weights)
            album_score = similarity2("AlbumA", "AlbumB")
            scored_once = linear_combination_of_weights([(1.0, weights["title"]), (album_score, weights["album"])])
            scored_twice = linear_combination_of_weights(
                [
                    (1.0, weights["title"]),
                    (album_score, weights["album"]),
                    (album_score, Metadata._CHANGE_DEFAULT_WEIGHT),
                ]
            )
            self.assertNotEqual(scored_once, scored_twice)
            self.assertAlmostEqual(m1.compare_changes(m2), scored_once)

        def test_strip_whitespace(self):
            m1 = Metadata()
            m1["artist"] = "  TheArtist  "
            m1["title"] = "\t\u00a0  tit le1 \r\n"
            m1["genre"] = " \t"
            m1.strip_whitespace()
            self.assertEqual(m1["artist"], "TheArtist")
            self.assertEqual(m1["title"], "tit le1")

        def test_metadata_mapping_init(self):
            d = {'a': 'b', 'c': 2, 'd': ['x', 'y'], 'x': '', 'z': {'u', 'w'}}
            deleted_tags = set('c')
            m = Metadata(d, deleted_tags=deleted_tags, length=1234)
            self.assertIn('a', m)
            self.assertEqual(m.getraw('a'), ['b'])
            self.assertEqual(m['d'], MULTI_VALUED_JOINER.join(d['d']))
            self.assertNotIn('c', m)
            self.assertNotIn('length', m)
            self.assertIn('c', m.deleted_tags)
            self.assertEqual(m.length, 1234)

        def test_metadata_mapping_init_zero(self):
            m = Metadata(tag1='a', tag2=0, tag3='', tag4=None)
            m['tag5'] = 0
            m['tag1'] = ''
            self.assertIn('tag1', m.deleted_tags)
            self.assertEqual(m['tag2'], '0')
            self.assertNotIn('tag3', m)
            self.assertNotIn('tag4', m)
            self.assertEqual(m['tag5'], '0')

        def test_metadata_mapping_del(self):
            m = self.metadata_d1
            self.assertEqual(m.getraw('a'), ['b'])
            self.assertNotIn('a', m.deleted_tags)

            self.assertNotIn('x', m.deleted_tags)
            self.assertRaises(KeyError, m.getraw, 'x')

            del m['a']
            self.assertRaises(KeyError, m.getraw, 'a')
            self.assertIn('a', m.deleted_tags)

            # NOTE: historic behavior of Metadata.delete()
            # an attempt to delete an non-existing tag, will add it to the list
            # of deleted tags
            # so this will not raise a KeyError
            # as is it differs from dict or even defaultdict behavior
            del m['unknown']
            self.assertIn('unknown', m.deleted_tags)

        def test_metadata_mapping_iter(self):
            self.assertEqual(set(self.metadata_d1), {'a', 'c', 'd'})

        def test_metadata_mapping_keys(self):
            self.assertEqual(set(self.metadata_d1.keys()), {'a', 'c', 'd'})

        def test_metadata_mapping_values(self):
            self.assertEqual(set(self.metadata_d1.values()), {'b', '2', 'x; y'})

        def test_metadata_mapping_len(self):
            m = self.metadata_d1
            self.assertEqual(len(m), 3)
            del m['x']
            self.assertEqual(len(m), 3)
            del m['c']
            self.assertEqual(len(m), 2)

        def _check_mapping_update(self, m):
            self.assertEqual(m['a'], 'b')
            self.assertEqual(m['c'], '3')
            self.assertEqual(m.getraw('d'), ['u', 'w'])
            self.assertEqual(m['x'], '')
            self.assertIn('x', m.deleted_tags)

        def test_metadata_mapping_update(self):
            # update from Metadata
            m = self.metadata_d2
            m2 = self.metadata_d3

            del m2['x']
            m.update(m2)
            self._check_mapping_update(m)

        def test_metadata_mapping_update_dict(self):
            # update from dict
            m = self.metadata_d2

            d2 = {'c': 3, 'd': ['u', 'w'], 'x': ''}

            m.update(d2)
            self._check_mapping_update(m)

        def test_metadata_mapping_update_tuple(self):
            # update from tuple
            m = self.metadata_d2

            d2 = (('c', 3), ('d', ['u', 'w']), ('x', ''))

            m.update(d2)
            self._check_mapping_update(m)

        def test_metadata_mapping_update_dictlike(self):
            # update from kwargs
            m = self.metadata_d2

            m.update(c=3, d=['u', 'w'], x='')
            self._check_mapping_update(m)

        def test_metadata_mapping_update_noparam(self):
            # update without parameter
            m = self.metadata_d2

            self.assertRaises(TypeError, m.update)
            self.assertEqual(m['a'], 'b')

        def test_metadata_mapping_update_intparam(self):
            # update without parameter
            m = self.metadata_d2

            self.assertRaises(TypeError, m.update, 123)

        def test_metadata_mapping_update_strparam(self):
            # update without parameter
            m = self.metadata_d2

            self.assertRaises(ValueError, m.update, 'abc')

        def test_metadata_mapping_update_kw(self):
            m = Metadata(tag1='a', tag2='b')
            m.update(tag1='c')
            self.assertEqual(m['tag1'], 'c')
            self.assertEqual(m['tag2'], 'b')
            m.update(tag2='')
            self.assertIn('tag2', m.deleted_tags)

        def test_metadata_mapping_update_kw_del(self):
            m = Metadata(tag1='a', tag2='b')
            del m['tag1']

            m2 = Metadata(tag1='c', tag2='d')
            del m2['tag2']

            m.update(m2)
            self.assertEqual(m['tag1'], 'c')
            self.assertNotIn('tag2', m)
            self.assertNotIn('tag1', m.deleted_tags)
            self.assertIn('tag2', m.deleted_tags)

        def test_metadata_mapping_images(self):
            image1 = create_image(b'A', comment='A')
            image2 = create_image(b'B', comment='B')

            m1 = Metadata(a='b', length=1234, images=[image1])
            self.assertEqual(m1.images[0], image1)
            self.assertEqual(len(m1), 2)  # one tag, one image

            m1.images.append(image2)
            self.assertEqual(m1.images[1], image2)

            m1.images.pop(0)
            self.assertEqual(m1.images[0], image2)

            m2 = Metadata(a='c', length=4567, images=[image1])
            m1.update(m2)
            self.assertEqual(m1.images[0], image1)

            m1.images.pop(0)
            self.assertEqual(len(m1), 1)  # one tag, zero image
            self.assertFalse(m1.images)

        def test_metadata_mapping_iterable(self):
            m = Metadata(tag_tuple=('a', 0))
            m['tag_set'] = {'c', 'd'}
            m['tag_dict'] = {'e': 1, 'f': 2}
            m['tag_str'] = 'gh'
            self.assertIn('0', m.getraw('tag_tuple'))
            self.assertIn('c', m.getraw('tag_set'))
            self.assertIn('e', m.getraw('tag_dict'))
            self.assertIn('gh', m.getraw('tag_str'))


class MetadataTest(CommonTests.CommonMetadataTestCase):
    @staticmethod
    def get_metadata_object():
        return Metadata()


class MultiMetadataProxyAsMetadataTest(CommonTests.CommonMetadataTestCase):
    @staticmethod
    def get_metadata_object():
        return MultiMetadataProxy(Metadata())


class MultiMetadataProxyTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.m1 = Metadata(
            {
                "key1": "m1.val1",
                "key2": "m1.val2",
            }
        )
        self.m2 = Metadata(
            {
                "key2": "m2.val2",
                "key3": "m2.val3",
            }
        )
        self.m3 = Metadata(
            {
                "key2": "m3.val2",
                "key4": "m3.val4",
            }
        )

    def test_get_attribute(self):
        mp = MultiMetadataProxy(self.m1, self.m2, self.m3)
        self.assertEqual(mp.deleted_tags, self.m1.deleted_tags)

    def test_gettitem(self):
        mp = MultiMetadataProxy(self.m1, self.m2, self.m3)
        self.assertEqual("m1.val1", mp["key1"])
        self.assertEqual("m1.val2", mp["key2"])
        self.assertEqual("m2.val3", mp["key3"])
        self.assertEqual("m3.val4", mp["key4"])

    def test_settitem(self):
        orig_m2 = Metadata(self.m2)
        mp = MultiMetadataProxy(self.m1, self.m2, self.m3)
        mp["key1"] = "foo1"
        mp["key2"] = "foo2"
        mp["key3"] = "foo3"
        mp["key4"] = "foo4"
        mp["key5"] = "foo5"
        self.assertEqual("foo1", self.m1["key1"])
        self.assertEqual("foo2", self.m1["key2"])
        self.assertEqual("foo3", self.m1["key3"])
        self.assertEqual("foo4", self.m1["key4"])
        self.assertEqual("foo5", self.m1["key5"])
        self.assertEqual(orig_m2, self.m2)

    def test_delitem(self):
        orig_m2 = Metadata(self.m2)
        mp = MultiMetadataProxy(self.m1, self.m2, self.m3)
        del mp["key2"]
        del mp["key3"]
        self.assertIn("key2", self.m1.deleted_tags)
        self.assertIn("key3", self.m1.deleted_tags)
        self.assertEqual(orig_m2, self.m2)
