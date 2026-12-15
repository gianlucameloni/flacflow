import { useNavigate } from "@tanstack/react-router";
import { createContext, useContext, useEffect, useRef } from "react";
import type { MessageKey } from "../i18n";

export type CommandAction = { label: MessageKey; run: () => void };
const WorkspaceCommands = createContext<(commands: CommandAction[]) => void>(() => {});
export const WorkspaceCommandsProvider = WorkspaceCommands.Provider;

export function useWorkspaceCommands(apply: () => void, album: number | null, intlAlbum: number | null) {
  const publish = useContext(WorkspaceCommands);
  const navigate = useNavigate();
  const run = useRef(apply);
  run.current = apply;
  useEffect(() => {
    const commands: CommandAction[] = [{ label: "ui.applyRules", run: () => run.current() }];
    const review = (id: number, panel: string) => void navigate({
      to: "/album/$albumId", params: { albumId: String(id) }, search: { review: panel },
    });
    if (album !== null) commands.push({ label: "onlineFill.title", run: () => review(album, "online_fill") });
    if (intlAlbum !== null) commands.push({ label: "intlReview.menu", run: () => review(intlAlbum, "intl_titles") });
    publish(commands);
    return () => publish([]);
  }, [publish, album, intlAlbum, navigate]);
}

const WorkbenchCommands = createContext<(commands: CommandAction[]) => void>(() => {});

/** Publish actions only while a track grid is mounted. */
export function useWorkbenchCommands(focusFilter: () => void, editSelection: () => void, hasSelection: boolean) {
  const setCommands = useContext(WorkbenchCommands);
  const actions = useRef({ focusFilter, editSelection });
  actions.current = { focusFilter, editSelection };
  useEffect(() => {
    setCommands([
      { label: "shortcuts.filter", run: () => actions.current.focusFilter() },
      ...(hasSelection ? [{ label: "commands.editSelection" as const, run: () => actions.current.editSelection() }] : []),
    ]);
    return () => setCommands([]);
  }, [setCommands, hasSelection]);
}

export const WorkbenchCommandsProvider = WorkbenchCommands.Provider;
