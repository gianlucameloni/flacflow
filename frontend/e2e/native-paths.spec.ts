import { expect, test } from "@playwright/test";
import { joinPath, repeatsSegment } from "../src/archivePaths";
import { comparablePath, isAbsolutePath, siblingPath } from "../src/nativePaths";

test("export and archive controls accept the server's native path syntax", () => {
  expect(isAbsolutePath("C:relative")).toBe(false);
  expect(isAbsolutePath("C:\\Music")).toBe(true);
  expect(isAbsolutePath("\\\\Library\\Share")).toBe(true);
  expect(comparablePath("C:\\Music\\")).toBe(comparablePath("c:/music"));
  expect(comparablePath("/Music/")).toBe("/Music");
  expect(siblingPath("C:\\Music\\mp3\\", "phone")).toBe("C:\\Music\\phone");
  expect(siblingPath("\\\\Server\\Share", "phone")).toBe("\\\\Server\\Share\\phone");
  expect(siblingPath("/music/mp3", "phone")).toBe("/music/phone");
  expect(joinPath("D:\\Archive\\", "Artist/Album")).toBe("D:\\Archive\\Artist\\Album");
  expect(repeatsSegment("D:\\Archive\\Purchases", "Purchases/Bandcamp")).toBe("Purchases");
});
