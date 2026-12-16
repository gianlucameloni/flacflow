import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

function v2(pcm: Buffer, first: boolean, last: boolean): number {
  let result = 0n;
  for (let n = first ? 2940 : 1; n <= pcm.length / 4 - (last ? 2940 : 0); n++) {
    const product = BigInt(n) * BigInt(pcm.readUInt32LE((n - 1) * 4));
    result += (product & 0xffffffffn) + (product >> 32n);
  }
  return Number(result & 0xffffffffn);
}

test("AccurateRip is off by default, verifies local references when enabled, and can be turned off", async ({ page, api, state }) => {
  const folder = fs.mkdtempSync(path.join(state.source, "ar-test-"));
  const image = path.join(folder, "image.flac");
  const settingsUrl = "/#/settings?tab=system&section=experimental";
  const settingsEndpoint = "/api/settings/general";
  const readEnabled = async () => (await api.json<{ accuraterip_enabled: boolean }>("get", settingsEndpoint)).accuraterip_enabled;
  const toggle = page.getByRole("checkbox", { name: "Attiva la verifica AccurateRip" });
  const report = page.getByRole("dialog", { name: "Report qualità album" });
  const panel = report.getByRole("region", { name: "Verifica AccurateRip" });
  const requests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.endsWith("/accuraterip")) requests.push(request.method());
  });
  const before = await readEnabled();
  try {
    expect(before).toBe(false);
    execFileSync("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1", "-ac", "2", "-sample_fmt", "s16", image]);
    fs.writeFileSync(path.join(folder, "album.cue"), 'PERFORMER "Test"\nTITLE "Test Rip"\nFILE "image.flac" WAVE\nTRACK 01 AUDIO\n  INDEX 01 00:00:00\nTRACK 02 AUDIO\n  INDEX 01 00:00:25\n');
    await api.openWorkspace(`${path.basename(folder)}/album.cue`);
    const [album] = await api.albums();
    const openReport = async () => {
      await page.goto(`/#/album/${album!.id}`);
      await page.getByTestId("more-button").click();
      await page.getByTestId("advanced-check").click();
      await page.getByRole("menuitem", { name: "Report qualità album" }).click();
      await expect(report.getByText("Confronta edizioni", { exact: true })).toBeVisible();
    };
    await openReport();
    await expect(panel).toHaveCount(0);
    expect(requests).toEqual([]);

    await page.goto(settingsUrl);
    await expect(page.getByRole("heading", { name: "Funzionalità sperimentali" })).toBeVisible();
    await expect(toggle).toBeVisible();
    await expect(toggle).not.toBeChecked();
    await toggle.check();
    await expect(page.getByTestId("unsaved-bar")).toBeVisible();
    expect(await readEnabled()).toBe(false);
    await page.getByTestId("unsaved-save").click();
    await expect.poll(readEnabled).toBe(true);
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(toggle).toBeChecked();
    await openReport();
    const filename = "dBAR-002-00000064-00000114-04000102.bin";
    await expect(panel).toContainText(filename);
    const pcm = execFileSync("flac", ["--silent", "--decode", "--stdout", "--force-raw-format", "--endian=little", "--sign=signed", image]);
    const splitByte = 25 * 588 * 4;
    const blob = Buffer.alloc(13 + 2 * 9);
    blob.writeUInt8(2, 0);
    blob.writeUInt32LE(100, 1);
    blob.writeUInt32LE(276, 5);
    blob.writeUInt32LE(0x04000102, 9);
    blob.writeUInt8(3, 13);
    blob.writeUInt32LE(v2(pcm.subarray(0, splitByte), true, false), 14);
    blob.writeUInt8(7, 22);
    blob.writeUInt32LE(v2(pcm.subarray(splitByte), false, true), 23);

    const file = panel.getByLabel("File di riferimento dBAR");
    const check = panel.getByRole("button", { name: "Verifica con il riferimento" });
    await file.setInputFiles({ name: filename, mimeType: "application/octet-stream", buffer: blob });
    await check.click();
    await expect(panel).toContainText("Tutte le tracce corrispondono a un record del riferimento con AccurateRip v2.");
    blob.writeUInt32LE(0, 23);
    await file.setInputFiles({ name: filename, mimeType: "application/octet-stream", buffer: blob });
    await check.click();
    await expect(panel).toContainText("Nessun record del riferimento corrisponde a tutte le tracce a offset zero.");
    expect(requests).toEqual(["GET", "POST", "POST"]);

    await page.goto(settingsUrl);
    await toggle.uncheck();
    await page.getByTestId("unsaved-save").click();
    await expect.poll(readEnabled).toBe(false);
    await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
    await page.reload();
    await expect(toggle).toBeVisible();
    await expect(toggle).not.toBeChecked();
    await openReport();
    await expect(panel).toHaveCount(0);
    expect(requests).toEqual(["GET", "POST", "POST"]);
  } finally {
    await api.json("put", settingsEndpoint, { accuraterip_enabled: before });
    await api.closeWorkspace();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
