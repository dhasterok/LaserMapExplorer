Workflow Method Design (WMD)
****************************

*LaME* makes it simple to develop processing and analysis workflows for running on multiple samples.  Workflows can be designed directly with the Workflow Design Tool, or your actions on a sample can be recorded to produce a workflow that can then be applied to other samples.  The workflows can be shared between users, making it an easy way to share methods and develop best practices.  This set of design tools can save time when working with many samples and be a convenient way to document processing and analysis methods for publication.

Installation
============

The WMD tool requires Google's Blockly javascript library. Follow these steps to set up the workflow functionality:

1. Clone the latest version of LaME::

    git clone https://github.com/dhasterok/LaserMapExplorer/

2. Navigate to the blockly directory::

    cd LaserMapExplorer/blockly

3. Remove the existing node_modules folder if present

4. Install dependencies::

    npm install

5. Build the blockly bundle::

    npx webpack --config webpack.config.js

A successful build will show output listing various modules and assets.

Getting Started
===============

Basic Workflow Creation:

1. Open the Workflow window from the toolbar (**Workflow**)
2. Use the Block Palette to find analysis functions
3. Drag blocks to the Workspace, starting with a **load files from directory** (or **load sample**) block
4. Connect blocks to create processing sequences
5. Test your workflow on a small dataset
6. Save and share successful workflows

Interface Overview
------------------
- Block Palette: Contains available analytical blocks
- Workspace: Area for assembling workflow blocks
- Code panel: The Python generated from the workspace, updated as you edit (toggle with **Show/Hide Code**)
- Status label: Progress and errors from the last run

Running Workflows
=================

- **Run** executes the whole workspace. Every run starts fresh: the workflow loads its
  own data from the load block (it does not use or change the samples open in the main
  window), and global settings go back to their defaults. Steps that modify data, such
  as pixel dimensions or axis swaps, therefore apply once per run rather than compounding.
- **Double-click** a block to run just that block (including anything nested inside it,
  but not the blocks below it) against the workflow's current state. Double-clicking the
  load block is the quickest way to fill the sample and field dropdowns before choosing
  values in the blocks that follow.
- A **save plot** block inside a loop adds the loop's sample and/or field to the file
  name (e.g. ``map_RM03_Fe57.png``) so each iteration keeps its own file.
- With **Record notes** on, figures are saved under the workflow's data folder.
- If a step fails, the run stops and the status label shows the error and the line of
  generated code where it happened; the full traceback goes to the Logger.
- **Display figures** (Global Settings) shows each plot in a viewer with continue, skip
  and stop buttons. Turn it off to run without stopping at every plot.
- **Record notes** (Global Settings) writes each step of the run to the Notes dock.

Styling blocks
--------------

The styling blocks under a plot are filled in with that plot's defaults. Only the values
you change are applied when the workflow runs; the rest keep following each sample's own
defaults. For example, axis limits you leave alone still fit every sample in a
**loop over samples**.

Loops
-----

- **Loop over samples** runs the blocks inside once for each loaded sample, selecting each in turn.
- **Loop over fields** runs the blocks inside once for each field of the chosen type. **Plot Map**
  and **Histogram** blocks inside the loop plot the loop's current field.

Saving and recording
--------------------

Workflows are saved as JSON files (**Save**/**Open** in the Workflow window, or the
Workflow menu). Opening a saved workflow keeps its selections (samples, fields, lists)
even before any data is loaded.

With **Capture** on, sample changes and field maps you make in the main window are added
to the project's active workflow file as a connected sequence. It starts with a
**load files from directory** block for the sample's folder, so the recorded workflow can
be run as-is. Capture works whether or not the Workflow window is open, and it never
replaces unsaved edits in an open window.

Debugging the Blockly page
--------------------------

Set ``LAME_BLOCKLY_DEBUG=1`` before starting *LaME* to enable Chrome DevTools for the
workflow page at http://127.0.0.1:9222.