import { useBlocker } from "@tanstack/react-router";
import { sections } from "../components/reviewDraft";

/** Share the editor's exit prompt with browser navigation. Switching metadata tabs
 * on the same album keeps the editor mounted and preserves its draft. */
export function useReviewExit(dirty: boolean, editor: "metadata" | "normalize", close: () => void) {
  const blocker = useBlocker({
    disabled: !dirty,
    enableBeforeUnload: dirty,
    withResolver: true,
    shouldBlockFn: ({ current, next }) => {
      if (current.pathname !== next.pathname || !("review" in next.search)) return true;
      const review = next.search.review;
      return editor === "normalize" ? review !== "normalize" : !sections.some(kind => kind === review);
    },
  });
  return {
    pending: blocker.status === "blocked",
    stay: () => blocker.reset?.(),
    leave: blocker.proceed ?? close,
  };
}
