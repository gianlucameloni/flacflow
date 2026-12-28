import { useNavigate } from "@tanstack/react-router";
import { Command } from "lucide-react";
import type { CommandAction } from "../hooks/useCommands";
import { useEffect, useId, useRef, useState } from "react";
import { isHistoryRoute, useHistory } from "../hooks/useHistory";
import { useT, type MessageKey } from "../i18n";
import { GROUPS, GROUP_LABEL, SECTION_LABEL, sectionsOf, settingsMatcher, searchText } from "../pages/settingsSections";
import { TOOLS } from "./toolsList";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

export function CommandMenu({ path, workspacePath, toClean, onShortcuts, workbenchCommands, workspaceCommands }: {
  path: string;
  workspacePath: "/" | "/cleanup";
  toClean: boolean;
  onShortcuts: () => void;
  workbenchCommands: CommandAction[];
  workspaceCommands: CommandAction[];
}) {
  const t = useT();
  const navigate = useNavigate();
  const history = useHistory();
  const loaded = history.workspace?.status === "loaded";
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const pendingAction = useRef<CommandAction["run"] | null>(null);
  const optionsId = useId();
  const show = () => {
    setQuery("");
    setActive(0);
    setOpen(true);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.repeat || !(e.ctrlKey || e.metaKey)
        || e.shiftKey || e.altKey || e.key.toLowerCase() !== "k") return;
      if (document.querySelector("dialog[open], [role=menu], [data-testid=cell-editor]")) return;
      e.preventDefault();
      show();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open || !pendingAction.current) return;
    const run = pendingAction.current;
    pendingAction.current = null;
    run();
  }, [open]);

  const matches = settingsMatcher(t, query);
  const commands: (CommandAction & { groupLabel?: MessageKey })[] = [
    { label: "nav.workspace", run: () => void navigate({ to: workspacePath }) },
    { label: "nav.library", run: () => void navigate({ to: "/library" }) },
    { label: "nav.settings", run: () => void navigate({ to: "/settings" }) },
    ...TOOLS.map(({ title, to, search }) => ({
      label: title, run: () => void navigate({ to, search }),
    })),
    { label: "common.keyboardShortcuts", run: onShortcuts },
    ...workbenchCommands,
    ...workspaceCommands,
    ...GROUPS.flatMap((tab) => sectionsOf(tab).filter(section => matches(tab, section)).map((section) => ({
      label: SECTION_LABEL[section], groupLabel: GROUP_LABEL[tab],
      run: () => void navigate({ to: "/settings", search: { tab, section } }),
    }))),
  ];
  if (loaded) {
    commands.push({ label: "common.export", run: () => void navigate({ to: "/export" }) });
    if (toClean) commands.push({ label: "common.cleanup", run: () => void navigate({ to: "/cleanup" }) });
    if (isHistoryRoute(path)) {
      if (history.canUndo) commands.push({ label: "workspace.undo", run: history.undo });
      if (history.canRedo) commands.push({ label: "workspace.redo", run: history.redo });
    }
  }

  const terms = searchText(query).trim().split(/\s+/);
  const results = commands.filter(({ label, groupLabel }) => {
    if (groupLabel) return true; // Settings already matched group, label and keywords.
    const text = searchText(t(label));
    return terms.every((term) => text.includes(term));
  });
  const selected = Math.min(active, results.length - 1);
  const optionId = (index: number) => `${optionsId}-${index}`;
  useEffect(() => {
    if (open && selected >= 0) document.getElementById(optionId(selected))?.scrollIntoView?.({ block: "nearest" });
  }, [open, selected, optionsId]);

  const choose = (index: number) => {
    if (!results[index]) return;
    pendingAction.current = results[index].run;
    setOpen(false);
  };

  return (
    <>
      <CommandMenuButton onClick={show} />
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title={t("commands.title")}
        testId="command-menu"
        footer={<Button onClick={() => setOpen(false)}>{t("common.close")}</Button>}
      >
        <input
          data-dialog-focus
          autoFocus
          className="input w-full"
          role="combobox"
          aria-label={t("commands.search")}
          placeholder={t("commands.search")}
          aria-autocomplete="list"
          aria-expanded={true}
          aria-controls={optionsId}
          aria-activedescendant={selected >= 0 ? optionId(selected) : undefined}
          value={query}
          onChange={(e) => {
            setQuery(e.currentTarget.value);
            setActive(0);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              if (results.length === 0) return;
              e.preventDefault();
              setActive((selected + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length);
            } else if (e.key === "Enter") {
              e.preventDefault();
              choose(selected);
            }
          }}
        />
        <ul id={optionsId} role="listbox" aria-label={t("commands.title")} className="max-h-64 overflow-auto">
          {results.map(({ label, groupLabel }, i) => (
            <li
              id={optionId(i)}
              key={`${groupLabel ?? ""}-${label}`}
              role="option"
              aria-selected={i === selected}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(i)}
              className={`cursor-pointer rounded-chip px-3 py-2 text-sm ${i === selected ? "bg-indigo-100 text-indigo-900 dark:bg-indigo-950 dark:text-indigo-100" : "hover:bg-zinc-100 dark:hover:bg-zinc-800"}`}
            >
              {groupLabel && <span className="text-xs opacity-80">{t(groupLabel)} › </span>}{t(label)}
            </li>
          ))}
        </ul>
        {results.length === 0 && <p role="status" className="text-sm text-zinc-500 dark:text-zinc-400">{t("commands.empty")}</p>}
      </Dialog>
    </>
  );
}

function CommandMenuButton({ onClick }: { onClick: () => void }) {
  const t = useT();
  const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl+K";
  return (
    <Button
      variant="ghost"
      icon={Command}
      aria-label={`${t("commands.title")} · ${shortcut}`}
      aria-haspopup="dialog"
      aria-keyshortcuts="Control+K Meta+K"
      title={`${t("commands.title")} (${shortcut})`}
      onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onClick(); }}
      data-testid="command-menu-button"
    >
      <span aria-hidden className="hidden text-xs xl:inline">{shortcut}</span>
    </Button>
  );
}
