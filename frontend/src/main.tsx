import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { toast } from "./components/Toast";
import "./index.css";
import "./themes.css";
import { I18nProvider } from "./i18n";
import { initializeLanguage, languageLoadError } from "./i18n/core";
import { router } from "./router";
import { applyTheme, readTheme } from "./theme";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, staleTime: 5_000 },
    mutations: {
      // Default for every mutation without its own onError: an error toast. A mutation that shows its
      // error inline (Alert) opts out with `meta: { inline: true }`.
      onError: (e, _vars, _ctx, mutation) => {
        if (mutation.meta?.inline) return;
        toast(e instanceof Error ? e.message : String(e), "error");
      },
    },
  },
});

queryClient.setQueryDefaults(["cleanup-draft"], { gcTime: Infinity });

applyTheme(readTheme());

const root = document.getElementById("root")!;
void initializeLanguage().then(() => {
  createRoot(root).render(
    <StrictMode>
      <I18nProvider>
        <QueryClientProvider client={queryClient}>
          <ErrorBoundary><RouterProvider router={router} /></ErrorBoundary>
        </QueryClientProvider>
      </I18nProvider>
    </StrictMode>,
  );
}, () => {
  root.textContent = languageLoadError;
});
