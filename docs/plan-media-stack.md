# Plan : Docker + qBittorrent derrière Mullvad (Shadowsocks) + Jellyfin

Statut : **déployé sur le Pi le 21/12/2026.** Reste à vérifier le redémarrage (voir l'étape 7).

Objectif : télécharger des torrents avec qBittorrent **uniquement à travers Mullvad**
(obfuscation Shadowsocks, nécessaire en Chine), dans un conteneur Docker, sans toucher
au réseau de l'hôte ni au hotspot, et regarder les films avec Jellyfin. Le tout sur un
Raspberry Pi 4 (4 Go de RAM), accessible **uniquement depuis le hotspot**.

## Décisions prises

| Sujet | Choix |
|---|---|
| VPN | Client **officiel** Mullvad (`mullvad-daemon` + CLI) dans une image construite par nous. Pas de gluetun : il ne gère pas l'obfuscation Shadowsocks de Mullvad. |
| Obfuscation | `mullvad anti-censorship set mode shadowsocks` (la sous-commande `obfuscation` n'existe plus en 2026.6) |
| Serveur | Japon (`mullvad relay set location jp`) |
| Kill switch | `mullvad lockdown-mode set on` + qBittorrent lié à l'interface `wg0-mullvad` |
| Appareils Mullvad | Le Pi occupe 1 des 5 emplacements. Réglages persistés dans un volume pour ne pas en consommer un nouveau à chaque redémarrage. |
| Docker | Paquets `docker.io` + `docker-compose` des dépôts Raspberry Pi OS / Debian. **Pas de miroir chinois.** |
| Images | Préparées sur le Mac (Apple Silicon = arm64, comme le Pi : pas d'émulation), puis `docker save` → copie → `docker load` sur le Pi. |
| Stockage | Clé USB SSD SSK 128 Go, **reformatée en ext4** (exFAT : pas de droits Unix ni de liens, la base SQLite de Jellyfin s'y corrompt). |
| Accès | Jellyfin et l'interface web de qBittorrent **uniquement depuis le hotspot**, jamais depuis eth0. |
| RAM | Plafonds : mullvad 128 Mo, qBittorrent 512 Mo, Jellyfin 1 Go. Reste plus de 2 Go pour l'hôte. |
| Transcodage | Aucun (le Pi 4 n'a plus d'accélération matérielle dans Jellyfin) : lecture directe uniquement. |

## Architecture

```
Université ── eth0 ──┐                                 ┌── eth1 ── TP-Link ── appareils
                     │  hôte : portail BJTU, NAT       │
                     │                                 │
                     │  ┌─ conteneur "mullvad" ──────┐ │
                     │  │ mullvad-daemon             │ │
                     │  │  WireGuard + Shadowsocks   │ │
                     │  │  lockdown = kill switch    │ │
                     │  │  └─ qBittorrent (même      │◄── 192.168.50.1:8080
                     │  │     netns, lié à wg0)      │ │
                     │  └────────────────────────────┘ │
                     │  jellyfin (bridge normal) ◄─────── 192.168.50.1:8096
                     └─────────────────────────────────┘
```

Le tunnel n'existe que dans l'espace réseau du conteneur `mullvad`. L'hôte et le hotspot
ne passent jamais par le VPN, et Mullvad ne modifie pas le pare-feu de l'hôte.

## Points d'attention relevés dans le dépôt

1. **Docker peut casser le hotspot.** Le hotspot repose sur le mode « shared » de
   NetworkManager (NAT dans ses propres tables nftables). Docker peut passer la chaîne
   `FORWARD` en `DROP` ; avec nftables, un paquet rejeté par une seule chaîne est
   rejeté. Docker de Debian (< 28) n'a pas `ip-forward-no-drop` : il faut une règle
   `DOCKER-USER` qui accepte eth1 ↔ eth0.
2. **eth0 a une IPv6 publique** et les ports publiés par Docker passent par `forward`,
   pas par `input` : la table `rpi_guard` actuelle ne les protège pas.
3. ~~unattended-upgrades n'autorise pas les mises à jour de sécurité Debian~~ : faux.
   `52auto-upgrades-local` s'ajoute aux listes de `50unattended-upgrades` (Debian), qui
   autorise déjà `${distro_codename}` et `${distro_codename}-security` (vérifié avec
   `apt-config dump` sur le Pi). Docker (`docker.io`, dépôt Debian) reçoit donc ses
   correctifs sans rien changer.
4. Les journaux sont en RAM pour épargner la carte SD : Docker et les torrents doivent
   suivre la même logique (journaux Docker limités, données sur la clé USB).
5. **Le réseau de l'université est en 172.29.94.0/23**, dans la plage par défaut de Docker
   (172.17–31.x). Les réseaux Docker sont placés ailleurs (`docker_address_pool`).
6. **Le cgroup mémoire est désactivé** par le noyau Raspberry Pi (`cgroup.controllers` :
   `cpuset cpu io pids`) : sans `cgroup_enable=memory` dans `cmdline.txt` (et un
   redémarrage), Docker ignore les `mem_limit`.

## Étapes

### 0. Prototype (avant d'écrire les rôles)

Vérifier sur le Mac puis sur le Pi que `mullvad-daemon` tourne en conteneur arm64 sans
systemd : gestion du DNS dans le conteneur, obfuscation Shadowsocks, lockdown, `lan allow`.
Si ça bloque : se rabattre sur `sslocal` (shadowsocks-rust) + `wg-quick`, avec un kill
switch nftables écrit à la main.

**Résultat sur le Mac (Mullvad 2026.6, 21/12/2026) : concluant, pas besoin du plan B.**

- Le `.deb` n'a aucune dépendance déclarée. Il suffit de `mullvad`, `mullvad-daemon`,
  `resources/{ca.crt,relays.json}` et de `libdbus-1-3` : image d'environ 50 Mo (sans
  l'interface Electron). Signature GPG vérifiée.
- Le démon tourne sans systemd avec `NET_ADMIN` + `/dev/net/tun`. Erreur sans conséquence
  sur le split tunneling (cgroup `net_cls` en lecture seule) : il n'est pas utilisé.
- Connexion au Japon via Shadowsocks, lockdown, LAN autorisé. Mullvad réécrit lui-même le
  `resolv.conf` du conteneur (`nameserver 10.64.0.1`) : un conteneur voisin (même netns,
  non-root) sort avec une IP Mullvad et résout par le tunnel.
- Tunnel coupé : aucun trafic d'un processus non-root (ni Internet, ni l'API Mullvad, ni le
  relais). Les règles nftables du lockdown **restent en place** même si le démon est tué
  (`SIGTERM` ou `SIGKILL`).
- Mêmes réglages et même appareil Mullvad après redémarrage (volume `/etc/mullvad-vpn`).
- Mémoire : environ 30 Mo.

Ce que le prototype a appris, et que l'implémentation reprend :

1. **Route de retour vers le hotspot obligatoire.** Une fois connecté, Mullvad envoie tout
   ce qui n'est pas dans la table `main` du conteneur dans `wg0-mullvad`, y compris les
   réponses à 192.168.50.x : l'interface web ne répond pas. L'entrypoint ajoute
   `192.168.50.0/24 via <passerelle Docker>`.
2. `net.ipv4.conf.all.src_valid_mark=1` et `net.ipv4.conf.all.arp_ignore=2` passés en
   `sysctls` : le démon ne peut pas les écrire (`/proc/sys` en lecture seule).
3. **Si le conteneur `mullvad` redémarre seul, qBittorrent reste dans l'ancien netns**
   (seulement `lo` et une `wg0-mullvad` morte) : aucune fuite possible, mais plus de réseau.
   Un timer systemd compare les netns et redémarre qBittorrent.
4. Le test « déjà connecté » de l'entrypoint ne doit pas utiliser `| grep -q` avec
   `pipefail` (le `grep` ferme le tube, la commande échoue, l'entrypoint retente un login).

### 1. Image `mullvad` — `roles/media/files/mullvad/`

- `Dockerfile` : Debian slim arm64 + `.deb` officiel Mullvad, version figée.
- `entrypoint.sh` :
  1. lance `mullvad-daemon` ;
  2. `mullvad account login "$MULLVAD_ACCOUNT"` seulement si pas déjà connecté ;
  3. `anti-censorship set mode shadowsocks`, `relay set location jp`,
     `lockdown-mode set on`, `lan set allow` (pour l'interface web), `auto-connect set on` ;
  4. `mullvad connect`.
- Volume pour `/etc/mullvad-vpn` (réglages et appareil enregistré).
- Healthcheck : `mullvad status` = Connected. qBittorrent attend `service_healthy`.
- Droits limités à `NET_ADMIN` + `/dev/net/tun`.

### 2. Rôle `docker`

- Installer `docker.io`, `docker-compose`.
- `/etc/docker/daemon.json` : `ip6tables: false`, IPv6 coupé, `userland-proxy: false`,
  pilote de journaux `local` avec taille limitée.
- Règle `DOCKER-USER` : accepter eth1 → eth0 et le retour établi (protège le hotspot).
- `data-root` reste sur la carte SD (images uniquement) ; toutes les données vont sur la clé.
- Test : Internet depuis le hotspot avant **et** après le démarrage de Docker.

### 3. Stockage — clé SSK 128 Go

- Désignée par `/dev/disk/by-id/...` (variable `media_usb_device`).
- Formatage ext4 (label `media`) **uniquement** avec `-e media_format_usb=true` ; sans ce
  drapeau, le playbook s'arrête si la clé n'est pas déjà en ext4 avec ce label.
- Montage `/srv/media` (fstab : `LABEL=media`, `nofail,noatime`).
- Arborescence : `downloads/`, `qbittorrent/`, `jellyfin/`, `mullvad/`.
- Les conteneurs dépendent du montage (`RequiresMountsFor=/srv/media`) : pas de
  téléchargements sur la carte SD si la clé est absente.

### 4. Rôle `media` — `/opt/media/compose.yml`

- `/opt/media/.env` (0600) : `MULLVAD_ACCOUNT`, lu depuis le `.env` local (gitignoré).
- **mullvad** : publie `192.168.50.1:8080` (interface qBittorrent).
- **qbittorrent** (image linuxserver, version figée) : `network_mode: service:mullvad`,
  lié à `wg0-mullvad`, limites de connexions adaptées au Pi.
- **jellyfin** (version figée) : `192.168.50.1:8096`, `downloads/` monté en lecture seule.
- Tous : `restart: unless-stopped`, `cpu_shares` bas, `mem_limit`.
- Unité systemd `media.service` (`docker compose up -d`) avec `RequiresMountsFor`.
- Accès hotspot uniquement, deux protections :
  1. ports liés à `192.168.50.1`, jamais `0.0.0.0` ;
  2. chaîne `forward` ajoutée à `rpi_guard` : toute nouvelle connexion entrant par eth0
     vers les bridges Docker est rejetée.

### 5. Côté Mac (tâches `delegate_to: localhost`)

- Prérequis : Docker Desktop (ou OrbStack / colima) sur le Mac, et le VPN actif.
- `docker build` de l'image `mullvad` (natif arm64).
- `docker pull --platform linux/arm64` de qBittorrent et Jellyfin (versions figées dans
  `group_vars`).
- `docker save` → copie vers le Pi → `docker load`, seulement si l'image manque sur le Pi.
- Variable `media_pull_on_pi: false` (mettre `true` pour tirer depuis le Pi directement).
- Mises à jour : changer les versions dans `group_vars` et relancer le playbook.
  Pas de Watchtower (RAM, mises à jour non contrôlées).

### 6. Intégration

- `site.yml` : `docker` puis `media` après `firewall`, avant `autoupdate` / `ssh`,
  conditionnés par `media_enabled`.
- `group_vars/all.yml` : chemins, ports, versions d'images, limites, `media_usb_device`,
  `mullvad_location: jp`.
- `.env.example` : `MULLVAD_ACCOUNT=`.
- README (EN + zh-CN) : prérequis (`community.docker`, Docker sur le Mac), adresses des
  interfaces, dépannage, vérification de l'IP Mullvad.
- CI : ajouter `community.docker`, `shellcheck` sur `entrypoint.sh`, ansible-lint vert.

### 7. Vérifications

Résultats du 21/12/2026 :

- [x] Internet depuis le TP-Link avec les conteneurs lancés (compteurs `DOCKER-USER`
      eth1 → eth0 : environ 25 000 paquets en 20 s, 5 clients sur le hotspot).
- [x] `docker exec mullvad mullvad status` : Connected, Shadowsocks, Japon (Osaka/Tokyo).
- [x] `curl https://am.i.mullvad.net/json` depuis qBittorrent : `mullvad_exit_ip: true`,
      DNS `10.64.0.1`.
- [x] Tunnel coupé (`mullvad disconnect`) : aucun trafic sortant de qBittorrent,
      interface web toujours joignable.
- [x] 8080 et 8096 joignables depuis le hotspot. Depuis eth0 : rien n'écoute en IPv6, le
      DNAT de Docker ne vise que `192.168.50.1`, et `rpi_guard` rejette toute nouvelle
      connexion eth0 → bridges. Pas de test depuis une vraie machine de l'université.
- [ ] Après reboot : clé montée, tunnel remonté, conteneurs relancés, même appareil Mullvad
      (redémarrage programmé à 05:00 pour `cgroup_enable=memory`).
- [ ] Consommation mémoire dans les plafonds : `docker stats` n'affiche rien tant que le
      cgroup mémoire n'est pas actif (après le redémarrage).

Corrigé pendant le déploiement : Jellyfin prenait l'adresse fixe de mullvad (.2), d'où
« Address already in use » ; les adresses dynamiques sont maintenant limitées à
`192.168.204.128/25` (la passerelle du réseau devient .128).

## Limites connues

- Mullvad n'offre plus de redirection de port (depuis 2023) : pas de connexions entrantes,
  torrents peu partagés plus lents.
- Shadowsocks peut lui aussi être détecté par le GFW selon les périodes.
- Les images ne se mettent pas à jour seules : relancer le playbook avec de nouvelles versions.
