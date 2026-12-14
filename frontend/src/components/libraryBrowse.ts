import type { LibraryAlbum, LibraryQuery, LibraryTrack } from "../api/types";
import type { PlayItem } from "./Player";

export function libraryParams(query: LibraryQuery): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, item);
    } else if (value) {
      params.set(key, String(value));
    }
  }
  return params;
}

export function libraryPlayTrack(track: LibraryTrack, album: LibraryAlbum): PlayItem {
  return {
    id: -track.id,
    title: track.title,
    album: album.title,
    duration: track.duration,
    size: track.size,
    channels: track.channels ?? undefined,
    sampleRate: track.sample_rate ?? undefined,
    audioUrl: `api/library/tracks/${track.id}/audio`,
  };
}
