# Install FlacFlow on Unraid

Use the [FlacFlow template](../container/unraid/my-FlacFlow.xml) to install the container from the Unraid Docker tab. It uses the same pinned image and container paths as [`compose.yaml`](../compose.yaml).

1. Copy `my-FlacFlow.xml` to `/boot/config/plugins/dockerMan/templates-user/` on the Unraid server. In the WebGUI, open **Docker → Add Container**, then select **FlacFlow** under the user templates. [Unraid template documentation](https://docs.unraid.net/community-applications/), [Docker FAQ](https://forums.unraid.net/topic/57181-docker-faq/)
2. Fill in the host paths for **Source**, **FLAC library**, and **MP3 library**. For example, use separate folders such as `/mnt/user/Music/Purchases`, `/mnt/user/Music/FLAC`, and `/mnt/user/Music/MP3`. Keep the library folders separate from the source and app data. Leave **App data** at `/mnt/user/appdata/flacflow` or choose a location for the database and settings.
3. Set **Allowed hosts** to the LAN IP or hostname you use to open FlacFlow. Separate multiple entries with commas and omit ports. FlacFlow has no built-in authentication, so keep it on your LAN or behind a VPN. Set **Time zone** for your server and change the host port if `8080` is in use.
4. Click **Apply**, then open **WebUI** from the container’s menu. In the Workspace, check that your purchases appear. Check **Settings → System → Info** to see whether FlacFlow can write to both export roots.

Set the number of simultaneous audio processes in **Settings → Checks and analysis**. If an older template set **Parallel jobs**, remove the `MAX_ENCODERS` variable from the container and apply the change to unlock the setting. To enforce a limit on the server, add `MAX_ENCODERS` with a value from 1 to 32. An empty value prevents startup.

For permission settings and optional volumes for archives, reference folders, or phone exports, see the [Deploy guide](guide/deploy.md).

Before upgrading, [back up your configuration and check how to restore a compatible database](guide/settings.md#before-upgrading-or-going-back-to-an-older-version).
