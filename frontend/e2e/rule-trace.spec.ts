import { expect, test } from "./fixtures";

test("the pipeline preview can show the tag changes made by each rule", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  const requests: { trace?: boolean }[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/pipeline/preview")) requests.push(request.postDataJSON());
  });

  await page.goto(`/#/album/${album!.id}`);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-rules").click();
  await page.getByTestId("advanced-run").click();
  const toggle = page.getByTestId("pipeline-trace-toggle");
  const trace = page.getByTestId("pipeline-rule-trace");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(trace).toHaveCount(0);
  expect(requests[0]?.trace).toBeUndefined();

  await toggle.click();
  await expect(trace).toContainText("Modifiche ai tag per regola");
  await expect(trace).toContainText("Rimuovi pattern");
  await expect(trace).toContainText("TITLE");
  await expect(trace).toContainText("192kHz24bit");
  expect(requests.some((request) => request.trace === true)).toBe(true);
  await toggle.click();
  await expect(trace).toHaveCount(0);
});
