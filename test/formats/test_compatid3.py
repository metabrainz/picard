# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2007 Lukáš Lalinský
# Copyright (C) 2013, 2018, 2020-2022, 2025 Laurent Monin
# Copyright (C) 2016 Christoph Reiter
# Copyright (C) 2018 Wieland Hoffmann
# Copyright (C) 2019, 2021 Philipp Wolfer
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


import os
import struct

from mutagen import id3

from test.picardtestcase import PicardTestCase

from picard.formats.id3 import Id3Encoding
from picard.formats.mutagenext import compatid3


class UpdateToV23Test(PicardTestCase):
    def test_remove_invalid_link_frame(self):
        # A LINK frame with a null byte and a URL instead of a frame ID,
        # as found in files from archive.org (PICARD-2750).
        link = b"LINK" + struct.pack(">I", 30) + b"\x00\x00" + b"\x00http://archive.org/details/x\x00"
        filename = os.path.join(self.mktmpdir(), "invalid_link.id3")
        with open(filename, "wb") as f:
            f.write(b"ID3\x04\x00\x00" + bytes([0, 0, 0, len(link)]) + link)
        tags = compatid3.CompatID3(filename)
        self.assertEqual(len(tags.getall("LINK")), 1)
        removed = tags.update_to_v23()
        self.assertEqual([frame.url for frame in removed], ["p://archive.org/details/x"])
        self.assertEqual(tags.getall("LINK"), [])
        tags.save(filename, v2_version=3)
        tags = compatid3.CompatID3(filename)
        self.assertEqual(tags.version[:2], (2, 3))
        self.assertEqual(tags.getall("LINK"), [])

    def test_keep_valid_link_frame(self):
        tags = compatid3.CompatID3()
        tags.add(id3.LINK(frameid="WXXX", url="http://example.com"))
        self.assertEqual(tags.update_to_v23(), [])
        self.assertEqual(tags.getall("LINK")[0].frameid, "WXXX")

    def test_keep_some_v24_tag(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TSOP(encoding=Id3Encoding.LATIN1, text=["foo"]))
        tags.add(id3.TSOA(encoding=Id3Encoding.LATIN1, text=["foo"]))
        tags.add(id3.TSOT(encoding=Id3Encoding.LATIN1, text=["foo"]))
        tags.update_to_v23()
        self.assertEqual(tags["TSOP"].text, ["foo"])
        self.assertEqual(tags["TSOA"].text, ["foo"])
        self.assertEqual(tags["TSOT"].text, ["foo"])

    def test_tdrc(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TDRC(encoding=Id3Encoding.UTF16, text="2003-04-05 12:03"))
        tags.update_to_v23()
        self.assertEqual(tags["TYER"].text, ["2003"])
        self.assertEqual(tags["TDAT"].text, ["0504"])
        self.assertEqual(tags["TIME"].text, ["1203"])

    def test_tdor(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TDOR(encoding=Id3Encoding.UTF16, text="2003-04-05 12:03"))
        tags.update_to_v23()
        self.assertEqual(tags["TORY"].text, ["2003"])

    def test_genre_from_v24_1(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TCON(encoding=Id3Encoding.UTF16, text=["4", "Rock"]))
        tags.update_to_v23()
        self.assertEqual(tags["TCON"].text, ["Disco", "Rock"])

    def test_genre_from_v24_2(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TCON(encoding=Id3Encoding.UTF16, text=["RX", "3", "CR"]))
        tags.update_to_v23()
        self.assertEqual(tags["TCON"].text, ["Remix", "Dance", "Cover"])

    def test_genre_from_v23_1(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TCON(encoding=Id3Encoding.UTF16, text=["(4)Rock"]))
        tags.update_to_v23()
        self.assertEqual(tags["TCON"].text, ["Disco", "Rock"])

    def test_genre_from_v23_2(self):
        tags = compatid3.CompatID3()
        tags.add(id3.TCON(encoding=Id3Encoding.UTF16, text=["(RX)(3)(CR)"]))
        tags.update_to_v23()
        self.assertEqual(tags["TCON"].text, ["Remix", "Dance", "Cover"])
