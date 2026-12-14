import { LoaderCircle, Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, apiHeaders, errorFromDetail } from "../api/client";
import { destLabel, type Destination, type ExportPlan } from "../api/types";
import { useT } from "../i18n";
import { usePlayer } from "./Player";
import { toast } from "./Toast";
import { Button } from "./ui/Button";

type Row = { track_id: number; album_id: number; destination: Destination; path: string; errors: unknown[] };
type Input = Parameters<typeof api.exportPlan>[0];

// Each render is its own queue entry, even after changing the encoder of the same destination.
let nextId = Number.MIN_SAFE_INTEGER;
export function useExportListen(plan: ExportPlan, input: Input | null) {
  const t = useT();
  const player = usePlayer();
  const [loading, setLoading] = useState("");
  const pending = useRef<AbortController | null>(null);
  const token = input ? plan.token : null;
  useEffect(() => {
    setLoading("");
    return () => { pending.current?.abort(); pending.current = null; };
  }, [token]);

  async function listen(row: Row, key: string, label: string) {
    if (!input || !token) return;
    pending.current?.abort();
    if (loading === key) { setLoading(""); return; }
    const controller = new AbortController();
    pending.current = controller;
    setLoading(key);
    player.prepareAudio();
    try {
      const response = await fetch("api/export/plan/audio", {
        method: "POST", headers: { "Content-Type": "application/json", ...apiHeaders() },
        body: JSON.stringify({ ...input, token, track_id: row.track_id, destination: row.destination }),
        signal: controller.signal,
      });
      if (!response.ok) {
        const failed = await response.json().catch(() => null);
        throw errorFromDetail(response.status, failed?.detail, t("listen.failed"));
      }
      const blob = response.status === 204 ? null : await response.blob();
      if (controller.signal.aborted) return;
      const id = nextId++;
      const sourceSampleRate = Number(response.headers.get("X-Audio-Source-Rate")) || undefined;
      const sourceBitDepth = Number(response.headers.get("X-Audio-Source-Depth")) || undefined;
      const item = {
        id, sourceTrackId: row.track_id, previewKey: key,
        title: t("listen.title", { label, name: row.path.split("/").at(-1) ?? row.path }),
        album: plan.albums[row.album_id] ?? "", duration: Number(response.headers.get("X-Audio-Duration")),
        channels: Number(response.headers.get("X-Audio-Channels")), size: blob?.size,
        format: response.headers.get("X-Audio-Transport") || undefined,
        sampleRate: blob ? Number(response.headers.get("X-Audio-Sample-Rate")) || undefined : sourceSampleRate,
        preview: { sourceFormat: response.headers.get("X-Audio-Source-Codec") || undefined,
          sourceSampleRate, sourceBitDepth, encoder: response.headers.get("X-Audio-Codec") || undefined },
        audioUrl: blob ? URL.createObjectURL(blob) : `${api.trackAudioUrl(row.track_id)}#preview-${id}`,
      };
      player.play(item);
    } catch (error) {
      if (!controller.signal.aborted) toast(error instanceof Error ? error.message : t("listen.failed"), "error");
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setLoading("");
      }
    }
  }

  return (row: Row) => {
    const key = `${token}/${row.track_id}/${row.destination}`;
    const busy = loading === key;
    const active = player.current?.previewKey === key;
    const label = destLabel(row.destination, plan.labels);
    return <Button iconOnly size="sm" variant="ghost" data-testid="listen-export"
      label={t(busy ? "listen.cancel" : active && player.playing ? "listen.pause" : "listen.play", { label, name: row.path })}
      disabled={!input || !!row.errors.length}
      icon={busy ? LoaderCircle : active && player.playing ? Pause : Play}
      className={busy ? "animate-spin" : active ? "text-indigo-600" : ""}
      onClick={() => active && !loading ? player.toggle() : void listen(row, key, label)} />;
  };
}
