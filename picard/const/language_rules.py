# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Jatin Sharma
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


import re

# Import directly from picard.i18n.gettext to avoid circular imports when picard.const initializes.
from picard.i18n.gettext import (
    N_,
    gettext_constants_for_languages,
    register_constants_reset_callback,
)


DEFAULT_PREFIXES = ('A', 'The')

_COMMA_SPLIT_RE = re.compile(r'[,،、，]')

# TRANSLATORS: Comma-separated leading prefixes (such as articles: "A, An, The")
# stripped or swapped by $swapprefix_lang and $delprefix_lang for your language.
# Separate items with ASCII commas (","). Include both straight (') and
# typographic (’) apostrophe variants where relevant (for example:
# "L', L’, La, Le, Les, Un, Une"). Leave empty/untranslated to use built-in
# defaults if available.
SCRIPT_PREFIXES_KEY = N_('script_language_rules.prefixes')

# TRANSLATORS: Comma-separated minor words (articles, short prepositions,
# conjunctions) kept lowercase when not first or last in a title by $title_lang
# for your language. Separate items with ASCII commas (",", for example:
# "a, an, and, as, at, by, for, in, of, on, or, the"). Leave empty/untranslated
# to use built-in defaults if available.
SCRIPT_TITLECASE_LOWERCASE_KEY = N_('script_language_rules.titlecase_lowercase_words')

# Map ISO 639-1 / UI locale prefixes to ISO 639-3 codes.
LOCALE_TO_ISO_639_3: dict[str, str] = {
    'af': 'afr',
    'ar': 'ara',
    'ast': 'ast',
    'bg': 'bul',
    'ca': 'cat',
    'cs': 'ces',
    'cy': 'cym',
    'da': 'dan',
    'de': 'deu',
    'el': 'ell',
    'en': 'eng',
    'eo': 'epo',
    'es': 'spa',
    'et': 'est',
    'fa': 'fas',
    'fi': 'fin',
    'fo': 'fao',
    'fr': 'fra',
    'fy': 'fry',
    'gl': 'glg',
    'he': 'heb',
    'hi': 'hin',
    'hr': 'hrv',
    'hu': 'hun',
    'id': 'ind',
    'is': 'isl',
    'it': 'ita',
    'ja': 'jpn',
    'ka': 'kat',
    'ko': 'kor',
    'lt': 'lit',
    'mr': 'mar',
    'ms': 'msa',
    'nb': 'nob',
    'ne': 'nep',
    'nl': 'nld',
    'nn': 'nno',
    'no': 'nor',
    'oc': 'oci',
    'pl': 'pol',
    'pt': 'por',
    'ro': 'ron',
    'ru': 'rus',
    'sk': 'slk',
    'sl': 'slv',
    'sq': 'sqi',
    'sr': 'srp',
    'sv': 'swe',
    'te': 'tel',
    'tr': 'tur',
    'uk': 'ukr',
    'vi': 'vie',
    'zh': 'zho',
}

# Map ISO 639-3 codes to picard-constants catalog locale fallback candidates.
ISO_639_3_TO_LOCALES: dict[str, tuple[str, ...]] = {
    'afr': ('af',),
    'ara': ('ar',),
    'ast': ('ast',),
    'bul': ('bg',),
    'cat': ('ca',),
    'ces': ('cs',),
    'cym': ('cy',),
    'dan': ('da',),
    'deu': ('de',),
    'ell': ('el',),
    'epo': ('eo',),
    'est': ('et',),
    'fao': ('fo',),
    'fas': ('fa',),
    'fin': ('fi',),
    'fra': ('fr', 'fr_CA'),
    'fry': ('fy',),
    'glg': ('gl',),
    'heb': ('he',),
    'hin': ('hi',),
    'hrv': ('hr',),
    'hun': ('hu',),
    'ind': ('id',),
    'isl': ('is',),
    'ita': ('it',),
    'jpn': ('ja',),
    'kat': ('ka',),
    'kor': ('ko',),
    'lit': ('lt',),
    'mar': ('mr',),
    'msa': ('ms', 'ms_MY'),
    'nep': ('ne',),
    'nld': ('nl',),
    'nno': ('nn',),
    'nob': ('nb_NO', 'nb'),
    'nor': ('no', 'nb_NO', 'nb'),
    'oci': ('oc',),
    'pol': ('pl',),
    'por': ('pt', 'pt_BR'),
    'ron': ('ro',),
    'rus': ('ru',),
    'slk': ('sk',),
    'slv': ('sl',),
    'spa': ('es',),
    'sqi': ('sq',),
    'srp': ('sr',),
    'swe': ('sv',),
    'tel': ('te',),
    'tur': ('tr',),
    'ukr': ('uk',),
    'vie': ('vi',),
    'zho': ('zh_Hans', 'zh_CN', 'zh_Hant', 'zh_TW', 'zh'),
}

# Leading articles per ISO 639-3 language code for $swapprefix_lang / $delprefix_lang.
LANGUAGE_PREFIXES: dict[str, tuple[str, ...]] = {
    'afr': ("'n", "’n", 'Die'),
    'cat': ("L'", "L’", 'El', 'Els', 'La', 'Les', 'Un', 'Una', 'Unes', 'Uns'),
    'dan': ('De', 'Den', 'Det', 'En', 'Et'),
    'deu': ('Das', 'Der', 'Die', 'Ein', 'Eine'),
    'ell': ('Η', 'Ο', 'Οι', 'Τα', 'Την', 'Τις', 'Το', 'Τον', 'Τους'),
    'eng': ('A', 'An', 'The'),
    'fra': ("L'", "L’", 'La', 'Le', 'Les', 'Un', 'Une'),
    'glg': ('A', 'As', 'O', 'Os', 'Un', 'Unha', 'Unhas', 'Uns'),
    'hun': ('A', 'Az', 'Egy'),
    'ita': ("L'", "L’", 'Gli', 'I', 'Il', 'La', 'Le', 'Lo', 'Un', "Un'", "Un’", 'Una', 'Uno'),
    'nld': ('De', 'Een', 'Het'),
    'nno': ('Dei', 'Den', 'Det', 'Ei', 'Ein', 'Eit'),
    'nob': ('De', 'Den', 'Det', 'Ei', 'En', 'Et'),
    'nor': ('De', 'Den', 'Det', 'Ei', 'En', 'Et'),
    'por': ('A', 'As', 'O', 'Os', 'Um', 'Uma', 'Umas', 'Uns'),
    'spa': ('El', 'La', 'Las', 'Los', 'Un', 'Una', 'Unas', 'Unos'),
    'swe': ('De', 'Den', 'Det', 'En', 'Ett'),
}

# Minor words kept lowercase (when not first or last word) in title case per ISO 639-3 code.
TITLECASE_LOWERCASE_WORDS: dict[str, frozenset[str]] = {
    'afr': frozenset(
        {'aan', 'by', 'die', 'en', 'in', 'met', 'na', 'of', 'om', 'op', 'oor', 'te', 'tot', 'uit', 'van', 'vir'}
    ),
    'cat': frozenset(
        {
            'a',
            'al',
            'amb',
            'de',
            'del',
            'dels',
            'el',
            'els',
            'en',
            'i',
            'la',
            'les',
            'o',
            'per',
            'un',
            'una',
            'unes',
            'uns',
        }
    ),
    'dan': frozenset({'af', 'at', 'de', 'den', 'det', 'en', 'et', 'for', 'fra', 'i', 'med', 'og', 'om', 'på', 'til'}),
    'deu': frozenset(
        {
            'am',
            'an',
            'auf',
            'aus',
            'bei',
            'das',
            'dem',
            'den',
            'der',
            'des',
            'die',
            'ein',
            'eine',
            'einem',
            'einen',
            'einer',
            'eines',
            'für',
            'im',
            'in',
            'mit',
            'nach',
            'oder',
            'über',
            'um',
            'und',
            'vom',
            'von',
            'vor',
            'zu',
            'zum',
            'zur',
        }
    ),
    'eng': frozenset(
        {
            'a',
            'an',
            'and',
            'as',
            'at',
            'but',
            'by',
            'cum',
            'for',
            'in',
            'mid',
            'nor',
            'of',
            'off',
            'on',
            'or',
            'per',
            'qua',
            're',
            'the',
            'to',
            'up',
            'via',
        }
    ),
    'fra': frozenset(
        {
            'à',
            'au',
            'aux',
            'avec',
            'dans',
            'de',
            'des',
            'du',
            'en',
            'et',
            'la',
            'le',
            'les',
            'ou',
            'par',
            'pour',
            'sur',
            'un',
            'une',
        }
    ),
    'glg': frozenset(
        {
            'a',
            'ao',
            'as',
            'con',
            'da',
            'das',
            'de',
            'do',
            'dos',
            'e',
            'en',
            'na',
            'no',
            'o',
            'os',
            'ou',
            'para',
            'por',
            'un',
            'unha',
            'unhas',
            'uns',
        }
    ),
    'hun': frozenset({'a', 'az', 'és', 'is', 'vagy'}),
    'ita': frozenset(
        {
            'a',
            'ad',
            'agli',
            'ai',
            'al',
            'alla',
            'alle',
            'allo',
            'coi',
            'col',
            'con',
            'da',
            'dagli',
            'dai',
            'dal',
            'dalla',
            'dalle',
            'dallo',
            'degli',
            'dei',
            'del',
            'della',
            'delle',
            'dello',
            'di',
            'e',
            'ed',
            'fra',
            'gli',
            'i',
            'il',
            'in',
            'la',
            'le',
            'lo',
            'ma',
            'negli',
            'nei',
            'nel',
            'nella',
            'nelle',
            'nello',
            'o',
            'per',
            'su',
            'sugli',
            'sui',
            'sul',
            'sulla',
            'sulle',
            'sullo',
            'tra',
            'un',
            'una',
            'uno',
        }
    ),
    'nld': frozenset(
        {
            'aan',
            'bij',
            'de',
            'en',
            'een',
            'het',
            'in',
            'met',
            'naar',
            'of',
            'om',
            'op',
            'over',
            'te',
            'tot',
            'uit',
            'van',
            'voor',
        }
    ),
    'nno': frozenset(
        {'av', 'dei', 'den', 'det', 'ei', 'ein', 'eit', 'for', 'frå', 'i', 'med', 'og', 'om', 'på', 'til'}
    ),
    'nob': frozenset({'av', 'de', 'den', 'det', 'ei', 'en', 'et', 'for', 'fra', 'i', 'med', 'og', 'om', 'på', 'til'}),
    'nor': frozenset({'av', 'de', 'den', 'det', 'ei', 'en', 'et', 'for', 'fra', 'i', 'med', 'og', 'om', 'på', 'til'}),
    'por': frozenset(
        {
            'a',
            'ao',
            'aos',
            'as',
            'com',
            'da',
            'das',
            'de',
            'do',
            'dos',
            'e',
            'em',
            'na',
            'nas',
            'no',
            'nos',
            'o',
            'os',
            'ou',
            'para',
            'por',
            'um',
            'uma',
            'umas',
            'uns',
        }
    ),
    'spa': frozenset(
        {
            'a',
            'al',
            'con',
            'de',
            'del',
            'e',
            'el',
            'en',
            'la',
            'las',
            'los',
            'o',
            'para',
            'por',
            'sin',
            'sobre',
            'u',
            'un',
            'una',
            'unas',
            'unos',
            'y',
        }
    ),
    'swe': frozenset({'av', 'de', 'den', 'det', 'en', 'ett', 'för', 'från', 'i', 'med', 'och', 'om', 'på', 'till'}),
}


def _parse_comma_separated(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in _COMMA_SPLIT_RE.split(value) if item.strip())


_logged_invalid_translations: set[tuple[str, str, str]] = set()


def _translated_items(code: str, key: str) -> tuple[str, ...] | None:
    locales = ISO_639_3_TO_LOCALES.get(code)
    if not locales:
        return None
    translated = gettext_constants_for_languages(key, locales)
    if translated == key:
        return None
    items = _parse_comma_separated(translated)
    if not items:
        log_key = (code, key, translated)
        if log_key not in _logged_invalid_translations:
            _logged_invalid_translations.add(log_key)
            # Lazy import to avoid circular dependency (picard.log imports picard.const).
            from picard import log

            log.debug(
                'Ignoring empty or invalid translation for %r (language=%r, locales=%r): %r; falling back to defaults',
                key,
                code,
                locales,
                translated,
            )
        return None
    return items


def get_language_prefixes(code: str) -> tuple[str, ...]:
    """Return leading prefixes for ISO 639-3 ``code`` from translations or built-in defaults."""
    items = _translated_items(code, SCRIPT_PREFIXES_KEY)
    if items is not None:
        return items
    return LANGUAGE_PREFIXES.get(code, ())


def get_titlecase_lowercase_words(code: str) -> frozenset[str]:
    """Return minor lowercase words for ISO 639-3 ``code`` from translations or built-in defaults."""
    items = _translated_items(code, SCRIPT_TITLECASE_LOWERCASE_KEY)
    if items is not None:
        return frozenset(word.lower() for word in items)
    return TITLECASE_LOWERCASE_WORDS.get(code, frozenset())


_supported_prefix_languages: tuple[str, ...] | None = None
_supported_titlecase_languages: tuple[str, ...] | None = None


def _clear_supported_languages_cache() -> None:
    global _supported_prefix_languages, _supported_titlecase_languages
    _supported_prefix_languages = None
    _supported_titlecase_languages = None


register_constants_reset_callback(_clear_supported_languages_cache)


def get_supported_prefix_languages() -> tuple[str, ...]:
    """Return ISO 639-3 codes that define at least one prefix."""
    global _supported_prefix_languages
    if _supported_prefix_languages is None:
        candidates = dict.fromkeys((*LANGUAGE_PREFIXES, *ISO_639_3_TO_LOCALES))
        _supported_prefix_languages = tuple(code for code in candidates if get_language_prefixes(code))
    return _supported_prefix_languages


def get_supported_titlecase_languages() -> tuple[str, ...]:
    """Return ISO 639-3 codes that define at least one lowercase minor word."""
    global _supported_titlecase_languages
    if _supported_titlecase_languages is None:
        candidates = dict.fromkeys((*TITLECASE_LOWERCASE_WORDS, *ISO_639_3_TO_LOCALES))
        _supported_titlecase_languages = tuple(code for code in candidates if get_titlecase_lowercase_words(code))
    return _supported_titlecase_languages
