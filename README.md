# BJTU Pi hotspot

> **中国同学？中文说明在这里 👉 [简体中文](README.zh-CN.md)**

A Raspberry Pi 4 acts as a gateway: it logs in to the university (BJTU) captive portal by itself, shares Internet over a LAN, and updates itself at night.
Everything is deployed by Ansible from your laptop, onto a fresh Pi.

```
University --> [eth0  Raspberry Pi  eth1] --> TP-Link --> devices
  (portal)       auto login      192.168.50.1/24   hotspot
```

## Laptop prerequisites

1. `ansible-core` installed.
2. Collections: `ansible-galaxy collection install community.general ansible.posix`
3. For the [media stack](#media-stack): Docker running on the laptop (Docker Desktop, OrbStack or colima), with an Internet access that reaches Docker Hub, `lscr.io` and `cdn.mullvad.net` (from China: through a VPN). The images are built and pulled there for `linux/arm64`, then copied to the Pi: native on Apple Silicon, emulated (slow) elsewhere.

## Set up a fresh Pi

1. Flash **Raspberry Pi OS Lite 64-bit** with Raspberry Pi Imager, **with no customisation** (no user, no wifi).
2. `cp authorized_keys.example authorized_keys`, then add your public SSH key(s). The file is gitignored.
3. Put the SD card back in the laptop, then:
   ```
   ansible-playbook bootstrap.yml -e boot=/path/to/bootfs
   ```
   This writes `user-data` (cloud-init) to the boot partition: root SSH key (from the local `authorized_keys` file), SSH enabled, no user, and the hotspot LAN on eth1 (192.168.50.1, DHCP for clients).
4. Plug eth0 into the university network and eth1 (USB adapter) into the TP-Link, boot the Pi, and connect the laptop to the TP-Link wifi. The Pi is at `192.168.50.1`. There is no Internet yet (portal not passed): turn off any VPN on the laptop.
5. `cp .env.example .env`, then fill in `BJTU_USERNAME` and `BJTU_PASSWORD`.
   `.env` is gitignored and holds the portal credentials. It is copied to the Pi as `/etc/bjtu-login.env` (mode 0600).
   For the media stack, also fill in `MULLVAD_ACCOUNT` (copied to `/opt/media/mullvad_account`, mode 0600) and `C411_API_KEY`, the tracker's API key with the *Torznab/RSS (lecture)* scope only (empty: Sonarr and Radarr have no indexer). `JELLYFIN_API_KEY` comes later, see [Automatic cleanup](#automatic-cleanup).
6. `inventory/hosts.yml` already targets `192.168.50.1`: nothing to change.
7. First run (default SSH port 22):
   ```
   ansible-playbook site.yml -e ansible_port=22
   ```
8. Later runs (port 22422):
   ```
   ansible-playbook site.yml
   ```

Need to open more ports? Use `firewall_extra_tcp_ports` / `firewall_extra_udp_ports` in `group_vars/all.yml`.

## What gets deployed

| Role | What it does |
|---|---|
| `bjtu_login` | Installs `/usr/local/bin/bjtu-login`, `/etc/bjtu-login.env` (0600), a systemd service + timer and a NetworkManager dispatcher (re-login when eth0 comes up). Also does the first portal login if there is no Internet. |
| `base` | Timezone, base packages, disables unused services (avahi, Bluetooth, Wi-Fi radios), hardware watchdog, logs kept in RAM to spare the SD card |
| `network` | Manages only eth1: NetworkManager connection `lan_connection` (`hotspot-lan`), `lan_address` (192.168.50.1/24), shared mode (NAT + DHCP/DNS). eth0 is left on NetworkManager's default DHCP. |
| `firewall` | nftables inbound rules (table `rpi_guard`): hotspot clients get DHCP, DNS and SSH only; nothing is open on eth0 (SSH included, it has a public IPv6); extra ports optional. Plus fail2ban for SSH |
| `docker` | Docker and Compose from the Debian repositories. Docker networks kept out of the university LAN, logs capped, no IPv6. A `DOCKER-USER` rule keeps the hotspot forwarded. Turns the memory cgroup on (next reboot). |
| `storage` | The USB key, ext4 labelled `media`, mounted on `/srv/media`. Formats it only with `-e media_format_usb=true`. |
| `media` | Mullvad, qBittorrent and Jellyfin with Docker Compose (`/opt/media`), started by `media.service`. See [Media stack](#media-stack). |
| `autoupdate` | Nightly unattended-upgrades, reboot only if required |
| `ssh` | Port 22422, key-only. Root `authorized_keys` is managed exclusively from the local `authorized_keys` file. Runs last. |

## Media stack

Sonarr (series) and Radarr (movies) find releases on the tracker and send them to qBittorrent, which downloads **only through Mullvad**; Jellyfin plays the library. All of them are reachable **from the hotspot only**:

| Service | Address | Direct address |
|---|---|---|
| qBittorrent | http://torrent.lan | http://192.168.50.1:8080 |
| Jellyfin | http://jellyfin.lan | http://192.168.50.1:8096 |
| Sonarr | http://sonarr.lan | http://192.168.50.1:8989 |
| Radarr | http://radarr.lan | http://192.168.50.1:7878 |

The names come from the hotspot DNS (`lan_dns_names`) and nginx on port 80 of the hotspot address. A computer whose VPN takes over DNS does not ask the Pi: add the names to its hosts file (`192.168.50.1 jellyfin.lan torrent.lan sonarr.lan radarr.lan` in `/etc/hosts`). The Jellyfin apps (TV, phone) take `http://jellyfin.lan` as server address.

- Mullvad runs the official client in its own container (`mullvad`): WireGuard obfuscated with Shadowsocks, relay in Japan (`mullvad_location`), lockdown mode as kill switch. qBittorrent, Sonarr, Radarr and Jellyfin have no network but this container's (metadata sites time out from the university network); qBittorrent is bound to `wg0-mullvad`. If the tunnel restarts, they restart with it. The host and the hotspot never use the VPN.
- Data lives on the USB key (`/srv/media`). `data/torrents/` holds what qBittorrent downloads and seeds (`tv/`, `movies/` by category); `data/library/` holds what Sonarr and Radarr import, as hardlinks: no copy, no extra space, and the torrents keep seeding. Jellyfin only sees `data/library/` (libraries *Séries* and *Films*). Docker does not start without the key: nothing is downloaded to the SD card.
- Sonarr and Radarr keep torrents in qBittorrent after import (private tracker). A torrent added by hand in qBittorrent stays out of Jellyfin: add it from Sonarr or Radarr, or import it from their *Manual Import*.
- Memory caps: Mullvad 128 MB, qBittorrent 512 MB, Jellyfin 1 GB, Sonarr and Radarr 384 MB each. No transcoding (the Pi 4 has no hardware acceleration in Jellyfin): direct play only.
- The Pi uses 1 of the 5 devices of the Mullvad account, kept across reboots.

First deployment, with the SSK key plugged in:

1. Find the key: `ls -l /dev/disk/by-id/ | grep usb` on the Pi, and put the whole-disk link (without `-partN`) in `media_usb_device` (`group_vars/all.yml`).
2. If the key is not ext4 labelled `media` yet, format it (**this erases it**):
   ```
   ansible-playbook site.yml -e media_format_usb=true
   ```
   Without the flag, the playbook stops on a key that is not ready.
3. qBittorrent: its first password is a temporary one, in `docker logs qbittorrent`. Set your own in *Tools > Options > Web UI*.
4. Jellyfin: create the admin account and turn transcoding off in each user's settings. The libraries *Séries* and *Films* are created by the playbook.
5. Sonarr and Radarr: choose a login on the first visit. The playbook adds the library folder, qBittorrent and the tracker; quality profiles (e.g. French audio) are set in their UI.

Updates: Dependabot opens pull requests for new versions of Jellyfin (`roles/media/files/jellyfin/Dockerfile`), qBittorrent, Sonarr and Radarr (`roles/media/files/versions/compose.yml`). Merge it, pull, then rerun the playbook: nothing updates on the Pi on its own. Mullvad is updated by hand (version and checksum in `roles/media/files/mullvad/Dockerfile`).

Jellyfin is the official image with one fix in its web client: Play on a series or a season resumes the episode instead of restarting it (`roles/media/files/jellyfin/patch-resume.pl`). The CI builds the image: if a new version no longer fits the patch, its pull request fails.

Set `media_enabled: false` to deploy the gateway alone.

### Automatic cleanup

`media-janitor` runs every 5 minutes, reads what was watched in Jellyfin and:

- deletes a season once **all** its episodes are watched, and a movie as soon as it is watched: library files **and torrent**, so the space is really freed;
- downloads the next season when 2 episodes are left to watch, if a 1080p MULTI VFF pack fits and leaves 5 GB free. Otherwise it waits for room.

Worth knowing:

- Jellyfin marks a video as watched at 90 %. Marking a season or a movie as watched by hand deletes it too.
- A favourite (series, season or movie) is never deleted, nor is what is playing.
- A season counts as finished only if its last episode is on the key and Sonarr is not looking for a missing one. A torrent with several seasons goes when all of them are watched.
- In doubt (a file that Jellyfin or qBittorrent does not know, a service that does not answer), nothing is deleted.

To turn it on: create a key in Jellyfin (*Dashboard > API Keys*), put it in `JELLYFIN_API_KEY` in `.env`, run the playbook. **Files are deleted for good.** For a dry run first, set `media_janitor_live: false` in `group_vars/all.yml`: `journalctl -u media-janitor` then shows what it would do.

Tests: `python3 -m unittest discover tests`.

## Nightly schedule

| Time | Action |
|---|---|
| 03:00 | `apt update` |
| 04:00 | `apt upgrade` (unattended-upgrades) |
| 05:00 | Reboot, only if an update requires it |

Change the times in `group_vars/all.yml`.

## Troubleshooting

- Login logs: `journalctl -u bjtu-login` (logs live in RAM: they are lost on reboot)
- Next timers: `systemctl list-timers`
- Force a login: `systemctl start bjtu-login`
- Preview before a run: `ansible-playbook site.yml --check --diff`
- Media stack: `systemctl status media`, `docker ps`, `docker logs mullvad`
- Tunnel: `docker exec mullvad mullvad status` (Connected, Shadowsocks, Japan)
- Exit IP of qBittorrent: `docker exec qbittorrent curl -s https://am.i.mullvad.net/json` (`"mullvad_exit_ip":true`)
- "too many devices" in `docker logs mullvad`: revoke an old device on mullvad.net. The container retries every 10 minutes.
- Media watchdog: `journalctl -u media-watchdog`. If the USB key drops out, the whole stack stops, then starts again by itself within about 2 minutes of the key coming back (services stopped by hand included).

## License

[MIT](LICENSE). Contributions welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
