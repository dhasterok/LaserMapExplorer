import re, copy, pickle
from pathlib import Path
from typing import Dict, List
from PyQt6.QtCore import pyqtSignal, QObject
from PyQt6.QtWidgets import ( QColorDialog, QTableWidgetItem, QMessageBox, QInputDialog )
from PyQt6.QtGui import ( QDoubleValidator, QFont, QFontDatabase )
import lame_core.format as fmt
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.colors as colors
from matplotlib.lines import Line2D
import src.common.csvdict as csvdict
# Removed deprecated imports: get_hex_color, get_rgb_color - now using ColorManager
from lame_core.ColorManager import convert_color, convert_color_list
from lame_core.config import STYLE_PATH
from blueberry import COLORMAP_PATH
from src.app.PlotAxisSettings import axis_settings_dict
from src.control.Logger import auto_log_methods, log
from src.data.cluster_groups import group_colors_and_labels

from typing import TYPE_CHECKING, Union
if TYPE_CHECKING:
    from ..app.MainWindow import MainWindow
    from ..workflow.BlocklyModules import LameBlockly

VALID_MARKERS = {k for k in Line2D.markers if isinstance(k, str) and k.strip()}

# Fixed vocabularies for simple-choice combobox widgets in the Styling toolbox
# (Axes/Annotations pages). Single source of truth: used both to populate each
# comboBox's items (StylingUI.py) and to validate assignments to the
# corresponding StyleData property below, instead of each site repeating its
# own copy of the same list.
WIDGET_OPTIONS: Dict[str, List[str]] = {
    'tick_dir': ['none', 'in', 'out', 'both'],
    'cbar_dir': ['none', 'vertical', 'horizontal'],
    'scale_dir': ['none', 'horizontal', 'vertical'],
    'scale_location': ['northeast', 'northwest', 'southwest', 'southeast'],
}

@auto_log_methods(logger_key='Style')
class StyleTheme():
    def __init__(self, parent=None):
        self.logger_key = 'Style'

        self.ui = parent

    # Themes
    # -------------------------------------
    def load_theme_names(self):
        """Loads theme names and adds them to the theme comboBox
        
        Looks for saved style themes (*.sty) in ``resources/styles/`` directory and adds them to

        Returns
        -------
        list :
            List of style themes
        """
        # read filenames with *.sty
        style_list = [file.stem for file in STYLE_PATH.iterdir() if file.suffix == ".sty"]

        # add default to list
        style_list.insert(0,'default')

        return style_list

    def read_theme(self, name):
        """Reads a style theme
        
        Parameters
        ----------
        name : str
            Name of a style theme.
        
        Returns
        -------
        dict :
            Style dictionary for all plot types.
        """
        if name == 'default':
            return self.default_style_dict()

        try:
            file_path = Path(f"{name}.sty")
            with file_path.open('rb') as file:
                style_dict = pickle.load(file)
        except Exception as e:
            QMessageBox.warning(self.ui,'Error',f"Could not load style theme.\n{e}")

        return style_dict


    def input_theme_name_dlg(self, style_dict):
        """Opens a dialog to save style theme
        
        Style themes are saved as a dictionary into the theme name with a ``.sty`` extension
        and the name is returned, so it can be added to a list of style themes.

        Parameters
        ----------
        style_dict : dict
            Style settings for each plot type
        
        Returns
        -------
        str :
            Name of style theme.
        """
        name, ok = QInputDialog.getText(None, 'Save custom theme', 'Enter theme name:')
        if ok:
            # append theme to file of saved themes
            file_path = STYLE_PATH / f"{name}.sty"
            with file_path.open('wb') as file:
                pickle.dump(style_dict, file, protocol=pickle.HIGHEST_PROTOCOL)

            return name
        else:
            # throw a warning that name is not saved
            QMessageBox.warning(self.ui,'Error','Could not save theme.')

            return None

    def default_style_dict(self):
        """
        Generates a dictionary of default plot styles for various plot types.

        This method resets the internal `default_style_data` to a base set of defaults,
        applies preferred font detection from system fonts, and then clones and customizes
        this style for multiple predefined plot types (e.g., field map, scatter, histogram).

        The resulting dictionary contains one style dictionary per plot type.

        Returns
        -------
        dict
            A dictionary mapping plot type names to their corresponding style dictionaries.

        Notes
        -----
        The base style template (`default_style_data`) contains the following keys and default values:

        +------------------+------------------+--------------------------------------------------+
        | Key              | Default Value    | Description                                      |
        +==================+==================+==================================================+
        | XFieldType       | 'none'           | Type of field for x-axis (e.g., 'Analyte')       |
        | XField           | 'none'           | Name of x-axis field                             |
        | XLim             | [0, 1]           | Limits for x-axis                                |
        | XScale           | 'linear'         | Scale for x-axis ('linear' or 'log')             |
        | XLabel           | ''               | Label for x-axis                                 |
        | YFieldType       | 'none'           | Type of field for y-axis                         |
        | YField           | 'none'           | Name of y-axis field                             |
        | YLim             | [0, 1]           | Limits for y-axis                                |
        | YScale           | 'linear'         | Scale for y-axis                                 |
        | YLabel           | ''               | Label for y-axis                                 |
        | ZFieldType       | 'none'           | Type of field for z-axis                         |
        | ZField           | 'none'           | Name of z-axis field                             |
        | ZLim             | [0, 1]           | Limits for z-axis                                |
        | ZScale           | 'linear'         | Scale for z-axis                                 |
        | ZLabel           | ''               | Label for z-axis                                 |
        | CFieldType       | 'none'           | Type of color-mapped data                        |
        | CField           | 'none'           | Field name for color-mapping                     |
        | CLim             | [0, 1]           | Colorbar limits                                  |
        | CScale           | 'linear'         | Colorbar scale                                   |
        | CLabel           | ''               | Label for colorbar                               |
        | AspectRatio      | 1.0              | Aspect ratio of the plot                         |
        | TickDir          | 'out'            | Tick direction                                   |
        | Font             | ''               | Preferred font (auto-selected from system)       |
        | FontSize         | 11.0             | Font size in points                              |
        | ScaleDir         | 'none'           | Scale bar direction                              |
        | ScaleLocation    | 'northeast'      | Position of scale bar                            |
        | ScaleLength      | None             | Length of the scale bar                          |
        | OverlayColor     | '#ffffff'        | Overlay color (e.g., for text/annotation)        |
        | MaskColor        | '#808080'        | Wash over masked-out pixels on a map              |
        | MaskAlpha        | 0.5              | Opacity of that wash (0-1)                       |
        | Marker           | 'circle'         | Marker shape                                     |
        | MarkerSize       | 6                | Marker size in points                            |
        | MarkerColor      | '#1c75bc'        | Marker color                                     |
        | MarkerAlpha      | 30               | Marker transparency (0–100)                      |
        | LineWidth        | 1.5              | Width of lines in the plot                       |
        | LineMultiplier   | 1                | Multiplier for line width                        |
        | LineColor        | '#1c75bc'        | Line color                                       |
        | Colormap         | 'viridis'        | Name of the colormap                             |
        | CbarReverse      | False            | Whether to reverse the colormap                  |
        | CbarDir          | 'vertical'       | Direction of colorbar                            |
        | Resolution       | 10               | Grid resolution                                  |
        +------------------+------------------+--------------------------------------------------+

        Specific plot types (e.g., 'field map', 'scatter', 'correlation') override some of
        these values, such as setting `Colormap`, axis fields, aspect ratio, etc.
        """
        styles = {}

        self.default_style_data = {
            'XFieldType': 'none',
            'XField': 'none',
            'XLim': [0,1],
            'XScale': 'linear',
            'XLabel': '',
            'YFieldType': 'none',
            'YField': 'none',
            'YLim': [0,1],
            'YScale': 'linear',
            'YLabel': '',
            'ZFieldType': 'none',
            'ZField': 'none',
            'ZLim': [0,1],
            'ZLabel': '',
            'ZScale': 'linear',
            'CFieldType': 'none',
            'CField': 'none',
            'CLim': [0,1],
            'CScale': 'linear',
            'CLabel': '',
            'AspectRatio': 1.0,
            'TickDir': 'out',
            'Font': '',
            'FontSize': 11.0,
            'ScaleDir': 'none',
            'ScaleLocation': 'northeast',
            'ScaleLength': None,
            'OverlayColor': '#ffffff',
            'MaskColor': '#808080',
            'MaskAlpha': 0.5,
            'Marker': 'circle',
            'MarkerSize': 6.0,
            'MarkerColor': '#1c75bc',
            'MarkerAlpha': int(30),
            'LineWidth': 1.5,
            'LineMultiplier': 1.0,
            'LineColor': '#1c75bc',
            'Colormap': 'viridis',
            'CbarReverse': False,
            'CbarDir': 'vertical',
            'Resolution': int(10)
        }

        # try to load one of the preferred fonts
        default_font = ['Avenir','Futura','Candara','Myriad Pro','Myriad','Aptos',
                        'Calibri','Helvetica','Arial','Verdana', 'Segoe UI',
                        'Arial', 'Helvetica', 'Ubuntu', 'Calibri', 'DejaVu Sans',
                        'Verdana', 'Tahoma','Aptos']
        names = QFontDatabase.families()

        for font in default_font:
            if font in names:
                self.default_style_data['Font'] = QFont(font, 11).family()
                break


        styles = {'field map': copy.deepcopy(self.default_style_data),
            'correlation': copy.deepcopy(self.default_style_data),
            'histogram': copy.deepcopy(self.default_style_data),
            'gradient map': copy.deepcopy(self.default_style_data),
            'scatter': copy.deepcopy(self.default_style_data),
            'heatmap': copy.deepcopy(self.default_style_data),
            'ternary map': copy.deepcopy(self.default_style_data),
            'isochron': copy.deepcopy(self.default_style_data),
            'TEC': copy.deepcopy(self.default_style_data),
            'radar': copy.deepcopy(self.default_style_data),
            'variance': copy.deepcopy(self.default_style_data),
            'basis vectors': copy.deepcopy(self.default_style_data),
            'dimension scatter': copy.deepcopy(self.default_style_data),
            'dimension heatmap': copy.deepcopy(self.default_style_data),
            'dimension score map': copy.deepcopy(self.default_style_data),
            'cluster map': copy.deepcopy(self.default_style_data),
            'cluster score map': copy.deepcopy(self.default_style_data),
            'cluster performance': copy.deepcopy(self.default_style_data),
            'roi map': copy.deepcopy(self.default_style_data),
            'profile': copy.deepcopy(self.default_style_data),
            'polygon': copy.deepcopy(self.default_style_data)
        }

        styles['field map']['Colormap'] = 'plasma'
        styles['field map']['XField'] = 'Xc'
        styles['field map']['YField'] = 'Yc'

        # AspectRatio = None means "not yet customized" for map-type plots --
        # set_style_widgets() auto-fills it from the data's true pixel aspect
        # ratio only while it's None, so a user override survives later field/
        # plot-type refreshes instead of being silently reset back to the
        # data's native aspect ratio every time.
        for map_plot_type in self.map_plot_types:
            styles[map_plot_type]['AspectRatio'] = None

        styles['correlation']['AspectRatio'] = 1.0
        styles['correlation']['FontSize'] = 8
        styles['correlation']['Colormap'] = 'RdBu'
        styles['correlation']['CbarDir'] = 'vertical'
        styles['correlation']['CLim'] = [-1,1]

        styles['basis vectors']['AspectRatio'] = 1.0
        styles['basis vectors']['Colormap'] = 'RdBu'

        styles['gradient map']['Colormap'] = 'RdYlBu'
        styles['gradient map']['XField'] = 'Xc'
        styles['gradient map']['YField'] = 'Yc'

        styles['cluster score map']['Colormap'] = 'plasma'
        styles['cluster score map']['XField'] = 'Xc'
        styles['cluster score map']['YField'] = 'Yc'

        styles['dimension score map']['Colormap'] = 'viridis'
        styles['dimension score map']['XField'] = 'Xc'
        styles['dimension score map']['YField'] = 'Yc'

        styles['cluster map']['CScale'] = 'discrete'
        styles['cluster map']['MarkerAlpha'] = 100
        styles['cluster map']['FieldType'] = 'Cluster'

        styles['roi map']['CScale'] = 'discrete'
        styles['roi map']['MarkerAlpha'] = 100
        styles['roi map']['FieldType'] = 'ROI'
        styles['roi map']['XField'] = 'Xc'
        styles['roi map']['YField'] = 'Yc'

        styles['cluster performance']['AspectRatio'] = 0.62

        styles['scatter']['AspectRatio'] = 1.0
        styles['scatter']['XFieldType'] = 'Analyte'
        styles['scatter']['YFieldType'] = 'Analyte'
        styles['scatter']['ZFieldType'] = 'none'
        styles['scatter']['CFieldType'] = 'none'

        styles['heatmap']['AspectRatio'] = 1.0
        styles['heatmap']['CLim'] = [1,1000]
        styles['heatmap']['CScale'] = 'log'
        styles['heatmap']['XFieldType'] = 'Analyte'
        styles['heatmap']['YFieldType'] = 'Analyte'

        styles['TEC']['AspectRatio'] = 0.62
        styles['variance']['AspectRatio'] = 0.62
        styles['basis vectors']['CLim'] = [-1,1]

        styles['dimension scatter']['LineColor'] = '#4d4d4d'
        styles['dimension scatter']['LineWidth'] = 0.5
        styles['dimension scatter']['AspectRatio'] = 1.0
        styles['dimension scatter']['XFieldType'] = 'PCA score'
        styles['dimension scatter']['YFieldType'] = 'PCA score'

        styles['dimension heatmap']['AspectRatio'] = 1.0
        styles['dimension heatmap']['LineColor'] = '#ffffff'
        styles['dimension scatter']['XFieldType'] = 'PCA score'
        styles['dimension scatter']['YFieldType'] = 'PCA score'

        styles['variance']['FontSize'] = 8

        styles['histogram']['AspectRatio'] = 0.62
        styles['histogram']['LineWidth'] = 0.0
        styles['histogram']['XFieldType'] = 'Analyte'
        styles['histogram']['CFieldType'] = 'none'

        styles['profile']['AspectRatio'] = 0.62
        styles['profile']['LineWidth'] = 1.0
        styles['profile']['MarkerSize'] = 12.0
        styles['profile']['MarkerColor'] = '#d3d3d3'
        styles['profile']['LineColor'] = '#d3d3d3'

        return styles


@auto_log_methods(logger_key='Style')
class StyleData(QObject, StyleTheme):
    """Manages plot styling for different plot types and syncs with main window UI.

    Attributes
    ----------
    plot_type : str
        The plot type 
    xlim : list[float]
        X-axis limits, [lower_bound, upper_bound]
    xlabel : str
        X-axis label
    xscale : str
        X-axis scale function, ``linear``, ``log``, ``logit``, or ``symlog``
    ylim : list[float]
        Y-axis limits, [lower_bound, upper_bound]
    ylabel : str
        Y-axis label
    yscale : str
        Y-axis scale function, ``linear``, ``log``, ``logit``, or ``symlog``
    zlabel : str
        Z-axis label
    aspect_ratio : float
    tick_dir : str
    font : str
        Font used in plot
    font_size : float
        Font size in plot
    scale_dir : str
        Direction of scale bar
    scale_location : str
        Location of scale bar
    scale_length : float
        Length of scalebar on certain map-type plots (see map_plot_types)
    overlay_color : str
        Hex string used to color annotations
    marker : str
        Marker type (see marker_dict)
    marker_size : float
        Marker size
    marker_color : str
        Hex string used to color markers
    marker_alpha : float
        Marker alpha blending.
    line_width : float
        Line width
    length_multiplier : float
        Multiplier used to lengthen (>1) or shorten (0,1) lines.
    line_color : str
        Hex string used to color lines
    color_field :
        Field or analyte used to coloring markers or heatmap
    color_field_type :
        Field type used to set potential color fields
    cmap : str
        Color map
    cbar_reverse : Bool
        Inverts colormap when ``True``
    cbar_dir : str
        Direction of color bar, ``horizontal`` or ``vertical``
    clim : list[float]
        Color-axis limits, [lower_bound, upper_bound]
    clabel : str
        Color-axis label
    cscale : str
        Color-axis scale function, ``linear``, ``log``, ``logit``, or ``symlog``
    resolution : int
        Resolution for heat maps
    ternary_colormap : str
        Colormap for ternary maps.
    ternary_color_x, ternary_color_y, ternary_color_z, ternary_color_m : str
        Colors for ternary diagram vertices and centroid.
    map_plot_types : list
        A list of plots that result in a map, i.e., ['field map', 'gradient map', 'ternary map', 'cluster map', 'cluster score map', 'dimension score map'].  This list is generally used as a check when setting certain styles or other plotting behavior related to maps.
    widget_options : dict
        Fixed vocabularies for simple-choice combobox widgets in the Styling toolbox (see module-level
        ``WIDGET_OPTIONS``), keyed by ``'tick_dir'``, ``'cbar_dir'``, ``'scale_dir'``, and ``'scale_location'``.
        Used both to populate each comboBox's items and to validate the corresponding property setter below.
    marker_dict : dict
        Dictionary of marker names used to translate ``comboBoxMarker`` to a subset of matplotlib makers symbol, though not all matplotlib markers
        are used.

        - o : circle
        - s : square
        - d : diamond
        - ^ : triangle (up)
        - v : triangle (down)
        - h : hexagon
        - p : pentagon
    style_dict : dict of dict
        Dictionary with plot style information that saves the properties of style widgets.  There is a keyword
        for each plot type listed in ``comboBoxPlotType``.  The exact behavior of each style item may vary depending upon the
        plot type.  While data related to plot and color axes may be stored in *style_dict*, *data.processed.column_attributes* stores labels, bounds and scale for most plot fields.

        style_dict[plot_type] -- plot types include ``field map``, ``histogram``, ``correlation``, ``gradient map``, ``scatter``, ``heatmap``, ``ternary map``
        ``TEC``, ``radar``, ``variance``, ``vectors``, ``pca scatter``, ``pca heatmap``, ``PCA Score``, ``Clusters``, ``Cluster Score``, ``profile``

        * associated with widgets in the toolBoxTreeView > Styling > Axes tab
        'XLabel' : (str) -- x-axis label, set in ``lineEditXLabel``
        'YLabel' : (str) -- y-axis label, set in ``lineEditYLabel``
        'ZLabel' : (str) -- z-axis label, set in ``lineEditZLabel``, used only for ternary plots
        'XLim' : (list of float) -- x-axis bounds, set by ``lineEditXLB`` and ``lineEditXUB`` for the lower and upper bounds
        'YLim' : (list of float) -- y-axis bounds, set by ``lineEditYLB`` and ``lineEditYUB`` for the lower and upper bounds
        'XScale' : (str) -- x-axis normalization ``linear`` or ``log`` (note for ternary plots the scale is linear), set by ``comboBoxXScale``
        'YScale' : (str) -- y-axis normalization ``linear`` or ``log`` (note for ternary plots the scale is linear), set by ``comboBoxYScale``
        'TickDir' : (str) -- tick direction for all axes, ``none``, ``in`` or ``out``, set by ``comboBoxTickDirection``
        'AspectRatio' : (float) -- aspect ratio of plot area (relative to figure units, not axes), set in ``lineEditAspectRatio``

        * associated with widgets in the toolBoxTreeView > Styling > Annotations tab
        'Font' : (str) -- font type, pulled from the system font library, set in ``fontComboBox``
        'Size' : (str) -- font size in points, set in ``doubleSpinBoxFontSize``

        * associated with widgets in the toolBoxTreeView > Styling > Annotations tab
        'ScaleDir' : (str) -- direction of distance scale bar on maps, options include ``none``, ``horizontal`` and ``vertical``, set by ``comboBoxScaleDirection``
        'ScaleLocation' : (str) -- position of scale bar on maps, options include ``southeast``, ``northeast``, ``northwest``, and ``southwest``, set by ``comboBoxScaleLocation``
        'ScaleLength' : (float) -- length of scale bar on certain map-type plots.
        'OverlayColor' : (hex str) -- color of overlay objects and annotations, also color of vectors on pca scatter/heatmap, set by ``toolButtonOverlayColor``

        * associated with widgets in the toolBoxTreeView > Styling > Markers tab
        'Marker' : (str) -- marker symbol defined by matplotlib styles in the attribute ``marker_dict``
        'MarkerSize' : (float) -- marker size in points, set by ``doubleSpinBoxMarkerSize``
        'MarkerColor' : (hex str) -- color of markers, set by ``toolButtonMarkerColor``
        'MarkerAlpha' : (float) -- marker transparency, set by ``horizontalSliderMarkerAlpha``

        * associated with widgets in the toolBoxTreeView > Styling > Lines tab
        'LineWidth' : (float) -- width of line objects, varies between plot types, set by ``doubleSpinBoxLineWidth``
        'LineColor' : (float) -- width of line objects, varies between plot types, set by ``doubleSpinBoxLineWidth``
        'Multiplier' : (hex str) -- color of markers, set by ``toolButtonLineColor``

        * associated with widgets in the toolBoxTreeView > Styling > Colors tab
        'CLabel' : (str) -- colorbar label, set in ``lineEditCLabel``
        'CLim' : (list of float) -- color bounds, set by ``lineEditXLB`` and ``lineEditXUB`` for the lower and upper bounds
        'CScale' : (str) -- c-axis normalization ``linear`` or ``log`` (note for ternary plots the scale is linear), set by ``comboBoxYScale``
        'Colormap' : (str) -- colormap used in figure, set by ``comboBoxFieldColormap``
        'CbarReverse' : (bool) -- inverts colormap, set by ``checkBoxReverseColormap``
        'CbarDir' : (str) -- colorbar direction, options include ``none``, ``vertical``, and ``horizontal``, set by ``comboBoxCbarDirection``
        'Resolution' : (float) -- used to set discritization in 2D and ternary heatmaps, set by ``spinBoxHeatmapResolution``

        Parameters
        ----------
        parent : QMainWindow
            MainWindow with UI controls
        debug : bool, optional
            Prints debugging messages to stdout, by default ``False``

    """    
    plotTypeChanged = pyqtSignal(str) 
    axisLimChanged = pyqtSignal(str, list)
    axisLabelChanged = pyqtSignal(str, str)
    axisScaleChanged = pyqtSignal(str, str)
    aspectRatioChanged = pyqtSignal(float)
    tickDirChanged = pyqtSignal(str)
    fontFamilyChanged = pyqtSignal(str)
    fontSizeChanged = pyqtSignal(float)
    scaleDirChanged = pyqtSignal(str)
    scaleLocationChanged = pyqtSignal(str)
    scaleLengthChanged = pyqtSignal(float)
    overlayColorChanged = pyqtSignal(str)
    maskColorChanged = pyqtSignal(str)
    maskAlphaChanged = pyqtSignal(float)
    showMassChanged = pyqtSignal(bool)
    showMineralPrefixChanged = pyqtSignal(bool)
    markerChanged = pyqtSignal(str)
    markerSizeChanged = pyqtSignal(float)
    markerColorChanged = pyqtSignal(str)
    markerAlphaChanged = pyqtSignal(int)
    lineWidthChanged = pyqtSignal(float)
    lengthMultiplierChanged = pyqtSignal(float)
    lineColorChanged = pyqtSignal(str)
    colormapChanged = pyqtSignal(str)
    cbarReverseChanged = pyqtSignal(bool)
    cbarDirChanged = pyqtSignal(str)
    heatmapResolutionChanged = pyqtSignal(int)
    ternaryColormapChanged = pyqtSignal(str)
    ternaryColorChanged = pyqtSignal(str, str)

    def __init__(self, parent: Union["MainWindow", "LameBlockly"]):
        super().__init__(parent=parent)
        self.logger_key = 'Style'

        self.ui = parent
        self.app_data = parent.app_data

        # create the default style dictionary (self.style_dict for each plot type)
        self.style_dict = {}
        self.map_plot_types = [
            'field map',
            'gradient map',
            'ternary map',
            'cluster map',
            'cluster score map',
            'dimension score map',
            'roi map',
        ]

        self._marker_dict = {
            'circle':'o',
            'square':'s',
            'diamond':'d',
            'triangle (up)':'^',
            'triangle (down)':'v',
            'hexagon':'h',
            'pentagon':'p'
        }

        self._plot_type = ''
        self._show_mass = False
        self._show_mineral_prefix = True

        # colormaps
        # matplotlib colormaps
        self.mpl_colormaps = [name for name in plt.colormaps() if not name.endswith('_r')]

        # custom colormaps
        self.custom_color_dict = csvdict.import_csv_to_dict(COLORMAP_PATH / "custom_colormaps.csv")
        for key in self.custom_color_dict:
            self.custom_color_dict[key] = [h for h in self.custom_color_dict[key] if h]

        # create ternary colors dictionary
        df = pd.read_csv(COLORMAP_PATH / "ternary_colormaps.csv")
        self.ternary_colormaps = df.to_dict(orient='records')


        self.color_schemes = []
        for cmap in self.ternary_colormaps:
            self.color_schemes.append(cmap['scheme'])

        # Initialize ternary color properties with first colormap
        first_cmap = self.ternary_colormaps[0] if self.ternary_colormaps else {}
        self._ternary_colormap = first_cmap.get('scheme', '')
        self._ternary_color_x = first_cmap.get('top', '#FF0000')
        self._ternary_color_y = first_cmap.get('left', '#00FF00') 
        self._ternary_color_z = first_cmap.get('right', '#0000FF')
        # Handle 'none' center color properly - keep as string for UI display
        center_color = first_cmap.get('center', '#808080')
        self._ternary_color_m = center_color if center_color != 'none' else 'none'



        self.widget_options = WIDGET_OPTIONS

        # create the dictionary of plot axis features depending on plot type
        self.axis_settings = axis_settings_dict

        self.style_dict = self.default_style_dict()

    # -------------------------------------
    # Styling properties
    # -------------------------------------

    @property
    def marker_dict(self):
        return self._marker_dict
    
    @marker_dict.setter
    def marker_dict(self, new_dict):
        if not isinstance(new_dict, dict):
            raise TypeError("marker_dict must be a dictionary")

        invalid = {k: v for k, v in new_dict.items() if v not in VALID_MARKERS}
        if invalid:
            raise ValueError(
                f"Invalid marker values: {invalid}. "
                f"Allowed markers are: {sorted(VALID_MARKERS)}"
            )

        self._marker_dict = new_dict
    
    @property
    def plot_type(self):
        return self._plot_type

    @plot_type.setter
    def plot_type(self, value: str):
        if value == self._plot_type:
            return

        self._plot_type = value
        self.plotTypeChanged.emit(value)

    @property
    def xlim(self):
        return self.style_dict[self.plot_type]['XLim']

    @xlim.setter
    def xlim(self, value: list[float]):
        if value is None or self._is_valid_bounds(value):
            self.style_dict[self.plot_type]['XLim'] = value
            self.axisLimChanged.emit('x', value)
        else:
            raise ValueError("xlim must be a list of two floats or None.")
        

    @property
    def xlabel(self):
        return self.style_dict[self.plot_type]['XLabel']

    @xlabel.setter
    def xlabel(self, label: str):
        if label is None or isinstance(label, str):
            self.style_dict[self.plot_type]['XLabel'] = label
            self.axisLabelChanged.emit('x', label)
        else:
            raise TypeError("label must be of type str or None.")

    @property
    def xscale(self):
        return self.style_dict[self.plot_type]['XScale']

    @xscale.setter
    def xscale(self, scale: str):
        self.style_dict[self.plot_type]['XScale'] = scale
        self.axisScaleChanged.emit('x', scale)
        

    @property
    def ylim(self):
        return self.style_dict[self.plot_type]['YLim']

    @ylim.setter
    def ylim(self, value: list[float]):
        if value is None or self._is_valid_bounds(value):
            self.style_dict[self.plot_type]['YLim'] = value
            self.axisLimChanged.emit('y', value)
        else:
            raise ValueError("ylim must be a list of two floats or None.")

    @property
    def ylabel(self):
        return self.style_dict[self.plot_type]['YLabel']

    @ylabel.setter
    def ylabel(self, label: str):
        if label is None or isinstance(label, str):
            self.style_dict[self.plot_type]['YLabel'] = label
            self.axisLabelChanged.emit('y', label)
        else:
            raise TypeError("label must be of type str or None.")

    @property
    def yscale(self):
        return self.style_dict[self.plot_type]['YScale']

    @yscale.setter
    def yscale(self, scale: str):
        self.style_dict[self.plot_type]['YScale'] = scale
        self.axisScaleChanged.emit('y', scale)

    @property
    def zlim(self):
        return self.style_dict[self.plot_type]['ZLim']

    @zlim.setter
    def zlim(self, value: list[float]):
        if value is None or self._is_valid_bounds(value):
            self.style_dict[self.plot_type]['ZLim'] = value
            self.axisLimChanged.emit('z', value)
        else:
            raise ValueError("zlim must be a list of two floats or None.")

    @property
    def zlabel(self):
        return self.style_dict[self.plot_type]['ZLabel']

    @zlabel.setter
    def zlabel(self, label: str):
        if label is None or isinstance(label, str):
            self.style_dict[self.plot_type]['ZLabel'] = label
            self.axisLabelChanged.emit('z', label)
        else:
            raise TypeError("label must be of type str or None.")

    @property
    def zscale(self):
        return self.style_dict[self.plot_type]['ZScale']

    @zscale.setter
    def zscale(self, scale: str):
        self.style_dict[self.plot_type]['ZScale'] = scale
        self.axisScaleChanged.emit('z', scale)

    @property
    def aspect_ratio(self):
        return self.style_dict[self.plot_type]['AspectRatio']

    @aspect_ratio.setter
    def aspect_ratio(self, value: float):
        if value is None or isinstance(value, float):
            self.style_dict[self.plot_type]['AspectRatio'] = value
            self.aspectRatioChanged.emit(value)
        else:
            raise TypeError("aspect_ratio must be of type float or None.")

    @property
    def tick_dir(self):
        """str : Tick direction for plot."""
        return self.style_dict[self.plot_type]['TickDir']

    @tick_dir.setter
    def tick_dir(self, new_dir: str):
        if isinstance(new_dir, str) and new_dir in self.widget_options['tick_dir']:
            self.style_dict[self.plot_type]['TickDir'] = new_dir
            self.tickDirChanged.emit(new_dir)
        else:
            raise TypeError(f"tick_dir must be one of {self.widget_options['tick_dir']}.")

    @property
    def font(self):
        return self.style_dict[self.plot_type]['Font']

    @font.setter
    def font(self, font_family: str):
        if isinstance(font_family, str):
            self.style_dict[self.plot_type]['Font'] = font_family
            self.fontFamilyChanged.emit(font_family)
        else:
            raise TypeError("font_family must be of type str.")

    @property
    def font_size(self):
        return self.style_dict[self.plot_type]['FontSize']

    @font_size.setter
    def font_size(self, value: float):
        if isinstance(value, float):
            self.style_dict[self.plot_type]['FontSize'] = value
            self.fontSizeChanged.emit(value)
        else:
            raise TypeError("font_size must be of type float.")

    @property
    def scale_dir(self):
        return self.style_dict[self.plot_type]['ScaleDir']

    @scale_dir.setter
    def scale_dir(self, new_dir: str):
        if isinstance(new_dir, str) and new_dir in self.widget_options['scale_dir']:
            self.style_dict[self.plot_type]['ScaleDir'] = new_dir
            self.scaleDirChanged.emit(new_dir)
        else:
            raise TypeError(f"scale_dir must be one of {self.widget_options['scale_dir']}.")

    @property
    def scale_location(self):
        return self.style_dict[self.plot_type]['ScaleLocation']

    @scale_location.setter
    def scale_location(self, location: str):
        if isinstance(location, str) and location in self.widget_options['scale_location']:
            self.style_dict[self.plot_type]['ScaleLocation'] = location
            self.scaleLocationChanged.emit(location)
        else:
            raise TypeError(f"scale_location must be one of {self.widget_options['scale_location']}.")

    @property
    def scale_length(self):
        return self.style_dict[self.plot_type]['ScaleLength']

    @scale_length.setter
    def scale_length(self, length: float|None):
        if length is None or isinstance(length, float):
            x_range = (
                self.xlim[1] - self.xlim[0]
                if self.xlim and all(v is not None for v in self.xlim)
                else None
            )

            y_range = (
                self.ylim[1] - self.ylim[0]
                if self.ylim and all(v is not None for v in self.ylim)
                else None
            )

            scale_dir = self.style_dict[self.plot_type]['ScaleDir']

            if (length is None) or ((length <= 0) \
                    or (scale_dir == 'horizontal' and x_range and length > x_range) \
                    or (scale_dir == 'vertical' and y_range and length > y_range)):

                length = self.default_scale_length()
                if length is None:
                    return

            self.style_dict[self.plot_type]['ScaleLength'] = length
            self.scaleLengthChanged.emit(length)
        else:
            raise TypeError("length must be of type float.")

    @property
    def overlay_color(self):
        return self.style_dict[self.plot_type]['OverlayColor']

    @overlay_color.setter
    def overlay_color(self, hexstr: str):
        if hexstr is None or self._is_valid_hex_color(hexstr):
            self.style_dict[self.plot_type]['OverlayColor'] = hexstr
            self.overlayColorChanged.emit(hexstr)
        else:
            raise TypeError("color must be a hex string, #rrggbb")

    @property
    def mask_color(self):
        """str : Color washed over pixels excluded by the current mask.

        Uses `.get` with a default so style dictionaries saved before this key
        existed still load.
        """
        return self.style_dict[self.plot_type].get('MaskColor', '#808080')

    @mask_color.setter
    def mask_color(self, hexstr: str):
        if hexstr is None or self._is_valid_hex_color(hexstr):
            self.style_dict[self.plot_type]['MaskColor'] = hexstr
            self.maskColorChanged.emit(hexstr)
        else:
            raise TypeError("color must be a hex string, #rrggbb")

    @property
    def mask_alpha(self):
        """float : Opacity (0-1) of the wash over masked-out pixels."""
        return self.style_dict[self.plot_type].get('MaskAlpha', 0.5)

    @mask_alpha.setter
    def mask_alpha(self, alpha: float):
        alpha = float(alpha)
        if not 0.0 <= alpha <= 1.0:
            raise ValueError("mask alpha must be between 0 and 1.")
        self.style_dict[self.plot_type]['MaskAlpha'] = alpha
        self.maskAlphaChanged.emit(alpha)

    @property
    def show_mass(self):
        """bool : Flag indicating whether to show mass or not on isotope labels"""
        return self._show_mass

    @show_mass.setter
    def show_mass(self, flag: bool):
        if flag == self._show_mass:
            return

        self._show_mass = flag

        self.showMassChanged.emit(flag)

    @property
    def show_mineral_prefix(self):
        """bool : Flag indicating whether to show the mineral abbreviation
        prefix (e.g. 'Grt_') on stoichiometry field labels"""
        return self._show_mineral_prefix

    @show_mineral_prefix.setter
    def show_mineral_prefix(self, flag: bool):
        if flag == self._show_mineral_prefix:
            return

        self._show_mineral_prefix = flag

        self.showMineralPrefixChanged.emit(flag)

    @property
    def marker(self):
        """str : Marker key name associated with self.marker_dict"""
        return self.style_dict[self.plot_type]['Marker']

    @marker.setter
    def marker(self, symbol):
        if isinstance(symbol, str):
            self.style_dict[self.plot_type]['Marker'] = symbol
            self.markerChanged.emit(symbol)
        else:
            raise TypeError("marker_symbol must be of type str.")

    @property
    def marker_size(self):
        """double : Marker size for plots with markers"""
        return self.style_dict[self.plot_type]['MarkerSize']

    @marker_size.setter
    def marker_size(self, size):
        if isinstance(size, float):
            self.style_dict[self.plot_type]['MarkerSize'] = size
            self.markerSizeChanged.emit(size)
        else:
            raise TypeError("size must be of type int.")

    @property
    def marker_color(self):
        return self.style_dict[self.plot_type]['MarkerColor']

    @marker_color.setter
    def marker_color(self, hexstr: str|None):
        if hexstr is None or self._is_valid_hex_color(hexstr):
            self.style_dict[self.plot_type]['MarkerColor'] = hexstr
            self.markerColorChanged.emit(hexstr)
        else:
            raise TypeError("hexstr must be a hex string, #rrggbb")

    @property
    def marker_alpha(self):
        return self.style_dict[self.plot_type]['MarkerAlpha']

    @marker_alpha.setter
    def marker_alpha(self, alpha: float):
        if isinstance(alpha, float) and 0 <= alpha <= 100:
            self.style_dict[self.plot_type]['MarkerAlpha'] = alpha
            self.markerAlphaChanged.emit(alpha)
        else:
            raise TypeError("alpha must be of type int and [0,100].")

    @property
    def line_width(self):
        """float : Line width for plots with lines"""
        return self.style_dict[self.plot_type]['LineWidth']

    @line_width.setter
    def line_width(self, width: float):
        if isinstance(width, float):
            self.style_dict[self.plot_type]['LineWidth'] = width
            self.lineWidthChanged.emit(width)
        else:
            raise TypeError("width must be of type float.")

    @property
    def length_multiplier(self):
        return self.style_dict[self.plot_type]['LineMultiplier']

    @length_multiplier.setter
    def length_multiplier(self, value: float):
        if value is None or isinstance(value, float):
            self.style_dict[self.plot_type]['LineMultiplier'] = value
            self.lengthMultiplierChanged.emit(value)
        else:
            raise TypeError("value must be of type float or None.")

    @property
    def line_color(self):
        return self.style_dict[self.plot_type]['LineColor']

    @line_color.setter
    def line_color(self, hexstr: str|None):
        if hexstr is None or self._is_valid_hex_color(hexstr):
            self.style_dict[self.plot_type]['LineColor'] = hexstr
            self.lineColorChanged.emit(hexstr)
        else:
            raise TypeError("hexstr must be a hex string, #rrggbb")

    @property
    def cmap(self):
        return self.style_dict[self.plot_type]['Colormap']

    @cmap.setter
    def cmap(self, name: str|None):
        if (name is None) or isinstance(name, str):
            self.style_dict[self.plot_type]['Colormap'] = name
            self.colormapChanged.emit(name)
        else:
            raise TypeError("name must be of type str or None.")

    @property
    def cbar_reverse(self):
        return self.style_dict[self.plot_type]['CbarReverse']

    @cbar_reverse.setter
    def cbar_reverse(self, flag):
        if (flag is None) or isinstance(flag, bool):
            self.style_dict[self.plot_type]['CbarReverse'] = flag
        else:
            raise TypeError("flag must be of type bool or None.")

        self.cbarReverseChanged.emit(flag)

    @property
    def cbar_dir(self):
        return self.style_dict[self.plot_type]['CbarDir']

    @cbar_dir.setter
    def cbar_dir(self, new_dir):
        if isinstance(new_dir, str) and new_dir in self.widget_options['cbar_dir']:
            self.style_dict[self.plot_type]['CbarDir'] = new_dir
            self.cbarDirChanged.emit(new_dir)
        else:
            raise TypeError(f"cbar_dir must be one of {self.widget_options['cbar_dir']}.")

    @property
    def clim(self):
        return self.style_dict[self.plot_type]['CLim']

    @clim.setter
    def clim(self, value):
        if value is None or self._is_valid_bounds(value):
            self.axisLimChanged.emit('c', value)
        else:
            raise ValueError("clim must be a list of two floats or None.")

        self.style_dict[self.plot_type]['CLim'] = value

    @property
    def clabel(self):
        return self.style_dict[self.plot_type]['CLabel']

    @clabel.setter
    def clabel(self, label):
        if label is None or isinstance(label, str):
            self.style_dict[self.plot_type]['CLabel'] = label
        else:
            raise TypeError("label must be of type str or None.")

        self.axisLabelChanged.emit('c', label)

    @property
    def cscale(self):
        return self.style_dict[self.plot_type]['CScale']

    @cscale.setter
    def cscale(self, scale):
        self.style_dict[self.plot_type]['CScale'] = scale
        self.axisScaleChanged.emit('c', scale)

    @property
    def resolution(self):
        """int : Resolution for heatmaps.
        
        Raises
        ------
        TypeError
            Value must be float or None.
        """
        return self.style_dict[self.plot_type]['Resolution']

    @resolution.setter
    def resolution(self, value):
        if value is None or isinstance(value, int):
            if value == self.style_dict[self.plot_type]['Resolution']:
                return
            self.style_dict[self.plot_type]['Resolution'] = value
        else:
            raise TypeError("value must be an int or None.")

        self.heatmapResolutionChanged.emit(value)

    ### Ternary Map ###
    @property
    def ternary_colormap(self):
        """str : The colormap used for ternary maps."""
        return self._ternary_colormap
    
    @ternary_colormap.setter
    def ternary_colormap(self, new_cmap):
        if new_cmap == self._ternary_colormap:
            return

        # ternary_colormaps is a list of preset dicts (loaded from
        # ternary_colormaps.csv), keyed by 'scheme' name, not by index.
        match = next((c for c in self.ternary_colormaps if c['scheme'] == new_cmap), None)
        if match is None:
            return

        self._ternary_colormap = new_cmap

        self.ternary_color_x = match['top']
        self.ternary_color_y = match['left']
        self.ternary_color_z = match['right']
        self.ternary_color_m = match['center']
        self.ternaryColormapChanged.emit(new_cmap)

    @property
    def ternary_color_x(self):
        """str : The color for the A-vertex on a ternary diagram."""
        return self._ternary_color_x
    
    @ternary_color_x.setter
    def ternary_color_x(self, new_color):
        # Convert color to hex format for consistent storage
        if hasattr(new_color, 'name'):  # QColor object
            hex_color = convert_color(new_color, 'qcolor', 'hex')
        elif isinstance(new_color, str) and new_color.startswith('#'):
            hex_color = new_color  # Already hex
        else:
            # Try to convert as-is, fallback to original if conversion fails
            hex_color = convert_color(new_color, 'rgb', 'hex', norm_in=False) if isinstance(new_color, (list, tuple)) else new_color
            if hex_color is None:
                hex_color = new_color
        
        if hex_color == self._ternary_color_x:
            return
    
        self._ternary_color_x = hex_color
        self.ternaryColorChanged.emit('x', hex_color)

    @property
    def ternary_color_y(self):
        """str : The color for the B-vertex on a ternary diagram."""
        return self._ternary_color_y
    
    @ternary_color_y.setter
    def ternary_color_y(self, new_color):
        # Convert color to hex format for consistent storage
        if hasattr(new_color, 'name'):  # QColor object
            hex_color = convert_color(new_color, 'qcolor', 'hex')
        elif isinstance(new_color, str) and new_color.startswith('#'):
            hex_color = new_color  # Already hex
        else:
            # Try to convert as-is, fallback to original if conversion fails
            hex_color = convert_color(new_color, 'rgb', 'hex', norm_in=False) if isinstance(new_color, (list, tuple)) else new_color
            if hex_color is None:
                hex_color = new_color
        
        if hex_color == self._ternary_color_y:
            return
    
        self._ternary_color_y = hex_color
        self.ternaryColorChanged.emit('y', hex_color)

    @property
    def ternary_color_z(self):
        """str : The color for the C-vertex on a ternary diagram."""
        return self._ternary_color_z
    
    @ternary_color_z.setter
    def ternary_color_z(self, new_color):
        # Convert color to hex format for consistent storage
        if hasattr(new_color, 'name'):  # QColor object
            hex_color = convert_color(new_color, 'qcolor', 'hex')
        elif isinstance(new_color, str) and new_color.startswith('#'):
            hex_color = new_color  # Already hex
        else:
            # Try to convert as-is, fallback to original if conversion fails
            hex_color = convert_color(new_color, 'rgb', 'hex', norm_in=False) if isinstance(new_color, (list, tuple)) else new_color
            if hex_color is None:
                hex_color = new_color
        
        if hex_color == self._ternary_color_z:
            return
    
        self._ternary_color_z = hex_color
        self.ternaryColorChanged.emit('z', hex_color)

    @property
    def ternary_color_m(self):
        """str : The color for the centroid on a ternary diagram."""
        return self._ternary_color_m
    
    @ternary_color_m.setter
    def ternary_color_m(self, new_color):
        # Handle special 'none' case for center color
        if new_color == 'none':
            if 'none' == self._ternary_color_m:
                return
            self._ternary_color_m = 'none'
            self.ternaryColorChanged.emit('m', 'none')
            return
            
        # Convert color to hex format for consistent storage
        if hasattr(new_color, 'name'):  # QColor object
            hex_color = convert_color(new_color, 'qcolor', 'hex')
        elif isinstance(new_color, str) and new_color.startswith('#'):
            hex_color = new_color  # Already hex
        else:
            # Try to convert as-is, fallback to original if conversion fails
            hex_color = convert_color(new_color, 'rgb', 'hex', norm_in=False) if isinstance(new_color, (list, tuple)) else new_color
            if hex_color is None:
                hex_color = new_color
        
        if hex_color == self._ternary_color_m:
            return
    
        self._ternary_color_m = hex_color
        self.ternaryColorChanged.emit('m', hex_color)

    def get_axis_label(self, ax: str):
        return getattr(self, f"{ax}label")

    def set_axis_label(self, ax: str, new_label: str):
        setattr(self, f"{ax}label", new_label)

    def get_axis_lim(self, ax: str):
        return getattr(self, f"{ax}lim")

    def set_axis_lim(self, ax: str, new_lim: list):
        setattr(self, f"{ax}lim", new_lim)

    def get_axis_scale(self, ax: str):
        return getattr(self, f"{ax}scale")

    def set_axis_scale(self, ax: str, new_scale: str):
        setattr(self, f"{ax}scale", new_scale)

    def toggle_mass(self, labels: list[str]):
        """Removes mass from labels

        Removes mass if ``MainWindow.checkBoxShowMass.isChecked()`` is False

        Parameters
        ----------
        labels : str
            Input labels

        Returns
        -------
        list
            Output labels with or without mass
        """
        if not self.show_mass:
            labels = [re.sub(r'\d', '', col) for col in labels]

        return labels

    def toggle_mineral_prefix(self, labels: list[str]):
        """Removes the mineral abbreviation prefix from stoichiometry labels

        Removes the leading '{Abbrev}_' (e.g. 'Grt_' off 'Grt_X'/'Grt_pyrope')
        if ``self.show_mineral_prefix`` is False -- same "strip a redundant
        leading tag from a batch of tick labels" role as ``toggle_mass``, for
        stoichiometry's mineral-prefixed columns (see src/stoichiometry/
        dock.py's ``_write_results_to_sample``) instead of isotope mass
        numbers. Non-stoichiometry labels (no leading '{letters}_' prefix,
        e.g. 'Fe57', 'PC1', 'El1 / El2') are left unchanged.

        Parameters
        ----------
        labels : list of str
            Input labels.

        Returns
        -------
        list
            Output labels with or without the mineral prefix.
        """
        if not self.show_mineral_prefix:
            # None-safe (unlike toggle_mass) -- also used on single-field
            # axis/colorbar labels via set_axis_and_scale_by_field, where
            # get_attribute(field, 'label') can be None for a field with no
            # stored label yet.
            labels = [re.sub(r'^[A-Za-z][A-Za-z0-9]*_', '', label) if label is not None else label for label in labels]

        return labels

    def default_scale_length(self) -> float|None:
        """Sets default length of a scale bar for map-type plots

        Returns
        -------
        float | None
            Returns ``None`` if plot is not a map type, or self.scale_dir is ``'none'``.  Otherwise,
            returns length of scalebar dependent on direction of scalebar.
        """        
        if (self.plot_type not in self.map_plot_types) or (self.scale_dir == 'none'):
            return None

        x_range = self.xlim[1] - self.xlim[0]
        y_range = self.ylim[1] - self.ylim[0]

        if self.scale_dir == 'vertical':
            length = 10**np.floor(np.log10(y_range))
            if length > x_range:
                length = 0.2 * y_range
        else: # scale_dir == horizontal
            length = 10**np.floor(np.log10(x_range))
            if length > x_range:
                length = 0.2 * x_range

        return length

    
    def set_style_attributes(self, data, app_data, plot_type=None, style=None):
        """Sets values in style dictionary

        Parameters
        ----------
        plot_type : str, optional
            Dictionary key into ``MainWindow.styles``, Defaults to ``None``
        style : dict, optional
            Style dictionary for the current plot type. Defaults to ``None``
        """
        if not plot_type:
            plot_type = self.plot_type
        
        style = self.style_dict[plot_type]

        if plot_type.lower() in self.map_plot_types:
            
            xmin,xmax,xscale,_ = self.get_axis_values(data,'Xc')
            ymin,ymax,yscale,_ = self.get_axis_values(data,'Yc')

            # set style dictionary values for X and Y
            # set style dictionary values for X and Y
            self.xlim = [xmin, xmax]
            self.xlabel = 'X'
            style['XFieldType'] = 'Coordinate'
            style['XField'] = 'Xc'
            self.xscale = xscale

            self.ylim = [ymin, ymax]
            self.ylabel = 'Y'
            style['YFieldType'] = 'Coordinate'
            style['YField'] = 'Yc'
            self.yscale = yscale

            if self.scale_length is None:
                self.scale_length = self.default_scale_length()
        else:
            axis_settings = self.axis_settings[plot_type].axes  # dict of AxisSettings

            for ax, settings in axis_settings.items():
                if settings.widgets and ax != 'c':   # check per-axis attribute
                    field = getattr(self.app_data, f'{ax}_field')
                    self.set_axis_attributes(ax, field)

            self.scale_length = None

        self.aspect_ratio = data.aspect_ratio

        if app_data.c_field in list(data.processed.column_attributes):
            field = app_data.c_field
            style['CLim'] = list(data.field_limits(field, app_data.c_field_type))
            style['CLabel'] = data.processed.get_attribute(field,'label')

        if app_data.c_field_type.lower() in ('cluster', 'roi'):
            style['CScale'] = 'discrete'
        else:
            style['CScale'] = 'linear'

    def get_axis_values(self, data, field, ax=None):
        """Gets axis values

        Returns the axis parameters *field_type* > *field* for plotting, including the minimum and maximum vales,
        the scale (``linear`` or ``log``) and the axis label.  For x, y and color axes associated with the plot,
        no axis needs to be supplied.  For a probability axis associated with histogram PDF plots, ``ax=p``.

        Parameters
        ----------
        field : str
            Field name of axis data
        ax : str, optional
            stored axis: ``p`` for probability axis, otherwise all are same, by default None

        Returns
        -------
        float, float, str, float
            Axis parameters: minimum, maximum, scale (``linear`` or ``log``), axis label
        """ 

        # get axis values from processed data
        amin = data.processed.get_attribute(field,'plot_min')
        amax = data.processed.get_attribute(field,'plot_max')
        scale = data.processed.get_attribute(field,'norm')
        label = data.processed.get_attribute(field,'label')

        # if probability axis associated with histogram
        if ax == 'p':
            pmin = data.processed.get_attribute(field,'p_min')
            pmax = data.processed.get_attribute(field,'p_max')
            return amin, amax, scale, label, pmin, pmax

        return amin, amax, scale, label
    
    def axis_field_type(self, ax):
        """The field type currently set on an axis, or None.

        Limits depend on it: a normalized field is drawn in units of the
        reference chemistry, so its limits are not the ones stored on the
        column (see ``SampleObj.field_limits``).
        """
        try:
            return self.app_data.get_field_type(ax)
        except Exception:
            return None

    def set_axis_attributes(self, ax, field, field_type=None):
        """Sets axis attributes in the style toolbox

        Updates axes limits and labels.

        Parameters
        ----------
        ax : str
            Axis 'x', 'y', 'z', or 'c'
        field : str
            Field plotted on axis, used as column name to ``MainWindow.data.processed`` dataframe.
        field_type : str, optional
            Field type set on the axis, e.g. ``'Analyte (normalized)'``. By
            default None, in which case the axis's current type is used.
            Supplying it matters whenever the type has just changed and
            ``app_data`` has not been updated yet.
        """
        data = self.ui.app_data.current_data
        if not data:
            return

        if field == '' or field is None:
            return

        if field_type is None:
            field_type = self.axis_field_type(ax)

        amin, amax = data.field_limits(field, field_type)
        label = self.toggle_mineral_prefix([data.processed.get_attribute(field,'label')])[0]
        scale = data.processed.get_attribute(field,'norm')

        match ax:
            case 'x':
                self.xlim = [amin, amax]
                self.xlabel = label
                self.xscale = scale
            case 'y':
                if self.plot_type == 'histogram':
                    # the y axis of a histogram is the probability axis, which
                    # belongs to the histogram rather than to the field
                    self.ylim = [data.processed.get_attribute(field,'p_min'),
                                 data.processed.get_attribute(field,'p_max')]
                    self.ylabel = self.app_data.hist_plot_style
                    self.yscale = 'linear'
                else:
                    self.ylim = [amin, amax]
                    self.ylabel = label
                    self.yscale = scale
            case 'z':
                self.zlim = [amin, amax]
                self.zlabel = label
                self.zscale = scale
            case 'c':
                # Previously absent, so every call for the colour axis -- e.g.
                # get_scatter_data's -- silently did nothing.
                self.clim = [amin, amax]
                self.clabel = label
                # A cluster or ROI field is drawn with a discrete colormap;
                # its column's 'norm' is still 'linear' and must not replace
                # the 'discrete' scale selected for it.
                if (field_type or '').lower() not in ('cluster', 'roi'):
                    self.cscale = scale
    
    # color functions 
    def color_norm(self, N=None):
        """Normalize colors for colormap

        Parameters
        ----------
        N : int, optional
            The number of colors for discrete color maps, Defaults to None
        
        Returns
        -------
            matplotlib.colors.Norm
                Color norm for plotting.
        """
        norm = None
        match self.cscale:
            case 'linear':
                norm = colors.Normalize(vmin=self.clim[0], vmax=self.clim[1])
            case 'log':
                norm = colors.LogNorm(vmin=self.clim[0], vmax=self.clim[1])
            case 'syslog':
                norm = colors.SymLogNorm(linthresh=1.0, vmin=self.clim[0], vmax=self.clim[1])
            case 'discrete':
                if N is None:
                    if hasattr(self,'ui'):
                        QMessageBox.warning(self.ui, "Warning", "N must not be None when color scale is discrete.")
                    return None
                boundaries = np.arange(-0.5, N, 1)
                norm = colors.BoundaryNorm(boundaries, N, clip=True)

        #scalarMappable = plt.cm.ScalarMappable(cmap=self.style.get_colormap(), norm=norm)

        return norm
    
    def get_colormap(self, N=None):
        """Gets the color map

        Gets the colormap from ``MainWindow.styles`` for the current plot type and reverses or sets as discrete in needed.

        Parameters
        ----------
        N : int, optional
            Creates a discrete color map, if not supplied, the colormap is continuous, Defaults to None.

        Returns
        -------
        matplotlib.colormap.ListedColormap : colormap
        """
        if hasattr(self.ui,'canvasWindow') and hasattr(self.ui,'tab_dict'):
            if self.ui.canvasWindow.currentIndex() == self.ui.tab_dict['qv']:
                plot_type = 'field map'


        if self.cmap in self.mpl_colormaps:
            if N is not None:
                cmap = plt.get_cmap(self.cmap, N)
            else:
                cmap = plt.get_cmap(self.cmap)
        else:
            cmap = self.create_custom_colormap(self.cmap, N)

        if self.cbar_reverse:
            cmap = cmap.reversed()

        return cmap

    def create_custom_colormap(self, name, N=None):
        """Creates custom colormaps

        Custom colormaps as found in ``resources/appdata/custom_colormaps.xlsx``.

        Parameters
        ----------
        name : str
            Name of colormap
        N : int, optional
            Number of colors to compute using colormap, by default None

        Returns
        -------
        matplotlib.LinearSegmentedColormap
            Colormap
        """
        if N is None:
            N = 256

        color_list = convert_color_list(self.custom_color_dict[name], 'hex', 'rgb', norm_out=True)
        if not color_list:  # Fallback if no colors could be converted
            color_list = [(0, 0, 0), (1, 1, 1)]  # Black to white fallback
        cmap = colors.LinearSegmentedColormap.from_list(name, color_list, N=N)

        return cmap

    def set_default_cluster_colors(self,n, mask=False):
        """Sets cluster group to default colormap

        Sets the colors in ``self.cluster_table`` to the default colormap in
        ``self.styles['cluster map']['Colormap'].  Change the default colormap
        by changing ``self.comboBoxColormap``, when ``self.ui.control_dock.comboBoxFieldTypeC.currentText()`` is ``Cluster``.

        Returns
        -------
            N : number of cluster groups
            str : hexcolor
        """

        # cluster colormap — always use 'cluster map' colormap, not the current plot_type
        cmap_name = self.style_dict.get('cluster map', {}).get('Colormap', 'tab10')
        if cmap_name in self.mpl_colormaps:
            cmap = plt.get_cmap(cmap_name, n)
        else:
            cmap = self.create_custom_colormap(cmap_name, n)

        # set color for each cluster and place color in table
        colors = [cmap(i) for i in range(cmap.N)]

        hexcolor = []
        for i in range(n):
            hex_color = convert_color(colors[i], 'rgb', 'hex', norm_in=True)
            hexcolor.append(hex_color if hex_color is not None else '#000000')
            
        if mask:
            hexcolor.append(self.style_dict['cluster map']['OverlayColor'])

        return hexcolor
    
    def get_cluster_colormap(self, cluster_dict, alpha=100):
        """Converts hex colors to a colormap

        Creates a discrete colormap given a list of hex color strings.  The colors in cluster_dict are set/changed in the ``MainWindow.cluster_table``.

        Parameters
        ----------
        cluster_dict : dict
            Dictionary with cluster information    
        alpha : int, optional
            Transparency to be added to color, by default 100

        Returns
        -------
        matplotlib.colormap
            A discrete (colors.ListedColormap) colormap
        """
        # Derived from the actual per-cluster entries AppData.cluster_group_changed
        # populates (int keys 0..n-1, plus 99 for the mask/noise group), rather
        # than cluster_dict['n_clusters'] -- that key is k-means/fuzzy c-means'
        # *requested* cluster count (the spin box setting), which a
        # density-based method like HDBSCAN doesn't have at all (its cluster
        # count is discovered from the data, not chosen upfront), and even for
        # k-means/fuzzy c-means the requested count isn't guaranteed to match
        # how many non-empty clusters actually came out.
        n = len([k for k in cluster_dict.keys() if isinstance(k, int) and k != 99])
        cluster_color = [None]*n
        cluster_label = [None]*n
        
        # Linked clusters are one class (see src/data/cluster_groups.py), so
        # every member reports its group leader's color and name. Doing the
        # substitution here means a merged class draws as one color under one
        # name in every plot that indexes these lists by raw cluster id --
        # cluster map, scatter, histogram legend -- with no plot-side changes.
        group_display = group_colors_and_labels(cluster_dict)

        # convert colors from hex to rgb and add to cluster_color list
        for i in range(n):
            hexcolor, label = group_display.get(i, (cluster_dict[i]['color'], cluster_dict[i]['name']))
            rgb_color = convert_color(hexcolor, 'hex', 'rgb', norm_out=False)
            color = rgb_color if rgb_color is not None else [0, 0, 0]
            cluster_color[i] = tuple(float(c)/255 for c in color) + (float(alpha)/100,)
            cluster_label[i] = label

        # mask
        if 99 in cluster_dict:
            rgb_color = convert_color(cluster_dict[99]['color'], 'hex', 'rgb', norm_out=False)
            color = rgb_color if rgb_color is not None else [128, 128, 128]
            cluster_color.append(tuple(float(c)/255 for c in color) + (float(alpha)/100,))
            cluster_label.append(cluster_dict[99]['name'])
            cmap = colors.ListedColormap(cluster_color, N=n+1)
        else:
            cmap = colors.ListedColormap(cluster_color, N=n)

        return cluster_color, cluster_label, cmap

    def get_roi_colormap(self, roi_stack, alpha=100):
        """Converts ROI hex colors to a discrete colormap.

        Mirrors `get_cluster_colormap`, but takes `SampleObj.roi_stack`
        directly (an ordered list of ``{'id','name','color',...}`` dicts)
        rather than a dict keyed by contiguous integer ids -- regions of
        interest are user-defined and removable, so ids aren't guaranteed
        contiguous the way algorithm-generated cluster labels are.

        Parameters
        ----------
        roi_stack : list of dict
            ``SampleObj.roi_stack`` -- each entry has ``'color'`` (hex str)
            and ``'name'`` keys.
        alpha : int, optional
            Transparency to add to each color, by default 100.

        Returns
        -------
        tuple
            ``(roi_color, roi_label, cmap)`` -- lists of RGBA tuples/names in
            stack order, and a ``colors.ListedColormap`` built from them.
        """
        n = len(roi_stack)
        if n == 0:
            return [], [], colors.ListedColormap([(0, 0, 0, 0)], N=1)

        roi_color = [None] * n
        roi_label = [None] * n
        for i, entry in enumerate(roi_stack):
            rgb_color = convert_color(entry['color'], 'hex', 'rgb', norm_out=False)
            color = rgb_color if rgb_color is not None else [0, 0, 0]
            roi_color[i] = tuple(float(c) / 255 for c in color) + (float(alpha) / 100,)
            roi_label[i] = entry['name']

        cmap = colors.ListedColormap(roi_color, N=n)
        return roi_color, roi_label, cmap

    def get_discrete_colormap(self, labels, hexcolors, alpha=100):
        """Converts hex colors to a discrete colormap for a generic
        categorical field.

        Mirrors `get_cluster_colormap`/`get_roi_colormap`'s shape, but for
        any field carrying its own `category_labels`/`category_colors`
        column attributes (e.g. the stoichiometry dock's `{abbrev}_dominant`
        end-member field -- see `src/stoichiometry/dock.py`) rather than a
        specific keyed structure like `AppData.cluster_dict` or
        `SampleObj.roi_stack`.

        Parameters
        ----------
        labels : list of str
            Category names, in code order (index 0 = code 1, matching this
            project's 1-indexed categorical-field display convention).
        hexcolors : list of str
            Hex color per category, same order as `labels`.
        alpha : int, optional
            Transparency to add to each color, by default 100.

        Returns
        -------
        tuple
            ``(group_color, group_label, cmap)`` -- lists of RGBA tuples/
            names in category order, and a ``colors.ListedColormap`` built
            from them.
        """
        n = len(labels)
        if n == 0:
            return [], [], colors.ListedColormap([(0, 0, 0, 0)], N=1)

        group_color = [None] * n
        for i, hexcolor in enumerate(hexcolors):
            rgb_color = convert_color(hexcolor, 'hex', 'rgb', norm_out=False)
            color = rgb_color if rgb_color is not None else [0, 0, 0]
            group_color[i] = tuple(float(c) / 255 for c in color) + (float(alpha) / 100,)

        cmap = colors.ListedColormap(group_color, N=n)
        return group_color, list(labels), cmap

    # -------------------------------------
    # Validation functions
    # -------------------------------------
    def _is_valid_bounds(self, value):
        """Validates if a the variable has properties consistent with bounds."""
        return (value is None or value == [None, None]) or (isinstance(value, list) and len(value) == 2 and value[1] >= value[0])

    def _is_valid_scale(self, text):
        """Validates if a the variable is a valid string."""
        return isinstance(text, str) and text in self.ui.data[self.app_data.sample_id].scale_options
    
    def _is_valid_hex_color(self, hex_color):
        """Validates if a given string is a valid hex color code."""
        if isinstance(hex_color, str):
            return bool(re.fullmatch(r"#([A-Fa-f0-9]{6}|[A-Fa-f0-9]{3})", hex_color))
        return False
    
    def initialize_axis_values(self, field_type, field):
        """Initialize axis values for plotting
        
        Updates axis limits and labels based on the current field data.
        This method is called when setting up plots to ensure axis values
        are properly initialized from the data.
        
        Parameters
        ----------
        field_type : str
            The field type ('Analyte', 'Ratio', 'Calculated', etc.)
        field : str
            The field name to initialize axis values for
        """
        try:
            # Get current sample data
            data = self.app_data.current_data
            if not data or not hasattr(data, 'processed'):
                log(f"No processed data available for field {field}", "WARNING")
                return

            # `field` is a *column*, so membership is the test -- hasattr on the
            # AttributeDataFrame was False for every real field, which made this
            # whole function a no-op that logged a warning and returned.
            if field not in data.processed.columns:
                log(f"Field {field} not found in processed data", "WARNING")
                return

            # A map's field is drawn on the colour axis, not the z axis: 'z' is
            # the third data axis of a ternary or 3D scatter. Setting 'z' here
            # left CLim untouched, which is the whole point of the call.
            if hasattr(self, 'plot_type') and 'map' in self.plot_type.lower():
                self.set_axis_attributes('c', field, field_type)
            # For scatter/correlation plots, may need x and y axes
            elif hasattr(self, 'plot_type') and any(plot_type in self.plot_type.lower()
                                                   for plot_type in ['scatter', 'correlation']):
                # Set both x and y axis attributes if this is a 2D plot
                self.set_axis_attributes('x', field, field_type)
                self.set_axis_attributes('y', field, field_type)
            else:
                self.set_axis_attributes('c', field, field_type)

            log(f"Initialized axis values for {field_type}>{field}", "INFO")

        except Exception as e:
            log(f"Error initializing axis values for {field}: {e}", "ERROR")

    # ----------------------------------------------------------------------
    # Add central widget‑state registry
    # ----------------------------------------------------------------------
    # ❷ helper to update state + notify observers
    # def _set_widget_state(self, key: str, enabled: bool) -> None:
    #     """
    #     Record the desired enabled/disabled state of a UI control.
    #     An observer in the MainWindow should translate the event
    #     '<key>_enabled' → widget.setEnabled(enabled).
    #     """
    #     if self.widget_state.get(key) != enabled:
    #         self.widget_state[key] = enabled
    #         self.notify_observers(f"{key}_enabled", enabled)

    # -------------------------------------
    # Debugging fuctions
    # -------------------------------------
    def print_properties(self):
        for attr, value in vars(self).items():
            log(f"{attr}: {value}", prefix="DEBUG")