import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useT } from "../i18n";
import { Button } from "./ui/Button";

export function useLibraryPages<T>(
  key: unknown[],
  load: (offset: number, limit: number, signal: AbortSignal) => Promise<{ items: T[]; total: number }>,
  enabled = true,
) {
  const result = useInfiniteQuery({
    queryKey: ["library", ...key],
    initialPageParam: 0,
    enabled,
    queryFn: ({ pageParam, signal }) => load(pageParam, 36, signal),
    getNextPageParam: (last, _pages, offset) => {
      const next = offset + last.items.length;
      return last.items.length && next < last.total ? next : undefined;
    },
  });
  const items = result.data?.pages.flatMap(page => page.items) ?? [];
  return { ...result, items, total: result.data?.pages.at(-1)?.total };
}

type MoreProps = {
  hasNextPage: boolean;
  isFetching: boolean;
  isError: boolean;
  isFetchNextPageError: boolean;
  fetchNextPage: () => Promise<unknown>;
  refetch: () => Promise<unknown>;
};

export function LibraryMore({ results }: { results: MoreProps }) {
  const t = useT();
  const marker = useRef<HTMLDivElement>(null);
  const { hasNextPage, isFetching, isError, isFetchNextPageError, fetchNextPage, refetch } = results;
  useEffect(() => {
    if (!marker.current || !hasNextPage || isFetching || isError || !window.IntersectionObserver) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting) {
        observer.disconnect();
        void fetchNextPage();
      }
    }, { rootMargin: "320px" });
    observer.observe(marker.current);
    return () => observer.disconnect();
  }, [hasNextPage, isFetching, isError, fetchNextPage]);
  if (!hasNextPage && !isError) return null;
  return <div ref={marker} className="flex justify-center py-2" role="status">
    {isFetching ? t("common.loading") : <Button size="sm" onClick={() =>
      void (isError && !isFetchNextPageError ? refetch() : fetchNextPage())}>
      {t(isError ? "common.retry" : "library.loadMore")}
    </Button>}
  </div>;
}
