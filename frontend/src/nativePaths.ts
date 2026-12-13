/** Root paths come from the server filesystem, which can differ from the browser's OS. */
export const isWindowsPath = (path: string) => /^[A-Za-z]:[\\/]|^[\\/]{2}[^\\/]+[\\/][^\\/]+/.test(path);

export const isAbsolutePath = (path: string) => path.startsWith("/") || isWindowsPath(path);

export function comparablePath(path: string): string {
  const normalized = isWindowsPath(path) ? path.replaceAll("\\", "/").toLowerCase() : path;
  return normalized.replace(/\/+$/, "");
}

export function siblingPath(path: string, name: string): string {
  const windows = isWindowsPath(path);
  const normalized = windows ? path.replaceAll("\\", "/") : path;
  const root = normalized.match(/^(?:[A-Za-z]:\/|\/\/[^/]+\/[^/]+\/?|\/)/)?.[0] ?? "";
  const trimmed = normalized.replace(/\/+$/, "");
  const parent = normalized.slice(0, Math.max(root.length, trimmed.lastIndexOf("/") + 1));
  const sibling = parent.replace(/\/+$/, "") + "/" + name;
  return windows && path.includes("\\") ? sibling.replaceAll("/", "\\") : sibling;
}
