// Import Blockly core.
import * as Blockly from 'blockly/core';
import './field_patches';  // must run before any block is defined
import * as BlockDynamicConnection from '@blockly/block-dynamic-connection';
// Import a message file.
import * as En from 'blockly/msg/en';
import 'blockly/blocks';  // Import default blocks
import {pythonGenerator} from 'blockly/python';
import { sample_ids, setBaseDir } from './globals';
import './custom_blocks';  // Import custom blocks
import './python_generators';  // Import python generators
import { refreshAllFieldTypeDropdowns } from './helper_functions';  // Import helper functions

Blockly.setLocale(En);  // Set the locale to English

/** 
 * Inject the Blockly workspace and configure it with the dynamic connection plugin 
 */
const workspace = Blockly.inject('blocklyDiv', {
    toolbox: document.getElementById('toolbox'),
    // Icons and sounds are bundled into dist/media by webpack.config.js; without
    // this Blockly fetches them from blockly-demo.appspot.com (internet access,
    // broken zoom/trash icons offline).
    media: './dist/media/',
    grid: {
        spacing: 20,
        length: 3,
        colour: '#ccc',
        snap: true,
    },
    zoom: {
        controls: true,
        wheel: false,
        startScale: 1,
        maxScale: 3,
        minScale: 0.3,
        scaleSpeed: 1.2,
    },
    trashcan: true,
    collapse: true,
    comments: true,  // Allow comments
    disable: false,
    sounds: true,
    rtl: false,
});
// Add a change listener to finalize connections dynamically when blocks are removed or rearranged
workspace.addChangeListener(BlockDynamicConnection.finalizeConnections);

window.workspace = workspace;
window.Blockly = Blockly
/**
 * Creates a bridge between blockly and the python UI
 */
new QWebChannel(qt.webChannelTransport, function(channel) {
    window.blocklyBridge = channel.objects.blocklyBridge;
      // Set baseDir from Python by calling a method
    window.blocklyBridge.getBaseDir().then((dir) => {
        setBaseDir(dir);
    });
    window.blocklyBridge.callSetStyleWidgets = function(plotType, callback) {
        window.blocklyBridge.invokeSetStyleWidgets(plotType, function(response) {
            callback(JSON.parse(response));  // Parse the response from Python as a JSON object
        });
    };

    /**
     * Sends code back to python to execute
     */
    function sendCodeToPython(event) {
        // Selection/clicks/scrolling don't change the code
        if (event && event.isUiEvent) return;
        // Generate Python code from Blockly. A failure in one block's generator
        // must not silently freeze the code panel for the whole workspace.
        var code;
        try {
            code = pythonGenerator.workspaceToCode(workspace);
        } catch (e) {
            console.error(e);
            code = '# Code generation failed: ' + String(e.message || e).replace(/\n/g, ' ') + '\n';
        }
        
        // Send the code to Python via WebChannel
        if (window.blocklyBridge) {
            window.blocklyBridge.runCode(code);
        } else {
            console.log("No blocklyBridge available.");
        }
    }

    /**
     * Executes blockly elements
     * @param {*} startBlock 
     * @returns {*} code
     */
    function executeBlocks(block) {
        // Only the double-clicked block (with what is nested inside it), not
        // the blocks below it: double-clicking "load" to fill the dropdowns
        // must not also run a plot whose fields are not chosen yet.
        pythonGenerator.init(workspace);
        const code = pythonGenerator.blockToCode(block, true);
        return Array.isArray(code) ? code[0] : code;
    }
    /** 
     * Add a double-click listener for executing blocks
     */ 
    workspace.addChangeListener(function(event) {
            if (event instanceof Blockly.Events.Click) {
                // Detect double click
                if (workspace.doubleClickPid_) {
                    clearTimeout(workspace.doubleClickPid_);
                    workspace.doubleClickPid_ = undefined;

                    // If the same block is clicked twice
                    if (event.blockId === workspace.doubleClickBlock_) {
                        var block = workspace.getBlockById(workspace.doubleClickBlock_);
                        if (block) {
                            // Execute just this block (see executeBlocks)
                            let code;
                            try {
                                code = executeBlocks(block);
                                if (Array.isArray(code)) code = code[0];  // value blocks
                            } catch (e) {
                                console.error(e);
                                return;
                            }

                            // Send the generated code to Python
                            if (window.blocklyBridge) {
                                window.blocklyBridge.executeCode(code);
                            } else {
                                console.log("No blocklyBridge available.");
                            }
                        }
                        return;
                    }
                }

                // If this is the first click
                if (!workspace.doubleClickPid_) {
                    workspace.doubleClickBlock_ = event.blockId;
                    workspace.doubleClickPid_ = setTimeout(function() {
                        workspace.doubleClickPid_ = undefined;
                    }.bind(workspace), 500);  // Wait 500ms to detect a second click
                }
            }
        });
    workspace.addChangeListener(sendCodeToPython);
    
});

/**
 * Keep the workspace sized to the web view (the page fills the view, see index.html).
 */
function resizeBlocklyWorkspace() {
    Blockly.svgResize(window.workspace);
}
window.addEventListener('resize', resizeBlocklyWorkspace);
resizeBlocklyWorkspace();
window.resizeBlocklyWorkspace = resizeBlocklyWorkspace;

/**
 * Serializes the current workspace state (all blocks) to a JSON string.
 * Used by Python to save a workflow file.
 * @returns {string} JSON-encoded workspace state
 */
function getWorkspaceStateJSON() {
    const state = Blockly.serialization.workspaces.save(window.workspace);
    return JSON.stringify(state);
}

/**
 * Clears the workspace and loads a previously serialized state.
 * Used by Python to open a saved workflow file.
 * @param {string} stateStr JSON-encoded workspace state, as produced by getWorkspaceStateJSON
 */
function loadWorkspaceStateJSON(stateStr) {
    window.workspace.clear();
    const state = JSON.parse(stateStr);
    Blockly.serialization.workspaces.load(state, window.workspace);
    // Populate dropdown options if data is already loaded (keeps saved values)
    refreshAllFieldTypeDropdowns(window.workspace);
}

/**
 * Appends a single block (as serialized JSON state) to the workspace, connecting it
 * beneath the workspace's last top-level block when possible. Used by the Python-side
 * Action Recorder to push live-captured actions into the workspace as blocks.
 * @param {string} blockJson JSON-encoded block state (Blockly block-state schema, i.e. {type, fields, ...})
 */
function addBlockToWorkspace(blockJson) {
    const blockState = JSON.parse(blockJson);
    Blockly.serialization.blocks.append(blockState, window.workspace);
}

window.getWorkspaceStateJSON = getWorkspaceStateJSON;
window.loadWorkspaceStateJSON = loadWorkspaceStateJSON;
window.addBlockToWorkspace = addBlockToWorkspace;

/**
 * Append a captured action's block to the end of the workspace's main stack.
 * Mirrors WorkflowFile.append_block on the Python side: an empty workspace
 * starts with a load_directory block for `dataDir`; a block identical to the
 * last one, or a select_samples for the sample already selected, is skipped.
 * @param {string} blockJson JSON-encoded {type, fields}
 * @param {?string} dataDir Directory of the captured sample's data
 */
function appendCapturedBlock(blockJson, dataDir) {
    const ws = window.workspace;
    const state = JSON.parse(blockJson);
    const tops = ws.getTopBlocks(true);

    // Captured actions go on the stack that loads data; create one if needed
    let root = tops.find(t => t.type === 'load_directory' || t.type === 'load_sample') || null;
    if (!root && dataDir) {
        const bottom = tops.reduce((y, t) => Math.max(y, t.getRelativeToSurfaceXY().y + t.getHeightWidth().height), 0);
        root = Blockly.serialization.blocks.append(
            {type: 'load_directory', x: 20, y: tops.length ? bottom + 40 : 20, fields: {DIR: dataDir}}, ws);
    }
    if (!root && tops.length) root = tops[0];
    let last = root;
    if (last) while (last.getNextBlock()) last = last.getNextBlock();

    if (last) {
        const sameAsLast = last.type === state.type && Object.entries(state.fields || {})
            .every(([name, value]) => last.getFieldValue(name) === value);
        if (sameAsLast) return;
        if (state.type === 'select_samples') {
            let selected = null;
            for (let b = root; b; b = b.getNextBlock()) {
                if (b.type === 'select_samples') selected = b.getFieldValue('SAMPLE_IDS');
            }
            if (selected === (state.fields || {}).SAMPLE_IDS) return;
        }
    }

    const block = Blockly.serialization.blocks.append(state, ws);
    if (last && last.nextConnection && block.previousConnection) {
        last.nextConnection.connect(block.previousConnection);
    } else if (!last) {
        block.moveBy(20, 20);
    }
}
window.appendCapturedBlock = appendCapturedBlock;


