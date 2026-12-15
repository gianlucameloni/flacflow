"""Restrict each FFmpeg input to supported local audio containers.

FFmpeg resets input options at every -i, including between album tracks.
The IFF demuxer reads DSDIFF (.dff). Avoid playlist and network demuxers.
"""

LOCAL_AUDIO = (
    "-protocol_whitelist", "file,pipe",
    "-format_whitelist", "flac,mp3,ogg,mov,mp4,m4a,3gp,3g2,mj2,aac,wav,aiff,dsf,iff",
)
