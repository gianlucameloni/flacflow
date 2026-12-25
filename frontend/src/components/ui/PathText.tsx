import { Fragment } from "react";

/** A path that wraps after its separators, and inside a name only when the name alone is too long. */
export function PathText({ path, className = "" }: { path: string; className?: string }) {
  return <span className={`min-w-0 font-mono wrap-anywhere ${className}`}>
    {path.split(/(?<=[/\\])/).map((part, i) => <Fragment key={i}>{i > 0 && <wbr />}{part}</Fragment>)}
  </span>;
}
