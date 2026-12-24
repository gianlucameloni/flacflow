import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import type { AlbumTracks } from "../src/api/types";
import { expect, test } from "./fixtures";

test("quality report shows measured and pending tracks and downloads an offline snapshot", async ({ page, context, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const endpoint = `/api/albums/${album!.id}/tracks`;
  const readTracks = async () => (await api.json<AlbumTracks>("get", endpoint)).tracks;
  const [first] = await readTracks();
  await api.json("post", "/api/analysis/run", { track_ids: [first!.id] });
  await expect.poll(async () => (await readTracks())[0]?.analysis.status).toBe("done");
  await expect.poll(async () => (await readTracks())[0]?.integrity.status).toBe("ok");
  const levels = (await readTracks())[0]!.analysis.data!.levels!;

  const checksRequested: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/analysis/run") || path.endsWith("/integrity/check") || path.endsWith("/spectrogram")) checksRequested.push(path);
  });
  const longName = `A:B "C" ? <D> / E * | ${"音楽".repeat(64)}`;
  await api.json("post", "/api/tracks/edit", {
    items: (await readTracks()).map((track) => ({ track_id: track.id, ops: [{ op: "set", key: "ALBUM", values: [longName] }] })),
  });
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`/#/album/${album!.id}`);
  const opener = page.getByTestId("more-button");
  await opener.press("Enter");
  await page.getByTestId("advanced-check").press("Enter");
  await page.getByRole("menuitem", { name: "Report qualità album" }).press("Enter");
  const report = page.getByRole("dialog", { name: "Report qualità album" });
  await expect(report).toContainText("Strumenti avanzati › Analisi e integrità › Avvia analisi spettrale");
  await expect(report.getByRole("tab", {name: "Sintesi"})).toHaveAttribute("aria-selected","true");
  await report.getByRole("tab", {name: "Dettaglio"}).click();
  const table = report.getByRole("table", { name: "Misure di qualità per traccia" });
  const heading = report.getByRole("heading", { name: longName, exact: true });
  const region = report.getByRole("region", { name: "Misure di qualità per traccia" });
  await expect(heading).toBeVisible();
  expect(await heading.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(await report.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(await region.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  const rows = table.getByRole("row");
  await expect(rows).toHaveCount(4);
  const measured = table.getByRole("row", { name: /Prism/ });
  await expect(measured.getByRole("cell")).toHaveText([
    "Integro",
    "24 bit · 96 kHz",
    /confidenza/,
    String(levels.dr),
    `${levels.true_peak_db!.toFixed(1).replace(".", ",")} dBTP`,
    String(levels.clipped_runs),
  ]);
  const pending = table.getByRole("row", { name: /Refraction/ });
  await expect(pending).toContainText("Non analizzato");
  await expect(pending.getByText("Non misurato", { exact: true })).toHaveCount(3);
  await expect(report).toContainText("Risultati spettrali disponibili per 1 su 3 tra le tracce analizzabili.");

  await report.getByRole("tab", {name: "Sintesi"}).click();
  await report.getByRole("button", {name:/Verifiche in attesa/}).click();
  await expect(rows).toHaveCount(3);
  const downloading = page.waitForEvent("download");
  await report.getByRole("button", { name: "Scarica HTML" }).click();
  const download = await downloading;
  const filename = download.suggestedFilename();
  expect(filename).toMatch(/^flacflow-quality-A-B -C- - -D- - E - - 音楽.+\.html$/);
  expect(filename).not.toMatch(/[<>:"/\\|?*]/);
  expect(Buffer.byteLength(filename, "utf8")).toBeLessThan(220);
  expect(filename).not.toContain("音楽".repeat(64));
  const savedPath = test.info().outputPath(filename);
  await download.saveAs(savedPath);
  await page.keyboard.press("Escape");
  await expect(report).toBeHidden();
  await expect(opener).toBeFocused();

  const offline = await context.newPage();
  await offline.setViewportSize({ width: 375, height: 800 });
  const network: string[] = [];
  offline.on("request", (request) => {
    if (/^https?:/.test(request.url())) network.push(request.url());
  });
  await offline.goto(pathToFileURL(savedPath).href);
  await expect(offline.locator("html")).toHaveAttribute("lang", "it");
  await expect(offline.getByRole("heading", { name: "Report qualità album" })).toBeVisible();
  const offlineAlbum = offline.getByRole("heading", { name: longName, exact: true });
  await expect(offlineAlbum).toBeVisible();
  expect(await offlineAlbum.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(await offline.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(offline.getByRole("row")).toHaveCount(4);
  await expect(offline.locator("script,button,input")).toHaveCount(0);
  await expect(offline.getByRole("table")).toContainText("96 kHz");
  await expect(offline.getByRole("table")).toContainText("Non misurato");
  expect(network).toEqual([]);
  expect(checksRequested).toEqual([]);
});

test("the English report shows that lossy tracks have no spectral or level measurements", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/Amazon/Lena Moss - Paper Boats");
  const [album] = await api.albums();
  await page.goto("/#/settings?tab=system&section=language");
  await page.getByTestId("language-select").selectOption("en");
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-check").click();
  await page.getByRole("menuitem", { name: "Album quality report" }).click();
  const report = page.getByRole("dialog", { name: "Album quality report" });
  await report.getByRole("tab", {name:"Details"}).click();
  const row = report.getByRole("row", { name: /Folded/ });
  await expect(row).toContainText("MP3 320 kbps CBR · 44.1 kHz");
  await expect(row).toContainText("Not applicable (lossy source)");
  await expect(row.getByText("Not applicable", { exact: true })).toHaveCount(3);
});

test("rip declarations stay distinct from measurements in the dialog and offline HTML", async ({ api, page, context, state }) => {
  const sample = path.join(state.source, "Acquisti/HDtracks/Aria Nova - Spectrum");
  const folder = fs.mkdtempSync(path.join(state.source, "rip-notes-"));
  const file = fs.readdirSync(sample).find((name) => name.endsWith(".flac"))!;
  fs.copyFileSync(path.join(sample, file), path.join(folder, "track.flac"));
  fs.writeFileSync(path.join(folder, "album.cue"), 'FILE "track.flac" WAVE\nTRACK 01 AUDIO\nFLAGS PRE\nINDEX 01 00:00:00');
  const log = path.join(folder, "album &lt;audio&gt;.log");
  fs.writeFileSync(log, "Exact Audio Copy V1.6\nEAC extraction logfile from Saturday\nPRIVATE LOG BODY\nNo errors occurred");
  await api.openWorkspace(path.basename(folder));
  const [album] = await api.albums();
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`/#/album/${album!.id}`);
  const openReport = async () => {
    await page.getByTestId("more-button").click();
    await page.getByTestId("advanced-check").click();
    await page.getByRole("menuitem", { name: "Report qualità album" }).click();
  };
  await openReport();
  const report = page.getByTestId("album-quality-report");
  const title = "Dichiarazioni dei file di rip";
  const declarations = report.getByRole("region", { name: title });
  await expect(declarations).toContainText("album &lt;audio&gt;.log (EAC)");
  await expect(declarations).toContainText("Il log non segnala errori di estrazione");
  await expect(declarations).toContainText("FLAGS PRE sulle tracce CUE 1");
  await expect(declarations).toContainText("non applica la de-enfasi");
  await expect(declarations).toContainText("Non ha verificato");
  await report.getByRole("tab", {name:"Dettaglio"}).click();
  await expect(report.getByRole("table")).not.toContainText("EAC");
  const download = page.waitForEvent("download");
  await report.getByRole("button", { name: "Scarica HTML" }).click();
  const html = test.info().outputPath("rip.html");
  await (await download).saveAs(html);
  const offline = await context.newPage();
  await offline.goto(pathToFileURL(html).href);
  const saved = offline.getByRole("region", { name: title });
  await expect(saved).toHaveText(await declarations.textContent() ?? "");
  await expect(saved).toContainText("album &lt;audio&gt;.log");
  expect(fs.readFileSync(html, "utf8")).not.toContain("PRIVATE LOG BODY");
  await page.keyboard.press("Escape");
  fs.unlinkSync(log);
  await openReport();
  await expect(declarations).toContainText("FLAGS PRE");
  await expect(declarations).not.toContainText("EAC");
  await api.closeWorkspace();
  fs.rmSync(folder, { recursive: true });
});

test("the grid and offline report distinguish spectral findings from provenance", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.grid.layout.album", JSON.stringify({
      order: ["_analysis"], shown: ["_analysis"], hidden: [], custom: [],
    }));
  });
  // Keep the findings stable regardless of how the sample files were encoded.
  await page.route(`**/api/albums/${album!.id}/tracks`, async (route) => {
    const response = await route.fetch();
    const body = await response.json() as AlbumTracks;
    const [first, second] = body.tracks;
    Object.assign(first!.analysis, {
      status: "done",
      data: { verdict: "hires_ok", confidence: "medium", cutoff_hz: 30000, findings: ["hires_ok"],
        explanation: { code: "analysis.hires_ok", params: { khz: "30" } } },
    });
    Object.assign(second!.analysis, {
      status: "done",
      data: { verdict: "upsampled", confidence: "medium", cutoff_hz: 22000, findings: ["upsampled", "fake_24bit"] },
    });
    await route.fulfill({ response, json: body });
  });
  await page.goto(`/#/album/${album!.id}`);
  const cells = page.locator('[data-cell$=":_analysis"]');
  await expect(cells.locator('[data-analysis="hires_ok"]')).toHaveAttribute("title", /Spettro esteso.*Lo spettro arriva a circa 30 kHz/s);
  const combined = cells.locator('[data-analysis="upsampled"]');
  await expect(combined).toContainText("≤16 bit");
  await expect(combined).toHaveAttribute("title", /Possibile upsampling · ≤ 16 bit effettivi/);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-check").click();
  await page.getByRole("menuitem", { name: "Report qualità album" }).click();
  const report = page.getByTestId("album-quality-report");
  const download = page.waitForEvent("download");
  await report.getByRole("button", { name: "Scarica HTML" }).click();
  const html = fs.readFileSync(await (await download).path(), "utf8");
  await report.getByRole("tab", {name:"Dettaglio"}).click();
  for (const label of ["Spettro esteso", "Possibile upsampling", "≤ 16 bit effettivi"]) {
    await expect(report.getByRole("table")).toContainText(label);
    expect(html).toContain(label);
  }
});

test("summary counts each flagged track once and separates missing checks from warnings", async ({api,page}) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  await page.route(`**/api/albums/${album!.id}/tracks`, async route => {
    const response = await route.fetch();
    const json = await response.json() as AlbumTracks;
    const [a,b,c] = json.tracks;
    Object.assign(a!.integrity, {status:"ok"});
    Object.assign(a!.analysis,{status:"done",data:{verdict:"inconclusive",confidence:"low",findings:["upsampled"],
      cutoff_hz:20000,levels:{dr:0,true_peak_db:0.1,clipped_runs:11}}});
    Object.assign(b!.integrity,{status:"unverifiable"});
    Object.assign(b!.analysis,{status:"done",data:{verdict:"inconclusive",confidence:"low",findings:[],
      cutoff_hz:20000,levels:{dr:0,true_peak_db:0,clipped_runs:10}}});
    Object.assign(c!.integrity,{status:"ok",stale:true});
    Object.assign(c!.analysis,{status:"done",data:{verdict:"upsampled",confidence:"low",cutoff_hz:18000}});
    await route.fulfill({response,json});
  });
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-check").click();
  await page.getByRole("menuitem", { name: "Report qualità album" }).click();
  const report = page.getByTestId("album-quality-report");
  await expect(report).toContainText("Tracce da esaminare (2)");
  await expect(report).toContainText("Sorgente da ricaricare (1)");
  await expect(report).toContainText("Integrità non verificabile (1)");
  await expect(report).toContainText("Avvisi su picco o clipping (1)");
  await report.getByRole("button",{name:"Indizi spettrali (1)"}).press("Enter");
  await expect(report.getByRole("row")).toHaveCount(2);
  await report.getByRole("button",{name:"Tutte le tracce"}).click();
  await expect(report.getByRole("row")).toHaveCount(4);
  await expect(report.getByRole("table")).toContainText("Misura precedente");
});

test("charts keep track identity across discs and return to the chosen metric", async ({api, page, context}) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  let selected = -1;
  await page.route(`**/api/albums/${album!.id}/tracks`, async route => {
    const response = await route.fetch();
    const json = await response.json() as AlbumTracks;
    selected = json.tracks[1]!.id;
    json.tracks.forEach((track, i) => {
      Object.assign(track, {disc:[1,2,null][i]});
      Object.assign(track.tags, {TITLE:["Same title"]});
      Object.assign(track.integrity, {status:"ok"});
      Object.assign(track.analysis, {status:"done", data:{
        verdict:"inconclusive", confidence:"low", findings:i ? [] : ["upsampled"],
        sample_rate:[44100,96000,44100][i], cutoff_hz:[20000,24000,null][i],
        levels:{dr:null,true_peak_db:[-1,0.1,0][i],clipped_runs:[0,11,10][i]},
      }});
    });
    await route.fulfill({response,json});
  });
  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-check").click();
  await page.getByRole("menuitem", {name:"Report qualità album"}).click();
  const report = page.getByTestId("album-quality-report");
  await report.getByRole("button",{name:"Indizi spettrali (1)"}).click();
  const requests: string[] = [];
  // The album grid independently requests export hints after opening.
  page.on("request", r => {
    if (r.method() !== "GET" && !r.url().endsWith("/api/tracks/export-hints")) requests.push(r.url());
  });
  let downloads = 0;
  page.on("download", () => { downloads++; });
  await page.emulateMedia({forcedColors:"active"});
  await report.getByRole("tab",{name:"Grafici"}).click();
  const measure = report.getByRole("combobox",{name:"Misura"});
  await expect(measure).toHaveValue("truePeak");
  await measure.press("Enter");
  const bars = report.locator("[data-quality-chart]");
  await expect(bars).toHaveCount(3);
  await expect(bars).toHaveText([/-1,0 dBTP/,/\+0,1 dBTP/,/0,0 dBTP/]);
  for (const label of ["Disco 1","Disco 2","Disco non indicato"]) await expect(report.getByText(label,{exact:true})).toBeVisible();
  await measure.selectOption("dr");
  await expect(report.getByText(/Nessun valore attuale/)).toBeVisible();
  await measure.selectOption("clipping");
  await expect(bars.locator("strong:last-of-type").filter({hasText:/^\d+$/})).toHaveText(["0","11","10"]);
  await measure.selectOption("cutoff");
  await expect(bars).toHaveText([/22,05 kHz/,/48 kHz/,/Non misurato/]);
  await bars.nth(1).press("Enter");
  await expect(report.getByRole("row")).toHaveCount(4);
  await expect(report.locator(`[data-quality-row="${selected}"]`)).toBeFocused();
  const measurements = await report.getByRole("row").allTextContents();
  await report.getByRole("button",{name:"Torna ai grafici"}).press("Enter");
  await expect(bars.nth(1)).toBeFocused();
  await expect(measure).toHaveValue("cutoff");
  expect(downloads).toBe(0);
  expect(requests).toEqual([]);
  const download = page.waitForEvent("download");
  await report.getByRole("button",{name:"Scarica HTML"}).click();
  const offline = await context.newPage();
  const html = test.info().outputPath("charts.html");
  await (await download).saveAs(html);
  await offline.goto(pathToFileURL(html).href);
  await expect(offline.getByRole("row")).toHaveCount(4);
  await expect(offline.getByRole("table")).toContainText("24,0 kHz");
  expect(await offline.getByRole("row").allTextContents()).toEqual(measurements);
});
