import type { Publication } from "../api/types";
import { useT } from "../i18n";

export function PublicationDetails({ incoming, indexed }: { incoming?: Publication; indexed?: Publication }) {
  const t = useT();
  const keys = [...new Set([...Object.keys(incoming ?? {}), ...Object.keys(indexed ?? {})])];
  if (!keys.length) return null;
  function show(key: string, field?: Publication[string]) {
    if (!field) return "—";
    return <>
      {field.status !== "complete" && <strong className="block">
        {t(field.status === "conflict" ? "publication.conflicting" : "publication.partial")}
      </strong>}
      {Object.entries(field.sources).map(([source, values]) =>
        <div key={source}>{values.join(" / ")} {source !== key && <small>({source})</small>}</div>)}
    </>;
  }
  return <details className="min-w-0 text-sm" data-testid="publication-details">
    <summary className="cursor-pointer font-medium">{t("publication.details")}</summary>
    <table className="mt-2 w-full table-fixed text-left wrap-anywhere">
      <thead><tr>
        <th scope="col">{t("publication.field")}</th>
        {incoming && <th scope="col">{t("common.workspace")}</th>}
        <th scope="col">{t("purchase.library")}</th>
      </tr></thead>
      <tbody>{keys.map(key => <tr key={key} className="border-t border-current/20 align-top">
        <th scope="row" className="py-1 pr-2 font-mono text-xs">{key}</th>
        {incoming && <td className="py-1 pr-2">{show(key, incoming[key])}</td>}
        <td className="py-1">{show(key, indexed?.[key])}</td>
      </tr>)}</tbody>
    </table>
  </details>;
}
