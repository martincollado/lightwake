#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Vendor the production manifests of this repo into an instance's GitOps repository (optional; a
# self-hoster that deploys straight from overlays/example does not need it).
#
# Why a copy: ArgoCD reads the GitOps repository and, when both repositories are private, a kustomize
# remote base is fetched by a `git fetch` that kustomize spawns itself, without ArgoCD's credentials, so
# it fails. Vendoring a copy avoids that.
#
# Two layers, one owner each:
#   <APP_DIR>/vendor/        <- THIS SCRIPT. Overwritten wholesale; never hand-edit.
#   <APP_DIR>/overlays/pro/  <- the release workflow owns `images:`; this script rewrites the header and
#                              `resources:` only and carries `images:` over untouched.
#   <APP_DIR>/instance/      <- OPTIONAL, hand-written, never touched by this script: a kustomize Component
#                              with the instance-specific values (hosts, registry, project, Gateway) that
#                              replace the placeholders of the reference overlay. When it exists the thin
#                              overlay lists it under `components:`; it applies before `images:`.
# The database is maintained in the GitOps repository only, it has no copy here.
#
# Usage: GITOPS_APP_DIR=<path inside the checkout> deploy/gitops-sync.sh <path-to-gitops-checkout>
set -euo pipefail

GITOPS="${1:?usage: GITOPS_APP_DIR=<dir> gitops-sync.sh <path-to-gitops-checkout>}"
APP_DIR="${GITOPS_APP_DIR:?set GITOPS_APP_DIR: the manifests directory inside the GitOps checkout}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO/deploy/kustomize"

[ -e "$GITOPS/.git" ] || { echo "error: $GITOPS is not a git checkout" >&2; exit 1; }
( cd "$SRC/overlays/pro" && kustomize build . >/dev/null ) || { echo "error: overlays/pro does not build" >&2; exit 1; }

VENDOR="$GITOPS/$APP_DIR/vendor"
THIN="$GITOPS/$APP_DIR/overlays/pro/kustomization.yaml"

# rm then copy: a file deleted here must disappear from the copy too.
rm -rf "$VENDOR"
mkdir -p "$VENDOR/overlays"
cp -R "$SRC/base" "$VENDOR/base"
cp -R "$SRC/overlays/pro" "$VENDOR/overlays/pro"

# The tags belong to the release workflow. Carry an existing `images:` block over; on the first sync
# seed it from the source overlay.
mkdir -p "$(dirname "$THIN")"
if [ -f "$THIN" ]; then
  carried="$(awk '/^images:/{f=1} f' "$THIN")"
else
  # The vendored overlay has already renamed the images (ghcr.io/OWNER/... -> registry path), so the thin
  # layer matches the renamed path and sets the tag only.
  carried="$(awk '/newName:/{print "  - name: " $2; t=1} /newTag:/&&t{print "    newTag: " $2; t=0} END{}' "$SRC/overlays/pro/kustomization.yaml")"
  carried="images:"$'\n'"$carried"
fi

{
  cat <<'HDR'
# lightwake - pro. What ArgoCD actually reads.
#
# PARTLY GENERATED. The header and the `resources` line are written by deploy/gitops-sync.sh of the app
# repo; the `images` block belongs to the release workflow (`kustomize edit set image`) and the script
# carries it over untouched: two owners, neither overwrites the other.
#
# The real manifests are in ../../vendor/, also generated and replaced wholesale on every sync.
# Editing there is work that is lost.
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization

resources:
  - ../../vendor/overlays/pro
HDR
  if [ -f "$GITOPS/$APP_DIR/instance/kustomization.yaml" ]; then
    printf '\ncomponents:\n  - ../../instance\n'
  fi
  [ -n "$carried" ] && printf '\n%s\n' "$carried"
} > "$THIN"

echo "synced into $GITOPS/$APP_DIR (review with git diff, then commit there)"
