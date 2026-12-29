import { Component, type ReactNode, useEffect, useState } from "react";
import { useT } from "../i18n";
import { appUpdated } from "../staleApp";

export function PageError() {
  const t = useT();
  const [updated, setUpdated] = useState(false);
  useEffect(() => { void appUpdated().then(setUpdated); }, []);
  return (
    <div role="alert" className="mx-auto my-12 max-w-md space-y-4 p-4">
      <p>{t(updated ? "ui.appUpdated" : "ui.pageError")}</p>
      <button className="link" onClick={() => window.location.reload()}>{t("ui.reloadPage")}</button>
    </div>
  );
}

export class ErrorBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? <PageError /> : this.props.children; }
}
