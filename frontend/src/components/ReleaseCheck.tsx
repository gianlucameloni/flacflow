import { useMutation } from "@tanstack/react-query";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

const repo = "gianlucameloni/flacflow";

function parts(version: unknown) {
  if (typeof version !== "string" || !/^v?\d+\.\d+\.\d+$/.test(version)) return null;
  const numbers = version.replace(/^v/, "").split(".").map(Number);
  return numbers.every(Number.isSafeInteger) ? numbers : null;
}

async function latestRelease() {
  const response = await fetch(`https://api.github.com/repos/${repo}/releases/latest`, {
    credentials: "omit",
    referrerPolicy: "no-referrer",
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error();
  const { tag_name: tag } = await response.json();
  const numbers = parts(tag);
  if (!numbers || !tag.startsWith("v")) throw new Error();
  return { tag: String(tag), numbers };
}

function status(current: string, latest: number[]) {
  const installed = parts(current);
  if (!installed) return "release.latest";
  const delta = latest.map((part, i) => part - installed[i]!).find(Boolean);
  if (!delta) return "release.current";
  return delta > 0 ? "release.update" : "release.latest";
}

export function ReleaseCheck({ version }: { version: string }) {
  const t = useT();
  const check = useMutation({ mutationFn: latestRelease, meta: { inline: true }, networkMode: "always", retry: false });
  return (
    <div className="space-y-2 pt-2">
      <Button disabled={check.isPending} onClick={() => check.mutate()}>{t("release.check")}</Button>
      <div role="status">
        {check.isPending && t("release.checking")}
        {check.isError && t("release.error")}
        {check.data && (
          <>
            {t(status(version, check.data.numbers), { version: check.data.tag })}{" "}
            <a className="underline" target="_blank" rel="noreferrer"
              href={`https://github.com/${repo}/releases/tag/${check.data.tag}`}>{t("release.notes")}</a>
          </>
        )}
      </div>
    </div>
  );
}
