import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const server = await createServer({
  configFile: false, server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true }, logLevel: "silent",
});
const { albumFlow } = await server.ssrLoadModule("/src/components/AlbumWorkflow.tsx").finally(() => server.close());
const album = (id, rest = {}) => ({
  id, findings: [], integrity: {}, analysis: { by_finding: {} }, ...rest,
});
const ids = albums => albums.map(a => a.id);

test("drafts lead the guided queue, versions stay out and ready export uses confirmed albums", () => {
  const flow = albumFlow([
    album(1, { pipeline_pending: true }),
    album(2, { normalization_status: { step: -1 } }),
    album(3, { version_status: "excluded", pipeline_pending: true }),
    album(4, { version_status: "pending", normalization_status: { step: 2 } }),
    album(5),
    album(6, { normalization_status: { stale: true, step: 4 } }),
    album(7, { integrity: { corrupt: 1 } }),
  ], 3, false);
  assert.deepEqual(ids(flow.queue), [2, 6, 1]);
  assert.deepEqual(ids(flow.ready), [2, 5, 6]);
  assert.deepEqual(ids(flow.eligible), [1, 2, 5, 6, 7]);
  assert.deepEqual(flow.search, { exclude: "1,7" });
});

test("filtered export never silently widens the scope when none is ready", () => {
  const flow = albumFlow([album(1, { pipeline_pending: true }), album(8, { pipeline_pending: true, normalization_status: { step: 2 } })], 42, true);
  assert.deepEqual(flow.search, { selection: "42:1,8", exclude: "1,8" });
  assert.equal(flow.ready.length, 0);
});
