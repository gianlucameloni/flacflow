import { FolderCheckPanel } from "../components/FolderCheckPanel";
import { RestructurePanel } from "../components/RestructurePanel";
import { PageHeader } from "../components/ui/PageHeader";
import { useT } from "../i18n";

export function FolderCheckPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader
        title={t("common.folderCheck")}
        subtitle={t("tools.descFolderCheck")}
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
        title={t("common.applyStructure")}
        subtitle={t("tools.applyStructureReorganise")}
        breadcrumb={[{ label: t("common.tools"), to: "/tools" }, { label: t("common.applyStructure") }]}
      />
      <RestructurePanel />
    </div>
  );
}
