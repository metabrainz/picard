# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Nitin Mishra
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


"""Tests for rendering the cover art thumbnail."""

from PyQt6 import (
    QtCore,
    QtGui,
)

from picard.const import MAX_COVERS_TO_STACK

import pytest

from picard.ui.coverartbox.coverartthumbnail import COVERART_WIDTH


# Area of the thumbnail inside of the frame
COVER_AREA = QtCore.QRect(1, 1, COVERART_WIDTH, COVERART_WIDTH)


def _cover(width, height, color='red', border=0):
    """Cover with an optional black border."""
    cover = QtGui.QPixmap(width, height)
    cover.fill(QtGui.QColor('black' if border else color))
    if border:
        painter = QtGui.QPainter(cover)
        painter.fillRect(cover.rect().adjusted(border, border, -border, -border), QtGui.QColor(color))
        painter.end()
    return cover


def _colors(image, points):
    return [image.pixelColor(x, y).name(QtGui.QColor.NameFormat.HexArgb) for x, y in points]


def _changed_pixels(image, other):
    return {
        (x, y) for x in range(image.width()) for y in range(image.height()) if image.pixel(x, y) != other.pixel(x, y)
    }


def _render_with_changed_placeholder(thumbnail, render):
    """Render again with another image inside of the frame of the placeholder."""
    placeholder = QtGui.QPixmap(thumbnail.shadow)
    painter = QtGui.QPainter(placeholder)
    painter.fillRect(COVER_AREA, QtGui.QColor('magenta'))
    painter.end()
    thumbnail.shadow = placeholder
    return render().toImage()


@pytest.mark.parametrize(
    'cover_args',
    [
        pytest.param((300, 500), id='portrait'),
        pytest.param((500, 300), id='landscape'),
        pytest.param((500, 500), id='square'),
        pytest.param((500, 500, 'transparent'), id='transparent'),
    ],
)
def test_placeholder_not_visible_behind_cover(thumbnail, cover_args) -> None:
    def render():
        return thumbnail.decorate_cover(_cover(*cover_args))

    image = render().toImage()
    placeholder = thumbnail.shadow.toImage()
    # The shadow on the right and at the bottom comes from the placeholder
    shadow_start = COVERART_WIDTH + 2
    for shadow in (
        QtCore.QRect(shadow_start, 0, image.width() - shadow_start, image.height()),
        QtCore.QRect(0, shadow_start, image.width(), image.height() - shadow_start),
    ):
        assert image.copy(shadow) == placeholder.copy(shadow)

    assert image == _render_with_changed_placeholder(thumbnail, render)


def test_placeholder_not_visible_in_cover_stack(thumbnail) -> None:
    def render():
        return thumbnail.render_cover_stack([_cover(300, 500), _cover(500, 300, 'blue')], True)

    image = render().toImage()
    assert image == _render_with_changed_placeholder(thumbnail, render)


def test_placeholder_not_visible_in_gaps_of_limited_cover_stack(thumbnail) -> None:
    original_placeholder = thumbnail.shadow

    def placeholder_pixels(cover):
        def render():
            return thumbnail.render_cover_stack([cover] * (MAX_COVERS_TO_STACK + 1), True)

        thumbnail.shadow = original_placeholder
        image = render().toImage()
        changed = _render_with_changed_placeholder(thumbnail, render)
        return _changed_pixels(image, changed)

    # The placeholders behind the covers indicate that there are more covers, and stay partly visible
    behind_square_covers = placeholder_pixels(_cover(500, 500))
    assert behind_square_covers
    assert placeholder_pixels(_cover(300, 500)) == behind_square_covers


def test_lower_cover_not_visible_in_gaps_of_cover_stack(thumbnail) -> None:
    def lower_cover_pixels(upper_cover):
        image = thumbnail.render_cover_stack([upper_cover, _cover(500, 500, 'blue')], True).toImage()
        changed = thumbnail.render_cover_stack([upper_cover, _cover(500, 500, 'magenta')], True).toImage()
        return _changed_pixels(image, changed)

    behind_square_cover = lower_cover_pixels(_cover(500, 500))
    assert behind_square_cover
    assert lower_cover_pixels(_cover(300, 500)) == behind_square_cover


def test_gaps_in_cover_stack_have_window_color(thumbnail) -> None:
    palette = thumbnail.palette()
    palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor('#123456'))
    thumbnail.setPalette(palette)
    # The center of the image is inside of both covers
    covers = [_cover(500, 500, 'transparent'), _cover(500, 500, 'blue')]
    image = thumbnail.render_cover_stack(covers, True).toImage()

    center = image.rect().center()
    assert _colors(image, [(center.x(), center.y())]) == ['#ff123456']


@pytest.mark.parametrize('pixel_ratio', [1, 1.25, 1.5, 1.75, 2])
def test_placeholder_cleared_in_whole_cover_area(thumbnail, pixel_ratio) -> None:
    thumbnail.pixel_ratio = pixel_ratio
    thumbnail._update_default_pixmaps()
    # Not opaque, because filling with an opaque color can remove the alpha channel of the pixmap
    thumbnail.shadow.fill(QtGui.QColor(255, 0, 255, 128))
    image = thumbnail.decorate_cover(_cover(500, 500, 'transparent')).toImage()

    center = int(pixel_ratio * (COVER_AREA.left() + COVERART_WIDTH / 2))
    row = _colors(image, ((x, center) for x in range(image.width())))
    column = _colors(image, ((center, y) for y in range(image.height())))
    assert row.count('#00000000') == column.count('#00000000') == round(COVERART_WIDTH * pixel_ratio)


def test_outline_marks_cover_with_black_border(thumbnail) -> None:
    cover = _cover(300, 500, border=40)
    image = thumbnail.decorate_cover(cover).toImage()

    y = COVER_AREA.center().y()
    row = _colors(image, ((x, y) for x in range(COVER_AREA.left(), COVER_AREA.right() + 1)))
    cover_width = cover.size().scaled(COVER_AREA.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio).width()
    left = (COVERART_WIDTH - cover_width) // 2
    right = left + cover_width - 1

    assert row[left] == row[right] == '#ff000000'
    assert row[left - 1] == row[right + 1] == '#aa808080'
    assert set(row[: left - 1] + row[right + 2 :]) == {'#00000000'}


@pytest.mark.parametrize('pixel_ratio', [1, 1.25, 1.5, 1.75, 2])
@pytest.mark.parametrize(
    'cover_size',
    [
        pytest.param((300, 500), id='portrait'),
        pytest.param((500, 300), id='landscape'),
        pytest.param((500, 500), id='square'),
        pytest.param((152, 500), id='narrow'),
    ],
)
def test_outline_equally_thick_on_all_sides(thumbnail, pixel_ratio, cover_size) -> None:
    thumbnail.pixel_ratio = pixel_ratio
    thumbnail._update_default_pixmaps()
    # Hide the frame of the placeholder, because the outline blends with it
    thumbnail.shadow.fill(QtCore.Qt.GlobalColor.transparent)
    cover = _cover(*cover_size)
    image = thumbnail.decorate_cover(cover).toImage()
    scaled_size = cover.size().scaled(
        *thumbnail.scaled(COVERART_WIDTH, COVERART_WIDTH),
        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
    )
    center = int(pixel_ratio * (COVER_AREA.left() + COVERART_WIDTH / 2))
    row = _colors(image, ((x, center) for x in range(image.width())))
    column = _colors(image, ((center, y) for y in range(image.height())))

    outline = ['#aa808080'] * round(pixel_ratio)
    for line, cover_length in ((row, scaled_size.width()), (column, scaled_size.height())):
        expected = outline + ['#ffff0000'] * cover_length + outline
        start = line.index('#aa808080')
        assert line[start : start + len(expected)] == expected
        assert line.count('#00000000') == len(line) - len(expected)
