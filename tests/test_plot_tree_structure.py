"""The Plot Selector is rooted on the sample.

It used to be organised type-first: nine fixed top-level branches (Analyte,
Analyte (normalized), Ratio, Ratio (normalized), Histogram, Correlation,
Geochemistry, Multidimensional Analysis, Calculated), each holding a
sub-branch per sample. A sample's fields and plots were therefore spread
across the whole tree, and reading one sample meant looking past every
other sample in nine places.

Now a sample is a top-level branch and everything belonging to it hangs
underneath. Depth is unchanged -- a leaf is still three levels down -- only
the first two levels swap, from ``type/sample/field`` to
``sample/type/field``. Branches below a sample are created on demand:
``Analyte`` with the sample, the normalized branches when the reference
chemistry can normalize something, the ratio branches once ratios exist,
and a plot branch when a plot of that type is first saved.
"""
import numpy as np
import pandas as pd
import pytest
from PyQt6.QtCore import Qt

from src.tree.PlotTree import PLOT_TREE_MIME_TYPE


@pytest.fixture
def loaded(loaded_window):
    """``(window, tree, sample)`` with RM01 loaded and in the tree."""
    window, _path = loaded_window
    window.app_data.sample_id = 'RM01'
    window.change_sample()
    return window, window.plot_tree, window.data['RM01']


def branch_names(tree, sample_id):
    item = tree.tree[sample_id]
    return [item.child(r).text() for r in range(item.rowCount())]


def leaf_names(branch):
    return [branch.child(r).text() for r in range(branch.rowCount())]


# ---------------------------------------------------------------------------
# shape
# ---------------------------------------------------------------------------
def test_the_sample_is_a_top_level_branch(loaded):
    _window, tree, _data = loaded

    assert list(tree.tree) == ['RM01']
    assert tree.tree['RM01'].parent() is None
    assert tree.sample_branch('RM01') is tree.tree['RM01']


def test_analyte_is_always_there_with_its_leaves(loaded):
    _window, tree, data = loaded

    branch = tree.type_branch('RM01', 'Analyte')

    assert branch is not None
    assert leaf_names(branch) == data.processed.match_attribute('data_type', 'Analyte')


def test_a_leaf_is_still_three_levels_down(loaded):
    """Only the first two levels swap, so every ``len(path) == 3`` check in
    the tree code stays valid."""
    _window, tree, _data = loaded
    leaf = tree.type_branch('RM01', 'Analyte').child(0)

    assert tree.treeView.get_item_path(leaf) == ['RM01', 'Analyte', leaf.text()]


def test_the_data_branches_are_in_a_fixed_order(loaded):
    """They are created at different times -- a ratio branch can appear long
    after the sample -- so they are placed, not appended."""
    _window, tree, _data = loaded

    present = branch_names(tree, 'RM01')
    assert present == [n for n in tree._DATA_BRANCH_ORDER if n in present]


def test_sample_branches_start_collapsed(loaded):
    """With samples on the outside, expanding everything would show every
    field of every sample at once."""
    _window, tree, _data = loaded
    index = tree.treeView.treeModel.indexFromItem(tree.tree['RM01'])

    assert tree.treeView.isExpanded(index) is False


def test_two_samples_are_independent_subtrees(loaded_window, sample_factory, dialogs):
    window, _path = loaded_window
    window.project_manager.add_samples([sample_factory('RM02', subdir='b')])
    for sample_id in ('RM01', 'RM02'):
        window.app_data.sample_id = sample_id
        window.change_sample()
    tree = window.plot_tree

    assert sorted(tree.tree) == ['RM01', 'RM02']
    assert tree.type_branch('RM01', 'Analyte') is not tree.type_branch('RM02', 'Analyte')


# ---------------------------------------------------------------------------
# branches that appear only when they apply
# ---------------------------------------------------------------------------
def test_ratio_branches_appear_with_the_first_ratio(loaded_window, tmp_path, dialogs):
    """The shipped fixture already has a ratio, so this builds one without."""
    window, _path = loaded_window
    rng = np.random.default_rng(0)
    nx, ny = 8, 6
    xs, ys = np.meshgrid(np.arange(nx) * 10.0, np.arange(ny) * 10.0)
    frame = {'Xc': xs.ravel(), 'Yc': ys.ravel()}
    for analyte in ('Sr88', 'Ca43', 'Fe57'):
        frame[analyte] = rng.uniform(1.0, 100.0, nx * ny)
    path = tmp_path / 'NORATIO.lame.csv'
    pd.DataFrame(frame).to_csv(path, index=False)

    window.project_manager.add_samples([path])
    window.app_data.sample_id = 'NORATIO'
    window.change_sample()
    tree = window.plot_tree
    assert 'Ratio' not in branch_names(tree, 'NORATIO')

    window.data['NORATIO'].compute_ratio('Sr88', 'Ca43')
    tree.update_tree()

    assert 'Ratio' in branch_names(tree, 'NORATIO')
    assert 'Ratio (normalized)' in branch_names(tree, 'NORATIO')


def test_without_a_reference_chemistry_there_is_no_normalized_branch(
        lame_window, sample_factory, dialogs, monkeypatch):
    """`Analyte (normalized)` is only useful where a reference value exists
    to normalize against.

    ``AppData.ref_chem`` is derived from the selected reference index and
    has no setter, so the property itself is replaced -- and before the
    sample is added, since adding it builds the tree.
    """
    monkeypatch.setattr(type(lame_window.app_data), 'ref_chem',
                        property(lambda self: pd.Series(dtype=float)))
    lame_window.project_manager.add_samples([sample_factory('RM01')])
    lame_window.app_data.sample_id = 'RM01'
    lame_window.change_sample()

    names = branch_names(lame_window.plot_tree, 'RM01')
    assert 'Analyte' in names
    assert 'Analyte (normalized)' not in names
    # ...and the ratio the fixture ships with has nothing to normalize against
    assert 'Ratio' in names
    assert 'Ratio (normalized)' not in names


def test_with_a_reference_chemistry_the_normalized_branch_appears(loaded):
    _window, tree, _data = loaded
    assert 'Analyte (normalized)' in branch_names(tree, 'RM01')


def test_an_analyte_with_no_reference_value_cannot_be_checked(loaded):
    """It used to offer a checkbox that did nothing; the ratio branch has
    always marked such entries italic and disabled."""
    _window, tree, data = loaded
    branch = tree.type_branch('RM01', 'Analyte (normalized)')
    ref_chem = _window.app_data.ref_chem

    import re
    for row in range(branch.rowCount()):
        leaf = branch.child(row)
        has_ref = ref_chem.get(re.sub(r'\d', '', leaf.text()).lower(), 0) > 0
        assert leaf.isEnabled() is bool(has_ref), leaf.text()
        assert leaf.font().italic() is not bool(has_ref)


# ---------------------------------------------------------------------------
# checkboxes still write through -- the path order is the easy thing to
# get backwards
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("branch_name,attribute", [
    ('Analyte', 'use'),
    ('Analyte (normalized)', 'use_normalized'),
])
def test_toggling_a_leaf_writes_its_attribute(loaded, branch_name, attribute):
    _window, tree, data = loaded
    branch = tree.type_branch('RM01', branch_name)
    leaf = next(branch.child(r) for r in range(branch.rowCount())
                if branch.child(r).isEnabled())
    field = leaf.text()
    before = bool(data.processed.get_attribute(field, attribute))

    leaf.setCheckState(Qt.CheckState.Unchecked if before else Qt.CheckState.Checked)

    assert bool(data.processed.get_attribute(field, attribute)) is (not before)


def test_select_none_on_a_type_branch_clears_only_that_branch(loaded):
    _window, tree, data = loaded
    analyte_branch = tree.type_branch('RM01', 'Analyte')

    tree._set_branch_check_state(analyte_branch, Qt.CheckState.Unchecked)

    analytes = data.processed.match_attribute('data_type', 'Analyte')
    assert not any(data.processed.get_attribute(a, 'use') for a in analytes)


def test_select_all_on_a_sample_covers_its_data_branches(loaded):
    """A sample branch applies across each of its data branches, each
    writing its own attribute."""
    _window, tree, data = loaded
    analytes = data.processed.match_attribute('data_type', 'Analyte')
    for analyte in analytes:
        data.processed.set_attribute(analyte, 'use', False)

    tree._set_branch_check_state(tree.tree['RM01'], Qt.CheckState.Checked)

    assert all(data.processed.get_attribute(a, 'use') for a in analytes)


# ---------------------------------------------------------------------------
# saved plots
# ---------------------------------------------------------------------------
def test_a_saved_plot_lands_under_its_sample(loaded):
    window, tree, _data = loaded
    window.style_data.plot_type = 'field map'
    window.update_SV()

    tree.add_tree_item(window.plot_info)

    name = window.plot_info['plot_name']
    branch = tree.type_branch('RM01', window.plot_info['tree'])
    assert branch is not None
    assert name in leaf_names(branch)


def test_a_saved_plot_is_still_found_by_type_sample_leaf(loaded):
    """`find_leaf`'s argument order is unchanged, so callers elsewhere in
    the app keep working."""
    window, tree, _data = loaded
    window.style_data.plot_type = 'field map'
    window.update_SV()
    tree.add_tree_item(window.plot_info)
    info = window.plot_info

    item, found = tree.find_leaf(info['tree'], 'RM01', info['plot_name'])

    assert found is True
    assert item.text() == info['plot_name']
    recalled, exists = tree.retrieve_plotinfo_from_tree(
        tree=info['tree'], branch='RM01', leaf=info['plot_name'])
    assert exists is True and recalled is not None


def test_a_plot_type_with_no_fixed_branch_still_files(loaded):
    """'Stoichiometry', 'Cluster', 'ROI' and the rest never had a top-level
    branch; each was a KeyError after the canvas had already been drawn."""
    window, tree, _data = loaded

    branch = tree.get_tree_items('Stoichiometry', 'RM01')

    assert branch is not None
    assert 'Stoichiometry' in branch_names(tree, 'RM01')
    assert tree.get_tree_items('Stoichiometry', 'RM01') is branch


def test_plot_branches_follow_the_data_branches(loaded):
    """Fields first, then plots -- not interleaved by creation order."""
    window, tree, _data = loaded
    tree.get_tree_items('Histogram', 'RM01')
    tree.type_branch('RM01', 'Ratio', create=True)

    names = branch_names(tree, 'RM01')
    assert names.index('Histogram') > names.index('Ratio')


def test_add_calculated_leaf_files_under_the_sample(loaded):
    window, tree, _data = loaded

    tree.add_calculated_leaf('Eu_anomaly')

    branch = tree.type_branch('RM01', 'Calculated')
    assert branch is not None and 'Eu_anomaly' in leaf_names(branch)


# ---------------------------------------------------------------------------
# dragging onto Multi View
# ---------------------------------------------------------------------------
def test_the_drag_payload_keeps_its_argument_order(loaded):
    """`drop_plot_on_multiview(tree, branch, leaf)` takes (type, sample,
    leaf); the tree nests the other way round, so the payload is built
    explicitly rather than from the path."""
    window, tree, _data = loaded
    window.style_data.plot_type = 'field map'
    window.update_SV()
    tree.add_tree_item(window.plot_info)
    info = window.plot_info
    leaf_item, _ = tree.find_leaf(info['tree'], 'RM01', info['plot_name'])

    view = tree.treeView
    view.setCurrentIndex(view.treeModel.indexFromItem(leaf_item))
    captured = {}

    class FakeDrag:
        def __init__(self, _parent):
            pass

        def setMimeData(self, mime):
            captured['payload'] = bytes(mime.data(PLOT_TREE_MIME_TYPE)).decode('utf-8')

        def exec(self, _action):
            return None

    import src.tree.PlotTree as plot_tree_module
    original = plot_tree_module.QDrag
    plot_tree_module.QDrag = FakeDrag
    try:
        view.startDrag(Qt.DropAction.CopyAction)
    finally:
        plot_tree_module.QDrag = original

    assert captured['payload'].split('\x1f') == [info['tree'], 'RM01', info['plot_name']]


# ---------------------------------------------------------------------------
# removal
# ---------------------------------------------------------------------------
def test_removing_a_sample_takes_its_whole_subtree(loaded):
    _window, tree, _data = loaded
    before = tree.treeView.root_node.rowCount()

    tree.remove_sample('RM01')

    assert 'RM01' not in tree.tree
    assert tree.treeView.root_node.rowCount() == before - 1
    assert tree.type_branch('RM01', 'Analyte') is None


def test_removing_one_sample_leaves_the_other(loaded_window, sample_factory, dialogs):
    window, _path = loaded_window
    window.project_manager.add_samples([sample_factory('RM02', subdir='b')])
    for sample_id in ('RM01', 'RM02'):
        window.app_data.sample_id = sample_id
        window.change_sample()
    tree = window.plot_tree

    tree.remove_sample('RM01')

    assert list(tree.tree) == ['RM02']
    assert tree.type_branch('RM02', 'Analyte') is not None
