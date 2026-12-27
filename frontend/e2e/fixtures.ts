import fs from "node:fs";
import path from "node:path";
import { type APIRequestContext, test as base, expect } from "@playwright/test";
import { type E2EState, readState } from "./env";

export { expect };

/** Thin wrapper over the REST API for the steps that are not under test. */
export class Api {
  constructor(
    readonly req: APIRequestContext,
    readonly state: E2EState,
  ) {}

  async json<T = unknown>(method: "get" | "post" | "put" | "patch" | "delete", url: string, data?: unknown): Promise<T> {
    const r = await this.req[method](url, data === undefined ? {} : { data });
    if (!r.ok()) throw new Error(`${method.toUpperCase()} ${url} -> ${r.status()} ${await r.text()}`);
    const text = await r.text();
    return (text ? JSON.parse(text) : undefined) as T;
  }

  /** Path relative to the source root of a sample folder, e.g. `Acquisti/HDtracks/Aria Nova - Spectrum`. */
  async openWorkspace(rel: string) {
    await this.json("post", "/api/workspace/open", { path: rel });
    await expect
      .poll(async () => (await this.json<{ status: string }>("get", "/api/workspace")).status, { timeout: 60_000 })
      .toBe("loaded");
  }

  /** Run the pipeline on the given albums (all by default) (preview, then apply with its token), as the "Run pipeline" dialog does. */
  async applyPipeline(albumIds?: number[]) {
    const ids = albumIds ?? (await this.albums()).map((a) => a.id);
    const plan = await this.json<{ token: string }>("post", "/api/pipeline/preview", { album_ids: ids });
    await this.json("post", "/api/pipeline/apply", { album_ids: ids, token: plan.token });
  }

  async closeWorkspace() {
    const r = await this.req.delete("/api/workspace?discard=true");
    if (!r.ok()) throw new Error(`closing the workspace: ${r.status()} ${await r.text()}`);
  }

  async albums() {
    return this.json<{ id: number; title: string | null; album: string | null; artist: string | null }[]>("get", "/api/albums");
  }
}

/** Every file below `dir` (relative paths), sorted. */
export function listFiles(dir: string): string[] {
  const out: string[] = [];
  const walk = (d: string) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else out.push(path.relative(dir, p));
    }
  };
  if (fs.existsSync(dir)) walk(dir);
  return out.sort();
}

function emptyDir(dir: string) {
  for (const e of fs.readdirSync(dir)) fs.rmSync(path.join(dir, e), { recursive: true, force: true });
}

export const test = base.extend<{ api: Api; state: E2EState; cleanSlate: void }>({
  state: async ({}, use) => {
    await use(readState());
  },
  baseURL: async ({ state }, use) => {
    await use(state.baseURL);
  },
  extraHTTPHeaders: async ({}, use) => {
    await use({ "X-FlacFlow": "1" });
  },
  // the suite never reaches the internet: anything that is not the app itself is refused
  context: async ({ context, state }, use) => {
    await context.route(
      (url) => /^https?:$/.test(url.protocol) && url.origin !== state.baseURL,
      (route) => route.abort("blockedbyclient"),
    );
    await use(context);
  },
  // The page can reload a list while the test ends. A handler that is still reading the answer would then fail a
  // test that has already passed, so stop intercepting before the browser closes.
  page: async ({ page }, use) => {
    await use(page);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  },
  api: async ({ request, state }, use) => {
    const api = new Api(request, state);
    await api.closeWorkspace();
    // settings a test may change are put back even when the test fails or times out
    const profiles = await api.json<{ id: number }[]>("get", "/api/export-profiles");
    const general = await api.json<{ cover_min_side: number; tag_schema: unknown }>("get", "/api/settings/general");
    await use(api);
    for (const p of profiles) await api.json("put", `/api/export-profiles/${p.id}`, p);
    await api.json("put", "/api/settings/general", { cover_min_side: general.cover_min_side, tag_schema: general.tag_schema });
  },
  // every test leaves a clean slate: no workspace, no compare session, nothing in the export folders.
  // (an auto fixture, not test.afterEach: a hook registered in a shared module only reaches the first spec file)
  cleanSlate: [
    async ({ api, state }, use) => {
      await use();
      await api.closeWorkspace();
      await api.req.delete("/api/compare/session");
      // The next test reuses the same sample purchases, including originals kept after export.
      const inbox = await api.json<{ held: { path: string; state: string }[] }>("get", "/api/purchases");
      const paths = inbox.held.filter(i => i.state === "processed").map(i => i.path);
      if (paths.length) await api.json("post", "/api/purchases/state", { paths, state: "inbox" });
      for (const d of [state.exportFlac, state.exportMp3, state.exportPhone]) emptyDir(d);
    },
    { auto: true },
  ],
});

