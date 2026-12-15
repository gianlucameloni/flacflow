import assert from "node:assert/strict";
import test from "node:test";
import { GROUPS, resolveTarget, sectionsOf, targetKey } from "../src/pages/settingsSections.ts";

test("every settings section can be linked and restored from storage", () => {
  for (const group of GROUPS) {
    for (const section of sectionsOf(group)) {
      const expected = { group, section };
      assert.deepEqual(resolveTarget(group, section), expected);
      assert.deepEqual(resolveTarget(targetKey(expected)), expected);
    }
  }
});

test("old settings links and invalid targets", () => {
  assert.deepEqual(resolveTarget("fields"), { group: "albums", section: "tags" });
  assert.deepEqual(resolveTarget("system", "unknown"), { group: "system", section: "language" });
  assert.equal(resolveTarget("missing"), null);
  assert.equal(resolveTarget(undefined), null);
});
