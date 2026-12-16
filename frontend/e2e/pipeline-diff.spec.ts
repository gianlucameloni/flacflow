import { expect, test } from "./fixtures";

test("mobile review groups exact changes, expands with the keyboard and keeps filtered-out changes in Apply", async ({ page, api }) => {
  await page.setViewportSize({width:390,height:844});
  await page.emulateMedia({ colorScheme: "dark" });
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const id = album!.id;
  const added = { key:"LABEL", old_key:null, kind:"added", old:[], new:["Moon"] };
  const rename = { key:"ARTIST", old_key:"artist", kind:"changed", old:["A ; B"], new:["A","B"] };
  const removed = { key:"COMMENT",old_key:"COMMENT",kind:"removed",old:["Store"],new:[] };
  const pictures={before:[{hash:"a",type:3}],after:[{hash:"b",type:3}]};
  const track=(n:number)=>({
    track_id:n, title:"Title "+n, tracknumber:"01", rel_path:"CD"+n+"/01.flac",filename:"01.flac",
    tags:n===1?[added,rename,removed]:[added],pictures:n===1?pictures:null,
  });
  const requests: unknown[]=[];
  await page.route("**/api/pipeline/preview",async route=>{
    requests.push(route.request().postDataJSON());
    const response=await route.fetch();
    const data=await response.json();
    Object.assign(data.albums[0],{tracks:[track(1),track(2)],rule_conflicts:1,rule_conflict_fields:["ARTIST"]});
    await route.fulfill({response,json:{...data,changed_tracks:2,token:"test-preview"}});
  });
  await page.route("**/api/pipeline/apply",route=>route.fulfill({status:409,json:{detail:"Stale preview"}}));
  await page.goto("/#/album/"+id);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-rules").click();
  await page.getByTestId("advanced-run").click();
  const dialog=page.getByTestId("pipeline-dialog");
  const rows=dialog.getByTestId("pipeline-change");
  await expect(rows).toHaveCount(4);
  await expect(dialog.getByTestId("pipeline-conflicts")).toContainText("ARTIST");
  await expect(dialog.getByTestId("pipeline-total")).toContainText("4 modifiche ai tag");
  await expect(rows.filter({hasText:"ARTIST"})).toContainText("Rinomina e modifica");
  const expand = dialog.getByRole("button",{name:"LABEL · 2 tracce"});
  await expand.focus();
  await page.keyboard.press("Enter");
  await expect(dialog.getByText("CD2/01.flac")).toBeVisible();
  expect(await dialog.locator("[data-dialog-body]").evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThan(2);
  const filtered=dialog.getByRole("button",{name:/^Rimozioni/});
  await filtered.click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText("COMMENT");
  await expect(dialog.getByTestId("pipeline-total")).toContainText("2 tracce · 4 modifiche ai tag");
  const applying=page.waitForRequest(r=>r.url().endsWith("/api/pipeline/apply"));
  const apply = dialog.getByRole("button",{name:"Applica",exact:true});
  await apply.click();
  expect((await applying).postDataJSON()).toEqual({album_ids:[id],token:"test-preview"});
  expect(requests).toEqual([{album_ids:[id]}]);
  await expect(dialog.getByText("Stale preview")).toBeVisible();
  await expect(apply).toBeDisabled();
});

test("choosing a different rules profile refreshes the comparison and discloses assignment scope", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const id = album!.id;
  await page.goto("/#/album/"+id);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-rules").click();
  await page.getByTestId("advanced-run").click();
  const dialog=page.getByTestId("pipeline-dialog");
  const provider=dialog.getByTestId("pipeline-provider");
  await expect(provider).toBeEnabled();
  const current=await provider.inputValue();
  const next=await provider.locator("option").evaluateAll((options,old)=>options.map(o=>(o as HTMLOptionElement).value).find(v=>v && v!==old),current);
  expect(next).toBeTruthy();
  const reload = page.waitForRequest(r=>r.url().endsWith("/api/pipeline/preview") && !!r.postDataJSON().providers);
  await provider.selectOption(next!);
  expect((await reload).postDataJSON().providers).toEqual({[id]:Number(next)});
  await expect(dialog.getByText("Scelto ora")).toBeVisible();
  await expect(dialog.getByText(/La conferma aggiorna il profilo/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-rules").click();
  await page.getByTestId("advanced-run").click();
  await expect(provider).toHaveValue(current);
});
