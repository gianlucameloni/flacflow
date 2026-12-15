import { Component, type ReactNode } from "react";
import { useT } from "../i18n";

export function PageError() {
  const t = useT();
  return (
    <div role="alert" className="mx-auto my-12 max-w-md space-y-4 p-4">
      <p>{t("ui.pageError")}</p>
      <button className="link" onClick={() => window.location.reload()}>{t("ui.reloadPage")}</button>
    </div>
  );
}

export class ErrorBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? <PageError /> : this.props.children; }
}
