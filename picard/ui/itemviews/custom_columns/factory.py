# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 The MusicBrainz Team
# Copyright (C) 2026 Bob Swift
# Copyright (C) 2026 Laurent Monin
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


"""Factory helpers to create common custom column types."""

from collections.abc import Callable

from PyQt6 import QtCore

from picard.item import Item
from picard.script import ScriptParser

from picard.ui.columns import (
    ColumnAlign,
    ColumnGroup,
    ColumnSortType,
)
from picard.ui.itemviews.custom_columns.column import (
    CustomColumn,
    DelegateColumn,
    IconColumn,
)
from picard.ui.itemviews.custom_columns.protocols import (
    ColumnValueProvider,
    DelegateProvider,
    HeaderIconProvider,
    SortKeyProvider,
)
from picard.ui.itemviews.custom_columns.providers import (
    CallableProvider,
    FieldReferenceProvider,
    TransformProvider,
)
from picard.ui.itemviews.custom_columns.script_provider import ChainedValueProvider
from picard.ui.itemviews.custom_columns.sorting_adapters import (
    MetadataDurationSortAdapter,
    NumericSortAdapter,
    TitleSortAdapter,
)


def _infer_sort_type(provider: ColumnValueProvider, sort_type: ColumnSortType | None) -> ColumnSortType:
    """Infer column sort type from provider capability.

    Parameters
    ----------
    provider
        The value provider.
    sort_type
        Explicit sort type or None to infer.

    Returns
    -------
    ColumnSortType
        The resolved sort type.
    """
    if sort_type is not None:
        return sort_type
    if isinstance(provider, SortKeyProvider):
        return ColumnSortType.SORTKEY
    return ColumnSortType.TEXT


def _create_custom_column(
    title: str,
    key: str,
    provider: ColumnValueProvider,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    sort_type: ColumnSortType | None = None,
    status_icon: bool = False,
    is_default: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create `CustomColumn`.

    Parameters
    ----------
    title, key, provider, width, align, always_visible, sort_type
        See `CustomColumn` for details.

    Returns
    -------
    CustomColumn
        The configured column.
    """
    inferred_sort_type = _infer_sort_type(provider, sort_type)
    # If explicitly requested SORTKEY but provider cannot supply a sort_key,
    # downgrade to TEXT to avoid invalid configuration
    if inferred_sort_type == ColumnSortType.SORTKEY and not isinstance(provider, SortKeyProvider):
        inferred_sort_type = ColumnSortType.TEXT
    column = CustomColumn(
        title,
        key,
        provider,
        width=width,
        align=align,
        sort_type=inferred_sort_type,
        always_visible=always_visible,
        status_icon=status_icon,
        column_group=column_group,
    )
    column.is_default = is_default
    return column


def make_field_column(
    title: str,
    key: str,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    sort_type: ColumnSortType = ColumnSortType.TEXT,
    status_icon: bool = False,
    is_default: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create a column that displays a field via ``obj.column(key)``.

    Parameters
    ----------
    title : str
        Display title of the column.
    key : str
        Internal key used to identify the column and field source.
    width : int | None, optional
        Fixed width in pixels. If ``None``, uses default behavior.
    align : ColumnAlign, default ``ColumnAlign.LEFT``
        Text alignment for the cell contents.
    always_visible : bool, default ``False``
        If ``True``, hides the column visibility toggle in the UI.
    sort_type : ColumnSortType, default ``ColumnSortType.TEXT``
        Sorting behavior for the column.
    status_icon : bool, default ``False``
        If ``True``, marks this as the single status icon column.
    is_default : bool, default ``False``
        If ``True``, marks this column as visible by default.

    Returns
    -------
    CustomColumn
        The configured field column.
    """
    provider = FieldReferenceProvider(key)
    return _create_custom_column(
        title,
        key,
        provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=sort_type,
        status_icon=status_icon,
        is_default=is_default,
        column_group=column_group,
    )


def make_numeric_field_column(
    title: str,
    key: str,
    parser: Callable[[str], float] | None = None,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    status_icon: bool = False,
    is_default: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create a field column with numeric sorting support.

    Parameters
    ----------
    title : str
        Display title of the column.
    key : str
        Internal key used to identify the column and field source.
    parser : Callable[[str], float] | None, optional
        Function to parse the field value to a numeric value for sorting.
        If ``None``, uses the default ``float()`` parser.
    width : int | None, optional
        Fixed width in pixels. If ``None``, uses default behavior.
    align : ColumnAlign, default ``ColumnAlign.LEFT``
        Text alignment for the cell contents.
    always_visible : bool, default ``False``
        If ``True``, hides the column visibility toggle in the UI.
    status_icon : bool, default ``False``
        If ``True``, marks this as the single status icon column.
    is_default : bool, default ``False``
        If ``True``, marks this column as visible by default.

    Returns
    -------
    CustomColumn
        The configured numeric field column with proper sorting.
    """
    base_provider = FieldReferenceProvider(key)
    numeric_provider = NumericSortAdapter(base_provider, parser=parser)
    return _create_custom_column(
        title,
        key,
        numeric_provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=ColumnSortType.SORTKEY,
        status_icon=status_icon,
        is_default=is_default,
        column_group=column_group,
    )


def make_title_field_column(
    title: str,
    key: str,
    *,
    width: int | None = None,
    always_visible: bool = False,
    status_icon: bool = False,
    is_default: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create a field column sorted on the title, ignoring counters after it.

    Parameters
    ----------
    title : str
        Display title of the column.
    key : str
        Internal key used to identify the column and field source.
    width : int | None, optional
        Fixed width in pixels. If ``None``, uses default behavior.
    always_visible : bool, default ``False``
        If ``True``, hides the column visibility toggle in the UI.
    status_icon : bool, default ``False``
        If ``True``, marks this as the single status icon column.
    is_default : bool, default ``False``
        If ``True``, marks this column as visible by default.

    Returns
    -------
    CustomColumn
        The configured field column with title sorting.
    """
    title_provider = TitleSortAdapter(FieldReferenceProvider(key))
    return _create_custom_column(
        title,
        key,
        title_provider,
        width=width,
        always_visible=always_visible,
        sort_type=ColumnSortType.SORTKEY,
        status_icon=status_icon,
        is_default=is_default,
        column_group=column_group,
    )


def make_duration_field_column(
    title: str,
    key: str,
    *,
    width: int | None = None,
    is_default: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create a field column for metadata length sorting.

    Parameters
    ----------
    title : str
        Display title of the column.
    key : str
        Internal key used to identify the column and field source.
    width : int | None, optional
        Fixed width in pixels. If ``None``, uses default behavior.
    is_default : bool, default ``False``
        If ``True``, marks this column as visible by default.

    Returns
    -------
    CustomColumn
        The configured duration field column with proper sorting.
    """
    base_provider = FieldReferenceProvider(key)
    numeric_provider = MetadataDurationSortAdapter(base_provider)
    return _create_custom_column(
        title,
        key,
        numeric_provider,
        width=width,
        align=ColumnAlign.RIGHT,
        sort_type=ColumnSortType.SORTKEY,
        is_default=is_default,
        column_group=column_group,
    )


def make_script_column(
    title: str,
    key: str,
    script: str,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    max_runtime_ms: int | None = None,
    cache_size: int | None = None,
    parser: ScriptParser | None = None,
    parser_factory: Callable[[], ScriptParser] | None = None,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create column whose value is computed by a script.

    Parameters
    ----------
    title, key, script, width, align, always_visible, max_runtime_ms, cache_size
        Column and provider configuration.

    Returns
    -------
    CustomColumn
        The script-backed column.
    """
    provider = ChainedValueProvider(
        script,
        max_runtime_ms=max_runtime_ms,
        cache_size=cache_size,
        parser=parser,
        parser_factory=parser_factory,
    )
    return _create_custom_column(
        title,
        key,
        provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=ColumnSortType.TEXT,
        column_group=column_group,
    )


def make_callable_column(
    title: str,
    key: str,
    func: Callable[[Item], str],
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    sort_type: ColumnSortType | None = None,
    status_icon: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create column backed by a Python callable.

    Parameters
    ----------
    title, key, func, width, align, always_visible, sort_type
        Column and provider configuration.

    Returns
    -------
    CustomColumn
        The callable-backed column.
    """
    provider = CallableProvider(func)
    return _create_custom_column(
        title,
        key,
        provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=sort_type,
        status_icon=status_icon,
        column_group=column_group,
    )


def make_transformed_column(
    title: str,
    key: str,
    base: ColumnValueProvider | None = None,
    *,
    transform: Callable[[str], str] = lambda s: s,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create column from a base provider transformed by a function.

    Parameters
    ----------
    title, key, base, transform, width, align, always_visible
        Column and provider configuration.

    Returns
    -------
    CustomColumn
        The transformed column.
    """
    base_provider = base or FieldReferenceProvider(key)
    provider = TransformProvider(base_provider, transform)
    return _create_custom_column(
        title,
        key,
        provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=ColumnSortType.TEXT,
        column_group=column_group,
    )


def make_provider_column(
    title: str,
    key: str,
    provider: ColumnValueProvider,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    sort_type: ColumnSortType | None = None,
    column_group: ColumnGroup | None = None,
) -> CustomColumn:
    """Create column backed directly by a provider with sort inference.

    Parameters
    ----------
    title, key, provider, width, align, always_visible, sort_type
        Column configuration. If ``sort_type`` is ``None`` it will be
        inferred from the provider's capabilities (``SORTKEY`` if the
        provider implements a ``sort_key`` method, otherwise ``TEXT``).

    Returns
    -------
    CustomColumn
        The provider-backed column.
    """
    return _create_custom_column(
        title,
        key,
        provider,
        width=width,
        align=align,
        always_visible=always_visible,
        sort_type=sort_type,
        column_group=column_group,
    )


def make_delegate_column(
    title: str,
    key: str,
    provider: DelegateProvider,
    *,
    width: int | None = None,
    align: ColumnAlign = ColumnAlign.LEFT,
    always_visible: bool = False,
    sort_type: ColumnSortType | None = None,
    size: QtCore.QSize | None = None,
    sort_provider: SortKeyProvider | None = None,
    column_group: ColumnGroup | None = None,
) -> DelegateColumn:
    """Create column that uses a delegate for custom rendering.

    Parameters
    ----------
    title, key, provider, width, align, always_visible, sort_type
        Column configuration.

    Returns
    -------
    DelegateColumn
        The delegate column.
    """
    resolved_sort_type = sort_type or ColumnSortType.TEXT
    return DelegateColumn(
        title,
        key,
        provider,
        width=width,
        align=align,
        sort_type=resolved_sort_type,
        always_visible=always_visible,
        size=size,
        sort_provider=sort_provider,
        column_group=column_group,
    )


def make_icon_header_column(
    title: str,
    key: str,
    provider: HeaderIconProvider,
    *,
    icon_width: int,
    icon_height: int,
    border: int = 0,
    column_group: ColumnGroup | None = None,
) -> IconColumn:
    """Create an icon header column from a header icon provider.

    Parameters
    ----------
    title, key
        Column configuration.
    provider
        Object implementing `HeaderIconProvider`.
    icon_width, icon_height, border
        Header icon sizing and border.
    """
    column = IconColumn(title, key, provider, width=None, column_group=column_group)
    column.set_header_icon_size(icon_width, icon_height, border)
    return column
