import type { SharedTrack } from "../api/types";
import { libraryAudioUrl, libraryCoverUrl, type PlayItem } from "./playQueue";

export const sharedCollectionsKey = ["library", "shared"] as const;

export function sharedPlayItem(track: SharedTrack): PlayItem {
  return {
    id: -track.track_id, libraryId: track.track_id, albumId: track.album_id,
    title: track.title, artist: track.artist, album: track.album, duration: track.duration,
    disc: track.disc, track: track.track, size: track.size,
    sampleRate: track.sample_rate ?? undefined, channels: track.channels ?? undefined,
    coverUrl: track.cover ? libraryCoverUrl(track.album_id) : undefined,
    audioUrl: libraryAudioUrl(track.track_id),
  };
}
