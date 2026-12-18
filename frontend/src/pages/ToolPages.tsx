import { LibraryActivity } from "../components/LibraryActivity";
import { HistoryPanel } from "../components/HistoryPanel";
import { FolderCheckPanel } from "../components/FolderCheckPanel";
import { PlayerCopyPanel } from "../components/PlayerCopyPanel";
import { RestructurePanel } from "../components/RestructurePanel";
import { PageHeader } from "../components/ui/PageHeader";
import { useT } from "../i18n";

export function FolderCheckPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("tools.titleFolderCheck")}
        subtitle={t("tools.subtitleFolderCheck")}
        breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("common.folderCheck") }]}
      />
      <FolderCheckPanel />
    </div>
  );
}

export function ApplyStructurePage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("tools.titleApplyStructure")}
        subtitle={t("tools.subtitleApplyStructure")}
        breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("common.applyStructure") }]}
      />
      <RestructurePanel />
    </div>
  );
}

export function HistoryPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("tools.exportHistory")}
        subtitle={t("tools.subtitleHistory")}
        breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("tools.exportHistory") }]}
      />
      <LibraryActivity />
      <HistoryPanel />
    </div>
  );
}


export function PlayerCopyPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("tools.playerCopy")}
        subtitle={t("tools.playerCopyDesc")}
        breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("tools.playerCopy") }]}
      />
      <PlayerCopyPanel />
    </div>
  );
}
