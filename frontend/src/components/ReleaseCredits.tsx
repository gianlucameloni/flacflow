import { hasKey, useT } from "../i18n";
import type { AlbumRow } from "./libraryAlbumTags";

export function ReleaseCredits({ rows, fields }: { rows: AlbumRow[]; fields: string[] }) {
  const t = useT();
  const credits = fields.map(role => {
    const people = new Map<string, string[]>();
    for (const { tags, tr, partial } of rows) {
      if (partial) continue;
      for (const name of new Set(tags[role] ?? [])) {
        if (!name.trim()) continue;
        const tracks = people.get(name) ?? [];
        tracks.push(tr.title || tr.path.split("/").pop() || "—");
        people.set(name, tracks);
      }
    }
    const key = `releaseCredits.${role}`;
    return { role, people, label: hasKey(key) ? t(key) : role };
  }).filter(item => item.people.size);
  if (!credits.length) return null;
  return <details className="my-3 min-w-0 text-sm wrap-anywhere" data-testid="release-credits">
    <summary className="cursor-pointer font-medium">{t("releaseCredits.heading")}</summary>
    <dl>{credits.map(({ role, people, label }) => <div key={role} className="mt-2 border-t pt-2">
      <dt className="font-medium">{label}</dt>
      {[...people].map(([name, tracks]) => <dd key={name}>
        {tracks.length === rows.length ? name : <details>
          <summary>{name} · {t("count.track", { n: tracks.length })}</summary>
          <p className="record-muted">{tracks.join(" · ")}</p>
        </details>}
      </dd>)}
    </div>)}</dl>
  </details>;
}
