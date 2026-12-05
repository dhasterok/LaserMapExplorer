import sys, os, json
from pathlib import Path
from PyQt6.QtWidgets import (
    QMainWindow, QVBoxLayout, QWidget, QTextEdit, QSizePolicy, QDockWidget, QToolBar , QStatusBar, QLabel, QFileDialog, QPlainTextEdit, QSplitter
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtGui import QIcon, QAction, QFont, QSyntaxHighlighter, QTextCharFormat, QColor, QTextFormat, QPainter, QPalette, QGuiApplication
from PyQt6.QtCore import pyqtSlot, Qt, QObject, QUrl, QFile, QIODevice, QSize, QRegularExpression, QRect
from lame_core.config import BASEDIR
from lame_core.CustomWidgets import CustomDockWidget, CustomAction
import numpy as np
from src.workflow.BlocklyModules import LameBlockly
from src.workflow import WorkflowFile
from src.control.Logger import log
# Chrome DevTools for the Blockly page are opt-in: set LAME_BLOCKLY_DEBUG=1
# before starting LaME, then browse to http://127.0.0.1:9222.
if os.environ.get("LAME_BLOCKLY_DEBUG"):
    os.environ.setdefault("QTWEBENGINE_REMOTE_DEBUGGING", "9222")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"

class BlocklyBridge(QObject):
    """Bridge object exposed to JavaScript via QWebChannel.

    Provides slots to receive generated code, execute code, query lists/values,
    and update style/app parameters from the Blockly front-end.

    Parameters
    ----------
    parent : QObject
        The owning Python object that contains UI widgets (e.g., CodeEditor).
    """
    def __init__(self,parent):
        super().__init__()

        self.output_text_edit = parent.output_text_edit # This will be used to display the generated code
        
        # Initiate the LameBlockly instance
        # This is a instance of Lame, which is customised to be run with Blockly
        self.lame_blockly = LameBlockly(parent)
        

    @pyqtSlot(str)
    def runCode(self, code):
        """Display the generated code in the output editor.

        Parameters
        ----------
        code : str
            Python source code emitted by Blockly.
        """
        # Display the received code in the QTextEdit
        self.output_text_edit.set_code(code)
        # This method will be called with the generated code as a string
        #print("Received code:")
        #print(code)


    @pyqtSlot(str)
    def executeCode(self, code):
        """Execute the provided code within the LameBlockly context.

        Parameters
        ----------
        code : str
            Python source code to execute.
        """
        self.lame_blockly.run(self.output_text_edit, code)

    @pyqtSlot(str, result=str)
    def invokeSetStyleWidgets(self, arg_json):
        """Update style/app settings from JSON and return the active style.

        Parameters
        ----------
        arg_json : str
            JSON string with keys like plot_type, c_field, c_field_type, etc.

        Returns
        -------
        str
            JSON string of the current style dict (NumPy types converted).
        """
        try:
            return self._set_style_widgets(arg_json)
        except Exception as e:
            log(f"invokeSetStyleWidgets failed: {e}", prefix="Warning")
            return json.dumps({})

    def _set_style_widgets(self, arg_json):
        """Body of `invokeSetStyleWidgets`; may raise (e.g. no sample loaded)."""
        lb = self.lame_blockly
        if arg_json and lb.app_data.sample_id in lb.data:
            args = json.loads(arg_json)
            
            # Update app_data and plot_style based on dictionary
            for key, value in args.items():
                # You can expand this to more robust attribute validation if needed
                if hasattr(self.lame_blockly.app_data, key):
                    setattr(self.lame_blockly.app_data, key, value)
                elif hasattr(self.lame_blockly.style_data, key):
                    setattr(self.lame_blockly.style_data, key, value)
            plot_type = args.get('plot_type', 'field map').replace('_',' ')
            if plot_type in self.lame_blockly.style_data.style_dict.keys():
                self.lame_blockly.style_data.plot_type = plot_type
                self.lame_blockly.style_data.set_style_attributes(
                    data=self.lame_blockly.data[self.lame_blockly.app_data.sample_id],
                    app_data=self.lame_blockly.app_data,
                    plot_type=plot_type
                )
                style = self.lame_blockly.style_data.style_dict[plot_type]
                style_serializable = self.convert_numpy_types(style)
            else:
                style_serializable = {}
        else:
            style_serializable = {}
        return json.dumps(style_serializable)
        
    @pyqtSlot(str,str,str,int, result=float)
    def getHistogramRange(self, fieldType, field, hist_type, n_bins):
        """Compute or retrieve a suggested histogram range.

        Parameters
        ----------
        fieldType : str
            Type of field (e.g., 'Analyte', 'Attribute').
        field : str
            Field/column name.
        hist_type : str
            Histogram type identifier.
        n_bins : int
            Number of histogram bins.

        Returns
        -------
        float
            Suggested histogram range scalar (implementation-specific).
        """
        try:
            return float(self.lame_blockly.histogram_get_range(fieldType, field, hist_type, n_bins) or 0.0)
        except Exception as e:
            log(f"getHistogramRange failed: {e}", prefix="Warning")
            return 0.0
    
    @pyqtSlot(str, result=list)
    def getFieldList(self, field_type):
        """Return a list of fields of the given type.

        Parameters
        ----------
        field_type : str
            Field type to query.

        Returns
        -------
        list
            List of field names.
        """
        try:
            if self.lame_blockly.app_data.sample_id not in self.lame_blockly.data:
                return []
            return list(self.lame_blockly.app_data.get_field_list(field_type) or [])
        except Exception as e:
            log(f"getFieldList({field_type!r}) failed: {e}", prefix="Warning")
            return []
    
    @pyqtSlot(str,str, result=list)
    def getFieldTypeList(self, ax, plot_type):
        """Return available field types for an axis and plot type.

        Parameters
        ----------
        ax : str
            Axis identifier (e.g., 'x' or 'y').
        plot_type : str
            Plot type key.

        Returns
        -------
        list
            Supported field types for the given axis/plot combination.
        """
        lb = self.lame_blockly
        try:
            if lb.app_data.sample_id not in lb.data or plot_type not in lb.style_data.style_dict:
                return []
            lb.style_data.plot_type = plot_type
            return list(lb.app_data.get_field_type_list(ax, lb.style_data) or [])
        except Exception as e:
            log(f"getFieldTypeList({ax!r}, {plot_type!r}) failed: {e}", prefix="Warning")
            return []

    @pyqtSlot(result=str)
    def getBaseDir(self):
        """Return the application base directory.

        Returns
        -------
        str
            Base directory path.
        """
        return str(BASEDIR)
    
    @pyqtSlot(result=list)
    def getRefValueList(self):
        """Return the list of reference model names.

        Returns
        -------
        list
            Reference names as a list of strings.
        """
        
        return self.lame_blockly.app_data.ref_list.tolist()
    
    @pyqtSlot(result=list)
    def getNDimAnalyteSets(self):
        """Return available N-D analyte set keys.

        Returns
        -------
        list
            Keys such as ['majors', 'full trace', 'REE', 'metals'].
        """
        # Return e.g. ["majors", "full trace", "REE", "metals"]
        return list(self.lame_blockly.app_data.ndim_list_dict.keys())

    @pyqtSlot(result=list)
    def getNDimQuantiles(self):
        """Return available quantile presets as label/value objects.

        Returns
        -------
        list of dict
            Each item has {'label': str, 'value': int}.
        """
        # Return list of {label, value}, kept simple
        q = self.lame_blockly.app_data.ndim_quantiles
        return [{"label": f"{q[k]}", "value": int(k)} for k in sorted(q.keys())]


    @pyqtSlot(str,result=list)
    def getSavedLists(self,type):
        """Get saved analyte lists by type for use in Blockly.

        Parameters
        ----------
        type : str
            Saved list category.

        Returns
        -------
        list
            Saved list names.
        """
        """
        Exposed method to JavaScript to get the list of saved analyte lists.
        """
        saved_lists = self.lame_blockly.get_saved_lists(type)
        return saved_lists
    
    @pyqtSlot(result=str)
    def getSelectedDir(self) -> str:
        """Return the last-selected directory used for saving outputs.

        Returns
        -------
        str
            Absolute or user-resolved path to the save directory. Empty string if unavailable.
        """
        """
        Return the last-selected directory used for saving outputs.

        Returns
        -------
        str
            Absolute or user-resolved path to the save directory. Empty string if unavailable.
        """
        try:
            return str(self.lame_blockly.app_data.selected_directory)
        except Exception:
            return ""
        
    @pyqtSlot(str, result=str)
    def selectDirectory(self, start_dir: str = "") -> str:
        """Open a native directory chooser and return the selected path.

        Parameters
        ----------
        start_dir : str, optional
            Initial directory to open, by default "".

        Returns
        -------
        str
            Absolute selected directory or empty string if cancelled.
        """
        """
        Open a native directory chooser starting at start_dir (or app selected_dir),
        and return the selected path, or '' if the user cancels.
        """
        try:
            base = start_dir or str(getattr(self.lame_blockly.app_data, 'selected_dir', "")) or ""
        except Exception:
            base = ""
        path = QFileDialog.getExistingDirectory(
            parent=None,
            caption="Select Save Directory",
            directory=base
        )
        return path or ""

    @pyqtSlot(result=list)
    def getCurrentDimensions(self):
        """Return current data grid spacing (dx, dy).

        Returns
        -------
        list
            [dx, dy] spacing values, or [0, 0] if unavailable.
        """
        """
        Exposed method to JavaScript to get the current dx and dy dimensions.
        """
        dx =0
        dy = 0
        data = self.lame_blockly.data.get(self.lame_blockly.app_data.sample_id)
        if data is not None:
            dx, dy = float(data.dx), float(data.dy)
        return [dx, dy]
    
    # -------- Clustering defaults / helpers --------

    @pyqtSlot(result=list)
    def getClusterMethodList(self):
        """
        Return available clustering methods from AppData.

        Returns
        -------
        list
            Method names as stored in AppData.cluster_dict (e.g., ['k-means', 'fuzzy c-means']).
        """
        app = self.lame_blockly.app_data
        try:
            return list(app.cluster_dict.keys())
        except Exception:
            return []


    @pyqtSlot(str, result=str)
    def getClusterDefaults(self, method):
        """
        Return default clustering parameters for a given method as JSON.

        The JSON object includes:
        - method : str
        - max_clusters : int
        - n_clusters : int
        - seed : int or null
        - distance : str or null
        - exponent : float or null
        - selected_clusters : list[int]
        - precondition : bool
        - n_basis : int

        Parameters
        ----------
        method : str
            Clustering method key as in AppData.cluster_dict.

        Returns
        -------
        str
            JSON string of the defaults for the requested method.
        """
        app = self.lame_blockly.app_data
        d = app.cluster_dict.get(method, {})

        # robust fallbacks for names used elsewhere
        num_clusters_fallback = getattr(app, 'num_clusters', None)
        if num_clusters_fallback is None:
            num_clusters_fallback = getattr(app, '_num_clusters', 0)

        seed_fallback = d.get('seed', getattr(app, 'cluster_seed', None))
        distance_fallback = d.get('distance', getattr(app, 'cluster_distance', None))
        exponent_fallback = d.get('exponent', getattr(app, 'cluster_exponent', None))

        out = {
            'method': method,
            'max_clusters': int(getattr(app, 'max_clusters', getattr(app, '_max_clusters', 10))),
            'n_clusters': int(d.get('n_clusters', num_clusters_fallback if num_clusters_fallback is not None else 0)),
            'seed': (int(seed_fallback) if seed_fallback is not None else None),
            'distance': (str(distance_fallback) if distance_fallback is not None else None),
            'exponent': (float(exponent_fallback) if exponent_fallback is not None else None),
            'selected_clusters': list(d.get('selected_clusters', [])),
            'precondition': bool(getattr(app, 'dim_red_precondition', getattr(app, '_dim_red_precondition', False))),
            'n_basis': int(getattr(app, 'num_basis_for_precondition', getattr(app, '_num_basis_for_precondition', 0))),
        }
        return json.dumps(self.convert_numpy_types(out))


    @pyqtSlot(str, result=str)
    def getClusterOptionSpec(self, method):
        """
        Return which options are supported by a clustering method.

        Useful to enable/disable UI controls conditionally.

        Parameters
        ----------
        method : str
            Clustering method key as in AppData.cluster_dict.

        Returns
        -------
        str
            JSON string with boolean flags:
            {
            "supports_exponent": bool,
            "supports_distance": bool,
            "supports_seed": bool
            }
        """
        app = self.lame_blockly.app_data
        d = app.cluster_dict.get(method, {})

        spec = {
            'supports_exponent': ('exponent' in d) or hasattr(app, 'cluster_exponent') or hasattr(app, '_cluster_exponent'),
            'supports_distance': ('distance' in d) or hasattr(app, 'cluster_distance') or hasattr(app, '_cluster_distance'),
            'supports_seed':     ('seed' in d) or hasattr(app, 'cluster_seed') or hasattr(app, '_cluster_seed'),
        }
        return json.dumps(spec)


    @pyqtSlot(result=list)
    def getClusterDistanceOptions(self):
        """
        Return distance metrics available for clustering.

        Returns
        -------
        list
            List of distance names. Falls back to common metrics if not defined in AppData.
        """
        app = self.lame_blockly.app_data
        # If you add a canonical list to AppData (e.g., app.cluster_distance_options), we’ll use it.
        opts = getattr(app, 'cluster_distance_options', None)
        if isinstance(opts, (list, tuple)) and len(opts):
            return list(opts)
        # Fallback to a sensible default set used by your UI
        return ['euclidean', 'manhattan', 'cosine']


    @pyqtSlot(result=int)
    def randomClusterSeed(self) -> int:
        """Generate and return a random cluster seed from AppData.

        Returns
        -------
        int
            Random integer seed (0–1e9).
        """
        self.lame_blockly.app_data.generate_random_seed()
        return self.lame_blockly.app_data.cluster_seed


    # -------- Dimensional reduction defaults (optional helper) --------

    @pyqtSlot(result=str)
    def getDimRedDefaults(self):
        """
        Return default dimensional-reduction settings as JSON.

        Returns
        -------
        str
            JSON string with keys:
            {
            "method": str,
            "pc_x": int,
            "pc_y": int,
            "pc_x_max": int,
            "pc_y_max": int
            }
        """
        app = self.lame_blockly.app_data
        out = {
            'method': str(getattr(app, 'dim_red_method', getattr(app, '_dim_red_method', 'PCA: Principal component analysis (PCA)'))),
            'pc_x': int(getattr(app, 'dim_red_x', getattr(app, '_dim_red_x', 0))),
            'pc_y': int(getattr(app, 'dim_red_y', getattr(app, '_dim_red_y', 0))),
            'pc_x_max': int(getattr(app, 'dim_red_x_max', getattr(app, '_dim_red_x_max', 2))),
            'pc_y_max': int(getattr(app, 'dim_red_y_max', getattr(app, '_dim_red_y_max', 2))),
        }
        return json.dumps(out)


    


    def convert_numpy_types(self, obj):
        """Recursively convert NumPy types to Python native types.

        Parameters
        ----------
        obj : Any
            Input object possibly containing NumPy scalars/arrays.

        Returns
        -------
        Any
            Same structure with NumPy types converted to native Python types.
        """
        """ Recursively convert NumPy types to Python native types. """
        if isinstance(obj, dict):
            return {key: self.convert_numpy_types(value) for key, value in obj.items()}
        elif isinstance(obj, (list, tuple)):
            return [self.convert_numpy_types(element) for element in obj]
        elif isinstance(obj, np.bool_):
            return bool(obj)
        elif isinstance(obj, np.integer):
            return int(obj)
        elif isinstance(obj, np.floating):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        else:
            return obj
        
class Workflow(CustomDockWidget):
    """Creates the workflow method design dock.

    Use this tool to create workflows using a customized version of Google's Blockly.
    This tool allows the user to create a workflow by dragging and dropping code blocks 
    onto the workspace.  The user can run each of the blocks singlely with a
    double-click, or the entire block by pressing the run button.  Blocks can be 
    recorded (to be completed) from LaME and then modified here, or be created from 
    scratch.

    Parameters
    ----------
    main_window : QMainWindow, optional
        MainWindow UI, by default None

    Raises
    ------
    TypeError
        main_window must be an instance of QMainWindow.
    """        
    def __init__(self,main_window = None):
        if not isinstance(main_window, QMainWindow):
            raise TypeError("main_window must be an instance of QMainWindow.")
        super().__init__(main_window)
        self.setParent(None)  # Make it a real top-level window
        
        container = QWidget()

        # Create the layout within main_window.tabWorkflow
        dock_layout = QVBoxLayout()

        self.main_window = main_window

        self.output_text_edit = CodeEditor(main_window)
        self.output_text_edit.setReadOnly(True)

        # attach the Python syntax highlighter
        self.highlighter = PythonHighlighter(self.output_text_edit.document())

        #### toolbar setup ####
        toolbar = QToolBar("Blockly Toolbar", self)
        toolbar.setIconSize(QSize(24, 24))
        toolbar.setMovable(False)  # Optional: Prevent toolbar from being dragged out

        # Run button
        self.run_action = QAction()
        run_icon = QIcon(":resources/icons/icon-run-64.svg")
        if not run_icon.isNull():
            self.run_action.setIcon(run_icon)
        else:
            self.run_action.setText("Run")
        self.run_action.setToolTip("Execute workflow")
        # Button signals
        self.run_action.triggered.connect(self.run_workflow)

        # Open button
        self.open_action = QAction()
        open_icon = QIcon(":resources/icons/icon-open-file-64.svg")
        if not open_icon.isNull():
            self.open_action.setIcon(open_icon)
        else:
            self.open_action.setText("Open")
        self.open_action.setToolTip("Open workflow file")

        # Save button
        self.save_action = QAction()
        save_icon = QIcon(":resources/icons/icon-save-file-64.svg")
        if not save_icon.isNull():
            self.save_action.setIcon(save_icon)
        else:
            self.save_action.setText("Save")
        self.save_action.setToolTip("Save workflow to file")

        # Clear button
        self.clear_action = QAction()
        clear_icon = QIcon(":resources/icons/icon-delete-64.svg")
        if not clear_icon.isNull():
            self.clear_action.setIcon(clear_icon)
        else:
            self.clear_action.setText("Clear")
        self.clear_action.setToolTip("Clear workspace")

        toolbar.addAction(self.run_action)
        toolbar.addSeparator()
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.save_action)
        toolbar.addSeparator()
        toolbar.addAction(self.clear_action)
        toolbar.addSeparator()

        # Show/hide the generated-code panel
        self.action_show_hide_code = CustomAction(
            text="Show/Hide Code",
            light_icon_unchecked="icon-show-hide-64.svg",
            light_icon_checked="icon-show-64.svg",
            parent=toolbar,
        )
        self.action_show_hide_code.setToolTip("Show/hide the generated code panel")
        self.action_show_hide_code.toggled.connect(self.toggle_code_panel)
        toolbar.addAction(self.action_show_hide_code)
        toolbar.addSeparator()  # Optional: visual separator

        # Add status label
        self.statusLabel = QLabel("Ready")
        toolbar.addWidget(self.statusLabel)
        dock_layout.addWidget(toolbar)

        #### Blockly Setup ####
        self.open_action.triggered.connect(self.open_workflow)
        self.save_action.triggered.connect(self.save_workflow)
        self.clear_action.triggered.connect(self.clear_workflow)

        # Create a web engine view
        self.web_view = QWebEngineView()
        self.web_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Setup the WebChannel for communication
        self.channel = QWebChannel()

        # Create an instance of the BlocklyBridge and register it with the channel

        self.bridge = BlocklyBridge(parent=self)
        self.channel.registerObject('blocklyBridge', self.bridge)
        self.web_view.page().setWebChannel(self.channel)

        # Load the qwebchannel.js file and inject it into the page
        api_file = QFile(":/qtwebchannel/qwebchannel.js")
        if not api_file.open(QIODevice.OpenModeFlag.ReadOnly):
            log("Couldn't load Qt's QWebChannel API!", prefix="Error")
        api_script = str(api_file.readAll(), 'utf-8')
        api_file.close()
        self.web_view.page().runJavaScript(api_script)
        #Load the Blockly HTML page
        self.web_view.setUrl(QUrl.fromLocalFile(str(BASEDIR / 'blockly/index.html')))

        # Blockly workspace above, generated-code log below, with a splitter so the
        # user can resize either panel's share of the window without resizing the
        # window itself.
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(self.web_view)
        self.splitter.addWidget(self.output_text_edit)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        dock_layout.addWidget(self.splitter)

        # Set layout to the container
        container.setLayout(dock_layout)
        self.setWidget(container)

        self.setWindowTitle("Workflow Method Design")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowCloseButtonHint)

        # Deliberately never registered with main_window.addDockWidget(): the embedded
        # QWebEngineView cannot survive being reparented between docked/floating states
        # on macOS (Chromium corrupts its native view on reparent, crashing later
        # elsewhere in the app). Keeping this as a true standalone top-level window
        # avoids that reparenting entirely.

        # sync the toggle button's icon/state now that the code panel exists
        self.action_show_hide_code.setChecked(True)

        # Auto-load the project's active workflow file (if any) once the Blockly
        # page has actually finished loading - action capture (see
        # MainWindow._record_to_active_workflow) writes straight to that file on
        # disk whether or not this dock exists, so opening the dock should show
        # whatever's already been captured rather than starting from a blank
        # workspace.
        self._page_ready = False
        self.web_view.loadFinished.connect(self._on_load_finished)

    def _on_load_finished(self, ok):
        """Mark the Blockly page ready and show the active workflow file."""
        self._page_ready = bool(ok)
        if ok:
            self.reload_active_file()

    def is_ready(self):
        """Whether the Blockly page has loaded, so its JS functions can be called.

        Returns
        -------
        bool
        """
        return self._page_ready

    def append_captured_block(self, block_state, data_dir=None):
        """Append a captured action's block to the live workspace.

        Mirrors `WorkflowFile.append_block` in the browser (see
        ``appendCapturedBlock`` in blockly/src/app.js): the block is chained
        under the main stack, and an empty workspace starts with a
        ``load_directory`` block for `data_dir`.

        Parameters
        ----------
        block_state : dict
            ``{'type': ..., 'fields': {...}}`` from `ActionRecorder.build_block_state`.
        data_dir : str or Path, optional
            Directory of the captured sample's data.
        """
        dir_arg = json.dumps(str(data_dir)) if data_dir else 'null'
        self.web_view.page().runJavaScript(
            f"appendCapturedBlock({json.dumps(json.dumps(block_state))}, {dir_arg})"
        )

    def write_active_file(self):
        """Write the live workspace to the project's active workflow file.

        Keeps the file's non-Blockly content (e.g. ``snapshots``).
        """
        path = self.main_window.app_data.active_workflow_file
        if path is None:
            return

        def _write(state_str):
            if not state_str:
                return
            payload = WorkflowFile.load_workflow_file(path)
            payload['blockly_state'] = json.loads(state_str)
            WorkflowFile.save_workflow_file(path, payload)

        self.web_view.page().runJavaScript("getWorkspaceStateJSON()", _write)

    def reload_active_file(self):
        """Reload the project's active workflow file into the live Blockly workspace.

        Called whenever the active workflow file changes on disk - after
        `MainWindow._record_to_active_workflow` appends a captured action, after
        the user creates/opens a different active workflow file via
        `MainWindow.new_workflow`/`ensure_active_workflow_file`, or once when
        this dock first finishes loading - so the visible workspace never goes
        stale while the dock is open. No-op if no active file is set yet.
        """
        path = self.main_window.app_data.active_workflow_file
        if path is None or not Path(path).exists():
            return
        with open(path, 'r') as f:
            payload = json.load(f)
        blockly_state = payload.get('blockly_state', payload)
        state_str = json.dumps(blockly_state)
        self.web_view.page().runJavaScript(f"loadWorkspaceStateJSON({json.dumps(state_str)})")

    def run_workflow(self):
        """Execute the generated code of the whole workspace from a clean state.

        The execution context is reset first (`LameBlockly.reset`), so every
        run reloads its data and starts from default settings. Runs inside a
        report session (see `LameBlockly.run`), so a workflow with a "Record
        notes" block appends its steps to the Notes dock.
        """
        self.bridge.lame_blockly.reset()
        self.bridge.lame_blockly.run(self.output_text_edit)

    def save_workflow(self):
        """Save the current Blockly workspace to a JSON workflow file.

        Reads the serialized workspace state from the Blockly page via the
        `getWorkspaceStateJSON` JS function (added in blockly/src/app.js) and
        writes it to a user-chosen file, wrapped with a small version header
        so the format can evolve later.
        """
        path, _ = QFileDialog.getSaveFileName(self, "Save Workflow", "", "LaME Workflow (*.json)")
        if not path:
            return

        def _write(state_str):
            if not state_str:
                self.statusLabel.setText("Save failed: could not read workspace state.")
                return
            try:
                blockly_state = json.loads(state_str)
            except (TypeError, ValueError):
                self.statusLabel.setText("Save failed: invalid workspace state.")
                return
            # keep the source file's snapshots when saving it (or a copy of it)
            source = self.main_window.app_data.active_workflow_file
            payload = WorkflowFile.load_workflow_file(source) if source else WorkflowFile.new_workflow_payload()
            payload["blockly_state"] = blockly_state
            WorkflowFile.save_workflow_file(path, payload)
            self.main_window.set_active_workflow_file(path, reload=False)
            self.statusLabel.setText(f"Saved: {path}")

        self.web_view.page().runJavaScript("getWorkspaceStateJSON()", _write)

    def open_workflow(self):
        """Load a Blockly workspace from a previously saved JSON workflow file.

        Reads the file, then hands the workspace state to the `loadWorkspaceStateJSON`
        JS function (added in blockly/src/app.js), which clears the current workspace
        before loading.
        """
        path, _ = QFileDialog.getOpenFileName(self, "Open Workflow", "", "LaME Workflow (*.json)")
        if not path:
            return
        try:
            with open(path, "r") as f:
                payload = json.load(f)
        except (OSError, ValueError) as e:
            self.statusLabel.setText(f"Open failed: {e}")
            return

        blockly_state = payload.get("blockly_state", payload)
        state_str = json.dumps(blockly_state)
        self.web_view.page().runJavaScript(f"loadWorkspaceStateJSON({json.dumps(state_str)})")
        self.main_window.set_active_workflow_file(path, reload=False)
        self.statusLabel.setText(f"Opened: {path}")

    def clear_workflow(self):
        """Clear all blocks from the Blockly workspace."""
        self.web_view.page().runJavaScript("workspace.clear()")
        self.statusLabel.setText("Workspace cleared")

    def toggle_code_panel(self, visible):
        """Show or hide the generated-code panel beneath the Blockly workspace.

        Parameters
        ----------
        visible : bool
            Whether the code panel should be shown.
        """
        self.output_text_edit.setVisible(visible)
        self.action_show_hide_code.update_icon()

# --- Syntax Highlighter for Python ---
def _is_dark_palette():
    """Whether the application palette is a dark theme (dark text background)."""
    return QGuiApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128


class PythonHighlighter(QSyntaxHighlighter):
    """Minimal Python syntax highlighter for QPlainTextEdit.

    Highlights Python keywords, strings, and comments.

    Parameters
    ----------
    parent : QAbstractTextDocumentLayout, optional
        Target document, typically `editor.document()`.
    """
    def __init__(self, parent=None):
        super().__init__(parent)

        # Keywords
        kw_fmt = QTextCharFormat()
        dark = _is_dark_palette()
        kw_fmt.setForeground(QColor("#4fc1ff" if dark else "#0077aa"))
        kw_fmt.setFontWeight(QFont.Weight.Bold)

        keywords = [
            "and", "as", "assert", "break", "class", "continue", "def", "del",
            "elif", "else", "except", "False", "finally", "for", "from", "global",
            "if", "import", "in", "is", "lambda", "None", "nonlocal", "not", "or",
            "pass", "raise", "return", "True", "try", "while", "with", "yield"
        ]
        self.rules = [(QRegularExpression(rf"\b{kw}\b"), kw_fmt) for kw in keywords]

        # Strings
        str_fmt = QTextCharFormat()
        str_fmt.setForeground(QColor("#ce9178" if dark else "#aa5500"))
        self.rules.append((QRegularExpression(r"\"[^\"]*\""), str_fmt))
        self.rules.append((QRegularExpression(r"\'[^\']*\'"), str_fmt))

        # Comments
        com_fmt = QTextCharFormat()
        com_fmt.setForeground(QColor("#8a8a8a"))
        self.rules.append((QRegularExpression(r"#.*"), com_fmt))

    def highlightBlock(self, text: str):
        """Apply formatting rules to the given text block.

        Parameters
        ----------
        text : str
            The plain text of the current block.
        """
        for pattern, fmt in self.rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)


# --- Line number gutter widget ---
class LineNumberArea(QWidget):
    """Narrow widget rendered to the left of the editor to show line numbers.

    Parameters
    ----------
    editor : CodeEditor
        The associated code editor instance that owns and paints this area.
    """
    def __init__(self, editor):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self):
        """Return preferred gutter size based on editor width."""
        return QSize(self._editor.lineNumberAreaWidth(), 0)

    def paintEvent(self, event):
        """Delegate painting to the owning editor."""
        self._editor.lineNumberAreaPaintEvent(event)


# --- Code editor with gutter ---
class CodeEditor(QPlainTextEdit):
    """Plain-text code editor with a line-number gutter and current-line highlight.

    The gutter is painted in a sibling widget to the left of the text viewport.
    This widget is suitable for displaying generated/readonly Python code.

    Parameters
    ----------
    parent : QWidget, optional
        Parent widget, by default None.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._line_number_area = LineNumberArea(self)

        # Font & basic look
        font = QFont("Menlo" if sys.platform == "darwin" else "Consolas", 11)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        # Signals to keep the gutter in sync
        self.blockCountChanged.connect(self.updateLineNumberAreaWidth)
        self.updateRequest.connect(self.updateLineNumberArea)
        self.cursorPositionChanged.connect(self.highlightCurrentLine)

        self.updateLineNumberAreaWidth(0)
        self.highlightCurrentLine()

    # --- Public API ---
    def set_code(self, code: str):
        """Set the editor contents to the provided code.

        Parameters
        ----------
        code : str
            Text to display in the editor.
        """
        self.setPlainText(code)

    # --- Gutter geometry ---
    def lineNumberAreaWidth(self) -> int:
        """Compute the gutter width from the number of lines.

        Returns
        -------
        int
            Pixel width required for right-aligned line numbers.
        """
        # Width based on number of digits + padding
        digits = max(1, len(str(self.blockCount())))
        space = self.fontMetrics().horizontalAdvance('9') * digits + 14
        return space

    def updateLineNumberAreaWidth(self, _):
        """Update viewport margin to accommodate the gutter."""
        self.setViewportMargins(self.lineNumberAreaWidth(), 0, 0, 0)

    def updateLineNumberArea(self, rect, dy):
        """Scroll or update the gutter in response to editor updates.

        Parameters
        ----------
        rect : QRect
            Rect that changed in the editor.
        dy : int
            Vertical scroll delta; when non-zero, scroll gutter accordingly.
        """
        if dy != 0:
            self._line_number_area.scroll(0, dy)
        else:
            # Repaint the area that changed
            self._line_number_area.update(0, rect.y(), self._line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.updateLineNumberAreaWidth(0)

    def resizeEvent(self, event):
        """Reposition gutter on editor resize."""
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_number_area.setGeometry(QRect(cr.left(), cr.top(), self.lineNumberAreaWidth(), cr.height()))

    # --- Painting the gutter ---
    def lineNumberAreaPaintEvent(self, event):
        """Paint the line-number gutter.

        Parameters
        ----------
        event : QPaintEvent
            Paint event covering the gutter region to redraw.
        """
        painter = QPainter(self._line_number_area)
        # Background
        palette = self.palette()
        painter.fillRect(event.rect(), palette.color(QPalette.ColorRole.AlternateBase))

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())

        # Draw visible line numbers
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                # Current line emphasis
                is_current = (block_number == self.textCursor().blockNumber())
                color = palette.color(QPalette.ColorRole.Highlight) if is_current else palette.color(QPalette.ColorRole.PlaceholderText)
                painter.setPen(color)

                # Right-align numbers
                fm = self.fontMetrics()
                x = self._line_number_area.width() - 6 - fm.horizontalAdvance(number)
                y = bottom - fm.descent()
                painter.drawText(x, y, number)

            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            block_number += 1

        # Optional: separator line
        painter.setPen(palette.color(QPalette.ColorRole.Mid))
        painter.drawLine(self._line_number_area.width() - 1, event.rect().top(),
                         self._line_number_area.width() - 1, event.rect().bottom())

    # --- Highlight current line ---
    def highlightCurrentLine(self):
        """Apply a subtle background to the current cursor line."""
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(0, 120, 215, 20))  # subtle blue
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])
