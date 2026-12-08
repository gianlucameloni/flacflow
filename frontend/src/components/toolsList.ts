import { FolderTree, GitCompareArrows, ShieldCheck, type LucideIcon } from "lucide-react";
import type { MessageKey } from "../i18n";

export interface ToolInfo {
  to: "/tools/compare" | "/tools/folder-check" | "/tools/apply-structure";
  icon: LucideIcon;
  title: MessageKey;
  /** one line, shown in the Tools menu and on the cards of the Tools page */
  description: MessageKey;
}

/** The tools of the "Strumenti" menu, in menu order. */
export const TOOLS: ToolInfo[] = [
  { to: "/tools/compare", icon: GitCompareArrows, title: "compare.compare", description: "tools.descCompare" },
  { to: "/tools/folder-check", icon: ShieldCheck, title: "common.folderCheck", description: "tools.descFolderCheck" },
  { to: "/tools/apply-structure", icon: FolderTree, title: "common.applyStructure", description: "tools.descApplyStructure" },
];
