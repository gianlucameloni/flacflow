import { HardDriveDownload, FolderTree, GitCompareArrows, History, ShieldCheck, Tags, type LucideIcon } from "lucide-react";
import type { MessageKey } from "../i18n";

export interface ToolInfo {
  /** short id: the suffix of the test ids */
  id: string;
  to: "/tools/compare" | "/tools/folder-check" | "/tools/player-copy" | "/tools/apply-structure" | "/tools/history" | "/";
  /** a tool that is a dialog of the Workspace: it opens with this search param on the Workspace route */
  search?: { coverage: "1" };
  icon: LucideIcon;
  title: MessageKey;
  /** one line, shown in the Tools menu and on the cards of the Tools page */
  description: MessageKey;
}

/** The tools of the "Strumenti" menu, in menu order. */
export const TOOLS: ToolInfo[] = [
  { id: "compare", to: "/tools/compare", icon: GitCompareArrows, title: "compare.compare", description: "tools.descCompare" },
  { id: "folder-check", to: "/tools/folder-check", icon: ShieldCheck, title: "common.folderCheck", description: "tools.descFolderCheck" },
  { id: "apply-structure", to: "/tools/apply-structure", icon: FolderTree, title: "common.applyStructure", description: "tools.descApplyStructure" },
  { id: "player-copy", to: "/tools/player-copy", icon: HardDriveDownload, title: "tools.playerCopy", description: "tools.playerCopyDesc" },
  { id: "history", to: "/tools/history", icon: History, title: "tools.exportHistory", description: "tools.descHistory" },
  { id: "tag-coverage", to: "/", search: { coverage: "1" }, icon: Tags, title: "tools.tagCoverage", description: "tools.descTagCoverage" },
];
