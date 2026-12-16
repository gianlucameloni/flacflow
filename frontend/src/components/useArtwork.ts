import { useQueries } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";

export function useDecodedPictures(hashes: string[]) {
  const keys = [...new Set(hashes)];
  const results = useQueries({
    queries: keys.map((hash) => ({
      queryKey: ["decoded-picture", hash],
      queryFn: async () => {
        const image = new Image();
        image.src = api.pictureUrl(hash, 0);
        await image.decode();
        return image.src;
      },
      retry: false,
      staleTime: Infinity,
      gcTime: 0,
    })),
  });
  return (hash: string) => results[keys.indexOf(hash)];
}

export function useSourceImage(path?: string) {
  const [state, setState] = useState<{ path: string; url?: string; hash?: string; error?: boolean }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let url = "";
    async function prepare(file: string) {
      const result = await fetch(`${api.sourceImageUrl(file, 0)}&verified=true`, { signal: controller.signal });
      const hash = result.headers.get("X-Image-SHA256");
      if (!result.ok || !hash) throw new Error();
      const blob = await result.blob();
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      const image = new Image();
      image.src = url;
      await image.decode();
      if (!controller.signal.aborted) setState({ path: file, url, hash });
    }
    void prepare(path).catch(() => {
      if (!controller.signal.aborted) setState({ path, error: true });
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);
  return state?.path === path ? state : undefined;
}
