import { useT } from "../i18n";
import type { AlbumRow } from "./libraryAlbumTags";

const fields = ["COMPOSER","ALBUMCOMPOSER","LYRICIST","ARRANGER","PERFORMER","ASSOCIATEDPERFORMER","CHOIR","CONDUCTOR","PRODUCER","ADDITIONALPRODUCTION","VOCALPRODUCER","RECORDINGENGINEER","MIXER","MASTERINGENGINEER","COPYRIGHT"] as const;

export function ReleaseCredits({ rows }: { rows: AlbumRow[] }) {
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
    return { role, people };
  }).filter(item => item.people.size);
  if (!credits.length) return null;
  return <details className="my-3 min-w-0 text-sm wrap-anywhere" data-testid="release-credits">
    <summary className="cursor-pointer font-medium">{t("releaseCredits.heading")}</summary>
    <dl>{credits.map(({ role, people }) => <div key={role} className="mt-2 border-t pt-2">
      <dt className="font-medium">{t(`releaseCredits.${role}` as const)}</dt>
      {[...people].map(([name, tracks]) => <dd key={name}>
        {tracks.length === rows.length ? name : <details>
          <summary>{name} · {t("count.track", { n: tracks.length })}</summary>
          <p className="record-muted">{tracks.join(" · ")}</p>
        </details>}
      </dd>)}
    </div>)}</dl>
  </details>;
}
