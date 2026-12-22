import { expect, test } from "./fixtures";

test("All tracks keeps workspace export and scopes rules to selected tracks even across a filter", async ({ api, page }) => {
  await page.setViewportSize({width:1440,height:900});
  await api.openWorkspace("Acquisti");
  const albums = await api.albums();
  const [first] = albums;
  await page.goto("/#/");
  await page.getByRole("tab",{name:"Tutte le tracce"}).click();
  const run = page.getByTestId("run-pipeline");
  const scope = page.getByTestId("tracks-scope");
  const target = page.getByTestId("go-export");
  const globalExport = await target.getAttribute("href");
  await page.getByTestId("album-filter").selectOption(String(first!.id));
  await expect(scope).toContainText("tutte le tracce");
  const preview = () => page.waitForRequest(r => r.url().endsWith("/api/pipeline/preview"));
  const all = preview();
  await run.click();
  expect((await all).postDataJSON().album_ids.sort()).toEqual(albums.map(a=>a.id).sort());
  await page.keyboard.press("Escape");
  const row = page.locator("[data-row-id]").first();
  const track = Number(await row.getAttribute("data-row-id"));
  await row.getByRole("checkbox").check();
  await expect(run).toContainText("1 traccia");
  await expect(scope).toContainText("1 traccia selezionata");
  await expect(scope).toContainText("album del workspace");
  await expect(target).toHaveAttribute("href",globalExport!);
  await expect(page.getByTestId("selection-album")).toBeVisible();
  await expect(page.locator('a[href*="review=normalize"]:visible')).toHaveCount(0);
  const selected = preview();
  await run.click();
  expect((await selected).postDataJSON()).toEqual({track_ids:[track]});
});

test("ineligible selected tracks cannot fall back to workspace-wide rules", async ({ api, page }) => {
  await page.setViewportSize({width:1440,height:900});
  await api.openWorkspace("Acquisti");
  const [first] = await api.albums();
  await page.route("**/api/albums",async route=>{
    const response = await route.fetch();
    const data = await response.json();
    data.find((a:{id:number})=>a.id===first!.id).version_status="excluded";
    await route.fulfill({response,json:data});
  });
  await page.goto("/#/");
  await page.getByRole("tab",{name:"Tutte le tracce"}).click();
  const toggle = page.getByTestId("toggle-set-aside");
  await toggle.click();
  await page.getByTestId("album-filter").selectOption(String(first!.id));
  await page.locator("[data-row-id] input[type=checkbox]").first().check();
  await expect(page.getByTestId("run-pipeline")).toBeDisabled();
  await expect(page.getByTestId("selection-rules")).toBeDisabled();
  await expect(page.getByTestId("tracks-scope")).toContainText("0 di 1");
  await toggle.click();
  await expect(page.getByTestId("run-pipeline")).toBeDisabled();
  await expect(page.getByTestId("tracks-scope")).toContainText("0 di 1");
  await page.getByTestId("deselect").click();
  await expect(page.getByTestId("album-filter")).toHaveValue("all");
  await expect(page.getByTestId("run-pipeline")).toBeEnabled();
});

test("guided findings open only the current album for normalization and return focus on closing the queue", async ({api,page})=>{
  await api.openWorkspace("Acquisti/HDtracks");
  const [first] = await api.albums();
  const {tracks}=await api.json<{tracks:{id:number}[]}>("get","/api/albums/"+first!.id+"/tracks");
  await api.json("post","/api/tracks/edit",{items:tracks.map(tr=>({track_id:tr.id,ops:[{op:"remove",key:"DATE"},{op:"remove",key:"YEAR"}]}))});
  await api.applyPipeline();
  await page.goto("/#/");
  await page.getByRole("tab",{name:/^Revisione/}).click();
  const start = page.getByRole("button",{name:"Avvia la revisione guidata"});
  await start.click();
  await page.getByRole("button",{name:"Torna all’elenco"}).click();
  await expect(start).toBeFocused();
  await start.press("Enter");
  await page.getByTestId("review-normalize-album").click();
  await expect(page).toHaveURL(new RegExp("/album/"+first!.id+"\\?review=normalize"));
  await expect(page.getByTestId("normalization")).toBeVisible();
});
