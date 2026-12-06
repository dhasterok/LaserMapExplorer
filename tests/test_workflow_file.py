"""Workflow capture building blocks: `WorkflowFile.append_block`,
`ActionRecorder.build_block_state` and sample-file discovery.

Pure-Python (no MainWindow, no Blockly page): these are what action capture
uses to write a runnable workflow file while the Workflow window is closed.
"""
from pathlib import Path

from src.app.LameIO import find_sample_files
from src.workflow import WorkflowFile
from src.workflow.ActionRecorder import build_block_state


def _chain(block):
    """``['type:SAMPLE', ...]`` along a block's ``next`` chain."""
    out = []
    while block:
        sample = block.get('fields', {}).get('SAMPLE_IDS')
        out.append(block['type'] + (f':{sample}' if sample else ''))
        block = block.get('next', {}).get('block')
    return out


def _top(payload):
    return payload['blockly_state']['blocks']['blocks']


def test_first_capture_starts_with_a_load_block_for_the_data():
    payload = WorkflowFile.new_workflow_payload()

    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir='/data/maps')

    assert len(_top(payload)) == 1
    root = _top(payload)[0]
    assert root['type'] == 'load_directory'
    assert root['fields'] == {'DIR': '/data/maps'}
    assert _chain(root) == ['load_directory', 'select_samples:RM01']


def test_captures_are_chained_into_one_runnable_sequence():
    payload = WorkflowFile.new_workflow_payload()
    for block_type, fields in [
        ('select_samples', {'SAMPLE_IDS': 'RM01'}),
        ('plot_map', {'fieldType': 'Analyte', 'field': 'Fe57'}),
        ('select_samples', {'SAMPLE_IDS': 'RM02'}),
    ]:
        WorkflowFile.append_block(payload, block_type, fields, data_dir='/data')

    assert len(_top(payload)) == 1
    assert _chain(_top(payload)[0]) == ['load_directory', 'select_samples:RM01', 'plot_map', 'select_samples:RM02']


def test_repeated_and_already_selected_samples_are_not_appended_again():
    payload = WorkflowFile.new_workflow_payload()
    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir='/data')
    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir='/data')
    WorkflowFile.append_block(payload, 'plot_map', {'fieldType': 'Analyte', 'field': 'Fe57'}, data_dir='/data')
    # still RM01 at the end of the chain: selecting it again adds nothing
    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir='/data')

    assert _chain(_top(payload)[0]) == ['load_directory', 'select_samples:RM01', 'plot_map']


def test_captures_go_on_the_load_stack_not_on_unrelated_blocks():
    payload = WorkflowFile.new_workflow_payload()
    _top(payload).append({'type': 'display_figure', 'id': 'manual', 'x': 0, 'y': 0, 'fields': {'SHOW': False}})

    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir='/data')

    chains = [_chain(b) for b in _top(payload)]
    assert ['display_figure'] in chains
    assert ['load_directory', 'select_samples:RM01'] in chains


def test_without_a_data_directory_the_block_starts_its_own_stack():
    payload = WorkflowFile.new_workflow_payload()

    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'})

    assert _chain(_top(payload)[0]) == ['select_samples:RM01']


def test_save_and_load_round_trip(tmp_path):
    payload = WorkflowFile.new_workflow_payload()
    WorkflowFile.append_block(payload, 'select_samples', {'SAMPLE_IDS': 'RM01'}, data_dir=tmp_path)
    path = tmp_path / 'wf' / 'flow.json'

    WorkflowFile.save_workflow_file(path, payload)

    assert WorkflowFile.load_workflow_file(path) == payload


def test_block_state_for_sample_change():
    assert build_block_state('sample_change', {'sample_id': 'RM02'}) == {
        'type': 'select_samples', 'fields': {'SAMPLE_IDS': 'RM02'},
    }
    assert build_block_state('sample_change', {'sample_id': ''}) is None


def test_block_state_for_field_map_plots_only():
    field_map = {'metadata': {'plot_type': 'field map', 'field_type': 'Analyte', 'field': 'Fe57'}}
    assert build_block_state('plot', field_map) == {
        'type': 'plot_map', 'fields': {'fieldType': 'Analyte', 'field': 'Fe57'},
    }
    histogram = {'metadata': {'plot_type': 'histogram', 'field_type': 'Analyte', 'field': 'Fe57'}}
    assert build_block_state('plot', histogram) is None
    assert build_block_state('filter', {'filter_df': None}) is None


def test_find_sample_files_scans_directories_and_takes_files(tmp_path):
    (tmp_path / 'B.lame.csv').write_text('Xc,Yc\n')
    (tmp_path / 'A.lame.csv').write_text('Xc,Yc\n')
    (tmp_path / 'notes.txt').write_text('')
    other = tmp_path / 'other'
    other.mkdir()
    single = other / 'C.lame.csv'
    single.write_text('Xc,Yc\n')

    files = find_sample_files([tmp_path, single])

    assert [Path(f).name for f in files] == ['A.lame.csv', 'B.lame.csv', 'C.lame.csv']
