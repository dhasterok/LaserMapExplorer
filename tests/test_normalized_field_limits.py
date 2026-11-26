"""Axis and colour limits must follow a change of *field type*.

A normalized field has no column of its own: ``get_map_data`` divides by the
reference-chemistry value on the fly, so ``Analyte`` and ``Analyte
(normalized)`` are the same column shown in different units. Nothing stored
on that column describes the normalized view, which is why reading
``plot_min``/``plot_max`` directly left a normalized field map scaled for the
unnormalized values -- typically orders of magnitude out, so the map rendered
as one flat colour.

These cover the three reported symptoms and the two defects found alongside
them:

* ``CLim`` not updating on an ``Analyte`` -> ``Analyte (normalized)`` switch;
* ``XLim``/``YLim`` the same, on a scatter;
* the scatter *data* not changing either -- a ``ValueError`` raised inside
  the field-type combobox's signal handler, where Qt discards it;
* the colour field being blanked by the switch;
* ``log`` being applied before normalization rather than after.
"""
import re

import numpy as np
import pandas as pd
import pytest

from src.plotting.LamePlot import get_scatter_data


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def ref_analyte(window, data):
    """An analyte that has a reference value, so normalizing actually changes it."""
    ref = window.app_data.ref_chem
    return next(f for f in data.processed.match_attribute('data_type', 'Analyte')
                if ref.get(re.sub(r'\d', '', f).lower(), 0) > 0)


def ref_value(window, field):
    return window.app_data.ref_chem.get(re.sub(r'\d', '', field).lower())


def select(window, ax, field_type, field):
    """Drive an axis the way the user does: field-type combobox, then field."""
    fl = window.control_dock
    parent = fl.axis_widget_dict[ax]['parentbox']
    child = fl.axis_widget_dict[ax]['childbox']
    fl.update_field_type_combobox_options(parent, child, ax=ax, user_action=True)
    parent.setCurrentText(field_type)
    fl.update_field_combobox_options(child, parent, ax=ax, user_action=True)
    child.setCurrentText(field)


def set_cscale(window, scale):
    """Change the colour scale the way a click does.

    The combobox is wired to ``activated``, which Qt emits only for real user
    interaction -- ``setCurrentText`` alone changes the text and fires
    nothing.
    """
    combo = window.style_dock.caxes.comboBoxCScale
    combo.setCurrentText(scale)
    window.style_dock.axis_scale_callback(combo, 'c')


@pytest.fixture
def mapped(loaded_window):
    """``(window, data, field)`` on a field map, colouring by a normalizable analyte."""
    window, _ = loaded_window
    window.app_data.sample_id = 'RM01'
    window.change_sample()
    data = window.data['RM01']
    window.control_dock.comboBoxPlotType.setCurrentText('field map')
    return window, data, ref_analyte(window, data)


@pytest.fixture
def scattered(loaded_window):
    """``(window, data, field)`` on a scatter plot, with both axes set."""
    window, _ = loaded_window
    window.app_data.sample_id = 'RM01'
    window.change_sample()
    data = window.data['RM01']
    fl = window.control_dock
    fl.toolbox.setCurrentIndex(fl.tab_dict['scatter'])
    fl.comboBoxPlotType.setCurrentText('scatter')
    field = ref_analyte(window, data)
    other = next(f for f in data.processed.match_attribute('data_type', 'Analyte')
                 if f != field)
    select(window, 'y', 'Analyte', other)
    select(window, 'x', 'Analyte', field)
    return window, data, field


# ---------------------------------------------------------------------------
# the colour axis of a field map
# ---------------------------------------------------------------------------
def test_clim_brackets_the_normalized_data(mapped):
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)
    select(window, 'c', 'Analyte (normalized)', field)

    array = data.get_map_data(field, 'Analyte (normalized)')['array']
    clim = window.style_data.clim

    assert clim[0] <= np.nanmin(array)
    assert clim[1] >= np.nanmax(array)


def test_clim_is_not_the_unnormalized_range(mapped):
    """The failure this is really about: the limits staying put, which flattens
    the map to a single colour."""
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)
    unnormalized = list(window.style_data.clim)

    select(window, 'c', 'Analyte (normalized)', field)

    assert list(window.style_data.clim) != unnormalized


def test_switching_back_restores_the_stored_limits(mapped):
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)
    original = list(window.style_data.clim)

    select(window, 'c', 'Analyte (normalized)', field)
    select(window, 'c', 'Analyte', field)

    assert list(window.style_data.clim) == original


def test_the_colour_field_survives_the_type_switch(mapped):
    """Switching to the normalized variant is a change of units, not of field.

    It used to blank ``c_field``: the setter looked the type up in
    ``field_dict``, which has no key for a normalized type.
    """
    window, _data, field = mapped
    select(window, 'c', 'Analyte', field)

    select(window, 'c', 'Analyte (normalized)', field)

    assert window.app_data.c_field == field
    assert window.app_data.c_field_type == 'Analyte (normalized)'


# ---------------------------------------------------------------------------
# the x/y axes of a scatter
# ---------------------------------------------------------------------------
def test_scatter_field_type_actually_changes(scattered):
    """The ValueError was raised inside a Qt slot, so the axis silently kept
    its old type and nothing about the plot changed."""
    window, _data, field = scattered

    select(window, 'x', 'Analyte (normalized)', field)

    assert window.app_data.x_field_type == 'Analyte (normalized)'
    assert window.app_data.x_field == field


def test_scatter_receives_normalized_values(scattered):
    window, data, field = scattered
    before = get_scatter_data(data, window.app_data, window.style_data)['x']['array']

    select(window, 'x', 'Analyte (normalized)', field)
    after = get_scatter_data(data, window.app_data, window.style_data)['x']['array']

    assert not np.allclose(before, after, equal_nan=True)
    assert np.allclose(after, before / ref_value(window, field), equal_nan=True)


def test_xlim_brackets_the_normalized_data(scattered):
    window, data, field = scattered
    select(window, 'x', 'Analyte (normalized)', field)

    array = data.get_vector('Analyte (normalized)', field)['array']
    xlim = window.style_data.xlim

    assert xlim[0] <= np.nanmin(array)
    assert xlim[1] >= np.nanmax(array)


def test_ylim_follows_too(scattered):
    window, data, field = scattered
    other = window.app_data.y_field
    if ref_value(window, other) in (None, 0):
        pytest.skip(f'{other} has no reference value to normalize against')

    select(window, 'y', 'Analyte (normalized)', other)

    array = data.get_vector('Analyte (normalized)', other)['array']
    ylim = window.style_data.ylim
    assert ylim[0] <= np.nanmin(array)
    assert ylim[1] >= np.nanmax(array)


# ---------------------------------------------------------------------------
# field type validation
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('field_type', [
    'Analyte', 'Analyte (normalized)', 'Ratio', 'Ratio (normalized)', 'none',
])
def test_validate_accepts_every_offered_field_type(loaded_window, field_type):
    """``get_field_type_list`` synthesizes the normalized entries for the
    dropdowns, so validation has to accept everything it offers."""
    window, _ = loaded_window
    window.app_data.sample_id = 'RM01'

    assert window.app_data.validate_field_type(field_type) is True


def test_validate_still_rejects_an_unknown_type(loaded_window):
    window, _ = loaded_window
    window.app_data.sample_id = 'RM01'

    with pytest.raises(ValueError):
        window.app_data.validate_field_type('Nonsense')


# ---------------------------------------------------------------------------
# field_limits / positive_minimum
# ---------------------------------------------------------------------------
def test_field_limits_reads_the_stored_pair_when_unnormalized(mapped):
    """Unnormalized limits stay the user-editable, persisted attributes --
    they are not recomputed behind the user's back."""
    _window, data, field = mapped
    data.processed.set_attribute(field, 'plot_min', 1.5)
    data.processed.set_attribute(field, 'plot_max', 2.5)

    assert data.field_limits(field, 'Analyte') == (1.5, 2.5)


def test_field_limits_recomputes_when_normalized(mapped):
    """...and a normalized field ignores that stored pair, because it does not
    describe the values being drawn."""
    _window, data, field = mapped
    data.processed.set_attribute(field, 'plot_min', 1.5)
    data.processed.set_attribute(field, 'plot_max', 2.5)

    amin, amax = data.field_limits(field, 'Analyte (normalized)')
    array = data.get_map_data(field, 'Analyte (normalized)')['array']

    assert amin <= np.nanmin(array)
    assert amax >= np.nanmax(array)


def test_field_limits_of_an_unknown_field_is_empty(mapped):
    _window, data, _field = mapped
    assert data.field_limits('NotAField', 'Analyte') == (None, None)


def test_positive_minimum_uses_the_normalized_values(mapped):
    _window, data, field = mapped
    raw = data.positive_minimum(field, 'Analyte')
    normalized = data.positive_minimum(field, 'Analyte (normalized)')

    assert raw > normalized
    array = data.get_map_data(field, 'Analyte (normalized)')['array'].values
    assert normalized == pytest.approx(np.nanmin(array[array > 0]))


# ---------------------------------------------------------------------------
# cscale: repair an invalid bound, and don't write to the shared column
# ---------------------------------------------------------------------------
def test_log_repairs_a_non_positive_lower_bound(mapped):
    """Chosen behaviour: a scale change leaves limits alone *except* when log
    cannot display them."""
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)
    window.style_data.clim = [-5.0, float(window.style_data.clim[1])]

    set_cscale(window, 'log')

    assert window.style_data.clim[0] > 0


def test_log_leaves_a_valid_lower_bound_alone(mapped):
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)
    before = list(window.style_data.clim)

    set_cscale(window, 'log')

    assert list(window.style_data.clim) == before


def test_repairing_a_normalized_bound_leaves_the_column_alone(mapped):
    """The repair value is in normalized units; writing it to the column's
    ``plot_min`` would rescale the *unnormalized* field by the reference
    value, since both share one column."""
    window, data, field = mapped
    select(window, 'c', 'Analyte (normalized)', field)
    stored = data.processed.get_attribute(field, 'plot_min')
    window.style_data.clim = [-5.0, float(window.style_data.clim[1])]

    set_cscale(window, 'log')

    assert window.style_data.clim[0] > 0
    assert data.processed.get_attribute(field, 'plot_min') == stored


def test_editing_a_normalized_limit_leaves_the_column_alone(mapped):
    window, data, field = mapped
    select(window, 'c', 'Analyte (normalized)', field)
    stored = data.processed.get_attribute(field, 'plot_max')

    window.style_dock.axis_limit_edit_callback('c', 1, 9.0, ui_update=False)

    assert window.style_data.clim[1] == 9.0
    assert data.processed.get_attribute(field, 'plot_max') == stored


def test_editing_an_unnormalized_limit_still_persists(mapped):
    window, data, field = mapped
    select(window, 'c', 'Analyte', field)

    window.style_dock.axis_limit_edit_callback('c', 1, 12345.0, ui_update=False)

    assert data.processed.get_attribute(field, 'plot_max') == 12345.0


# ---------------------------------------------------------------------------
# normalize before scaling, not after
# ---------------------------------------------------------------------------
def test_log_of_a_normalized_analyte_is_log_of_the_ratio(mapped):
    """``log10(v)/ref`` is not a log scale of anything. The Ratio branch has
    always normalized first; the Analyte branch did not, and fed those values
    to clustering and PCA through ``get_processed_data``."""
    _window, data, field = mapped
    ref = ref_value(_window, field)

    array = data.get_map_data(field, 'Analyte (normalized)', norm='log')['array'].values
    expected = np.log10(data.processed[field].values / ref)

    assert np.allclose(array, expected, equal_nan=True)


def test_unnormalized_log_is_unchanged(mapped):
    _window, data, field = mapped

    array = data.get_map_data(field, 'Analyte', norm='log')['array'].values
    expected = np.log10(data.processed[field].values)

    assert np.allclose(array, expected, equal_nan=True)


# ---------------------------------------------------------------------------
# a discrete field type must not have its scale overwritten
# ---------------------------------------------------------------------------
def test_selecting_a_cluster_field_keeps_the_discrete_scale(mapped):
    """Re-applying the axis attributes on a *type* change is new, and the
    obvious way to write it clobbers this: a cluster column's own ``norm`` is
    'linear', while the field has to be drawn with the discrete colormap that
    ``set_style_widgets`` just selected for it.
    """
    window, _data, _field = mapped
    window.app_data.cluster_method = 'k-means'
    window.app_data.num_clusters = 4
    window.app_data.update_cluster_flag = True
    window.control_dock.clustering.compute_clusters_update_groups()

    select(window, 'c', 'Cluster', window.app_data.cluster_method)

    assert window.style_data.cscale == 'discrete'


def test_an_analyte_with_no_reference_value_normalizes_to_nan(mapped):
    """Unchanged behaviour, guarded because the reorder moved this branch
    across the scaling it used to sit after.

    Every analyte the fixture ships with has a reference value, so the
    reference chemistry is replaced with one that is non-empty (an empty one
    skips normalization altogether) but missing this element.
    """
    _window, data, field = mapped
    other = next(f for f in data.processed.match_attribute('data_type', 'Analyte')
                 if f != field)
    data.ref_chem = pd.Series({re.sub(r'\d', '', other).lower(): 1.0})

    array = data.get_map_data(field, 'Analyte (normalized)', norm='log')['array'].values

    assert np.isnan(array).all()
