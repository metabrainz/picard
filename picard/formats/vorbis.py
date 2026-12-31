# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2008, 2012 Lukáš Lalinský
# Copyright (C) 2008 Hendrik van Antwerpen
# Copyright (C) 2008-2010, 2014-2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2012-2013 Michael Wiencek
# Copyright (C) 2012-2014 Wieland Hoffmann
# Copyright (C) 2013 Calvin Walton
# Copyright (C) 2013-2014, 2017-2023, 2025-2026 Laurent Monin
# Copyright (C) 2016-2018 Sambhav Kothari
# Copyright (C) 2017 Ville Skyttä
# Copyright (C) 2022 Marcin Szalowicz
# Copyright (C) 2023 certuna
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2026 Bryan Roessler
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


import base64
from functools import lru_cache
import re
from types import MappingProxyType

from mutagen import FileType
import mutagen.flac
import mutagen.oggflac
import mutagen.oggopus
import mutagen.oggspeex
import mutagen.oggtheora
import mutagen.oggvorbis

from picard import log
from picard.config import get_config
from picard.const import RATING_STEPS
from picard.coverart.image import (
    CoverArtImageError,
    TagCoverArtImage,
)
from picard.coverart.utils import types_from_id3
from picard.file import File
from picard.i18n import N_
from picard.metadata import Metadata
from picard.services import services
from picard.tags.preserved import UserPreservedTags
from picard.util import sanitize_date


FLAC_MAX_BLOCK_SIZE = 2**24 - 1  # FLAC block size is limited to a 24 bit integer
INVALID_CHARS = re.compile('([^\x20-\x7d]|=)')
UNSUPPORTED_TAGS = {
    'syncedlyrics',
    'r128_album_gain',
    'r128_track_gain',
}


def sanitize_key(key):
    """
    Remove characters from key which are invalid for a Vorbis comment field name.
    See https://www.xiph.org/vorbis/doc/v-comment.html#vectorformat
    """
    return INVALID_CHARS.sub('', key)


def is_valid_key(key):
    """
    Return true if a string is a valid Vorbis comment key.
    Valid characters for Vorbis comment field names are
    ASCII 0x20 through 0x7D, 0x3D ('=') excluded.
    """
    if not key:
        return False
    return _is_valid_key_cached(key)


@lru_cache(maxsize=1024)
def _is_valid_key_cached(key):
    """Cached validity check for a non-empty Vorbis comment key.

    ``is_valid_key`` is called once per tag name for every file whenever the
    metadata box rebuilds its tag diff or a file is saved, so the same small
    set of tag names is validated many thousands of times during a batch
    operation.  The set of distinct tag names is bounded, so memoizing the
    regex search avoids a large amount of redundant work and allocation
    (see PICARD batch-save memory profiling).
    """
    return INVALID_CHARS.search(key) is None


def flac_sort_pics_after_tags(metadata_blocks):
    """
    Reorder the metadata_blocks so that all picture blocks are located after
    the first Vorbis comment block.

    Windows fails to read FLAC tags if the picture blocks are located before
    the Vorbis comments. Reordering the blocks fixes this.
    """
    # First remember all picture blocks that are located before the tag block.
    tagindex = 0
    picblocks = []
    for block in metadata_blocks:
        if block.code == mutagen.flac.VCFLACDict.code:
            tagindex = metadata_blocks.index(block)
            break
        elif block.code == mutagen.flac.Picture.code:
            picblocks.append(block)
    else:
        return  # No tags found, nothing to sort

    # Now move those picture block after the tag block, maintaining their order.
    for pic in picblocks:
        metadata_blocks.remove(pic)
        metadata_blocks.insert(tagindex, pic)


def flac_remove_empty_seektable(file):
    """Removes an existing but empty seektable from the Flac file.

    Some software has issues with files that contain an empty seek table. Since
    no seektable is also valid, remove it.
    """
    seektable = file.seektable
    if seektable and not seektable.seekpoints:
        file.metadata_blocks = [b for b in file.metadata_blocks if b != file.seektable]
        file.seektable = None


class VCommentFile(File):
    """Generic VComment-based file."""

    _File: type[FileType] | None = None
    FORMAT_KEY = 'vorbis'
    FORMAT_DESCRIPTION = N_("Vorbis Comments (FLAC, Ogg Vorbis, Opus)")
    DATE_SANITIZATION_TOGGLEABLE = True

    __translate = MappingProxyType(
        {
            'movement': 'movementnumber',
            'movementname': 'movement',
            'musicbrainz_releasetrackid': 'musicbrainz_trackid',
            'musicbrainz_trackid': 'musicbrainz_recordingid',
            'waveformatextensible_channel_mask': '~waveformatextensible_channel_mask',
        }
    )
    __rtranslate = MappingProxyType({v: k for k, v in __translate.items()})

    def _rating_user_email(self, tags):
        config = get_config()
        rating_user_email = sanitize_key(config.setting['rating_user_email']).lower()
        if not config.setting['enable_ratings'] and 'rating' in tags and f'rating:{rating_user_email}' not in tags:
            return ''
        return rating_user_email

    def _load(self, filename):
        assert self._File, f"_File not defined for {self.__class__.__name__}"
        log.debug("Loading file %r", filename)
        file = self._File(filename)
        file.tags = file.tags or {}
        self.rating_user_email = rating_user_email = self._rating_user_email(file.tags)
        metadata = Metadata()
        for origname, values in file.tags.items():
            for value in values:
                value = value.rstrip('\0')
                name = origname
                if name in {'date', 'originaldate', 'releasedate'}:
                    # YYYY-00-00 => YYYY
                    if self.is_date_sanitization_enabled():
                        value = sanitize_date(value)
                elif name in {'performer', 'comment'}:
                    # transform "performer=Joe Barr (Piano)" to "performer:Piano=Joe Barr"
                    name += ':'
                    if value.endswith(')'):
                        start = len(value) - 2
                        count = 1
                        while count > 0 and start > 0:
                            if value[start] == ')':
                                count += 1
                            elif value[start] == '(':
                                count -= 1
                            start -= 1
                        if start > 0:
                            name += value[start + 2 : -1]
                            value = value[:start]
                elif name.startswith('rating'):
                    try:
                        name, email = name.split(':', 1)
                    except ValueError:
                        email = ''
                    if email != rating_user_email:
                        continue
                    name = '~rating'
                    try:
                        value = str(round(float(value) * (RATING_STEPS - 1)))
                    except ValueError:
                        log.warning('Invalid rating value in %r: %s', filename, value)
                elif name == 'unsyncedlyrics' or name.startswith('unsyncedlyrics:'):
                    # Map UNSYNCEDLYRICS to LYRICS.  There is no official
                    # Vorbis comment field for lyrics; two de facto conventions
                    # exist: LYRICS (used by foobar2000, MusicBee, and the
                    # Hydrogenaudio Tag Mapping reference) and UNSYNCEDLYRICS
                    # (used by Mp3tag and Bandcamp).  We read both but always
                    # write LYRICS, consistent with the Hydrogenaudio standard
                    # and most major players.
                    # See https://wiki.hydrogenaud.io/index.php?title=Tag_Mapping
                    # See https://tickets.metabrainz.org/browse/PICARD-3199
                    name = 'lyrics' + name[len('unsyncedlyrics') :]
                elif name == 'fingerprint' and value.startswith('MusicMagic Fingerprint'):
                    name = 'musicip_fingerprint'
                    value = value[22:]
                elif name == 'tracktotal':
                    if 'totaltracks' in file.tags:
                        continue
                    name = 'totaltracks'
                elif name == 'disctotal':
                    if 'totaldiscs' in file.tags:
                        continue
                    name = 'totaldiscs'
                elif name == 'metadata_block_picture':
                    try:
                        image = mutagen.flac.Picture(base64.standard_b64decode(value))
                        coverartimage = TagCoverArtImage(
                            file=filename,
                            tag=name,
                            types=types_from_id3(image.type),
                            comment=image.desc,
                            support_types=True,
                            data=image.data,
                            id3_type=image.type,
                        )
                    except (CoverArtImageError, TypeError, ValueError, mutagen.flac.error) as e:
                        log.error("Cannot load image from %r: %s", filename, e)
                    else:
                        metadata.images.append(coverartimage)
                    continue
                elif name in self.__translate:
                    name = self.__translate[name]
                metadata.add(name, value)
        if self._File == mutagen.flac.FLAC:
            for image in file.pictures:
                try:
                    coverartimage = TagCoverArtImage(
                        file=filename,
                        tag='FLAC/PICTURE',
                        types=types_from_id3(image.type),
                        comment=image.desc,
                        support_types=True,
                        data=image.data,
                        id3_type=image.type,
                    )
                except CoverArtImageError as e:
                    log.error("Cannot load image from %r: %s", filename, e)
                else:
                    metadata.images.append(coverartimage)

        # Read the unofficial COVERART tags, for backward compatibility only
        if 'metadata_block_picture' not in file.tags:
            try:
                for data in file['COVERART']:
                    try:
                        coverartimage = TagCoverArtImage(
                            file=filename,
                            tag='COVERART',
                            data=base64.standard_b64decode(data),
                        )
                    except (CoverArtImageError, TypeError, ValueError) as e:
                        log.error("Cannot load image from %r: %s", filename, e)
                    else:
                        metadata.images.append(coverartimage)
            except KeyError:
                pass
        self._info(metadata, file)
        return metadata

    def _save(self, filename, metadata):
        """Save metadata to the file."""
        assert self._File, f"_File not defined for {self.__class__.__name__}"
        log.debug("Saving file %r", filename)
        config = get_config()
        is_flac = self._File == mutagen.flac.FLAC
        is_opus = self._File == mutagen.oggopus.OggOpus
        file = self._File(filename)
        if file.tags is None:
            file.add_tags()
        assert file.tags is not None
        rating_user_email = self._rating_user_email(file.tags)
        remove_images = metadata.images.should_remove_images_from_tags(previous_images=self.orig_metadata.images)
        preserved_values = {}
        if config.setting['clear_existing_tags']:
            preserve_tags = ['waveformatextensible_channel_mask']
            user_preserved_tags = UserPreservedTags()
            for name in file.tags.keys():
                prefix, _sep, email = name.partition(':')
                if prefix == 'rating' and user_preserved_tags.has_rating(email):
                    preserve_tags.append(name)
            if not is_flac and not remove_images and config.setting['preserve_images']:
                preserve_tags.append('metadata_block_picture')
                preserve_tags.append('coverart')
            for name in preserve_tags:
                if name in file.tags and file.tags[name]:
                    preserved_values[name] = file.tags[name]
            file.tags.clear()
            for name, value in preserved_values.items():
                file.tags[name] = value
        images_to_save = list(metadata.images.to_be_saved_to_tags(previous_images=self.orig_metadata.images))
        if is_flac and (
            images_to_save
            or remove_images
            or (config.setting['clear_existing_tags'] and not config.setting['preserve_images'])
        ):
            file.clear_pictures()
        elif not is_flac and not images_to_save and remove_images:
            for name in ('metadata_block_picture', 'coverart'):
                if name in file.tags:
                    del file.tags[name]
        tags = {}

        for name, value in metadata.items():
            if name == '~rating':
                # Save rating according to http://code.google.com/p/quodlibet/wiki/Specs_VorbisComments
                if rating_user_email:
                    name = 'rating:%s' % rating_user_email
                else:
                    name = 'rating'
                if name in preserved_values and metadata.getall('~rating') == self.orig_metadata.getall('~rating'):
                    continue  # Not changed, keep the exact value
                value = str(float(value) / (RATING_STEPS - 1))
            # don't save private tags
            elif name.startswith("~") or not self.supports_tag(name):
                continue
            elif name.startswith('lyrics:'):
                name = 'lyrics'
            elif name in {'date', 'originaldate', 'releasedate'}:
                # YYYY-00-00 => YYYY
                if self.is_date_sanitization_enabled():
                    value = sanitize_date(value)
            elif name.startswith('performer:') or name.startswith('comment:'):
                # transform "performer:Piano=Joe Barr" to "performer=Joe Barr (Piano)"
                name, desc = name.split(':', 1)
                if desc:
                    value += ' (%s)' % desc
            elif name == "musicip_fingerprint":
                name = "fingerprint"
                value = "MusicMagic Fingerprint%s" % value
            elif name in self.__rtranslate:
                name = self.__rtranslate[name]
            tags.setdefault(name.upper(), []).append(value.rstrip('\0'))

        if 'totaltracks' in metadata:
            tags.setdefault('TRACKTOTAL', []).append(metadata['totaltracks'])
        if 'totaldiscs' in metadata:
            tags.setdefault('DISCTOTAL', []).append(metadata['totaldiscs'])

        for image in images_to_save:
            picture = mutagen.flac.Picture()
            picture.data = image.data
            picture.mime = image.mimetype
            picture.desc = image.comment
            picture.type = image.id3_type

            # libopus expects width, height and depth to be either all zero
            # or all non-zero. As depth is not easily available, do not set
            # width and height either. See PICARD-2909.
            if not is_opus:
                picture.width = image.width
                picture.height = image.height

            if is_flac:
                # See https://xiph.org/flac/format.html#metadata_block_picture
                expected_block_size = 8 * 4 + len(picture.data) + len(picture.mime) + len(picture.desc.encode('UTF-8'))
                if expected_block_size > FLAC_MAX_BLOCK_SIZE:
                    log.error(
                        "Failed saving image to %r: Image size of %d bytes exceeds maximum FLAC block size of %d bytes",
                        filename,
                        expected_block_size,
                        FLAC_MAX_BLOCK_SIZE,
                    )
                    continue
                file.add_picture(picture)
            else:
                tags.setdefault('METADATA_BLOCK_PICTURE', []).append(base64.b64encode(picture.write()).decode('ascii'))

        file.tags.update(tags)

        self._remove_deleted_tags(metadata, file.tags, rating_user_email)

        kwargs = {}
        if is_flac:
            flac_sort_pics_after_tags(file.metadata_blocks)
            if config.setting['fix_missing_seekpoints_flac']:
                flac_remove_empty_seektable(file)
            if config.setting['remove_id3_from_flac']:
                kwargs['deleteid3'] = True
        try:
            file.save(**kwargs)
        except TypeError:
            file.save()

    def _remove_deleted_tags(self, metadata, tags, rating_user_email):
        """Remove the tags from the file that were deleted in the UI"""
        for tag in metadata.deleted_tags:
            if tag.startswith('lyrics:'):
                has_other_qualified_lyrics = any(name.startswith('lyrics:') for name, _values in metadata.rawitems())
                if has_other_qualified_lyrics:
                    continue
            real_name = self._get_tag_name(tag, rating_user_email)
            if tag in {'totaldiscs', 'totaltracks'} and tag in tags:
                del tags[tag]
            if is_valid_key(real_name) and real_name in tags:
                if real_name in {'performer', 'comment'}:
                    parts = tag.split(':', 1)
                    if len(parts) == 2:
                        tag_type_regex = re.compile(r"\(%s\)$" % re.escape(parts[1]))
                    else:
                        tag_type_regex = re.compile(r"[^)]$")
                    # Build a new list: removing items while iterating skips entries
                    tags[real_name] = [item for item in tags.get(real_name) if not re.search(tag_type_regex, item)]
                else:
                    del tags[real_name]

    def _get_tag_name(self, name, rating_user_email):
        if name == '~rating':
            if rating_user_email:
                return 'rating:%s' % rating_user_email
            else:
                return 'rating'
        elif name.startswith("~"):
            return None
        elif name.startswith('lyrics:'):
            return 'lyrics'
        elif name.startswith('performer:') or name.startswith('comment:'):
            return name.split(':', 1)[0]
        elif name == 'musicip_fingerprint':
            return 'fingerprint'
        elif name == 'totaltracks':
            return 'tracktotal'
        elif name == 'totaldiscs':
            return 'disctotal'
        elif name in self.__rtranslate:
            return self.__rtranslate[name]
        else:
            return name

    @classmethod
    def supports_tag(cls, name):
        return (
            bool(name)
            and name not in UNSUPPORTED_TAGS
            and (
                is_valid_key(name)
                or name.startswith('comment:')
                or name.startswith('lyrics:')
                or name.startswith('performer:')
            )
        )


class FLACFile(VCommentFile):
    """FLAC file."""

    EXTENSIONS = (".flac",)
    NAME = "FLAC"
    _File = mutagen.flac.FLAC


class OggFLACFile(VCommentFile):
    """FLAC file."""

    EXTENSIONS = (".oggflac",)
    NAME = "Ogg FLAC"
    _File = mutagen.oggflac.OggFLAC


class OggSpeexFile(VCommentFile):
    """Ogg Speex file."""

    EXTENSIONS = (".spx",)
    NAME = "Speex"
    _File = mutagen.oggspeex.OggSpeex


class OggTheoraFile(VCommentFile):
    """Ogg Theora file."""

    EXTENSIONS = (".oggtheora",)
    NAME = "Ogg Theora"
    _File = mutagen.oggtheora.OggTheora

    def _info(self, metadata, file):
        super()._info(metadata, file)
        metadata['~video'] = '1'


class OggVorbisFile(VCommentFile):
    """Ogg Vorbis file."""

    EXTENSIONS = tuple()
    NAME = "Ogg Vorbis"
    _File = mutagen.oggvorbis.OggVorbis


class OggOpusFile(VCommentFile):
    """Ogg Opus file."""

    EXTENSIONS = (".opus",)
    NAME = "Ogg Opus"
    _File = mutagen.oggopus.OggOpus

    @classmethod
    def supports_tag(cls, name):
        if name.startswith('r128_'):
            return True
        return VCommentFile.supports_tag(name)


class _OggFactoryFile(File):
    """Base factory class for generic Ogg files."""

    _FILE_OPTIONS: tuple[type[VCommentFile], ...] = tuple()

    def __new__(cls, filename):
        file_obj = _guess_format(filename, cls._FILE_OPTIONS)
        return file_obj

    @classmethod
    def supports_tag(cls, name):
        return VCommentFile.supports_tag(name)

    @classmethod
    def score(cls, filename, fileobj, header_data) -> int:
        return max(candidate.score(filename, fileobj, header_data) for candidate in cls._FILE_OPTIONS)


class OggAudioFile(_OggFactoryFile):
    """Generic Ogg audio file."""

    EXTENSIONS = (".oga",)
    NAME = "Ogg Audio"
    _FILE_OPTIONS = (OggFLACFile, OggOpusFile, OggSpeexFile, OggVorbisFile)


class OggVideoFile(_OggFactoryFile):
    """Generic Ogg video file."""

    EXTENSIONS = (".ogv",)
    NAME = "Ogg Video"
    _FILE_OPTIONS = (OggTheoraFile,)


class OggContainerFile(_OggFactoryFile):
    """Generic Ogg file."""

    EXTENSIONS = (".ogg", ".ogx")
    NAME = "Ogg"
    _FILE_OPTIONS = (
        OggFLACFile,
        OggOpusFile,
        OggSpeexFile,
        OggTheoraFile,
        OggVorbisFile,
    )


def _guess_format(filename, options):
    return services().format_registry.guess_format(filename, options)
