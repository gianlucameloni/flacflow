import { DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Plus } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { AlbumDiff, RuleDef } from "../api/types";
import { DiffView } from "./DiffView";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { RuleCard } from "./RuleCard";
import { defaultParams } from "./RuleForm";
import { useWorkspaceLoaded } from "../hooks/useWorkspaceLoaded";

interface Props {
  /** null = the Common pipeline */
  providerId: number | null;
  rules: RuleDef[];
}

/** Ordered rule list with drag & drop, add-rule picker and the "Prova" panel. */
export function PipelineEditor({ providerId, rules }: Props) {
  const qc = useQueryClient();
  const types = useQuery({ queryKey: ["rule-types"], queryFn: api.ruleTypes, staleTime: Infinity });
  const wsLoaded = useWorkspaceLoaded();
  const albums = useQuery({ queryKey: ["albums"], queryFn: api.albums, retry: false, enabled: wsLoaded });
  const [picker, setPicker] = useState(false);
  const [albumId, setAlbumId] = useState<number | "">("");
  const [result, setResult] = useState<{ label: string; diff: AlbumDiff } | null>(null);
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
      label: arg.label,
      diff: await api.testPipeline(arg.body),
    }),
    onSuccess: setResult,
  });

  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const ids = rules.map((r) => r.id);
    const from = ids.indexOf(Number(e.active.id));
    const to = ids.indexOf(Number(e.over.id));
    reorder.mutate(arrayMove(ids, from, to));
  };

  const hasAlbum = albumId !== "";
  const runRule = (rule: RuleDef, params: Record<string, unknown>) =>
    test.mutate({
      label: `Regola «${types.data?.find((t) => t.type === rule.type)?.label ?? rule.type}»`,
      body: { album_id: Number(albumId), rules: [{ type: rule.type, params, enabled: true }] },
    });
  const runPipeline = () =>
    test.mutate({
      label: providerId === null ? "Pipeline Comune" : "Pipeline completa (provider + Comune)",
      body:
        providerId === null
          ? { album_id: Number(albumId), common_only: true }
          : { album_id: Number(albumId), provider_id: providerId },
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
                info={types.data?.find((t) => t.type === r.type)}
                testing={!hasAlbum || test.isPending}
                onTest={(p) => runRule(r, p)}
              />
            ))}
          </div>
        </SortableContext>
      </DndContext>
      {rules.length === 0 && <p className="text-sm text-zinc-500 dark:text-zinc-400">Pipeline vuota.</p>}

      {picker ? (
        <div className="card space-y-2 p-3">
          <div className="flex items-center">
            <h3 className="text-sm font-semibold">Scegli il tipo di regola</h3>
            <Button size="sm" className="ml-auto" onClick={() => setPicker(false)}>
              Chiudi
            </Button>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {(types.data ?? []).map((t) => (
              <button
                key={t.type}
                disabled={add.isPending}
                className="rounded-md border border-zinc-200 p-2 text-left hover:border-indigo-400 hover:bg-indigo-50 dark:border-zinc-700 dark:hover:bg-indigo-950/40"
                onClick={() => add.mutate(t.type)}
              >
                <div className="text-sm font-medium">{t.label}</div>
                <div className="text-xs text-zinc-500 dark:text-zinc-400">{t.description}</div>
              </button>
            ))}
          </div>
          {add.error && <Alert tone="error">{add.error.message}</Alert>}
        </div>
      ) : (
        <Button icon={Plus} onClick={() => setPicker(true)}>
          Aggiungi regola
        </Button>
      )}
      {reorder.error && <Alert tone="error">{reorder.error.message}</Alert>}

      <div className="card space-y-3 p-3">
        <h3 className="text-sm font-semibold">Prova (anteprima su un album del workspace aperto)</h3>
        {albums.error ? (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">Apri un workspace per provare le regole.</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="select w-auto max-w-sm"
              value={albumId}
              onChange={(e) => setAlbumId(e.target.value === "" ? "" : Number(e.target.value))}
              aria-label="Album di prova"
            >
              <option value="">Scegli un album…</option>
              {(albums.data ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name ?? a.folder_name}
                </option>
              ))}
            </select>
            <Button icon={FlaskConical} disabled={!hasAlbum || test.isPending} onClick={runPipeline}>
              Prova pipeline completa
            </Button>
            <span className="text-xs text-zinc-500 dark:text-zinc-400">«Prova» su una regola usa i parametri non ancora salvati.</span>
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
