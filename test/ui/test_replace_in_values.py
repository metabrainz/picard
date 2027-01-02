from test.picardtestcase import PicardTestCase

from picard.ui.metadatabox.edittagdialog import ReplaceInValues


class ReplaceInValuesTest(PicardTestCase):
    def test_index_targets_single_value(self):
        r = ReplaceInValues("a", "X", index=1, original_text="ab")
        self.assertEqual(r.resolve(["aa", "ab", "ac"]), ["Xb"])

    def test_index_targets_row_text_not_metadata(self):
        r = ReplaceInValues("a", "X", index=1, original_text="ab")
        # metadata list doesn't match the row, the row text wins
        self.assertEqual(r.resolve(["zz"]), ["Xb"])

    def test_no_index_applies_to_all_values(self):
        r = ReplaceInValues("a", "X")
        self.assertEqual(r.resolve(["aa", "ab"]), ["XX", "Xb"])

    def test_index_out_of_range_gives_nothing(self):
        r = ReplaceInValues("a", "X", index=5)
        self.assertEqual(r.resolve(["a"]), [])

    def test_case_sensitive(self):
        r = ReplaceInValues("a", "X")
        self.assertEqual(r.resolve(["A"]), ["A"])

    def test_empty_replacement(self):
        r = ReplaceInValues("X", "")
        self.assertEqual(r.resolve(["X", "A"]), ["A"])

    def test_empty_replacement_with_index(self):
        r = ReplaceInValues("X", "", index=0)
        self.assertEqual(r.resolve(["X", "A"]), [])

    def test_row_with_joined_value(self):
        # ID3v2.3: dialog row is 'xa/xb', metadata holds two values
        r = ReplaceInValues("x", "Y", index=0, original_text="xa/xb")
        self.assertEqual(r.resolve(["xa", "xb"]), ["Ya/Yb"])

    def test_tag_only_in_original_file(self):
        # row comes from TagDiff, metadata doesn't have the value
        r = ReplaceInValues("x", "Y", index=0, original_text="xa")
        self.assertEqual(r.resolve(["xb"]), ["Ya"])
