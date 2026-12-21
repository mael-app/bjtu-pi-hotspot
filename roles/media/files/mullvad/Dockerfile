# syntax=docker/dockerfile:1
# Official Mullvad VPN client (daemon + CLI), without the Electron GUI: the .deb
# declares no dependency, only libdbus is needed at runtime.
#
# To update: pick a release on https://github.com/mullvad/mullvadvpn-app/releases,
# check the .deb signature (key A119 8702 FC3E 0A09 A9AE 5B75 D5A1 D4F2 66DE 8DDF):
#   gpg --verify MullvadVPN-<version>_arm64.deb.asc MullvadVPN-<version>_arm64.deb
# then put its version and SHA-256 below and rerun the playbook.
ARG MULLVAD_VERSION=2026.6
ARG MULLVAD_SHA256=e6a1696272a08936f30a8f85b249af522bd2227b664fb0c177e5b0c7def02c74

FROM debian:trixie-slim AS extract
ARG MULLVAD_VERSION
ARG MULLVAD_SHA256
ADD --checksum=sha256:${MULLVAD_SHA256} \
    https://cdn.mullvad.net/app/desktop/releases/${MULLVAD_VERSION}/MullvadVPN-${MULLVAD_VERSION}_arm64.deb \
    /tmp/mullvad.deb
RUN dpkg-deb -x /tmp/mullvad.deb /x

FROM debian:trixie-slim
ARG MULLVAD_VERSION
LABEL org.opencontainers.image.title="mullvad" \
      org.opencontainers.image.version="${MULLVAD_VERSION}"
RUN apt-get update \
 && apt-get install -y --no-install-recommends libdbus-1-3 iproute2 ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
COPY --from=extract /x/usr/bin/mullvad /x/usr/bin/mullvad-daemon /usr/bin/
COPY --from=extract ["/x/opt/Mullvad VPN/resources/ca.crt", "/x/opt/Mullvad VPN/resources/relays.json", "/opt/mullvad/resources/"]
COPY entrypoint.sh /usr/local/bin/entrypoint
ENV MULLVAD_RESOURCE_DIR=/opt/mullvad/resources/
VOLUME ["/etc/mullvad-vpn", "/var/cache/mullvad-vpn"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=2m --retries=3 \
    CMD mullvad status | grep -q '^Connected'
ENTRYPOINT ["/usr/local/bin/entrypoint"]
