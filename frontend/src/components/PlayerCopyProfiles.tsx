import { useState } from "react";
import type { PlayerCopyFolders } from "../api/types";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { ConfirmDialog } from "./ConfirmDialog";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

interface DeviceProfile {
  name: string;
  folders: PlayerCopyFolders;
}

const STORAGE_KEY = "flacflow.playerCopy.profiles";
const EMPTY_FOLDERS: PlayerCopyFolders = { source: "", target: "" };

export function PlayerCopyProfiles({ folders, disabled, onLoad }: {
  folders: PlayerCopyFolders;
  disabled: boolean;
  onLoad: (folders: PlayerCopyFolders) => void;
}) {
  const t = useT();
  const [profiles, setProfiles] = usePersistentState<DeviceProfile[]>(STORAGE_KEY, []);
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<"new" | "update" | null>(null);
  const [remove, setRemove] = useState(false);
  const trimmed = name.trim();
  const duplicate = profiles.some((profile) =>
    (editing !== "update" || profile.name !== selected) && profile.name.toLocaleLowerCase() === trimmed.toLocaleLowerCase(),
  );
  const canSave = !disabled && folders.source !== "" && folders.target !== "" && folders.source !== folders.target;

  const save = () => {
    if (!editing || !canSave || !trimmed || duplicate) return;
    const profile = { name: trimmed, folders };
    setProfiles(editing === "new" ? [...profiles, profile] : profiles.map((p) => p.name === selected ? profile : p));
    setSelected(trimmed);
    setEditing(null);
  };

  return (
    <>
      <div className="flex flex-wrap items-end gap-2">
        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("tools.playerProfile")}</span>
          <select className="select min-w-48 max-w-full" value={selected} disabled={disabled} onChange={(e) => {
            const next = e.currentTarget.value;
            setSelected(next);
            onLoad(profiles.find((p) => p.name === next)?.folders ?? EMPTY_FOLDERS);
          }}>
            <option value="">{t("tools.playerProfileManual")}</option>
            {profiles.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
          </select>
        </label>
        <Button disabled={!canSave} onClick={() => {
          setName("");
          setEditing("new");
        }}>{t("tools.playerProfileSave")}</Button>
        {selected && (
          <>
            <Button disabled={!canSave} onClick={() => {
              setName(selected);
              setEditing("update");
            }}>{t("tools.playerProfileEdit")}</Button>
            <Button variant="danger-ghost" disabled={disabled} onClick={() => setRemove(true)}>{t("common.remove")}</Button>
          </>
        )}
      </div>
      <Dialog
        enterPrimary
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={t(editing === "update" ? "tools.playerProfileEdit" : "tools.playerProfileSave")}
        footer={
          <>
            <Button onClick={() => setEditing(null)}>{t("common.cancel")}</Button>
            <Button variant="primary" type="submit" form="player-profile-form" disabled={!canSave || !trimmed || duplicate}>
              {t("common.save")}
            </Button>
          </>
        }
      >
        <form id="player-profile-form" className="space-y-1" onSubmit={(e) => {
          e.preventDefault();
          save();
        }}>
          <label className="block text-sm" htmlFor="player-profile-name">{t("tools.playerProfileName")}</label>
          <input id="player-profile-name" className="input w-full" maxLength={60}
            value={name} onChange={(e) => setName(e.currentTarget.value)} />
          {duplicate && <p role="status" className="text-sm text-amber-700 dark:text-amber-300">{t("tools.playerProfileDuplicate")}</p>}
        </form>
      </Dialog>
      <ConfirmDialog
        open={remove}
        title={t("tools.playerProfileRemove", { name: selected })}
        message={t("tools.playerProfileRemoveHelp")}
        confirmLabel={t("common.remove")}
        danger
        onCancel={() => setRemove(false)}
        onConfirm={() => {
          setProfiles(profiles.filter((p) => p.name !== selected));
          setSelected("");
          setRemove(false);
        }}
      />
    </>
  );
}
