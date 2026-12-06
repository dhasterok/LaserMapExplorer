import os
from pathlib import Path
from datetime import datetime
import traceback
from PyQt6.QtCore import ( Qt, QUrl, QMetaObject, QEventLoop, QTimer )
from PyQt6.QtWidgets import (
    QMessageBox,  QToolButton, QDialog, QLabel, QComboBox, QFileDialog,
    QApplication, QMainWindow, QSizePolicy, QTreeView, QWidget
) # type: ignore
from PyQt6.QtGui import ( QIcon ) 
from lame_core.CustomWidgets import CustomToolButton, CustomComboBox, CustomAction
from lame_core.UITheme import ThemeManager, PreferencesManager, apply_font_to_children
from src.app.AppData import AppData
from src.style.StyleToolbox import StyleData
from src.app.MainToolBar import MainActions, MainMenubar, MainToolbar
from src.control.ScheduleTimer import Scheduler
import numpy as np
import pandas as pd
pd.options.mode.copy_on_write = True
import matplotlib
matplotlib.use('Qt5Agg')
from matplotlib.backends.backend_qt import NavigationToolbar2QT as NavigationToolbar
from src.plotting.LamePlot import (
    create_plot, plot_map_mpl, plot_histogram, plot_correlation, get_scatter_data, plot_scatter,
    plot_ternary_map, plot_ndim, plot_pca, plot_clusters, cluster_performance_plot
)
from src.app.LameIO import LameIO
from src.app.FileDrop import classify_dropped_paths, mime_has_droppable_files, urls_to_local_paths
from src.project.ProjectManager import ProjectManager, PROJECT_FILE_SUFFIX
from src.control.FieldLogic import ControlDock
from src.data.AnalyteDialog import AnalyteDialog
from src.app.FieldDialog import FieldDialog
from src.style.StylingUI import StylingDock
from src.app.LameStatusBar import MainStatusBar
from src.common.TableFunctions import TableFcn as TableFcn
from src.tree.PlotTree import PlotTree
from src.plotting.CanvasWidget import CanvasWidget
from src.data.Masking import MaskDock
from src.plotting.CropImage import CropTool
from src.plotting.Profile import Profiling, ProfileDock
from src.data.Regression import RegressionDock
from src.common.geochronology import GeochronDock
from src.common.diffusion import DiffusionDock
from src.stoichiometry.dock import StoichiometryDock
from src.plotting.AnnotationDock import AnnotationDock
from src.project.ProjectFilesDock import ProjectFilesDock
from siesta.reSTNotes import NotesDock
from src.common.Browser import Browser
from src.workflow.Workflow import Workflow
from src.app.InfoViewer import InfoDock
from lame_core.config import (
    BASEDIR, APPDATA_PATH, ICONPATH, STYLE_PATH, load_stylesheet, user_data_dir,
    user_data_file,
)
from src.app.settings import prefs
from src.app.help_mapping import create_help_mapping
from src.control.Logger import LoggerConfig, auto_log_methods, log, no_log, LoggerDock
from src.common.Calculator import CalculatorDock
from src.tree.PlotRegistry import PlotRegistry
from src.workflow.ActionRecorder import ActionRecorder
from src.app.ReportWriter import ReportWriter
from src.workflow import WorkflowFile
from src.plotting.CustomMplCanvas import MplCanvas

import faulthandler
import sys
# A windowed (console=False) Windows build has sys.stderr = None, and enable() raises
# RuntimeError without a stream -- which crashed the frozen app at import.
if sys.stderr is not None:
    faulthandler.enable()

# to prevent segmentation error at startup
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
# setConfigOption('imageAxisOrder', 'row-major') # best performance

@auto_log_methods(logger_key='Main')
class MainWindow(QMainWindow):
    """Creates the MainWindow

    Attributes
    ----------
    app_data : AppData
        Properties and methods for the calling UI, in this case, MainWindow
    data : dict
        Dictionary of samples with sample IDs as keys
    style_data : StylingDock
        Properties and methods for styling plots and updating the Styling Dock
    """
    def __init__(self, app, *args, **kwargs):
        super(MainWindow, self).__init__(*args, **kwargs)
        self.app = app

        # this flag sets whether the plot can be updated.  Mostly off during change_sample
        self.plot_flag = False
        self.profile_state = False # True if profiling toggle is set to on
        self.polygon_state = False # True if polygon toggle is set to on
        self.field_control_settings = {} # a dictionary that keeps track of UI data for each toolBox page

        # setup initial logging options
        self.logger_options = {
                'Main': True,
                'UI': True,
                'IO': True,
                'Data': True,
                'Analysis': True,
                'Canvas': True,
                'Plot': True,
                'Style': True,
                'Tree': True,
                'Mask': True,
                'Calculator': True,
                'Image': True,
                'Polygon': True,
                'Profile': True,
                'Selector': True,
                'Browser': True,
                'Registry': True,
                'Notes': True,
                'Qt': True,
                'Info': True,
                'Error' : True,
                'Warning' : True,
            }
        LoggerConfig.set_options(self.logger_options)


        # The data dictionary will hold the data with a key for each sample
        #   contains:
        #       the dataframe raw, processed, and calculated fields
        #       data column attributes
        #       data attributes
        #       basic processing methods
        self.data = {}

        # Owns the current session's Project (samples, per-sample processing
        # state, dirty tracking) -- see src/project/ProjectManager.py. Created
        # before LameIO/MainToolBar since both depend on it.
        self.project_manager = ProjectManager(self)

        # The plot info dictionary holds information about the current plot
        self.plot_info = {}

        # initialize the application data
        #   contains:
        #       critical UI properties
        #       notifiers when properties change
        #       data structure and properties (DataHandling), data
        self.app_data = AppData(parent=self)
        self.style_data = StyleData(parent=self)
        
        # initialize plot registry for canvas and metadata management
        self.plot_registry = PlotRegistry(app_data=self.app_data, max_cached_canvases=10)

        # records structured, replayable action events for the Workflow dock and
        # the auto-report writer; see connect_action_recorder_sources
        self.action_recorder = ActionRecorder(parent=self)

        # appends a live .rst report to the Notes dock while a workflow runs
        self.report_writer = ReportWriter(self)

        # whether the "Record to Notes" toolbar toggle is on -- see
        # toggle_notes_capture / _refresh_notes_indicator
        self.notes_capture_enabled = False

        # used to schedule plot updates
        self.scheduler = Scheduler(callback=self.update_SV)

        # initialize the styling data and dock
        self.setupUI()

        self.connect_action_recorder_sources()

        self.help_mapping = create_help_mapping(self)

        # connect listeners for dynamic propagation
        prefs.settingsChanged.connect(self.on_ui_pref_changed)

        # initial apply
        self.on_ui_pref_changed()

        self.connect_app_data_observers(self.app_data)

        self.theme_manager = ThemeManager(initial="auto", parent=self)

        # Apply theme changes to all CustomToolButton instances
        self.theme_manager.theme_changed.connect(self._apply_theme_to_buttons)

        self.connect_actions()
        self.connect_widgets()

        # holds the custom field names and formulas set by the user in the calculator
        self.calc_dict = {}
        self.open_calculator()
        self.calculator.hide()

        self.info_tab = {}

        #self.init_canvas_widget()
        self.mpl_canvas = None # will hold the current canvas

        # Force initial update of theme
        self._apply_theme_to_buttons(self.theme_manager.theme)

        # self.mpl_canvas = MplCanvas()
        # self.mpl_canvas.axes.clear()
        # self.mpl_canvas.axes.imshow()
        # self.mpl_canvas.draw()


    def setupUI(self):
        """Initialize the UI"""
        # setup MainWindow
        self.setObjectName("MainWindow")
        self.resize(1158, 1073)
        #self.setMaximumSize(QSize(16777215, 16777215))
        icon = QIcon(str(ICONPATH / "LaME-64.svg"))
        self.setWindowIcon(icon)
        self.setUnifiedTitleAndToolBarOnMac(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)

        # Actions and Toolbar
        self.lame_action = MainActions(self)
        self.toolbar = MainToolbar(self, self.lame_action)
        self.menu_bar = MainMenubar(self, self.lame_action)
        self.setMenuBar(self.menu_bar)

        # Status bar
        self.statusbar = MainStatusBar(self)
        self.setStatusBar(self.statusbar)
        self._refresh_workflow_indicator()
        self._refresh_notes_indicator()

        # Central widget (canvas and toolbar)
        self.canvas_widget = CanvasWidget(ui=self, parent=self)
        self.setCentralWidget(self.canvas_widget)

        # Accept files/folders dragged from the file manager anywhere on the
        # window -- see dragEnterEvent()/dropEvent() below.
        self.setAcceptDrops(True)

        self.control_dock = ControlDock(ui=self)

        # Add this line to set the size policy
        self.control_dock.toolbox.setCurrentIndex(0)
        self.control_dock.toolbox.layout().setSpacing(2)

        self.open_plot_tree()

        self.style_dock = StylingDock(ui=self)
        self.style_dock.toolbox.setCurrentIndex(0)
        self.style_dock.toolbox.layout().setSpacing(2)

        self.control_dock.show()
        self.style_dock.show()

        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.control_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.style_dock)

        self.control_dock.setFloating(False)
        self.style_dock.setFloating(False)
        
        QMetaObject.connectSlotsByName(self)

        self.control_dock.reindex_tab_dict()
        self.style_dock.reindex_tab_dict()

        self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['sample'])

        self.init_tabs(enable=False)

        self.io = LameIO(ui=self, connect_actions=True)

        # initialize used classes
        self.crop_tool = CropTool(self)
        self.table_fcn = TableFcn(self)
        #self.clustertool = Clustering(self)

    def connect_actions(self):
        self.lame_action.connect_actions()

        self.canvas_widget.canvasWindow.currentChanged.connect(lambda _: self.canvas_widget.tab_changed())

    def connect_widgets(self):
        """ Connects widgets to their respective methods and lame_action.
        
        This method sets up the connections for various widgets in the MainWindow,
        including the toolBox, comboBoxes, and buttons. It ensures that user interactions
        with these widgets trigger the appropriate methods for updating the UI and data.
        """
        self.lame_action.FullMap.triggered.connect(self.control_dock.preprocess.reset_crop)

        # Crop is a checkable action: checking it arms the rubber band, unchecking
        # it abandons the crop. Applying happens on Enter inside the canvas (see
        # CropTool), so that throwing away computed fields takes a deliberate key.
        self.lame_action.Crop.toggled.connect(self.toggle_crop)

    
    def on_ui_pref_changed(self, *args):
        scale = prefs.scale

        # Global font
        p = prefs.property()
        QApplication.instance().setFont(p['font'])

        # Update entire main window (or other key components)
        apply_font_to_children(self, p['font'])

        # Optional: Apply specific toolbar font and scaling
        for child in self.findChildren(QToolButton):
            if 'reset' in child.objectName().lower():
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['reset_button_icon_size'])
            elif 'action' in child.objectName().lower():
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['toolbar_icon_size'])
            else:
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['toolbutton_icon_size'])

        for child in self.findChildren(CustomToolButton):
            if 'reset' in child.objectName().lower():
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['reset_button_icon_size'])
            elif 'action' in child.objectName().lower():
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['toolbar_icon_size'])
            else:
                child.setFont(p['toolbar_font'])
                child.setIconSize(p['toolbutton_icon_size'])

        for child in self.findChildren(QLabel):
            child.setFont(p['font'])

        for child in self.findChildren(QTreeView):
            child.setFont(p['font'])

        for child in self.findChildren(QComboBox):
            child.setFont(p['font'])

        for child in self.findChildren(CustomComboBox):
            child.setFont(p['font'])

        # propagate to other custom buttons: they should listen to prefs.scaleChanged or
        # you can emit a custom signal here for modules to pick up

    def _apply_theme_to_buttons(self, theme):
        for btn in self.findChildren(CustomToolButton):
            btn.set_theme(theme)

        for btn in self.findChildren(CustomAction):
            btn.set_theme(theme)

        self.control_dock.toolbox.set_theme(theme)
        self.style_dock.toolbox.set_theme(theme)
        
        # Apply theme to MaskDock if it exists
        if hasattr(self, 'mask_dock'):
            # Apply theme directly to MaskDock
            self.mask_dock.apply_theme(theme)
            # Force complete style refresh for the MaskDock and its components
            # This ensures that stylesheets are properly applied after theme changes
            self._force_widget_style_refresh(self.mask_dock)

    def _force_widget_style_refresh(self, widget):
        """Force a complete style refresh on a widget and all its children"""        
        # Apply direct stylesheet to QGroupBox widgets based on current theme
        current_theme = self.theme_manager.theme
        
        # Define theme-specific styles for QGroupBox
        if current_theme == "dark":
            groupbox_style = """
            QGroupBox {
                border: none;
                border-radius: 3px;
                background-color: #282828;
                font: 10px;
                margin-top: 15px;
                color: #ffffff;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left; 
                padding: 0 3px;
                color: #ffffff;
            }
            """
        else:  # light theme
            groupbox_style = """
            QGroupBox {
                border: none;
                border-radius: 3px;
                background-color: #e0e0e0;
                font: 10px;
                margin-top: 15px;
                color: #000000;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left; 
                padding: 0 3px;
                color: #000000;
            }
            """
        
        # Apply styles to all QGroupBox widgets in MaskDock
        from PyQt6.QtWidgets import QGroupBox
        groupboxes = widget.findChildren(QGroupBox)
        log(f"Found {len(groupboxes)} QGroupBox widgets in MaskDock", prefix="Style")
        for groupbox in groupboxes:
            log(f"Applying theme to QGroupBox: {groupbox.title()}", prefix="Style")
            groupbox.setStyleSheet(groupbox_style)
            groupbox.update()
            groupbox.repaint()  # Force immediate repaint
        
        # Standard style refresh for all other widgets
        style = widget.style()
        if style:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()
        
        # Recursively refresh all child widgets
        for child_widget in widget.findChildren(QWidget):
            if not isinstance(child_widget, QGroupBox):  # Skip QGroupBox, already handled above
                child_style = child_widget.style()
                if child_style:
                    child_style.unpolish(child_widget)
                    child_style.polish(child_widget)
                child_widget.update()

    def init_tabs(self, enable=False):
        """Enables/disables UI for user.

        Enables control (left) toolbox, mask dock, info dock, and calculator.

        Parameters
        ----------
        enable : bool, optional
            Enables/disables select UI controls for user, by default False
        """
        self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['sample'])

        if not enable:
            self.control_dock.init_field_widgets(self.style_data.axis_settings)

            self.control_dock.preprocess.setEnabled(False)
            self.control_dock.field_viewer.setEnabled(False)
            if hasattr(self, "spot_tools"):
                self.control_dock.spot_tools.setEnabled(False)
            self.control_dock.scatter.setEnabled(False)
            self.control_dock.ndimensional.setEnabled(False)
            self.control_dock.dimreduction.setEnabled(False)
            self.control_dock.clustering.setEnabled(False)
            if hasattr(self, "special_tools"):
                self.control_dock.special_tools.setEnabled(False)
            if hasattr(self, "mask_dock"):
                self.mask_dock.tab_widgets.setTabEnabled(0,False)
                self.mask_dock.tab_widgets.setTabEnabled(1,False)
                self.mask_dock.tab_widgets.setTabEnabled(2,False)
            if hasattr(self, "info_dock"):
                self.info_dock.setEnabled(False)
            if hasattr(self, "calculator"):
                self.calculator.setEnabled(False)
            self.style_dock.toolbox.setEnabled(False)
        else:
            self.control_dock.preprocess.setEnabled(True)
            self.control_dock.field_viewer.setEnabled(True)
            if hasattr(self,"spot_tools"):
                self.control_dock.spot_tools.setEnabled(True)
            self.control_dock.scatter.setEnabled(True)
            self.control_dock.ndimensional.setEnabled(True)
            self.control_dock.dimreduction.setEnabled(True)
            self.control_dock.clustering.setEnabled(True)
            if hasattr(self,"special_tools"):
                self.control_dock.special_tools.setEnabled(True)
            if hasattr(self, "mask_dock"):
                self.mask_dock.tab_widgets.setTabEnabled(0,True)
                self.mask_dock.tab_widgets.setTabEnabled(1,True)
                self.mask_dock.tab_widgets.setTabEnabled(2,True)
            if hasattr(self, "info_dock"):
                self.info_dock.setEnabled(True)
            if hasattr(self, "calculator"):
                self.calculator.setEnabled(True)
            self.style_dock.toolbox.setEnabled(True)


    def quit(self, *args):
        """Shutdown function

        Closes the window, which triggers `closeEvent()`'s unsaved-changes
        prompt before the app actually exits.
        """
        self.close()

    def closeEvent(self, event):
        """Prompt to save unsaved project changes before the app closes.

        Fires for both `quit()` (File/LaME menu) and the window's native
        close button -- Qt routes both through `closeEvent()`. Delegates to
        `ProjectManager.close_project()` for the actual Save/Discard/Cancel
        prompt and teardown, so there's one implementation of that logic,
        not a second one here.
        """
        if self.project_manager.close_project():
            self._teardown_workflow_webengine()
            event.accept()
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # Drag and drop of sample files / folders / project manifests
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event):
        """Accept a drag only if it carries something the app can open.

        Qt delivers a drag to the first ancestor under the cursor that has
        ``acceptDrops()`` set and never falls through, so widgets that accept
        drops for their own purposes (the Multi View tab, the reorderable
        tables, floating docks) forward file drags here explicitly.
        """
        if mime_has_droppable_files(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if mime_has_droppable_files(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = urls_to_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        # Defer past the drag session: open_project() may raise a modal
        # Save/Discard/Cancel prompt, and opening one inside the drop
        # callback leaves the source application's drag hung on macOS.
        QTimer.singleShot(0, lambda: self.handle_dropped_paths(paths))

    def handle_dropped_paths(self, paths):
        """Open/add whatever was dropped: a project manifest, ``*.lame.csv``
        files and/or folders of them.

        Parameters
        ----------
        paths : list of (str or Path)

        Returns
        -------
        bool
            True if anything was opened or added.
        """
        pm = self.project_manager
        status = pm.status_manager
        plan = classify_dropped_paths(paths)
        log(f"Dropped paths: projects={plan.projects} samples={plan.samples} "
            f"rejected={plan.rejected}", prefix="IO")

        try:
            if plan.projects:
                manifest = plan.projects[0]
                pm.open_project(manifest)
                opened = (pm.current_project is not None
                          and pm.current_project.manifest_path is not None
                          and Path(pm.current_project.manifest_path).resolve() == manifest.resolve())
                if not opened:
                    # User cancelled the dirty prompt or the file vanished;
                    # don't go on to add samples to the wrong project.
                    return False
                if len(plan.projects) > 1:
                    status.show_message(
                        f"Opened {manifest.name}; only one project can be open at a time.")

            added = []
            if plan.samples:
                added = pm.add_samples(plan.samples)

            if plan.rejected:
                names = ', '.join(p.name for p in plan.rejected[:3])
                if plan.is_empty:
                    status.show_message(
                        f"Cannot open {names}: drop *.lame.csv files, a folder of them, "
                        f"or a *{PROJECT_FILE_SUFFIX} project file.")
                else:
                    log(f"Ignored dropped item(s): {names}", prefix="IO")

            return bool(plan.projects) or bool(added)
        except Exception as e:
            log(f"Drop failed: {e}", prefix="Error")
            status.show_message(f"Could not open dropped item(s): {e}")
            return False

    def _teardown_workflow_webengine(self):
        """Explicitly destroy the Workflow dock's QWebEngineView before the app quits.

        `Workflow` (`src/workflow/Workflow.py`) deliberately calls
        `self.setParent(None)` to stay a true top-level window, which also takes
        it out of Qt's parent-child auto-delete tree -- its `QWebEngineView` would
        otherwise only get destroyed whenever Python's GC happens to drop the last
        reference to `self.workflow`, with no guarantee that happens before (or
        long after) `QApplication` itself starts tearing down. Chromium's
        WebEngine shutdown needs a live, still-spinning event loop to run its own
        deferred cleanup; deleting it here, synchronously, while everything is
        still fully alive, avoids racing that cleanup against interpreter/app
        shutdown (observed as intermittent SIGBUS crashes inside
        `QWebEnginePagePrivate::releaseProfile`/`ProfileAdapter` teardown).
        """
        if not hasattr(self, 'workflow'):
            return
        workflow = self.workflow
        del self.workflow
        try:
            workflow.web_view.setPage(None)
        except RuntimeError:
            pass
        workflow.close()
        workflow.web_view.deleteLater()
        workflow.deleteLater()

        # Chromium's WebEngine shutdown is asynchronous across several posted
        # events/IPC round-trips, not something a single processEvents() call
        # flushes -- give the loop real idle time to finish it here, while the
        # app is still fully alive, instead of racing it against interpreter
        # shutdown.
        loop = QEventLoop()
        QTimer.singleShot(500, loop.quit)
        loop.exec()

    def open_tab(self, tab_name):
        """Opens specified toolBox tab

        Opens the specified tab in ``MainWindow.toolbox``

        Parameters
        ----------
        tab_name : str
            opens tab, values: 'samples', 'preprocess', 'spot data', 'filter',
            'scatter', 'ndim', pca', 'filters','clustering', 'clusters', 'polygons',
            'profiles', 'special'
        """
        match tab_name.lower():
            case 'samples':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['sample'])
                self.control_dock.toolbox.show()
            case 'preprocess':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['process'])
                self.control_dock.toolbox.show()
            case 'spot data':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['spot'])
                self.control_dock.toolbox.show()
            case 'polygons':
                self.mask_dock.tab_widgets.setCurrentIndex(self.mask_tab['polygon'])
                self.mask_dock.show()
            case 'scatter':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['scatter'])
                self.control_dock.toolbox.show()
            case 'ndim':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['ndim'])
                self.control_dock.toolbox.show()
            case 'multidimensional':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['dim_red'])
                self.control_dock.toolbox.show()
            case 'filters':
                self.mask_dock.tab_widgets.setCurrentIndex(self.mask_tab['filter'])
                self.mask_dock.tab_widgets.show()
            case 'clustering':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['cluster'])
                self.control_dock.toolbox.show()
            case 'clusters':
                self.mask_dock.tab_widgets.setCurrentIndex(self.mask_tab['cluster'])
                self.mask_dock.tab_widgets.show()
            case 'special':
                self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['special'])
                self.control_dock.toolbox.show()
            case 'info':
                self.info_dock.tabWidgetInfo.setCurrentIndex(self.info_tab['info'])
                self.info_dock.tabWidgetInfo.show()

    def toggle_dock_visibility(self, dock, button=None):
        """Toggles the visibility and checked state of a dock and its controlling button

        _extended_summary_

        Parameters
        ----------
        dock : QDockWidget
            Dock widget to show or hide.
        button : QToolButton, QPushButton, QAction, optional
            Changes the checked state of button, by default None
        """        
        if dock.isVisible():
            dock.hide()
            if button is not None:
                button.setChecked(False)
        else:
            dock.show()
            if button is not None:
                button.setChecked(True)

    def connect_app_data_observers(self, app_data):
        #app_data.add_observer("sort_method", self.update_sort_method)
        app_data.selectedClustersChanged.connect(self.update_selected_clusters_spinbox)

    def toggle_action_capture(self, enabled):
        """Toggle auto-capture of recorded actions into the active workflow file.

        Capture works whether or not the Workflow dock is open: actions are
        appended directly to the active workflow file on disk (see
        `_record_to_active_workflow`), and the dock - if and when it's open -
        is kept in sync via `Workflow.reload_active_file`. The first time
        capture is turned on for a project with no active workflow file yet,
        the user is prompted to create or open one (`ensure_active_workflow_file`).

        Parameters
        ----------
        enabled : bool
            New capture state, from the `CaptureToggle` toolbar/menu action.
        """
        if enabled and self.ensure_active_workflow_file() is None:
            # user cancelled the create/open prompt - revert the toggle and stay off
            self.lame_action.CaptureToggle.setChecked(False)
            return
        self.action_recorder.set_capture_enabled(enabled)
        self._refresh_workflow_indicator()

    def _refresh_workflow_indicator(self):
        """Push the current workflow-file/capture state to the status bar's
        Workflow light -- see LameStatusBar.set_workflow_status for what the
        three colors mean. Called from every place that changes either
        `app_data.active_workflow_file` or `action_recorder.capture_enabled`.
        """
        self.statusbar.set_workflow_status(
            self.app_data.active_workflow_file is not None,
            self.action_recorder.capture_enabled,
        )

    def toggle_notes_capture(self, enabled):
        """Toggle auto-capture of recorded plot events into the open Notes file.

        Independent of any Workflow run -- see `ReportWriter`'s module
        docstring for why this only captures `plot` events (not every
        recorded action) and how it composes safely with a workflow run's
        own "Record notes" session via `reason='manual'`.

        Unlike `toggle_action_capture`, there's no file-creation prompt:
        Notes files are auto-managed per sample
        (`ProjectManager.notes_path_for_sample`), so turning capture on just
        creates/loads the current sample's file via `refresh_notes_file()`.
        With no sample loaded there's still nowhere to write, and the
        indicator stays gray.

        Parameters
        ----------
        enabled : bool
            New capture state, from the `RecordNotesToggle` toolbar/menu action.
        """
        self.notes_capture_enabled = enabled
        if enabled:
            # Recording into Notes implies a notes file to record into --
            # open_notes() creates the dock (if needed) and, through
            # refresh_notes_file(), the current sample's file. ReportWriter
            # would otherwise only do this on the first recorded event.
            self.open_notes()
            self.report_writer.start_session(
                reason='manual',
                title=f"Notes recording - {datetime.now():%Y-%m-%d %H:%M:%S}",
            )
        else:
            self.report_writer.end_session(reason='manual')
        self._refresh_notes_indicator()

    def refresh_notes_file(self):
        """Point the open Notes editor at the current sample's notes file.

        The file is created if it doesn't exist yet and loaded if it does --
        both handled by the `notes_file` setter, which also (re)starts the
        Notes autosave timer. Every place the answer can change routes
        through here: opening Notes, switching sample, turning notes
        recording on, and saving a previously-untitled project (whose notes
        move out of the scratch directory, see
        `ProjectManager._migrate_scratch_dir`).

        A no-op when Notes has never been opened, and safe with no project or
        sample -- `notes_path_for_sample()` returns None there and the setter
        handles it (status message only, no crash).
        """
        if not hasattr(self, 'notes_dock'):
            return
        self.notes_dock.notes.notes_file = self.project_manager.notes_path_for_sample(
            self.app_data.sample_id
        )
        self._refresh_notes_indicator()

    def _refresh_notes_indicator(self):
        """Push the current notes-file/recording state to the status bar's
        Notes light -- see LameStatusBar.set_notes_status for what the three
        colors mean. Called from every place that changes `notes_dock.notes.
        notes_file` or `notes_capture_enabled`.
        """
        has_file = hasattr(self, 'notes_dock') and self.notes_dock.notes.notes_file is not None
        self.statusbar.set_notes_status(has_file, self.notes_capture_enabled)

    def ensure_active_workflow_file(self):
        """Return the project's active workflow file, prompting to create/open one if unset.

        Returns
        -------
        Path or None
            The active workflow file, or None if the user cancelled the prompt.
        """
        if self.app_data.active_workflow_file is not None:
            return self.app_data.active_workflow_file

        box = QMessageBox(self)
        box.setWindowTitle("Workflow File")
        box.setText("No workflow file is active for this project yet.")
        box.setInformativeText("Create a new workflow file, or open an existing one?")
        new_btn = box.addButton("New...", QMessageBox.ButtonRole.AcceptRole)
        open_btn = box.addButton("Open...", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()

        clicked = box.clickedButton()
        if clicked is new_btn:
            return self.new_workflow()
        elif clicked is open_btn:
            path, _ = QFileDialog.getOpenFileName(self, "Open Workflow", "", "LaME Workflow (*.json)")
            if not path:
                return None
            self.set_active_workflow_file(path)
            return self.app_data.active_workflow_file
        return None

    def new_workflow(self):
        """Create a new, empty workflow file and make it the project's active workflow.

        Reachable from the main program independent of the Workflow dock (see
        `CaptureToggle`'s prompt and the `NewWorkflow` toolbar/menu action) -
        the active-workflow-file model doesn't require the dock to ever have
        been opened.

        Returns
        -------
        Path or None
            The new file's path, or None if the user cancelled.
        """
        path, _ = QFileDialog.getSaveFileName(self, "New Workflow", "", "LaME Workflow (*.json)")
        if not path:
            return None
        WorkflowFile.save_workflow_file(path, WorkflowFile.new_workflow_payload())
        self.set_active_workflow_file(path)
        return self.app_data.active_workflow_file

    def set_active_workflow_file(self, path, reload=True):
        """Set the project's active workflow file and sync the Workflow window if open.

        Parameters
        ----------
        path : str or Path
            Workflow file to make active.
        reload : bool, optional
            Load the file into the open Workflow window's workspace. False
            when the window's workspace is already what the file holds (it
            just saved or opened it). By default True.
        """
        self.app_data.active_workflow_file = Path(path)
        if reload and hasattr(self, 'workflow'):
            self.workflow.reload_active_file()
        self.project_manager.mark_dirty('workflow linked')
        self._refresh_workflow_indicator()

    def open_workflow_file(self):
        """Open an existing workflow file and make it the project's active workflow.

        Unlike `open_workflow` (which opens the Workflow *dock*), this only
        needs a file - it works whether or not the dock is open, syncing it via
        `set_active_workflow_file` if it happens to be.
        """
        path, _ = QFileDialog.getOpenFileName(self, "Open Workflow", "", "LaME Workflow (*.json)")
        if not path:
            return
        self.set_active_workflow_file(path)

    def save_workflow_file(self):
        """Save the active workflow to a chosen location.

        If the Workflow dock is open, delegates to `Workflow.save_workflow`
        (dumps the live Blockly workspace). Otherwise saves a copy of the
        active workflow file's current on-disk content ("Save As"), since
        captured actions are already written straight to it as they happen.
        """
        if hasattr(self, 'workflow'):
            self.workflow.save_workflow()
            return

        if self.app_data.active_workflow_file is None:
            self.statusbar.showMessage("No active workflow to save", 4000)
            return

        path, _ = QFileDialog.getSaveFileName(self, "Save Workflow", "", "LaME Workflow (*.json)")
        if not path:
            return
        payload = WorkflowFile.load_workflow_file(self.app_data.active_workflow_file)
        WorkflowFile.save_workflow_file(path, payload)
        self.set_active_workflow_file(path)

    def close_workflow_file(self):
        """Detach the project's active workflow file.

        Turns capture off first (it requires an active file to write into) and
        clears the Workflow dock's view if open. The file itself is untouched
        on disk - this only stops treating it as "active" for this project.
        """
        if self.action_recorder.capture_enabled:
            self.lame_action.CaptureToggle.setChecked(False)
        had_active_file = self.app_data.active_workflow_file is not None
        self.app_data.active_workflow_file = None
        if hasattr(self, 'workflow'):
            self.workflow.clear_workflow()
        if had_active_file:
            self.project_manager.mark_dirty('workflow closed')
        self._refresh_workflow_indicator()
        self.statusbar.showMessage("Workflow closed", 4000)

    def snapshot_workflow(self):
        """Capture the most recent plot's settings and data state into the active workflow file.

        Unlike auto-captured actions (filters, analyte selection, clustering,
        etc., recorded as they happen), a snapshot is an explicit, on-demand
        record of the *current* plot - its type, style settings, and the field
        selection that produced it. There's no Blockly block for this yet (see
        `ActionRecorder.build_block_state`), so it's appended to the workflow
        file's ``snapshots`` list (`WorkflowFile.append_snapshot`) rather than
        as a block, and separately recorded via `ActionRecorder` so it also
        shows up in the live `.rst` report during a workflow run.
        """
        if not self.plot_info:
            self.statusbar.showMessage("No plot to snapshot yet", 4000)
            return

        data = self.app_data.current_data
        plot_type = self.plot_info.get('plot_type')
        fields_used = list(data.processed.match_attributes({'use': True})) if data is not None else []

        snapshot = {
            'sample_id': self.app_data.sample_id,
            'plot_type': plot_type,
            'plot_name': self.plot_info.get('plot_name'),
            'style': self.style_data.style_dict.get(plot_type, {}),
            'fields_used': fields_used,
        }

        path = self.ensure_active_workflow_file()
        if path is None:
            return
        payload = WorkflowFile.load_workflow_file(path)
        WorkflowFile.append_snapshot(payload, snapshot)
        WorkflowFile.save_workflow_file(path, payload)

        self.action_recorder.record('snapshot', f"Snapshot of {plot_type or 'plot'}", snapshot, force=True)
        self.statusbar.showMessage(f"Snapshot added to workflow: {plot_type}", 4000)

    def _record_to_active_workflow(self, event):
        """Append a recorded action to the active workflow, if applicable.

        Connected unconditionally to `action_recorder.actionRecorded` (see
        `connect_action_recorder_sources`) - this is what lets capture work
        without the Workflow window ever being open. Only appends when capture
        is enabled or the event was force-pushed (e.g. an "Add to Workflow"
        action), only for action types with a matching Blockly block
        (`event['block_state']` is not None; see `ActionRecorder.build_block_state`),
        and never for actions taken by a running workflow (``source='workflow'``).

        Captured blocks are chained into one runnable sequence (see
        `WorkflowFile.append_block`): an empty workflow starts with a
        ``load_directory`` block for the sample's data and a ``select_samples``
        block for the sample the first action applies to.

        If the Workflow window is open, the block is added to its live
        workspace, which is then written to the file - so unsaved edits in
        the window are kept rather than replaced by the file's content.

        Parameters
        ----------
        event : dict
            Event dict produced by `ActionRecorder.record`.
        """
        if event['block_state'] is None or event.get('source') == 'workflow':
            return
        if not (self.action_recorder.capture_enabled or event.get('force')):
            return

        path = self.ensure_active_workflow_file()
        if path is None:
            return

        sample_id = (event['fields'].get('sample_id')
                     or (event['fields'].get('metadata') or {}).get('sample_id')
                     or self.app_data.sample_id)
        if event['block_state']['type'] == 'plot_map':
            field = event['block_state']['fields'].get('field')
            data = self.data.get(sample_id)
            if data is None or field not in data.processed.columns:
                return  # not a plot this sample can reproduce
        data_dir = self._sample_data_dir(sample_id)
        blocks = [event['block_state']]
        if event['block_state']['type'] != 'select_samples' and sample_id:
            # make sure the captured action applies to the right sample
            blocks.insert(0, {'type': 'select_samples', 'fields': {'SAMPLE_IDS': sample_id}})

        if hasattr(self, 'workflow') and self.workflow.is_ready():
            for block in blocks:
                self.workflow.append_captured_block(block, data_dir)
            self.workflow.write_active_file()
        else:
            payload = WorkflowFile.load_workflow_file(path)
            for block in blocks:
                WorkflowFile.append_block(payload, block['type'], block['fields'], data_dir=data_dir)
            WorkflowFile.save_workflow_file(path, payload)

        self.statusbar.showMessage(f"Added to workflow: {event['label']}", 4000)

    def _sample_data_dir(self, sample_id):
        """Directory holding `sample_id`'s data file, or None if unknown.

        Parameters
        ----------
        sample_id : str
            Sample to look up in the current project.

        Returns
        -------
        Path or None
        """
        project = self.project_manager.current_project
        entry = project.samples.get(sample_id) if (project and sample_id) else None
        if entry is not None and entry.sample_path is not None:
            return Path(entry.sample_path).parent
        directory = getattr(self.app_data, 'selected_directory', None)
        return Path(directory) if directory else None

    def connect_action_recorder_sources(self):
        """Wire the sources that feed `self.action_recorder`.

        Connects signals from objects that exist for the lifetime of the app
        (`app_data`, `plot_registry`, `control_dock`'s clustering/dim-red pages),
        plus `_record_to_active_workflow`, which persists captured actions
        regardless of whether the Workflow dock is open. The Mask Dock's
        `FilterTab.filtersApplied` is lazily created, so it's connected
        separately in `open_mask_dock`.
        """
        self.action_recorder.actionRecorded.connect(self._record_to_active_workflow)
        self.app_data.sampleChanged.connect(self._record_sample_changed)
        self.app_data.fieldSelectionChanged.connect(self._record_field_selection_changed)
        self.plot_registry.plotRegistered.connect(self._record_plot_registered)
        self.control_dock.clustering.clusteringComputed.connect(self._record_clustering_computed)
        self.control_dock.dimreduction.dimRedComputed.connect(self._record_dim_red_computed)

    def _record_sample_changed(self, sample_id):
        if not sample_id:
            return
        self.action_recorder.record('sample_change', f"Sample changed to '{sample_id}'", {'sample_id': sample_id})

    def _record_field_selection_changed(self, fields, norms, use_normalized):
        if not fields:
            return
        self.action_recorder.record(
            'field_selection',
            f"Selected {len(fields)} field(s): {', '.join(fields)}",
            {'fields': fields, 'norms': norms, 'use_normalized': use_normalized},
        )

    def _record_filters_applied(self, filter_df):
        active = filter_df[filter_df['use']] if 'use' in filter_df.columns else filter_df
        self.action_recorder.record(
            'filter',
            f"Applied {len(active)} filter(s)",
            {'filter_df': filter_df, 'sample_id': self.app_data.sample_id},
        )

    def _record_plot_registered(self, plot_id):
        metadata = self.plot_registry.get_plot_metadata(plot_id)
        if not metadata:
            return
        plot_type = metadata.get('plot_type', 'plot')
        self.action_recorder.record(
            'plot',
            f"Generated {plot_type} plot",
            {'plot_id': plot_id, 'metadata': metadata},
        )

    def _record_clustering_computed(self, info):
        self.action_recorder.record(
            'clustering',
            f"Ran clustering ({info.get('method')}, {info.get('n_clusters')} clusters)",
            info,
        )

    def _record_dim_red_computed(self, info):
        self.action_recorder.record(
            'dim_red',
            f"Ran dimensional reduction ({info.get('method')}, {info.get('n_components')} components)",
            info,
        )

    # -------------------------------
    # UI update functions
    # Executed when a property is changed
    # -------------------------------

    #def update_sort_method(self, new_method):
    #    self.plot_tree.sort_tree(new_method)
    #    self.app_data.current_data.sort_data(new_method)


    def change_directory(self):
        # this will replace reset_analysis
        pass

    def change_sample(self):
        """Changes sample and plots first map.

        The UI is updated with a newly or previously loaded sample data."""
        # set plot flag to false, allow plot to update only at the end
        self.plot_flag = False

        if not self.app_data.sample_id:
            # No sample selected -- e.g. the sample list was just cleared
            # (ProjectManager.close_project() sets sample_list = []). The
            # rest of this method assumes a current sample (current_data,
            # field_dict, etc. would all be None/empty); nothing to load or
            # refresh here.
            self.lame_action.toggle_actions(False)
            self.plot_flag = True
            return

        if self.app_data.sample_id not in self.data:
            self.io.initialize_sample_object(outlier_method=self.control_dock.preprocess.comboBoxOutlierMethod.currentText(), negative_method = self.control_dock.preprocess.comboBoxNegativeMethod.currentText())
            self.control_dock.preprocess.connect_data_observers(self.app_data.current_data)
            # enable widgets that require self.data not be empty
            if self.data:
                self.lame_action.toggle_actions(True)
            else:
                self.lame_action.toggle_actions(False)
            
            # add sample to the plot tree
            self.plot_tree.add_sample(self.app_data.sample_id)
            self.plot_tree.update_tree()

        self._swap_cluster_entries()

        self.update_mask_and_profile_widgets()

        # sort data
        self.plot_tree.sort_tree(self.app_data.sort_method)

        # precalculate custom fields
        if hasattr(self, "calculator") and self.calculator.precalculate_custom_fields:
            for name in self.calc_dict:
                if name in self.app_data.current_data.processed.columns:
                    continue
                self.calculator.comboBoxFormula.setCurrentText(name)
                self.calculator.calculate_new_field(save=False)

        # reset flags
        self.app_data.update_cluster_flag = True
        self.app_data.update_pca_flag = True

        # update ui
        self.update_ui_on_sample_change()
        self.update_widget_data_on_sample_change()

        # Force a full refresh (not just an assignment guarded on "did the value
        # change") so the coordinate axes (Xc/Yc extents, fields, widgets) are
        # re-initialized for the newly-loaded sample even when the plot type is
        # already 'field map' -- the common case when switching between samples.
        self.control_dock.update_plot_type('field map', force=True)
        self.style_dock.update_plot_type(force=True)

        if 'Analyte' in self.app_data.field_dict:
            self.app_data.c_field_type = 'Analyte'
            self.app_data.c_field = self.app_data.field_dict['Analyte'][0]
        elif 'Ratio' in self.app_data.field_dict:
            self.app_data.c_field_type = 'Ratio'
            self.app_data.c_field = self.app_data.field_dict['Ratio'][0]
        else:
            self.app_data.c_field_type = self.app_data.field_dict[0]
            self.app_data.c_field = self.app_data.field_dict[self.app_data.field_dict[0]][0]

        # allow plots to be updated again
        self.plot_flag = True

        # trigger update to plot
        self.schedule_update()

    def _swap_cluster_entries(self):
        """Hand ``app_data.cluster_dict``'s cluster groups to the new sample.

        The groups (names, colors, links) describe one sample's labels, but
        ``cluster_dict`` is app-wide: stash them on the sample they belong to
        and load the incoming sample's own, so switching samples neither
        leaks groups across samples nor loses them (they are also what a
        project saves -- see ``SampleObj.export_processing_state``).
        """
        # Tracked by object, not id: closing a project and reopening it gives
        # a new SampleObj under the same id, which still needs restoring.
        incoming = self.app_data.current_data
        outgoing = getattr(self, '_cluster_entries_sample', None)
        if outgoing is incoming:
            return
        if outgoing is not None and self.data.get(outgoing.sample_id) is outgoing:
            self.app_data.stash_cluster_entries(outgoing)
        self.app_data.restore_cluster_entries(incoming, self.style_data)
        self._cluster_entries_sample = incoming

    def update_ui_on_sample_change(self):
        # reset all plot types on change of tab to the first option
        for key in self.field_control_settings:
            self.field_control_settings[key]['saved_index'] = 0

        self.init_tabs(enable=True)

        self.control_dock.preprocess.toolButtonAutoScale.clicked.connect(lambda: self.app_data.current_data.auto_scale_value(self.control_dock.preprocess.toolButtonAutoScale.isChecked()))

        # update slot connections that depend on the sample
        self.control_dock.preprocess.toolButtonOutlierReset.clicked.connect(lambda: self.app_data.current_data.reset_data_handling(self.control_dock.preprocess.comboBoxOutlierMethod.currentText(), self.control_dock.preprocess.comboBoxNegativeMethod.currentText()))

        # add spot data
        if hasattr(self, "spot_tab") and not self.app_data.current_data.spotdata.empty:
            self.io.populate_spot_table()

        # update docks
        if hasattr(self, "mask_dock"):
            self.update_mask_dock()

        # change notes file to new sample.  This creates the file (or loads an
        # existing one) and restarts the autosave timer.
        self.refresh_notes_file()


        if hasattr(self,"info_dock"):
            self.info_dock.update_tab_widget()

        # set canvas to single view
        self.canvas_widget.canvasWindow.setCurrentIndex(self.canvas_widget.tab_dict['sv'])
        self.canvas_widget.tab_changed()
        
        # set toolbox tab indexes
        self.style_dock.toolbox.setCurrentIndex(0)
        self.control_dock.toolbox.setCurrentIndex(self.control_dock.tab_dict['sample'])
        self.control_dock.toolbox_changed()

        # update combobox to reflect list of available field types and fields
        #self.update_field_type_combobox_options(self.comboBoxFieldTypeC, self.comboBoxFieldC)

    def update_widget_data_on_sample_change(self):
        self.control_dock.update_field_combobox_options(self.control_dock.ndimensional.comboBoxNDimAnalyte)

        data = self.app_data.current_data

        # update dx, dy, nx, ny
        self.control_dock.preprocess.update_dimension('x', data.dx)
        self.control_dock.preprocess.update_dimension('y', data.dy)
        self.control_dock.preprocess.update_resolution('x', data.nx)
        self.control_dock.preprocess.update_resolution('y', data.ny)

        # update c_field_type and c_field
        self.app_data.c_field_type = 'Analyte'
        field = ''
        selected_analytes = self.app_data.selected_fields(field_type='Analyte')
        if len(selected_analytes) == 0:
            field = data.processed.match_attribute('data_type','Analyte')[0]
        else:
            field = selected_analytes[0]
        self.app_data.c_field = field

        # hist_bin_width and should be updated along with hist_num_bins
        self.app_data.hist_num_bins = self.app_data._default_hist_num_bins

        # update UI with auto scale and neg handling parameters from 'Analyte Info'
        self.update_autoscale_widgets(field=self.control_dock.comboBoxFieldC.currentText(), field_type=self.control_dock.comboBoxFieldTypeC.currentText())

        # reference chemistry is set when the data are initialized
        data.ref_chem = self.app_data.ref_chem

        # update multidim method, pcx to 1 and pcy to 2 (if pca exists)
        # ???
        # update cluster method and cluster properties (if cluster exists)
        # ???

    def update_mask_and_profile_widgets(self):
        #update filters, polygon, profiles with existing data
        self.lame_action.ClearFilters.setEnabled(False)
        # ROIMask covers committed/selected ROIs (roi_selection_mask) -- the
        # only thing that actually filters the map now (see
        # DataHandling.recompute_mask). filter_mask (the live filter table,
        # which always mirrors whichever ROI is currently selected for
        # editing, kept in sync on every edit -- see FilterTab._sync_
        # active_roi_and_refresh) is checked here too, redundantly but
        # harmlessly, since it always agrees with roi_selection_mask by the
        # time this runs.
        if np.all(self.app_data.current_data.filter_mask) and np.all(self.app_data.current_data.roi_selection_mask):
            self.lame_action.ROIMask.setEnabled(False)
        else:
            self.lame_action.ROIMask.setEnabled(True)
            self.lame_action.ClearFilters.setEnabled(True)

        if np.all(self.app_data.current_data.polygon_mask):
            self.lame_action.PolygonMask.setEnabled(False)
        else:
            self.lame_action.PolygonMask.setEnabled(True)
            self.lame_action.ClearFilters.setEnabled(True)

        if np.all(self.app_data.current_data.cluster_mask):
            self.lame_action.ClusterMask.setEnabled(False)
        else:
            self.lame_action.ClusterMask.setEnabled(True)
            self.lame_action.ClearFilters.setEnabled(True)

        if hasattr(self, "mask_dock"):
            #reset filter table, keeping any persistent filters
            persistent = self.mask_dock.filter_tab.filter_table.column_to_list("Persistent")
            if all(persistent):
                pass
            elif any(persistent):
                for row in range(len(persistent)-1,-1,-1):
                    if not persistent[row]:
                        self.mask_dock.filter_tab.filter_table.removeRow(row)
            else:
                self.mask_dock.filter_tab.filter_table.clearContents()
                self.mask_dock.filter_tab.filter_table.setRowCount(0)

            ##### Add back in the persistent filters

        #clear polygons
        if hasattr(self, "mask_dock"):
            if hasattr(self.mask_dock, "polygon_tab"):
                # self.polygon is created in mask_dock.polygon_tab
                self.mask_dock.polygon_tab.polygon_manager.clear_polygons()
                # The table belongs to whichever sample is now current, so it
                # has to be rebuilt here -- clear_polygons only removes the
                # artists (it deliberately leaves the table alone, since it
                # also runs on every replot).
                self.mask_dock.polygon_tab.refresh_polygons()

        #clear profiling
        if hasattr(self, "profile_dock"):
            self.profile_dock.profiling.clear_profiles()
            self.profile_dock.profile_toggle.setChecked(False)


    def reset_checked_items(self,item):
        """Resets tool buttons as filters/masks are toggled

        Parameters
        ----------
        item : str
            Identifier associated with toggle button that was clicked.
        """        
        #unchecks tool buttons to prevent incorrect behaviour during plot click
        match item:
            case 'crop':
                if hasattr(self, "profile_dock"):
                    self.profile_dock.actionControlPoints.setChecked(False)
                    self.profile_dock.actionPointMove.setChecked(False)
                if hasattr(self, "mask_dock"):
                    if hasattr(self.mask_dock, "polygon_tab"):
                        self.mask_dock.polygon_tab.actionPolyCreate.setChecked(False)
                        # unchecks Move/Add/Remove Point *and* disarms the
                        # manager's edit mode, so the two can't drift apart
                        self.mask_dock.polygon_tab.exit_edit_mode()
            case 'profiling':
                self.lame_action.Crop.setChecked(False)
                if hasattr(self, "mask_dock"):
                    if hasattr(self.mask_dock, "polygon_tab"):
                        self.mask_dock.polygon_tab.actionPolyCreate.setChecked(False)
                        # unchecks Move/Add/Remove Point *and* disarms the
                        # manager's edit mode, so the two can't drift apart
                        self.mask_dock.polygon_tab.exit_edit_mode()
            case 'polygon':
                self.lame_action.Crop.setChecked(False)
                if hasattr(self, "profile_dock"):
                    self.profile_dock.actionControlPoints.setChecked(False)
                    self.profile_dock.actionPointMove.setChecked(False)
                    self.profile_dock.actionPointAdd.setChecked(False)
                    self.profile_dock.actionPointRemove.setChecked(False)

    def update_autoscale_widgets(self, field, field_type='Analyte'):
        """
        Retrieves Auto scale parameters and neg handling method from Analyte/Ratio Info and updates UI.

        Parameters
        ----------
        sample_id : str
            Sample identifier
        field : str, optional
            Name of field to plot, Defaults to None
        analysis_type : str, optional
            Field type for plotting, options include: 'Analyte', 'Ratio', 'pca', 'cluster', 'cluster score',
            'Special', 'Calculated'. Some options require a field. Defaults to 'Analyte'
        """
        if field == '' or field_type == '':
            return

        # get Auto scale parameters and neg handling from analyte info
        column_attributes = self.app_data.current_data.processed.column_attributes
        if field not in column_attributes:
            # Stale field reference (e.g. a remembered selection for a
            # sample/recompute that no longer has this column) -- ignore
            # rather than crash; the field comboboxes will resolve to a
            # valid selection on their own next refresh.
            log(f"update_autoscale_widgets: '{field}' not in column_attributes, skipping", prefix="Main")
            return
        parameters = column_attributes[field]

        # update noise reduction, outlier detection, neg. handling, quantile bounds, diff bounds
        self.app_data.current_data.current_field = self.control_dock.comboBoxFieldC.currentText()
        # data.negative_method = parameters['negative_method']
        # data.outlier_method = parameters['outlier_method']
        # data.smoothing_method = parameters['smoothing_method']
        # data.data_min_quantile = parameters['lower_bound']
        # data.data_max_quantile = parameters['upper_bound']
        # data.data_min_diff_quantile = parameters['diff_lower_bound']
        # data.data_max_diff_quantile = parameters['diff_upper_bound']

        auto_scale = parameters['auto_scale']
        self.control_dock.preprocess.toolButtonAutoScale.setChecked(bool(auto_scale))
        if auto_scale:
            self.control_dock.preprocess.lineEditDifferenceLowerQuantile.setEnabled(True)
            self.control_dock.preprocess.lineEditDifferenceUpperQuantile.setEnabled(True)
        else:
            self.control_dock.preprocess.lineEditDifferenceLowerQuantile.setEnabled(False)
            self.control_dock.preprocess.lineEditDifferenceUpperQuantile.setEnabled(False)

    def update_mask_dock(self):
        # Update filter UI
        if hasattr(self, "mask_dock"):
            field = self.mask_dock.filter_tab.combo_field.currentText()
            if not field or field not in self.app_data.current_data.processed.columns:
                return

            self.mask_dock.filter_tab.edit_filter_min.value = self.app_data.current_data.processed[field].min()
            self.mask_dock.filter_tab.edit_filter_max.value = self.app_data.current_data.processed[field].max()


    def update_selected_clusters_spinbox(self, new_selected_clusters):
        if self.control_dock.toolbox.currentIndex() == self.control_dock.tab_dict['cluster']:
            self.schedule_update()




    def update_equalize_color_scale(self):
        self.app_data.equalize_color_scale = self.control_dock.preprocess.toolButtonScaleEqualize.isChecked()
        if self.style_data.plot_type == "field map":
            self.schedule_update()

    # -------------------------------------
    # General plot functions
    # -------------------------------------
    def check_valid_fields(self):
        """Checks for valid fields and field types based on the plot type.
        
        Optional fields are not checked.
        
        Returns
        -------
        bool : True if it passes all tests, False if it does not"""
        axes = []
        invalid_values = [None, '', 'none', 'None']
        match self.style_data.plot_type:
            case 'field map':
                axes = ['c']
            case 'gradient map': 
                axes = ['c']
            case 'ternary map':
                axes = ['x','y','z']
            case 'correlation':
                return True
            case 'histogram':
                axes = ['x']
            case 'scatter':
                axes = ['x','y']
            case 'heatmap':
                axes = ['x','y']
            case 'TEC' | 'radar':
                return True
            case 'variance' | 'basis vectors' | 'performance':
                return True
            case 'dimension score map':
                axes = ['c']
            case 'dimension scatter', 'dimension heatmap':
                axes = ['x','y']
            case 'cluster map':
                return True
            case 'cluster score map':
                axes = ['c']
            case 'profile':
                axes = ['c']
            case 'polygon':
                axes = ['c']

        for ax in axes:
            if self.app_data.get_field_type(ax) in invalid_values:
                return False
            if self.app_data.get_field(ax) in invalid_values:
                return False

        return True

    def toggle_crop(self, checked):
        """Arms or abandons the crop tool from the toolbar's Crop action."""
        if checked:
            self.reset_checked_items('crop')
            self.crop_tool.start(getattr(self, 'mpl_canvas', None))
        else:
            self.crop_tool.stop()

    def reset_map_limits(self):
        """Fits the map's axis limits to the sample's current extent.

        ``plot_map_mpl`` sets the axes from ``style_data.xlim``/``ylim``, not from
        the data, so after a crop the map keeps the old extent and the cropped-away
        area simply shows as empty space instead of the view closing in on what is
        left.

        Called only where the extent genuinely changes -- cropping and Full Map --
        because these limits are also what the Styling panel's bound fields write
        to, and refreshing them on every redraw would overwrite values typed in by
        hand. Applied to every map plot type, since the crop changes the sample for
        all of them, not just the one on screen.
        """
        data = self.app_data.current_data
        if data is None:
            return
        xlim, ylim = tuple(data.xlim), tuple(data.ylim)
        if None in xlim or None in ylim:
            return
        xlim = [float(xlim[0]), float(xlim[1])]
        ylim = [float(ylim[0]), float(ylim[1])]

        style = self.style_data
        for plot_type in style.map_plot_types:
            entry = style.style_dict.get(plot_type)
            if entry is None:
                continue
            entry['XLim'] = list(xlim)
            entry['YLim'] = list(ylim)
            entry['ScaleLength'] = None

        if style.plot_type in style.map_plot_types:
            # Through the properties for the current plot type so the axisLimChanged
            # signals fire and the scalebar length is recomputed (its setter derives
            # a default from xlim/ylim when handed None).
            style.xlim = xlim
            style.ylim = ylim
            style.scale_length = None

    def update_crop_availability(self):
        """Enables Crop only where there is a map to crop.

        A crop is a rectangle of the sample, so it means nothing on a scatter,
        histogram or correlation plot -- the same distinction that governs the
        scalebar (``StyleToolbox.map_plot_types``). If the plot type changes out
        from under a live crop, the rubber band goes with it rather than being
        left over a plot it no longer refers to.
        """
        available = self.crop_tool.is_available()
        self.lame_action.Crop.setEnabled(available)
        if not available and self.lame_action.Crop.isChecked():
            self.crop_tool.cancel()

        # Full Map is only meaningful once something has been cropped.
        data = self.app_data.current_data
        self.lame_action.FullMap.setEnabled(bool(data is not None and getattr(data, 'crop', False)))

    def schedule_update(self):
        """Schedules an update to a plot only when ``self.ui.plot_flag == True``."""
        if self.plot_flag:
            self.scheduler.schedule_update()

    def refresh_analysis_stale_indicators(self):
        """Refresh the "fitted on a different region" notices.

        Clustering and dimensional reduction fit only the unmasked pixels,
        and a mask change deliberately does not invalidate their results
        (see ``SampleObj.analysis_mask_changed``) -- so the notices are the
        only thing telling the user that what is on screen no longer
        describes the region displayed. Called from ``update_SV``, which
        every mask change reaches via ``schedule_update``, so the notice
        appears as soon as an ROI is toggled, deleted or deselected rather
        than waiting for the user to open the relevant page.
        """
        dock = getattr(self, 'control_dock', None)
        if dock is None or self.app_data.sample_id == '':
            return
        for page_name in ('clustering', 'dimreduction'):
            page = getattr(dock, page_name, None)
            if page is not None:
                page.update_stale_indicator()

    def update_SV(self):
        """Updates current plot (not saved to plot selector)

        Updates the current plot (as determined by ``MainWindow.comboBoxPlotType.currentText()``
        and options in ``MainWindow.toolBox.selectedIndex()``.

        save : bool, optional
            save plot to plot selector, Defaults to False.
        """
        self.refresh_analysis_stale_indicators()

        # UI-specific validation checks
        if self.app_data.sample_id == '' or self.style_data.plot_type in [None, '', 'none', 'None'] or not self.check_valid_fields():
            return

        # Prevent recursive updates during plotting by disabling plot_flag
        old_plot_flag = self.plot_flag
        self.plot_flag = False

        data = self.app_data.current_data

        # Clean up previous canvas reference
        old_canvas = getattr(self, 'mpl_canvas', None)

        
        try:
            # Handle UI-specific preprocessing and validations
            canvas = None
            self.plot_info = None
            hist_canvas = None
            
            # Handle plot type specific UI validations and preprocessing
            match self.style_data.plot_type:
                case 'field map':
                    # Field map has special UI handling for mask/profile modes and histogram
                    if (hasattr(self, "mask_dock") and self.mask_dock.polygon_tab.polygon_toggle.isChecked()) or (hasattr(self, "profile_dock") and self.profile_dock.profile_toggle.isChecked()):
                        # Mask/profile mode - use create_plot directly
                        canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                        
                        # Handle profile/mask specific UI updates
                        if (hasattr(self, "profile_dock") and self.profile_dock.profile_toggle.isChecked()) and (self.app_data.sample_id in self.profile_dock.profiling.profiles):
                            self.profile_dock.profiling.clear_plot()
                            self.profile_dock.profiling.plot_existing_profile(canvas)
                        elif hasattr(self, "mask_dock") and self.mask_dock.polygon_tab.polygon_toggle.isChecked():
                            # draws every polygon of this sample (and copes
                            # with a sample that has none)
                            self.mask_dock.polygon_tab.polygon_manager.draw_polygons(canvas)
                    else:
                        # Always use create_plot for main canvas
                        canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                        
                        # Handle histogram separately if needed (UI-specific feature)
                        if self.control_dock.toolbox.currentIndex() == self.control_dock.tab_dict['process']:
                            from src.plotting.LamePlot import plot_map_mpl
                            field_type = self.app_data.c_field_type
                            field = self.app_data.c_field
                            _, _, hist_canvas = plot_map_mpl(self, data, self.app_data, self.style_data, field_type, field, add_histogram=True)
                            
                            # Handle histogram UI placement
                            if hist_canvas:
                                self.canvas_widget.clear_layout(self.control_dock.preprocess.widgetHistView.layout())
                                layout = self.control_dock.preprocess.widgetHistView.layout()
                                if layout is not None:
                                    layout.addWidget(hist_canvas)
                            
                    # Handle field map canvas placement (special case)
                    if canvas:
                        self.mpl_canvas = canvas
                        self.canvas_widget.add_canvas_to_window(self.plot_info)
                        
                case 'gradient map':
                    # UI validation for gradient map
                    if self.control_dock.noise_reduction.comboBoxNoiseReductionMethod.currentText() == 'none':
                        from PyQt6.QtWidgets import QMessageBox
                        QMessageBox.warning(self,'Warning','Noise reduction must be performed before computing a gradient.')
                        return
                    # Perform noise reduction computation (UI-specific)
                    self.control_dock.noise_reduction.noise_reduction_method_callback()
                    # Note: gradient plotting would go here after noise reduction
                    
                case 'correlation':
                    # UI validation for correlation
                    if self.control_dock.correlation.comboBoxCorrelationMethod.currentText() == 'none':
                        return
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case 'scatter' | 'heatmap':
                    # UI validation for scatter/heatmap - field comparison
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case 'ternary map':
                    # UI validation for ternary map - field comparisons
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case 'variance' | 'basis vectors' | 'dimension scatter' | 'dimension heatmap' | 'dimension score map':
                    # Handle PCA computation (UI-specific)
                    self.control_dock.dimreduction.compute_dim_red_if_needed()
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case 'cluster map' | 'cluster score map':
                    # Handle clustering computation (UI-specific)
                    self.control_dock.clustering.compute_clusters_update_groups()
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case 'cluster performance':
                    # Handle cluster performance computation (UI-specific)
                    self.control_dock.clustering.compute_clusters(data, self.app_data, max_clusters = self.app_data.max_clusters)
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
                    
                case _:
                    # For other plot types, use create_plot directly
                    canvas, self.plot_info = create_plot(self, data, self.app_data, self.style_data)
            
            # Handle canvas placement for non-field map plots
            if canvas and self.style_data.plot_type != 'field map':
                layout = self.canvas_widget.single_view.layout()
                if layout is not None:
                    self.canvas_widget.clear_layout(layout)
                    layout.addWidget(canvas)
                else:
                    log("single_view.layout() is None", prefix="Warning")
                
                # Store reference after successful addition
                self.mpl_canvas = canvas

            # Add plot info to info_dock (UI-specific)
            # The annotations table is a view onto *this* plot's annotations,
            # so it has to follow the plot.
            if hasattr(self, "annotation_dock"):
                self.annotation_dock.update_annotation_table()

            if hasattr(self,"info_dock") and hasattr(self, 'plot_info') and self.plot_info:
                self.info_dock.plot_info_tab.update_plot_info_tab(self.plot_info)

        except Exception as e:
            log(f"Error in update_SV: {e}", prefix="Error")
            log(f"Type of object: {type(e)}", prefix="Error")
            traceback.print_exc()
            # Restore old canvas if new one failed
            if old_canvas is not None:
                self.mpl_canvas = old_canvas
        finally:
            # Always restore plot_flag to prevent infinite loops
            self.plot_flag = old_plot_flag
            # Crop follows whatever is now on the canvas: a single point that
            # catches a plot-type change, a sample change and a project load
            # alike, since all of them end up redrawing here.
            try:
                self.update_crop_availability()
            except Exception as e:
                log(f"could not update crop availability: {e}", prefix="Warning")


    def apply_cluster_mask(self, inverse=False):
        """Creates a mask from the clusters currently selected in the Cluster tab.

        Parameters
        ----------
        inverse : bool, optional
            When False (Group Mask), keeps selected clusters; when True (Group Mask Inverse),
            keeps all clusters *except* the selected ones. By default False.
        """
        sample_id = self.app_data.sample_id
        if not sample_id or sample_id not in self.data:
            return

        method = self.app_data.cluster_method
        selected_clusters = list(self.app_data.cluster_dict[method].get('selected_clusters', []))

        if not selected_clusters:
            # No clusters selected → cluster filter is off; let everything through.
            d = self.data[sample_id]
            d.cluster_mask = np.ones(len(d.mask), dtype=bool)
            d.cluster_mask_enabled = False
            d.recompute_mask()
            self.lame_action.ClusterMask.setChecked(False)
            self.schedule_update()
            return

        cluster_group = self.data[sample_id].processed.loc[:, method]

        if inverse:
            all_clusters = cluster_group.dropna().unique().tolist()
            selected_clusters = [c for c in all_clusters if c not in selected_clusters]

        ind = np.isin(cluster_group, selected_clusters)
        self.data[sample_id].cluster_mask = ind

        # recompute combined mask
        d = self.data[sample_id]
        d.cluster_mask_enabled = True
        d.recompute_mask()

        self.lame_action.ClearFilters.setEnabled(True)
        self.lame_action.ClusterMask.setEnabled(True)
        self.lame_action.ClusterMask.setChecked(True)

        self.schedule_update()

    def toggle_polygon_mask(self, checked):
        """Enables/disables restricting analysis by the polygon mask.

        Connected to the PolygonMask toolbar action. Leaves the underlying
        ``polygon_mask`` array untouched -- toggling back on immediately
        restores whatever polygons were selected, without needing to
        re-apply them in the Polygon tab.
        """
        sample_id = self.app_data.sample_id
        if not sample_id or sample_id not in self.data:
            return
        d = self.data[sample_id]
        d.polygon_mask_enabled = checked
        d.recompute_mask()
        self.schedule_update()

    def toggle_cluster_mask(self, checked):
        """Enables/disables restricting analysis by the cluster mask.

        Connected to the ClusterMask toolbar action. Leaves the underlying
        ``cluster_mask`` array untouched -- toggling back on immediately
        restores whatever cluster selection was applied via
        ``apply_cluster_mask``, without needing to reselect it.
        """
        sample_id = self.app_data.sample_id
        if not sample_id or sample_id not in self.data:
            return
        d = self.data[sample_id]
        d.cluster_mask_enabled = checked
        d.recompute_mask()
        self.schedule_update()

    def toggle_roi_mask(self, checked):
        """Enables/disables restricting analysis by the filter/ROI mask.

        Connected to the ROIMask toolbar action. Gates both
        ``filter_mask`` (the live filter-table preview) and
        ``roi_selection_mask`` (committed, selected ROIs) together -- ROI
        absorbed the standalone filter toggle this app used to have, since
        an ROI's definition IS a filter definition (see
        ``SampleObj.add_roi``).
        """
        sample_id = self.app_data.sample_id
        if not sample_id or sample_id not in self.data:
            return
        d = self.data[sample_id]
        d.roi_mask_enabled = checked
        d.recompute_mask()
        self.schedule_update()

    # -------------------------------------
    # Dialogs and Windows
    # -------------------------------------
    def open_plot_tree(self):
        """Opens Plot Tree dock

        Opens Plot Tree dock, creates on first instance.  The Plot Tree is used to manage
        plots and their properties.
        """
        if not hasattr(self, 'plot_tree'):
            self.plot_tree = PlotTree(self)
            # Connect plot registry to plot tree
            self.plot_tree.plot_registry = self.plot_registry

            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.plot_tree)
            self.plot_tree.setFloating(False)

            self.statusbar.toolButtonRightDock.clicked.connect(lambda: self.toggle_dock_visibility(dock=self.plot_tree, button=self.toolButtonRightDock))

        self.plot_tree.show()

    def add_canvas_to_window(self, plot_info, position=None):
        """Add plot to canvas using the registry system.

        This method serves as a bridge between the old plot_info approach
        and the new registry-based canvas management.

        Parameters
        ----------
        plot_info : dict
            Plot information dictionary
        position : tuple, optional
            Position for multi-view plots
        """
        if not hasattr(self, 'canvas_widget'):
            log("CanvasWidget not available", "WARNING")
            return
            
        # Get or create canvas using registry
        plot_id = plot_info.get('plot_id')
        if plot_id:
            # Check if plot_info already has a valid rendered figure
            existing_figure = plot_info.get('figure')
            if existing_figure is not None and isinstance(existing_figure, MplCanvas):
                # Already has a rendered canvas - cache it for future use but DON'T replace it
                if plot_id not in self.plot_registry.canvas_cache:
                    self.plot_registry._cache_canvas(plot_id, existing_figure)
            else:
                # No rendered figure - try to get from cache
                canvas = self.plot_registry.canvas_cache.get(plot_id)
                if canvas:
                    plot_info['figure'] = canvas
                # If not in cache either, we can't display anything meaningful
                # Don't call _create_canvas because it only makes a blank canvas

        # Use existing CanvasWidget logic
        self.canvas_widget.add_canvas_to_window(plot_info, position)

    def open_workflow(self):
        """Opens Workflow dock.

        Opens Workflow dock, creates on first instance.  The Workflow is used to design
        processing algorithms that can batch process samples, or simply record the
        process of analyzing a sample.
        """
        if not hasattr(self, 'workflow'):
            self.workflow = Workflow(self)

            if self.workflow not in self.help_mapping:
                self.help_mapping[self.workflow] = 'workflow'

        self.workflow.show()

        #self.workflow.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def open_mask_dock(self, tab_name=None, *args, **kwargs):
        """Opens Mask Dock

        Opens Mask Dock, creates on first instance.  The Mask Dock includes tabs for
        filtering, creating and masking with polygons and masking by clusters.

        Parameters
        ----------
        tab_name : str, optional
            Will open the dock to the requested tab, options include 'filter', 'polygon'
            and cluster', by default None
        """
        first_open = not hasattr(self, 'mask_dock')
        if first_open:
            self.mask_dock = MaskDock(self)

            self.mask_tab = {}
            for tid in range(self.mask_dock.tab_widgets.count()):
                match self.mask_dock.tab_widgets.tabText(tid).lower():
                    case 'filters':
                        self.mask_tab.update({'filter': tid})
                    case 'polygons':
                        self.mask_tab.update({'polygon': tid})
                    case 'clusters':
                        self.mask_tab.update({'cluster': tid})

            self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.mask_dock)
            self.mask_dock.setFloating(False)

            self.statusbar.toolButtonBottomDock.clicked.connect(lambda: self.toggle_dock_visibility(dock=self.mask_dock, button=self.statusbar.toolButtonBottomDock))

            # Samples loaded before the dock existed never had their saved
            # polygons read -- without this they'd be missing, and the next
            # save would clobber them.
            self.project_manager.load_sidecars()
            # Keep the toggle button in sync when the dock is closed via its
            # own title-bar close button (DockWidgetClosable) rather than the
            # status bar toggle -- toggle_dock_visibility only updates the
            # button when the button itself is what triggered the change.
            self.mask_dock.visibilityChanged.connect(self.statusbar.toolButtonBottomDock.setChecked)

            self.mask_dock.filter_tab.filtersApplied.connect(self._record_filters_applied)

            if self.mask_dock not in self.help_mapping:
                self.help_mapping[self.mask_dock] = 'filtering'

            self.mask_dock.filter_tab.callback_edit_filter_min()
            self.mask_dock.filter_tab.callback_edit_filter_max()

        self.mask_dock.show()

        if first_open:
            # Size the dock to its contents by taking height from the canvas
            # rather than letting QMainWindow grow the window; later opens keep
            # whatever height the user dragged it to. Deferred so the tab pages
            # have been laid out and their size hints are real.
            QTimer.singleShot(0, self.mask_dock.fit_to_contents)

        # Apply current theme to the newly created MaskDock
        self._force_widget_style_refresh(self.mask_dock)

        if tab_name is not None:
            self.mask_dock.tab_widgets.setCurrentIndex(self.mask_tab[tab_name])


    def open_profile(self, *args, **kwargs):
        """Opens Profile dock

        Opens Profile dock, creates on first instance.  The profile dock is used to create and display
        2-D profiles across maps.

        :see also:
            Profile
        """
        if not hasattr(self, 'profile_dock'):
            self.profile_dock = ProfileDock(self)
            # see open_mask_dock
            self.project_manager.load_sidecars()

            if self.profile_dock not in self.help_mapping:
                self.help_mapping[self.profile_dock] = 'profiles'

        self.profile_dock.sync_field_combobox_to_map()
        self.profile_dock.show()

    def open_regression(self, *args, **kwargs):
        """Opens Regression dock

        Opens Regression dock, creates on first instance.  The regression dock is used to fit
        curves and models to data.
        """
        if not hasattr(self, 'profile'):
            self.regression_dock = RegressionDock(self)

            if self.regression_dock not in self.help_mapping:
                self.help_mapping[self.regression_dock] = 'regression'

        self.regression_dock.show()

    def open_geochron_dock(self):
        """Opens/closes the Geochronology dock

        Opens the Geochronology dock, creates on first instance. On later calls,
        toggles its visibility (and the Tools menu action's checked state) rather
        than always showing it, so the same action opens and closes the dock.
        """
        if not hasattr(self, 'geochron_dock'):
            self.geochron_dock = GeochronDock(self)

            if self.geochron_dock not in self.help_mapping:
                self.help_mapping[self.geochron_dock] = 'geochronology'

            self.geochron_dock.show()
            self.lame_action.Geochron.setChecked(True)
        else:
            self.toggle_dock_visibility(dock=self.geochron_dock, button=self.lame_action.Geochron)

    def open_diffusion_dock(self):
        """Opens/closes the Diffusion Modeling dock

        Opens the Diffusion Modeling dock, creates on first instance. On later
        calls, toggles its visibility (and the Tools menu action's checked
        state) rather than always showing it, so the same action opens and
        closes the dock.
        """
        if not hasattr(self, 'diffusion_dock'):
            self.diffusion_dock = DiffusionDock(self)

            if self.diffusion_dock not in self.help_mapping:
                self.help_mapping[self.diffusion_dock] = 'diffusion'

            self.diffusion_dock.show()
            self.lame_action.Diffusion.setChecked(True)
        else:
            self.toggle_dock_visibility(dock=self.diffusion_dock, button=self.lame_action.Diffusion)

    def open_stoichiometry_dock(self):
        """Opens/closes the Stoichiometric Calculator dock

        Opens the Stoichiometric Calculator dock, creates on first instance.
        On later calls, toggles its visibility (and the Analyze menu action's
        checked state) rather than always showing it, so the same action
        opens and closes the dock.
        """
        if not hasattr(self, 'stoichiometry_dock'):
            self.stoichiometry_dock = StoichiometryDock(self)

            if self.stoichiometry_dock not in self.help_mapping:
                self.help_mapping[self.stoichiometry_dock] = 'stoichiometry'

            # The dock's "Compute scope" filter/region combos are otherwise
            # only refreshed on showEvent or when calculate() runs -- if
            # clustering finishes while this dock is already open, neither
            # of those fires, so the new cluster column silently doesn't
            # show up as a scope option. Refreshing on clusteringComputed
            # keeps it in sync regardless of dock visibility/open order.
            self.control_dock.clustering.clusteringComputed.connect(
                lambda _payload: self.stoichiometry_dock._refresh_region_columns())

            self.stoichiometry_dock.show()
            self.lame_action.Stoichiometry.setChecked(True)
        else:
            self.toggle_dock_visibility(dock=self.stoichiometry_dock, button=self.lame_action.Stoichiometry)

    def open_annotation_dock(self):
        """Opens/closes the Annotations dock

        Opens the Annotations dock, creates on first instance. On later
        calls, toggles its visibility (and the action's checked state)
        rather than always showing it, so the same action opens and closes
        the dock.
        """
        if not hasattr(self, 'annotation_dock'):
            self.annotation_dock = AnnotationDock(self)

            if self.annotation_dock not in self.help_mapping:
                self.help_mapping[self.annotation_dock] = 'info_tool'

            self.annotation_dock.show()
            self.lame_action.Annotations.setChecked(True)
        else:
            self.toggle_dock_visibility(dock=self.annotation_dock, button=self.lame_action.Annotations)

    def open_project_files_dock(self):
        """Opens/closes the Project Files dock

        Opens the Project Files dock (the samples in the current project,
        with link/calibration/processing/notes status), creates on first
        instance. On later calls, toggles its visibility (and the action's
        checked state) rather than always showing it.
        """
        if not hasattr(self, 'project_files_dock'):
            self.project_files_dock = ProjectFilesDock(self)

            if self.project_files_dock not in self.help_mapping:
                self.help_mapping[self.project_files_dock] = 'project_files'

            self.project_files_dock.show()
            self.lame_action.ProjectFiles.setChecked(True)
        else:
            self.toggle_dock_visibility(dock=self.project_files_dock, button=self.lame_action.ProjectFiles)

    def open_notes(self):
        """Opens Notes Dock

        Opens Notes Dock, creates on first instance.  The notes can be used to record
        important information about the data, its processing and display the results.
        The notes may be useful for developing data reports/appendicies associated
        with publications.

        :see also:
            NoteTaking
        """            
        if not hasattr(self, 'notes_dock'):
            notes_file = self.project_manager.notes_path_for_sample(self.app_data.sample_id)

            self.notes_dock = NotesDock(self, filename=notes_file)
            # Keeps the status bar's Notes indicator correct even when the
            # ribbon's New/Open/Save As change notes_file from inside the
            # dock, not just when this class changes it directly (see the
            # other _refresh_notes_indicator() call sites).
            self.notes_dock.notes.notesFileChanged.connect(lambda _: self._refresh_notes_indicator())
            info_menu_items = [
                ('Sample info', lambda: self.insert_info_note('sample info')),
                ('List analytes used', lambda: self.insert_info_note('analytes')),
                ('Current plot details', lambda: self.insert_info_note('plot info')),
                ('Filter table', lambda: self.insert_info_note('filters')),
                ('PCA results', lambda: self.insert_info_note('pca results')),
                ('Cluster results', lambda: self.insert_info_note('cluster results')),
                ('Diffusion results', lambda: self.insert_info_note('diffusion results')),
                ('Stoichiometry results', lambda: self.insert_info_note('stoichiometry results')),
            ]
            self.notes_dock.notes.info_menu_items = info_menu_items

            self.notes_dock.notes.update_equation_menu()

            if self.notes_dock not in self.help_mapping:
                self.help_mapping[self.notes_dock] = 'notes'

            self._refresh_notes_indicator()
        else:
            # Already-open dock: the sample (or the project's location) may
            # have changed since it was last pointed at a file.
            self.refresh_notes_file()

        self.notes_dock.show()
        #self.notes_dock.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def insert_info_note(self, infotype):
        data = self.app_data.current_data

        match infotype:
            case 'sample info':
                text = f'**Sample ID: {self.app_data.sample_id}**\n'
                text += '*' * (len(self.app_data.sample_id) + 15) + '\n'
                text += f'\n:Date: {datetime.today().strftime("%Y-%m-%d")}\n'
                text += ':User: Your name here\n'
                if data is not None and getattr(data, 'metadata', None):
                    for key, value in data.metadata.items():
                        if value is not None:
                            text += f':{key}: {value}\n'
                text += '\n'
                self.notes_dock.notes.print_info(text)
            case 'analytes':
                # mirrors SampleObj.get_processed_data()'s field selection exactly
                # (the same 'use'/'use_normalized' attributes PCA/clustering/
                # correlation etc. draw from), so this reports exactly what an
                # analysis run would actually include -- not just every analyte/
                # ratio column that happens to exist on the sample
                analytes = data.processed.match_attributes({'data_type': 'Analyte', 'use': True})
                analytes_norm = data.processed.match_attributes({'data_type': 'Analyte', 'use_normalized': True})
                ratios = data.processed.match_attributes({'data_type': 'Ratio', 'use': True})
                ratios_norm = data.processed.match_attributes({'data_type': 'Ratio', 'use_normalized': True})
                text = ''
                if analytes:
                    text += ':analytes used: '+', '.join(analytes)
                    text += '\n'
                if analytes_norm:
                    text += ':normalized analytes used: '+', '.join(analytes_norm)
                    text += '\n'
                if ratios:
                    text += ':ratios used: '+', '.join(ratios)
                    text += '\n'
                if ratios_norm:
                    text += ':normalized ratios used: '+', '.join(ratios_norm)
                    text += '\n'
                text += '\n'
                self.notes_dock.notes.print_info(text)
            case 'plot info':
                if self.plot_info:
                    text = ['\n\n:plot type: '+self.plot_info['plot_type'],
                            ':plot name: '+self.plot_info['plot_name']+'\n']
                    text = '\n'.join(text)
                    self.notes_dock.notes.print_info(text)
            case 'filters':
                rst_table = self.notes_dock.notes.to_rst_table(data.filter_df)

                self.notes_dock.notes.print_info(rst_table)
            case 'pca results':
                if not self.pca_results:
                    return

                # Retrieve analytes matching specified attributes
                analytes = data.processed.match_attributes({'data_type': 'Analyte', 'use': True})
                analytes = np.insert(analytes, 0, 'lambda')  # Insert 'lambda' at the start of the analytes array

                # Calculate explained variance in percentage
                explained_variance = self.pca_results.explained_variance_ratio_ * 100

                # Retrieve PCA score headers matching the attribute condition
                header = data.processed.match_attributes({'data_type': 'PCA score'})

                # Create a matrix with explained variance and PCA components
                matrix = np.vstack([explained_variance, self.pca_results.components_])

                # Filter matrix and header based on the MaxVariance option
                variance_mask = np.cumsum(explained_variance) <= self.options['MaxVariance']
                matrix = matrix[:, variance_mask]  # Keep columns where variance is <= MaxVariance
                header = np.array(header)[variance_mask]  # Apply the same filter to the header

                # Limit the number of columns based on MaxColumns option
                if self.options['MaxColumns'] is not None and  matrix.shape[1] > self.options['MaxColumns']:
                    header = np.concatenate([[analytes[0]], header[:self.options['MaxColumns']]])  # Include 'lambda' in header
                    matrix = matrix[:, :self.options['MaxColumns']]  # Limit matrix columns

                # add PCA results to table
                self.add_table_note(matrix, row_labels=analytes, col_labels=header)
            case 'cluster results':
                method = self.app_data.cluster_method
                if method not in data.processed.columns:
                    return

                # only the settings actually passed to the clustering algorithm
                # (see DataAnalysis.Clustering.compute_clusters) -- e.g. 'distance'
                # is stored in cluster_dict but currently unused by either method,
                # so it's deliberately left out here
                algorithm_params = {
                    'k-means': ['n_clusters', 'seed'],
                    'fuzzy c-means': ['n_clusters', 'exponent', 'seed'],
                }
                settings = self.app_data.cluster_dict.get(method, {})

                text = f':clustering algorithm: {method}\n'
                for key in algorithm_params.get(method, []):
                    if key in settings:
                        text += f':{key}: {settings[key]}\n'
                text += '\n'

                percentages = data.cluster_percentages(method)
                rows = []
                for c in sorted(percentages):
                    cluster_name = settings.get(c, {}).get('name', f'Cluster {c+1}')
                    rows.append({
                        'Cluster': cluster_name,
                        '% of Total': f"{percentages[c]['pct_total']:.1f}",
                        '% of Filtered': f"{percentages[c]['pct_filtered']:.1f}",
                    })

                self.notes_dock.notes.print_info(text)
                if rows:
                    rst_table = self.notes_dock.notes.to_rst_table(pd.DataFrame(rows))
                    self.notes_dock.notes.print_info(rst_table)
            case 'diffusion results':
                if not hasattr(self, 'diffusion_dock') or not self.diffusion_dock._last_results:
                    return
                r = self.diffusion_dock._last_results

                duration_ka = r['duration_s'] / (1000.0 * 365.25 * 24 * 3600)
                text = f':mineral: {r["mineral"]}\n'
                text += f':region: {r["region_label"]}\n'
                text += f':temperature: {r["T_K"] - 273.15:.0f} °C\n'
                if r.get('duration_std_s'):
                    duration_std_ka = r['duration_std_s'] / (1000.0 * 365.25 * 24 * 3600)
                    text += f':fitted duration: {duration_ka:.4g} ± {duration_std_ka:.4g} ka\n'
                else:
                    text += f':duration: {duration_ka:.4g} ka\n'
                text += f':RMS misfit: {r["rms_misfit"]:.4g}\n'
                text += ':note: boundary pixels are fixed to their observed value and always show ~0 residual -- not diagnostic of fit quality\n'
                text += '\n'

                rows = [
                    {'Element': e, 'D0 (m²/s)': f"{r['D0_dict'][e]:.3g}", 'Ea (kJ/mol)': f"{r['Ea_dict'][e] / 1000.0:.4g}"}
                    for e in r['D0_dict']
                ]

                self.notes_dock.notes.print_info(text)
                if rows:
                    rst_table = self.notes_dock.notes.to_rst_table(pd.DataFrame(rows))
                    self.notes_dock.notes.print_info(rst_table)
            case 'stoichiometry results':
                if not hasattr(self, 'stoichiometry_dock') or not self.stoichiometry_dock._last_results:
                    return
                r = self.stoichiometry_dock._last_results

                text = f':mineral: {r["mineral"]}\n'
                text += f':input basis: {r["input_mode"]}\n'
                text += f':redox method: {r["redox_method"]}\n'
                text += f':below-LOD treatment: {r["lod_treatment"]}\n'
                text += f':pixels calculated: {r["n_pixels"]}\n'
                text += '\n'

                self.notes_dock.notes.print_info(text)
                summary_df = r.get('summary_df')
                if summary_df is not None and not summary_df.empty:
                    rst_table = self.notes_dock.notes.to_rst_table(summary_df)
                    self.notes_dock.notes.print_info(rst_table)


    def open_calculator(self):
        """Opens Calculator dock

        Opens Calculator dock, creates on first instance.  The Calculator is used to compute
        custom fields.
        """            
        if not hasattr(self, 'calculator'):
            calc_file = user_data_file("calculator.txt")
            self.calculator = CalculatorDock(ui=self, filename=calc_file)

            if self.calculator not in self.help_mapping:
                self.help_mapping[self.calculator] = 'calculator'

        self.calculator.show()
        #self.calculator.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def open_info_dock(self):
        """Opens Info Dock.
        
        Opens Info Dock, creates on first instance.  The Info Dock can be used to interrogate 
        the data and its metadata as well as plot related properties.
        """
        if not hasattr(self, 'info_dock'):
            self.info_dock = InfoDock(self, "LaME Info")

            for tid in range(self.info_dock.tabWidgetInfo.count()):
                match self.info_dock.tabWidgetInfo.tabText(tid).lower():
                    case 'plot':
                        self.info_tab.update({'plot': tid})
                    case 'metadata':
                        self.info_tab.update({'metadata': tid})
                    case 'data':
                        self.info_tab.update({'data': tid})
                    case 'fields':
                        self.info_tab.update({'field': tid})
        
            if self.info_dock not in self.help_mapping:
                self.help_mapping[self.info_dock] = 'info_tool'
        else:
            self.info_dock.show()


    def open_logger(self):
        """Creates or shows Logger Dock

        Creates or opens a dock-based logger.  The logger dock prints information that can be
        used to record user interactions with the interface, log function calls and arguments
        passed and record changes to the data.
        """            
        if not hasattr(self, 'logger_dock'):
            logfile = user_data_dir('logs') / 'lame.log'
            self.logger_dock = LoggerDock(logfile, self)

            if self.logger_dock not in self.help_mapping:
                self.help_mapping[self.logger_dock] = 'logging_tool'
        else:
            self.logger_dock.show()


        #self.logger.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

    def open_browser(self, action=None):
        """Opens Browser dock with documentation

        Opens Browser dock, creates on first instance.
        """
        if not hasattr(self, 'browser'):
            self.browser = Browser(self, self.help_mapping, BASEDIR)
        else:
            self.browser.show()

        #self.browser.setWindowFlags(Qt.Window | Qt.CustomizeWindowHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)

        match action:
            case 'report_bug':
                self.browser.engine.setUrl(QUrl('https://github.com/dhasterok/LaserMapExplorer/issues'))
            case 'user guide':
                self.browser.go_to_home()
            case 'tutorials':
                self.browser.go_to_page(location='tutorials')
            case _:
                self.browser.go_to_home()

    def open_select_analyte_dialog(self):
        """Opens Select Analyte dialog

        Opens a dialog to select analytes for analysis either graphically or in a table.  
        Selection updates the list of analytes, and ratios in plot selector and comboBoxes.
        
        .. seealso::
            :ref:`AnalyteSelectionWindow` for the dialog
        """
        if self.app_data.sample_id == '':
            return

        self.analyte_dialog = AnalyteDialog(self, self.app_data.current_data, self.app_data)
        self.analyte_dialog.show()

        result = self.analyte_dialog.exec()  # Store the result here
        if result == QDialog.DialogCode.Accepted:
            self.update_analyte_ratio_selection(
                analyte_dict=self.analyte_dialog.norm_dict,
                use_normalized_dict=self.analyte_dialog.use_normalized_dict,
            )
        if result == QDialog.DialogCode.Rejected:
            pass

    def update_analyte_ratio_selection(self, analyte_dict, use_normalized_dict=None):
        """Updates analytes/ratios in mainwindow and its corresponding scale used for each field

        Updates analytes/ratios and its corresponding scale used for each field based
        on selection made by user in Analyteselection window or if user choses analyte
        list in blockly.

        Parameters
            ----------
            analyte_dict: dict
                key: Analyte/Ratio name
                value: scale used (linear/log/inv_logit)
            use_normalized_dict: dict, optional
                key: Analyte/Ratio name
                value: whether its reference-chemistry-normalized variant is
                also included in analysis
        """
        #update self.data['norm'] with selection
        use_normalized = (
            [use_normalized_dict.get(field, False) for field in analyte_dict.keys()]
            if use_normalized_dict is not None else None
        )
        self.app_data.update_field_selection(
            fields=analyte_dict.keys(), norms=analyte_dict.values(), use_normalized=use_normalized
        )

        self.plot_tree.update_tree(norm_update=True)

        if self.control_dock.tab_dict['dim_red'] == self.control_dock.toolbox.currentIndex() or self.control_dock.tab_dict['cluster'] == self.control_dock.toolbox.currentIndex():
            self.schedule_update()

        #update analysis type combo in styles
        #self.check_analysis_type()
        #self.update_all_field_comboboxes()
        #self.update_blockly_field_types()


    def open_select_custom_field_dialog(self):
        """Opens Select Analyte dialog

        Opens a dialog to select analytes for analysis either graphically or in a table.  
        Selection updates the list of analytes, and ratios in plot selector and comboBoxes.
        
        .. seealso::
            :ref:`AnalyteSelectionWindow` for the dialog
        """
        if self.app_data.sample_id == '':
            return
        
        self.field_dialog = FieldDialog(self)
        self.field_dialog.show()

        result = self.field_dialog.exec()  # Store the result here
        if result == QDialog.DialogCode.Accepted:
            self.selected_fields = self.field_dialog.selected_fields
            if hasattr(self, 'workflow'):
                self.workflow.refresh_custom_fields_lists_dropdown() #refresh saved analyte dropdown in blockly 
        if result == QDialog.DialogCode.Rejected:
            pass