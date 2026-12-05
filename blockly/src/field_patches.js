/**
 * Patches applied to Blockly before any block is defined.
 *
 * Dropdowns: most LaME dropdowns are filled asynchronously from Python
 * (field types, fields, sample IDs, saved lists), and only once data has been
 * loaded. Stock FieldDropdown rejects any value that is not one of its current
 * options, so a saved workflow opened before its data was loaded lost every
 * such selection ("Cannot set the dropdown's value to an unavailable option").
 * Here a dropdown accepts any value and lists the current value among its
 * options until the real options arrive.
 */
import * as Blockly from 'blockly/core';

const proto = Blockly.FieldDropdown.prototype;
const originalGetOptions = proto.getOptions;

proto.getOptions = function (useCache) {
    const options = originalGetOptions.call(this, useCache);
    const value = this.value_;
    if (value === null || value === undefined || value === '') return options;
    if (options.some(option => option[1] === value)) return options;
    return [...options, [String(value), value]];
};

proto.doClassValidation_ = function (newValue) {
    return (newValue === null || newValue === undefined) ? null : newValue;
};
