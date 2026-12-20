#!/bin/sh
# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Snapshot the image the live container is RUNNING as the single rollback tag.
# Do not tag :latest: by cutover time `compose build` has already moved :latest to
# the new build, so `docker tag <repo>:latest <repo>:rollback-prev` (the step-5 code
# from #1637 until 2026-11-18) pointed the rollback at the image being deployed.
#
# usage: snapshot_rollback_image CONTAINER REPO   -> tags REPO:rollback-prev
snapshot_rollback_image() {
    _img=$(docker inspect -f '{{.Image}}' "$1" 2>/dev/null) || _img=
    if [ -z "$_img" ]; then
        echo "deploy-rollback: no running $1 to snapshot (first deploy?)"
        return 0
    fi
    docker tag "$_img" "$2:rollback-prev" || return 1
    echo "deploy-rollback: $2:rollback-prev -> $_img (what $1 was running)"
}
