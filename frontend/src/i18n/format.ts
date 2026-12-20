/** Intl-based formatters that follow the active language. */
import { getLang } from "./core";

const locale = (): string => (getLang() === "it" ? "it-IT" : "en-GB");

export function fmtNumber(n: number, digits = 0): string {
  return new Intl.NumberFormat(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(n);
}

/** Human size in decimal units ("1,2 GB" / "1.2 GB"). */
export function fmtSize(n: number): string {
  if (n === 0) return "0 B";
  if (n >= 1e9) return `${fmtNumber(n / 1e9, 1)} GB`;
  if (n >= 1e6) return `${fmtNumber(n / 1e6, 1)} MB`;
  return `${fmtNumber(Math.max(1, Math.round(n / 1e3)))} kB`;
}

export function formatKhz(hz: number | null | undefined): string {
  return hz == null ? "—" : `${fmtNumber(hz / 1000, 1)} kHz`;
}

export const fmtDay = (iso: string) =>
  new Date(iso).toLocaleDateString(locale(), { day: "2-digit", month: "2-digit", year: "numeric" });

export const fmtDateTime = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString(locale(), { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : "";

export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
