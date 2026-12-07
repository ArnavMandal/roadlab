FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm
# The image ships a Yarn apt source whose signing key fails verification
# (NO_PUBKEY 62D54FD4003F6525, observed 2026-12-07). Any feature that runs
# `apt-get update` (docker-in-docker) then fails. Yarn is unused here.
RUN rm -f /etc/apt/sources.list.d/yarn.list
