import type { LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, Ref } from "react";

export type ButtonVariant = "secondary" | "primary" | "accent" | "danger" | "danger-ghost" | "ghost";

const VARIANT: Record<ButtonVariant, string> = {
  secondary: "",
  primary: "btn-primary",
  accent: "btn-accent",
  danger: "btn-danger",
  "danger-ghost": "btn-danger-ghost",
  ghost: "btn-ghost",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md";
  /** lucide icon shown before the label (16px, currentColor) */
  icon?: LucideIcon;
  /** icon-only button: `label` becomes the aria-label and the tooltip */
  iconOnly?: boolean;
  label?: string;
  ref?: Ref<HTMLButtonElement>;
}

/** Shared button: variants map to the `.btn*` classes of index.css. */
export function Button({ variant = "secondary", size = "md", icon: Icon, iconOnly, label, className = "", children, type = "button", ...rest }: ButtonProps) {
  const cls = ["btn", VARIANT[variant], size === "sm" ? "btn-sm" : "", iconOnly ? "btn-icon" : "", className].filter(Boolean).join(" ");
  const px = size === "sm" ? 14 : 16;
  return (
    <button type={type} className={cls} aria-label={iconOnly ? (label ?? rest["aria-label"]) : rest["aria-label"]} title={rest.title ?? (iconOnly ? label : undefined)} {...rest}>
      {Icon && <Icon size={px} aria-hidden strokeWidth={2} className="shrink-0" />}
      {iconOnly ? null : children}
    </button>
  );
}
