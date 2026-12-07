#!/usr/bin/env bash
# Pinned local-Kubernetes tooling for the Codespace (kind + kubectl). kubectl is checksum-verified.
set -euo pipefail
KIND_VERSION=v0.33.0
KUBECTL_VERSION=v1.37.3
ARCH=$(dpkg --print-architecture)
go install "sigs.k8s.io/kind@${KIND_VERSION}"
curl -fsSLo /tmp/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${ARCH}/kubectl"
echo "$(curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${ARCH}/kubectl.sha256")  /tmp/kubectl" | sha256sum -c -
sudo install -m 0755 /tmp/kubectl /usr/local/bin/kubectl
rm /tmp/kubectl
