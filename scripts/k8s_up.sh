#!/usr/bin/env bash
# Bring up RoadLab on a local kind cluster (simulated infrastructure, single node).
# Requires docker, kind, kubectl. Idempotent: safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/.."
CLUSTER=${CLUSTER:-roadlab}
NS=roadlab

kind get clusters 2>/dev/null | grep -qx "$CLUSTER" ||
  kind create cluster --name "$CLUSTER" --config deploy/k8s/kind-config.yaml --wait 120s

if [ -z "${SKIP_BUILD:-}" ]; then
  docker build -q -f relay/Dockerfile -t roadlab/relay:dev .
  docker build -q -f worker/Dockerfile -t roadlab/worker:dev .
  docker build -q --build-arg RELAY_URL=http://relay:8080 -t roadlab/web:dev web
fi
kind load docker-image --name "$CLUSTER" roadlab/relay:dev roadlab/worker:dev roadlab/web:dev

# Per-machine random database password; the file is git-ignored.
SECRET=deploy/k8s/local/postgres.env
if [ ! -f "$SECRET" ]; then
  umask 077
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)" > "$SECRET"
fi

kubectl apply -k deploy/k8s
kubectl -n "$NS" wait --for=condition=complete job/init --timeout=300s
for d in relay worker web; do kubectl -n "$NS" rollout status "deploy/$d" --timeout=300s; done
kubectl -n "$NS" get pods -o wide
cat <<MSG

RoadLab is running on kind cluster "$CLUSTER".
  Dashboard: kubectl -n $NS port-forward svc/web 3000:3000   -> http://localhost:3000
  API:       kubectl -n $NS port-forward svc/relay 8080:8080 -> http://localhost:8080
  Scale:     kubectl -n $NS scale deploy/worker --replicas=4
  Teardown:  kind delete cluster --name $CLUSTER
MSG
