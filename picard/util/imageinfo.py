# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2014, 2018, 2020-2021, 2023-2026 Laurent Monin
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2020-2021, 2026 Philipp Wolfer
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2026 Bob Swift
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


from abc import (
    ABC,
    abstractmethod,
)
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
import struct

from picard.const.cover_processing import ImageFormat
from picard.util.bitreader import LSBBitReader


@dataclass
class ImageInfo:
    width: int
    height: int
    datalen: int
    format_info: ImageFormat | None = None
    mime: str | None = None
    extension: str | None = None


class IdentificationError(Exception):
    pass


class NotEnoughData(IdentificationError):
    pass


class UnrecognizedFormat(IdentificationError):
    pass


class UnexpectedError(IdentificationError):
    pass


class IdentifyImageType(ABC):
    w = -1
    h = -1
    format_info: ImageFormat

    def __init__(self, data: bytes):
        self.data = data
        self.datalen = len(self.data)
        if self.datalen < 16:
            raise NotEnoughData("Not enough data")

    def read(self) -> ImageInfo:
        self._read()
        return self._result()

    def _result(self):
        return ImageInfo(
            width=int(self.w),
            height=int(self.h),
            datalen=self.datalen,
            format_info=self.format_info,
        )

    @abstractmethod
    def match(self) -> bool: ...

    @abstractmethod
    def _read(self) -> None: ...


class IdentifyJPEG(IdentifyImageType):
    format_info = ImageFormat.JPEG

    def match(self) -> bool:
        # http://en.wikipedia.org/wiki/JPEG
        return self.data[:2] == b'\xff\xd8'  # Start Of Image (SOI) marker

    def _read(self):
        jpeg = BytesIO(self.data)
        # skip SOI
        jpeg.read(2)
        b = jpeg.read(1)
        try:
            # https://en.wikibooks.org/wiki/JPEG_-_Idea_and_Practice/The_header_part
            # https://www.disktuna.com/list-of-jpeg-markers/
            # https://de.wikipedia.org/wiki/JPEG_File_Interchange_Format
            SOF_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
            while b and ord(b) != 0xDA:  # Start Of Scan (SOS)
                while b and ord(b) != 0xFF:
                    b = jpeg.read(1)
                while b and ord(b) == 0xFF:
                    b = jpeg.read(1)
                if not b:
                    raise NotEnoughData("Not enough data for JPEG")
                if ord(b) in SOF_markers:
                    jpeg.read(2)  # parameter length (2 bytes)
                    jpeg.read(1)  # data precision (1 byte)
                    self.h, self.w = struct.unpack('>HH', jpeg.read(4))
                    break
                else:
                    # read 2 bytes as integer
                    length = int(struct.unpack('>H', jpeg.read(2))[0])
                    # skip data
                    jpeg.read(length - 2)
                b = jpeg.read(1)
        except struct.error:
            pass
        except ValueError:
            pass


class IdentifyGIF(IdentifyImageType):
    format_info = ImageFormat.GIF

    def match(self) -> bool:
        # http://en.wikipedia.org/wiki/Graphics_Interchange_Format
        return self.data[:6] in {b'GIF87a', b'GIF89a'}

    def _read(self):
        self.w, self.h = struct.unpack('<HH', self.data[6:10])


class IdentifyPDF(IdentifyImageType):
    format_info = ImageFormat.PDF

    def match(self) -> bool:
        # PDF
        return self.data[:4] == b'%PDF'

    def _read(self):
        self.w = self.h = 0


class IdentifyPNG(IdentifyImageType):
    format_info = ImageFormat.PNG

    def match(self) -> bool:
        # http://en.wikipedia.org/wiki/Portable_Network_Graphics
        # http://www.w3.org/TR/PNG/#11IHDR
        return self.data[:8] == b'\x89PNG\x0d\x0a\x1a\x0a' and self.data[12:16] == b'IHDR'

    def _read(self):
        if self.datalen < 24:
            raise NotEnoughData("Not enough data for PNG")
        self.w, self.h = struct.unpack('>LL', self.data[16:24])


class IdentifyWebP(IdentifyImageType):
    format_info = ImageFormat.WEBP

    def match(self) -> bool:
        return self.data[:4] == b'RIFF' and self.data[8:12] == b'WEBP'

    def _read(self):
        data = self.data
        # See https://developers.google.com/speed/webp/docs/riff_container
        format = data[12:16]
        # Simple File Format (Lossy)
        if format == b'VP8 ':
            # See https://tools.ietf.org/html/rfc6386#section-9.1
            index = data.find(b'\x9d\x01\x2a')
            if index != -1:
                if self.datalen < index + 7:
                    raise NotEnoughData("Not enough data for WebP VP8")
                self.w, self.h = struct.unpack('<HH', data[index + 3 : index + 7])
                # Width and height are encoded as 14 bit integers, ignore the first 2 bits
                self.w &= 0x3FFF
                self.h &= 0x3FFF
            else:
                self.w, self.h = 0, 0
        # Simple File Format (Lossless)
        elif format == b'VP8L':
            if self.datalen < 25:
                raise NotEnoughData("Not enough data for WebP VP8L")
            reader = LSBBitReader(BytesIO(data[21:25]))
            self.w = reader.bits(14) + 1
            self.h = reader.bits(14) + 1
        # Extended File Format
        elif format == b'VP8X':
            if self.datalen < 30:
                raise NotEnoughData("Not enough data for WebP VP8X")
            reader = LSBBitReader(BytesIO(data[24:30]))
            self.w = reader.bits(24) + 1
            self.h = reader.bits(24) + 1
        else:
            self.h, self.w = 0, 0


TIFF_BYTE_ORDER_LSB = b'II'
TIFF_BYTE_ORDER_MSB = b'MM'
TIFF_TAG_IMAGE_LENGTH = 257
TIFF_TAG_IMAGE_WIDTH = 256
TIFF_TYPE_SHORT = 3
TIFF_TYPE_LONG = 4


class IdentifyTiff(IdentifyImageType):
    format_info = ImageFormat.TIFF

    def match(self) -> bool:
        return self.data[:4] == b'II*\x00' or self.data[:4] == b'MM\x00*'

    def _read(self):
        # See https://www.adobe.io/content/dam/udp/en/open/standards/tiff/TIFF6.pdf
        data = self.data
        self.w, self.h = 0, 0
        byte_order = data[:2]
        if byte_order == TIFF_BYTE_ORDER_LSB:
            order = '<'
        elif byte_order == TIFF_BYTE_ORDER_MSB:
            order = '>'
        else:
            raise UnexpectedError("TIFF: unexpected byte order %r" % byte_order)
        try:
            (offset,) = struct.unpack(order + 'I', data[4:8])
            (entry_count,) = struct.unpack(order + 'H', data[offset : offset + 2])
            pos = offset + 2
            for _i in range(entry_count):
                field = data[pos : pos + 12]
                tag, tiff_type = struct.unpack(order + 'HH', field[:4])
                if tag == TIFF_TAG_IMAGE_WIDTH:
                    self.w = self._read_value(tiff_type, order, field[8:12])
                    if self.h:
                        return
                elif tag == TIFF_TAG_IMAGE_LENGTH:
                    self.h = self._read_value(tiff_type, order, field[8:12])
                    if self.w:
                        return
                pos += 12
        except struct.error:
            pass

    @staticmethod
    def _read_value(tiff_type, order, data):
        if tiff_type == TIFF_TYPE_LONG:
            value = data[:4]
            struct_format = order + 'I'
        elif tiff_type == TIFF_TYPE_SHORT:
            value = data[:2]
            struct_format = order + 'H'
        else:
            raise UnexpectedError("TIFF: unexpected field type %s" % tiff_type)
        return struct.unpack(struct_format, value)[0]


knownimagetypes = (
    IdentifyJPEG,
    IdentifyPNG,
    IdentifyPDF,
    IdentifyGIF,
    IdentifyWebP,
    IdentifyTiff,
)


def identify(data: bytes) -> ImageInfo:
    """Parse data for jpg, gif, png, webp, tiff and pdf metadata
    If successfully recognized, it returns an instance of `ImageInfo` with:
        - width
        - height
        - data length
        - format information
    Exceptions:
        - `NotEnoughData` if data has less than 16 bytes or is too short to parse.
        - `UnrecognizedFormat` if data isn't recognized as a known format.
        - `UnexpectedError` if unhandled cases (shouldn't happen).
        - `IdentificationError` is parent class for all preceding exceptions.
    """
    for cls in knownimagetypes:
        obj = cls(data)
        if obj.match():
            return obj.read()

    raise UnrecognizedFormat("Unrecognized image data")


def supports_mime_type(mime: str) -> bool:
    return any(cls.format_info.mime == mime for cls in knownimagetypes)


def get_supported_extensions() -> Iterator[str]:
    for cls in knownimagetypes:
        yield from cls.format_info.all_extensions
