#!/usr/bin/env bash

set -euo pipefail

echo "cleanup_docker.sh: Restart Docker Desktop on macOS, then remove all containers/images/volumes"

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker CLI not found in PATH" >&2
  exit 1
fi

wait_for_docker_ready() {
  local timeout_secs="${1:-180}"
  local waited=0
  echo "Waiting for Docker engine to become ready (timeout ${timeout_secs}s)..."
  until docker info >/dev/null 2>&1; do
    sleep 2
    waited=$((waited + 2))
    if [ "${waited}" -ge "${timeout_secs}" ]; then
      echo "ERROR: Timed out waiting for Docker engine readiness." >&2
      return 1
    fi
  done
  echo "Docker engine is ready."
}

quit_docker_desktop_mac() {
  echo "Requesting Docker Desktop to quit..."
  osascript -e 'quit app "Docker"' || true
  echo "Waiting for Docker Desktop processes to exit (timeout 60s)..."
  local waited=0
  while pgrep -f 'com.docker' >/dev/null 2>&1 || pgrep -x 'Docker' >/dev/null 2>&1; do
    sleep 2
    waited=$((waited + 2))
    if [ "${waited}" -ge 60 ]; then
      echo "Warning: Docker Desktop processes still present after 60s; continuing." >&2
      break
    fi
  done
}

if [[ "${OSTYPE:-}" == darwin* ]]; then
  echo "Restarting Docker Desktop on macOS..."
  if docker desktop --help >/dev/null 2>&1; then
    if ! docker desktop restart --timeout 120; then
      echo "docker desktop restart failed or timed out; falling back to AppleScript method." >&2
      quit_docker_desktop_mac
      echo "Starting Docker Desktop..."
      open -a Docker || true
    fi
  else
    quit_docker_desktop_mac
    echo "Starting Docker Desktop..."
    open -a Docker || true
  fi
  wait_for_docker_ready 180
else
  echo "Non-macOS detected; skipping Docker Desktop restart."
  if ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker engine is not running. Please start it and re-run this script." >&2
    exit 1
  fi
fi

# Proceed with cleanup

# 1) Remove all containers
CONTAINERS="$(docker ps -aq || true)"
if [ -n "${CONTAINERS}" ]; then
  echo "Stopping and removing all containers..."
  docker rm -f ${CONTAINERS} || true
else
  echo "No containers to remove."
fi

# 2) Remove all images
IMAGES="$(docker images -aq || true)"
if [ -n "${IMAGES}" ]; then
  echo "Removing all images..."
  docker rmi -f ${IMAGES} || true
else
  echo "No images to remove."
fi

# 3) Remove all volumes
VOLUMES="$(docker volume ls -q || true)"
if [ -n "${VOLUMES}" ]; then
  echo "Removing all volumes..."
  docker volume rm -f ${VOLUMES} || true
else
  echo "No volumes to remove."
fi

echo "Docker cleanup complete."


