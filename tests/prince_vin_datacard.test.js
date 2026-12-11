const assert = require("node:assert/strict");
const {parseFactoryCard} = require("../static/js/prince_vin_decoder.js");
const vin = "WDD2211561A123456";
const base = "FIN: " + vin + "\n";
assert.deepEqual(parseFactoryCard(base + "Model year: 2008\nPaint 1: Black (040)\nEngine: 272965 30 123456\nPlate: ABC-123XY\nOdometer: 12345", vin),
    {year:"2008", colour:"Black (040)", engine_number:"272965 30 123456"});
assert.deepEqual(parseFactoryCard(base + "Production date: 2008-01-01\nEngine number: 272\nExterior colour: Silver", vin), {colour:"Silver"});
assert.throws(() => parseFactoryCard(base + "Paint 1: Blue", "WDD2211561A654321"), /same VIN/);
assert.throws(() => parseFactoryCard(base + "VIN: WDD2211561A654321\nPaint 1: Blue", vin), /same VIN/);
assert.throws(() => parseFactoryCard(base + "Paint 1: Black\nPaint 1: Silver\nEngine number: 272", vin), /No supported/);
assert.throws(() => parseFactoryCard(base + "Production date: 2009-01-01\nPlate: ABC-123XY", vin), /No supported/);
console.log("Factory card tests passed");
