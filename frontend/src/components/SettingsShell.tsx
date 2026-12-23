import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw } from "lucide-react";
import { type ReactNode, createContext, useContext } from "react";
import { api } from "../api/client";
import { useFormGuard } from "../hooks/useUnsaved";
import { SECTION_LABEL, type SectionId, type SettingsGroup, type SettingsTarget } from "../pages/settingsSections";
import { useT } from "../i18n";
import { toast } from "./Toast";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Spinner } from "./ui/Spinner";

export const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Where a link inside Settings goes (through the page, so the unsaved-changes guard runs first). */
export interface SettingsNav {
  go: (target: SettingsTarget, extra?: { provider?: number }) => void;
  /** a provider asked for by a link (`?provider=`): the Rules section selects it */
  provider: number | null;
}
const NavContext = createContext<SettingsNav>({ go: () => undefined, provider: null });
export const SettingsNavProvider = NavContext.Provider;
export const useSettingsNav = () => useContext(NavContext);

/** Text link to another section of Settings. */
export function SettingsLink({ group, section, provider, children, testId }: { group: SettingsGroup; section: SectionId; provider?: number; children: ReactNode; testId?: string }) {
  const { go } = useSettingsNav();
  return (
    <button type="button" className="link rounded text-left underline-offset-2 hover:underline" data-testid={testId} onClick={() => go({ group, section } as SettingsTarget, { provider })}>
      {children}
    </button>
  );
}

export function Loading() {
  const t = useT();
  return (
    <p className="flex items-center gap-2 text-sm text-zinc-500 dark:text-zinc-400">
      <Spinner /> {t("common.loading")}
    </p>
  );
}

/** A section: title, one sentence about what it is for, one line about where it takes effect (with a link). */
export function SectionShell({ title, intro, effect, children, testId, scope, related }: {
  title: ReactNode;
  intro: ReactNode;
  effect?: ReactNode;
  children: ReactNode;
  testId?: string;
  scope?: "device" | "shared" | "external" | "restart";
  related?: SettingsTarget;
}) {
  const t = useT();
  return (
    <section className="space-y-4" data-testid={testId}>
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">{title}</h2>
          {scope && <Badge>{t(`settingsScope.${scope}`)}</Badge>}
        </div>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">{intro}</p>
        {effect && (
          <p className="text-xs text-zinc-500 dark:text-zinc-400" data-testid="section-effect">
            {effect}
          </p>
        )}
        {related && <div className="text-sm">
          {t("settingsNav.related")}{" "}
          <SettingsLink {...related}>{t(SECTION_LABEL[related.section])}</SettingsLink>
        </div>}
      </header>
      {children}
    </section>
  );
}

/** «Ripristina predefinito» of a numeric field. */
export function RestoreDefault({ onClick, disabled, testId }: { onClick: () => void; disabled: boolean; testId?: string }) {
  const t = useT();
  return (
    <Button size="sm" variant="ghost" icon={RotateCcw} onClick={onClick} disabled={disabled} data-testid={testId}>
      {t("settings.restoreDefault")}
    </Button>
  );
}

export const useGeneral = () => useQuery({ queryKey: ["general-settings"], queryFn: api.generalSettings });

type PutBody = Parameters<typeof api.putGeneralSettings>[0];

/**
 * One form of the former «Generali» tab: its own guard (the sticky bar and the leave dialog list it) and a PARTIAL
 * `PUT /api/settings/general` with only its own keys.
 */
export function useGeneralForm(opts: { id: string; label: string; dirty: boolean; valid: boolean; body: () => PutBody; reset: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.putGeneralSettings(opts.body()),
    onSuccess: (settings) => {
      qc.setQueryData(["general-settings"], settings);
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      toast(t("common.settingsSaved"));
      void qc.invalidateQueries({ queryKey: ["general-settings"] });
      void qc.invalidateQueries({ queryKey: ["export-settings"] });
      if (opts.id === "general:archive") {
        qc.removeQueries({ queryKey: ["cleanup-draft"] });
        void qc.invalidateQueries({ queryKey: ["cleanup-preview"] });
      }
    },
    onError: (e) => toast(errMsg(e), "error"),
  });
  useFormGuard({ id: opts.id, label: opts.label, dirty: opts.dirty, saving: save.isPending, valid: opts.valid, save: () => save.mutateAsync(), discard: opts.reset });
  return save;
}
