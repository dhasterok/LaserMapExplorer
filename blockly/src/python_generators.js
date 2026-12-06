/******************************
 * Python Generators for Custom Blocks
 *
 * Generated code runs inside `LameBlockly` (src/workflow/BlocklyModules.py),
 * so `self` is that execution context. Helpers it provides for this code:
 *
 * - self.require_sample()      current sample's data, raising a clear error if none
 * - self.select_sample(id)     select (and load) a sample by ID
 * - self.prepare_style()       reset the plot type's style to data-driven defaults
 * - self.set_style(name, v)    apply one styling override (types coerced in Python)
 * - self.render_plot()         create the plot, record it, apply display policy
 *
 * Every plot block follows the same order: set plot type and fields ->
 * prepare_style() -> styling overrides -> render_plot(), so styling blocks
 * override the defaults instead of being overwritten by them.
 ******************************/
import {pythonGenerator, Order} from 'blockly/python';
import { isStyleOverride } from './helper_functions';

/* ---------- helpers ---------- */

/** Quote a value as a Python string literal ('' for null/undefined). */
function q(generator, value) {
    return generator.quote_(value === null || value === undefined ? '' : String(value));
}

/** Code of a statement input with indentation removed (flat sub-block code). */
function dedent(code) {
    return (code || '').replace(/^ +/gm, '');
}

function stylingCode(block, generator, input = 'styling') {
    if (!block.getInput(input)) return '';
    return dedent(generator.statementToCode(block, input) || '');
}

/** Whether `block` sits (at any depth) inside a loop_over_fields block. */
function inFieldLoop(block) {
    for (let p = block.getSurroundParent(); p; p = p.getSurroundParent()) {
        if (p.type === 'loop_over_fields') return true;
    }
    return false;
}

/** Whether `block` sits (at any depth) inside a loop_over_samples block. */
function inSampleLoop(block) {
    for (let p = block.getSurroundParent(); p; p = p.getSurroundParent()) {
        if (p.type === 'loop_over_samples') return true;
    }
    return false;
}

/** Python expressions for a single-field plot's field type and field. */
function plotField(block, generator, typeName = 'fieldType', fieldName = 'field') {
    if (inFieldLoop(block)) return {type: '_loop_field_type', field: '_loop_field'};
    return {type: q(generator, block.getFieldValue(typeName)), field: q(generator, block.getFieldValue(fieldName))};
}

/** Standard tail of a plot block: styling overrides, then render. */
function plotTail(block, generator, plotter = null) {
    let code = 'self.prepare_style()\n';
    code += stylingCode(block, generator);
    code += plotter ? `self.render_plot(${plotter})\n` : 'self.render_plot()\n';
    return code;
}

/**
 * Lines applying a style block's user overrides (see isStyleOverride).
 * @param {Array} specs entries [fieldName, styleAttr] or [[minField, maxField], limAttr]
 */
function styleLines(block, generator, specs, label) {
    const lines = [];
    for (const [field, attr] of specs) {
        if (Array.isArray(field)) {
            const [lo, hi] = field;
            if (isStyleOverride(block, lo) || isStyleOverride(block, hi)) {
                const lov = isStyleOverride(block, lo) ? q(generator, block.getFieldValue(lo)) : 'None';
                const hiv = isStyleOverride(block, hi) ? q(generator, block.getFieldValue(hi)) : 'None';
                lines.push(`self.set_style('${attr}', [${lov}, ${hiv}])`);
            }
        } else if (isStyleOverride(block, field)) {
            const value = block.getFieldValue(field);
            const pyValue = (value === 'TRUE' || value === 'FALSE') ? (value === 'TRUE' ? 'True' : 'False') : q(generator, value);
            lines.push(`self.set_style('${attr}', ${pyValue})`);
        }
    }
    if (!lines.length) return '';
    return `# ${label}\n` + lines.join('\n') + '\n';
}

/* ---------- Global settings ---------- */

pythonGenerator.forBlock['display_figure'] = function (block, generator) {
    const show = block.getFieldValue('SHOW') === 'TRUE' ? 'True' : 'False';
    return `self.display_figures = ${show}\n`;
};

pythonGenerator.forBlock['record_notes'] = function (block, generator) {
    const record = block.getFieldValue('RECORD') === 'TRUE' ? 'True' : 'False';
    return `self.record_notes = ${record}\n`;
};

/* ---------- File I/O ---------- */

pythonGenerator.forBlock['load_directory'] = function (block, generator) {
    const dir = block.getFieldValue('DIR');
    const arg = (!dir || dir === 'directory path') ? '' : q(generator, dir);
    return `if not self.io.open_directory(${arg}):\n` +
           `    raise RuntimeError("No samples were loaded from the directory.")\n` +
           'self.store_sample_ids()\n' +
           'self.require_sample()\n';
};

pythonGenerator.forBlock['load_sample'] = function (block, generator) {
    const path = block.getFieldValue('DIR');
    const arg = (!path || path === 'file path') ? '' : q(generator, path);
    return `if not self.io.open_sample(${arg}):\n` +
           `    raise RuntimeError("No sample was loaded.")\n` +
           'self.store_sample_ids()\n' +
           'self.require_sample()\n';
};

pythonGenerator.forBlock['loop_over_samples'] = function (block, generator) {
    const body = generator.statementToCode(block, 'DO') || generator.INDENT + 'pass\n';
    return 'for _loop_sample_id in list(self.app_data.sample_list):\n' +
           generator.INDENT + 'self.select_sample(_loop_sample_id, save_analysis=False)\n' +
           body;
};

pythonGenerator.forBlock['loop_over_fields'] = function (block, generator) {
    const fieldType = q(generator, block.getFieldValue('fieldType') || 'Analyte');
    const body = generator.statementToCode(block, 'DO') || generator.INDENT + 'pass\n';
    return `_loop_field_type = ${fieldType}\n` +
           'for _loop_field in self.get_field_list(_loop_field_type):\n' +
           body;
};

pythonGenerator.forBlock['export_table'] = function (block, generator) {
    const fields = dedent(generator.statementToCode(block, 'fields') || '');
    return [`[${fields.replace(/\n/g, ' ')}]`, Order.ATOMIC];
};

pythonGenerator.forBlock['save_plot'] = function (block, generator) {
    const directory  = block.getFieldValue('DIRECTORY') || '.';
    const basename   = block.getFieldValue('BASENAME')  || 'plot';
    const saveFigure = block.getFieldValue('SAVE_FIGURE') === 'TRUE' ? 'True' : 'False';
    const figType    = block.getFieldValue('FIG_TYPE')   || 'png';
    const saveData   = block.getFieldValue('SAVE_DATA') === 'TRUE' ? 'True' : 'False';
    const dataType   = block.getFieldValue('DATA_TYPE')  || 'csv';
    // Inside loops every iteration would write the same file: add the loop's
    // sample and/or field to the name so each one is kept.
    const nameParts = [q(generator, basename)];
    if (inSampleLoop(block)) nameParts.push('self.app_data.sample_id');
    if (inFieldLoop(block)) nameParts.push('_loop_field');
    const nameExpr = nameParts.length > 1
        ? `self.save_basename(${nameParts.join(', ')})`
        : q(generator, basename);
    return (
        'if self.canvas is None:\n' +
        '    raise RuntimeError("Nothing to save: put the save block after a plot block.")\n' +
        "if not self.plot_info.get('skip_save'):\n" +
        '    self.io.save_plot(\n' +
        '        canvas=self.canvas,\n' +
        `        save_figure_flag=${saveFigure},\n` +
        `        save_data_flag=${saveData},\n` +
        '        parent=None,\n' +
        `        settings={'directory': ${q(generator, directory)}, 'basename': ${nameExpr}, ` +
        `'fig_type': ${q(generator, figType)}, 'data_type': ${q(generator, dataType)}},\n` +
        '    )\n'
    );
};

/* ---------- Samples and fields ---------- */

pythonGenerator.forBlock['select_samples'] = function (block, generator) {
    const sampleId = block.getFieldValue('SAMPLE_IDS');
    if (!sampleId || sampleId === 'NONE') {
        return 'raise RuntimeError("Select sample block: no sample chosen. Run the load block first, then pick a sample.")\n';
    }
    return `self.select_sample(${q(generator, sampleId)})\n`;
};

pythonGenerator.forBlock['select_analytes'] = function (block, generator) {
    const selector = block.getFieldValue('analyteSelectorDropdown');
    let code = '';
    if (selector === 'Analyte selector') {
        code = 'self.open_select_analyte_dialog()\n';
    } else if (selector === 'Saved lists') {
        const name = block.getFieldValue('analyteSavedListsDropdown');
        if (!name || name === 'None') {
            return 'raise RuntimeError("Select analytes block: choose a saved list.")\n';
        }
        code = `self.update_analyte_selection_from_file(${q(generator, name)})\n`;
    } else {
        return '';  // 'Current selection'
    }
    return code + 'self.refresh_all_field_type_dropdowns()\n';
};

// Field-list items: each yields Python list items ("'Fe57',") for the list
// built by their container (export table, cluster options).
pythonGenerator.forBlock['select_field_from_type'] = function (block, generator) {
    const fieldType = block.getFieldValue('fieldType') || '';
    const field = block.getFieldValue('field') || '';
    if (field === '__ALL__') return `*self.get_field_list(${q(generator, fieldType)}),\n`;
    if (!field || field === '__NONE__' || field === 'Select...') return '';
    return `${q(generator, field)},\n`;
};

pythonGenerator.forBlock['select_fields_list'] = function (block, generator) {
    const selector = block.getFieldValue('fieldSelectorDropdown');
    if (selector === 'Saved lists') {
        const name = block.getFieldValue('fieldSavedListsDropdown');
        if (!name || name === 'None') return '';
        return `*self.load_fields_from_saved_list(${q(generator, name)}),\n`;
    }
    if (selector === 'Current selection') return `*self.app_data.selected_fields('Analyte'),\n`;
    return '';
};

pythonGenerator.forBlock['select_ref_val'] = function (block, generator) {
    const refValue = block.getFieldValue('refValueDropdown');
    return `self.app_data.update_ref_chem_index(${q(generator, refValue)})\n` +
           'self.ref_selected = True\n';
};

pythonGenerator.forBlock['change_pixel_dimensions'] = function (block, generator) {
    const dx = Number(block.getFieldValue('dx'));
    const dy = Number(block.getFieldValue('dy'));
    if (!(dx > 0) || !(dy > 0)) {
        return 'raise RuntimeError("Set dimensions block: dx and dy must be greater than 0.")\n';
    }
    return `self.require_sample().update_resolution('x', float(${dx}))\n` +
           `self.require_sample().update_resolution('y', float(${dy}))\n`;
};

pythonGenerator.forBlock['swap_pixel_dimensions'] = function () {
    return 'self.require_sample().swap_resolution()\n';
};

pythonGenerator.forBlock['swap_x_y'] = function () {
    return 'self.require_sample().swap_xy()\n';
};

pythonGenerator.forBlock['select_outlier_method'] = function (block, generator) {
    const method = block.getFieldValue('outlierMethodDropdown');
    const num = name => {
        const v = Number(block.getFieldValue(name));
        return Number.isFinite(v) ? String(v) : 'None';
    };
    let code = '';
    if (method === 'quantile criteria') {
        code += `self.update_bounds(ub=${num('uB')}, lb=${num('lB')})\n`;
    } else if (method === 'quantile and distance criteria') {
        code += `self.update_bounds(ub=${num('uB')}, lb=${num('lB')}, d_ub=${num('dUB')}, d_lb=${num('dLB')})\n`;
    }
    code += `self.outlier_method = ${q(generator, method)}\n`;
    code += `self.require_sample().outlier_method = ${q(generator, method)}\n`;
    return code;
};

pythonGenerator.forBlock['neg_handling_method'] = function (block, generator) {
    const method = block.getFieldValue('negMethodDropdown');
    return `self.negative_method = ${q(generator, method)}\n` +
           `self.require_sample().negative_method = ${q(generator, method)}\n`;
};

/* ---------- Plots ---------- */

pythonGenerator.forBlock['plot_map'] = function (block, generator) {
    const {type, field} = plotField(block, generator);
    return `self.block_id = ${q(generator, block.id)}\n` +
           "self.style_data.plot_type = 'field map'\n" +
           `self.app_data.c_field_type = ${type}\n` +
           `self.app_data.c_field = ${field}\n` +
           plotTail(block, generator);
};

pythonGenerator.forBlock['plot_correlation'] = function (block, generator) {
    const method = q(generator, block.getFieldValue('method'));
    const r2 = block.getFieldValue('rSquared') === 'TRUE' ? 'True' : 'False';
    const exportFields = generator.valueToCode(block, 'exportTable', Order.NONE);
    let code = `self.block_id = ${q(generator, block.id)}\n` +
               "self.style_data.plot_type = 'correlation'\n" +
               `self.app_data.corr_method = ${method}\n` +
               `self.app_data.corr_squared = ${r2}\n` +
               plotTail(block, generator);
    if (exportFields) code += `self.export_table(${exportFields})\n`;
    return code;
};

pythonGenerator.forBlock['plot_histogram'] = function (block, generator) {
    const {type, field} = plotField(block, generator);
    const histType = q(generator, block.getFieldValue('histType') || 'PDF');
    let nBins = 100;
    const options = block.getInputTargetBlock('histogramOptions');
    if (options && options.type === 'histogram_options') {
        const n = Number(options.getFieldValue('nBins'));
        if (Number.isFinite(n) && n > 0) nBins = Math.round(n);
    }
    return `self.block_id = ${q(generator, block.id)}\n` +
           "self.style_data.plot_type = 'histogram'\n" +
           `self.app_data.x_field_type = ${type}\n` +
           `self.app_data.x_field = ${field}\n` +
           `self.app_data.c_field_type = ${type}\n` +
           `self.app_data.c_field = ${field}\n` +
           `self.app_data.hist_plot_style = ${histType}\n` +
           `self.app_data.hist_num_bins = ${nBins}\n` +
           plotTail(block, generator);
};

// Consumed by plot_histogram (bin count); emits nothing itself.
pythonGenerator.forBlock['histogram_options'] = function () {
    return '';
};

pythonGenerator.forBlock['plot_biplot'] = function (block, generator) {
    const plotType = block.getFieldValue('SHOW_HEATMAP') === 'TRUE' ? 'heatmap' : 'scatter';
    return `self.block_id = ${q(generator, block.id)}\n` +
           `self.style_data.plot_type = '${plotType}'\n` +
           `self.app_data.x_field_type = ${q(generator, block.getFieldValue('fieldTypeX'))}\n` +
           `self.app_data.x_field = ${q(generator, block.getFieldValue('fieldX'))}\n` +
           `self.app_data.y_field_type = ${q(generator, block.getFieldValue('fieldTypeY'))}\n` +
           `self.app_data.y_field = ${q(generator, block.getFieldValue('fieldY'))}\n` +
           "self.app_data.z_field = ''\n" +
           stylingCode(block, generator, 'extras') +
           plotTail(block, generator);
};

function ternaryFields(block, generator) {
    let code = '';
    ['X', 'Y', 'Z'].forEach(axis => {
        const ax = axis.toLowerCase();
        code += `self.app_data.${ax}_field_type = ${q(generator, block.getFieldValue(`fieldType${axis}`))}\n`;
        code += `self.app_data.${ax}_field = ${q(generator, block.getFieldValue(`field${axis}`))}\n`;
    });
    return code;
}

pythonGenerator.forBlock['plot_ternary'] = function (block, generator) {
    const plotType = block.getFieldValue('SHOW_HEATMAP') === 'TRUE' ? 'heatmap' : 'scatter';
    return `self.block_id = ${q(generator, block.id)}\n` +
           `self.style_data.plot_type = '${plotType}'\n` +
           ternaryFields(block, generator) +
           plotTail(block, generator);
};

pythonGenerator.forBlock['plot_ternary_map'] = function (block, generator) {
    return `self.block_id = ${q(generator, block.id)}\n` +
           "self.style_data.plot_type = 'ternary map'\n" +
           ternaryFields(block, generator) +
           plotTail(block, generator);
};

/** Set app_data.ndim_list from an analyte-set key (replacing, not extending). */
function ndimListCode(generator, key) {
    if (!key) return 'raise RuntimeError("Choose an analyte set for the N-dim plot.")\n';
    return `if ${q(generator, key)} not in self.app_data.ndim_list_dict:\n` +
           `    raise RuntimeError("Unknown analyte set: " + ${q(generator, key)})\n` +
           'self.app_data.ndim_list = []\n' +
           `self.app_data.update_ndim_list(self.app_data.ndim_list_dict[${q(generator, key)}])\n`;
}

const REF_REQUIRED = 'if not self.ref_selected:\n' +
    '    raise RuntimeError("Add a \'select reference value\' block before this N-dim plot.")\n';

pythonGenerator.forBlock['plot_ndim'] = function (block, generator) {
    const quantile = Number(block.getFieldValue('ndimQuantiles'));
    return `self.block_id = ${q(generator, block.id)}\n` +
           REF_REQUIRED +
           "self.style_data.plot_type = 'TEC'\n" +
           ndimListCode(generator, block.getFieldValue('ndimAnalyteSet')) +
           (Number.isFinite(quantile) ? `self.app_data.ndim_quantile_index = ${Math.round(quantile)}\n` : '') +
           plotTail(block, generator);
};

pythonGenerator.forBlock['plot_radar'] = function (block, generator) {
    return `self.block_id = ${q(generator, block.id)}\n` +
           REF_REQUIRED +
           "self.style_data.plot_type = 'radar'\n" +
           ndimListCode(generator, block.getFieldValue('ndimList')) +
           plotTail(block, generator);
};

/* ---------- Multidimensional ---------- */

pythonGenerator.forBlock['dimensional_reduction'] = function (block, generator) {
    const method = block.getFieldValue('method') || 'PCA: Principal component analysis';
    return `self.app_data.dim_red_method = ${q(generator, method)}\n` +
           'self.dimensional_reduction.compute_dim_red(data=self.require_sample(), app_data=self.app_data)\n' +
           'self.app_data.update_pca_flag = False\n' +
           'self.refresh_all_field_type_dropdowns()\n';
};

const PCA_REQUIRED = 'if self.app_data.update_pca_flag or not self.require_sample().processed.match_attribute(\'data_type\', \'PCA score\'):\n' +
    '    raise RuntimeError("Add a \'dimensional reduction\' block before this PCA plot.")\n';

pythonGenerator.forBlock['plot_basis_variance'] = function (block, generator) {
    return PCA_REQUIRED + "self.style_data.plot_type = 'variance'\n" + plotTail(block, generator);
};

pythonGenerator.forBlock['plot_basis_vectors_plot'] = function (block, generator) {
    return PCA_REQUIRED + "self.style_data.plot_type = 'basis vectors'\n" + plotTail(block, generator);
};

// Styling container used inside PCA plots: forwards its styling chain.
pythonGenerator.forBlock['style_basis_vectors'] = function (block, generator) {
    return stylingCode(block, generator);
};

pythonGenerator.forBlock['cfg_seed'] = function (block, generator) {
    const seed = String(block.getFieldValue('seed') || '').trim();
    if (!seed) return '';
    return `self.app_data.cluster_seed = int(${q(generator, seed)})\n`;
};

pythonGenerator.forBlock['cfg_cluster_options'] = function (block, generator) {
    const exponent = Number(block.getFieldValue('exponent'));
    const distance = block.getFieldValue('distance');
    const pca = block.getFieldValue('pca') === 'TRUE' ? 'True' : 'False';
    const fields = dedent(generator.statementToCode(block, 'customFields') || '').replace(/\n/g, ' ').trim();
    let code = '';
    if (Number.isFinite(exponent)) code += `self.app_data.cluster_exponent = float(${exponent})\n`;
    if (distance) code += `self.app_data.cluster_distance = ${q(generator, distance)}\n`;
    code += `self.app_data.dim_red_precondition = ${pca}\n`;
    // Only change the field selection when a custom list was given
    if (fields) code += `self.app_data.update_field_selection(fields=[${fields}])\n`;
    return code;
};

pythonGenerator.forBlock['cfg_pca_preconditioning'] = function (block, generator) {
    const nBasis = Number(block.getFieldValue('nBasis'));
    if (!Number.isFinite(nBasis)) return '';
    return `self.app_data.num_basis_for_precondition = int(${Math.round(nBasis)})\n`;
};

function clusterSetup(block, generator) {
    return stylingCode(block, generator, 'seed') + stylingCode(block, generator, 'options');
}

pythonGenerator.forBlock['plot_clustering'] = function (block, generator) {
    const method = block.getFieldValue('method');
    if (!method) return 'raise RuntimeError("Clustering block: choose a method.")\n';
    return `self.block_id = ${q(generator, block.id)}\n` +
           `self.app_data.cluster_method = ${q(generator, method)}\n` +
           clusterSetup(block, generator) +
           'self.clustering.compute_clusters(data=self.require_sample(), app_data=self.app_data, max_clusters=None)\n' +
           'self.app_data.cluster_group_changed(self.require_sample(), self.style_data)\n' +
           'self.refresh_all_field_type_dropdowns()\n' +
           "self.style_data.plot_type = 'cluster map'\n" +
           "self.app_data.c_field_type = 'Cluster'\n" +
           'self.app_data.c_field = self.app_data.cluster_method\n' +
           plotTail(block, generator);
};

pythonGenerator.forBlock['plot_cluster_performance'] = function (block, generator) {
    const method = block.getFieldValue('method');
    const maxK = Number(block.getFieldValue('maxClusters'));
    if (!method) return 'raise RuntimeError("Cluster performance block: choose a method.")\n';
    return `self.block_id = ${q(generator, block.id)}\n` +
           `self.app_data.cluster_method = ${q(generator, method)}\n` +
           (Number.isFinite(maxK) ? `self.app_data.max_clusters = int(${Math.round(maxK)})\n` : '') +
           clusterSetup(block, generator) +
           'self.clustering.compute_clusters(data=self.require_sample(), app_data=self.app_data, max_clusters=self.app_data.max_clusters)\n' +
           "self.style_data.plot_type = 'cluster performance'\n" +
           plotTail(block, generator, 'cluster_performance_plot');
};

/* ---------- Style blocks (overrides only; see isStyleOverride) ---------- */

pythonGenerator.forBlock['x_axis'] = (block, g) => styleLines(block, g,
    [['xLabel', 'xlabel'], [['xLimMin', 'xLimMax'], 'xlim'], ['xScaleDropdown', 'xscale']], 'x axis');
pythonGenerator.forBlock['y_axis'] = (block, g) => styleLines(block, g,
    [['yLabel', 'ylabel'], [['yLimMin', 'yLimMax'], 'ylim'], ['yScaleDropdown', 'yscale']], 'y axis');
pythonGenerator.forBlock['z_axis'] = (block, g) => styleLines(block, g,
    [['zLabel', 'zlabel'], [['zLimMin', 'zLimMax'], 'zlim'], ['zScaleDropdown', 'zscale']], 'z axis');
pythonGenerator.forBlock['c_axis'] = (block, g) => styleLines(block, g,
    [['cLabel', 'clabel'], [['cLimMin', 'cLimMax'], 'clim'], ['cScaleDropdown', 'cscale']], 'colorbar axis');
pythonGenerator.forBlock['font'] = (block, g) => styleLines(block, g,
    [['font', 'font'], ['fontSize', 'font_size']], 'font');
pythonGenerator.forBlock['tick_direction'] = (block, g) => styleLines(block, g,
    [['tickDirectionDropdown', 'tick_dir']], 'tick direction');
pythonGenerator.forBlock['aspect_ratio'] = (block, g) => styleLines(block, g,
    [['aspectRatio', 'aspect_ratio']], 'aspect ratio');
pythonGenerator.forBlock['add_scale'] = (block, g) => styleLines(block, g,
    [['scaleColor', 'overlay_color'], ['scaleLength', 'scale_length'], ['scaleDirection', 'scale_dir']], 'scale bar');
pythonGenerator.forBlock['marker_properties'] = (block, g) => styleLines(block, g,
    [['markerSymbol', 'marker'], ['markerSize', 'marker_size'], ['markerColor', 'marker_color']], 'markers');
pythonGenerator.forBlock['transparency'] = (block, g) => styleLines(block, g,
    [['transparency', 'marker_alpha']], 'transparency');
pythonGenerator.forBlock['line_properties'] = (block, g) => styleLines(block, g,
    [['lineWidth', 'line_width'], ['lineColor', 'line_color']], 'lines');
pythonGenerator.forBlock['colormap'] = (block, g) => styleLines(block, g,
    [['colormap', 'cmap'], ['reverse', 'cbar_reverse'], ['direction', 'cbar_dir']], 'colormap');
pythonGenerator.forBlock['show_mass'] = (block, g) => styleLines(block, g,
    [['showMass', 'show_mass']], 'show mass');

pythonGenerator.forBlock['color_field'] = function (block, generator) {
    if (!isStyleOverride(block, 'field')) return '';
    return '# color field\n' +
           `self.app_data.c_field_type = ${q(generator, block.getFieldValue('fieldType'))}\n` +
           `self.app_data.c_field = ${q(generator, block.getFieldValue('field'))}\n`;
};

pythonGenerator.forBlock['color_by_cluster'] = function (block, generator) {
    if (!isStyleOverride(block, 'clusterType')) return '';
    return '# color by cluster\n' +
           "self.app_data.c_field_type = 'Cluster'\n" +
           `self.app_data.c_field = ${q(generator, block.getFieldValue('clusterType'))}\n`;
};

pythonGenerator.forBlock['color_select'] = function (block, generator) {
    return [q(generator, block.getFieldValue('colorPicker')), Order.ATOMIC];
};

// Retired from the toolbox; kept so older workflow files still generate code.
pythonGenerator.forBlock['modify_styles'] = function (block, generator) {
    return stylingCode(block, generator, 'STACK');
};

pythonGenerator.forBlock['profiling'] = function () {
    return 'raise RuntimeError("The Profiling block is not supported in workflows yet; remove it to run this workflow.")\n';
};
