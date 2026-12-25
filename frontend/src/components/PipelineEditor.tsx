import { DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { RuleDef } from "../api/types";
import { DiffView } from "./DiffView";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { RuleCard } from "./RuleCard";
import { defaultParams } from "./RuleForm";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";
import { ruleTypeDescription, ruleTypeLabel } from "../lib";
import { useT } from "../i18n";

interface Props {
  /** null = the Common pipeline */
  providerId: number | null;
  rules: RuleDef[];
  common?: RuleDef[];
}

/** Ordered rule list with drag & drop, add-rule picker and the "Prova" panel. */
export function PipelineEditor({ providerId, rules, common = [] }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const types = useQuery({ queryKey: ["rule-types"], queryFn: api.ruleTypes, staleTime: Infinity });
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: wsLoaded });
  const [drafts, setDrafts] = useState<Record<number, RuleDef>>({});
  const changeDraft = (id: number, draft?: RuleDef) => {
    setDrafts(current => {
      const next = { ...current };
      if (draft) next[id] = draft;
      else delete next[id];
      return next;
    });
  };
  const [picker, setPicker] = useState(false);
  const [albumId, setAlbumId] = useState<number | "">("");
  const previewKey = JSON.stringify([albumId, rules, drafts, common]);
  const invalidate = () => void qc.invalidateQueries({ queryKey: ["providers"] });
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const reorder = useMutation({ meta: { inline: true },
    mutationFn: (ids: number[]) => api.reorderRules(providerId, ids),
    onSettled: invalidate,
  });
  const add = useMutation({ meta: { inline: true },
    mutationFn: (type: string) => {
      const info = types.data?.find((t) => t.type === type);
      return api.createRule({ provider_id: providerId, type, params: info ? defaultParams(info.fields) : {} });
    },
    onSuccess: () => {
      setPicker(false);
      invalidate();
    },
  });
  const test = useMutation({ meta: { inline: true },
    mutationFn: async (arg: { label: string; body: Parameters<typeof api.testPipeline>[0] }) => ({
      key: previewKey,
      label: arg.label,
      diff: await api.testPipeline(arg.body),
    }),
  });
  const result = test.data?.key === previewKey ? test.data : null;

  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const ids = rules.map((r) => r.id);
    const from = ids.indexOf(Number(e.active.id));
    const to = ids.indexOf(Number(e.over.id));
    reorder.mutate(arrayMove(ids, from, to));
  };

  // «Test» needs an album: start from the first one of the workspace (the select below changes it)
  useEffect(() => {
    if (albumId === "" && albums.data && albums.data.length > 0) setAlbumId(albums.data[0]!.id);
  }, [albums.data, albumId]);
  const hasAlbum = albumId !== "";
  const runRule = (rule: RuleDef, params: Record<string, unknown>) =>
    test.mutate({
      label: t("settings.ruleNamed", { name: (() => { const info = types.data?.find((ty) => ty.type === rule.type); return info ? ruleTypeLabel(info) : rule.type; })() }),
      body: { album_id: Number(albumId), rules: [{ type: rule.type, params, enabled: true }] },
    });
  const runPipeline = () =>
    test.mutate({
      label: providerId === null ? t("settings.commonRules") : t("settings.fullRulesProvider"),
      body: {
        album_id: Number(albumId),
        provider_id: providerId ?? undefined,
        rules: [...rules.map(r => drafts[r.id] ?? r), ...common].map(({ type, params, enabled }) => ({ type, params, enabled })),
      },
    });

  return (
    <div className="space-y-3">
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={rules.map((r) => r.id)} strategy={verticalListSortingStrategy}>
          <div className="space-y-2">
            {rules.map((r) => (
              <RuleCard
                key={r.id}
                rule={r}
                draft={drafts[r.id] ?? r}
                onChange={draft => changeDraft(r.id, draft)}
                info={types.data?.find((t) => t.type === r.type)}
                testing={!hasAlbum || test.isPending}
                testHint={albums.error ? t("settings.testNeedsWorkspace") : !hasAlbum ? t("settings.testNeedsAlbum") : undefined}
                onTest={(p) => runRule(r, p)}
              />
            ))}
          </div>
        </SortableContext>
      </DndContext>
      {rules.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.emptyRules")}</p>}

      {picker ? (
        <div className="card space-y-2 p-3">
          <div className="flex items-center">
            <h3 className="text-sm font-semibold">{t("settings.chooseTheRule")}</h3>
            <Button size="sm" className="ml-auto" onClick={() => setPicker(false)}>
              {t("common.close")}
            </Button>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {(types.data ?? []).map((ty) => (
              <button
                key={ty.type}
                disabled={add.isPending}
                className="rounded-control border border-zinc-200 p-2 text-left hover:border-indigo-400 hover:bg-indigo-50 dark:border-zinc-700 dark:hover:bg-indigo-950/40"
                onClick={() => add.mutate(ty.type)}
              >
                <div className="text-sm font-medium">{ruleTypeLabel(ty)}</div>
                <div className="text-xs text-zinc-500 dark:text-zinc-400">{ruleTypeDescription(ty)}</div>
              </button>
            ))}
          </div>
          {add.error && <Alert tone="error">{add.error.message}</Alert>}
        </div>
      ) : (
        <Button icon={Plus} onClick={() => setPicker(true)}>
          {t("settings.addRule")}
        </Button>
      )}
      {reorder.error && <Alert tone="error">{reorder.error.message}</Alert>}

      <div className="card space-y-3 p-3">
        <h3 className="text-sm font-semibold">{t("settings.testPreviewOn")}</h3>
        {albums.error ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">{t("settings.openAWorkspace")}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="select w-auto max-w-sm"
              value={albumId}
              onChange={(e) => setAlbumId(e.target.value === "" ? "" : Number(e.target.value))}
              aria-label={t("common.testAlbum")}
            >
              <option value="">{t("settings.chooseAnAlbum")}</option>
              {(albums.data ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name ?? a.folder_name}
                </option>
              ))}
            </select>
            <Button icon={FlaskConical} disabled={!hasAlbum || test.isPending} onClick={runPipeline}>
              {t("settings.testTheFull")}
            </Button>
            <span className="text-xs text-zinc-500 dark:text-zinc-400">{t("settings.testOnA")}</span>
          </div>
        )}
        {test.error && <Alert tone="error">{test.error.message}</Alert>}
        {result && (
          <div>
            <p className="mb-2 text-sm font-medium">{result.label}</p>
            <DiffView albums={[result.diff]} />
          </div>
        )}
      </div>
    </div>
  );
}
