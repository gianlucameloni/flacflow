import { translate, useT, type MsgText } from "../../i18n";
import { SOURCE_NAME } from "../intlShared";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";

export function LocalConfirmation({
  fields,
  onBack,
  onContinue,
}: {
  fields: { tag: string; n: number }[];
  onBack: () => void;
  onContinue: () => void;
}) {
  const t = useT();
  return (
    <Dialog
      enterPrimary
      open
      onClose={onBack}
      title={t("norm.localTitle")}
      testId="norm-local-confirm"
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onBack}>{t("norm.returnToIdentify")}</Button>
          <Button variant="primary" data-testid="norm-local-continue" onClick={onContinue}>
            {t("norm.continueLocal")}
          </Button>
        </div>
      }
    >
      <p>{t("norm.localGaps")}</p>
      <ul className="flex flex-wrap gap-2">
        {fields.map(({ tag, n }) => (
          <li key={tag} className="rounded-control bg-zinc-100 px-2 py-1 text-sm dark:bg-zinc-800">
            <strong>{tag}</strong> · {t("count.track", { n })}
          </li>
        ))}
      </ul>
      <p>{t("norm.localHelp")}</p>
    </Dialog>
  );
}

type Failure = MsgText | (Error & { status?: number; code?: string });

// Catalog messages can contain signed URLs, request bodies and exception text.
// Preserve known categories and status codes only, even inside closed details.
export function providerDetail(error: Failure): string {
  const code = error && typeof error === "object" ? error.code : "";
  switch (code) {
    case "edition.invalid_release":
    case "edition.discogs_unavailable":
    case "edition.itunes_unavailable":
    case "cover_search.timeout":
    case "cover_search.bad_response":
    case "cover_search.cache_full":
    case "cover_search.expired":
    case "cover_search.pixel_limit":
    case "cover_search.download_failed":
    case "cover_search.host_not_allowed":
    case "fanart.invalid":
    case "fanart.unavailable":
      return translate(`be.${code}`);
    case "cover_search.conn_failed":
      return translate("norm.connectionFailed");
  }
  const msg = typeof error === "string" ? error : (error?.message ?? "");
  const http = /\bHTTP(?:\/\d(?:\.\d)?)?\s*(?:error\s*)?[:·-]?\s*([45]\d{2})\b/i.exec(msg)?.[1];
  const status = error instanceof Error ? error.status : typeof error === "object" ? error?.params?.code : null;
  const value = String(status ?? http ?? "");
  if (/^[45]\d{2}$/.test(value)) return translate("be.cover_search.http", { code: value });
  return translate("norm.providerFailed");
}

function sourceName(source?: string) {
  if (source === "musicbrainz" || source === "discogs" || source === "itunes") return SOURCE_NAME[source];
  if (source === "caa" || source === "fanart") return translate(`coverSearch.provider.${source}`);
  return "";
}

interface Props {
  issues?: { source: string; error: MsgText }[];
  errors?: (Error | null | undefined)[];
  partial?: boolean;
  busy?: boolean;
  retry: () => void;
  label?: string;
  testId?: string;
  image?: boolean;
}

/** Lookup errors only. Save, apply, preview and Undo keep their own error paths. */
export function ProviderIssues({
  issues = [],
  errors = [],
  partial,
  busy,
  retry,
  label,
  testId = "norm-provider-issues",
  image,
}: Props) {
  const t = useT();
  const details = new Set(
    issues.map(({ source, error }) => {
      const provider = sourceName(source);
      const detail = providerDetail(error);
      return provider ? t("coverSearch.providerError", { provider, error: detail }) : detail;
    }),
  );
  for (const error of errors) if (error) details.add(providerDetail(error));
  if (!details.size) return null;
  const message = t(image ? "coverSearch.imageUnavailable" : partial ? "norm.providerPartial" : "norm.providerUnavailable");
  return (
    <Alert tone="warn" data-testid={testId} className={image ? "!p-1 !text-xs" : ""}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>
          {label ? label + " · " : ""}
          {message}
        </span>
        <Button size="sm" onClick={retry} disabled={busy}>
          {t("common.retry")}
        </Button>
      </div>
      <details className="mt-1 text-xs">
        <summary className="cursor-pointer">{t("norm.providerIssues")}</summary>
        <ul className="mt-1">
          {[...details].map((detail) => (
            <li key={detail}>{detail}</li>
          ))}
        </ul>
      </details>
    </Alert>
  );
}
