import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

async function chooseFolder(page: Page, button: string, root: string, choose: string) {
  await page.getByRole("button", { name: button }).click();
  const picker = page.getByTestId("folder-picker");
  await picker.getByRole("button", { name: root, exact: true }).click();
  await picker.getByRole("button", { name: choose, exact: true }).click();
}

test("device profiles restore a folder pair and can be renamed and updated", async ({ page, state }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await page.goto("/#/tools/player-copy");
  await chooseFolder(page, "Choose exported audio folder", state.exportFlac, "Choose this folder");
  await chooseFolder(page, "Choose player folder", state.exportPhone, "Choose this folder");
  await page.getByRole("button", { name: "Save as new profile" }).click();
  await page.getByLabel("Profile name").fill("Road player");
  await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByLabel("Device profile")).toHaveValue("Road player");

  await page.reload();
  await page.getByLabel("Device profile").selectOption("Road player");
  await expect(page.getByTestId("player-copy-source")).toHaveText(state.exportFlac);
  await expect(page.getByTestId("player-copy-target")).toHaveText(state.exportPhone);
  await expect(page.getByTestId("player-copy-preview")).toHaveCount(0);

  await page.getByRole("button", { name: "Update profile" }).click();
  await page.getByLabel("Profile name").fill("Portable library");
  await page.getByRole("dialog").getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByLabel("Device profile")).toHaveValue("Portable library");
  await expect(page.getByLabel("Device profile").getByRole("option", { name: "Road player" })).toHaveCount(0);
});

test("Italian device profiles reject duplicate names and ask before removal", async ({ page, state }) => {
  await page.addInitScript((folders) => {
    if (!localStorage.getItem("flacflow.playerCopy.profiles")) {
      localStorage.setItem("flacflow.playerCopy.profiles", JSON.stringify([{ name: "Lettore", folders }]));
    }
  }, { source: state.exportFlac, target: state.exportPhone });
  await page.goto("/#/tools/player-copy");
  const select = page.getByLabel("Profilo del dispositivo");
  await select.selectOption("Lettore");
  await page.getByRole("button", { name: "Salva come nuovo profilo" }).click();
  await page.getByLabel("Nome del profilo").fill(" lettore ");
  await expect(page.getByRole("dialog").getByRole("status")).toHaveText("Esiste già un profilo con questo nome.");
  await page.getByRole("dialog").getByRole("button", { name: "Annulla" }).click();
  await page.getByRole("button", { name: "Rimuovi", exact: true }).click();
  await page.getByRole("dialog", { name: "Rimuovere il profilo «Lettore»?" }).getByRole("button", { name: "Rimuovi" }).click();
  await expect(select.getByRole("option", { name: "Lettore" })).toHaveCount(0);
});
