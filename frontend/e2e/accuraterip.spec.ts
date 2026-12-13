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

test("AccurateRip checks a supplied binary reference against real staged PCM", async ({ page, api, state }) => {
  const folder = fs.mkdtempSync(path.join(state.source, "ar-test-"));
  const image = path.join(folder, "image.flac");
  try {
    execFileSync("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1", "-ac", "2", "-sample_fmt", "s16", image]);
    fs.writeFileSync(path.join(folder, "album.cue"), 'PERFORMER "Test"\nTITLE "Test Rip"\nFILE "image.flac" WAVE\nTRACK 01 AUDIO\n  INDEX 01 00:00:00\nTRACK 02 AUDIO\n  INDEX 01 00:00:25\n');
    await api.openWorkspace(`${path.basename(folder)}/album.cue`);
    const [album] = await api.albums();
    await page.goto(`/#/album/${album!.id}`);
    await page.getByRole("button", { name: "Report qualità album" }).click();
    const panel = page.getByRole("region", { name: "Verifica AccurateRip" });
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
  } finally {
    await api.closeWorkspace();
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
