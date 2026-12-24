import {dynamics} from "../src/audio/listeningDynamics";
import {test,expect} from "./fixtures";
test("curve and live spectrum stay independent of the listening mix",async({page,api})=>{
 await api.openWorkspace("Acquisti/HDtracks");
 await page.goto("/#/");
 await page.getByTestId("workspace-play").click();
 await page.getByTestId("player-eq-open").click();
 const eq=page.getByTestId("player-eq");
 await eq.getByRole("combobox",{name:"Preset",exact:true}).selectOption("rock");
 await eq.getByLabel("Attiva equalizzatore").check();
 const view=eq.getByLabel("Risposta EQ");
 await view.selectOption("both");
 await expect(eq.locator("figure svg polyline")).toHaveCount(2);
 await expect(eq.locator("figure")).toContainText("Con preamp -6,7 dB");
 await view.selectOption("filters");
 await expect(eq.locator("figure svg polyline")).toHaveCount(1);
 await eq.getByLabel("Vista EQ").selectOption("both");
 const plot=eq.getByTestId("eq-spectrum");
 await plot.scrollIntoViewIfNeeded();
 await expect(plot.locator("polyline")).toHaveCount(2);
 // Both taps must see audio, even when the ordinary dry branch is muted.
 await expect.poll(()=>linesWithSignal()).toBe(2);
 async function linesWithSignal(){
   return plot.locator("polyline").evaluateAll(lines=>lines.filter(line=>
     Array.from((line as SVGPolylineElement).points).some(p=>p.y<95)
   ).length);
 }
 await plot.getByLabel("Blocca").check();
 const frozen=await plot.locator("polyline").first().getAttribute("points");
 await plot.getByText("Impostazioni analizzatore").click();
 await expect(plot.locator("polyline").first()).toHaveAttribute("points",frozen!);
 await expect(eq.getByLabel("Attiva equalizzatore")).toBeChecked();
 await eq.getByLabel("Vista EQ").selectOption("curve");
 await expect(plot).toHaveCount(0);
});

test("dynamics and a second EQ reference stay local to the analysis",async({page,api})=>{
 await api.openWorkspace("Acquisti/HDtracks");
 await page.goto("/#/");
 await page.getByTestId("workspace-play").click();
 await page.getByTestId("player-toggle").click();
 await page.getByTestId("player-eq-open").click();
 const dialog=page.getByTestId(/^player-(eq|spectrum-dialog)$/);
 await dialog.getByRole("combobox",{name:"Preset",exact:true}).selectOption("rock");
 await dialog.getByLabel("Attiva equalizzatore").check();
 await dialog.getByRole("tab",{name:"Spettrogramma"}).click();
 await dialog.getByRole("button",{name:"Dinamica",exact:true}).click();
 const chart=dialog.getByTestId("dynamics-chart");
 await expect(chart).toContainText("dBTP");
 const original=await chart.locator("dd").nth(2).innerText();
 await dialog.getByLabel("Segnale da misurare").selectOption("wet");
 await expect(chart.locator("dd").nth(2)).not.toHaveText(original);
 await chart.getByText("Distribuzione della loudness momentanea").click();
 await chart.getByRole("slider").press("End");
 await dialog.getByRole("button",{name:"Spettrogramma",exact:true}).click();
 await expect(dialog.getByTestId("spectrum-plot")).toHaveCount(3);
 await dialog.getByRole("tab",{name:"A/B & ABX"}).click();
 await dialog.getByLabel("Riferimento A").selectOption({label:"Jazz"});
 await dialog.getByLabel("Compensazione volume").selectOption("rms");
 await dialog.getByRole("button",{name:"Avvia loop A/B"}).click();
 const levels=dialog.getByTestId("comparison-levels");
 await expect(levels).toContainText("Jazz");
 await expect(levels).toContainText("Rock");
 await expect(levels).toContainText("dBFS RMS");
 await dialog.getByLabel("Prove alla cieca").selectOption("16");
 await dialog.getByRole("button",{name:"Avvia ABX (16 prove)"}).click();
 await expect(dialog.getByText("Prova 1 di 16")).toBeVisible();
 await expect(levels).toHaveCount(0);
 await expect(dialog.getByTestId("audio-comparison")).not.toContainText(/Jazz|Rock/);
 await page.keyboard.press("Escape");
 await expect(levels).toContainText("Jazz");
 await dialog.getByRole("button",{name:"Termina loop"}).click();
 await dialog.getByRole("tab",{name:"Equalizzatore",exact:true}).click();
 await expect(dialog.getByRole("combobox",{name:"Preset",exact:true})).toHaveValue("rock");
});

test("level windows exclude lead-in and distinguish silence, incomplete data and channel peaks",()=>{
 const input=new Float32Array(4*48000);
 input[20]=1;
 const silent=dynamics({channels:[input],rate:48000,first:48000});
 expect(silent.integrated).toBeNull();
 expect(silent.truePeak).toBeNull();
 expect(silent.histogram.every(n=>n===0)).toBe(true);
 input[48012]=0.5;
 const result=dynamics({channels:[input,new Float32Array(input.length)],rate:48000,first:48000});
 expect(result.peaks[0]![0]).toBeCloseTo(-6.02,2);
 expect(result.peaks[1]![0]).toBeNull();
 expect(result.truePeak).toBeGreaterThanOrEqual(result.peaks[0]![0]!);
 expect(result.momentary.slice(0,3)).toEqual([null,null,null]);
 expect(result.momentary[3]).toBeGreaterThan(-70);
 expect(result.shortTerm[28]).toBeNull();
 expect(result.shortTerm[29]).not.toBeNull();
});
