import { test } from "node:test";
import assert from "node:assert/strict";
import { compose, knownVariants, layoutVariants, spacedJoin, splitOn, divide, occurrences, people, confirmLayout, setVariant } from "../src/components/albumCreditDraft.ts";

const person = (id, extra = {}) => ({ tag: "ARTIST", index: 0, original: "陣内一真", parts: ["陣内一真"], names: ["陣内一真"], joins: [], international: [""], track_ids: [id], ...extra });

test("literal separators preserve roles and punctuation within band names", () => {
  const title = "Earth, Wind & Fire feat. Stevie Wonder";
  const layout = splitOn(title, "feat.");
  assert.deepEqual(layout.names, ["Earth, Wind & Fire", "Stevie Wonder"]);
  assert.deepEqual(layout.joins, [" feat. "]);
  assert.equal(compose(layout), title);
  assert.deepEqual(divide(["Earth", ", ", "Wind", " & ", "Fire", " feat. ", "Stevie Wonder"], [5]), layout);
});

test("homonyms with different IDs remain distinct and variants cannot leak", () => {
  const rows = occurrences([person(1, {external_ids:["A"]}), person(2, {external_ids:["B"]})], []);
  const identities = people(rows);
  assert.equal(identities.length, 2);
  assert.ok(identities.every((identity) => identity.ambiguous));
  const edits = setVariant(rows, identities[0], "Kazuma");
  assert.deepEqual(edits.map(e => e.track_ids), [[1]]);
});

test("catalog evidence applies only in its original scope and manual edits remove the association", () => {
  const credits = [person(1), person(2, {tag:"ALBUMARTIST"})];
  const rows = occurrences(credits, []);
  const chosen = setVariant(rows, people(rows)[0], "Kazuma Jinnouchi", (row) => row.track === 1 ? "candidate" : undefined);
  assert.deepEqual(chosen[0].variant_sources, ["candidate"]);
  assert.equal(chosen[1].variant_sources, undefined);
  const updated = occurrences(credits, chosen);
  const manual = setVariant(updated, people(updated)[0], "Kazuma");
  assert.ok(manual.every((edit) => !edit.variant_sources));
});

test("manual order moves known variants with the person and never uses their previous position", () => {
  const pair = person(1, { names: ["陣内一真", "RADWIMPS"], joins: [" × "], international: ["Kazuma", ""], confirmed: true });
  const rows = occurrences([pair], []);
  const [edit] = confirmLayout(rows, new Set([rows[0].key]), { names: ["RADWIMPS", "陣内一真"], joins: [" × "] }, false);
  assert.deepEqual(edit.international, ["", "Kazuma"]);
  assert.equal(compose(edit, edit.international), "RADWIMPS × Kazuma");
});

test("manual joins use conventional spacing only for known separators", () => {
  for (const [input, expected] of [
    [",", ", "], [" , ", ", "], [";", "; "], ["&", " & "], ["feat.", " feat. "],
    ["×", " × "], ["、", "、"], [" /  ", " /  "], [" vs. ", " vs. "],
  ]) assert.equal(spacedJoin(input), expected);
});

test("selected solo variants follow identity, conflicting offers and repeated names stay unresolved", () => {
  const duo = "RADWIMPS, 陣内一真";
  const rows = occurrences([person(1), person(2), person(3, {
    original: duo, names: [duo], parts: ["RADWIMPS", ", ", "陣内一真"],
  })], []);
  const offers = new Map([["ARTIST1", "Kazuma"], ["ARTIST3", "RADWIMPS & Kazuma"]]);
  const known = knownVariants(rows, offers);
  const layout = splitOn(duo, ",");
  assert.deepEqual(layoutVariants(rows[2], layout, known), ["", "Kazuma"]);
  assert.deepEqual(layoutVariants(rows[2], splitOn("陣内一真, 陣内一真", ","), known), ["", ""]);
  offers.set("ARTIST2", "Different");
  assert.deepEqual(layoutVariants(rows[2], layout, knownVariants(rows, offers)), ["", ""]);
  assert.deepEqual(layoutVariants(rows[2], layout, knownVariants(rows)), ["", ""]);
});

test("a confirmed choice to keep the original survives punctuation changes", () => {
  const row = occurrences([person(1)], [person(1, { international: ["陣内一真"] })])[0];
  const layout = splitOn("陣内一真; RADWIMPS", ";");
  assert.deepEqual(layoutVariants(row, layout, new Map([["陣内一真", "Kazuma"]])), ["陣内一真", ""]);
});
