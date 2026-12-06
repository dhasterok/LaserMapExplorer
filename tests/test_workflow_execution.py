"""Running workflows: the `LameBlockly` execution context and its Blockly page.

The workflow runs in its own context (separate AppData/StyleData/data, no
project), so these tests check that it can load data on its own, plot,
apply styling overrides, report errors without raising, stay out of the
main window's project, and that capture writes a runnable chain. The last
test drives the real Blockly page: a saved workspace keeps its values and
generates the expected code.

Headless MainWindow integration tests -- shared setup comes from tests/conftest.py.
"""
import json

import pytest

from src.workflow import WorkflowFile
from src.workflow.BlocklyModules import generated_code_line


@pytest.fixture
def workflow(lame_window, sample_factory):
    """``(window, workflow, lame_blockly, data_dir)`` with two samples on disk.

    Figures are embedded rather than shown in the blocking plot viewer.
    """
    path = sample_factory('RM01')
    sample_factory('RM02')
    lame_window.open_workflow()
    workflow = lame_window.workflow
    lb = workflow.bridge.lame_blockly
    lb.display_figures = False
    yield lame_window, workflow, lb, path.parent


def _run(workflow, code):
    """Run `code` like the toolbar Run action (fresh state); return (ok, status)."""
    lb = workflow.bridge.lame_blockly
    lb.reset()
    lb.display_figures = False
    ok = lb.run(workflow.output_text_edit, code)
    return ok, workflow.statusLabel.toolTip()


def test_load_directory_works_without_a_project(workflow):
    window, wf, lb, data_dir = workflow
    project_samples = dict(window.project_manager.current_project.samples) if window.project_manager.current_project else {}

    ok, status = _run(wf, f"self.io.open_directory({str(data_dir)!r})\nself.store_sample_ids()\nself.require_sample()\n")

    assert ok, status
    assert lb.app_data.sample_list == ['RM01', 'RM02']
    assert lb.app_data.sample_id == 'RM01'
    assert 'RM01' in lb.data
    # the workflow's own context: the main window's project is untouched
    current = window.project_manager.current_project
    assert (dict(current.samples) if current else {}) == project_samples


def test_plot_map_with_styling_overrides(workflow):
    _window, wf, lb, data_dir = workflow
    code = (
        f"self.io.open_directory({str(data_dir)!r})\n"
        "self.select_sample('RM02')\n"
        "self.style_data.plot_type = 'field map'\n"
        "self.app_data.c_field_type = 'Analyte'\n"
        "self.app_data.c_field = 'Fe57'\n"
        "self.prepare_style()\n"
        "self.set_style('xlabel', 'Distance')\n"
        "self.set_style('font_size', '15')\n"   # block fields arrive as strings
        "self.set_style('clim', [None, '40000'])\n"  # only the upper bound overridden
        "self.render_plot()\n"
    )

    ok, status = _run(wf, code)

    assert ok, status
    assert lb.plot_info['plot_type'] == 'field map'
    assert lb.plot_info['field'] == 'Fe57'
    assert lb.app_data.sample_id == 'RM02'
    style = lb.style_data.style_dict['field map']
    assert style['XLabel'] == 'Distance'
    assert style['FontSize'] == 15.0
    assert style['CLim'][1] == 40000.0
    assert style['CLim'][0] is not None  # lower bound kept its data-driven default


def test_loop_over_samples_plots_each_sample(workflow):
    _window, wf, lb, data_dir = workflow
    plotted = []
    lb.set_display_policy = lambda canvas: plotted.append(lb.app_data.sample_id)
    code = (
        f"self.io.open_directory({str(data_dir)!r})\n"
        "for _loop_sample_id in list(self.app_data.sample_list):\n"
        "    self.select_sample(_loop_sample_id, save_analysis=False)\n"
        "    self.style_data.plot_type = 'field map'\n"
        "    self.app_data.c_field_type = 'Analyte'\n"
        "    self.app_data.c_field = 'Al27'\n"
        "    self.prepare_style()\n"
        "    self.render_plot()\n"
    )

    ok, status = _run(wf, code)

    assert ok, status
    assert plotted == ['RM01', 'RM02']


def test_errors_are_reported_with_the_generated_line_not_raised(workflow):
    _window, wf, _lb, data_dir = workflow

    ok, status = _run(wf, f"self.io.open_directory({str(data_dir)!r})\nself.select_sample('NOPE')\n")

    assert not ok
    assert 'line 2' in status
    assert "Sample 'NOPE' is not loaded" in status


def test_missing_field_gets_a_clear_message(workflow):
    _window, wf, _lb, data_dir = workflow
    code = (
        f"self.io.open_directory({str(data_dir)!r})\n"
        "self.style_data.plot_type = 'field map'\n"
        "self.app_data.c_field_type = 'Analyte'\n"
        "self.app_data.c_field = 'Xx999'\n"
        "self.prepare_style()\n"
        "self.render_plot()\n"
    )

    ok, status = _run(wf, code)

    assert not ok
    assert "has no field 'Xx999'" in status


def test_generated_code_line_finds_the_workflow_frame():
    code = "a = 1\nb = 2\nraise ValueError('x')\n"
    try:
        exec(compile(code, '<workflow>', 'exec'), {})
    except ValueError as e:
        assert generated_code_line(e) == 3


def test_reset_starts_every_run_from_the_files(workflow):
    _window, wf, lb, data_dir = workflow
    ok, status = _run(wf, f"self.io.open_directory({str(data_dir)!r})\nself.require_sample().update_resolution('x', 2.0)\n")
    assert ok, status
    assert lb.data['RM01'].dx == 2.0

    lb.reset()

    assert lb.data == {}
    assert lb.app_data.sample_list == []
    ok, status = _run(wf, f"self.io.open_directory({str(data_dir)!r})\nself.require_sample()\n")
    assert ok, status
    assert lb.data['RM01'].dx != 2.0


def test_pixel_size_changes_after_setting_an_unchanged_value(loaded_window):
    """Regression: setting dx/dy to its current value used to leave the
    setter's re-entry flag on, so every later change was silently ignored."""
    window, _path = loaded_window
    data = window.data['RM01']

    data.dx = data.dx          # unchanged value
    data.update_resolution('x', 2.5)
    data.dy = data.dy
    data.update_resolution('y', 3.5)

    assert (data.dx, data.dy) == (2.5, 3.5)


def test_capture_writes_a_runnable_chain_and_ignores_workflow_runs(lame_window, sample_factory, tmp_path):
    window = lame_window
    rm01 = sample_factory('RM01')
    sample_factory('RM02')
    window.project_manager.add_samples([rm01.parent])
    wfile = tmp_path / 'captured.json'
    WorkflowFile.save_workflow_file(wfile, WorkflowFile.new_workflow_payload())
    window.set_active_workflow_file(wfile)
    window.toggle_action_capture(True)

    first = window.app_data.sample_id
    other = 'RM02' if first == 'RM01' else 'RM01'
    window.app_data.sample_id = other
    window.app_data.sample_id = first
    # an action taken by a running workflow must not be captured
    window.action_recorder.record('sample_change', 'from workflow', {'sample_id': other}, source='workflow')
    window.toggle_action_capture(False)

    top = json.loads(wfile.read_text())['blockly_state']['blocks']['blocks']
    load_stacks = [b for b in top if b['type'] == 'load_directory']
    assert len(load_stacks) == 1
    assert load_stacks[0]['fields']['DIR'] == str(rm01.parent)
    selected = []
    block = load_stacks[0]
    while block:
        if block['type'] == 'select_samples':
            selected.append(block['fields']['SAMPLE_IDS'])
        block = block.get('next', {}).get('block')
    assert selected == [other, first]


def test_saved_workspace_keeps_its_values_and_generates_code(workflow, qtbot):
    """Drives the real Blockly page: open a saved workspace before any data is
    loaded; its dropdown values survive, blocks stay enabled, styling blocks
    aren't duplicated, and the generated code is what the Python side runs."""
    _window, wf, _lb, data_dir = workflow
    page = wf.web_view.page()

    def js(code):
        box = {}
        page.runJavaScript(code, lambda v: box.setdefault('v', v))
        qtbot.waitUntil(lambda: 'v' in box, timeout=10000)
        return box['v']

    qtbot.waitUntil(lambda: wf.is_ready(), timeout=30000)
    qtbot.waitUntil(lambda: js("typeof window.blocklyBridge === 'object'") is True, timeout=30000)

    state = {'blocks': {'languageVersion': 0, 'blocks': [{
        'type': 'load_directory', 'x': 20, 'y': 20, 'fields': {'DIR': str(data_dir)},
        'next': {'block': {'type': 'display_figure', 'fields': {'SHOW': False},  # no blocking plot viewer
        'next': {'block': {'type': 'select_samples', 'fields': {'SAMPLE_IDS': 'RM02'},
                 'next': {'block': {'type': 'plot_map', 'fields': {'fieldType': 'Analyte', 'field': 'Fe57'}}}}}}},
    }]}}
    js(f"loadWorkspaceStateJSON({json.dumps(json.dumps(state))})")
    qtbot.waitUntil(lambda: 'self.render_plot()' in wf.output_text_edit.toPlainText(), timeout=10000)
    qtbot.wait(500)  # let deferred default styling settle

    code = wf.output_text_edit.toPlainText()
    assert "self.select_sample('RM02')" in code
    assert "self.app_data.c_field = 'Fe57'" in code
    assert js("workspace.getAllBlocks(false).every(b => b.isEnabled())") is True

    saved = js("getWorkspaceStateJSON()")
    n_blocks = js("workspace.getAllBlocks(false).length")
    js(f"loadWorkspaceStateJSON({json.dumps(saved)})")
    qtbot.wait(500)
    assert js("workspace.getAllBlocks(false).length") == n_blocks

    wf.run_workflow()
    assert wf.statusLabel.toolTip() == 'Workflow finished.'
    assert wf.bridge.lame_blockly.plot_info['field'] == 'Fe57'


def test_outlier_bounds_are_applied_to_the_data(workflow):
    """Regression: the outlier block called a method LaserSampleObj doesn't
    have, and nothing re-prepared the data, so bounds never took effect."""
    _window, wf, lb, data_dir = workflow
    ok, status = _run(wf, f"self.io.open_directory({str(data_dir)!r})\nself.require_sample()\n")
    assert ok, status
    raw_max = float(lb.data['RM01'].raw['Fe57'].max())

    ok, status = _run(wf, (
        f"self.io.open_directory({str(data_dir)!r})\n"
        "self.update_bounds(ub=50.0, lb=0.05)\n"
        "self.outlier_method = 'quantile criteria'\n"
        "self.require_sample().outlier_method = 'quantile criteria'\n"
    ))

    assert ok, status
    data = lb.data['RM01']
    assert data.processed.get_attribute('Fe57', 'upper_bound') == 50.0
    assert data.raw.get_attribute('Fe57', 'lower_bound') == 0.05
    # clipped at the 50th percentile: well under the raw maximum
    assert float(data.processed['Fe57'].max()) < 0.75 * raw_max


def test_save_basename_is_unique_and_file_safe():
    from src.workflow.BlocklyModules import LameBlockly
    assert LameBlockly.save_basename('map', 'RM03', 'Fe57') == 'map_RM03_Fe57'
    assert LameBlockly.save_basename('map', 'RM03', 'Sr88 / Ca43') == 'map_RM03_Sr88-Ca43'
    assert LameBlockly.save_basename('', 'RM03') == 'RM03'


def test_record_notes_figures_go_to_the_workflow_data_folder(workflow):
    """Regression: report figures were saved under the main window's data
    folder, which is unset during a workflow run, so they landed in the cwd."""
    window, wf, lb, data_dir = workflow
    _run(wf, f"self.io.open_directory({str(data_dir)!r})\n")
    writer = window.report_writer

    lb._running = True
    try:
        assert writer._figure_directory() == str(data_dir)
    finally:
        lb._running = False
    assert writer._figure_directory() != '.'


def test_save_plot_in_a_sample_loop_keeps_one_file_per_sample(workflow, qtbot, tmp_path):
    """Drives the page: a save block inside "loop over samples" must not
    overwrite the same file on every iteration."""
    _window, wf, lb, data_dir = workflow
    page = wf.web_view.page()

    def js(code):
        box = {}
        page.runJavaScript(code, lambda v: box.setdefault('v', v))
        qtbot.waitUntil(lambda: 'v' in box, timeout=10000)
        return box['v']

    qtbot.waitUntil(lambda: wf.is_ready(), timeout=30000)
    qtbot.waitUntil(lambda: js("typeof window.blocklyBridge === 'object'") is True, timeout=30000)
    out = tmp_path / 'out'
    save = {'type': 'save_plot', 'fields': {'DIRECTORY': str(out), 'BASENAME': 'map', 'SAVE_FIGURE': True,
                                            'FIG_TYPE': 'png', 'SAVE_DATA': False, 'DATA_TYPE': 'csv'}}
    plot = {'type': 'plot_map', 'fields': {'fieldType': 'Analyte', 'field': 'Fe57'}, 'next': {'block': save}}
    state = {'blocks': {'languageVersion': 0, 'blocks': [{
        'type': 'load_directory', 'x': 20, 'y': 20, 'fields': {'DIR': str(data_dir)},
        'next': {'block': {'type': 'display_figure', 'fields': {'SHOW': False},
                 'next': {'block': {'type': 'loop_over_samples', 'inputs': {'DO': {'block': plot}}}}}},
    }]}}
    js(f"loadWorkspaceStateJSON({json.dumps(json.dumps(state))})")
    qtbot.waitUntil(lambda: 'save_basename' in wf.output_text_edit.toPlainText(), timeout=10000)
    qtbot.wait(500)

    wf.run_workflow()

    assert wf.statusLabel.toolTip() == 'Workflow finished.'
    assert sorted(p.name for p in (out / 'figures').iterdir()) == ['map_RM01.png', 'map_RM02.png']
