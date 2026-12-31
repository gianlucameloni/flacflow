import { expect,test } from "./fixtures";

test("guided normalization saves a draft, previews all tracks and writes only on final confirmation",async({page,api})=>{
  await page.addInitScript(()=>localStorage.setItem("flacflow.lang","en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album]=await api.albums();
  const url="/api/albums/"+album!.id;
  const labels=async()=> (await api.json<{tracks:{tags:Record<string,string[]>}[]}>("get",url+"/tracks")).tracks.map(t=>t.tags.LABEL);
  const before=await labels();
  await page.goto("/#/album/"+album!.id);
  await page.getByTestId("normalize-album").click();
  const dialog=page.getByTestId("normalization");
  const next=page.getByTestId("norm-next");
  await expect(page.getByTestId("norm-include-rules")).toBeChecked();
  await expect(next).toBeEnabled();
  await page.keyboard.press("Shift+Enter");
  await expect(page.getByTestId("norm-include-rules")).toBeVisible();
  await page.keyboard.press("Enter");
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await next.click();
  await expect(page.getByTestId("norm-edition-continue")).toBeEnabled();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("norm-edition-preparation")).toBeHidden();
  await expect(next).toBeEnabled();
  await page.keyboard.press("Enter");
  const label=dialog.getByRole("row").filter({hasText:"LABEL"}).first();
  await expect(label.locator("input.input")).toHaveValue("Aurora Records");
  await expect(label.getByRole("checkbox")).not.toBeChecked();
  await expect(label).toHaveCSS("outline-style", "solid");
  await label.locator("input.input").focus();
  await page.keyboard.press("Enter");
  await expect(label).toBeVisible();
  await label.getByRole("checkbox").check();
  await expect(label).toHaveCSS("outline-style", "none");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  expect(await labels()).toEqual(before);
  await page.getByTestId("normalize-album").click();
  await expect(label.getByRole("checkbox")).toBeChecked();
  const searches:string[]=[];
  page.on("request",r=>{if(r.url().includes("/cover-search"))searches.push(r.url())});
  await expect(page.getByTestId("norm-current-cover")).toContainText(/Current cover.*\d+×\d+ · .+ [kM]B/);
  expect(searches).toEqual([]);
  await next.click();
  const matrix=page.getByTestId("norm-matrix");
  await expect(matrix).toContainText("Aurora Records");
  await expect(matrix.locator(".norm-scroll tbody tr")).toHaveCount(6);
  await matrix.locator(".norm-scroll tbody button").first().click();
  await expect(page.getByTestId("norm-detail")).toContainText("Aurora Records");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("norm-confirm")).toBeHidden();
  await page.keyboard.press("Escape");
  expect(await labels()).toEqual(before);
  await dialog.locator(":scope > [data-dialog-header] h2").focus();
  await page.keyboard.down("Enter");
  const confirm=page.getByTestId("norm-confirm");
  await expect(confirm).toBeVisible();
  expect(await confirm.evaluate(el=>el.clientWidth)).toBeGreaterThan(700);
  await expect(page.getByTestId("norm-confirm-ok")).toBeEnabled();
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await expect(confirm).toBeVisible();
  expect(await labels()).toEqual(before);
  await page.keyboard.press("Enter");
  await expect.poll(labels).toEqual(Array(6).fill(["Aurora Records"]));
  await dialog.getByRole("button",{name:"Undo changes"}).click();
  await expect.poll(labels).toEqual(before);
});

test("offline review retains a manual field when a saved cover has expired and refuses stale draft writes", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id + "/normalization";
  const revision = await api.json<{version:string;review_revision:string}>("get",url);
  const draft = {
    format: 1, step: 4, reference: "none", choices: {}, credits: [], visited: [0],
    cover: {candidate_id:"expired",sha256:"f".repeat(64),provider:"caa"},
  };
  const save = {revision:revision.review_revision,version:revision.version,decisions:JSON.stringify(draft)};
  const first = await api.json<{version:string}>("put",url,save);
  const requests:string[]=[];
  page.on("request",r=>{if(/\/(online-fill|intl-titles|cover-search)(\?|$)/.test(r.url()))requests.push(r.url())});
  await page.goto("/#/album/"+album!.id+"?review=normalize");
  const dialog=page.getByTestId("normalization");
  await expect(dialog).toContainText("Cover unavailable");
  await dialog.getByRole("button",{name:"Keep current artwork"}).click();
  await page.getByTestId("norm-step-2").click();
  const label=dialog.getByRole("row").filter({hasText:"LABEL"}).first().locator("input.input");
  await label.fill("Written locally");
  await page.getByTestId("norm-next").click();
  await expect(page.getByTestId("norm-matrix")).toContainText("Written locally");
  await page.getByTestId("norm-step-2").click();
  await expect(label).toHaveValue("Written locally");
  await api.json("put",url,{...save,version:first.version,decisions:JSON.stringify({...draft,step:1})});
  const response=page.waitForResponse(r=>r.url().endsWith(url)&&r.request().method()==="PUT");
  await page.getByTestId("norm-save").click();
  expect((await response).status()).toBe(409);
  await expect(label).toHaveValue("Written locally");
  expect(requests).toEqual([]);
});

test("settings drift allows explicit recovery without rewriting the draft on open",async({page,api})=>{
  await page.addInitScript(()=>localStorage.setItem("flacflow.lang","en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album]=await api.albums();
  const url="/api/albums/"+album!.id+"/normalization";
  const version=async()=>(await api.json<{version:string}>("get",url)).version;
  await page.goto("/#/album/"+album!.id+"?review=normalize");
  const dialog=page.getByTestId("normalization");
  const next=page.getByTestId("norm-next");
  await next.click();
  await next.click();
  await next.click();
  const label=dialog.getByRole("row").filter({hasText:"LABEL"}).first().locator("input.input");
  await label.fill("A personal correction");
  await page.getByTestId("norm-save").click();
  await expect(dialog).toContainText("Draft saved");
  const before=await version();
  const original=(await api.json<{precision:string}>("get",url)).precision;
  try {
    await api.json("put","/api/settings/general",{date_precision:original==="keep"?"year":"keep"});
    await page.reload();
    await dialog.getByRole("button",{name:"Recover compatible edits"}).click();
    await next.click();
    await next.click();
    await next.click();
    await expect(label).toHaveValue("A personal correction");
    expect(await version()).toEqual(before);
  } finally {
    await api.json("put","/api/settings/general",{date_precision:original});
  }
});

test("identification recommends online lookup for missing dates without starting it and summary follows system theme",async({page,api})=>{
  await page.addInitScript(()=>localStorage.setItem("flacflow.lang","en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album]=await api.albums();
  const {tracks}=await api.json<{tracks:{id:number}[]}>("get","/api/albums/"+album!.id+"/tracks");
  await api.json("post","/api/tracks/edit",{items:tracks.map(t=>({track_id:t.id,ops:[{op:"remove",key:"DATE"},{op:"remove",key:"YEAR"}]}))});
  const requests:string[]=[];
  page.on("request",r=>{if(/\/(online-fill|intl-titles)(\?|$)/.test(r.url()))requests.push(r.url())});
  await page.emulateMedia({colorScheme:"dark"});
  await page.goto("/#/album/"+album!.id+"?review=normalize");
  await page.getByTestId("norm-next").click();
  await expect(page.getByTestId("norm-missing")).toContainText("DATE (6 tracks)");
  await expect(page.getByTestId("norm-use-local")).toBeChecked();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-local-continue").click();
  await page.getByTestId("norm-step-0").click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  const table=page.getByTestId("norm-matrix").locator(".norm-scroll");
  for(const scheme of ["dark","light"] as const){
    await page.emulateMedia({colorScheme:scheme});
    const bg=scheme==="dark"?"rgb(34, 37, 44)":"rgb(241, 243, 246)";
    await expect(table.locator("thead th").first()).toHaveCSS("background-color",bg);
    await expect(table.locator("tbody td").first()).toHaveCSS("background-color",bg);
    const accent = await page.evaluate(() => {
      const probe = document.createElement("span");
      probe.className = "text-indigo-700 dark:text-indigo-300";
      document.body.append(probe);
      const color = getComputedStyle(probe).color;
      probe.remove();
      return color;
    });
    await expect(table.getByRole("button").first()).toHaveCSS("color", accent);
  }
  expect(requests).toEqual([]);
});

test("previewing edition titles preserves the reference and shows them in the purchase comparison", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const requests: string[] = [];
  await page.route("**/edition-evidence?*", route => {
    requests.push(route.request().url());
    return route.fulfill({ json: {
      facts: {}, alignment: [],
      tracks: [{ disc: 2, number: 1, duration: 133, title: "夜  (Live Mix)" }],
    } });
  });
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  const candidate = page.getByTestId("norm-candidate").first();
  await expect(candidate).toBeVisible();
  const pressed = await candidate.getAttribute("aria-pressed");
  expect(requests).toEqual([]);
  await page.getByText("Edition track list", { exact: true }).first().click();
  const preview = page.locator(".norm-card ol").first();
  await expect(preview).toContainText("Disc 2");
  await expect(preview).toContainText("2:13");
  await expect(preview.locator("li")).toContainText(/夜  \(Live Mix\)/);
  await expect(candidate).toHaveAttribute("aria-pressed", pressed!);
  await candidate.click();
  await page.getByRole("button", { name: "Track lists", exact: true }).click();
  await expect(page.getByTestId("norm-comparison").locator("ol").last()).toContainText("夜 (Live Mix)");
});

for (const replace of [false, true]) test(replace
  ? "Album highlights an unchecked DATE replacement from the chosen edition"
  : "Album preselects a required DATE from the chosen edition and keeps an explicit opt-out", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  await page.route("**" + url + "/normalization", async route => {
    const response = await route.fetch();
    const context = await response.json();
    for (const baseline of [context, context.rule_preview].filter(Boolean)) {
      for (const tags of Object.values(baseline.tags) as Record<string, string[]>[]) {
        if (replace) tags.DATE = ["2025"];
        else delete tags.DATE;
        tags.YEAR = ["2026"];
      }
    }
    await route.fulfill({ response, json: context });
  });
  await page.route("**" + url + "/online-fill?*", async route => {
    const response = await route.fetch();
    const lookup = await response.json();
    const label = lookup.fields.find((f: { tag: string }) => f.tag === "LABEL");
    if (replace) lookup.differs.push({ ...label, tag: "DATE", current: ["2025"], value: "2026", severity: "info", ticked: false });
    else lookup.fields.push({ ...label, tag: "DATE", value: "2026", ticked: false, reasons: ["year_only"] });
    await route.fulfill({ response, json: lookup });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-edition-continue").click();
  await page.getByTestId("norm-next").click();
  const date = page.getByTestId("normalization").getByRole("checkbox", { name: /\bDATE\b/ });
  if (replace) {
    await expect(date).not.toBeChecked();
    await expect(date.locator("xpath=ancestor::tr")).toHaveCSS("outline-style", "solid");
    await date.check();
  }
  await expect(date).toBeChecked();
  await date.uncheck();
  await page.getByTestId("norm-step-1").click();
  await page.getByTestId("norm-step-2").click();
  await expect(date).not.toBeChecked();
  await expect(date.locator("xpath=ancestor::tr")).toHaveCSS("outline-style", "none");
});

test("artist edits can be undone and the album menu deletes only the saved draft", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const read = async () => (await api.json<{tracks:{tags:unknown}[]}>("get", url + "/tracks")).tracks.map(t => t.tags);
  const before = await read();
  await page.goto("/#/album/" + album!.id);
  const options = page.getByTestId("album-guide-options");
  const remove = page.getByTestId("guide-delete-draft");
  await options.click();
  await expect(remove).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByTestId("normalize-album").click();
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-next").click();
  const undo = page.getByTestId("norm-section-undo");
  const clear = page.getByTestId("norm-section-clear");
  await page.getByTestId("credit-edit").first().click();
  await page.getByTestId("credit-one").click();
  await expect(clear).toBeEnabled();
  await undo.click();
  await expect(clear).toBeDisabled();
  await page.getByTestId("norm-save").click();
  const dialog = page.getByTestId("normalization");
  await expect(dialog).toContainText("Draft saved");
  await dialog.getByRole("button", {name:"Close", exact:true}).click();
  const resume = page.getByTestId("normalize-album");
  await expect(resume).toContainText("Resume normalization");
  const confirmation = page.getByTestId("delete-draft-dialog");
  await options.click();
  await remove.click();
  await confirmation.getByRole("button", {name:"Cancel"}).click();
  await expect(resume).toContainText("Resume normalization");
  await options.click();
  await remove.click();
  await confirmation.getByRole("button", {name:"Delete draft"}).click();
  await expect(resume).not.toContainText("Resume normalization");
  await options.click();
  await expect(remove).toHaveCount(0);
  expect((await api.json<{draft:unknown}>("get", url + "/normalization")).draft).toBeNull();
  expect(await read()).toEqual(before);
});

test("edition preparation can be cancelled, retried and accepted without repeating the lookups", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const alternate = "discogs:112233";
  let attempts = 0;
  let translations = 0;
  let resolveFirst!: () => void;
  const hold = new Promise<void>(resolve => { resolveFirst = resolve; });
  await page.route("**/online-fill?**", async route => {
    const release = new URL(route.request().url()).searchParams.get("release");
    if (release === alternate) {
      attempts++;
      return route.fulfill({ json: {
        chosen: attempts === 1 ? null : alternate, confirmed: attempts > 1,
        fields: [], differs: [], errors: [], release_candidates: [],
      } });
    }
    const response = await route.fetch();
    const data = await response.json();
    data.release_candidates.push({ ...data.release_candidates[0], id: alternate, source: "discogs", title: "Alternate edition" });
    await route.fulfill({ response, json: data });
  });
  await page.route("**/intl-titles?**", async route => {
    const release = new URL(route.request().url()).searchParams.get("release");
    if (release !== alternate) {
      await hold;
      return route.abort();
    }
    translations++;
    await route.fulfill({ json: { chosen: release, fields: [], errors: [] } });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await next.click();
  await page.getByTestId("norm-lookup").click();
  const actions = page.getByRole("heading", { name: "Online editions" }).locator("..").getByRole("button");
  await expect(actions).toHaveText(["Refresh suggestions", "Compare with my purchase", "Compare two editions"]);
  expect(await actions.evaluateAll(buttons => buttons.every(button => button.offsetHeight >= 44))).toBe(true);
  await page.getByTestId("norm-candidate").first().click();
  await next.click();
  const prep = page.getByTestId("norm-edition-preparation");
  await expect(prep).toContainText("Preparing edition");
  await page.keyboard.press("Enter");
  await expect(prep).toBeVisible();
  await prep.getByRole("button", { name: "Cancel" }).click();
  resolveFirst();
  await page.getByTestId("norm-candidate").filter({hasText:"Alternate edition"}).click();
  await next.click();
  await expect(prep).toContainText("Edition unavailable");
  await expect(page.getByTestId("norm-edition-continue")).toHaveCount(0);
  expect((await api.json<{draft:unknown}>("get", url + "/normalization")).draft).toBeNull();
  await prep.getByRole("button", {name:"Retry"}).click();
  await expect(prep).toContainText("Edition ready");
  await expect(prep).toContainText("0 of 6");
  await page.getByTestId("norm-edition-continue").click();
  await expect(page.getByTestId("norm-step-1")).toHaveAttribute("aria-current", "step");
  await next.click();
  await next.click();
  await page.getByTestId("norm-step-1").click();
  await expect(page.getByTestId("album-artists")).toBeVisible();
  expect(attempts).toBe(2);
  expect(translations).toBe(1);
});

test("partial edition results allow explicit continuation without a second request", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  let requests = 0;
  await page.route("**/intl-titles?**", route => {
    requests++;
    return route.fulfill({status:503, json:{detail:"internal diagnostic"}});
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await next.click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await next.click();
  const prep = page.getByTestId("norm-edition-preparation");
  await expect(prep).toContainText("Partial results");
  await expect(prep).not.toContainText("internal diagnostic");
  await expect(prep.getByRole("button", {name:"Retry"})).toBeVisible();
  await prep.getByRole("button", {name:"Continue with available data"}).click();
  await expect(page.getByTestId("album-artists")).toBeVisible();
  await next.click();
  await expect(page.getByTestId("norm-provider-issues")).toBeVisible();
  expect(requests).toBe(1);
});

test("switching editions regenerates titles and keeps manual edits, with duration conflicts opt-in", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{tracks:{id:number}[]}>("get", url + "/tracks");
  const jp = "itunes:1440719364", us = "itunes:1434005560";
  await page.route("**/online-fill?**", async route => {
    const params = new URL(route.request().url()).searchParams;
    const chosen = params.get("release");
    if (chosen === "none") {
      const response = await route.fetch();
      const data = await response.json();
      data.release_candidates = [jp, us].map(id => ({
        ...data.release_candidates[0], id, source: "itunes", store: id === jp ? "JP" : "US", title: id === jp ? "Japan edition" : "US edition",
      }));
      return route.fulfill({ json: { ...data, chosen: jp, confirmed: true, errors: [
        {source: "musicbrainz", error: {code: "cover_search.http", params: {code: 503}}},
      ] } });
    }
    expect(params.get("store")).toBe(params.get("release") === jp ? "JP" : "US");
    expect(params.get("selected_only")).toBe("true");
    await route.fulfill({ json: {chosen, confirmed: true, fields: [], differs: [], errors: [], release_candidates: []} });
  });
  await page.route("**/intl-titles?**", async route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("store")).toBe(params.get("release") === jp ? "JP" : "US");
    expect(params.get("selected_only")).toBe("true");
    const chosen = params.get("release");
    const fields = [3, 4].map(i => {
      const conflict = i === 3 && chosen === us;
      const value = i === 4 ? "Fifth" : conflict ? "First View of Tokyo" : "Hajimeteno Tokyo";
      return {tag: "TITLE", intl_tag: "TITLE_INTL", current: "はじめての、東京", track_ids: [tracks[i]!.id],
        recommended: conflict ? null : 0, candidates: [{ release: chosen, source: "itunes", kind: "official",
          value, confidence: conflict ? "low" : "full",
          note: conflict ? {code: "intl.note_duration", params: {local: 76.973, remote: 79.8}} : undefined }]};
    });
    await route.fulfill({ json: {chosen, fields, errors: []} });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  await page.getByTestId("norm-lookup").click();
  for (const edition of ["Japan edition", "US edition"]) {
    await page.getByTestId("norm-candidate").filter({hasText: edition}).click();
    await page.getByTestId("norm-next").click();
    if (edition === "US edition") {
      const change = page.getByTestId("norm-confirm-ok");
      await expect(change).toBeEnabled();
      await page.keyboard.press("Enter");
      await expect(change).toBeVisible();
      await change.click();
    }
    await expect(page.getByTestId("norm-edition-preparation")).toContainText("Edition ready");
    await page.getByTestId("norm-edition-continue").click();
    if (edition === "Japan edition") {
      await expect(page.locator('input[value="Hajimeteno Tokyo"]')).toBeVisible();
      await page.locator('input[value="Fifth"]').fill("My title");
      await page.getByTestId("norm-save").click();
      await expect(page.getByTestId("normalization")).toContainText("Draft saved");
      const saved = await api.json<{ draft: { decisions: string } }>("get", url + "/normalization");
      expect(JSON.parse(saved.draft.decisions)).toMatchObject({ reference: jp, store: "JP" });
      await page.getByTestId("norm-step-0").click();
    }
  }
  await expect(page.locator('input[value="My title"]')).toBeVisible();
  await expect(page.locator('input[value="Hajimeteno Tokyo"]')).toHaveCount(0);
  const conflictRow = page.getByTestId("name-review").filter({ hasText: "Different durations" });
  await expect(conflictRow).toHaveCount(1);
  // Duration-conflict translation stays unapplied until explicitly picked from the source selector
  await expect(conflictRow.locator('input[value="First View of Tokyo"]')).toHaveCount(0);
  await expect(conflictRow.locator("select").last().locator("option", { hasText: "First View of Tokyo" })).toHaveCount(1);
  await conflictRow.locator("select").last().selectOption("First View of Tokyo");
  await expect(conflictRow.locator('input[value="First View of Tokyo"]')).toBeVisible();
  await expect(page.locator('input[value="My title"]')).toBeVisible();
});

test("metadata source is explicit and Next confirms local or online selection", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const calls: string[] = [];
  page.on("request", r => { if (/\/(online-fill|intl-titles)(\?|$)/.test(r.url())) calls.push(r.url()); });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  const local = page.getByTestId("norm-use-local");
  await expect(local).toBeChecked();
  const next = page.getByTestId("norm-next");
  await expect(next).toHaveText("Next →");
  await next.click();
  await expect(page.getByTestId("album-artists")).toBeVisible();
  expect(calls).toEqual([]);
  await page.getByTestId("norm-step-0").click();
  await page.getByTestId("norm-lookup").click();
  await page.getByTestId("norm-candidate").first().click();
  await expect(page.getByTestId("norm-lookup")).toBeChecked();
  await local.check();
  await expect(page.getByTestId("norm-candidate")).toHaveCount(0);
  await expect(page.getByTestId("norm-step-0")).toHaveAttribute("aria-current", "step");
  await next.click();
  await expect(page.getByTestId("album-artists")).toBeVisible();
  expect(calls).toHaveLength(1);
});

test("late search results cannot replace an explicit local choice", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const hold = Promise.withResolvers<void>();
  await page.route("**/online-fill?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    const release = data.release_candidates[0];
    Object.assign(release, {confidence:"full", tracks:6, verified_tracks:6, aligned_tracks:6, reasons:[]});
    await hold.promise;
    await route.fulfill({ json: {...data, observed_tracks:6, confirmed:true, chosen:release.id, errors:[]} });
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await next.click();
  const finished = page.waitForResponse(r => r.url().includes("/online-fill?"));
  await page.getByTestId("norm-lookup").check();
  await expect(next).toBeDisabled();
  await expect(page.getByTestId("norm-step-1")).toBeDisabled();
  const local = page.getByTestId("norm-use-local");
  await local.check();
  hold.resolve();
  await finished;
  await expect(local).toBeChecked();
  await expect(next).toBeEnabled();
  await next.click();
  await expect(page.getByTestId("album-artists")).toBeVisible();
});

test("edition search shows progress on the active control until the catalog replies", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  await page.getByTestId("norm-next").click();
  const dialog = page.getByTestId("normalization");
  const radio = page.getByTestId("norm-lookup");
  const retry = dialog.getByTestId("norm-search-retry");
  const form = dialog.locator("details").filter({ hasText: "Advanced search" }).first();
  for (const mode of ["online", "retry", "advanced"]) {
    let finish!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    await page.route("**/online-fill?**", async route => {
      await pending;
      await route.fulfill({ json: { release_candidates: [], fields: [], differs: [], errors: [], asked: [] } });
    }, { times: 1 });
    if (mode === "advanced") {
      await dialog.getByTestId("norm-search-options").click();
      await form.locator("summary").click();
      await form.locator("input").first().fill("Rokudenashi");
    }
    const control = mode === "advanced" ? form.locator("button[type=submit]")
      : mode === "retry" ? retry : radio.locator("..");
    const progress = mode === "advanced" ? radio.locator("..") : control;
    try {
      await control.click();
      await expect(form).toBeHidden();
      await expect(progress).toContainText("Searching for editions");
      await expect(progress.locator(".animate-spin")).toBeVisible();
      await expect(dialog.getByRole("status").filter({hasText: "Searching for editions"})).toHaveCount(1);
      if (mode === "online") await expect(retry).toHaveCount(0);
    } finally {
      finish();
    }
    await expect(progress.locator(".animate-spin")).toHaveCount(0);
    await expect(retry).toBeEnabled();
  }
});

test("album title suggests an optional edition without rewriting the album", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  await api.json("patch", "/api/tracks/tags", {
    track_ids: tracks.map(t => t.id), ops: [{ op: "set", key: "ALBUM", values: ["Spectrum (Expanded Edition)"] }],
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await expect(next).toBeEnabled();
  if (await page.getByTestId("norm-include-rules").isVisible()) {
    await page.getByTestId("norm-include-rules").uncheck();
    await next.click();
  }
  await page.getByTestId("norm-use-local").check();
  await next.click();
  if (await page.getByTestId("norm-local-continue").isVisible()) await page.getByTestId("norm-local-continue").click();
  await next.click();
  const row = page.getByTestId("normalization").getByRole("row").filter({ hasText: "EDITION" }).first();
  await expect(row.locator("input.input")).toHaveValue("Expanded Edition");
  await expect(row.getByRole("checkbox")).not.toBeChecked();
  await row.getByRole("checkbox").check();
  await next.click();
  await expect(page.getByTestId("norm-matrix")).toContainText("Expanded Edition");
});

test("standard edition requires an explicit action and a local alias is optional", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  await api.json("patch", "/api/tracks/tags", {
    track_ids: tracks.map(t => t.id), ops: [{ op: "set", key: "ALBUM", values: ["Spectrum"] }, { op: "set", key: "CATNO", values: ["AB-42"] }],
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await expect(next).toBeEnabled();
  if (await page.getByTestId("norm-include-rules").isVisible()) {
    await page.getByTestId("norm-include-rules").uncheck();
    await next.click();
  }
  await page.getByTestId("norm-use-local").check();
  await next.click();
  if (await page.getByTestId("norm-local-continue").isVisible()) await page.getByTestId("norm-local-continue").click();
  await next.click();
  const review = page.getByTestId("normalization");
  const alias = review.getByRole("row").filter({ hasText: "CATALOGNUMBER" }).first();
  await expect(alias.getByRole("checkbox")).not.toBeChecked();
  await expect(alias.locator("input.input")).toHaveValue("AB-42");
  await review.getByRole("button", { name: /Standard Edition/ }).click();
  await next.click();
  await expect(page.getByTestId("norm-matrix")).toContainText("Standard Edition");
});

test("separate an edition in one reversible choice and resume the draft", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  const [album] = await api.albums();
  const url = "/api/albums/" + album!.id;
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", url + "/tracks");
  await api.json("patch", "/api/tracks/tags", {
    track_ids: tracks.map(t => t.id), ops: [{ op: "set", key: "ALBUM", values: ["LUX (Complete Works)"] }],
  });
  await page.goto("/#/album/" + album!.id + "?review=normalize");
  const next = page.getByTestId("norm-next");
  await expect(next).toBeEnabled();
  if (await page.getByTestId("norm-include-rules").isVisible()) {
    await page.getByTestId("norm-include-rules").uncheck();
    await next.click();
  }
  await page.getByTestId("norm-use-local").check();
  await next.click();
  if (await page.getByTestId("norm-local-continue").isVisible()) await page.getByTestId("norm-local-continue").click();
  await next.click();
  const split = page.getByTestId("norm-split-edition");
  await expect(split).not.toBeChecked();
  await split.press("Space");
  await expect(split).toBeChecked();
  await page.getByTestId("norm-section-undo").click();
  await expect(split).not.toBeChecked();
  await split.check();
  await page.getByTestId("norm-save").click();
  await expect(page.getByTestId("normalization")).toContainText("Draft saved");
  await page.reload();
  await expect(split).toBeChecked();
  await next.click();
  await expect(page.getByTestId("review-sources")).toContainText("ALBUM → LUX · EDITION → Complete Works");
  await expect(page.getByTestId("norm-matrix")).toContainText("Complete Works");
});
