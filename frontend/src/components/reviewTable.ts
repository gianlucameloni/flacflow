/**
 * The class set shared by the review tables (online fill, bulk fill, «looks different»): fixed layout via colgroup,
 * a neutral header rule, cells with real padding, and a highlighted row that keeps its accent clear of the text.
 */
export const RT = {
  table: "w-full min-w-[44rem] table-fixed text-sm",
  thead: "border-b border-zinc-200 text-left text-xs text-zinc-500 dark:border-zinc-700 dark:text-zinc-400",
  th: "px-3 py-2 font-medium",
  row: "align-top odd:bg-zinc-50 dark:odd:bg-zinc-800/30",
  /** the row of the finding's own field: subtle background plus an inset left accent (no outline touching the text) */
  rowHighlight: "!bg-blue-50 shadow-[inset_3px_0_0_0_#3b82f6] dark:!bg-blue-950/30",
  td: "px-3 py-2",
  /** the first row of a group (bulk fill: an album) gets a separator above */
  groupStart: "border-t border-zinc-200 dark:border-zinc-700",
} as const;
