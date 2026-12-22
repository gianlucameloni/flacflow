import type { ButtonHTMLAttributes, KeyboardEvent } from "react";

type Props = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onSelect" | "onClick" | "onKeyDown"> & {
  checked: boolean;
  onSelect: () => void;
};

function moveChoice(event: KeyboardEvent<HTMLButtonElement>) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const { key, currentTarget } = event;
  const step = key === "ArrowRight" || key === "ArrowDown" ? 1 : key === "ArrowLeft" || key === "ArrowUp" ? -1 : 0;
  if (!step) return;
  const group = currentTarget.closest('[role="radiogroup"]');
  if (!group) return;
  const choices = Array.from(group.querySelectorAll<HTMLButtonElement>('button[role="radio"]:enabled'))
    .filter(choice => choice.closest('[role="radiogroup"]') === group && choice.getClientRects().length);
  const index = choices.indexOf(currentTarget);
  if (index < 0) return;
  event.preventDefault();
  const next = choices[(index + step + choices.length) % choices.length]!;
  next.focus();
  next.click();
}

/** Use inside a labelled radiogroup with one enabled choice checked. */
export function SelectableCard({ checked, onSelect, className = "", ...props }: Props) {
  return (
    <button
      {...props}
      type="button"
      role="radio"
      aria-checked={checked}
      tabIndex={checked ? 0 : -1}
      className={`choice-card ${className}`}
      onClick={onSelect}
      onKeyDown={moveChoice}
    />
  );
}
