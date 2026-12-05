/******************************
 * Helper Functions
 ******************************/
import * as Blockly from 'blockly/core';
import * as BlockDynamicConnection from '@blockly/block-dynamic-connection';
import { sample_ids,fieldTypeList, updateSampleIds, spot_data } from './globals';

/* ---------- Category/role color + tooltip decorator ---------- */

const CAT_HUE = Object.freeze({
  GLOBAL: 360,           // Global Settings
  FILE_IO: 60,           // File I/O
  SAMPLES: 180,          // Samples & fields
  IMAGE_PROCESSING: 260, // Image Processing
  PLOT: 285,             // Plot
  MULTI: 200,            // Multidimensional
  STYLE: 300             // Style
});

// Subtle hue tweaks per "functionality role"
const ROLE_SHIFT = Object.freeze({
  ENTRY:   0,    // main/entry blocks
  OPTIONS: -10,  // option/config blocks
  STYLING: +15,  // styling chain blocks
  AUX:     +30,  // helpers
  DATA:    -20   // io/data blocks
});
// Category hues (base colors)
// Convert HSL to hex so we can feed setColour a hex for a consistent look
function hslToHex(h, s = 60, l = 50) {
  // h: 0..360, s/l: 0..100
  const _s = s/100, _l = l/100;
  const c = (1 - Math.abs(2*_l - 1)) * _s;
  const hh = (h % 360) / 60;
  const x = c * (1 - Math.abs((hh % 2) - 1));
  let r=0,g=0,b=0;
  if (0 <= hh && hh < 1) [r,g,b] = [c,x,0];
  else if (1 <= hh && hh < 2) [r,g,b] = [x,c,0];
  else if (2 <= hh && hh < 3) [r,g,b] = [0,c,x];
  else if (3 <= hh && hh < 4) [r,g,b] = [0,x,c];
  else if (4 <= hh && hh < 5) [r,g,b] = [x,0,c];
  else if (5 <= hh && hh < 6) [r,g,b] = [c,0,x];
  const m = _l - c/2;
  const R = Math.round((r+m)*255);
  const G = Math.round((g+m)*255);
  const B = Math.round((b+m)*255);
  const toHex = v => v.toString(16).padStart(2,'0');
  return `#${toHex(R)}${toHex(G)}${toHex(B)}`;
}

export function decorateBlock(type, { category, role = 'ENTRY', tooltip = '' } = {}) {
  const def = Blockly.Blocks[type];
  if (!def || typeof def.init !== 'function') return;

  const originalInit = def.init;
  def.init = function() {
    originalInit.call(this);

    // Color
    const baseHue  = CAT_HUE[category] ?? null;
    const hueShift = ROLE_SHIFT[role] ?? 0;
    if (typeof baseHue === 'number') {
      const finalHue = (baseHue + hueShift + 360) % 360;
      const hex = hslToHex(finalHue, 62, 54); // pleasant saturation/light
      this.setColour(hex);
      this.$$category = category;
      this.$$role = role;
    }

    // Tooltip (only if empty/undefined)
    const currentTip =
      (typeof this.getTooltip === 'function' ? this.getTooltip() : null) ||
      this.tooltip_ || this.tooltip;
    if (!currentTip || String(currentTip).trim() === '') {
      const fallback = tooltip || `Block: ${type.replace(/_/g, ' ')}`;
      this.setTooltip(fallback);
    }
  };
}

/* ---------- Sample ID guard for certain blocks ---------- */

// Put this near your Blockly setup

// ========== Exposing update functions for Python-side call ==========

// Function: Update Sample Dropdown with IDs
function updateSampleDropdown(sampleIds) {
    // Store sample IDs in the global variable used by select_samples' menu
    updateSampleIds(sampleIds);
    const workspace = Blockly.getMainWorkspace();

    // Refresh select_samples blocks: keep a chosen sample (even one that is
    // not loaded right now); fill in the first sample only if none is chosen.
    workspace.getAllBlocks(false).forEach(function(block) {
        if (block.type !== 'select_samples') return;
        const dropdownField = block.getField('SAMPLE_IDS');
        if (!dropdownField) return;
        const current = dropdownField.getValue();
        if ((!current || current === 'NONE') && sampleIds.length) {
            dropdownField.setValue(sampleIds[0]);
        }
        dropdownField.forceRerender?.();
    });

    // Field/field-type options depend on the loaded data
    refreshAllFieldTypeDropdowns(workspace);
}
window.updateSampleDropdown = updateSampleDropdown;

// Global function to refresh the analyteSavedListsDropdown or fieldSavedListsDropdown
function refreshListsDropdown(type) {
    let blockType, selectorValueName, savedListDropdownName;
    if (type === "analyte"){
        blockType = 'select_analytes';
        selectorValueName = 'analyteSelectorDropdown';
        savedListDropdownName = 'analyteSavedListsDropdown';
    }
    else if (type === "field"){
        blockType = 'select_fields';
        selectorValueName = 'fieldSelectorDropdown';
        savedListDropdownName = 'fieldSavedListsDropdown';
    }

    // Iterate through all blocks to find the relevant ones
    Blockly.getMainWorkspace().getAllBlocks().forEach(function(block) {
        if (block.type === blockType) {
            const selectorValue = block.getFieldValue(selectorValueName);
            if (selectorValue === 'Saved lists') {
                const savedListDropdown = block.getField(savedListDropdownName);
                const currentSelection = savedListDropdown ? savedListDropdown.getValue() : null;
                updateSavedListsDropdown(currentSelection, block, type);
            }
        }
    });
}

/**
 * Common handler for dropdown changes (Analyzer/Field selector)
 * @param {*} newValue 
 * @param {*} block 
 * @param {*} type 
 * @returns {*} newValue
 */
export function listSelectorChanged(newValue, block, type) {
    // Show or hide the “Saved list” dropdown
    const savedListsInput = block.getInput('SAVED_LISTS');
    if (newValue === 'Saved lists') {
        savedListsInput.setVisible(true);
        // Get current selection if any
        const savedListDropdown = block.getField(type + 'SavedListsDropdown');
        const currentSelection = savedListDropdown ? savedListDropdown.getValue() : null;
        updateSavedListsDropdown(currentSelection, block, type);
    } else {
        savedListsInput.setVisible(false);
    }
    // Re-render block to reflect new visibility
    block.render();
    return newValue;
}

/**
 * Common function to update the “Saved lists” dropdown
 * @param {*} selectedValue 
 * @param {*} block 
 * @param {*} type 
 */
function updateSavedListsDropdown(selectedValue, block, type) {
    // Example: pass 'analyte' or 'field' as an argument
    window.blocklyBridge.getSavedLists(type)
        .then((response) => {
            // Format response into the [[label, value], ...] form
            const options = response.map(option => [option, option]);
            const dropdownField = block.getField(type + 'SavedListsDropdown');
            if (dropdownField) {
                dropdownField.menuGenerator_ = options;
                // Try to preserve previously selected value
                if (selectedValue && options.some(opt => opt[1] === selectedValue)) {
                    dropdownField.setValue(selectedValue);
                } else if (options.length > 0) {
                    dropdownField.setValue(options[0][1]);
                }
                dropdownField.forceRerender();
            }
        })
        .catch(error => {
            console.error(`Error fetching saved ${type} lists:`, error);
        });
}

// Make sure they’re accessible globally if needed
window.refreshListsDropdown = refreshListsDropdown;
window.updateSavedListsDropdown = updateSavedListsDropdown;



/**
 * Global function to refresh the analyteSavedListsDropdown
 */
function refreshCustomFieldListsDropdown() {
    // Iterate through all blocks to find 'select_analytes' blocks
    Blockly.getMainWorkspace().getAllBlocks().forEach(function(block) {
        if (block.type === 'select_custom_lists') {
            // Get the current selection
            const analyteSelectorValue = block.getFieldValue('fieldSelectorDropdown');
            if (analyteSelectorValue === 'Saved lists') {
                const savedListDropdown = block.getField('fieldSavedListsDropdown');
                const currentSelection = savedListDropdown ? savedListDropdown.getValue() : null;
                // Update the saved lists dropdown while preserving selection
                block.updateSavedListsDropdown(currentSelection);
            }
        }
    });
}

window.refreshCustomFieldListsDropdown = refreshCustomFieldListsDropdown;

/**
 * Updates the field type list
 * @param {*} newFieldTypeList 
 */
function updateFieldTypeList(newFieldTypeList) {
    // Clear the existing array
    fieldTypeList.length = 0;

    // Populate with new values
    newFieldTypeList.forEach(item => fieldTypeList.push([item, item]));

    // Update the dropdown options in existing blocks
    const blocks = Blockly.getMainWorkspace().getAllBlocks();
    for (const block of blocks) {
        // If the block has a field named 'fieldType'
        const field = block.getField('fieldType');
        if (field) {
            // Get the currently selected value
            const currentValue = field.getValue();
            // Update the field's options
            //field.setOptions(fieldTypeList); #automatically updated
            // If the current value is still in the options, keep it selected
            const values = fieldTypeList.map(option => option[1]);
            if (values.includes(currentValue)) {
                field.setValue(currentValue);
            } else {
                // Else set to the first option
                field.setValue(values[0]);
            }
        }
    }
}
window.updateFieldTypeList = updateFieldTypeList;

// =========================================================================

// ========== Blockly-side functions ==========

/**
 * Updates the FieldType dropdown for a given axis (ax=3 for C) and plot type.
 * Also triggers update of the Field dropdown.
 * @param {Blockly.Block} block 
 * @param {string} plotType 
 * @param {string} axisNum  // 'x', 'y','z', 'c'
 * @param {string} fieldTypeName  // e.g., 'fieldType' 
 * @param {string} fieldName
 */
export function updateFieldTypeDropdown(block, plotType, axisNum='c', fieldTypeName, fieldName) {
    if (!window.blocklyBridge) return;
    window.blocklyBridge.getFieldTypeList(axisNum.toString(), plotType).then((response) => {
        if (block.disposed) return;
        const options = (response || []).map(option => [option, option]);
        const fieldTypeDropdown = block.getField(fieldTypeName);
        // No data loaded yet: keep whatever the block holds (e.g. a value
        // from a saved workflow) rather than clearing it.
        if (!fieldTypeDropdown || options.length === 0) return;

        // Keep a chosen value even if this data doesn't offer it: running then
        // reports the missing field instead of silently plotting another.
        const current = fieldTypeDropdown.getValue();
        fieldTypeDropdown.menuGenerator_ = options;
        const selected = current ? current : options[0][1];
        fieldTypeDropdown.setValue(selected);
        fieldTypeDropdown.forceRerender?.();
        // Refresh the matching field list for the type actually selected
        if (fieldName) updateFieldDropdown(block, selected, fieldName);
    }).catch(error => {
        console.error('Error fetching field type list:', error);
    });
}

/**
 * Updates the Field dropdown for a given fieldType (which must be set!).
 * Keeps the current selection if it's still valid; otherwise selects the
 * first field. Leaves the value alone if no fields are available yet.
 *
 * @param {Blockly.Block} block 
 * @param {string} fieldTypeValue - e.g., 'Analyte'
 * @param {string} fieldName      - name of the dropdown field, e.g., 'field'
 */
export function updateFieldDropdown(block, fieldTypeValue, fieldName) {
    const typeValue = fieldTypeValue || block.getFieldValue('fieldType');
    if (!typeValue || !window.blocklyBridge) return;

    window.blocklyBridge.getFieldList(typeValue).then((response) => {
        if (block.disposed) return;
        const options = (response || []).map(option => [option, option]);
        const dd = block.getField(fieldName);
        if (!dd || options.length === 0) return;

        dd.menuGenerator_ = options;
        const current = dd.getValue();
        const validValues = new Set(options.map(o => o[1]));
        // Reset the field only when the user switched to a different field
        // type; on (re)population keep the chosen field.
        const typeChanged = dd.__fieldType !== undefined && dd.__fieldType !== typeValue;
        dd.__fieldType = typeValue;
        if (!current || (typeChanged && !validValues.has(current))) {
            dd.setValue(options[0][1]);
        }
        dd.forceRerender?.();
    }).catch(error => {
        console.error('Error fetching field list:', error);
    });
}


/**
 * Update all fieldType dropdowns in the given workspace.
 *
 * This should be called after clustering or dimensional reduction,
 * to refresh fieldType choices for all relevant blocks.
 *
 * @param {Blockly.Workspace} workspace - The Blockly workspace.
 */
export function refreshAllFieldTypeDropdowns(workspace) {
    if (!workspace) return;

    const blocks = workspace.getAllBlocks(false); // false = include children
    blocks.forEach(block => {
        // Collect possible fieldType names (plot_map, plot_histogram, plot_biplot, ternary, etc.)
        const fieldTypeNames = [
            'fieldType',
            'fieldTypeX',
            'fieldTypeY',
            'fieldTypeZ'
        ];

        fieldTypeNames.forEach(ftName => {
            const fieldTypeDropdown = block.getField(ftName);
            if (fieldTypeDropdown) {
                // Figure out axis mapping from name
                // default 'c'; a block whose single field dropdown is on another
                // axis (e.g. histogram: 'x') says so via block.fieldTypeAxis
                let axis = block.fieldTypeAxis || 'c';
                if (ftName.endsWith('X')) axis = 'x';
                if (ftName.endsWith('Y')) axis = 'y';
                if (ftName.endsWith('Z')) axis = 'z';

                // Each block defines its own plotType
                const plotType = block.plotType || 'field map';

                updateFieldTypeDropdown(
                    block,
                    plotType,
                    axis,
                    ftName,
                    ftName.replace('fieldType', 'field') // guess field name key
                );
            }
        });
    });
}

window.refreshAllFieldTypeDropdowns = refreshAllFieldTypeDropdowns;

function getPlotParent(block) {
  /** Returns the plot-producing parent block, or null. */
  const prev = block.getPreviousBlock();
  return prev && typeof prev.plotName !== 'undefined' ? prev : null;
}

// helper_functions.js

/**
 * Initialize the "directory" field of the save_plot block with the app's selected directory,
 * using the Qt bridge if available. If the bridge call is synchronous, use its return value;
 * if it returns a Promise, resolve it; otherwise fall back to ".". Also triggers a preview update.
 *
 * @param {Blockly.Block} block - The save_plot block instance.
 */
export function setDefaultSaveDir(block) {
  const field = block.getField('DIRECTORY');

  const setAndPreview = (dir) => {
    if (field) {
      const cur = field.getValue();
      if (!cur || cur === 'path/to/folder') {
        field.setValue(dir || '.');
      }
    }
    updateSavePlotPreview(block);
  };

  try {
    const bridge = window.blocklyBridge;
    if (bridge && typeof bridge.getSelectedDir === 'function') {
      const res = bridge.getSelectedDir(); // may be string or Promise
      if (res && typeof res.then === 'function') {
        res.then(setAndPreview).catch(() => setAndPreview('.'));
      } else {
        setAndPreview(res || '.');
      }
    } else {
      setAndPreview('.');
    }
  } catch (_) {
    setAndPreview('.');
  }
}

/**
 * Compute and render live preview strings for the figure and data output paths
 * based on the block's current field values (directory, basename, toggles, types).
 *
 * @param {Blockly.Block} block - The save_plot block instance.
 */
export function updateSavePlotPreview(block) {
  const dir      = (block.getFieldValue('DIRECTORY') || '.').trim();
  const parent = getPlotParent(block);
  
  const baseFld = block.getField('BASENAME');
  let baseName  = (baseFld ? baseFld.getValue() : '').trim();

  // If empty, auto-fill from parent (if any)
  if (!baseName && parent) {
    baseName = parent.plotName || 'plot';
    if (baseFld) baseFld.setValue(baseName);
  }
  if (!baseName) baseName = 'plot';


  const saveFig  = block.getFieldValue('SAVE_FIGURE') === 'TRUE';
  const figType  = (block.getFieldValue('FIG_TYPE')   || 'png').trim();
  const saveData = block.getFieldValue('SAVE_DATA')   === 'TRUE';
  const dataType = (block.getFieldValue('DATA_TYPE')  || 'csv').trim();

  const baseDir  = dir || '.';
  const figPath  = saveFig  ? `./figures/${baseName}.${figType}` : '—';
  const dataPath = saveData ? `./data/${baseName}.${dataType}`   : '—';

  const figPrev  = block.getField('FIG_PREVIEW');
  const dataPrev = block.getField('DATA_PREVIEW');
  
  if (figPrev && typeof figPrev.setValue === 'function')  figPrev.setValue(figPath);
  if (dataPrev && typeof dataPrev.setValue === 'function') dataPrev.setValue(dataPath);

  // Warn/disable if not connected to a plot
  const ok = !!parent;
  block.setWarningText(ok ? null : 'Attach directly under a plot block.');
}


/**
 * Function to add default styling blocks
 * @param {*} block 
 * @param {*} workspace 
 * @param {*} defaultBlocks 
 */
export function addDefaultStylingBlocks(block, workspace, defaultBlocks) {
    // Deferred: when a block is deserialized (opening a workflow file), its
    // saved styling chain is attached only after init() returns. Adding the
    // defaults synchronously used to duplicate that chain on every load.
    setTimeout(() => {
        if (block.isDeadOrDying?.() || block.disposed || block.isInFlyout) return;
        const input = block.getInput('styling');
        if (!input || !input.connection || input.connection.targetBlock()) return;

        let lastConnection = input.connection;
        defaultBlocks.forEach(blockType => {
            const newBlock = workspace.newBlock(blockType);
            newBlock.initSvg();
            newBlock.render();
            newBlock.previousConnection.connect(lastConnection);
            lastConnection = newBlock.nextConnection;
        });
        updateStylingChain(block);
    }, 0);
}


// ========== Style overrides ==========
//
// Style blocks are auto-filled with the plot's current defaults (see
// updateStylingChain). Only values the user changed away from those defaults
// are applied when the workflow runs, so untouched fields keep following each
// sample's own defaults (e.g. axis limits inside a sample loop).
// `block.autoValues` holds the last auto-filled value of each field and is
// saved with the workflow (see trackStyleDefaults).

/**
 * Give style block types auto-value tracking: record initial field values and
 * persist `autoValues` through save/load.
 * @param {string[]} types Block type names.
 */
export function trackStyleDefaults(types) {
    types.forEach(type => {
        const def = Blockly.Blocks[type];
        if (!def || def.__tracksStyleDefaults) return;
        const originalInit = def.init;
        def.init = function () {
            originalInit.call(this);
            this.autoValues = {};
            for (const input of this.inputList) {
                for (const field of input.fieldRow) {
                    if (field.name && field.EDITABLE) this.autoValues[field.name] = field.getValue();
                }
            }
        };
        def.saveExtraState = function () {
            return {autoValues: this.autoValues || {}};
        };
        def.loadExtraState = function (state) {
            this.autoValues = Object.assign({}, this.autoValues, (state && state.autoValues) || {});
        };
        def.__tracksStyleDefaults = true;
    });
}

/**
 * Whether `name` holds a user override (differs from its auto-filled value).
 * @param {Blockly.Block} block
 * @param {string} name Field name.
 * @returns {boolean}
 */
export function isStyleOverride(block, name) {
    const value = block.getFieldValue(name);
    if (value === null || value === undefined || value === '') return false;
    const auto = block.autoValues ? block.autoValues[name] : undefined;
    return auto === undefined || String(value) !== String(auto);
}

/**
 * Auto-fill a style field with a default, unless the user has overridden it.
 * @param {Blockly.Block} block
 * @param {string} name Field name.
 * @param {*} value Default value from Python.
 */
function setAutoValue(block, name, value) {
    if (value === null || value === undefined) return;
    if (!block.getField(name)) return;
    block.autoValues = block.autoValues || {};
    const overridden = isStyleOverride(block, name);
    const previous = block.getFieldValue(name);
    block.setFieldValue(value, name);
    // store what the field actually holds (fields normalise values, e.g. numbers)
    block.autoValues[name] = block.getFieldValue(name);
    if (overridden) block.setFieldValue(previous, name);
}


/**
 * Retrieve an array of all blocks connected to the 'Styling' input
 * in a linear chain (via next/previous statements).
 * @param {Blockly.Block} plotBlock - The main block that has a 'Styling' statement input.
 * @return {Blockly.Block[]} Array of connected blocks.
 */
function getConnectedBlocks(plotBlock, blockName) {
    // 1) Get the 'Styling' input object
    const connectedInput = plotBlock.getInput(blockName);
    if (!connectedInput) {
      // Input not found; perhaps the block doesn't have a 'Styling' input?
      console.warn("No 'Styling' input found on block:", plotBlock);
      return [];
    }
    
    // 2) Get the top-most connected block on this input
    const firstBlock = connectedInput.connection
      ? connectedInput.connection.targetBlock()
      : null;
  
    // 3) Traverse the chain of connected blocks
    const connectedBlocks = [];
    let currentBlock = firstBlock;
    while (currentBlock) {
      connectedBlocks.push(currentBlock);
      currentBlock = currentBlock.getNextBlock();
    }
  
    return connectedBlocks;
}


/**
 * Helper function: check if the block with given blockId is in
 * the chain of blocks connected under a statement input.
 * @param {Blockly.Block} chainRoot - The topmost block attached to the statement input.
 * @param {string} blockId - The ID of the block to look for.
 */
export function isBlockInChain(chainRoot, blockId) {
    let currentBlock = chainRoot;
    while (currentBlock) {
      if (currentBlock.id === blockId) {
        return true;
      }
      currentBlock = currentBlock.getNextBlock();
    }
    return false;
  }

/**
 * 
 * @param {*} plotBlock 
 */
export function updateHistogramOptions(plotBlock) {
    // 1) Get the first block connected to "histogramOptions".
    const histogramOptions = getConnectedBlocks(plotBlock, 'histogramOptions');
    const field = plotBlock.field;
    const fieldType = plotBlock.fieldType;
    const histType = plotBlock.histType;
    const histNumBins = plotBlock.histNumBins;
    if (!(field == "" || fieldType == "")){
        // 2) Fetch histogram range via the bridge.
        window.blocklyBridge.getHistogramRange(fieldType, field, histType, histNumBins, (range) => {
            if (range === undefined || range === null) {
                console.error('Histogram range not available.');
                return;
            }

            // 3) Traverses the chain of histogramOptions blocks
            for (const block of histogramOptions) {
                // 4) Identify the block by type and update it
                switch (block.type) {
                    case 'histogram_options':
                        updateBinWidthAndNBins(block, range);
                        break;
                }
            }
        });
    }
}
  
/**
 * 
 * @param {*} block 
 * @param {*} range 
 */
function updateBinWidthAndNBins(block, range) {
    if (range <= 0) {
      console.warn("Histogram range is invalid or zero in size:", range);
      return;
    }
  
    // Store the range so the block's onChange can see it
    block.histRange = range;
  
    // Suppose we pick the user’s existing nBins, or default to 10 if none
    let nBinsVal = parseFloat(block.getFieldValue('nBins')) || 10;
    // Recompute binWidth
    let binWidthVal = range / nBinsVal;
  
    // Set them on the block
    block.setFieldValue(String(nBinsVal), 'nBins');
    block.setFieldValue(String(binWidthVal), 'binWidth');
  }
  
/**
 * Retrieve and update all blocks connected to the "Styling" input.
 * @param {Blockly.Block} block - The plot_compatibility block instance.
 * @param {str} fieldName - The field name to update.
 */
export function updateNDimListDropdown(block, fieldName) {
    const fld = block.getField(fieldName);
    if (!fld || !window.blocklyBridge) return;
    // Analyte sets known to Python (AppData.ndim_list_dict keys)
    window.blocklyBridge.getNDimAnalyteSets().then((keys) => {
        if (block.disposed || !keys || !keys.length) return;
        fld.menuGenerator_ = keys.map(k => [k, k]);
        const current = fld.getValue();
        if (!current || !keys.includes(current)) fld.setValue(keys[0]);
        fld.forceRerender?.();
    });
}
  


/**
 * Retrieve and update all blocks connected to the "Styling" input.
 * @param {Blockly.Block} plotMapBlock - The plot_map block instance.
 */
export function updateStylingChain(plotBlock) {
    // 1) Get the first block connected to "Styling".
    const stylingBlocks = getConnectedBlocks(plotBlock, 'styling');
    const plotType = plotBlock.plotType
    const argDict = plotBlock.argDict
    // If you want to explicitly set the plotType:
    // this.plotType = 'field map';
  
    // 2) Call the style widgets function with the current plotType.
    window.blocklyBridge.invokeSetStyleWidgets(JSON.stringify(argDict), (styleStr) => {
      // 3a) Check if the style dictionary is empty
      const style = JSON.parse(styleStr);
      if (style.constructor === Object && Object.keys(style).length === 0) {
        return; // no data loaded yet: nothing to fill in
      } else {
        console.log('updating styles');
        
        // Store the style object in styleDict for clarity.
        let styleDict = style;
        
        // 3b) Traverse the chain of styling blocks
        for (const block of stylingBlocks) {
          // 3c) Identify the block by type and update
          switch (block.type) {
            case 'x_axis':
              updateXAxisBlock(block, styleDict);
              break;
            case 'y_axis':
              updateYAxisBlock(block, styleDict);
              break;
            case 'z_axis':
              updateZAxisBlock(block, styleDict);
              break;
            case 'c_axis':
              updateCAxisBlock(block, styleDict);
              break;
            case 'font':
              updateFontBlock(block, styleDict);
              break;
            case 'tick_direction':
              updateTickDirectionBlock(block, styleDict);
              break;
            case 'aspect_ratio':
              updateAspectRatioBlock(block, styleDict);
              break;
            case 'coloring':
              updateColormapBlock(block, styleDict);
              break;
            case 'add_scale':
              updateAddScaleBlock(block, styleDict);
              break;
            case 'marker_properties':
              updateMarkerPropertiesBlock(block, styleDict);
              break;
            case 'transparency':
                updateTransparencyBlock(block, styleDict);
                break;
            case 'line_properties':
              updateLinePropertiesBlock(block, styleDict);
              break;
            case 'color_field':
              updateColorFieldBlock(block, styleDict);
              break;
            case 'colormap':
              updateColormapBlock(block, styleDict);
              break;
            case 'show_mass':
              updateShowMassBlock(block, styleDict);
              break;
            case 'color_by_cluster':
              updateColorByClusterBlock(block, styleDict);
              break;
            default:
              // Optionally handle unsupported block types
              console.warn('Unsupported styling block:', block.type);
          }
        }
      }
    });
}
// Expose updateStylingChain function to Python
window.updateStylingChain = updateStylingChain;

/**
 * 
 * @param {*} block 
 * @param {*} style 
 */ 
function updateXAxisBlock(block, style) {
// e.g. style might contain:
// {
//   "XLabel": "X Axis Title",
//   "XLim": ["0", "100"],   // an array: [min, max]
//   "XScale": "linear"
// }
if (style['XLabel'] !== undefined) {
    setAutoValue(block, 'xLabel', style['XLabel']);
}
if (style['XLim'] && Array.isArray(style['XLim'])) {
    setAutoValue(block, 'xLimMin', style['XLim'][0]);
    setAutoValue(block, 'xLimMax', style['XLim'][1]);
}
if (style['XScale'] !== undefined) {
    setAutoValue(block, 'xScaleDropdown', style['XScale']);
}
block.render();
}

/**
 * 
 * @param {*} block 
 * @param {*} style 
 */
function updateYAxisBlock(block, style) {
// e.g. style might contain:
// {
//   "YLabel": "Y Axis Title",
//   "YLim": ["0", "100"],
//   "YScale": "log"
// }
if (style['YLabel'] !== undefined) {
    setAutoValue(block, 'yLabel', style['YLabel']);
}
if (style['YLim'] && Array.isArray(style['YLim'])) {
    setAutoValue(block, 'yLimMin', style['YLim'][0]);
    setAutoValue(block, 'yLimMax', style['YLim'][1]);
}
if (style['YScale'] !== undefined) {
    setAutoValue(block, 'yScaleDropdown', style['YScale']);
}
block.render();
}

/**
 * 
 * @param {*} block 
 * @param {*} style 
 */
function updateZAxisBlock(block, style) {
// e.g. style might contain:
// {
//   "ZLabel": "Z Axis Title",
//   "ZLim": ["0", "100"],
//   "ZScale": "linear"
// }
if (style['ZLabel'] !== undefined) {
    setAutoValue(block, 'zLabel', style['ZLabel']);
}
if (style['ZLim'] && Array.isArray(style['ZLim'])) {
    setAutoValue(block, 'zLimMin', style['ZLim'][0]);
    setAutoValue(block, 'zLimMax', style['ZLim'][1]);
}
if (style['ZScale'] !== undefined) {
    setAutoValue(block, 'zScaleDropdown', style['ZScale']);
}
block.render();
}

/**
 * 
 * @param {*} block 
 * @param {*} style 
 */
function updateCAxisBlock(block, style) {
// e.g. style might contain:
// {
//   "CLabel": "Concentration",
//   "CLim": ["0", "500"],
//   "CScale": "log"
// }
if (style['CLabel'] !== undefined) {
    setAutoValue(block, 'cLabel', style['CLabel']);
}
if (style['CLim'] && Array.isArray(style['CLim'])) {
    setAutoValue(block, 'cLimMin', style['CLim'][0]);
    setAutoValue(block, 'cLimMax', style['CLim'][1]);
}
if (style['CScale'] !== undefined) {
    setAutoValue(block, 'cScaleDropdown', style['CScale']);
}
block.render();
}


function updateFontBlock(block, style) {
// e.g. style might contain:
// {
//   "FontName": "Arial",
//   "FontSize": 12
// }
if (style['Font'] !== undefined) {
    setAutoValue(block, 'font', style['Font']);
}
if (style['FontSize'] !== undefined) {
    setAutoValue(block, 'fontSize', String(style['FontSize']));
}
block.render();
}


function updateTickDirectionBlock(block, style) {
// e.g. style might contain:
// { "TickDir": "out" }
if (style['TickDir'] !== undefined) {
    setAutoValue(block, 'tickDirectionDropdown', style['TickDir']);
}
block.render();
}


function updateAspectRatioBlock(block, style) {
// e.g. style might contain:
// {
//   "AspectRatio": "1.0",
//   "TickDir": "in"
// }
if (style['AspectRatio'] !== undefined) {
    setAutoValue(block, 'aspectRatio', String(style['AspectRatio']));
}
block.render();
}


function updateAddScaleBlock(block, style) {
// e.g. style might contain:
// {
//   "ScaleColor": "#FF0000",
//   "ScaleUnits": "m",
//   "ScaleLength": "50",
//   "ScaleDirection": "horizontal"
// }
if (style['OverlayColor'] !== undefined) {
    setAutoValue(block, 'scaleColor', style['OverlayColor']);
}
if (style['ScaleUnits'] !== undefined) {
    setAutoValue(block, 'scaleUnits', style['ScaleUnits']);
}
if (style['ScaleLength'] !== undefined && style['ScaleLength'] !== null) {
    setAutoValue(block, 'scaleLength', String(style['ScaleLength']));
}
if (style['ScaleDir'] !== undefined) {
    setAutoValue(block, 'scaleDirection', style['ScaleDir']);
}
block.render();
}


function updateMarkerPropertiesBlock(block, style) {
// e.g. style might contain:
// {
//   "MarkerSymbol": "circle",
//   "MarkerSize": 8,
//   "MarkerColor": "#FFFF00",
//   "MarkerAlpha": 0.5  // if you want transparency
// }
if (style['Marker'] !== undefined) {
    setAutoValue(block, 'markerSymbol', style['Marker']);
}
if (style['MarkerSize'] !== undefined) {
    setAutoValue(block, 'markerSize', String(style['MarkerSize']));
}
if (style['MarkerColor'] !== undefined) {
    setAutoValue(block, 'markerColor', style['MarkerColor']);
}
// If you handle marker alpha:
// setAutoValue(block, 'transparency', String(style['MarkerAlpha']));
block.render();
}

function updateTransparencyBlock(block, style) {
    // e.g. style might contain:
    // {
    //   "MarkerAlpha": 0.5  // if you want transparency
    // }
    if (style['MarkerAlpha'] !== undefined) {
        setAutoValue(block, 'transparency', String(style['MarkerAlpha']));
    }
    block.render();
    }


function updateLinePropertiesBlock(block, style) {
// e.g. style might contain:
// {
//   "LineWidth": 2,
//   "LineColor": "#00FF00"
// }
if (style['LineWidth'] !== undefined) {
    setAutoValue(block, 'lineWidth', String(style['LineWidth']));
}
if (style['LineColor'] !== undefined) {
    setAutoValue(block, 'lineColor', style['LineColor']);
}
block.render();
}


function updateColorFieldBlock(block, style) {
// e.g. style might contain:
// {
//   "ColorFieldType": "typeA",
//   "ColorFieldOption": "option1"
// }
if (style['ColorFieldType'] !== undefined) {
    setAutoValue(block, 'fieldType', style['ColorFieldType']);
}
if (style['ColorFieldOption'] !== undefined) {
    setAutoValue(block, 'field', style['ColorFieldOption']);
}
block.render();
}


function updateColormapBlock(block, style) {
// e.g. style might contain:
// {
//   "ColormapName": "viridis",
//   "Reverse": true,
//   "Direction": "vertical"
// }
if (style['Colormap'] !== undefined) {
    setAutoValue(block, 'colormap', style['Colormap']);
}
if (style['CbarReverse'] !== undefined) {
    // FieldCheckbox expects "TRUE" or "FALSE"
    const checkboxVal = style['CbarReverse'] ? 'TRUE' : 'FALSE';
    setAutoValue(block, 'reverse', checkboxVal);
}
if (style['CbarDir'] !== undefined) {
    setAutoValue(block, 'direction', style['CbarDir']);
}
block.render();
}


function updateShowMassBlock(block, style) {
// e.g. style might contain:
// {
//   "ShowMass": true
// }
if (style['ShowMass'] !== undefined) {
    const checkboxVal = style['ShowMass'] ? 'TRUE' : 'FALSE';
    setAutoValue(block, 'showMass', checkboxVal);
}
block.render();
}

function updateColorByClusterBlock(block, style) {
// e.g. style might contain:
// {
//   "ClusterType": "cluster1"
// }
if (style['ClusterType'] !== undefined) {
    setAutoValue(block, 'clusterType', style['ClusterType']);
}
block.render();
}




// Function to update fields based on plot type in style blocks
function updateFieldsBasedOnPlotType(plotType, block) {
    switch (plotType) {
        case 'field map' | 'gradient map':
                // Reset all fields to default visibility and enabled state
            switch (block.type){
                case 'axisAndLabels':
                    block.getField('xLabel').setVisible(false);
                    block.getField('xLimMin').setVisible(true);
                    block.getField('xLimMax').setVisible(true);
                    block.getField('xScaleDropdown').setVisible(false);
                    block.getField('yLabel').setVisible(false);
                    block.getField('yLimMin').setVisible(true);
                    block.getField('yLimMax').setVisible(true);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(false);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(true);
                    block.getField('scaleLocation').setVisible(true);
                    block.getField('scaleLength').setVisible(true);
                    block.getField('overlayColor').setVisible(true);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    if (spot_data){
                        block.getField('symbol').setVisible(true);
                        block.getField('size').setVisible(true);
                        block.getField('symbolColor').setVisible(true);
                        block.getField('transparency').setVisible(true);
                    }
                    else{
                        block.getField('symbol').setVisible(false);
                        block.getField('size').setVisible(false);
                        block.getField('symbolColor').setVisible(false);
                        block.getField('transparency').setVisible(false);
                    }

                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(true);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(true);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(true);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            };
        case 'correlation' | 'vectors':
            switch (block.type){
                case 'axis_and_labels':
                    block.getField('xLabel').setVisible(false);
                    block.getField('xLimMin').setVisible(false);
                    block.getField('xLimMax').setVisible(false);
                    block.getField('xScaleDropdown').setVisible(false);
                    block.getField('yLabel').setVisible(false);
                    block.getField('yLimMin').setVisible(false);
                    block.getField('yLimMax').setVisible(false);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(true);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(false);
                    block.getField('scaleLocation').setVisible(false);
                    block.getField('scaleLength').setVisible(false);
                    block.getField('overlayColor').setVisible(false);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    block.getField('symbolColor').setVisible(false);
                    block.getField('transparency').setVisible(false);
                    // Line properties
                    block.getField('lineWidth').setVisible(false);
                    block.getField('lineColor').setVisible(false);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    if (plotType ==='correlation'){
                        block.getField('colorByField').setVisible(true);
                        if (block.getFieldValue('colorByField') == 'cluster'){
                            block.getField('field').setVisible(true);
                        }
                        else{
                            block.getField('field').setVisible(false);
                        }
                    }
                    else {
                        block.getField('colorByField').setVisible(false);
                        block.getField('field').setVisible(false);
                    }
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(false);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(false);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(false);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            }
        case 'histogram':
            switch (block.type){
                case 'axis_and_labels':
                    block.getField('xLabel').setVisible(true);
                    block.getField('xLimMin').setVisible(true);
                    block.getField('xLimMax').setVisible(true);
                    block.getField('xScaleDropdown').setVisible(true);
                    block.getField('yLabel').setVisible(true);
                    block.getField('yLimMin').setVisible(true);
                    block.getField('yLimMax').setVisible(true);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(true);
                    block.getField('tickDirectionDropdown').setVisible(true);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(false);
                    block.getField('scaleLocation').setVisible(false);
                    block.getField('scaleLength').setVisible(false);
                    block.getField('overlayColor').setVisible(false);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    
                    block.getField('transparency').setVisible(true);
                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    if (block.getFieldValue('colorByField') == 'none'){
                        block.getField('field').setVisible(false);
                        block.getField('cBarDirection').setVisible(false);
                        block.getField('symbolColor').setVisible(false);
                    }
                    else{
                        block.getField('field').setVisible(true);
                        block.getField('cBarDirection').setVisible(true);
                        block.getField('symbolColor').setVisible(true);
                    }
                    block.getField('field').setVisible(false);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(false);
                    block.getField('reverse').setVisible(false);
                    block.getField('cScale').setVisible(false);
                    block.getField('cLimMin').setVisible(false);
                    block.getField('cLimMax').setVisible(false);
                    block.getField('cBarLabel').setVisible(false);
                    block.getField('cBarDirection').setVisible(false);
                    break;
            }
        case 'scatter' | 'PCA scatter':
            switch (block.type){
                case 'axis_and_labels':
                    if (plotType ==='scatter'){
                        block.getField('xLabel').setVisible(true);
                        block.getField('xLimMin').setVisible(true);
                        block.getField('xLimMax').setVisible(true);
                        block.getField('xScaleDropdown').setVisible(true);
                        block.getField('yLabel').setVisible(true);
                        block.getField('yLimMin').setVisible(true);
                        block.getField('yLimMax').setVisible(true);
                        block.getField('yScaleDropdown').setVisible(true);
                    }
                    else{
                        block.getField('xLabel').setVisible(true);
                        block.getField('xLimMin').setVisible(false);
                        block.getField('xLimMax').setVisible(false);
                        block.getField('xScaleDropdown').setVisible(false);
                        block.getField('yLabel').setVisible(true);
                        block.getField('yLimMin').setVisible(false);
                        block.getField('yLimMax').setVisible(false);
                        block.getField('yScaleDropdown').setVisible(false);
                    }
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(false);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(true);
                    block.getField('scaleLocation').setVisible(true);
                    block.getField('scaleLength').setVisible(true);
                    block.getField('overlayColor').setVisible(true);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    block.getField('symbolColor').setVisible(false);
                    block.getField('transparency').setVisible(false);
                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(true);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(true);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(true);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            }

        case 'histogram':
            switch (block.type){
                case 'axis_and_labels':
                    block.getField('xLabel').setVisible(false);
                    block.getField('xLimMin').setVisible(true);
                    block.getField('xLimMax').setVisible(true);
                    block.getField('xScaleDropdown').setVisible(false);
                    block.getField('yLabel').setVisible(false);
                    block.getField('yLimMin').setVisible(true);
                    block.getField('yLimMax').setVisible(true);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(false);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(true);
                    block.getField('scaleLocation').setVisible(true);
                    block.getField('scaleLength').setVisible(true);
                    block.getField('overlayColor').setVisible(true);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    block.getField('symbolColor').setVisible(false);
                    block.getField('transparency').setVisible(false);
                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(true);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(true);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(true);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            }

        case 'scatter':
            switch (block.type){
                case 'axis_and_labels':
                    block.getField('xLabel').setVisible(false);
                    block.getField('xLimMin').setVisible(true);
                    block.getField('xLimMax').setVisible(true);
                    block.getField('xScaleDropdown').setVisible(false);
                    block.getField('yLabel').setVisible(false);
                    block.getField('yLimMin').setVisible(true);
                    block.getField('yLimMax').setVisible(true);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(false);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(true);
                    block.getField('scaleLocation').setVisible(true);
                    block.getField('scaleLength').setVisible(true);
                    block.getField('overlayColor').setVisible(true);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    block.getField('symbolColor').setVisible(false);
                    block.getField('transparency').setVisible(false);
                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(true);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(true);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(true);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            }
        case 'pca scatter':
            switch (block.type){
                case 'axis_and_labels':
                    block.getField('xLabel').setVisible(false);
                    block.getField('xLimMin').setVisible(true);
                    block.getField('xLimMax').setVisible(true);
                    block.getField('xScaleDropdown').setVisible(false);
                    block.getField('yLabel').setVisible(false);
                    block.getField('yLimMin').setVisible(true);
                    block.getField('yLimMax').setVisible(true);
                    block.getField('yScaleDropdown').setVisible(false);
                    block.getField('zLabel').setVisible(false);
                    block.getField('aspectRatio').setVisible(false);
                    block.getField('tickDirectionDropdown').setVisible(false);
                    block.render();
                    break;
                case 'annot_and_scale':
                    block.getField('scaleDirection').setVisible(true);
                    block.getField('scaleLocation').setVisible(true);
                    block.getField('scaleLength').setVisible(true);
                    block.getField('overlayColor').setVisible(true);
                    // font 
                    block.getField('font').setVisible(true);
                    block.getField('fontSize').setVisible(true);
                    block.getField('showMass').setVisible(true);
                    break;
                case 'marks_and_lines':
                    block.getField('symbol').setVisible(false);
                    block.getField('size').setVisible(false);
                    block.getField('symbolColor').setVisible(false);
                    block.getField('transparency').setVisible(false);
                    // Line properties
                    block.getField('lineWidth').setVisible(true);
                    block.getField('lineColor').setVisible(true);
                    block.getField('lengthMultiplier').setVisible(false);
                    break;
                case 'coloring':
                    // Color properties
                    block.getField('colorByField').setVisible(true);
                    block.getField('field').setVisible(true);
                    block.getField('resolution').setVisible(false);
                    block.getField('colormap').setVisible(true);
                    block.getField('reverse').setVisible(true);
                    block.getField('cScale').setVisible(true);
                    block.getField('cLimMin').setVisible(true);
                    block.getField('cLimMax').setVisible(true);
                    block.getField('cBarLabel').setVisible(true);
                    block.getField('cBarDirection').setVisible(true);
                    break;
            }

        default:
            // Default settings if plot type doesn't match any case
            break;
    }
}

function updateStylesBlock(block, style) {
    
}

/*
style = {
    "Axes": {
        "XLim": [1, 738],
        "XScale": "linear",
        "XLabel": "X",
        "YLim": [1, 106],
        "YScale": "linear",
        "YLabel": "Y",
        "ZLabel": "",
        "AspectRatio": 0.9919100893474309,
        "TickDir": "out"
    },
    "Text": {
        "Font": "Avenir",
        "FontSize": 11.0
    },
    "Scale": {
        "Direction": "none",
        "Location": "northeast",
        "Length": None,
        "OverlayColor": "#ffffff"
    },
    "Markers": {
        "Symbol": "circle",
        "Size": 6,
        "Alpha": 30
    },
    "Lines": {
        "LineWidth": 1.5,
        "Multiplier": 1,
        "Color": "#1c75bc"
    },
    "Colors": {
        "Color": "#1c75bc",
        "ColorByField": "Analyte",
        "Field": "Li7",
        "Colormap": "plasma",
        "Reverse": False,
        "CLim": [-0.00144, 66.7],
        "CScale": "linear",
        "Direction": "vertical",
        "CLabel": "$^{7}$Li (ppm)",
        "Resolution": 10
    }
}

'XLim':
[1, 738]
'XScale':
'linear'
'XLabel':
'X'
'YLim':
[1, 106]
'YScale':
'linear'
'YLabel':
'Y'
'ZLabel':
''
'AspectRatio':
0.9919100893474309
'TickDir':
'out'
'Font':
'Avenir'
'FontSize':
11.0
'ScaleDir':
'none'

    */
function updateAxisAndLabelsBlock(block, style) {
    // Update X, Y, and Z Labels
    block.setFieldValue(style['XLabel'], 'xLabel');
    block.setFieldValue(style['YLabel'], 'yLabel');
    block.setFieldValue(style['ZLabel'], 'zLabel');
    
    // Update X and Y Limits
    block.setFieldValue(style['XLim'][0], 'xLimMin');
    block.setFieldValue(style['XLim'][1], 'xLimMax');
    block.setFieldValue(style['YLim'][0], 'yLimMin');
    block.setFieldValue(style['YLim'][1], 'yLimMax');
    
    // Update X and Y Scales
    block.setFieldValue(style['XScale'], 'xScaleDropdown');
    block.setFieldValue(style['YScale'], 'yScaleDropdown');

    // Update tick direction
    block.setFieldValue(style['TickDir'], 'tickDirectionDropdown');

    // Update aspect Ratio
    block.setFieldValue(style['AspectRatio'], 'aspectRatio');
    
    // Render the updated block
    block.render();
}

function updateAnnotAndScaleBlock(block, style) {
    // Update Scale direction and location
    block.setFieldValue(style['ScaleDir'], 'scaleDirection');
    block.setFieldValue(style['ScaleLocation'], 'scaleLocation');
    
    // Update Scale length and overlay color
    block.setFieldValue(style['ScaleLength'], 'scaleLength');

    block.setFieldValue(style['OverlayColor'], 'overlayColor');
    
    // Render the updated block
    block.render();
}

function updateMarksAndLinesBlock(block, style) {
    // Update Marker Symbol and Size and transparency
    block.setFieldValue(style['Marker'], 'symbol');
    block.setFieldValue(style['MarkerSize'], 'size');
    block.setFieldValue(style['MarkerColor'], 'symbolColor');
    block.setFieldValue(style['MarkerAlpha'], 'transparency');
    // Update Transparency and Line Width
    
    block.setFieldValue(style['LineWidth'], 'lineWidth');
    
    // Update Line Color and symbol Color
    block.setFieldValue(style['LineColor'], 'lineColor');
    block.setFieldValue(style['Multiplier'], 'lengthMultiplier');
    
    // Render the updated block
    block.render();
}

// function updateColoringBlock(block, style) {
//     // Update Colormap, Scale, and CLim
//     block.setFieldValue(style['Colormap'], 'colormap');
//     block.setFieldValue(style['CScale'], 'cScale');
    
//     block.setFieldValue(style['CLim'][0], 'cLimMin');
//     block.setFieldValue(style['CLim'][1], 'cLimMax');
    
//     // Update the Cbar label and direction
//     block.setFieldValue(style['CLabel'], 'cBarLabel');
//     block.setFieldValue(style['CbarDir'], 'cBarDirection');

//     block.setFieldValue(style['Resolution'], 'resolution');

//     block.setFieldValue(style['CbarReverse'], 'reverse');
    
//     // Render the updated block
//     block.render();
// }

