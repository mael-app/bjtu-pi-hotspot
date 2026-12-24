# syntax=docker/dockerfile:1
# Official Jellyfin image + one fix in its web client (see patch-resume.pl).
# Dependabot updates the version below; the CI builds this image, so an update
# that the patch no longer fits fails there, before it is merged.
FROM jellyfin/jellyfin:12.4.20261026-211555
RUN --mount=type=bind,source=patch-resume.pl,target=/tmp/patch-resume.pl \
    perl /tmp/patch-resume.pl /jellyfin/jellyfin-web
