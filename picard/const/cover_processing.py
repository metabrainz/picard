# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024, 2026 Bob Swift
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2026 Philipp Wolfer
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


from collections import namedtuple
from dataclasses import dataclass
from enum import (
    Enum,
    IntEnum,
)

from PyQt6 import QtGui

from picard.i18n import N_


class ResizeModes(IntEnum):
    MAINTAIN_ASPECT_RATIO = 0
    SCALE_TO_WIDTH = 1
    SCALE_TO_HEIGHT = 2
    CROP_TO_FIT = 3
    STRETCH_TO_FIT = 4


class ResizeTransformation(str, Enum):
    SMOOTH = 'smooth'
    FAST = 'fast'

    def __str__(self) -> str:
        return self.value

    @classmethod
    def from_setting(cls, value) -> 'ResizeTransformation':
        """Return the matching member for a stored setting, or the default on invalid input."""
        if isinstance(value, str):
            try:
                return cls(value)
            except ValueError:
                pass
        return DEFAULT_COVER_RESIZE_TRANSFORMATION


DEFAULT_COVER_RESIZE_TRANSFORMATION = ResizeTransformation.SMOOTH


CoverResizeTransformation = namedtuple('CoverResizeTransformation', ['mode', 'title', 'tooltip'])

COVER_RESIZE_TRANSFORMATIONS = (
    CoverResizeTransformation(
        ResizeTransformation.SMOOTH,
        N_('Smooth (high quality)'),
        N_(
            "<p>"
            "Use smooth filtering when resizing cover art for better visual quality."
            "</p><p>"
            "Slower on very large images. Palette and 1-bit PNGs can become several times "
            "larger after smooth scaling because they are expanded out of indexed color mode."
            "</p>"
        ),
    ),
    CoverResizeTransformation(
        ResizeTransformation.FAST,
        N_('Fast (nearest-neighbor)'),
        N_(
            "<p>"
            "Use fast nearest-neighbor scaling when resizing cover art."
            "</p><p>"
            "Faster on very large images and preserves indexed palettes, but produces "
            "blockier, lower-quality results."
            "</p>"
        ),
    ),
)


CoverResizeMode = namedtuple('CoverResizeMode', ['mode', 'title', 'tooltip'])

COVER_RESIZE_MODES = (
    # Items are entered in the order they should appear in the combo box.
    # The number is the mode number stored in the settings and may be
    # different from the order of appearance in the combo box.  This will
    # allow modes to be added or removed and re-ordered if required.
    CoverResizeMode(
        ResizeModes.MAINTAIN_ASPECT_RATIO,
        N_('Maintain aspect ratio'),
        N_(
            "<p>"
            "Scale the source image so that it fits within the target dimensions."
            "</p><p>"
            "One of the final image dimensions may be less than the target dimension if "
            "the source image and target dimensions have different aspect ratios."
            "</p><p>"
            "For example, a 2000x1000 image resized to target dimensions of "
            "1000x1000 would result in a final image size of 1000x500."
            "</p>"
        ),
    ),
    CoverResizeMode(
        ResizeModes.SCALE_TO_WIDTH,
        N_('Scale to width'),
        N_(
            "<p>"
            "Scale the width of the source image to the target width while keeping aspect ratio."
            "</p><p>"
            "For example, a 2000x1000 image resized to a target width of "
            "1000 would result in a final image size of 1000x500."
            "</p>"
        ),
    ),
    CoverResizeMode(
        ResizeModes.SCALE_TO_HEIGHT,
        N_('Scale to height'),
        N_(
            "<p>"
            "Scale the height of the source image to the target height while keeping aspect ratio."
            "</p><p>"
            "For example, a 1000x2000 image resized to a target height of "
            "1000 would result in a final image size of 500x1000."
            "</p>"
        ),
    ),
    CoverResizeMode(
        ResizeModes.CROP_TO_FIT,
        N_('Crop to fit'),
        N_(
            "<p>"
            "Scale the source image so that it completely fills the target dimensions "
            "in both directions."
            "</p><p>"
            "If the source image and target dimensions have different aspect ratios"
            "then there will be overflow in one direction which will be (center) cropped."
            "</p><p>"
            "For example, a 500x1000 image resized to target dimensions of "
            "1000x1000 would first scale up to 1000x2000, then the excess height "
            "would be center cropped resulting in the final image size of 1000x1000."
            "</p>"
        ),
    ),
    CoverResizeMode(
        ResizeModes.STRETCH_TO_FIT,
        N_('Stretch to fit'),
        N_(
            "<p>"
            "Stretch the image to exactly fit the specified dimensions, "
            "distorting it if necessary."
            "</p><p>"
            "For example, a 500x1000 image with target dimension of 1000x1000 "
            "would be stretched horizontally resulting in the final image "
            "size of 1000x1000."
            "</p>"
        ),
    ),
)


@dataclass
class ImageFormatInfo:
    name: str
    mime: str
    extensions: tuple[str, ...]
    aliases: tuple[str, ...] | None = None
    can_convert: bool = True
    use_quality: bool = False


class ImageFormat(Enum):
    JPEG = 'jpeg'
    PNG = 'png'
    WEBP = 'webp'
    TIFF = 'tiff'
    GIF = 'gif'
    PDF = 'pdf'

    @property
    def title(self) -> str:
        return _INFO_MAPPING[self].name

    @property
    def aliases(self) -> tuple[str, ...]:
        aliases = _INFO_MAPPING[self].aliases or tuple()
        if self.value not in aliases:
            aliases = (self.value,) + aliases
        return aliases

    @property
    def extensions(self) -> tuple[str, ...]:
        return _INFO_MAPPING[self].extensions

    @property
    def mime(self) -> str:
        return _INFO_MAPPING[self].mime

    @property
    def extension(self) -> str:
        return _INFO_MAPPING[self].extensions[0]

    @property
    def all_extensions(self) -> tuple[str, ...]:
        return _INFO_MAPPING[self].extensions

    @property
    def can_convert(self) -> bool:
        return _INFO_MAPPING[self].can_convert

    @property
    def use_quality(self) -> bool:
        return _INFO_MAPPING[self].use_quality

    def __repr__(self):
        cls_name = self.__class__.__name__
        return f'{cls_name}.{self.name}'


_INFO_MAPPING = {
    ImageFormat.JPEG: ImageFormatInfo(
        name='JPEG',
        mime='image/jpeg',
        aliases=('jpg',),
        extensions=('.jpg', '.jpeg'),
        use_quality=True,
    ),
    ImageFormat.PNG: ImageFormatInfo(
        name='PNG',
        mime='image/png',
        extensions=('.png',),
    ),
    ImageFormat.WEBP: ImageFormatInfo(
        name='WebP',
        mime='image/webp',
        extensions=('.webp',),
        use_quality=True,
    ),
    ImageFormat.TIFF: ImageFormatInfo(
        name='TIFF',
        mime='image/tiff',
        aliases=('tif',),
        extensions=('.tiff', '.tif'),
    ),
    ImageFormat.GIF: ImageFormatInfo(
        name='GIF',
        mime='image/gif',
        extensions=('.gif',),
        can_convert=False,
    ),
    ImageFormat.PDF: ImageFormatInfo(
        name='PDF',
        mime='application/pdf',
        extensions=('.pdf',),
        can_convert=False,
    ),
}


def get_image_format_from_format(format_string: str) -> ImageFormat | None:
    for fmt in list(ImageFormat):
        if format_string in fmt.aliases:
            return fmt
    return None


COVER_PROCESSING_SLEEP = 0.001


ALLOWED_QT_FORMATS: set[str] = {x.data().decode('utf-8') for x in QtGui.QImageWriter.supportedImageFormats()}
