import assert from "node:assert/strict";
import test from "node:test";
import {
  THEME_STORAGE_KEY,
  THEMES,
  applyTheme,
  isThemeId,
  readTheme,
  setAmbientSeed,
  setTheme,
  subscribeTheme,
} from "../src/theme.ts";

function fakeStorage(values = {}) {
  const map = new Map(Object.entries(values));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
  };
}

function fakeRoot() {
  const props = new Map();
  return {
    dataset: {},
    style: {
      setProperty(name, value) {
        props.set(name, value);
      },
      getPropertyValue(name) {
        return props.get(name) ?? "";
      },
    },
  };
}

test("isThemeId accepts only supported theme identifiers", () => {
  for (const id of THEMES) {
    assert.equal(isThemeId(id), true);
  }
  for (const bad of ["", "dark", "light", "ARCHIVIO", null, undefined, 42, {}]) {
    assert.equal(isThemeId(bad), false);
  }
});

test("readTheme returns stored theme or falls back to default", () => {
  assert.equal(readTheme(fakeStorage()), "default");
  assert.equal(readTheme(null), "default");

  for (const id of THEMES) {
    assert.equal(readTheme(fakeStorage({ [THEME_STORAGE_KEY]: id })), id);
  }

  assert.equal(readTheme(fakeStorage({ [THEME_STORAGE_KEY]: "unknown" })), "default");

  const broken = {
    getItem() {
      throw new Error("storage blocked");
    },
  };
  assert.equal(readTheme(broken), "default");
});

test("applyTheme writes data-theme for every theme including default", () => {
  const root = fakeRoot();
  for (const id of THEMES) {
    applyTheme(id, root);
    assert.equal(root.dataset.theme, id);
  }
  assert.doesNotThrow(() => applyTheme("console", null));
});

test("setTheme notifies subscribers and stops after unsubscribe", () => {
  let calls = 0;
  const unsubscribe = subscribeTheme(() => {
    calls += 1;
  });

  setTheme("archivio");
  setTheme("console");
  assert.equal(calls, 2);

  // Invalid theme ids are ignored without notifying subscribers.
  setTheme("invalid");
  assert.equal(calls, 2);

  unsubscribe();
  setTheme("vetro");
  assert.equal(calls, 2);

  // Restore clean default state for any subsequent tests.
  setTheme("default");
});

test("setAmbientSeed sets deterministic ambient tokens and restores defaults on null", () => {
  const root = fakeRoot();

  setAmbientSeed(null, root);
  const defaultPrimary = root.style.getPropertyValue("--ff-ambient-1");
  const defaultSecondary = root.style.getPropertyValue("--ff-ambient-2");
  assert.equal(defaultPrimary, "#2d478e");
  assert.equal(defaultSecondary, "#141d3d");

  setAmbientSeed(3, root);
  const numPrimary = root.style.getPropertyValue("--ff-ambient-1");
  const numSecondary = root.style.getPropertyValue("--ff-ambient-2");
  assert.match(numPrimary, /^#[0-9a-f]{6}$/i);
  assert.match(numSecondary, /^#[0-9a-f]{6}$/i);
  assert.notEqual(numPrimary, defaultPrimary);

  // Same seed always produces the same ambient pair.
  setAmbientSeed("album-kind-of-blue", root);
  const strPrimary = root.style.getPropertyValue("--ff-ambient-1");
  const strSecondary = root.style.getPropertyValue("--ff-ambient-2");
  setAmbientSeed("album-kind-of-blue", root);
  assert.equal(root.style.getPropertyValue("--ff-ambient-1"), strPrimary);
  assert.equal(root.style.getPropertyValue("--ff-ambient-2"), strSecondary);

  // Passing null restores the default deep indigo ambient.
  setAmbientSeed(null, root);
  assert.equal(root.style.getPropertyValue("--ff-ambient-1"), defaultPrimary);
  assert.equal(root.style.getPropertyValue("--ff-ambient-2"), defaultSecondary);

  assert.doesNotThrow(() => setAmbientSeed(1, null));
});
