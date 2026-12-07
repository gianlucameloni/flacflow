import { RestructurePanel } from "../components/RestructurePanel";
import { PageHeader } from "../components/ui/PageHeader";

/** "Strumenti": tools that work on folders under the export roots, independent of the workspace. */
export function ToolsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Strumenti" subtitle="Applica struttura: riorganizza una cartella già esportata con un template." />
      <RestructurePanel />
    </div>
  );
}
