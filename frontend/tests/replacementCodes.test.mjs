import assert from "node:assert/strict";
import { test } from "node:test";
import { formatCodes, parseCodes } from "../src/components/replacementCodes.ts";

test("replacement codes preserve whitespace, sequences, astral characters and removal", () => {
  assert.equal(formatCodes(" ／🎵"), "U+0020 U+FF0F U+1F3B5");
  assert.equal(parseCodes(" 0020 u+ff0f  U+1F3B5 "), " ／🎵");
  assert.equal(parseCodes(""), "");
  assert.equal(formatCodes(""), "");
});

test("reject malformed codes, surrogates, controls and path separators", () => {
  for (const token of ["U+", "U+GGGG", "U+FF0F X", "U+110000", "D800", "DFFF", "0000", "000A", "007F", "002F", "005C"]) {
    assert.equal(parseCodes(token), null, token);
  }
});
