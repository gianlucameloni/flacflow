import { RestructurePanel } from "../components/RestructurePanel";
import { PageHeader } from "../components/ui/PageHeader";
import { useT } from "../i18n";

/** "Strumenti": tools that work on folders under the export roots, independent of the workspace. */
export function ToolsPage() {
  const t = useT();
  return (
    <div className="space-y-4">
      <PageHeader title={t("common.tools")} subtitle={t("tools.applyStructureReorganise")} />
      <RestructurePanel />
    </div>
  );
}
