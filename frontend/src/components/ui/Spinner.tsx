import { Loader2 } from "lucide-react";

/** Spinning "in progress" icon (16px by default). */
export function Spinner({ size = 16, className = "" }: { size?: number; className?: string }) {
  return <Loader2 size={size} aria-hidden className={`animate-spin ${className}`} />;
}
