import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Crop } from "lucide-react";
import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useDecodedPictures } from "./useArtwork";
import { api } from "../api/client";
import type { PictureInfo } from "../api/types";
import { toastUndoable } from "../hooks/useHistory";
import { toast } from "./Toast";
import { Alert } from "./ui/Alert";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Field } from "./ui/Field";
import { translate, useT } from "../i18n";

const VIEW = 440; // longest side of the preview, in CSS px
const MIN_SIDE = 16; // same limit as the backend

interface Sel {
  x: number;
  y: number;
  size: number;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The largest square, centred. */
export const centredSquare = (w: number, h: number): Sel => {
  const size = Math.min(w, h);
  return { x: Math.floor((w - size) / 2), y: Math.floor((h - size) / 2), size };
};

/**
 * Crop a cover to a square (DESIGN 17.7): a draggable square over the image (centred, as large as possible,
 * by default), moved with the arrow keys too, plus an optional output size. Apply makes a new picture on the
 * overlay (one undoable change); the original stays as it is.
 */
export function CropDialog({
  pic,
  trackIds,
  wholeAlbum = false,
  onClose,
}: {
  pic: PictureInfo;
  trackIds: number[];
  wholeAlbum?: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const ready = useDecodedPictures([pic.hash])(pic.hash);
  const w = pic.width;
  const h = pic.height;
  const previewWidth = VIEW * w / Math.max(w, h, 1);
  const [sel, setSel] = useState<Sel>(() => centredSquare(w, h));
  const [out, setOut] = useState("");
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const maxSide = Math.min(w, h);
  const outNum = out.trim() === "" ? null : Number(out);
  const outOk = outNum === null || (Number.isInteger(outNum) && outNum >= MIN_SIDE && outNum <= sel.size);

  const move = (x: number, y: number, size = sel.size) =>
    setSel({ size, x: clamp(Math.round(x), 0, w - size), y: clamp(Math.round(y), 0, h - size) });
  const setSize = (size: number) => {
    const s = clamp(Math.round(size), MIN_SIDE, maxSide);
    const cx = sel.x + sel.size / 2;
    const cy = sel.y + sel.size / 2;
    move(cx - s / 2, cy - s / 2, s); // grows and shrinks around its centre
  };

  // The dialog can be narrower than VIEW. Keep pointer coordinates in source pixels.
  const point = (e: PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.parentElement!.getBoundingClientRect();
    return { x: (e.clientX - rect.left) * w / rect.width, y: (e.clientY - rect.top) * h / rect.height };
  };
  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    const { x, y } = point(e);
    drag.current = { dx: x - sel.x, dy: y - sel.y };
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    const { x, y } = point(e);
    move(x - drag.current.dx, y - drag.current.dy);
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = Math.max(1, Math.round(maxSide / (e.shiftKey ? 10 : 100)));
    const d: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const delta = d[e.key];
    if (delta) {
      e.preventDefault();
      move(sel.x + delta[0], sel.y + delta[1]);
    } else if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      setSize(sel.size + step);
    } else if (e.key === "-") {
      e.preventDefault();
      setSize(sel.size - step);
    }
  };

  const apply = useMutation({
    mutationFn: () =>
      api.cropPictures({
        track_ids: trackIds,
        hash: pic.hash,
        x: sel.x,
        y: sel.y,
        size: sel.size,
        resize: outNum !== null && outNum !== sel.size ? outNum : undefined,
        whole_album: wholeAlbum,
      }),
    onSuccess: (r) => {
      void qc.invalidateQueries();
      toastUndoable(qc, r, translate("crop.done"));
      onClose();
    },
    onError: (e: Error) => toast(e.message, "error"),
  });

  return (
    <Dialog
      enterPrimary
      open
      onClose={onClose}
      busy={apply.isPending}
      title={t("crop.title")}
      subtitle={`${w}×${h} px`}
      size="md"
      testId="crop-dialog"
      footer={
        <>
          <Button onClick={onClose} disabled={apply.isPending}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" icon={Crop} disabled={!outOk || apply.isPending || !ready?.data} onClick={() => apply.mutate()} data-testid="crop-apply">
            {t("crop.apply")}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-zinc-600 dark:text-zinc-300">{t("crop.help")}</p>
        <div className="flex justify-center">
          <div className="relative select-none overflow-hidden rounded-chip bg-zinc-200 dark:bg-zinc-800" style={{ width: previewWidth, aspectRatio: w / h }}>
            <img src={ready?.data} alt="" draggable={false} className="block h-full w-full" />
            <div
              role="group"
              tabIndex={0}
              aria-label={t("crop.selection", { x: sel.x, y: sel.y, size: sel.size })}
              data-testid="crop-selection"
              className="absolute cursor-move touch-none shadow-[0_0_0_9999px_rgba(0,0,0,0.5)] border-2 border-white outline outline-1 outline-indigo-600 focus-visible:outline-2 focus-visible:outline-indigo-400"
              style={{
                left: `${100 * sel.x / w}%`,
                top: `${100 * sel.y / h}%`,
                width: `${100 * sel.size / w}%`,
                height: `${100 * sel.size / h}%`,
              }}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={() => (drag.current = null)}
              onPointerCancel={() => (drag.current = null)}
              onKeyDown={onKey}
            />
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("crop.size")} hint={`${sel.size}×${sel.size} px`}>
            <input
              type="range"
              className="w-full"
              min={Math.min(MIN_SIDE, maxSide)}
              max={maxSide}
              value={sel.size}
              aria-label={t("crop.size")}
              data-testid="crop-size"
              onChange={(e) => setSize(Number(e.target.value))}
            />
          </Field>
          <Field label={t("crop.output")} hint={t("crop.outputHint", { n: sel.size })} error={outOk ? undefined : t("crop.outputInvalid", { min: MIN_SIDE, max: sel.size })}>
            <input
              className="input w-28 tabular-nums"
              inputMode="numeric"
              placeholder={String(sel.size)}
              value={out}
              aria-label={t("crop.output")}
              data-testid="crop-output"
              onChange={(e) => setOut(e.target.value)}
            />
          </Field>
        </div>
        {wholeAlbum && <Alert tone="info">{t("crop.wholeAlbum")}</Alert>}
      </div>
    </Dialog>
  );
}
