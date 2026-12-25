# BJTU Pi hotspot

[English](README.md) | 简体中文

用一台树莓派 4 做网关：自动登录北京交通大学（BJTU）校园网认证页面，通过局域网共享网络，并在夜间自动更新。
所有配置都由 Ansible 从你的电脑一键部署到一台全新的树莓派上。

```
校园网 --> [eth0  树莓派  eth1] --> TP-Link --> 你的设备
(认证页面)    自动登录    192.168.50.1/24    热点
```

## 电脑端准备

1. 安装 `ansible-core`。
2. 安装所需集合：`ansible-galaxy collection install community.general ansible.posix`
3. 如需[媒体服务](#媒体服务)：电脑上要运行 Docker（Docker Desktop、OrbStack 或 colima），并且网络能访问 Docker Hub、`lscr.io` 和 `cdn.mullvad.net`（在中国需通过 VPN）。镜像在电脑上按 `linux/arm64` 构建和下载，再复制到树莓派：Apple Silicon 上原生运行，其他电脑上需模拟（较慢）。

## 部署一台全新的树莓派

1. 用 Raspberry Pi Imager 烧录 **Raspberry Pi OS Lite 64-bit**，**不要做任何自定义设置**（不建用户，不配 Wi-Fi）。
2. `cp authorized_keys.example authorized_keys`，然后填入你的 SSH 公钥（每行一个）。该文件已被 git 忽略。
3. 把 SD 卡插回电脑，然后执行：
   ```
   ansible-playbook bootstrap.yml -e boot=/path/to/bootfs
   ```
   这会在启动分区写入 `user-data`（cloud-init）：root 的 SSH 公钥（来自本地 `authorized_keys` 文件）、开启 SSH、不创建任何用户，并在 eth1 上开启热点局域网（192.168.50.1，为客户端分配 DHCP）。
4. eth0 接校园网，eth1（USB 网卡）接 TP-Link，启动树莓派，电脑连上 TP-Link 的 Wi-Fi。树莓派地址为 `192.168.50.1`。此时还没有外网（尚未通过认证）：请先关闭电脑上的 VPN。
5. `cp .env.example .env`，然后填写 `BJTU_USERNAME` 和 `BJTU_PASSWORD`。
   `.env` 已被 git 忽略，保存校园网账号密码，会被复制到树莓派的 `/etc/bjtu-login.env`（权限 0600）。
   如需媒体服务，还要填写 `MULLVAD_ACCOUNT`（复制到 `/opt/media/mullvad_account`，权限 0600）和 `C411_API_KEY`，即 tracker 的 API 密钥，只给 *Torznab/RSS (lecture)* 权限（留空则 Sonarr 和 Radarr 没有索引器）。`JELLYFIN_API_KEY` 稍后再填，见[自动清理](#自动清理)。
6. `inventory/hosts.yml` 已指向 `192.168.50.1`，无需修改。
7. 第一次运行（默认 SSH 端口 22）：
   ```
   ansible-playbook site.yml -e ansible_port=22
   ```
8. 之后的运行（端口 22422）：
   ```
   ansible-playbook site.yml
   ```

需要开放其他端口？在 `group_vars/all.yml` 中设置 `firewall_extra_tcp_ports` / `firewall_extra_udp_ports`。

## 部署内容

| 角色 | 作用 |
|---|---|
| `bjtu_login` | 安装 `/usr/local/bin/bjtu-login`、`/etc/bjtu-login.env`（0600）、systemd 服务 + 定时器，以及 NetworkManager 调度脚本（eth0 连上时重新登录）。如果没有外网，还会完成第一次认证登录。 |
| `base` | 时区、基础软件包，关闭不用的服务（avahi、蓝牙、Wi-Fi 无线），硬件看门狗，日志保存在内存中以保护 SD 卡 |
| `network` | 只管理 eth1：NetworkManager 连接 `lan_connection`（`hotspot-lan`），地址 `lan_address`（192.168.50.1/24），共享模式（NAT + DHCP/DNS）。eth0 保持 NetworkManager 默认的 DHCP。 |
| `firewall` | nftables 入站规则（表 `rpi_guard`）：热点客户端只能使用 DHCP、DNS 和 SSH；eth0 上不开放任何端口（包括 SSH，因为它有公网 IPv6）；可选额外端口。另有针对 SSH 的 fail2ban |
| `docker` | 从 Debian 软件源安装 Docker 和 Compose。Docker 网络避开校园网网段，限制日志大小，不启用 IPv6。`DOCKER-USER` 规则保证热点转发不受影响。开启内存 cgroup（下次重启生效）。 |
| `storage` | U 盘：ext4 格式，卷标 `media`，挂载到 `/srv/media`。只有加上 `-e media_format_usb=true` 才会格式化。 |
| `media` | 用 Docker Compose 运行 Mullvad、qBittorrent 和 Jellyfin（`/opt/media`），由 `media.service` 启动。见[媒体服务](#媒体服务)。 |
| `autoupdate` | 夜间自动安装更新（unattended-upgrades），仅在需要时重启 |
| `ssh` | 端口 22422，仅允许密钥登录。root 的 `authorized_keys` 完全由本地 `authorized_keys` 文件管理。最后执行。 |

## 媒体服务

Sonarr（剧集）和 Radarr（电影）在 tracker 上查找资源并交给 qBittorrent，qBittorrent **只通过 Mullvad** 下载；Jellyfin 用来播放媒体库。它们都**只能从热点访问**：

| 服务 | 地址 | 直接地址 |
|---|---|---|
| qBittorrent | http://torrent.lan | http://192.168.50.1:8080 |
| Jellyfin | http://jellyfin.lan | http://192.168.50.1:8096 |
| Sonarr | http://sonarr.lan | http://192.168.50.1:8989 |
| Radarr | http://radarr.lan | http://192.168.50.1:7878 |

这些名称由热点的 DNS（`lan_dns_names`）和热点地址 80 端口上的 nginx 提供。如果电脑的 VPN 接管了 DNS，它就不会向树莓派查询：请把名称加到它的 hosts 文件里（在 `/etc/hosts` 中加入 `192.168.50.1 jellyfin.lan torrent.lan sonarr.lan radarr.lan`）。Jellyfin 客户端（电视、手机）的服务器地址填 `http://jellyfin.lan`。

- Mullvad 官方客户端运行在单独的容器（`mullvad`）中：WireGuard 用 Shadowsocks 混淆，服务器在日本（`mullvad_location`），锁定模式（lockdown）作为断网保护。qBittorrent、Sonarr、Radarr 和 Jellyfin 只能使用这个容器的网络（从学校网络访问元数据网站会超时）；qBittorrent 绑定到 `wg0-mullvad`。隧道重启时，它们也会一起重启。树莓派本身和热点都不走 VPN。
- 数据保存在 U 盘上（`/srv/media`）。`data/torrents/` 存放 qBittorrent 下载和做种的文件（按分类分为 `tv/`、`movies/`）；`data/library/` 存放 Sonarr 和 Radarr 导入的文件，用的是硬链接：不复制、不占额外空间，种子继续做种。Jellyfin 只能看到 `data/library/`（媒体库 *Séries* 和 *Films*）。没有 U 盘时 Docker 不会启动：不会把文件下载到 SD 卡上。
- Sonarr 和 Radarr 导入后会把种子留在 qBittorrent 中（私有 tracker）。在 qBittorrent 中手动添加的种子不会出现在 Jellyfin 中：请从 Sonarr 或 Radarr 添加，或用它们的 *Manual Import* 导入。
- 内存上限：Mullvad 128 MB，qBittorrent 512 MB，Jellyfin 1 GB，Sonarr 和 Radarr 各 384 MB。不转码（树莓派 4 在 Jellyfin 中没有硬件加速）：只能直接播放。
- 树莓派占用 Mullvad 账号 5 个设备名额中的 1 个，重启后不变。

第一次部署（插上 SSK U 盘）：

1. 找到 U 盘：在树莓派上运行 `ls -l /dev/disk/by-id/ | grep usb`，把整盘的链接（不带 `-partN`）填到 `group_vars/all.yml` 的 `media_usb_device`。
2. 如果 U 盘还不是卷标为 `media` 的 ext4，就格式化它（**会清空 U 盘**）：
   ```
   ansible-playbook site.yml -e media_format_usb=true
   ```
   不加这个参数时，U 盘没准备好 playbook 就会停止。
3. qBittorrent：第一次的密码是临时密码，在 `docker logs qbittorrent` 中查看。然后在 *工具 > 选项 > Web UI* 中设置自己的密码。
4. Jellyfin：创建管理员账号，并在每个用户的设置中关闭转码。媒体库 *Séries* 和 *Films* 由 playbook 创建。
5. Sonarr 和 Radarr：第一次访问时设置登录账号。playbook 会添加媒体库目录、qBittorrent 和 tracker；质量配置（例如法语音轨）在它们的界面中设置。

更新：Dependabot 会为 Jellyfin（`roles/media/files/jellyfin/Dockerfile`）以及 qBittorrent、Sonarr、Radarr（`roles/media/files/versions/compose.yml`）的新版本创建 pull request。合并并拉取后重新运行 playbook：树莓派上不会自动更新。Mullvad 需手动更新（在 `roles/media/files/mullvad/Dockerfile` 中修改版本和校验和）。

Jellyfin 使用官方镜像，并对网页客户端做了一处修正：在剧集或季上点击播放时，会从上次的位置继续，而不是从头开始（`roles/media/files/jellyfin/patch-resume.pl`）。CI 会构建该镜像：如果新版本与补丁不兼容，对应的 pull request 会失败。

设置 `media_enabled: false` 可只部署网关。

### 自动清理

`media-janitor` 每 5 分钟运行一次，从 Jellyfin 读取观看记录：

- 一季的**所有**剧集都看完后删除该季，电影看完后立即删除：媒体库文件**和种子**一起删除，真正释放空间；
- 还剩 2 集未看时下载下一季，前提是有合适的 1080p MULTI VFF 整季包，并且下载后仍有 5 GB 可用空间；否则等待空间释放。

注意：

- 播放到 90 % 时 Jellyfin 就标记为已看。手动把一季或一部电影标记为已看，也会将其删除。
- 收藏的剧集、季或电影，以及正在播放的内容，不会被删除。
- 只有最后一集在 U 盘上，并且 Sonarr 没有在寻找缺失的剧集时，一季才算看完。包含多季的种子要等所有季都看完才删除。
- 有疑问时（Jellyfin 或 qBittorrent 不认识的文件、没有响应的服务）不删除任何内容。

启用方法：在 Jellyfin 中创建密钥（*控制台 > API 密钥*），填入 `.env` 的 `JELLYFIN_API_KEY`，再运行 playbook。**文件会被永久删除。**如需先试运行，在 `group_vars/all.yml` 中设置 `media_janitor_live: false`，然后用 `journalctl -u media-janitor` 查看它会做什么。

测试：`python3 -m unittest discover tests`。

## 夜间计划

| 时间 | 操作 |
|---|---|
| 03:00 | `apt update` |
| 04:00 | `apt upgrade`（unattended-upgrades） |
| 05:00 | 仅在更新需要时重启 |

时间可在 `group_vars/all.yml` 中修改。

## 故障排查

- 登录日志：`journalctl -u bjtu-login`（日志保存在内存中，重启后会丢失）
- 查看定时器：`systemctl list-timers`
- 手动触发登录：`systemctl start bjtu-login`
- 运行前预览改动：`ansible-playbook site.yml --check --diff`
- 媒体服务：`systemctl status media`、`docker ps`、`docker logs mullvad`
- 隧道：`docker exec mullvad mullvad status`（Connected、Shadowsocks、日本）
- qBittorrent 的出口 IP：`docker exec qbittorrent curl -s https://am.i.mullvad.net/json`（`"mullvad_exit_ip":true`）
- `docker logs mullvad` 中出现 "too many devices"：在 mullvad.net 上删除一个旧设备。容器每 10 分钟重试一次。
- 媒体看门狗：`journalctl -u media-watchdog`。U 盘掉线时整个媒体栈会停止；U 盘恢复后约 2 分钟内会自动重新启动（包括手动停止的服务）。

## 许可证

[MIT](LICENSE)。欢迎贡献：请参阅 [CONTRIBUTING.md](CONTRIBUTING.md)。
