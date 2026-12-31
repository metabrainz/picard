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


"""Interactive HTML review page for MusicBrainz release/recording seeding."""

from collections.abc import Mapping
from html import escape
from typing import TYPE_CHECKING
from urllib.parse import urlencode
from uuid import UUID

from picard import PICARD_APP_NAME
from picard.browser.auth_responses import (
    COLORS,
    base_css,
    html_lang,
    logo_svg,
)
from picard.i18n import gettext as _
from picard.util.mbserver.submission import build_submission_url


if TYPE_CHECKING:
    from picard.browser.addrelease import SeedingOptions


_PAGE_TEMPLATE = '''<!doctype html>
<html lang="{lang}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<link rel="icon" type="image/svg+xml" href="/favicon.ico">
<title>{page_title}</title>
<style>
{base_css}
body {{
  padding: 1.5rem 1rem 3rem;
}}
.container {{
  max-width: 52rem;
  margin: 0 auto;
}}
header {{
  display: flex;
  align-items: center;
  gap: 0.9rem;
  margin-bottom: 1.25rem;
}}
.logo {{
  width: 44px;
  height: 44px;
  flex-shrink: 0;
}}
h1 {{
  font-size: 1.35rem;
  margin: 0;
  color: {colors.ok};
}}
.subtitle {{
  margin: 0.15rem 0 0;
  color: {colors.hint};
  font-size: 0.9rem;
}}
.panel {{
  background: {colors.surface};
  border: 1px solid {colors.border};
  border-radius: 8px;
  padding: 1.1rem 1.25rem;
  margin-bottom: 1.1rem;
}}
.panel h2 {{
  font-size: 1rem;
  margin: 0 0 0.85rem;
  color: {colors.ok};
}}
.options-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
  gap: 0.85rem 1.1rem;
  align-items: start;
}}
.field label {{
  display: block;
  font-size: 0.85rem;
  font-weight: 600;
  margin-bottom: 0.3rem;
}}
.field select,
.field input[type="text"] {{
  width: 100%;
  padding: 0.4rem 0.55rem;
  border: 1px solid {colors.border_strong};
  border-radius: 5px;
  font-size: 0.9rem;
  background: {colors.surface};
  color: {colors.text};
}}
.field .sub-label {{
  font-weight: 500;
  margin-top: 0.6rem;
}}
.field .hint {{
  display: block;
  margin-top: 0.25rem;
  font-size: 0.78rem;
  color: {colors.hint};
}}
.checkbox-row {{
  display: flex;
  align-items: center;
  gap: 0.45rem;
  font-size: 0.9rem;
  font-weight: 600;
  margin-bottom: 0.85rem;
}}
.options-actions {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.85rem;
  margin-top: 0.95rem;
}}
.secondary-actions {{
  display: flex;
  align-items: center;
  gap: 0.85rem;
}}
.btn-secondary {{
  padding: 0.4rem 0.85rem;
  border: 1px solid {colors.ok};
  border-radius: 5px;
  background: {colors.surface};
  color: {colors.ok};
  font-size: 0.88rem;
  font-weight: 600;
  cursor: pointer;
}}
.btn-secondary:hover {{
  background: {colors.accent_hover_bg};
}}
.reset-link {{
  font-size: 0.86rem;
  color: {colors.hint};
}}
.meta-list {{
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 0.35rem 1rem;
  margin: 0;
  font-size: 0.92rem;
}}
.meta-list dt {{
  font-weight: 600;
  color: {colors.hint};
}}
.meta-list dd {{
  margin: 0;
}}
.artist-chip {{
  display: inline-block;
  padding: 0.05rem 0.4rem;
  border-radius: 4px;
  background: {colors.accent_bg};
  border: 1px solid {colors.accent_border};
}}
.linked-badge {{
  display: inline-block;
  margin-left: 0.2rem;
  padding: 0.02rem 0.3rem;
  border-radius: 3px;
  font-size: 0.72rem;
  font-weight: 600;
  color: {colors.ok};
  background: {colors.badge_bg};
  vertical-align: middle;
  text-decoration: none;
}}
a.linked-badge:hover {{
  background: {colors.accent_border};
}}
.join-phrase {{
  white-space: pre;
  color: {colors.hint};
}}
.medium-heading {{
  font-size: 0.92rem;
  font-weight: 600;
  margin: 1rem 0 0.4rem;
  color: {colors.text};
}}
table.tracks {{
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}}
table.tracks th,
table.tracks td {{
  text-align: left;
  padding: 0.4rem 0.5rem;
  border-bottom: 1px solid {colors.border_subtle};
  vertical-align: top;
}}
table.tracks th {{
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  color: {colors.hint};
}}
table.tracks td.num,
table.tracks td.len {{
  white-space: nowrap;
  color: {colors.hint};
  width: 1%;
}}
table.tracks th.len,
table.tracks td.len {{
  text-align: right;
  font-variant-numeric: tabular-nums;
}}
.page-actions {{
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 1rem;
  margin: 1.4rem 0;
}}
.page-actions .hint {{
  margin: 0;
}}
.submit-btn {{
  padding: 0.6rem 1.3rem;
  border: none;
  border-radius: 6px;
  background: {colors.ok};
  color: {colors.surface};
  font-size: 0.96rem;
  font-weight: 600;
  cursor: pointer;
}}
.submit-btn:hover {{
  background: {colors.ok_hover};
}}
.submit-btn:disabled {{
  opacity: 0.5;
  cursor: not-allowed;
}}
</style>
</head>
<body>
<main class="container">
  <header>
    <span class="logo" role="img" aria-label="MusicBrainz Picard">{logo}</span>
    <div>
      <h1>{title}</h1>
      <p class="subtitle">{subtitle}</p>
    </div>
  </header>

  <section class="panel">
    <h2>{preview_heading}</h2>
    {preview_html}
  </section>

  <div class="page-actions">
    <noscript><span class="hint">{noscript_hint}</span></noscript>
    <span id="dirty_hint" class="hint" hidden>{dirty_hint}</span>
    <button type="submit" id="submit_btn" form="mb-submit-form" class="submit-btn" autocomplete="off">{submit_label}</button>
  </div>

  <form id="seeding-options-form" action="/add" method="get" autocomplete="off">
    <input type="hidden" name="token" value="{token}">
    <section class="panel">
      <h2>{options_heading}</h2>
      <label class="checkbox-row">
        <input type="hidden" name="split_artists" value="0">
        <input type="checkbox" id="split_artists" name="split_artists" value="1"{split_checked} onchange="this.form.submit()">
        {split_artists_label}
      </label>
      <div class="options-grid">
        <div class="field">
          <label for="artist_tag">{artist_tag_label}</label>
          <select id="artist_tag" name="artist_tag" onchange="this.form.submit()">
            {artist_tag_options}
          </select>
        </div>
        {date_tag_field}
        <div class="field">
          <label for="join_mode">{join_mode_label}</label>
          <select id="join_mode" name="join_mode">
            {join_mode_options}
          </select>
          <label class="sub-label" for="join_phrase">{join_phrase_label}</label>
          <input type="text" id="join_phrase" name="join_phrase" value="{join_phrase_value}" placeholder="{join_phrase_placeholder}">
          <noscript><span id="join_phrase_hint" class="hint">{join_phrase_hint}</span></noscript>
        </div>
      </div>
      <div class="options-actions">
        <div class="secondary-actions">
          <button type="submit" class="btn-secondary">{update_label}</button>
          <a class="reset-link" href="{reset_url}">{reset_label}</a>
        </div>
      </div>
    </section>
  </form>

  <form id="mb-submit-form" action="{submit_action}" method="{submit_method}">
    {submit_fields}
  </form>
</main>
<script>
(function () {{
  var optionsForm = document.getElementById('seeding-options-form');
  var submitBtn = document.getElementById('submit_btn');
  var dirtyHint = document.getElementById('dirty_hint');
  var joinMode = document.getElementById('join_mode');
  var joinInput = document.getElementById('join_phrase');
  // The submission is built from the options of the last rendering, so it must
  // not be possible to submit after changing a control until the page is updated.
  var markDirty = function () {{
    submitBtn.disabled = true;
    dirtyHint.hidden = false;
  }};
  optionsForm.addEventListener('input', markDirty);
  optionsForm.addEventListener('change', markDirty);
  if (joinInput) {{
    joinInput.addEventListener('change', function () {{
      optionsForm.submit();
    }});
  }}
  if (joinMode && joinInput) {{
    var sync = function () {{
      joinInput.disabled = joinMode.value !== 'custom';
    }};
    sync();
    joinMode.addEventListener('change', function () {{
      sync();
      if (joinMode.value === 'custom') {{
        joinInput.focus();
      }} else {{
        joinMode.form.submit();
      }}
    }});
  }}
}})();
</script>
</body>
</html>
'''


_HIDDEN_INPUT_TEMPLATE = '<input type="hidden" name="{name}" value="{value}">'


def _render_hidden_fields(data: Mapping[str, str]) -> str:
    return ''.join(
        _HIDDEN_INPUT_TEMPLATE.format(name=escape(name), value=escape(value)) for name, value in data.items()
    )


def _render_select_options(choices: list[tuple[str, str]], selected: str) -> str:
    parts = []
    for value, label in choices:
        sel = ' selected' if value == selected else ''
        parts.append(f'<option value="{escape(value)}"{sel}>{escape(label)}</option>')
    return ''.join(parts)


def _format_mbid_badge(mbid: str) -> str:
    """Return a badge linking to the artist page on the MusicBrainz server, if the MBID is valid."""
    label = escape(_("MBID"))
    try:
        mbid = str(UUID(mbid))
    except ValueError:
        return f'<span class="linked-badge" title="{escape(mbid)}">{label}</span>'
    url = build_submission_url(f'/artist/{mbid}')
    aria_label = escape(_("MBID: open artist page"))
    return (
        f'<a class="linked-badge" href="{escape(url)}" title="{mbid}" aria-label="{aria_label}" '
        f'target="_blank" rel="noopener noreferrer">{label}</a>'
    )


def _format_artist_credit(data: Mapping[str, str], prefix: str, single_mbid: str = '') -> str:
    parts = []
    i = 0
    while f'{prefix}.names.{i}.name' in data:
        name = data[f'{prefix}.names.{i}.name']
        mbid = data.get(f'{prefix}.names.{i}.mbid', '')
        if not mbid and i == 0 and single_mbid and f'{prefix}.names.1.name' not in data:
            mbid = single_mbid
        if name:
            parts.append(f'<span class="artist-chip">{escape(name)}</span>')
            if mbid:
                parts.append(_format_mbid_badge(mbid))
        join_phrase = data.get(f'{prefix}.names.{i}.join_phrase', '')
        if join_phrase:
            parts.append(f'<span class="join-phrase">{escape(join_phrase)}</span>')
        i += 1
    return ''.join(parts) or escape(_("(empty)"))


def _format_release_date(data: Mapping[str, str]) -> str:
    year = data.get('events.0.date.year', '')
    month = data.get('events.0.date.month', '')
    day = data.get('events.0.date.day', '')
    parts = []
    if year:
        parts.append(year)
        if month:
            parts.append(month.zfill(2))
            if day:
                parts.append(day.zfill(2))
    date_str = '-'.join(parts)
    country = data.get('events.0.country', '')
    if date_str and country:
        return f'{date_str} ({country})'
    return date_str or country


def _format_labels(data: Mapping[str, str]) -> str:
    items = []
    i = 0
    while f'labels.{i}.name' in data or f'labels.{i}.catalog_number' in data:
        label = data.get(f'labels.{i}.name', '')
        catno = data.get(f'labels.{i}.catalog_number', '')
        if label and catno:
            items.append(f'{label} ({catno})')
        elif label or catno:
            items.append(label or catno)
        i += 1
    return ', '.join(items)


def _format_clock(total_seconds: int, fraction: str = '') -> str:
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{seconds:02d}{fraction}'
    return f'{minutes}:{seconds:02d}{fraction}'


def _format_track_length(length_str: str) -> tuple[str, str]:
    """Return the track length as displayed by MusicBrainz, and a precise tooltip.

    Like MusicBrainz, lengths under one second are shown in milliseconds and
    others are rounded half up to the nearest second (Python's round() would
    round halves to even). The tooltip has millisecond precision and is empty
    when it would not add information.
    """
    if not length_str.isdigit():
        return '', ''
    ms = int(length_str)
    if ms <= 0:
        return '', ''
    if ms < 1000:
        return f'{ms} ms', ''
    display = _format_clock((ms + 500) // 1000)
    if ms % 1000:
        return display, _format_clock(ms // 1000, f'.{ms % 1000:03d}')
    return display, ''


def _render_meta_rows(rows: list[tuple[str, str, bool]]) -> str:
    html_rows = []
    for label, value, is_raw_html in rows:
        if not value:
            continue
        rendered = value if is_raw_html else escape(value)
        html_rows.append(f'<dt>{escape(label)}</dt><dd>{rendered}</dd>')
    return f'<dl class="meta-list">{"".join(html_rows)}</dl>'


def _render_release_preview(data: Mapping[str, str]) -> str:
    meta_rows = [
        (_("Title"), data.get('name', ''), False),
        (_("Artist"), _format_artist_credit(data, 'artist_credit'), True),
        (_("Release date"), _format_release_date(data), False),
        (_("Language"), data.get('language', ''), False),
        (_("Barcode"), data.get('barcode', ''), False),
        (_("Label"), _format_labels(data), False),
    ]
    parts = [_render_meta_rows(meta_rows)]

    disc = 0
    while f'mediums.{disc}.track.0.name' in data:
        disc_name = data.get(f'mediums.{disc}.name', '')
        disc_format = data.get(f'mediums.{disc}.format', '')
        heading = _("Medium %d") % (disc + 1)
        extras = [item for item in (disc_format, disc_name) if item]
        if extras:
            heading = f'{heading} — {" · ".join(extras)}'
        parts.append(f'<div class="medium-heading">{escape(heading)}</div>')

        track_rows = []
        track = 0
        while f'mediums.{disc}.track.{track}.name' in data:
            prefix = f'mediums.{disc}.track.{track}'
            number = data.get(f'{prefix}.number', '')
            title = data.get(f'{prefix}.name', '')
            artist_html = _format_artist_credit(data, f'{prefix}.artist_credit')
            length, length_precise = _format_track_length(data.get(f'{prefix}.length', ''))
            length_title = f' title="{escape(length_precise)}"' if length_precise else ''
            track_rows.append(
                f'<tr><td class="num">{escape(number)}</td>'
                f'<td>{escape(title)}</td>'
                f'<td>{artist_html}</td>'
                f'<td class="len"{length_title}>{escape(length)}</td></tr>'
            )
            track += 1

        parts.append(
            '<table class="tracks">'
            f'<thead><tr><th>{escape(_("#"))}</th><th>{escape(_("Title"))}</th>'
            f'<th>{escape(_("Artist"))}</th><th class="len">{escape(_("Length"))}</th></tr></thead>'
            f'<tbody>{"".join(track_rows)}</tbody></table>'
        )
        disc += 1

    return ''.join(parts)


def _render_recording_preview(data: Mapping[str, str]) -> str:
    meta_rows = [
        (_("Title"), data.get('edit-recording.name', ''), False),
        (
            _("Artist"),
            _format_artist_credit(data, 'edit-recording.artist_credit', single_mbid=data.get('artist', '')),
            True,
        ),
        (_("Length"), data.get('edit-recording.length', ''), False),
    ]
    return _render_meta_rows(meta_rows)


def render_review_page(
    *,
    title: str,
    form_data: Mapping[str, str],
    token: str,
    options: 'SeedingOptions',
    is_release: bool,
    submit_action: str,
    submit_method: str,
) -> str:
    """Render the interactive review page for seeding metadata to MusicBrainz."""
    artist_tag_choices = [
        ('auto', _("Auto")),
        ('artists', _("Plural (%s / %s)") % ('artists', 'albumartists')),
        ('artist', _("Singular (%s / %s)") % ('artist', 'albumartist')),
    ]
    join_mode_choices = [
        ('credit', _("From the artist credit")),
        ('custom', _("Custom")),
    ]
    date_tag_field = ''
    reset_params = {
        'token': token,
        'split_artists': '1',
        'artist_tag': 'auto',
        'join_mode': 'credit',
    }
    if is_release:
        date_tag_choices = [
            ('auto', _("Auto (%s, then %s)") % ('releasedate', 'date')),
            ('releasedate', _("%s only") % 'releasedate'),
            ('date', _("%s only") % 'date'),
        ]
        date_tag_field = (
            '<div class="field">'
            f'<label for="date_tag">{escape(_("Date tag"))}</label>'
            '<select id="date_tag" name="date_tag" onchange="this.form.submit()">'
            f'{_render_select_options(date_tag_choices, options.date_tag)}'
            '</select>'
            '</div>'
        )
        reset_params['date_tag'] = 'auto'
    reset_query = urlencode(reset_params)

    join_mode = 'custom' if options.join_phrase is not None else 'credit'
    preview_html = _render_release_preview(form_data) if is_release else _render_recording_preview(form_data)
    submit_label = _("Open release editor on MusicBrainz") if is_release else _("Open recording editor on MusicBrainz")

    return _PAGE_TEMPLATE.format(
        lang=escape(html_lang()),
        base_css=base_css(),
        page_title=escape(f'{title} — {PICARD_APP_NAME}'),
        colors=COLORS,
        logo=logo_svg(),
        title=escape(title),
        subtitle=escape(_("Review seeding options before submitting to MusicBrainz.")),
        options_heading=escape(_("Seeding options")),
        token=escape(token),
        split_checked=' checked' if options.split_artists else '',
        split_artists_label=escape(_("Split multiple artists")),
        artist_tag_label=escape(_("Artist source tag")),
        artist_tag_options=_render_select_options(artist_tag_choices, options.artist_tag),
        join_mode_label=escape(_("Join phrase mode")),
        join_mode_options=_render_select_options(join_mode_choices, join_mode),
        join_phrase_label=escape(_("Custom join phrase")),
        join_phrase_value=escape(options.join_phrase or ''),
        join_phrase_placeholder=escape(_("e.g. ' & ' or empty")),
        join_phrase_hint=escape(_("Used only when Custom is selected.")),
        date_tag_field=date_tag_field,
        update_label=escape(_("Update preview")),
        dirty_hint=escape(_("Options changed. Update the preview before submitting.")),
        noscript_hint=escape(_("After changing the options, click Update preview before submitting.")),
        reset_url=escape(f'/add?{reset_query}'),
        reset_label=escape(_("Reset defaults")),
        submit_label=escape(submit_label),
        preview_heading=escape(_("Preview")),
        preview_html=preview_html,
        submit_action=escape(submit_action),
        submit_method=escape(submit_method),
        submit_fields=_render_hidden_fields(form_data),
    )
