import re, os, copy, json
import hashlib
import uuid
from datetime import datetime
from typing import Optional, Union, Any, Dict, List
import numpy as np
from numpy.typing import NDArray
import pandas as pd
from src.data.ExtendedDF import AttributeDataFrame
from scipy.stats import yeojohnson
from scipy import ndimage
# from kneed import KneeLocator
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
import matplotlib.pyplot as plt
import lame_core.format as fmt
from src.data.SortAnalytes import sort_analytes
from src.data.polygon_mask import polygon_mask
from src.data.outliers import chauvenet_criterion, quantile_and_difference
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QMessageBox
from src.app.Status import StatusMessageManager
from src.control.Logger import LoggerConfig, auto_log_methods, log

# Column names that are whole-map instrument channels rather than an
# element concentration, and so are typed 'Special' (not 'Analyte') on load.
# 'TotalBeam' is the ion beam summed over every mass, exported alongside the
# per-isotope maps by Iolite/XMapTools-style pipelines -- see
# MapImporter.parse_filenames, which writes the column under this name.
SPECIAL_FIELD_NAMES = {'TotalBeam'}


def pixel_spacing(coord_range, n_unique, fallback=None):
    """Pixel pitch from a coordinate range and the number of distinct values.

    ``n`` evenly spaced pixels span ``n - 1`` gaps, not ``n``. Dividing by ``n``
    -- as this did until now -- understates the pitch by a factor of ``(n-1)/n``:
    a 91-line map 1800 um across reported 19.78 um instead of 20. That value feeds
    the scalebar, the map's aspect ratio, and the physical-to-index conversion in
    ``LamePlot.plot_map_mpl``, so every map was slightly off.

    A single distinct value spans no gaps at all and so says nothing about pitch;
    ``fallback`` is returned rather than dividing by zero.

    A module-level function, not a static method: ``SampleObj`` is wrapped by
    ``auto_log_methods``, which rebinds class attributes and would pass ``self``
    to it.
    """
    if coord_range is None or n_unique is None or n_unique < 2:
        return fallback
    return coord_range / (n_unique - 1)

#: Columns of `SampleObj.filter_df` (and of each filter-defined ROI's stored
#: definition).
FILTER_COLUMNS = ['use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent']


def _roi_to_dict(entry):
    """One `roi_stack` entry as JSON-ready data (see `_roi_from_dict`)."""
    filter_df = entry.get('filter_df')
    filters = None
    if filter_df is not None:
        filters = [
            {
                'use': bool(row['use']) if not isinstance(row['use'], str) else row['use'].strip().lower() == 'true',
                'field_type': row['field_type'], 'field': row['field'], 'norm': row['norm'],
                'min': float(row['min']), 'max': float(row['max']),
                'operator': row['operator'], 'persistent': bool(row['persistent']),
            }
            for _, row in filter_df.iterrows()
        ]
    polygons = entry.get('polygons')
    if polygons:
        polygons = [
            {'verts': [[float(x), float(y)] for x, y in p['verts']], 'in_out': p.get('in_out', 'in')}
            for p in polygons
        ]
    clusters = entry.get('clusters')
    return {
        'id': int(entry['id']),
        'name': entry['name'],
        'color': entry['color'],
        'source': entry.get('source'),
        'filter': filters,
        'polygons': polygons or None,
        'clusters': [int(c) for c in clusters] if clusters else None,
        'cluster_method': entry.get('cluster_method'),
    }


def _roi_from_dict(d):
    """Rebuild a `roi_stack` entry from `_roi_to_dict` output."""
    filters = d.get('filter')
    entry = {
        'id': int(d['id']),
        'name': d['name'],
        'color': d['color'],
        'filter_df': (
            pd.DataFrame(filters, columns=FILTER_COLUMNS) if filters is not None else None
        ),
        'source': d.get('source'),
    }
    if d.get('polygons'):
        entry['polygons'] = [
            {'verts': [tuple(v) for v in p['verts']], 'in_out': p.get('in_out', 'in')}
            for p in d['polygons']
        ]
    if d.get('clusters'):
        entry['clusters'] = [int(c) for c in d['clusters']]
        entry['cluster_method'] = d.get('cluster_method')
    return entry


@auto_log_methods(logger_key='Data')
class SampleObj(QObject):
    """Creates a base sample object to store and manipulate geochemical data in map form
    
    The sample object is initially constructed from the data within a *.lame.csv file and loaded into
    the ``raw_data`` dataframe.  The sample object also contains a number of properties in addition
    to the input data.  These include metadata that are linked to each column.  To make this link,
    the dataframe is initialized as an ``ExtendedDF.AttributeDataFrame``, which brings with it a
    number of methods to set, get and search the dataframe's metadata.

    Parameters
    ----------
    sample_id : str
        Sample identifier.
    file_path : str
        Path to data file for sample_id
    outlier_method : str
        Method used ot handle outliers in the dataset
    negative_method : str
        Method used to handle negative values in the dataset
    ref_chem : pandas.DataFrame
        Reference chemistry for normalizing data
    
    Methods
    -------
    reset_data :
        Reverts back to the original data

    add_columns :
        Add one or more columns to the sample object

    delete_column :
        Deletes a column and associated attributes from the AttributeDataFrame

    get_attribute_dict :
        Creates a dictionary from an attribute where the unique values of the attribute becomes the
        keys and the items are lists with the column names that match each attribute_name

    swap_xy : 
        Swaps data in a SampleObj

    _swap_xy :
        Swaps X and Y of a dataframe
    
    swap_resolution :
        Swaps DX and DY for a dataframe

    reset_crop :
        Reset the data to the new bounds.

    compute_ratio :
        Compute a ratio field from two analytes

    cluster_data :
        Clusters data for use with data preprocessing


    prep_data :
        Applies adjustments to data data prior to analyses and plotting

    k_optimal_clusters :
        Predicts the optimal number of clusters

    outlier_detection :
        Outlier detection with cluster-based correction for negatives and compositional constraints, using percentile-based shifting

    transform_array :
        Negative and zero handling with clustering for noise detection

    update_norm :
        Update the norm of the data

    get_map_data :
        Retrieves and processes the mapping data for the given sample and analytes

    get_processed_data :
        Gets the processed data for analysis

    get_vector :
        Creates a dictionary of values for plotting

    ref_chem : dict
        Reference chemistry. By default `None`.

    Attributes
    ----------
    update_crop_mask :
        Automatically update the crop_mask whenever crop bounds change.
    reset_crop : 
        Resets dataframe to original bounds.
    raw :
    filter_df : (pandas.DataFrame) -- stores filters for each sample
        | 'field_type' : (str) -- field type
        | 'field' : (str) -- name of field
        | 'norm' : (str) -- scale normalization function, ``linear`` or ``log``
        | 'min' : (float) -- minimum value for filtering
        | 'max' : (float) -- maximum value for filtering
        | 'operator' : (str) -- boolean operator for combining filters, ``and`` or ``or``
        | 'use' : (bool) -- ``True`` indicates the filter should be used to filter data
        | 'persistent' : (bool) -- ``True`` retains the filter when the sample is changed

        | 'crop' : () --
        | 'x_max' : () --
        | 'x_min' : () --
        | 'y_max' : () --
        | 'y_min' : () --
        | 'crop_x_max' : () --
        | 'crop_x_min' : () --
        | 'crop_y_max' : () --
        | 'crop_y_min' : () --
        | 'processed data': () --
        | 'raw_data': () -- 
        | 'cropped_raw_data': () --
            
        | 'crop' : () --
        | 'x_max' : () --
        | 'x_min' : () --
        | 'y_max' : () --
        | 'y_min' : () --
        | 'crop_x_max' : () --
        | 'crop_x_min' : () --
        | 'crop_y_max' : () --
        | 'crop_y_min' : () --
        | 'raw_data': () -- 
        | 'cropped_raw_data': () -- 
        | 'raw data' : (pandas.DataFrame) --
        | 'x_min' : (float) -- minimum x of full data
        | 'x_max' : (float) -- maximum x of full data
        | 'y_min' : (float) -- minimum y of full data
        | 'y_max' : (float) -- maximum y of full data
        | 'crop_x_min' : (float) -- minimum x of cropped data
        | 'crop_x_max' : (float) -- maximum x of cropped data
        | 'crop_x_min' : (float) -- minimum y of cropped data
        | 'crop_x_max' : (float) -- maximum y of cropped data
        | 'norm' : () --
        | 'analysis data' : (pandas.DataFrame) --
        | 'cropped_raw_data' : (pandas.DataFrame) --

    'processed' : (pandas.DataFrame) --
    'crop_mask' : (MaskObj) -- mask created from cropped axes.
    'filter_mask' : (MaskObj) -- mask created by a combination of filters.  Filters are displayed for the user in ``tableWidgetFilters``.
    'polygon_mask' : (MaskObj) -- mask created from selected polygons.
    'cluster_mask' : (MaskObj) -- mask created from selected or inverse selected cluster groups.  Once this mask is set, it cannot be reset unless it is turned off, clustering is recomputed, and selected clusters are used to produce a new mask.
    'mask' : () -- combined mask, derived from filter_mask & 'polygon_mask' & 'crop_mask'

    Signals
    -------
    mapAnnotationsChanged : ()
        Emitted whenever the sample's map-annotation layer changes --
        added, edited, hidden or removed.
    pixelDimensionChanged : (str, float)
        Emitted when the pixel dimension (dx or dy) is changed.
    imageResolutionChanged : (str, int)
        Emitted when the image resolution (nx or ny) is changed.
    dataQuantileChanged : (str, float)
        Emitted when the data quantile (min or max) is changed.
    dataDiffQuantileChanged : (str, float)
        Emitted when the data difference quantile (min or max) is changed.
    applyOutlierAllChanged : (bool)
        Emitted when the apply outlier to all flag is changed.
    outlierMethodChanged : (str)
        Emitted when the outlier method is changed.
    negativeMethodChanged : (str)
        Emitted when the negative method is changed.
    autoscaleStateChanged : (bool)
        Emitted when the autoscale state is changed.
    currentFieldUpdated : (str)
        Emitted when the current field is updated.
    """
    # One signal for the whole layer rather than add/update/remove/visibility:
    # every consumer (the canvas redraw, the annotations table) rebuilds from
    # `map_annotations` anyway, and a single notification cannot leave them
    # disagreeing about which change they each saw.
    mapAnnotationsChanged = pyqtSignal()

    pixelDimensionChanged = pyqtSignal(str, float)  # axis, new_value
    imageResolutionChanged = pyqtSignal(str, int)  # axis, new_value
    dataQuantileChanged = pyqtSignal(str, float)  # bound, new_value
    dataDiffQuantileChanged = pyqtSignal(str, float)  # bound, new_value

    applyOutlierAllChanged = pyqtSignal(bool)  # new state
    outlierMethodChanged = pyqtSignal(str)  # new method
    negativeMethodChanged = pyqtSignal(str)  # new method
    autoscaleStateChanged = pyqtSignal(bool)  # new value

    currentFieldUpdated = pyqtSignal(str)  # new field
    

    def __init__(self, sample_id, file_path, outlier_method, negative_method, smoothing_method=None, ui=None):
        # Initialize both parent classes
        super().__init__()

        self.ui = ui

        self.logger_key = 'Data'
        
        # Plot annotations storage
        # Map annotations are a layer of the *sample*, like masks, polygons
        # and ROIs -- not a property of one plot. Every map of a sample is
        # drawn in the same stage coordinates (µm), so a label or a distance
        # placed at (x, y) means the same thing on all of them, and a
        # measurement across a grain is a fact about the sample rather than
        # about whichever element happened to be displayed. Individual
        # entries are switched off in the annotations table when a
        # particular map should not carry them.
        self.map_annotations = []  # list[annotation record]; see add_map_annotation

        # Annotations on plots that have their own axes -- scatter,
        # histogram, ternary -- cannot be shared: a point placed at a pair
        # of concentrations has no position on a map, or on a different
        # pair. They are kept per plot, keyed by `PlotRegistry.plot_key`.
        self.plot_annotations = {}  # {plot_key: list[annotation record]}

        self.sample_id = sample_id
        self.file_path = file_path

        # sample-level acquisition metadata (spot size, sweep time, etc.), loaded
        # from the sibling <sample_id>.lmdf.json file in reset_data(), if present
        self.metadata = {}
        # per-file/analyte records from the same file, for the future per-analyte-units feature
        self.analyte_metadata = []

        self._outlier_method = outlier_method
        
        self._negative_method = negative_method
        self._smoothing_method = smoothing_method
        self._updating = False
        
        # Default ref_chem for base class - empty Series, subclasses can override
        self._ref_chem = pd.Series(dtype=float)

        # cache of analyte correlation matrices, keyed by method ('pearson', 'spearman');
        # cleared whenever prep_data() runs since that's the only place analyte values change
        self._correlation_cache = {}

        # Percentiles, in the 0-100 units np.nanpercentile takes -- these are
        # passed straight to it by prep_data's outlier clipping. They were
        # 0.005/0.995, i.e. the same numbers expressed as fractions, which is
        # a factor of 100 out: clipping at "the 0.995th percentile" pinned the
        # top 99% of a column to a single value. Analytes escaped it because
        # reset_data assigns them these same percentile values explicitly;
        # everything created through add_columns -- ratios, calculated fields,
        # PCA and cluster scores, stoichiometry outputs -- took the defaults
        # and was silently flattened the next time prep_data ran.
        self._default_lower_bound = 0.05
        self._default_upper_bound = 99.5

        self._default_difference_lower_bound = 0.05
        self._default_difference_upper_bound = 99

        self._data_min_quantile = 0.005
        self._data_max_quantile = 0.005
        self._data_min_diff_quantile = 0.005
        self._data_max_diff_quantile = 0.005

        self._nx = 0
        self._ny = 0
        self._dx = 0
        self._dy = 0

        self._auto_scale_flag = True

        # filter dataframe
        self.filter_df = pd.DataFrame(columns=[
            'use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent'
        ])

        # will be AttributeDataFrame once data is loaded into them
        self.raw: AttributeDataFrame = AttributeDataFrame()
        self.processed: AttributeDataFrame = AttributeDataFrame()

        self._outlier_method_options = [
            'none',
            'quantile criteria',
            'quantile and distance criteria',
            'Chauvenet criterion',
            'log(n>x) inflection'
        ]

        # matrix order set by x-y sorting, which changes when swapping axes
        self.is_swapped = False

        # data types stored in AttributeDataFrames.column_attributes['data_type']
        self._default_data_types = [
            'Analyte',
            'Ratio',
            'Calculated',
            'Special',
            'PCA score',
            'Cluster',
            'Cluster score',
            'Diffusion model',
            'ROI',
            'Stoichiometry'
        ]
        self._valid_data_types = self._default_data_types

        self.order = 'F'

        #self._default_scale_options = ['linear', 'log', 'inv_logit', 'symlog']
        self._default_scale_options = {'standard':['linear', 'log', 'inv_logit', 'symlog'],
                                       'linear':['linear'],
                                       'discrete':['discrete']}

        self.order = 'F'

    # --------------------------------------
    # Define properties and setter functions
    # --------------------------------------
    # note properties are based on the cropped X and Y values
    @property
    def x(self):
        """numpy.ndarray : Value of x-coordinate associated with map data"""
        return self._x

    @x.setter
    def x(self, new_x):
        if not self._updating:
            self._updating = True
            self._x = new_x
            self._nx = new_x.nunique()
            self._dx = pixel_spacing(self.x_range, self._nx, self._dx)
            self._updating = False

    # Define the y property
    @property
    def y(self):
        """numpy.ndarray : Value of y-coordinate associated with map data"""
        return self._y

    @y.setter
    def y(self, new_y):
        if not self._updating:
            self._updating = True
            self._y = new_y
            self._ny = new_y.nunique()
            self._dy = pixel_spacing(self.y_range, self._ny, self._dy)
            self._updating = False

    @property
    def dx(self):
        """float : Width of pixels in x-direction."""
        return self._dx

    @dx.setter
    def dx(self, new_dx):
        # _updating guards against re-entry; it must be cleared on every exit
        # (an early return used to leave it set, silently ignoring every later
        # change to the pixel size).
        if self._updating or new_dx == self._dx:
            return
        self._updating = True
        try:
            # Recalculates X for self.raw
            # (does not use self.processed because the x limits will otherwise be incorrect)
            X = self.raw['Xc']/self._dx
            self._dx = new_dx
            X_new = new_dx*X

            # Extract cropped region and update self.processed
            self._x = X_new[self.crop_mask]
            self.processed['Xc'] = self._x
        finally:
            self._updating = False

        self.pixelDimensionChanged.emit("x", self._dx)
        
    @property
    def dy(self):
        """float : Width of pixels in y-direction."""
        return self._dy

    @dy.setter
    def dy(self, new_dy):
        # _updating guards against re-entry; it must be cleared on every exit
        # (an early return used to leave it set, silently ignoring every later
        # change to the pixel size).
        if self._updating or new_dy == self._dy:
            return
        self._updating = True
        try:
            # Recalculates Y for self.raw
            # (does not use self.processed because the y limits will otherwise be incorrect)
            Y = self.raw['Yc']/self._dy
            self._dy = new_dy
            Y_new = new_dy*Y

            # Extract cropped region and update self.processed
            self._y = Y_new[self.crop_mask]
            self.processed['Yc'] = self._y
        finally:
            self._updating = False

        self.pixelDimensionChanged.emit("y", self._dy)
        
    @property
    def nx(self):
        return self._nx
    
    @nx.setter
    def nx(self, new_nx):
        if new_nx == self._nx:
            return

        self._nx = new_nx
        self.imageResolutionChanged.emit("x", self._ny)

    @property
    def ny(self):
        return self._ny
    
    @ny.setter
    def ny(self, new_ny):
        if new_ny == self._ny:
            return

        self._ny = new_ny
        self.imageResolutionChanged.emit("y", self._ny)

    # Cropped X-axis limits
    @property
    def xlim(self):
        """list : (float, float) Limits of pixels in x-direction."""
        return (self._x.min(), self._x.max()) if self._x is not None else (None, None)

    # Cropped Y-axis limits
    @property
    def ylim(self):
        """list : (float, float) Limits of pixels in y-direction."""
        return (self._y.min(), self._y.max()) if self._y is not None else (None, None)

    @property
    def x_range(self):
        """float : Range of pixels in x-direction."""
        return self._x.max() - self._x.min() if self._x is not None else None

    @property
    def y_range(self):
        """float : Range of pixels in y-direction."""
        return self._y.max() - self._y.min() if self._y is not None else None
    
    @property
    def aspect_ratio(self):
        """float : Aspect ratio of maps (dy / dx)."""
        if self._dx and self._dy:
            return self._dy / self._dx
        return None

    @property
    def array_size(self):
        """tuple : (int, int) Size of map in pixels"""
        return (self._y.nunique(), self._x.nunique())

    @property
    def apply_outlier_to_all(self):
        """bool : flag that indicates whether the outlier method should be applied to all analytes."""
        return self._apply_outlier_to_all
    
    @apply_outlier_to_all.setter
    def apply_outlier_to_all(self, state):
        if state == self._apply_outlier_to_all:
            return
    
        self._apply_outlier_to_all = state
        self.applyOutlierAllChanged.emit(state)

    @property
    def auto_scale_flag(self):
        return self._auto_scale_flag
    
    @auto_scale_flag.setter
    def auto_scale_flag(self, flag):
        if flag == self._auto_scale_flag:
            return
        self._auto_scale_flag = flag
        self.prep_data()
        self.autoscaleStateChanged.emit(flag)


    @property
    def outlier_method(self):
        """str : Method for predicting and clipping outliers."""        
        return self._outlier_method

    @outlier_method.setter
    def outlier_method(self, method):
        if method == self._outlier_method:
            return
        self._outlier_method = method
        self.prep_data()
        self.outlierMethodChanged.emit(method)

    @property
    def negative_method(self):
        """str : Method for negative handling."""        
        return self._negative_method
 
    @negative_method.setter
    def negative_method(self, method):
        if method == self._negative_method:
            return
        self._negative_method = method
        self.prep_data()
        self.negativeMethodChanged.emit(method)

    @property
    def data_min_quantile(self):
        """float : minimum quantile used for autoscaling."""
        return self._data_min_quantile
    
    @data_min_quantile.setter
    def data_min_quantile(self, value):
        if value == self._data_min_quantile:
            return
    
        self._data_min_quantile = value
        self.dataQuantileChanged.emit("min", value)

    @property
    def data_max_quantile(self):
        """float : maximum quantile used for autoscaling."""
        return self._data_max_quantile
    
    @data_max_quantile.setter
    def data_max_quantile(self, value):
        if value == self._data_max_quantile:
            return
    
        self._data_max_quantile = value
        self.dataQuantileChanged.emit("max", value)

    @property
    def data_min_diff_quantile(self):
        """float : minimum quantile for differences used for autoscaling."""
        return self._data_min_diff_quantile
    
    @data_min_diff_quantile.setter
    def data_min_diff_quantile(self, value):
        if value == self._data_min_diff_quantile:
            return
    
        self._data_min_diff_quantile = value
        self.dataDiffQuantileChanged.emit("min", value)

    @property
    def data_max_diff_quantile(self):
        """float : maximum quantile for differences used for autoscaling."""
        return self._data_max_diff_quantile
    
    @data_max_diff_quantile.setter
    def data_max_diff_quantile(self, value):
        if value == self._data_max_diff_quantile:
            return
    
        self._data_max_diff_quantile = value
        self.dataDiffQuantileChanged.emit("max", value)

    @property
    def crop_mask(self):
        """numpy.ndarray: Boolean mask used to crop the raw data. True values will be used."""
        return self._crop_mask
    
    @crop_mask.setter
    def crop_mask(self, new_mask):
        self._crop_mask = np.asarray(new_mask, dtype=bool)

    @property
    def n_pixels(self):
        """int : Number of displayed pixels — the length every per-pixel mask has.

        ``raw``'s length unless the sample is cropped, in which case
        ``processed``'s. Keyed on ``crop`` rather than just preferring
        ``processed`` because of ordering during ``reset_data``: it clears
        ``crop`` and rebuilds the masks at ``raw`` length while ``processed``
        still holds the previous, cropped frame, and reading ``processed`` there
        would size the combined mask to the map being thrown away.
        """
        if not getattr(self, 'crop', False):
            return len(self.raw)
        processed = getattr(self, 'processed', None)
        if processed is not None and len(processed):
            return len(processed)
        return len(self.raw)

    def _apply_crop_mask(self, df):
        """Returns ``df`` reduced to ``crop_mask``, still an AttributeDataFrame.

        Plain pandas indexing drops the subclass (and with it every column
        attribute: data_type, units, bounds), so the attributes are carried over
        explicitly when that happens.
        """
        cropped = df[self._crop_mask].reset_index(drop=True)
        if not isinstance(cropped, AttributeDataFrame):
            attributes = df.column_attributes
            cropped = AttributeDataFrame(cropped)
            cropped.column_attributes = copy.deepcopy(attributes)
        return cropped

    def apply_crop(self, xlim, ylim):
        """Restricts the sample to a rectangle of the map, in data coordinates.

        Cropping sets the extent of the map used for every subsequent analysis.
        ``raw`` is deliberately left whole -- it is what `reset_crop` restores from
        -- so the crop lives in ``crop_mask``, a raw-length boolean that `prep_data`
        applies each time it rebuilds ``processed``. Without that the next
        ``prep_data`` (any change of negative handling or autoscaling triggers one)
        would quietly restore the full map.

        Parameters
        ----------
        xlim, ylim : tuple of float
            ``(min, max)`` bounds in the same coordinates as ``Xc``/``Yc`` -- i.e.
            what a map plot's axes report, not pixel indices. Order doesn't matter.

        Returns
        -------
        bool
            ``True`` if the crop was applied, ``False`` if it would have kept no
            pixels at all (in which case nothing is changed).
        """
        x0, x1 = sorted((float(xlim[0]), float(xlim[1])))
        y0, y1 = sorted((float(ylim[0]), float(ylim[1])))

        mask = (
            (self.raw['Xc'] >= x0) & (self.raw['Xc'] <= x1) &
            (self.raw['Yc'] >= y0) & (self.raw['Yc'] <= y1)
        ).to_numpy(dtype=bool)

        if not mask.any():
            return False

        self._crop_mask = mask
        self.crop = True

        # The per-pixel masks are sized to self.processed, which is about to
        # shrink, so resize them before anything can read them at the old length
        # -- prep_data re-evaluates ROIs partway through. Resetting rather than
        # subsetting matches what the reset dialog promises ("...and reset
        # filters"): prep_data is rebuilding processed from raw anyway, so the
        # computed fields those filters referred to are going too.
        kept = int(mask.sum())
        self.filter_mask = np.ones(kept, dtype=bool)
        self.polygon_mask = np.ones(kept, dtype=bool)
        self.cluster_mask = np.ones(kept, dtype=bool)
        self.roi_selection_mask = np.ones(kept, dtype=bool)

        # Rebuilds processed from raw, applying crop_mask as it goes.
        self.prep_data()

        # xlim/ylim/x_range/nx and friends are all derived from these.
        self.x = self.processed['Xc']
        self.y = self.processed['Yc']

        self.recompute_mask()
        return True

    def scale_options(self, plot_type: str|None=None, ax: str|None=None, field_type: str|None=None, field: str|None=None) -> list:
        """Options for scaling the data.

        Parameters
        ----------
        plot_type : str, optional
            Type of plot, by default None
        ax : str, optional
            Axis being plotted, by default None
        field_type : str, optional
            Type of field being plotted, by default None
        field : str, optional
            Name of field being plotted, by default None

        Returns
        -------
        list :
            List of valid scaling options for the data.
        """
        scale_options = {
            'standard':['linear', 'log', 'inv_logit', 'symlog'],
            'linear':['linear'],
            'discrete':['discrete'],
        }
        if plot_type is not None:
            if plot_type == 'correlation':
                return scale_options['linear']
            if plot_type == 'histogram' and ax == 'y':
                return scale_options['linear']

        if field_type is not None and field is not None:
            if field_type.lower() in ['cluster'] and field.lower() in ['k-means', 'fuzzy-c means']:
                return scale_options['discrete']
        return scale_options['standard']

    @property
    def valid_data_types(self):
        """list : data types possible for in processed data."""
        return self._valid_data_types

    @valid_data_types.setter
    def valid_data_types(self, new_list):
        if set(new_list).issubset(self._default_data_types):
            self._valid_data_types = new_list
        else:
            raise ValueError("List (new_list) is not a subset of self._default_data_types.")
    
    @property
    def ref_chem(self):
        """pd.Series : Reference chemistry data for normalization. Base class returns empty Series."""
        return self._ref_chem
    
    @ref_chem.setter 
    def ref_chem(self, value):
        """Set reference chemistry. Base class stores but doesn't validate."""
        if value is not None:
            self._ref_chem = value
        else:
            self._ref_chem = pd.Series(dtype=float)

    @property
    def current_field(self):
        """str : """
        return self._current_field
    
    @current_field.setter
    def current_field(self, new_field):
        if new_field == self._current_field:
            return

        self._current_field = new_field
        if not hasattr(self,"processed"):
            return

        if new_field is None:
            # if new_field is None, use first analyte field
            field = self.processed.match_attribute('data_type','Analyte')[0]

            self.negative_method = self.processed.get_attribute(field, 'negative_method')
            self.outlier_method = self.processed.get_attribute(field, 'outlier_method')
            self.smoothing_method = self.processed.get_attribute(field, 'smoothing_method')
            self.data_min_quantile = self.processed.get_attribute(field,'lower_bound')
            self.data_max_quantile = self.processed.get_attribute(field,'upper_bound')
            self.data_min_diff_quantile = self.processed.get_attribute(field,'diff_lower_bound')
            self.data_max_diff_quantile = self.processed.get_attribute(field,'diff_upper_bound')
        else:
            # use new_field
            self.negative_method = self.processed.get_attribute(new_field, 'negative_method')
            self.outlier_method = self.processed.get_attribute(new_field, 'outlier_method')
            self.smoothing_method = self.processed.get_attribute(new_field, 'smoothing_method')
            self.data_min_quantile = self.processed.get_attribute(new_field,'lower_bound')
            self.data_max_quantile = self.processed.get_attribute(new_field,'upper_bound')
            self.data_min_diff_quantile = self.processed.get_attribute(new_field,'diff_lower_bound')
            self.data_max_diff_quantile = self.processed.get_attribute(new_field,'diff_upper_bound')

        self.currentFieldUpdated.emit(self._current_field)

    # validation functions
    def _is_valid_oulier_method(self, text):
        """Validates if a the method is a valid string.

        Valid outlier methods include: `'none'`, `'quantile criteria'`, 
        `'quantile and distance criteria'`, `'chauvenet criterion'`, `'log(n>x) inflection'`.

        
        Parameters
        ----------
        text : str
            Ensures the method is a valid oulier method.
        """
        return isinstance(text, str) and text.lower() in self._outlier_method_options

    def reset_data(self):
        """Reverts back to the original data.

        What is reset?

        What is not reset?
        """        
        # load sibling acquisition-metadata file, if present -- older samples (or data
        # types that don't populate it yet) simply leave self.metadata/analyte_metadata
        # at their __init__ defaults ({} / [])
        metadata_path = self.file_path.replace('.lame.', '.lmdf.').replace('.csv', '.json')
        if os.path.exists(metadata_path):
            try:
                with open(metadata_path, 'r') as f:
                    lmdf = json.load(f)
                self.metadata = {
                    'Data type': lmdf.get('data_type'),
                    'Method': lmdf.get('method'),
                    **lmdf.get('metadata', {}),
                }
                self.analyte_metadata = lmdf.get('analytes', [])
            except Exception as e:
                log(f"Could not load metadata file '{os.path.basename(metadata_path)}': {e}", prefix="Data")

        sample_df = pd.read_csv(self.file_path, engine='c')
        sample_df = sample_df.loc[:, ~sample_df.columns.str.contains('^Unnamed')]  # Remove unnamed columns

        # pandas mangles duplicate CSV header names by appending '.1', '.2', etc.
        # (the source file had the same column title twice, e.g. an export bug
        # upstream). Downstream analyte/ratio-name parsing assumes clean names
        # and breaks on the mangled suffix, so drop those duplicates here.
        dupe_pattern = re.compile(r'^(.*)\.\d+$')
        mangled = [col for col in sample_df.columns
                   if (m := dupe_pattern.match(col)) and m.group(1) in sample_df.columns]
        if mangled:
            log(f"'{os.path.basename(self.file_path)}' has duplicate column(s), dropping: {mangled}",
                prefix="Data")
            sample_df = sample_df.drop(columns=mangled)

        # Older .lame files use 'X'/'Y'; current schema uses 'Xc'/'Yc' — normalise on load
        if 'Xc' not in sample_df.columns and 'X' in sample_df.columns:
            sample_df = sample_df.rename(columns={'X': 'Xc', 'Y': 'Yc'})

        # One dtype for the whole frame. Which columns arrive as int64 is an
        # accident of formatting, not of meaning: a CPS channel whose float32
        # values sit near 1e9 is written out with no decimal point and reads
        # back as int64, while the identical channel on a smaller map reads as
        # float64. A mixed-dtype frame then breaks anything that moves columns
        # or writes into them (see ExtendedDF.sort_columns), so normalise once
        # here rather than defending against it downstream. Non-numeric
        # columns are left alone -- coercing them would silently turn real
        # content into NaN.
        numeric_cols = sample_df.columns[
            [pd.api.types.is_numeric_dtype(sample_df[c]) for c in sample_df.columns]
        ]
        sample_df[numeric_cols] = sample_df[numeric_cols].astype('float64')
        non_numeric = [c for c in sample_df.columns if c not in set(numeric_cols)]
        if non_numeric:
            # Warning, not Data: the Data prefix is suppressed unless the logger dock
            # happens to be open, and this is the one thing the user needs told. A
            # single stray text cell -- an 'n/a', or an instrument footer row that a
            # converter swept into a column -- is enough to make the column
            # non-numeric, and it is otherwise invisible in the file.
            log(f"'{os.path.basename(self.file_path)}' has non-numeric column(s), "
                f"left as-is and excluded from analysis: {non_numeric}", prefix="Warning")

        # determine column data types
        # initialize all as 'Analyte'
        data_type = ['Analyte']*sample_df.shape[1]

        # identify coordinate columns
        data_type[sample_df.columns.get_loc('Xc')] = 'coordinate'
        data_type[sample_df.columns.get_loc('Yc')] = 'coordinate'

        # identify and ratio columns
        ratio_pattern = re.compile(r'([A-Za-z]+[0-9]*) / ([A-Za-z]+[0-9]*)')

        # List to store column names that match the ratio pattern
        ratio_columns = [col for col in sample_df.columns if ratio_pattern.match(col)]

        # Update the data_type list for ratio columns by finding their index positions
        for col in ratio_columns:
            col_index = sample_df.columns.get_loc(col)
            data_type[col_index] = 'Ratio'

        # Whole-map instrument channels that aren't a concentration. Typed
        # from the column name for the same reason ratios are: the sidecar
        # .lmdf.json carries an equivalent 'Field Type', but only for samples
        # imported since it was added, and only the name survives into the
        # .lame.csv itself. Left as 'Analyte' (the default above) these join
        # every analyte list and get treated as an element by anything that
        # sweeps all analytes -- normalization, PCA, clustering.
        for col in sample_df.columns:
            if col in SPECIAL_FIELD_NAMES:
                data_type[sample_df.columns.get_loc(col)] = 'Special'

        # Columns we couldn't make numeric above. Typed 'Special' (so use=False) for
        # the same reason, but defensively rather than by name: as 'Analyte' they
        # reach cluster_data(), where np.isfinite() over an object array raises and
        # takes the whole sample load down before anything is drawn -- with no dialog
        # on the menu path. Keeping the column but out of the analyte maths preserves
        # the deliberate choice above not to coerce it.
        for col in non_numeric:
            data_type[sample_df.columns.get_loc(col)] = 'Special'

        # use an ExtendedDF.AttributeDataFrame to add attributes to the columns
        # may includes analytes, ratios, and special data
        self.raw = AttributeDataFrame(data=sample_df)
        self.raw.set_attribute(list(self.raw.columns), 'data_type', data_type)

        self.x = self._orig_x = self.raw['Xc']
        self.y = self._orig_y = self.raw['Yc']
        self._orig_dx = self.dx
        self._orig_dy = self.dy

        # initialize X and Y axes bounds for plotting and cropping, initially the entire map
        self._xlim = [self.raw['Xc'].min(), self.raw['Xc'].max()]
        self._ylim = [self.raw['Yc'].min(), self.raw['Yc'].max()]

        # initialize crop flag to false
        self.crop = False

        # Remove the ratio columns from the raw_data and store the rest
        #non_ratio_columns = [col for col in sample_df.columns if col not in ratio_columns]
        #self.raw = sample_df[non_ratio_columns]

        # set mask of size of analyte array
        self._crop_mask = np.ones_like(self.raw['Xc'].values, dtype=bool)
        self.filter_mask = np.ones_like(self.raw['Xc'].values, dtype=bool)
        self.polygon_mask = np.ones_like(self.raw['Xc'].values, dtype=bool)
        self.cluster_mask = np.ones_like(self.raw['Xc'].values, dtype=bool)
        self.roi_selection_mask = np.ones_like(self.raw['Xc'].values, dtype=bool)

        # Whether each mask component actually restricts self.mask -- driven
        # by the toolbar's PolygonMask/ClusterMask/ROIMask toggle actions
        # (see MainWindow.toggle_polygon_mask/toggle_cluster_mask/
        # toggle_roi_mask). Default True (all components active) matches
        # this class's own long-standing default of an unrestricted,
        # all-True mask array for each component, so a freshly loaded
        # sample behaves exactly as before these toggles did anything.
        # ROI absorbs the old standalone "filter toggle" (an ROI's
        # definition IS a filter definition -- see `add_roi`), so
        # roi_mask_enabled gates both filter_mask and roi_selection_mask
        # together rather than filter_mask having its own toggle.
        self.polygon_mask_enabled = True
        self.cluster_mask_enabled = True
        self.roi_mask_enabled = True

        self.recompute_mask()

        # Fingerprint of the pixels and fields each multivariate analysis was
        # last *fitted* on, keyed by analysis ('cluster', 'dim_red'). Written
        # by the analysis itself (see Clustering.compute_clusters,
        # DimensionalReduction.compute_pca) and compared against the current
        # population by `analysis_mask_changed` / `analysis_fields_changed`,
        # which is how the UI knows a result no longer describes the region
        # now displayed.
        self._analysis_populations = {}

        # Regions of interest: an ordered stack of named, colored, filter-defined
        # groups (see `add_roi`). Each entry remembers the filter definition that
        # created it (not just a frozen pixel mask), so it can be recalled for
        # editing and re-evaluated later. Stack order is priority order -- later
        # (higher-index) entries win overlapping pixels when `processed['ROI']`
        # is (re)built by `recompute_roi_assignments`.
        self.roi_stack = []
        self.selected_rois = []

        # This sample's cluster groups (names/colors/links per cluster id),
        # ``{method: {'entries': {id: {...}}, 'selected_clusters': [...]}}``.
        # ``AppData.cluster_dict`` is app-wide and shows whichever sample is
        # current; this is where a sample keeps its own while another sample
        # is shown, and what a project saves (see
        # ``AppData.stash_cluster_entries``/``restore_cluster_entries``).
        self.cluster_entries = {}

        self.dim_red_results = {}
        self.cluster_results = {}
        self.silhouette_scores = {}


        # autoscale and negative handling
        self.reset_data_handling()

    def reset_data_handling(self):
        """Resets processed data back to raw before performing autoscaling.
        
        Any computed fields will be removed."""
        coordinate_columns = self.raw.match_attribute(attribute='data_type',value='coordinate')
        self.raw.set_attribute(coordinate_columns, 'units', None)
        self.raw.set_attribute(coordinate_columns, 'use', False)

        analyte_columns = self.raw.match_attribute(attribute='data_type',value='Analyte')
        self.raw.set_attribute(analyte_columns, 'units', None)
        self.raw.set_attribute(analyte_columns, 'use', True)
        self.raw.set_attribute(analyte_columns, 'use_normalized', False)
        # quantile bounds
        self.raw.set_attribute(analyte_columns, 'lower_bound', 0.05)
        self.raw.set_attribute(analyte_columns, 'upper_bound', 99.5)
        # quantile bounds for differences
        self.raw.set_attribute(analyte_columns, 'diff_lower_bound', 0.05)
        self.raw.set_attribute(analyte_columns, 'diff_upper_bound', 99)
        # linear/log scale
        self.raw.set_attribute(analyte_columns, 'norm', 'linear')
        self.raw.set_attribute(analyte_columns, 'auto_scale', True)

        analyte_columns = self.raw.match_attribute(attribute='data_type',value='Ratio')
        self.raw.set_attribute(analyte_columns, 'units', None)
        self.raw.set_attribute(analyte_columns, 'use', True)
        self.raw.set_attribute(analyte_columns, 'use_normalized', False)
        # quantile bounds
        self.raw.set_attribute(analyte_columns, 'lower_bound', self._default_lower_bound)
        self.raw.set_attribute(analyte_columns, 'upper_bound', self._default_upper_bound)
        # quantile bounds for differences
        self.raw.set_attribute(analyte_columns, 'diff_lower_bound', self._default_difference_lower_bound)
        self.raw.set_attribute(analyte_columns, 'diff_upper_bound', self._default_difference_upper_bound)
        # linear/log scale
        self.raw.set_attribute(analyte_columns, 'norm', 'linear')
        self.raw.set_attribute(analyte_columns, 'auto_scale', True)

        # Whole-map instrument channels (TotalBeam -- see SPECIAL_FIELD_NAMES).
        # prep_data() below reads lower_bound/upper_bound off *every*
        # non-coordinate column, so these need the same bounds as an analyte
        # or np.nanpercentile is handed None and raises. 'use' is False,
        # matching add_columns()' treatment of every other non-analyte column
        # (PCA scores, cluster scores, computed fields): still viewable and
        # plottable, but not an input to analyses -- which matters here, since
        # TotalBeam is the sum of the isotope channels and so is exactly
        # collinear with them.
        special_columns = self.raw.match_attribute(attribute='data_type', value='Special')
        self.raw.set_attribute(special_columns, 'units', None)
        self.raw.set_attribute(special_columns, 'use', False)
        self.raw.set_attribute(special_columns, 'use_normalized', False)
        # quantile bounds
        self.raw.set_attribute(special_columns, 'lower_bound', self._default_lower_bound)
        self.raw.set_attribute(special_columns, 'upper_bound', self._default_upper_bound)
        # quantile bounds for differences
        self.raw.set_attribute(special_columns, 'diff_lower_bound', self._default_difference_lower_bound)
        self.raw.set_attribute(special_columns, 'diff_upper_bound', self._default_difference_upper_bound)
        # linear/log scale
        self.raw.set_attribute(special_columns, 'norm', 'linear')
        self.raw.set_attribute(special_columns, 'auto_scale', True)

        # cluster data
        # This determines the optimal number of clusters and creates cluster indicies that are used for preprocessing.
        # This should only need to be run once on the initial raw data, unless the set of used analytes changes.

        self.cluster_data()

        self.prep_data()
    
    # def update_crop_mask(self):
    #     """Automatically update the crop_mask whenever crop bounds change."""
    #     for analysis_type, df in self.computed_data.items():
    #         if isinstance(df, pd.DataFrame):
    #             df = df[self.crop_mask].reset_index(drop=True)
    #     self.prep_data()

    def reset_resolution(self):
        """Resets dx and dy to initial values."""        
        self.dx = self._orig_dx
        self.dy = self._orig_dy

    def swap_xy(self):
        """Swaps data in a SampleObj."""        
        self.is_swapped = not self.is_swapped

        if self.is_swapped:
            self.order = 'C'
        else:
            self.order = 'F'

        self._swap_xy(self.raw)
        self._swap_xy(self.processed)

        self.x = self.raw['Xc']
        self.y = self.raw['Yc']

        # swap orientation of original dx and dy to be consistent with X and Y
        self._orig_dx, self._orig_dy = self._orig_dy, self._orig_dx

    def _swap_xy(self, df):
        """Swaps X and Y of a dataframe

        Swaps coordinates for all maps in sample dataframe.

        Parameters
        ----------
        df : pandas.DataFrame
            data frame to swap X and Y coordinates
        """
        xtemp = df['Yc']
        df['Yc'] = df['Xc']
        df['Xc'] = xtemp

        df = df.sort_values(['Yc','Xc'])

    def update_resolution(self, axis, value):
        """Updates DX and DY for a dataframe

        Recalculates X and Y for a dataframe when the user changes the value of
        pixel dimensions Dx or Dy

        Parameter
        ---------
        axis : str
            Indicates axis to update resolution, 'x' or 'y'.
        value: float
            Holds the new value that is used to update.
        """
        # update resolution based on user change
        if axis == 'x':
            self.dx = value
            dx = self.dx
        elif axis == 'y':
            self.dy = value
            dy = self.dy

    def swap_resolution(self):
        """Swaps DX and DY for a dataframe, updates X and Y

        Recalculates X and Y for a dataframe
        """  
        X = round(self.raw['Xc']/self.dx)
        Y = round(self.raw['Yc']/self.dy)

        Xp = round(self.processed['Xc']/self.dx)
        Yp = round(self.processed['Yc']/self.dy)

        dx = self.dx
        self.dx = self.dy
        self.dy = dx

        self.raw['Xc'] = self.dx*X
        self.raw['Yc'] = self.dy*Y

        self.processed['Xc'] = self.dx*Xp
        self.processed['Yc'] = self.dy*Yp

    def reset_crop(self):
        """Reset the data to the original bounds.

        Reseting the data to the original bounds results in deleting progress on analyses,
        computations, etc.
        """
        # bring up dialog asking if user wishes to proceed
        if not self.confirm_reset():
            return

        # Need to update to keep computed columns?
        self.reset_data()

    def compute_ratio(self, analyte_1, analyte_2):
        """Compute a ratio field from two analytes.

        Ratios are computed on the processed data, after negative handling, but before autoscaling.

        Parameters
        ----------
        analyte_1 : str
            Analyte field to be used as numerator of ratio.
        analyte_2 : str
            Analyte field to be used as denominator of ratio.
        """
        # Create a mask where both analytes are positive
        mask = (self.processed[analyte_1] > 0) & (self.processed[analyte_2] > 0)

        # Calculate the ratio and set invalid values to NaN
        ratio_array = np.where(mask, self.processed[analyte_1] / self.processed[analyte_2], np.nan)

        # Generate the ratio column name
        ratio_name = f'{analyte_1} / {analyte_2}'

        self.add_columns('Ratio',ratio_name,ratio_array)
        self.processed.set_attribute(ratio_name, 'use', True)
        self.processed.set_attribute(ratio_name, 'use_normalized', False)

    def get_correlation_matrix(self, method='pearson'):
        """Correlation matrix between analyte columns, cached per method.

        Computing the correlation matrix (especially with ``'spearman'``, which ranks
        every column) is expensive, so the result is cached and reused until ``prep_data``
        next runs and invalidates the cache.

        Parameters
        ----------
        method : str
            Correlation method, ``'pearson'`` or ``'spearman'``. Defaults to ``'pearson'``.

        Returns
        -------
        pandas.DataFrame
            Correlation matrix indexed and labeled by analyte name.
        """
        method = method.lower()
        if method not in self._correlation_cache:
            analyte_columns = self.processed.match_attribute('data_type', 'Analyte')
            self._correlation_cache[method] = self.processed[analyte_columns].corr(method=method)
        return self._correlation_cache[method]

    # ------------------------------------------
    # Dialogs
    # ------------------------------------------
    def confirm_reset(self):
        """A simple dialog that ensures the user wishes to reset data

        Returns
        -------
        bool
            ``True`` indicates user clicked ``Yes``, ``False`` for ``No``
        """        
        # QMessageBox.warning is a static convenience method: it builds, shows and
        # waits on the dialog itself, and hands back the button that was clicked.
        # Calling .exec() on that return value raises AttributeError, which is what
        # made "Full Map" -- the only way back from a crop -- do nothing at all.
        response = QMessageBox.warning(self.ui,
            "Confirm Reset",
            "Resetting to the full map will delete all analyses, computed fields, and reset filters.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        # Check the user's response
        if response == QMessageBox.StandardButton.No:
            return False  # User chose not to proceed
        return True  # User chose to proceed

    # ------------------------------------------
    # Methods related to the AttributeDataFrames
    # ------------------------------------------
    # note properties are based on the cropped X and Y values
    def add_columns(self, data_type, column_names, array, mask=None, merge=False):
        """
        Add one or more columns to the sample object.

        Adds one or more columns to `SampleObj.processed`. If a mask is provided,
        the data is placed in the correct rows based on the mask.

        Parameters
        ----------
        data_type : str
            The type of data stored in the columns.
        column_names : str or list of str
            The name or names of the columns to add. If a column already exists, it will be overwritten.
        array : numpy.ndarray
            A 1D array (for single column) or 2D array (for multiple columns). The data to be added.
        mask : numpy.ndarray, optional
            A boolean mask that indicates which rows in the original data should be filled. If not provided,
            the length of `array` must match the height of `processed data`.
        merge : bool, optional
            If True and a column already exists, rows outside ``mask`` keep their
            current values instead of being reset to NaN -- for tools that
            deliberately recompute only a subset of rows across repeated calls
            (e.g. a calculation scoped to one ROI/cluster at a time) and need
            each scoped run's results to coexist rather than overwrite each
            other. Ignored when ``mask`` is None or the column is new.

        Returns
        -------
        dict or str
            Returns a message if a column is overwritten, or a dictionary with column names as keys
            and "overwritten" or "added" as values if multiple columns are added.

        Raises
        ------
        ValueError
            Valid types are given in `SampleObj._valid_data_types`.
        ValueError
            The number of columns in the array must match the length of `column_names` (if multiple columns are being added).
        ValueError
            The length of array must match the height of `processed data` if no mask is provided.
        ValueError
            If a mask is provided, its length must match the height of `processed data`, and the number of `True` values
            in the mask must match the number of rows in `array`.
        """
        # Ensure column_names is a list, even if adding a single column
        if isinstance(column_names, str):
            column_names = [column_names]
            array = np.expand_dims(array, axis=1)  # Convert 1D array to 2D for consistency

        # Check data type
        if data_type not in self._valid_data_types:
            raise ValueError("The (data_type) provided is not valid. Valid types include: " + ", ".join([f"{dt}" for dt in self._valid_data_types]))

        # Check if number of columns in array matches column_names
        if len(column_names) != array.shape[1]:
            raise ValueError("The number of columns in (array) must match the number of (column_names).")

        # Check array length or mask
        if mask is None:
            # No mask, array length must match the height of processed data
            if len(array) != self.processed.shape[0]:
                raise ValueError("Length of (array) must be the same as the height of the data frame.")
        else:
            # Mask provided, check its validity
            if len(mask) != self.processed.shape[0]:
                raise ValueError("The length of (mask) must be the same as the number of rows in the data frame.")
            if array.shape[0] != mask.sum():
                raise ValueError("The number of rows in (array) must match the number of `True` values in the mask.")

        result = {}

        # Loop through each column
        for i, column_name in enumerate(column_names):
            # Check if the column already exists
            if column_name in self.processed.columns:
                result[column_name] = "overwritten"
            else:
                result[column_name] = "added"

            # Create the new column array
            if mask is None:
                # No mask: directly use the array for this column
                self.processed[column_name] = array[:, i]
            else:
                # Masked: fill a new column initialized with NaNs, then assign the masked rows.
                # With merge=True and an existing column, start from its current values instead
                # of NaN so rows outside this call's mask keep whatever a previous scoped call
                # already wrote there.
                if merge and column_name in self.processed.columns:
                    full_column = self.processed[column_name].to_numpy(dtype=float, copy=True)
                else:
                    full_column = np.full(self.processed.shape[0], np.nan)
                full_column[mask] = array[:, i]
                self.processed[column_name] = full_column

            # Set attributes for the newly added column
            self.processed.set_attribute(column_name, 'data_type', data_type)
            self.processed.set_attribute(column_name, 'units', None)
            self.processed.set_attribute(column_name, 'use', False)
            # Set quantile bounds
            self.processed.set_attribute(column_name, 'lower_bound', self._default_lower_bound)
            self.processed.set_attribute(column_name, 'upper_bound', self._default_upper_bound)
            # Set quantile bounds for differences
            self.processed.set_attribute(column_name, 'diff_lower_bound', self._default_difference_lower_bound)
            self.processed.set_attribute(column_name, 'diff_upper_bound', self._default_difference_upper_bound)

            self.processed.set_attribute(column_name,'label',self.create_label(column_name))

            # Set min and max unmasked values
            if mask is None:
                amin = np.min(self.processed[column_name])
                amax = np.max(self.processed[column_name])
            else:
                amin = np.min(self.processed[column_name][mask])
                amax = np.max(self.processed[column_name][mask])
            
            if column_name not in ['Xc','Yc']: # do not round 'X' and 'Y' so full extent of map is viewable
                amin = fmt.oround(amin, order=2, toward=0)
                amax = fmt.oround(amax, order=2, toward=1)
            self.processed.set_attribute(column_name,'plot_min',amin)
            self.processed.set_attribute(column_name,'plot_max',amax)

            # Set additional attributes
            self.processed.set_attribute(column_name, 'norm', 'linear')
            self.processed.set_attribute(column_name, 'negative_method', None)
            self.processed.set_attribute(column_name, 'outlier_method', None)
            self.processed.set_attribute(column_name, 'smoothing_method', None)
            self.processed.set_attribute(column_name, 'auto_scale', False)
            # add probability axis associated with histograms
            self.processed.set_attribute(column_name, 'p_min', None)
            self.processed.set_attribute(column_name, 'p_max', None)

        # Return a message if a single column was added, or the result dictionary for multiple columns
        if len(column_names) == 1:
            return result[column_names[0]]

        return result

    def cluster_percentages(self, method):
        """Computes, per cluster, what fraction of the map it occupies.

        Used by both ``cluster_table`` (``Masking.py``) and the Notes
        "cluster results" entry (``MainWindow.insert_info_note``), so both stay
        consistent with each other and with how ``add_columns`` actually wrote
        the labels (masked-out pixels are NaN, in-mask pixels are integer
        cluster ids stored as float).

        Parameters
        ----------
        method : str
            Clustering method name, and the column in ``self.processed`` holding
            per-pixel cluster labels (e.g. ``'k-means'``, ``'fuzzy c-means'``).

        Returns
        -------
        dict
            ``{cluster_id: {'pct_total': float, 'pct_filtered': float}}``, one
            entry per cluster id present in the labels (excluding the transient
            ``99`` "Mask" placeholder, if somehow still present). Percentages
            are 0-100. ``pct_total`` is relative to every pixel in the map;
            ``pct_filtered`` is relative to only the pixels passing ``self.mask``.
        """
        if method not in self.processed.columns:
            return {}

        labels = self.processed[method]
        total_n = len(labels)
        filtered_n = int(np.sum(self.mask))

        clusters = sorted(int(c) for c in labels.dropna().unique() if c != 99)

        masked_labels = labels[self.mask]
        result = {}
        for c in clusters:
            total_count = int((labels == c).sum())
            filtered_count = int((masked_labels == c).sum())
            result[c] = {
                'pct_total': 100 * total_count / total_n if total_n else 0.0,
                'pct_filtered': 100 * filtered_count / filtered_n if filtered_n else 0.0,
            }

        return result

    def grain_regions(self, mask=None, structure=None):
        """Connected-component labeling of a boolean pixel mask.

        A cluster/filter/polygon selection can span multiple disjoint blobs in
        the map (e.g. several garnet grains that happen to classify identically)
        -- this isolates them individually so a caller (e.g. a diffusion-modeling
        tool) can operate on one grain at a time. Reshapes ``mask`` to 2-D using
        ``self.array_size``/``self.order`` -- the same reshape convention used
        elsewhere to turn a flat per-pixel array back into a map image -- then
        runs ``scipy.ndimage.label``.

        Parameters
        ----------
        mask : numpy.ndarray, optional
            Boolean array, length == number of rows in ``self.processed``. Defaults
            to ``self.mask`` (the combined crop/filter/polygon/cluster mask).
        structure : numpy.ndarray, optional
            Connectivity structure passed to ``scipy.ndimage.label``. Defaults to
            4-connectivity (``scipy.ndimage``'s own default).

        Returns
        -------
        dict
            ``{blob_id: {'mask': bool ndarray (len == len(self.processed)),
            'size': int pixel count, 'pct_of_map': float}}``, one entry per
            connected blob found in ``mask`` (blob ids start at 1; pixels outside
            ``mask`` are never included in any blob).
        """
        if mask is None:
            mask = self.mask

        mask_2d = np.asarray(mask).reshape(self.array_size, order=self.order)
        labeled_2d, n_blobs = ndimage.label(mask_2d, structure=structure)

        total_n = mask_2d.size
        result = {}
        for blob_id in range(1, n_blobs + 1):
            blob_mask = (labeled_2d == blob_id).reshape(-1, order=self.order)
            size = int(blob_mask.sum())
            result[blob_id] = {
                'mask': blob_mask,
                'size': size,
                'pct_of_map': 100 * size / total_n if total_n else 0.0,
            }

        return result

    def export_processing_state(self, cluster_selection=None):
        """Capture this sample's current filters/masks/computed fields as a
        plain, JSON-serializable `SampleProcessingState` for a project to persist.

        Notes are deliberately not included here -- they stay as the
        per-sample ``.rst`` file (see the project-migration plan's Notes
        decision), not folded into this record.

        Parameters
        ----------
        cluster_selection : dict, optional
            ``{'method': str, 'selected_clusters': list, 'inverse': bool}``
            describing the active cluster-mask selection, if any -- this
            lives on ``AppData`` (``cluster_method``/``cluster_dict``), not
            on `SampleObj`, so the caller supplies it when known. Without
            it, an active cluster mask is still recorded (so processing
            status is accurate) but with empty params, meaning
            `apply_processing_state` can note it existed but not replay it.

        Returns
        -------
        src.project.ProjectModel.SampleProcessingState
        """
        from src.project.ProjectModel import SampleProcessingState, FilterSpec, MaskSpec, ComputedFieldSpec

        applied_filters = [
            FilterSpec(
                use=bool(row['use']),
                field_type=row['field_type'],
                field=row['field'],
                norm=row['norm'],
                min=float(row['min']),
                max=float(row['max']),
                operator=row['operator'],
                persistent=bool(row['persistent']),
            )
            for _, row in self.filter_df.iterrows()
        ]

        masks = []
        if self.crop:
            masks.append(MaskSpec(
                kind='crop', enabled=True,
                params={'xlim': list(self.xlim), 'ylim': list(self.ylim)},
            ))
        if not np.all(self.polygon_mask):
            # Geometry itself round-trips separately via PolygonManager's
            # own .poly files -- this is a status marker only.
            masks.append(MaskSpec(kind='polygon', enabled=True, params={}))
        if not np.all(self.cluster_mask):
            masks.append(MaskSpec(kind='cluster', enabled=True, params=cluster_selection or {}))

        computed_fields = []
        for field in self.processed.match_attribute('data_type', 'Calculated'):
            formula = self.processed.get_attribute(field, 'formula')
            if formula:
                computed_fields.append(ComputedFieldSpec(field=field, formula=formula))

        return SampleProcessingState(
            applied_filters=applied_filters,
            masks=masks,
            computed_fields=computed_fields,
            rois=[_roi_to_dict(entry) for entry in self.roi_stack],
            selected_rois=[int(i) for i in self.selected_rois],
            cluster_groups=copy.deepcopy(self.cluster_entries),
            annotations=copy.deepcopy(self.map_annotations),
            plot_annotations=copy.deepcopy(self.plot_annotations),
        )

    def apply_processing_state(self, state, ref_chem=None, field_calculator=None):
        """Replay a project's saved Tier-2 processing choices onto this
        freshly loaded sample.

        Parameters
        ----------
        state : src.project.ProjectModel.SampleProcessingState
        ref_chem : pandas.Series, optional
            Reference chemistry for normalization (``AppData.ref_chem``),
            needed to replay ``computed_fields`` formulas that reference
            normalized values. If omitted, computed-field replay is skipped.
        field_calculator : object, optional
            Anything exposing
            ``calculate_new_field(data, ref_chem, new_field, txt) -> bool``,
            e.g. ``src.common.Calculator.CustomFieldCalculator``. Passed in
            rather than imported here, so this data-layer method stays free
            of the Calculator dock's Qt/UI imports. If omitted,
            computed-field replay is skipped (logged, not raised).

        Notes
        -----
        Crop and polygon masks are recorded in `state.masks` for status
        reporting, but are not replayed here: crop re-application currently
        has no working entry point in this codebase (`CropImage.CropTool`'s
        ``apply_crop`` and `SampleObj.crop_mask`'s setter are both
        pre-existing, unrelated dead code -- assigning to either raises),
        and polygon-mask re-application belongs to `PolygonManager`
        (geometry) + `MaskDock.apply_polygon_mask` (mask recomputation),
        which run after this method, not through `SampleObj` itself.
        Cluster-mask replay requires the named cluster method's column to
        already exist in `self.processed` (i.e. clustering already
        (re)computed this session) -- also outside this method's scope,
        left to `MainWindow.apply_cluster_mask`.
        """
        if state.applied_filters:
            self.filter_df = pd.DataFrame(
                [
                    {
                        'use': f.use, 'field_type': f.field_type, 'field': f.field,
                        'norm': f.norm, 'min': f.min, 'max': f.max,
                        'operator': f.operator, 'persistent': f.persistent,
                    }
                    for f in state.applied_filters
                ],
                columns=['use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent'],
            )
            self.apply_field_filters()

        for mask_spec in state.masks:
            log(
                f"apply_processing_state: mask '{mask_spec.kind}' recorded "
                f"(enabled={mask_spec.enabled}); reapplication is handled by "
                f"its owning system, not SampleObj.",
                prefix='Data',
            )

        # Cluster groups are restored as data only; AppData picks them up when
        # this sample becomes current (AppData.restore_cluster_entries).
        self.cluster_entries = copy.deepcopy(state.cluster_groups)

        if state.computed_fields:
            if field_calculator is None:
                log(
                    "apply_processing_state: skipping computed_fields replay "
                    "-- no field_calculator provided",
                    prefix='Data',
                )
            else:
                for spec in state.computed_fields:
                    field_calculator.calculate_new_field(self, ref_chem, spec.field, spec.formula)
                    self.processed.set_attribute(spec.field, 'formula', spec.formula)

        # Last, so filter-defined regions can reference replayed computed
        # fields, and cluster-defined ones the labels the caller restored from
        # the project's clusters sidecar before calling this.
        # The map-annotation layer is stored verbatim, so replaying it is a
        # straight restore -- no geometry to re-evaluate, unlike ROIs below.
        if getattr(state, 'annotations', None) or getattr(state, 'plot_annotations', None):
            self.map_annotations = copy.deepcopy(getattr(state, 'annotations', []) or [])
            self.plot_annotations = copy.deepcopy(getattr(state, 'plot_annotations', {}) or {})
            self.mapAnnotationsChanged.emit()

        if state.rois:
            self.roi_stack = [_roi_from_dict(d) for d in state.rois]
            self.selected_rois = [int(i) for i in state.selected_rois]
            self.recompute_roi_assignments()

    def delete_column(self, column_name):
        """Deletes a column and associated attributes from the AttributeDataFrame.

        Parameters
        ----------
        column_name : str
            Name of column to remove.

        Raises
        ------
        ValueError
            Raises an error if the column is not a member of the AttributeDataFrame.
        """        
        # Check if the column exists
        if column_name not in self.processed.columns:
            raise ValueError(f"Column {column_name} does not exist in the DataFrame.")
        
        # Remove the column from the DataFrame
        self.processed.drop(columns=[column_name], inplace=True)
        
        # Remove associated attributes, if any
        if column_name in self.processed.column_attributes:
            del self.processed.column_attributes[column_name]


    def recompute_mask(self):
        """Recomputes the combined ``self.mask`` from ``crop_mask`` and each
        optional mask component (polygon/cluster/ROI), respecting whichever
        mask-type toggle actions are currently enabled.

        A *disabled* component contributes an all-True (no restriction)
        array to the AND chain rather than being dropped from it -- so
        toggling a mask type back on later doesn't require recomputing
        anything else, just calling this again. ``polygon_mask_enabled``/
        ``cluster_mask_enabled``/``roi_mask_enabled`` are set by
        ``MainWindow.toggle_polygon_mask``/``toggle_cluster_mask``/
        ``toggle_roi_mask`` (the PolygonMask/ClusterMask/ROIMask toolbar
        actions).

        ``self.filter_mask`` (the live, uncommitted ``filter_df``'s own
        evaluation) deliberately does *not* appear in this AND chain --
        filtering only ever narrows the map through a committed ROI's own
        stored definition (``roi_component``/``roi_selection_mask``, see
        ``recompute_roi_assignments``). ``FilterTab`` keeps the live
        ``filter_df`` and whichever ROI is currently selected for editing
        in sync (``update_roi_filter``), so this is never a lag -- it's
        just that the *display* filter table is no longer an independent
        mask source, only a view onto one ROI's definition. ``filter_mask``
        itself is still computed (see ``apply_field_filters``) since it's
        read elsewhere (e.g. ``MainWindow.update_mask_and_profile_widgets``'s
        enable/disable check, ``filtersApplied``/``ActionRecorder``).
        """
        self.mask = self.mask_without()

    def mask_without(self, *components):
        """The combined mask with the named components left out.

        Same AND chain as `recompute_mask` -- crop, then each enabled
        optional component -- but skipping `components`, any of
        ``'polygon'``, ``'cluster'``, ``'roi'``. Built fresh from the
        component arrays, so it does not carry the NaN narrowing that
        `get_processed_data` folds into ``self.mask`` in place.

        Clustering and the cluster map use ``mask_without('polygon')``:
        polygons are a field-map selection tool, and a polygon drawn to
        look at one grain must not silently shrink the population the
        clusters are fitted on (or grey out the rest of the cluster map).

        Parameters
        ----------
        *components : str
            Components to leave out. With none, this is exactly the mask
            `recompute_mask` stores.

        Returns
        -------
        numpy.ndarray
            Boolean per-pixel mask, True = keep.
        """
        # One entry per *displayed* pixel -- that is what the field map reshapes
        # into array_size, and what get_processed_data ANDs its NaN mask into.
        #
        # This deliberately does not start from crop_mask. crop_mask lives in raw
        # space: it says which rows of self.raw become self.processed, and
        # SampleObj.apply_crop has already applied it. Re-applying it here would
        # be both redundant and the wrong length -- the two only ever matched
        # because, until cropping worked, processed was always the same size as
        # raw.
        mask = np.ones(self.n_pixels, dtype=bool)
        if 'polygon' not in components and self.polygon_mask_enabled:
            mask &= self.polygon_mask
        if 'cluster' not in components and self.cluster_mask_enabled:
            mask &= self.cluster_mask
        if 'roi' not in components and self.roi_mask_enabled:
            mask &= self.roi_selection_mask
        return mask

    # ------------------------------------------------------------------
    # Which pixels/fields an analysis was fitted on
    # ------------------------------------------------------------------
    # Clustering and dimensional reduction fit a model to the *unmasked*
    # pixels and write their results into `processed` for those rows only,
    # leaving the rest NaN. Nothing about the stored result records which
    # region that was, so once the mask moves -- an ROI switched off,
    # deleted or deselected, a different filter, a new crop -- the column on
    # screen describes a region that is no longer the one being displayed.
    #
    # The mask and the field set are tracked separately because they call
    # for opposite responses:
    #
    # * A changed **field set** makes the stored result meaningless -- it is
    #   a fit in a feature space that is gone -- so the analysis recomputes.
    # * A changed **mask** leaves a result that is still a valid fit, just
    #   of a different region, and there are good reasons to keep it (it is
    #   the fit the cluster groups, cluster-defined ROIs and any exported
    #   figure were built from). So this is reported as stale and the user
    #   re-runs when they want to.
    #
    # Recomputing on a mask change could not be the default in any case: a
    # cluster mask is *derived* from the cluster labels and is itself part
    # of the clustering mask (see `mask_without`), so re-fitting on every
    # mask change would move the labels out from under the mask that
    # defined them.

    def analysis_fields(self):
        """The field names an analysis matrix would be built from right now.

        Mirrors `get_processed_data`'s column selection -- `use` and
        `use_normalized` across Analyte and Ratio -- without building the
        arrays, so it is cheap enough to call on every plot refresh.

        Returns
        -------
        tuple of str
            Field names, in `get_processed_data`'s order.
        """
        fields = []
        for field_type in ('Analyte', 'Ratio'):
            fields += self.processed.match_attributes({'data_type': field_type, 'use': True})
            fields += [f'{field} (normalized)' for field in
                       self.processed.match_attributes({'data_type': field_type,
                                                        'use_normalized': True})]
        return tuple(fields)

    def analysis_population(self, *exclude):
        """``(mask, fields)`` an analysis run right now would be fitted on.

        Parameters
        ----------
        *exclude : str
            Mask components to leave out, as `mask_without` takes them.
            Clustering passes ``'polygon'``, matching the mask
            `Clustering.compute_clusters` actually uses.

        Returns
        -------
        tuple
            ``(numpy.ndarray, tuple of str)`` -- the combined mask and the
            analysis field names, ready to pass to
            `record_analysis_population`, `analysis_mask_changed` or
            `analysis_fields_changed`.

        Notes
        -----
        Deliberately built from `mask_without` rather than read from
        ``self.mask``, which `get_processed_data` narrows in place with its
        own all-fields-present check. That narrowing is a function of the
        field set, which is tracked separately, and reading it back would
        make the answer depend on whether an analysis had happened to run
        since the last `recompute_mask`.
        """
        return self.mask_without(*exclude), self.analysis_fields()

    def _mask_fingerprint(self, mask):
        """Hash of a boolean mask, as a hex string.

        An ordinary method rather than a staticmethod: ``auto_log_methods``
        rewraps the class's callables and does not preserve the descriptor.
        """
        return hashlib.blake2b(np.ascontiguousarray(mask, dtype=bool).tobytes(),
                               digest_size=16).hexdigest()

    def record_analysis_population(self, key, mask, fields):
        """Record what `key`'s analysis was just fitted on.

        Called by the analysis after it writes its results, with the same
        ``(mask, fields)`` that `analysis_population` returns -- not the
        mask the analysis used internally, which also carries
        `get_processed_data`'s NaN narrowing and so would never compare
        equal later.

        Parameters
        ----------
        key : str
            Analysis identifier, ``'cluster'`` or ``'dim_red'``.
        mask : numpy.ndarray
            Boolean per-pixel mask the analysis was fitted on.
        fields : sequence of str
            Analysis field names.
        """
        self._analysis_populations[key] = {
            'mask': self._mask_fingerprint(mask),
            'fields': tuple(fields),
        }

    def analysis_mask_changed(self, key, mask):
        """Whether `key`'s stored result was fitted on a different region.

        This is the staleness test the UI reports: the result is still a
        valid fit, of a region other than the one now displayed.

        Parameters
        ----------
        key : str
            Analysis identifier, ``'cluster'`` or ``'dim_red'``.
        mask : numpy.ndarray
            The mask to compare against, from `analysis_population`.

        Returns
        -------
        bool
            True only when a population *was* recorded and its mask differs
            from the one given.

        Notes
        -----
        No record means "not known to be stale", not "stale". A project
        reloaded from disk restores cluster labels without replaying the
        run that produced them, and crying stale over every such result
        would train the user to ignore the indicator. Callers that need a
        result to exist at all check for the column itself.
        """
        recorded = self._analysis_populations.get(key)
        if recorded is None:
            return False
        return recorded['mask'] != self._mask_fingerprint(mask)

    def analysis_fields_changed(self, key, fields):
        """Whether `key`'s stored result was fitted on different fields.

        Unlike `analysis_mask_changed`, this is not a staleness report but a
        reason to recompute: the stored result describes a feature space the
        user has since changed, so there is nothing worth keeping.

        Parameters
        ----------
        key : str
            Analysis identifier, ``'cluster'`` or ``'dim_red'``.
        fields : sequence of str
            The field names to compare against, from `analysis_population`.

        Returns
        -------
        bool
            True only when a population *was* recorded and its field set
            differs from the one given.
        """
        recorded = self._analysis_populations.get(key)
        if recorded is None:
            return False
        return recorded['fields'] != tuple(fields)

    def _compute_filter_mask(self, filter_df):
        """Evaluate a filter table (min/max/operator rows) into a boolean mask.

        Factored out of `apply_field_filters` so the same row-by-row AND/OR/NOT
        combination logic can be reused to evaluate *any* filter definition
        against the current data, not just the live `self.filter_df` -- e.g.
        re-checking which pixels a committed ROI's own stored filter
        definition currently matches (see `recompute_roi_assignments`).

        Parameters
        ----------
        filter_df : pandas.DataFrame
            Same schema as `self.filter_df` (columns: use, field_type, field,
            norm, min, max, operator, persistent).

        Returns
        -------
        numpy.ndarray of bool
            One entry per row of `self.processed`.
        """
        mask = np.ones_like(self.processed['Xc'].values, dtype=bool)
        for _, filter_row in filter_df.iterrows():
            use_val = filter_row['use']
            if isinstance(use_val, str):
                use_val = use_val.strip().lower() == 'true'
            if not use_val:
                continue
            try:
                field_df = self.get_map_data(filter_row['field'], filter_row['field_type'])
            except KeyError:
                # Field doesn't exist in the current sample — skip this filter
                continue

            field_mask = ((filter_row['min'] <= field_df['array'].values) & (field_df['array'].values <= filter_row['max']))

            operator = filter_row['operator']
            if operator == 'and':
                mask = mask & field_mask
            elif operator == 'or':
                mask = mask | field_mask
            elif operator == 'not':
                mask = mask & ~field_mask
        return mask

    def apply_field_filters(self):
        """Applies filters based on field values.

        Field-based filters are stored in ``self.filter_df``.  This method updates ``self.filter_mask``.
        """
        self.filter_mask = self._compute_filter_mask(self.filter_df)
        self.recompute_mask()
        log(f"apply_field_filters: filter_mask={self.filter_mask.sum()}/{len(self.filter_mask)} True, mask={self.mask.sum()}/{len(self.mask)} True", prefix='Mask')

    # -------------------------------------
    # Regions of interest (ROI)
    # -------------------------------------
    def add_roi(self, name=None, color=None):
        """Commit the current live filter definition (`self.filter_df`) as a
        new, permanent region of interest, then clear the filter so the next
        region can be defined from a clean slate.

        The ROI doesn't store a frozen pixel mask -- it stores the filter
        definition itself, so `recompute_roi_assignments` can re-evaluate it
        later (e.g. after the stack is reordered, or the region's own filter
        is edited via `update_roi_filter`). New regions are appended to the
        end of the stack, so by default the most recently drawn region wins
        any overlap with earlier ones -- see `recompute_roi_assignments`.

        Parameters
        ----------
        name : str, optional
            Display name; defaults to ``f"ROI {n}"``.
        color : str, optional
            Hex color string; if not provided, the caller (UI) should assign
            one from its default colormap after this returns.

        Returns
        -------
        int
            The new ROI's id (1-based; 0 means "unassigned").
        """
        new_id = max((r['id'] for r in self.roi_stack), default=0) + 1
        if name is None:
            name = f"ROI {new_id}"
        if color is None:
            color = '#808080'

        self.roi_stack.append({
            'id': new_id,
            'name': name,
            'color': color,
            'filter_df': self.filter_df.copy(),
        })
        self.selected_rois.append(new_id)

        self.filter_df = pd.DataFrame(columns=[
            'use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent'
        ])
        self.apply_field_filters()
        self.recompute_roi_assignments()
        return new_id

    def remove_roi(self, roi_id):
        """Remove a region of interest from the stack and recompute assignments."""
        self.roi_stack = [r for r in self.roi_stack if r['id'] != roi_id]
        self.selected_rois = [r for r in self.selected_rois if r != roi_id]
        self.recompute_roi_assignments()

    def duplicate_roi(self, roi_id):
        """Copy an existing region's filter definition and color into a new,
        independent region (``"{name} copy"``), appended to the top of the
        stack (same priority convention as ``add_roi`` -- the newest region
        wins overlapping pixels).

        Parameters
        ----------
        roi_id : int
            The region to duplicate.

        Returns
        -------
        int or None
            The new region's id, or None if ``roi_id`` isn't in ``roi_stack``.
        """
        entry = next((r for r in self.roi_stack if r['id'] == roi_id), None)
        if entry is None:
            return None

        new_id = max((r['id'] for r in self.roi_stack), default=0) + 1
        filter_df = entry.get('filter_df')
        self.roi_stack.append({
            'id': new_id,
            'name': f"{entry['name']} copy",
            'color': entry['color'],
            'filter_df': filter_df.copy() if filter_df is not None else None,
            # A copy is independent of the polygons or clusters it came from,
            # so it keeps the definition but not the source key -- otherwise
            # re-running "create region" would overwrite the copy as well as
            # the original.
            'polygons': copy.deepcopy(entry.get('polygons')),
            'clusters': copy.deepcopy(entry.get('clusters')),
            'cluster_method': entry.get('cluster_method'),
            'source': None,
        })
        self.selected_rois.append(new_id)
        self.recompute_roi_assignments()
        return new_id

    def reorder_roi_stack(self, new_id_order):
        """Reorders the priority stack to match ``new_id_order`` and recomputes assignments.

        Parameters
        ----------
        new_id_order : list of int
            Every id currently in ``self.roi_stack``, in the desired new
            (ascending-priority) order -- last entry wins overlapping
            pixels, same as append order (see `recompute_roi_assignments`).
        """
        by_id = {r['id']: r for r in self.roi_stack}
        self.roi_stack = [by_id[rid] for rid in new_id_order if rid in by_id]
        self.recompute_roi_assignments()

    def update_roi_filter(self, roi_id, filter_df):
        """Replace a region's stored filter definition (e.g. after recalling
        it into the filter table, editing it, and re-saving) and recompute
        assignments.

        Regions defined by polygons (`add_polygon_roi`) or clusters
        (`add_cluster_roi`) are skipped: they have no filter definition, and
        writing the live filter table into one would silently replace the
        definition they do have.
        """
        for r in self.roi_stack:
            if r['id'] == roi_id:
                if r.get('polygons') or r.get('clusters'):
                    return
                r['filter_df'] = filter_df.copy()
                break
        self.recompute_roi_assignments()

    def add_polygon_roi(self, polygons, name=None, color=None, source=None):
        """Add a region of interest defined by polygon geometry.

        The counterpart of `add_roi`, which stores a filter definition. Linked
        polygons form one region (see `src/data/polygon_mask.py`), and this is
        how such a region enters the ROI machinery -- from here on it behaves
        like any other ROI: `processed['ROI']`, `roi_percentages`,
        `plot_roi_map` and `regionstats.region_stats` all treat it the same.

        The geometry is *copied in*, so recomputing never reaches back into the
        polygon tool. A region is a snapshot: editing the polygons afterwards
        doesn't move the region until it is recreated.

        Parameters
        ----------
        polygons : list of dict
            ``{'verts': [(x, y), ...], 'in_out': 'in'|'out'}`` per member, in
            pixel-index space (what `PolygonManager` stores).
        name : str, optional
            Display name; defaults to ``f"ROI {n}"`` like `add_roi`.
        color : str, optional
            Hex color; the caller (UI) normally supplies one.
        source : str, optional
            Opaque key identifying what the region was built from (e.g.
            ``"group:3"``), so recreating it can update in place rather than
            piling up duplicates. See `polygon_roi_for_source`.

        Returns
        -------
        int
            The new ROI's id (1-based; 0 means "unassigned").
        """
        new_id = max((r['id'] for r in self.roi_stack), default=0) + 1
        if name is None:
            name = f"ROI {new_id}"
        if color is None:
            color = '#808080'

        self.roi_stack.append({
            'id': new_id,
            'name': name,
            'color': color,
            'filter_df': None,
            'polygons': copy.deepcopy(polygons),
            'source': source,
        })
        self.selected_rois.append(new_id)
        self.recompute_roi_assignments()
        return new_id

    def update_polygon_roi(self, roi_id, polygons):
        """Replace a polygon-defined region's geometry and recompute."""
        for r in self.roi_stack:
            if r['id'] == roi_id:
                r['polygons'] = copy.deepcopy(polygons)
                break
        self.recompute_roi_assignments()

    def add_cluster_roi(self, method, cluster_ids, name=None, color=None, source=None):
        """Add a region of interest defined by a set of clusters.

        The cluster counterpart of `add_polygon_roi`. Linked clusters form one
        class (see `src/data/cluster_groups.py`), and this is how such a class
        becomes a region: from here on it behaves like any other ROI, so
        `roi_percentages` and `regionstats.region_stats` report the group as a
        single unit.

        The ids are copied in, so re-linking the clusters afterwards doesn't
        move the region until it is recreated. It stays label-based rather
        than storing a pixel mask so that reordering the stack, or a scoped
        recompute, re-evaluates it.

        Note this is *not* a snapshot of pixels the way a polygon region is a
        snapshot of geometry: cluster ids are only meaningful relative to a
        particular clustering run. Re-running clustering silently rebinds the
        region to whatever the new clusters with those ids cover (and if the
        method column is gone entirely, the region claims nothing).

        Parameters
        ----------
        method : str
            Clustering method, and the `processed` column holding its labels
            (e.g. ``'k-means'``).
        cluster_ids : iterable of int
            Cluster labels belonging to this region.
        name : str, optional
            Display name; defaults to ``f"ROI {n}"`` like `add_roi`.
        color : str, optional
            Hex color; the caller (UI) normally supplies one.
        source : str, optional
            Opaque key identifying what the region was built from (e.g.
            ``"cluster:k-means:2"``), so recreating it updates in place rather
            than piling up duplicates. See `roi_for_source`.

        Returns
        -------
        int
            The new ROI's id (1-based; 0 means "unassigned").
        """
        new_id = max((r['id'] for r in self.roi_stack), default=0) + 1
        if name is None:
            name = f"ROI {new_id}"
        if color is None:
            color = '#808080'

        self.roi_stack.append({
            'id': new_id,
            'name': name,
            'color': color,
            'filter_df': None,
            'clusters': [int(c) for c in cluster_ids],
            'cluster_method': method,
            'source': source,
        })
        self.selected_rois.append(new_id)
        self.recompute_roi_assignments()
        return new_id

    def update_cluster_roi(self, roi_id, method, cluster_ids):
        """Replace a cluster-defined region's membership and recompute."""
        for r in self.roi_stack:
            if r['id'] == roi_id:
                r['clusters'] = [int(c) for c in cluster_ids]
                r['cluster_method'] = method
                break
        self.recompute_roi_assignments()

    def roi_for_source(self, source):
        """The id of the region built from `source`, or None.

        Lets the polygon and cluster tools refresh the region they created
        earlier instead of adding a second one for the same group.
        """
        if source is None:
            return None
        entry = next((r for r in self.roi_stack if r.get('source') == source), None)
        return entry['id'] if entry else None

    def polygon_roi_for_source(self, source):
        """Polygon-tool spelling of `roi_for_source`."""
        return self.roi_for_source(source)

    def recompute_roi_assignments(self):
        """Rebuild the `processed['ROI']` column from the current stack.

        Walks `self.roi_stack` in order, evaluating each region's own stored
        definition -- a filter (`_compute_filter_mask`), the geometry itself
        for regions built from linked polygons (`add_polygon_roi`), or the
        cluster labels for regions built from linked clusters
        (`add_cluster_roi`) -- and stamping its id onto matching pixels.
        Later (higher-index) regions overwrite earlier ones on overlapping
        pixels, so stack order is priority order. Unclaimed pixels stay 0. Also refreshes
        `roi_selection_mask` (which ROI ids are currently selected for
        display) and the combined `self.mask`.
        """
        n = self.processed.shape[0]
        roi_values = np.zeros(n, dtype=float)
        for entry in self.roi_stack:
            geometry = entry.get('polygons')
            clusters = entry.get('clusters')
            if geometry:
                member_mask = polygon_mask(
                    [(p['verts'], p.get('in_out', 'in')) for p in geometry],
                    self.array_size, self.order, n,
                )
            elif clusters:
                # The labels can be gone -- the method was re-run under a
                # different name, or the column was never computed in this
                # session. The region then claims nothing rather than raising,
                # so one stale entry can't break every other region.
                method = entry.get('cluster_method')
                if method in self.processed.columns:
                    member_mask = np.isin(self.processed[method].values, clusters)
                else:
                    member_mask = np.zeros(n, dtype=bool)
            else:
                member_mask = self._compute_filter_mask(entry['filter_df'])
            roi_values[member_mask] = entry['id']

        self.add_columns('ROI', 'ROI', roi_values)

        ids = [r['id'] for r in self.roi_stack]
        self.selected_rois = [i for i in self.selected_rois if i in ids]
        selected = self.selected_rois if self.selected_rois else ids
        self.roi_selection_mask = np.isin(roi_values, selected) if selected else np.ones(n, dtype=bool)
        self.recompute_mask()

    def roi_percentages(self):
        """Computes, per ROI, what fraction of the map it occupies.

        Mirrors `cluster_percentages`, but reads the single fixed `'ROI'`
        column (there's only ever one, unlike clustering's per-method
        columns).

        Returns
        -------
        dict
            ``{roi_id: {'pct_total': float, 'pct_filtered': float}}``, one
            entry per region currently in `self.roi_stack`. Percentages are
            0-100; `pct_total` is relative to every pixel in the map,
            `pct_filtered` relative to only the pixels passing `self.mask`.
        """
        if 'ROI' not in self.processed.columns:
            return {}

        labels = self.processed['ROI']
        total_n = len(labels)
        filtered_n = int(np.sum(self.mask))
        masked_labels = labels[self.mask]

        result = {}
        for entry in self.roi_stack:
            rid = entry['id']
            total_count = int((labels == rid).sum())
            filtered_count = int((masked_labels == rid).sum())
            result[rid] = {
                'pct_total': 100 * total_count / total_n if total_n else 0.0,
                'pct_filtered': 100 * filtered_count / filtered_n if filtered_n else 0.0,
            }
        return result

    def add_filter(self, field_type, field, min_val, max_val, operator='and', use=True, persistent=True):
        """Add a new filter to the filter_df.
        
        Parameters
        ----------
        field_type : str
            Type of field (e.g., 'Analyte', 'Ratio', etc.)
        field : str
            Name of the field
        min_val : float
            Minimum value for the filter
        max_val : float
            Maximum value for the filter
        operator : str, optional
            Boolean operator ('and', 'or', 'not'), by default 'and'
        use : bool, optional
            Whether to use this filter, by default True
        persistent : bool, optional
            Whether to keep filter when sample changes, by default True
            
        Returns
        -------
        int
            Index of the added filter
        """
        # Get the scale/norm for this field
        try:
            norm = self.processed.get_attribute(field, 'norm')
        except:
            norm = 'linear'
            
        filter_info = {
            'use': use,
            'field_type': field_type,
            'field': field,
            'norm': norm,
            'min': min_val,
            'max': max_val,
            'operator': operator,
            'persistent': persistent
        }
        
        # Add to filter_df
        new_index = len(self.filter_df)
        self.filter_df.loc[new_index] = filter_info
        
        return new_index

    def remove_filter(self, index=None, field=None, field_type=None):
        """Remove filter(s) from filter_df.
        
        Parameters
        ----------
        index : int, optional
            Index of filter to remove
        field : str, optional
            Remove filters matching this field name
        field_type : str, optional
            Remove filters matching this field type (used with field parameter)
        """
        if index is not None:
            # Remove by index
            if index in self.filter_df.index:
                self.filter_df.drop(index, inplace=True)
                self.filter_df.reset_index(drop=True, inplace=True)
        elif field is not None:
            # Remove by field name (and optionally field_type)
            mask = self.filter_df['field'] == field
            if field_type is not None:
                mask = mask & (self.filter_df['field_type'] == field_type)
            self.filter_df.drop(self.filter_df[mask].index, inplace=True)
            self.filter_df.reset_index(drop=True, inplace=True)

    def reorder_filters(self, new_order):
        """Reorders ``filter_df`` rows to match ``new_order``.

        Filter application is a sequential, non-commutative and/or/not chain
        (see `_compute_filter_mask`), so row order affects the result --
        call `apply_field_filters` after this to refresh `self.filter_mask`.

        Parameters
        ----------
        new_order : list of int
            Permutation of ``range(len(self.filter_df))``: the old row index
            that should occupy each new row position.
        """
        self.filter_df = self.filter_df.iloc[new_order].reset_index(drop=True)

    def update_filter(self, index, **kwargs):
        """Update an existing filter.
        
        Parameters
        ----------
        index : int
            Index of filter to update
        **kwargs
            Filter parameters to update (use, field_type, field, min, max, operator, persistent)
        """
        if index in self.filter_df.index:
            for key, value in kwargs.items():
                if key in self.filter_df.columns:
                    self.filter_df.at[index, key] = value

    def clear_filters(self, persistent_only=False):
        """Clear all or non-persistent filters.
        
        Parameters
        ----------
        persistent_only : bool, optional
            If True, only remove non-persistent filters, by default False
        """
        if persistent_only:
            # Remove only non-persistent filters
            self.filter_df = self.filter_df[self.filter_df['persistent']].copy()
            self.filter_df.reset_index(drop=True, inplace=True)
        else:
            # Clear all filters
            self.filter_df = pd.DataFrame(columns=[
                'use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent'
            ])

    
    def sort_data(self, method):
        """
        Sorts analyte columns in the raw and processed data according to the specified method.

        This method retrieves a list of analytes from the ``processed`` data DataFrame
        and reorders the columns in both ``raw`` and ``processed`` data based on the
        sorting strategy provided. The sorting is performed using an external function
        ``sort_analytes``, which takes the user-defined ``method`` and the analyte list as inputs.

        Parameters
        ----------
        method : str
            Sorting method selected by the user. This is passed to ``sort_analytes`` and
            determines the order in which analytes are arranged (e.g., alphabetical, PCA loadings,
            cluster association, etc.).

        Returns
        -------
        analyte_list : list
            the original list of analytes found in processed data.
        sorted_analyte_list : list
            the list of analytes sorted according to the provided method.
        """ 
        # retrieve analyte_list
        analyte_list = self.processed.match_attribute('data_type','Analyte')

        # sort analyte sort based on method chosen by user
        sorted_analyte_list = sort_analytes(method, analyte_list)

        # Check if the current order already matches the desired sorted order
        if analyte_list == sorted_analyte_list:
            return analyte_list, sorted_analyte_list  # No sorting needed

        # Reorder the columns of the DataFrame based on self.analyte_list
        self.raw.sort_columns(sorted_analyte_list)
        if hasattr(self, "processed"):
            self.processed.sort_columns(sorted_analyte_list)

        return analyte_list, sorted_analyte_list

    def create_label(self, column_name):
        """Creates a default label for axes.

        Creates a default label for axes on plots, using the column name in processed data.

        Parameters
        ----------
        column_name : str
            Column in processed data.
        """        
        data_type = self.processed.get_attribute(column_name,'data_type') 
        label = None
        match data_type:
            case 'Analyte' | 'Analyte (normalized)': 
                symbol, mass = fmt.parse_isotope(column_name)
                if mass:
                    label = f"$^{{{mass}}}${symbol}"
                else:
                    label = f"{symbol}"

                unit = self.processed.get_attribute(column_name,'units')
                if data_type == 'Analyte':
                    label = f"{label} ({unit})"
                else: # normalized analyte
                    label = f"{label}$_N$ ({unit})"
            case 'Ratio' | 'Ratio (normalized)':
                field_1 = column_name.split(' / ')[0]
                field_2 = column_name.split(' / ')[1]
                symbol_1, mass_1 = fmt.parse_isotope(field_1)
                symbol_2, mass_2 = fmt.parse_isotope(field_2)

                # numerator
                label_1 = ''
                if mass_1: # isotope
                    label_1 = f"$^{{{mass_1}}}${symbol_1}"
                else: # element
                    label_1 = f"{symbol_1}"

                # denominator
                label_2 = ''
                if mass_2: # isotope
                    label_2 = f"$^{{{mass_2}}}${symbol_2}"
                else: # element
                    label_2 = f"{symbol_2}"

                if data_type == 'Ratio':
                    label = f"{label_1} / {label_2}"
                else:   # normalized ratio
                    label = f"{label_1}$_N$ / {label_2}$_N$"
            case _:
                unit = self.processed.get_attribute(column_name,'units')
                if unit == None:
                    label = f"{column_name}"
                else:
                    label = f"{column_name} ({unit})"

        return label

    def cluster_data(self):
        """Clusters data for use with data preprocessing."""
        # Step 1: Clustering
        # ------------------
        # Select columns where 'data_type' attribute is 'Analyte'
        analyte_columns = [col for col in self.raw.columns if (self.raw.get_attribute(col, 'data_type') == 'Analyte') 
            and (self.raw.get_attribute(col, 'use') is not None
            and self.raw.get_attribute(col, 'use')) ]

        # Extract the analyte data
        analyte_data = self.raw[analyte_columns].values

        # Mask invalid data (e.g., NaN, inf)
        mask_valid = np.isfinite(analyte_data).all(axis=1)

        # Filter out the invalid data
        analyte_data = analyte_data[mask_valid]

        # Calculate percentiles for central bulk of the valid data
        lower_percentile = np.percentile(analyte_data, 1.25, axis=0)
        upper_percentile = np.percentile(analyte_data, 98.75, axis=0)

        # Create a mask for central bulk of the data (within the range of percentiles)
        mask_central = np.all((analyte_data >= lower_percentile) & (analyte_data <= upper_percentile), axis=1)

        # Data for optimal cluster calculation: central 97.5%
        # Determine the optimal number of clusters using filtered_data
        optimal_clusters = self.k_optimal_clusters(analyte_data[mask_central])

        # Fit KMeans with the optimal number of clusters
        kmeans = KMeans(n_clusters=optimal_clusters, random_state=42)
        cluster_labels = kmeans.fit_predict(analyte_data)

        # Create a full-sized vector with NaN values where mask is False
        self.cluster_labels = np.full(mask_valid.shape[0], np.nan)
        self.cluster_labels[mask_valid] = cluster_labels

        # if DEBUG_PLOT:
        #     # Reshape the full_labels array based on unique X and Y values
        #     x_unique = self.raw['Xc'].nunique()  # Assuming 'X' is a column in raw_data
        #     y_unique = self.raw['Yc'].nunique()  # Assuming 'Y' is a column in raw_data

        #     # Ensure the reshaped array has the same shape as the spatial grid
        #     reshaped_labels = np.reshape(self.cluster_labels, (y_unique, x_unique), order='F')

        #     # Plot using imshow
        #     fig, ax1 = plt.subplots() 
        #     cax = ax1.imshow(reshaped_labels, cmap='viridis', interpolation='none')
        #     cbar = fig.colorbar(cax, label='Cluster Labels', ax=ax1, orientation='horizontal')
        #     ax1.set_title('Cluster Labels with NaN Handling')
        #     ax1.set_xlabel('X')
        #     ax1.set_ylabel('Y')
        #     fig.show()

    def prep_data(self, field: str='all'):
        """Applies adjustments to data data prior to analyses and plotting.

        This method applies a workflow to adjust data to limit the number of data that are otherwise
        unusable due to incorrect calibrations, particularly for low and high element concentration regions.
        
        Data are adjusted according to the proceedure:
        | Determine optimal number of clusters and use it to classify the data using kmeans.
        | Transform each cluster, by handling negative data.  The method of negative handling is set by ``MainWindow.comboBoxNegativeMethod.currentText()``.
        | Compute ratios not imported (i.e., not in raw_data).
        | Determine outliers and limit their impact on analyses by clipping/autoscaling

        These calculations start from the cropped data, but do not include chemical, polygonal, or cluster filtering.

        Parameters
        ----------
        field : str or list of str, optional
            The field or fields to preprocess.  If 'all', all analyte and ratio fields

        Raises
        ------
        AssertionError
            processed data has not yet been initialized.  processed data should be created when the sample is initialized and prep_data is
            run for the first time.
        """
        # processed is about to change, so any cached correlation matrix is now stale
        self._correlation_cache = {}

        analyte_columns = []
        ratio_columns = []
        computed_ratios = {}
        carried_labels = {}
        if field == 'all':
            # Capture ratios that were computed (e.g. via compute_ratio) and live only in
            # self.processed, along with their attributes, before self.processed gets
            # rebuilt from self.raw below. self.raw never receives computed ratio columns,
            # so without this they would silently disappear from processed.
            for col in self.processed.match_attribute('data_type', 'Ratio'):
                if col not in self.raw.columns:
                    computed_ratios[col] = dict(self.processed.column_attributes.get(col, {}))

            # Cluster labels/scores are per-pixel results, not derived from
            # the analyte values this rebuild changes, so they are carried
            # across as-is. Dropping them left cluster groups and
            # cluster-defined ROIs pointing at a column that no longer
            # existed -- and a project reload, which restores labels before
            # the preprocessing widgets sync the outlier method, lost them
            # every time. The ROI column is rebuilt from the stack below.
            # Columns that exist only in `processed`. The reset below rebuilds
            # `processed` from `raw`, which destroys them outright -- and
            # nothing here can reconstruct their values, because each belongs
            # to a tool this method cannot reach: a Calculated field's
            # formula, a PCA or clustering fit, a stoichiometry run. Only
            # ratios are regenerable (see `computed_ratios` above), so
            # everything else is carried across verbatim.
            #
            # Carried, not recomputed: a Calculated field keeps the values it
            # had, which may no longer match inputs that this very call has
            # just re-preprocessed. That is still far better than the column
            # vanishing -- losing it also removes its whole field *type* from
            # every dropdown, so the fields become unplottable and unselectable
            # with no message. Recomputing would mean reaching the calculator
            # from here, as `apply_processing_state` does with its injected
            # `field_calculator`.
            carried_labels = {
                col: (self.processed[col].values.copy(), data_type,
                      dict(self.processed.column_attributes.get(col, {})))
                for data_type in ('Cluster', 'Cluster score', 'Calculated',
                                  'PCA score', 'Stoichiometry', 'Special')
                for col in self.processed.match_attribute('data_type', data_type)
                if col not in self.raw.columns
            }

            # Select columns where 'data_type' attribute is 'Analyte'
            analyte_columns = self.raw.match_attributes({'data_type': 'Analyte', 'use': True})

            # Select columns where 'data_type' attribute is 'Ratio'
            ratio_columns = self.raw.match_attributes({'data_type': 'Ratio', 'use': True})

            columns = analyte_columns + ratio_columns

            # this needs to be updated to handle different negative handling methods for different fields.
            # may need to create a copy of processed data overwriting with raw data
            negative_method = self._negative_method
            self.processed = copy.deepcopy(self.raw)
            # processed is the *cropped* view of raw. raw stays whole so reset_crop
            # has something to restore from, which means the crop has to be
            # reapplied every time processed is rebuilt here -- otherwise any later
            # prep_data (a change of negative handling or autoscaling is enough)
            # silently restores the full map under the user.
            if getattr(self, 'crop', False) and self._crop_mask is not None:
                self.processed = self._apply_crop_mask(self.processed)
            self.processed.set_attribute(analyte_columns, 'negative_method', negative_method)
        else:
            columns = field

        if not hasattr(self, 'processed'):
            raise AssertionError("processed data has not yet been defined.")

        # Handle negative values
        # ----------------------
        # for col in analyte_columns:
        #     if col not in self.raw.columns:
        #         continue

        #     for idx in np.unique(self.cluster_labels):
        #         if np.isnan(idx):
        #             continue
        #         cluster_mask = self.cluster_labels == idx
        #         print(f"{(col, idx)} before: {sum(self.processed[col] < 0)}, {sum(self.processed[col][cluster_mask] < 0)}")
        #         transformed_data = self.transform_array(self.processed[col][cluster_mask],self.processed.get_attribute(col,'negative_method'))
        #         self.processed.loc[cluster_mask, col] = transformed_data
        #         print(f"{(col, idx)} after : {sum(self.processed[col] < 0)}, {sum(self.processed[col][cluster_mask] < 0)}, {sum(transformed_data < 0)}")

        # Recompute ratios not included in raw_data
        # ------------------------------------------
        if field == 'all' and computed_ratios:
            for ratio_name, attrs in computed_ratios.items():
                analyte_1, analyte_2 = ratio_name.split(' / ')
                if analyte_1 not in self.processed.columns or analyte_2 not in self.processed.columns:
                    continue

                self.compute_ratio(analyte_1, analyte_2)
                columns.append(ratio_name)

                # restore the attributes (use, norm/scale, bounds, etc.) that were set
                # before the reset, since compute_ratio/add_columns only fill in defaults
                for attr_name, attr_value in attrs.items():
                    self.processed.set_attribute(ratio_name, attr_name, attr_value)


        # Clip outliers / autoscale the data
        # ------------------
        # loop over all fields
        for col in (col for col in self.processed.columns if self.processed.get_attribute(col, 'data_type') != 'coordinate'):

            # Nothing below is meaningful for a column reset_data couldn't make
            # numeric, and np.nanpercentile/np.min on strings raises a bare
            # TypeError that aborts the sample load before anything is drawn.
            if not pd.api.types.is_numeric_dtype(self.processed[col]):
                continue

            lq = self.processed.get_attribute(col, 'lower_bound')
            uq = self.processed.get_attribute(col, 'upper_bound')
            # A column whose data_type reset_data_handling() doesn't initialize
            # has no bounds at all, and np.nanpercentile(data, None) raises a
            # bare TypeError that aborts the whole sample load. Leave such a
            # column unclipped rather than taking the app down over it -- the
            # data is still perfectly displayable.
            if lq is None or uq is None:
                continue
            # skip is autoscale is False for column
            if not self.processed.get_attribute(col, 'autoscale'):
                #clip data using ub and lb
                lq_val = np.nanpercentile(self.processed[col], lq, axis=0)
                uq_val = np.nanpercentile(self.processed[col], uq, axis=0)
                self.processed[col] = np.clip(self.processed[col], lq_val, uq_val)
                continue

            d_lq = self.processed.get_attribute(col, 'diff_lower_bound')
            d_uq = self.processed.get_attribute(col, 'diff_upper_bound')

            match self.processed.get_attribute(col, 'units'):
                case 'ppm':
                    compositional = True
                    max_val = 1e6
                    shift_percentile = 90
                case 'cps':
                    compositional = True
                    max_val = 1e6
                    shift_percentile = 90
                case _:
                    compositional = True
                    max_val = 1e6
                    shift_percentile = 90

            # Apply robust outlier detection to each cluster
            for idx in np.unique(self.cluster_labels):
                cluster_mask = (self.cluster_labels == idx)

                transformed_data = self.clip_outliers(self.processed[col][cluster_mask], lq, uq, d_lq, d_uq)
                self.processed.loc[cluster_mask, col] = transformed_data

                transformed_data = quantile_and_difference(self.processed[col][cluster_mask], lq, uq, d_lq, d_uq, compositional, max_val)
                self.processed.loc[cluster_mask, col] = transformed_data

        
        # Restore carried cluster columns (after clipping, which must not
        # touch labels) and re-evaluate ROIs against the rebuilt values.
        for col, (values, data_type, attrs) in carried_labels.items():
            self.add_columns(data_type, col, values)
            # add_columns only fills in defaults, so restore what the column
            # actually carried: a Calculated field's 'formula', a dominant
            # end-member's 'discrete'/'category_labels'/'category_colors', the
            # 'units' on an apfu site total, plus use/norm/bounds.
            for attr_name, attr_value in attrs.items():
                self.processed.set_attribute(col, attr_name, attr_value)
        if field == 'all' and getattr(self, 'roi_stack', None):
            self.recompute_roi_assignments()

        # Compute special fields?
        # -----------------------
        for col in self.processed.columns:
            self.processed.set_attribute(col,'label',self.create_label(col))

            # A non-numeric column has no plot range; np.min returns a string and
            # fmt.oround then raises on abs(), aborting the sample load.
            if not pd.api.types.is_numeric_dtype(self.processed[col]):
                continue

            # Set min and max unmasked values
            amin = np.min(self.processed[col])
            amax = np.max(self.processed[col])

            if col not in ['Xc','Yc']: # do not round 'X' and 'Y' so full extent of map is viewable
                amin = fmt.oround(amin, order=2, toward=0)
                amax = fmt.oround(amax, order=2, toward=1)
            self.processed.set_attribute(col,'plot_min',amin)
            self.processed.set_attribute(col,'plot_max',amax)
            
            # Set norm attribute for coordinate fields if not already set
            if self.processed.get_attribute(col, 'data_type') == 'coordinate' and self.processed.get_attribute(col, 'norm') is None:
                self.processed.set_attribute(col, 'norm', 'linear')

    def k_optimal_clusters(self, data: np.ndarray, max_clusters: int=10):
        """
        Predicts the optimal number of clusters.

        Predicts the optimal number of k-means clusters using the elbow method based on the within-cluster sum of squares (WCSS):

        .. math::
            WCSS = \\sum_{i=1}^k \\sum_{x \\in C_i} (x - \\mu_i)^2

        The optimal number of clusters is determined by selecting the k-value corresponding to the maximum value of the second derivative of WCSS.

        Parameters
        ----------
        data : numpy.ndarray
            Data used in clustering. Make sure it has NaN and ±inf values removed.
        max_clusters : int, optional
            Computes cluster results from 1 to ``max_clusters``, by default 10.

        Returns
        -------
        int
            The optimal number of k-means clusters.
        """
        inertia = []

        # clip outliers and make entirely positive
        percentile = 2.5
        min_pos = 1e-2
        for i in range(data.shape[1]):
            # Find the minimum positive value in the column
            col_min_pos = np.min(data[data[:, i] > 0, i])
            min_threshold = max(col_min_pos, min_pos)  # Choose the larger of min positive or 0.01

            # Set all values less than the threshold to the threshold value
            data[:, i] = np.where(data[:, i] < min_threshold, min_threshold, data[:, i])

        lower_bound = np.percentile(data, percentile, axis=0)
        upper_bound = np.percentile(data, 100-percentile, axis=0)

        # Clip values to the 5th and 95th percentiles per column
        data = np.log(np.clip(data, lower_bound, upper_bound))
        
        # Perform KMeans for cluster numbers from 1 to max_clusters
        for n_clusters in range(1, max_clusters+1):
            kmeans = KMeans(n_clusters=n_clusters, random_state=42)
            kmeans.fit(data)
            inertia.append(kmeans.inertia_)  # Record the inertia (sum of squared distances)
        
        # Calculate second-order difference (second derivative)
        second_derivative = np.diff(np.diff(inertia))

        # Identify the elbow point
        # add 2 to the maximum index to obtain the optimal number of clusters,
        # 1 because it starts at 0 and 1 because it is the second derivative
        optimal_k = np.argmax(second_derivative) + 2  # Example heuristic

        # if DEBUG_PLOT:
        #     # Plot inertia
        #     fig, ax1 = plt.subplots()

        #     ax1.plot(range(1, max_clusters+1), inertia, marker='o', color='b', label='Inertia')
        #     ax1.set_xlabel('Number of clusters')
        #     ax1.set_ylabel('Inertia', color='b')
        #     ax1.tick_params(axis='y', labelcolor='b')
        #     ax1.set_title('Elbow Method for Optimal Clusters')
        #     ax1.axvline(x=optimal_k, linestyle='--', color='r', label=f'Elbow at k={optimal_k}')


        #     # Create a secondary y-axis to plot the second derivative
        #     ax2 = ax1.twinx()
        #     ax2.plot(range(2, max_clusters), second_derivative, marker='x', color='r', label='2nd Derivative')
        #     ax2.set_ylabel('2nd Derivative', color='r')
        #     ax2.tick_params(axis='y', labelcolor='r')

        #     self.logger.print(f"Second derivative of inertia: {second_derivative}")
        #     self.logger.print(f"Optimal number of clusters: {optimal_k}")

        return optimal_k


    def clip_outliers(self, array: np.ndarray, outlier_method: str, pl: float=None, pu: float=None, dpl: float=None, dpu: float=None):
        """Attempts to remove outliers to by a method selected by the user.

        Parameters
        ----------
        array : numpy.ndarray
            Data vector
        outlier_method : str
            Method for removing outliers
        pl : float, optional
            Lower percentile bound required by selected methods
        pu : float, optional
            Upper percentile bound required by selected methods
        dpl : float, optional
            Lower percentile bound for distances required by selected methods
        dpu : float, optional
            Upper percentile bound for distances required by selected methods

        Returns
        -------
        numpy.ndarray
            Clipped data vector
        """        
        t_array = np.copy(array)

        match outlier_method.lower():
            case 'none':
                return t_array

            case 'quantile criteria':
                ql = np.nanpercentile(array, pl, axis=0)
                qu = np.nanpercentile(array, pu, axis=0)
                t_array = np.clip(array, ql, qu)
                
            case 'quantile and distance criteria':
                t_array = quantile_and_difference(array, pl, pu, dpl, dpu, compositional, max_val)
            case 'chauvenet criterion':
                mask = chauvenet_criterion(array, threshold=1)
                if not any(mask):
                    return t_array

                min_value = np.min(t_array[mask], axis=0)
                max_value = np.max(t_array[mask], axis=0)

                t_array[~mask & (t_array < min_value)] = min_value
                t_array[~mask & (t_array > max_value)] = max_value

            case 'log(n>x) inflection':
                pass

        return t_array

    def transform_array(self, array: np.ndarray, negative_method: str):
        """
        Negative and zero handling with clustering for noise detection.

        Parameters
        ----------
        array : numpy.ndarray
            Input data
        negative_method : str
            Method for handling negative values
        Returns
        -------
        numpy.ndarray
            Transformed data
        """
        match negative_method.lower():
            case 'ignore negatives':
                # do nothing, the values remain unchanged
                t_array = np.copy(array)
                t_array = np.where(t_array > 0, t_array, np.nan)

            case 'minimum positive':
                # shift all negative values to be a minimum value
                min_positive_value = np.nanmin(array[array > 0])
                t_array = np.where(array < 0, min_positive_value, array)

            case 'gradual shift':
                # Handle multidimensional case (2D array)
                if array.ndim == 2:
                    min_val = np.nanmin(array, axis=0, keepdims=True) - 0.0001
                    max_val = np.nanmax(array, axis=0, keepdims=True)
                    t_array = np.where(min_val <= 0, 
                                    (max_val * (array - min_val)) / (max_val - min_val),
                                    array)
                else:
                    # 1D array case
                    min_val = np.nanmin(array) - 0.0001
                    max_val = np.nanmax(array)
                    t_array = (max_val * (array - min_val)) / (max_val - min_val) if min_val < 0 else np.copy(array)

            case 'yeo-johnson transform':
                t_array, _ = yeojohnson(array)

        return t_array

    def update_norm(self, norm: str=None, field: str=None):
        """Update the norm of the data.

        Parameters
        ----------
        sample_id : str
            Sample identifier
        norm : str, optional
            Data scale method ``linear`` or ``log``, by default None
        field : str, optional
            Field to change the norm, by default None
        update : bool, optional
            Update the scale information of the data, by default False
        """ 
        if field is not None: #if normalising single analyte
            self.processed.set_attribute(field,'norm',norm)
            self.prep_data(field)
        else: #if normalising all analytes in sample
            self.processed.set_attribute(self.processed.match_attribute('data_type','Analyte'),'norm',norm)
            self.prep_data('all')


    def get_map_data(self, field: str, field_type: str='Analyte', norm: bool=False, processed: bool=True):
        """
        Retrieves and processes the mapping data for the given sample and analytes

        The method also updates certain parameters in the analyte data frame related to scaling.
        Based on the plot type, this method internally calls the appropriate plotting functions.

        Parameters
        ----------
        field : str
            Name of field to plot. By default `None`.
        field_type : str, optional
            Type of field to plot. Types include 'Analyte', 'Ratio', 'PCA', 'Cluster', 'Cluster score',
            'Special', 'Calculated'. By default `'Analyte'`
        norm : str
            Scale data as linear, log, etc. based on stored norm.  If scale_data is `False`, the
            data are returned with a linear scale.  By default `False`.
        processed : bool, optional
            If `True`, use processed data.  If `False`, use raw data.  By default `True`.

        Returns
        -------
        pandas.DataFrame
            Processed data for plotting. This is only returned if analysis_type is not 'laser' or 'hist'.
        """
        # ----begin debugging----
        # print('[get_map_data] sample_id: '+sample_id+'   field_type: '+field_type+'   field: '+field)
        # ----end debugging----

        # if sample_id != self.sample_id:
        #     #axis mask is not used when plot analytes of a different sample
        #     crop_mask  = np.ones_like( self.raw['Xc'], dtype=bool)
        # else:
        #     crop_mask = self.data[self.sample_id]['crop_mask']
        
        # retrieve axis mask for that sample
        #crop_mask = self.crop_mask
        
        #crop plot if filter applied
        df = self.processed[['Xc','Yc']]

        match field_type:
            case 'Analyte' | 'Analyte (normalized)':
                # unnormalized
                if processed:
                    df['array'] = self.processed[field].values
                else:
                    df['array'] = self.raw[field].values

                #norm = self.processed.get_attribute(field, 'norm')

                # normalize *before* scaling, so a log-scaled normalized analyte is
                # log10(value / refval) rather than log10(value) / refval. The two
                # are not the same, and the latter is not a log scale of anything.
                # The Ratio branch below has always done it in this order; doing it
                # the other way round here fed wrong values to analyses as well as
                # plots, via get_processed_data's use_normalized columns.
                #
                # .get(..., 0) treats an element missing from the reference table the
                # same as a non-positive reference value below -- both mean "can't
                # normalize" (NaN), rather than raising a KeyError.
                if not self.ref_chem.empty and 'normalized' in field_type:
                    refval = self.ref_chem.get(re.sub(r'\d', '', field).lower(), 0)
                    df['array'] = df['array'] / refval if refval > 0 else np.nan

                #perform scaling for groups of analytes with same norm parameter
                match norm:
                    case 'log':
                        df['array'] = np.where((~np.isnan(df['array'])) & (df['array'] > 0), np.log10(df['array']), np.nan)
                    case 'inv_logit':
                        # Handle division by zero and NaN values
                        with np.errstate(divide='ignore', invalid='ignore'):
                            df['array'] = np.where((~np.isnan(df['array'])) & (df['array'] > 0), fmt.inv_logit(df['array']), np.nan)
                    case 'symlog':
                        df['array'] = np.where((~np.isnan(df['array'])) & (df['array'] > 0), fmt.symlog(df['array']), np.nan)

            case 'Ratio' | 'Ratio (normalized)':
                field_1 = field.split(' / ')[0]
                field_2 = field.split(' / ')[1]

                # unnormalized
                df['array'] = self.processed[field].values

                # normalize
                if not self.ref_chem.empty and 'normalized' in field_type:
                    refval_1 = self.ref_chem.get(re.sub(r'\d', '', field_1).lower(), 0)
                    refval_2 = self.ref_chem.get(re.sub(r'\d', '', field_2).lower(), 0)
                    df['array'] = df['array'] * (refval_2 / refval_1) if (refval_1 > 0 and refval_2 > 0) else np.nan

                #get norm value
                if norm == 'log':
                    df['array'] = np.where((~np.isnan(df['array'])) & (df['array'] > 0), np.log10(df['array']), np.nan)

                elif norm == 'logit':
                    # Handle division by zero and NaN values
                    with np.errstate(divide='ignore', invalid='ignore'):
                        df['array'] = np.where((~np.isnan(df['array'])) & (df['array'] > 0), np.log10(df['array'] / (10**6 - df['array'])), np.nan)

            case _:#'PCA score' | 'Cluster' | 'Cluster score' | 'Special' | 'Calculated':
                df['array'] = self.processed[field].values
            
        # ----begin debugging----
        # print(df.columns)
        # ----end debugging----
        return df

    def rounded_limits(self, array):
        """Rounds an array's range the way ``prep_data`` rounds a stored pair.

        An ordinary method rather than a staticmethod: ``auto_log_methods``
        rebinds class attributes and would pass ``self`` to a staticmethod.

        Parameters
        ----------
        array : array-like
            Values to take the range of. Non-finite entries are ignored.

        Returns
        -------
        tuple
            ``(min, max)``, or ``(None, None)`` if nothing finite is present.
        """
        values = np.asarray(array, dtype=float)
        finite = values[np.isfinite(values)]
        if finite.size == 0:
            return None, None

        return (fmt.oround(np.min(finite), order=2, toward=0),
                fmt.oround(np.max(finite), order=2, toward=1))

    def field_limits(self, field: str, field_type: str|None=None):
        """Plot limits for a field *as it will actually be drawn*.

        For an unnormalized field these are the stored ``plot_min``/
        ``plot_max`` column attributes -- the values the user can edit on the
        Styling and Field Viewer pages, and which persist with the project.

        A normalized field has no column of its own: ``get_map_data``
        divides by the reference value on the fly, so there is no stored pair
        to read and the unnormalized one is wrong by a factor of the
        reference value. Those limits are therefore recomputed from the
        normalized array, rounded exactly as ``prep_data`` rounds the stored
        pair. Going through ``get_map_data`` (rather than scaling the stored
        limits arithmetically) keeps the limits in step with whatever that
        function does to the values, including a change of reference
        chemistry.

        Parameters
        ----------
        field : str
            Column name in ``self.processed``.
        field_type : str, optional
            The field type the axis is set to, e.g. ``'Analyte'`` or
            ``'Analyte (normalized)'``. Only the normalized variants change
            the result. By default None, i.e. treat as unnormalized.

        Returns
        -------
        tuple
            ``(min, max)``, either of which may be None when unavailable.
        """
        if not field or field not in self.processed.columns:
            return None, None

        if not field_type or 'normalized' not in field_type:
            return (self.processed.get_attribute(field, 'plot_min'),
                    self.processed.get_attribute(field, 'plot_max'))

        array = self.get_map_data(field, field_type=field_type)['array'].values
        return self.rounded_limits(array)

    def positive_minimum(self, field: str, field_type: str|None=None):
        """Smallest strictly positive plotted value of a field, or None.

        A log scale cannot display a non-positive lower bound, so this
        supplies the replacement. It reads the same values the plot draws,
        which for a normalized field type is *not* the stored column.
        """
        if not field or field not in self.processed.columns:
            return None

        if field_type and 'normalized' in field_type:
            values = self.get_map_data(field, field_type=field_type)['array'].values
        else:
            values = self.processed[field].values

        values = np.asarray(values, dtype=float)
        positive = values[np.isfinite(values) & (values > 0)]

        return float(np.min(positive)) if positive.size else None

    def get_processed_data(self, field_types=('Analyte', 'Ratio')):
        """Gets the processed data for analysis

        Builds a matrix from columns flagged for inclusion via the ``use``
        and ``use_normalized`` column attributes, across `field_types`. Each
        included column is built via ``get_map_data()`` -- the same function
        plots use -- so analysis values (norm scaling, reference-chemistry
        normalization) always match what's shown on screen. A column flagged
        both ``use`` and ``use_normalized`` is included as two separate
        columns (the normalized one suffixed ``' (normalized)'``) so they
        don't collide as separate analysis inputs.

        Parameters
        ----------
        field_types : tuple of str, optional
            ``data_type`` values to include, by default ``('Analyte', 'Ratio')``

        Returns
        -------
        pandas.DataFrame
            Filtered/normalized data used for analysis
        list
            Column names included (matches the DataFrame's columns)
        """
        if self.sample_id == '':
            return

        columns = {}
        for field_type in field_types:
            for field in self.processed.match_attributes({'data_type': field_type, 'use': True}):
                norm = self.processed.get_attribute(field, 'norm')
                columns[field] = self.get_map_data(field, field_type=field_type, norm=norm)['array'].values

            normalized_field_type = f'{field_type} (normalized)'
            for field in self.processed.match_attributes({'data_type': field_type, 'use_normalized': True}):
                norm = self.processed.get_attribute(field, 'norm')
                array = self.get_map_data(field, field_type=normalized_field_type, norm=norm)['array'].values
                if np.isnan(array).all():
                    # can't normalize (e.g. no matching reference-chemistry value) --
                    # drop the column rather than let one all-NaN column zero out
                    # every row of every other selected column via nan_mask below.
                    continue
                # avoid name collision when both the raw and normalized variant are selected
                col_name = f'{field} (normalized)' if field in columns else field
                columns[col_name] = array

        use_fields = list(columns.keys())
        df = pd.DataFrame(columns, index=self.processed.index)

        # Combine the two masks to create a final mask
        nan_mask = df.notna().all(axis=1) if use_fields else pd.Series(True, index=self.processed.index)

        # mask nan values and add to self.mask
        self.mask = self.mask & nan_mask.values

        return df, use_fields
    
    # extracts data for scatter plot
    def get_vector(self, field_type: str, field: str, norm: str='linear', processed: bool=True):
        """Creates a dictionary of values for plotting

        Parameters
        ----------
        field_type : str
            Type of field to plot. Types include 'Analyte', 'Ratio', 'PCA', 'Cluster', 'Cluster score',
            'Special', 'Calculated'. By default `'Analyte'`
        field : str
            Name of field to plot. By default `None`.
        norm : str, optional
            Scale data as linear, log, etc. based on stored norm.  If scale_data is `False`, the
            data are returned with a linear scale.  By default `'linear'`.
        processed : bool, optional
            If `True`, use processed data.  If `False`, use raw data.  By default `True`.

        Returns
        -------
        dict
            Dictionary with array and additional relevant plot data, contains
            'field', 'type', 'label', and 'array'.
        """
        # initialize dictionary
        value_dict = {'type': field_type, 'field': field, 'label': None, 'array': None}

        if field == '':
            return value_dict

        # add label
        unit = self.processed.get_attribute(field, 'unit')
        if unit is None:
            value_dict['label'] = value_dict['field']
        else:
            value_dict['label'] = value_dict['field'] + ' (' + unit + ')'

        # add array
        df = self.get_map_data(field=field, field_type=field_type, norm='linear', processed=processed)
        value_dict['array'] = df['array'][self.mask].values if not df.empty else []

        return value_dict

    def auto_scale(self, sample_id: str, field: str, update: bool=False):
        """Auto-scales pixel values in map

        Executes on ``MainWindow.toolButtonAutoScale`` click.

        Outliers can make it difficult to view the variations of values within a map.
        This is a larger problem for linear scales, but can happen when log-scaled. Auto-
        scaling the data clips the values at a lower and upper bound.  Auto-scaling may be
        acceptable as minerals that were not specifically calibrated can have erroneously
        high or low (even negative) values.

        Parameters
        ----------
        sample_id : str
            Sample identifier
        field : str
            Field to change the auto scale, by default None
        update : bool, optional
            Update auto scale parameters, by default, False
        """
        if '/' in field:
            analyte_1, analyte_2 = field.split(' / ')
        else:
            analyte_1 = field
            analyte_2 = None

        lb = self.data_min_quantile
        ub = self.data_max_quantile
        d_lb = self.data_min_diff_quantile
        d_ub = self.data_max_diff_quantile
        auto_scale = self.auto_scale_flag

        if auto_scale and not update:
            #reset to default auto scale values
            lb = 0.05
            ub = 99.5
            d_lb = 99
            d_ub = 99

            self.data_min_quantile = lb
            self.data_max_quantile = ub
            self.data_min_diff_quantile.value = d_lb
            self.data_max_diff_quantile = d_ub
            self.auto_scale_flag = True

        elif not auto_scale and not update:
            # show unbounded plot when auto scale switched off
            lb = 0
            ub = 100
            self.data_min_quantile = lb
            self.data_max_quantile = ub
            self.data_min_diff_quantile.setEnabled(False)
            self.auto_scale_flag = False

        # if update is true
        if analyte_1 and not analyte_2:
            if (self.apply_outlier_to_all):
                # Apply to all analytes in sample
                columns = self.processed.columns

                # clear existing plot info from tree to ensure saved plots using most recent data
                for tree in ['Analyte', 'Analyte (normalized)', 'Ratio', 'Ratio (normalized)']:
                    self.plot_tree.clear_tree_data(tree)
            else:
                columns = analyte_1

            # update column attributes
            self.processed.set_attribute(columns, 'auto_scale', auto_scale)
            self.processed.set_attribute(columns, 'upper_bound', ub)
            self.processed.set_attribute(columns, 'lower_bound', lb)
            self.processed.set_attribute(columns, 'diff_upper_bound', d_ub)
            self.processed.set_attribute(columns, 'diff_lower_bound', d_lb)
            self.processed.set_attribute(columns, 'negative_method', self.comboBoxNegativeMethod.currentText())

            # update data with new auto-scale/negative handling
            self.prep_data(sample_id)
            

        # else:
        #     if self.apply_outlier_to_all:
        #         # Apply to all ratios in sample
        #         self.processed['ratio_info']['auto_scale'] = auto_scale
        #         self.processed['ratio_info']['upper_bound']= ub
        #         self.processed['ratio_info']['lower_bound'] = lb
        #         self.processed['ratio_info']['d_l_bound'] = d_lb
        #         self.processed['ratio_info']['d_u_bound'] = d_ub
        #         self.prep_data(sample_id)
        #     else:
        #         self.processed['ratio_info'].loc[ (self.processed['ratio_info']['Analyte_1']==analyte_1)
        #                                     & (self.processed['ratio_info']['Analyte_2']==analyte_2),'auto_scale']  = auto_scale
        #         self.processed['ratio_info'].loc[ (self.processed['ratio_info']['Analyte_1']==analyte_1)
        #                                     & (self.processed['ratio_info']['Analyte_2']==analyte_2),
        #                                     ['upper_bound','lower_bound','d_l_bound', 'd_u_bound']] = [ub,lb,d_lb, d_ub]
        #         self.prep_data(sample_id, analyte_1,analyte_2)
        return True  # User chose to proceed


    # # -------------------------------
    # # Filter functions
    # # -------------------------------
    # def apply_filters(self, fullmap=False):
    #     """Applies filter to map data

    #     Applies user specified data filters to mask data for analysis and calls ``MainWindow.update_SV`` to update the current figure.
    #     Updates mask for the current sample whenever the crop (axis), filter, polygon, or cluster mask changes.
    #     Updates figure if the *Single View* canvas is active.

    #     Parameters
    #     ----------
    #     fullmap : bool, optional
    #         If ``True``, filters are ignored, otherwise the map is filtered, by default ``False``
    #     """
    #     #reset all masks in current sample id
    #     sample_id = self.app_data.sample_id

    #     # remove all masks
    #     if fullmap:
    #         #user clicked on Map viewable
    #         self.actionFilterToggle.setChecked(False)
    #         self.actionPolygonMask.setChecked(False)
    #         self.actionClusterMask.setChecked(False)

    #         self.actionClearFilters.setEnabled(False)
    #         self.actionFilterToggle.setEnabled(False)
    #         self.actionPolygonMask.setEnabled(False)
    #         self.actionClusterMask.setEnabled(False)

    #         self.data[sample_id].mask = np.ones_like(self.data[sample_id].mask, dtype=bool)
    #         return

    #     # apply interval filters
    #     if self.actionFilterToggle.isChecked():
    #         filter_mask = self.data[sample_id].filter_mask
    #     else:
    #         filter_mask = np.ones_like( self.data[sample_id].mask, dtype=bool)

    #     # apply polygon filters
    #     if self.actionPolygonMask.isChecked():
    #         polygon_mask = self.data[sample_id].polygon_mask
    #     else:
    #         polygon_mask = np.ones_like( self.data[sample_id].mask, dtype=bool)

    #     # apply cluster mask
    #     if self.actionClusterMask.isChecked():
    #         # apply map mask
    #         cluster_mask = self.data[sample_id].cluster_mask
    #     else:
    #         cluster_mask = np.ones_like( self.data[sample_id].mask, dtype=bool)

    #     self.data[sample_id].mask = filter_mask & polygon_mask & cluster_mask

    #     # if single view is active
    #     if self.canvasWindow.currentIndex() == self.tab_dict['sv']:
    #         # trigger update to plot
    #         self.schedule_update()

    # # Field filter functions
    # # -------------------------------
    # def apply_field_filters(self, update_plot=True):
    #     """Creates the field filter for masking data

    #     Updates ``MainWindow.data[sample_id].filter_mask`` and if ``update_plot==True``, updates ``MainWindow.data[sample_id].mask``.

    #     Parameters
    #     ----------
    #     update_plot : bool, optional
    #         If true, calls ``MainWindow.apply_filters`` which also calls ``MainWindow.update_SV``, by default True
    #     """        
    #     sample_id = self.app_data.sample_id

    #     # create array of all true
    #     self.data[sample_id].filter_mask = np.ones_like(self.data[sample_id].mask, dtype=bool)

    #     # remove all masks
    #     self.actionClearFilters.setEnabled(True)
    #     self.actionFilterToggle.setEnabled(True)
    #     self.actionFilterToggle.setChecked(True)

    #     # apply interval filters
    #     #print(self.data[sample_id].filter_df)
    #     self.data[self.app_data.sample_id].apply_field_filters()

    #     if update_plot:
    #         self.apply_filters(fullmap=False)

    # # Polygon mask functions
    # # -------------------------------
    # def apply_polygon_mask(self, update_plot=True):
    #     """Creates the polygon mask for masking data

    #     Updates ``MainWindow.data[sample_id].polygon_mask`` and if ``update_plot==True``, updates ``MainWindow.data[sample_id].mask``.

    #     Parameters
    #     ----------
    #     update_plot : bool, optional
    #         If true, calls ``MainWindow.apply_filters`` which also calls ``MainWindow.update_SV``, by default True
    #     """        
    #     sample_id = self.app_data.sample_id

    #     # create array of all true
    #     self.data[sample_id].polygon_mask = np.ones_like(self.data[sample_id].mask, dtype=bool)

    #     # remove all masks
    #     self.actionClearFilters.setEnabled(True)
    #     self.actionPolygonMask.setEnabled(True)
    #     self.actionPolygonMask.setChecked(True)

    #     # apply polygon mask
    #     # Iterate through each polygon in self.polygons[self.main_window.sample_id]
    #     for row in range(self.tableWidgetPolyPoints.rowCount()):
    #         #check if checkbox is checked
    #         checkBox = self.tableWidgetPolyPoints.cellWidget(row, 4)

    #         if checkBox.isChecked():
    #             pid = int(self.tableWidgetPolyPoints.item(row,0).text())

    #             polygon_points = self.polygon.polygons[sample_id][pid].points
    #             polygon_points = [(x,y) for x,y,_ in polygon_points]

    #             # Convert the list of (x, y) tuples to a list of points acceptable by Path
    #             path = Path(polygon_points)

    #             # Create a grid of points covering the entire array
    #             # x, y = np.meshgrid(np.arange(self.array.shape[1]), np.arange(self.array.shape[0]))

    #             points = pd.concat([self.data[sample_id].processed['X'], self.data[sample_id].processed['Y']] , axis=1).values
    #             # Use the path to determine which points are inside the polygon
    #             inside_polygon = path.contains_points(points)

    #             # Reshape the result back to the shape of self.array
    #             inside_polygon_mask = np.array(inside_polygon).reshape(self.data[self.app_data.sample_id].array_size, order =  'C')
    #             inside_polygon = inside_polygon_mask.flatten('F')
    #             # Update the polygon mask - include points that are inside this polygon
    #             self.data[sample_id].polygon_mask &= inside_polygon

    #             #clear existing polygon lines
    #             #self.polygon.clear_lines()

    #     if update_plot:
    #         self.apply_filters(fullmap=False)

    # # Cluster mask functions
    # # -------------------------------
    # def apply_cluster_mask(self, inverse=False, update_plot=True):
    #     """Creates a mask from selected clusters

    #     Uses selected clusters in ``MainWindow.cluster_table`` to create a mask (or inverse mask).  Masking is controlled
    #     clicking either ``MainWindow.toolButtonGroupMask`` or ``MainWindow.toolButtonGroupMaskInverse``.  The masking can be turned
    #     on or off by changing the checked state of ``MainWindow.actionClusterMask`` on the *Left Toolbox \\ Filter Page*.

    #     Updates ``MainWindow.data[sample_id].cluster_mask`` and if ``update_plot==True``, updates ``MainWindow.data[sample_id].mask``.

    #     Parameters
    #     ----------
    #     inverse : bool, optional
    #         Inverts selected clusters to define the mask when ``MainWindow.toolButtonGroupMaskInverse`` is clicked, otherwise
    #         the selected clusers are used to define the mask when ``MainWindow.toolButtonGroupMask`` is clicked, by default False
    #     update_plot : bool, optional
    #         If true, calls ``MainWindow.apply_filters`` which also calls ``MainWindow.update_SV``, by default True
    #     """
    #     sample_id = self.app_data.sample_id

    #     method = self.app_data.cluster_dict['active method']
    #     selected_clusters = self.app_data.cluster_dict[method]['selected_clusters']

    #     # Invert list of selected clusters
    #     if not inverse:
    #         selected_clusters = [cluster_idx for cluster_idx in range(self.app_data.cluster_dict[method]['n_clusters']) if cluster_idx not in selected_clusters]

    #     # create boolean array with selected_clusters == True
    #     cluster_group = self.data[sample_id].processed.loc[:,method]
    #     ind = np.isin(cluster_group, selected_clusters)
    #     self.data[sample_id].cluster_mask = ind

    #     self.actionClearFilters.setEnabled(True)
    #     self.actionClusterMask.setEnabled(True)
    #     self.actionClusterMask.setChecked(True)

    #     self.update_cluster_flag = True

    #     if update_plot:
    #         self.apply_filters(fullmap=False)

    # ==========================================
    # ANNOTATION MANAGEMENT METHODS
    # ==========================================
    
    # ------------------------------------------------------------------
    # Map annotations
    # ------------------------------------------------------------------
    # One flat, sample-wide list. A record is plain JSON-ready data so the
    # project can persist it verbatim (see `export_processing_state`):
    #
    #   {'id':       str,
    #    'type':     'text' | 'line',
    #    'position': [[x, y]] for text, [[x1, y1], [x2, y2]] for a line,
    #    'text':     str,                       -- the label drawn
    #    'style':    {'color': str, 'font_size': float, 'line_width': float},
    #    'visible':  bool,
    #    'created_at': str, 'modified_at': str} -- ISO-8601
    #
    # Positions are stage coordinates in µm, the axes every map of this
    # sample shares. Matplotlib artists are *not* stored here; each canvas
    # draws its own from these records and throws them away with itself.

    def add_map_annotation(self, annotation_data):
        """Add an annotation to this sample's map layer.

        Parameters
        ----------
        annotation_data : dict
            A record as described above. An ``id`` is assigned if absent,
            and the timestamps are set here.

        Returns
        -------
        dict
            The stored record -- the same object, so the caller can keep
            its ``id``.
        """
        annotation_data.setdefault('id', self._generate_annotation_id())
        annotation_data.setdefault('visible', True)
        now = datetime.now().isoformat(timespec='seconds')
        annotation_data.setdefault('created_at', now)
        annotation_data['modified_at'] = now

        self.map_annotations.append(annotation_data)
        self.mapAnnotationsChanged.emit()
        return annotation_data

    def get_map_annotations(self):
        """Every annotation in this sample's map layer, in creation order.

        Returns
        -------
        list of dict
            The live list -- callers that mutate records should go through
            `update_map_annotation` so the change is announced.
        """
        return self.map_annotations

    def get_map_annotation(self, annotation_id):
        """One annotation by id, or None.

        Returns
        -------
        dict or None
        """
        return next((a for a in self.map_annotations if a['id'] == annotation_id), None)

    def update_map_annotation(self, annotation_id, updates):
        """Change an annotation's text, style or visibility.

        Parameters
        ----------
        annotation_id : str
        updates : dict
            Keys to merge into the record.

        Returns
        -------
        bool
            Whether a matching annotation was found.
        """
        annotation = self.get_map_annotation(annotation_id)
        if annotation is None:
            return False
        annotation.update(updates)
        annotation['modified_at'] = datetime.now().isoformat(timespec='seconds')
        self.mapAnnotationsChanged.emit()
        return True

    def remove_map_annotation(self, annotation_id):
        """Delete one annotation from the layer.

        Returns
        -------
        bool
            Whether a matching annotation was found.
        """
        remaining = [a for a in self.map_annotations if a['id'] != annotation_id]
        if len(remaining) == len(self.map_annotations):
            return False
        self.map_annotations = remaining
        self.mapAnnotationsChanged.emit()
        return True

    def clear_map_annotations(self):
        """Delete every annotation in the layer."""
        if not self.map_annotations:
            return
        self.map_annotations = []
        self.mapAnnotationsChanged.emit()

    # --- the same, per plot -------------------------------------------
    # Same record shape, same signal; only the bucket differs. Kept as
    # separate methods rather than a `key=None` parameter so a caller
    # cannot silently put a scatter annotation into the shared map layer
    # by passing the wrong thing.

    def add_plot_annotation(self, plot_key, annotation_data):
        """Add an annotation to one plot's own list.

        Parameters
        ----------
        plot_key : str
            From `src.tree.PlotRegistry.plot_key`.
        annotation_data : dict
            A record as described above.

        Returns
        -------
        dict
            The stored record.
        """
        annotation_data.setdefault('id', self._generate_annotation_id())
        annotation_data.setdefault('visible', True)
        now = datetime.now().isoformat(timespec='seconds')
        annotation_data.setdefault('created_at', now)
        annotation_data['modified_at'] = now

        self.plot_annotations.setdefault(plot_key, []).append(annotation_data)
        self.mapAnnotationsChanged.emit()
        return annotation_data

    def get_plot_annotations(self, plot_key):
        """One plot's annotations, in creation order.

        Returns
        -------
        list of dict
            Empty if that plot has none; no entry is created for it.
        """
        return self.plot_annotations.get(plot_key, [])

    def get_plot_annotation(self, plot_key, annotation_id):
        """One annotation of one plot by id, or None."""
        return next((a for a in self.get_plot_annotations(plot_key)
                     if a['id'] == annotation_id), None)

    def update_plot_annotation(self, plot_key, annotation_id, updates):
        """Change one plot annotation's text, position, style or visibility.

        Returns
        -------
        bool
            Whether a matching annotation was found.
        """
        annotation = self.get_plot_annotation(plot_key, annotation_id)
        if annotation is None:
            return False
        annotation.update(updates)
        annotation['modified_at'] = datetime.now().isoformat(timespec='seconds')
        self.mapAnnotationsChanged.emit()
        return True

    def remove_plot_annotation(self, plot_key, annotation_id):
        """Delete one annotation from one plot.

        Returns
        -------
        bool
            Whether a matching annotation was found.
        """
        existing = self.plot_annotations.get(plot_key)
        if not existing:
            return False
        remaining = [a for a in existing if a['id'] != annotation_id]
        if len(remaining) == len(existing):
            return False
        # Drop the key with its last annotation, so an empty list is never
        # saved and `plot_annotations` stays a record of plots that
        # actually have some.
        if remaining:
            self.plot_annotations[plot_key] = remaining
        else:
            del self.plot_annotations[plot_key]
        self.mapAnnotationsChanged.emit()
        return True

    def _generate_annotation_id(self):
        """Generate unique annotation ID."""
        return str(uuid.uuid4())[:8]  # Short unique ID


@auto_log_methods(logger_key='Data')
class LaserSampleObj(SampleObj):
    """Class for laser ablation sample data and operations

    Inherits from ``SampleObj``
    
    Attributes
    ----------
    sample_id : str
        Sample identifier
        file_path : str
        Path to data file
    outlier_method : str
        Method for removing outliers
    negative_method : str
        Method for handling negative values
    smoothing_method : str, optional
        Method for smoothing data, by default None
    ref_chem : dict, optional
        Reference chemistry, by default None
    ui : MainWindow, optional
        Main window instance, by default None
    polygon : dict
        Dictionary of polygon masks
    profile : dict
        Dictionary of profiles
    filter_df : pandas.DataFrame
        DataFrame of field filters
    spotdata : AttributeDataFrame
        DataFrame of spot data
    """
    def __init__(self, sample_id, file_path, outlier_method, negative_method, smoothing_method=None, ref_chem=None, ui=None):
        super().__init__(sample_id, file_path, outlier_method, negative_method, smoothing_method=smoothing_method, ui=ui)
        self.ui = ui
        self.logger_key = 'Data'

        self._current_field = None
        self._ref_chem = ref_chem

        self.polygon = {}
        self.profile = {}

        # filter dataframe
        self.filter_df = pd.DataFrame()
        self.filter_df = pd.DataFrame(columns=['use', 'field_type', 'field', 'norm', 'min', 'max', 'operator', 'persistent'])

        self.spotdata = AttributeDataFrame()

        self.reset_data()

    @property
    def ref_chem(self):
        """dict : Reference chemistry"""
        return self._ref_chem

    @ref_chem.setter
    def ref_chem(self, d):
        self._ref_chem = d

@auto_log_methods(logger_key='Data')
class XRFSampleObj(SampleObj):
    """Class for XRF sample data and operations
    
    Inherits from ``SampleObj``

    Attributes
    ----------
    sample_id : str
        Sample identifier
    file_path : str
        Path to data file
    outlier_method : str
        Method for removing outliers
    negative_method : str
        Method for handling negative values
    smoothing_method : str, optional
        Method for smoothing data, by default None
    ui : MainWindow, optional
        Main window instance, by default None
    """
    def __init__(self, sample_id, file_path, outlier_method, negative_method, smoothing_method=None, ui=None):
        super().__init__(sample_id, file_path, outlier_method, negative_method, smoothing_method=smoothing_method, ui=ui)
        self.ui = ui
        self.logger_key = 'Data'