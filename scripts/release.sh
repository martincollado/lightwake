#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# MANUAL FALLBACK since ADR-041: the usual flow is develop -> stg, main -> pro (docs/releases.md).
# Per-service release (ADR-035, docs/releases.md): decide from the commits which of api, mcp,
# worker and web changed, verify, changelogs + ONE release commit + one annotated tag per service,
# build only those images, CNPG backup when api migrations changed, GitOps bump, rollout check.
#
# Environment (all optional):
#   SERVICES        comma list, release exactly these (e.g. api,web); default: detected from commits
#   VERSION_<SVC>   X.Y.Z override for one service (VERSION_API=0.4.0); also adds it to the set
#   DRY_RUN=1       print every action; change nothing (no write, commit, tag, build, push, backup)
#   SKIP_VERIFY=1   skip `task verify`
#   RELEASE_BRANCH  branch allowed to release         (default main)
#   REGISTRY        image registry path               (required)
#   GCP_PROJECT     project that owns the registry    (required)
#   GITOPS_DIR      GitOps checkout                   (required)
#   GITOPS_PRO_FILE kustomization of pro in that repo (required, path inside GITOPS_DIR)
#   KUBE_CONTEXT    kubectl context                   (required)
#   DB_CLUSTER      CNPG cluster to back up           (required)
#   DB_NAMESPACE    namespace of that cluster         (required)
#   BUILDER         docker buildx builder             (default desktop-linux)
#   PUBLIC_URL      public origin to verify           (required)
#
# The required values are instance-specific and are not kept in git: put them in scripts/release.env
# (see scripts/release.env.example) or export them.
#
# Tags: git `<svc>-vX.Y.Z`; images `<registry>/<svc>:vX.Y.Z`. The path -> service map is
# release.toml; scripts/next_version.py computes the plan (see its docstring).
# Idempotent where possible: if the service tags already sit on HEAD the changelog/commit/tag step
# is skipped and that release resumes; an existing CNPG backup is reused; an unchanged GitOps file
# is not committed again. An image tag that already exists in the registry is never overwritten.
# No secret travels on a command line: registry and cluster credentials come from the local
# docker, gcloud and kubectl configuration.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Instance-specific values live outside git: copy scripts/release.env.example to scripts/release.env.
[ -f "${RELEASE_ENV:-$HERE/release.env}" ] && . "${RELEASE_ENV:-$HERE/release.env}"

DRY_RUN="${DRY_RUN:-0}"
SKIP_VERIFY="${SKIP_VERIFY:-0}"
RELEASE_BRANCH="${RELEASE_BRANCH:-main}"
REGISTRY="${REGISTRY:?set REGISTRY (scripts/release.env.example)}"
GCP_PROJECT="${GCP_PROJECT:?set GCP_PROJECT (scripts/release.env.example)}"
GITOPS_DIR="${GITOPS_DIR:?set GITOPS_DIR (scripts/release.env.example)}"
KUBE_CONTEXT="${KUBE_CONTEXT:?set KUBE_CONTEXT (scripts/release.env.example)}"
ARGO_NAMESPACE="${ARGO_NAMESPACE:-argocd}"
ARGO_APP="${ARGO_APP:-lightwake}"
DB_CLUSTER="${DB_CLUSTER:?set DB_CLUSTER (scripts/release.env.example)}"
DB_NAMESPACE="${DB_NAMESPACE:?set DB_NAMESPACE (scripts/release.env.example)}"
BUILDER="${BUILDER:-desktop-linux}"
PUBLIC_URL="${PUBLIC_URL:?set PUBLIC_URL (scripts/release.env.example)}"
NAMESPACE="${NAMESPACE:-lightwake}"
ROLLOUT_ORDER=(api mcp worker web)
GITOPS_FILE="${GITOPS_PRO_FILE:?set GITOPS_PRO_FILE (scripts/release.env.example)}"
CLIFF="git-cliff@2.14.2"

say() { printf '==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
# Mutating command: printed in a dry run, executed otherwise.
act() {
  if [ "$DRY_RUN" = 1 ]; then printf '[dry-run] %s\n' "$*"; else "$@"; fi
}
# A precondition: fatal for a real release, only reported in a dry run.
need() {
  if [ "$DRY_RUN" = 1 ]; then printf '[dry-run] WOULD FAIL: %s\n' "$*"; else die "$*"; fi
}

[ "$DRY_RUN" = 1 ] && say "DRY RUN: nothing is changed"

# --- 1. preconditions --------------------------------------------------------------------------
say "Preconditions"
branch="$(git rev-parse --abbrev-ref HEAD)"
[ "$branch" = "$RELEASE_BRANCH" ] || need "branch is '$branch', expected '$RELEASE_BRANCH' (set RELEASE_BRANCH to override)"
[ -z "$(git status --porcelain)" ] || need "working tree is not clean"
if [ "$SKIP_VERIFY" = 1 ]; then
  say "task verify skipped (SKIP_VERIFY=1)"
else
  act task verify
fi

# --- 2. plan: which services, which versions -----------------------------------------------------
plan="$(uv run --quiet python scripts/next_version.py plan)" && plan_rc=0 || plan_rc=$?
if [ "$plan_rc" = 2 ]; then exit 1; fi   # the python side already printed the error
if [ -z "$plan" ]; then
  say "Nothing to release: no commit since each service's last tag touches its paths"
  uv run --quiet python scripts/next_version.py status
  exit 0
fi
SVCS=(); VERS=(); BASES=(); CNT=(); BUMPS=()
while IFS=$'\t' read -r svc ver base cnt bump; do
  [ -n "$svc" ] || continue
  SVCS+=("$svc"); VERS+=("$ver"); BASES+=("$base"); CNT+=("$cnt"); BUMPS+=("$bump")
done <<<"$plan"
resume=0
for i in "${!SVCS[@]}"; do
  [ "${BUMPS[$i]}" = resume ] && resume=1
  [[ "${VERS[$i]}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "bad version '${VERS[$i]}' for ${SVCS[$i]}"
  tag="${SVCS[$i]}-v${VERS[$i]}"
  if [ "$resume" = 0 ] && git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
    die "tag $tag already exists; pick another VERSION_${SVCS[$i]}"
  fi
  say "Release $tag (from ${BASES[$i]}, ${CNT[$i]} commit(s), $(printf '%s' "${BUMPS[$i]}"))"
done
[ "$resume" = 1 ] && say "Tags already on HEAD: resuming (changelogs, commit and tags are skipped)"
sha_head="$(git rev-parse HEAD)"
release_list() { # "api v0.4.0, web v0.3.1" with separator $1
  local out="" i
  for i in "${!SVCS[@]}"; do out+="${out:+$1}${SVCS[$i]} v${VERS[$i]}"; done
  printf '%s' "$out"
}
tags_list=""
for i in "${!SVCS[@]}"; do tags_list+="${tags_list:+, }${SVCS[$i]}-v${VERS[$i]}"; done

# --- 3. immutable images: refuse if a tag exists in the registry --------------------------------
say "Registry check ($REGISTRY)"
SKIPB=()
for i in "${!SVCS[@]}"; do
  svc="${SVCS[$i]}"
  if ! tags="$(gcloud artifacts docker tags list "$REGISTRY/$svc" --project "$GCP_PROJECT" --format='value(tag)' 2>&1)"; then
    need "cannot list tags of $REGISTRY/$svc: $tags"; continue
  fi
  if printf '%s\n' "$tags" | grep -qx "v${VERS[$i]}"; then
    if [ "$resume" = 1 ]; then
      # Same tag on the release commit still at HEAD: pushed by an interrupted run of this release.
      say "$REGISTRY/$svc:v${VERS[$i]} already pushed by the interrupted run: not rebuilt"
      SKIPB[$i]=1; continue
    fi
    die "$REGISTRY/$svc:v${VERS[$i]} already exists; images are immutable, use a new VERSION_${svc}"
  fi
done
say "No image with those tags yet"

# --- 4. api migrations changed since its last tag? ----------------------------------------------
need_backup=0; api_ver=""
for i in "${!SVCS[@]}"; do
  [ "${SVCS[$i]}" = api ] || continue
  api_ver="${VERS[$i]}"; base="${BASES[$i]}"
  if [ "$base" = "-" ]; then
    need_backup=1; say "api has no previous tag: a database backup will be taken to be safe"
  elif ! git diff --quiet "$base" HEAD -- apps/api/alembic/versions; then
    need_backup=1
    say "Migrations changed since $base:"
    git diff --name-status "$base" HEAD -- apps/api/alembic/versions | sed 's/^/    /'
  else
    say "No migration changes since $base: no backup needed"
  fi
done
[ -n "$api_ver" ] || say "api is not in this release: no migration backup"

# --- 5. changelogs, ONE release commit and one annotated tag per service -------------------------
if [ "$resume" = 0 ]; then
  say "Changelogs with git-cliff (apps/<service>/CHANGELOG.md)"
  cl_tmp="$(mktemp -d)"
  for i in "${!SVCS[@]}"; do
    svc="${SVCS[$i]}"; tag="$svc-v${VERS[$i]}"
    cfg="$cl_tmp/cliff-$svc.toml"; sed "s/@SERVICE@/$svc/g" cliff.toml >"$cfg"
    # Only the commits since the service's base tag, prepended to the existing file (the first
    # run creates it). git-cliff attaches a tag only to a commit that passes --include-path, so
    # regenerating the whole history would lose the old shared vX.Y.Z sections: they stay in the
    # root CHANGELOG.md instead.
    args=(--config "$cfg" --tag "$tag" --tag-pattern "^$svc-v[0-9]+\\.[0-9]+\\.[0-9]+\$")
    while IFS= read -r glob; do args+=(--include-path "$glob"); done < <(uv run --quiet python scripts/next_version.py paths "$svc")
    # Files that never reach an image (release.toml [images] exclude, tests above all) must not
    # make a commit show up either. git-cliff drops a commit only when ALL of its files (inside
    # the included paths) are excluded, so a commit that also touches source stays, as it should
    # (checked with git-cliff 2.14.2: tests-only dropped, mixed kept; #62).
    while IFS= read -r glob; do args+=(--exclude-path "$glob"); done < <(uv run --quiet python scripts/next_version.py excludes)
    [ "${BASES[$i]}" = "-" ] || args+=("${BASES[$i]}..HEAD")
    target="apps/$svc/CHANGELOG.md"
    if [ "$DRY_RUN" = 1 ]; then
      out="$cl_tmp/$svc.md"; [ -f "$target" ] && cp "$target" "$out"
    else
      out="$target"
    fi
    if [ -f "$out" ]; then mode=(--prepend "$out"); else mode=(--output "$out"); fi
    uvx "$CLIFF" "${args[@]}" "${mode[@]}" 2>/dev/null || die "git-cliff failed for $svc"
    if [ "$DRY_RUN" = 1 ]; then
      printf '[dry-run] would write %s (%s lines); top of it:\n' "$target" "$(wc -l <"$out" | tr -d ' ')"
      sed -n '6,14p' "$out" | sed 's/^/    | /'
    else
      git add "$target"
    fi
  done
  rm -rf "$cl_tmp"
  act git commit --allow-empty -m "chore(release): $tags_list"
  for i in "${!SVCS[@]}"; do
    act git tag -a "${SVCS[$i]}-v${VERS[$i]}" -m "Release ${SVCS[$i]} v${VERS[$i]}"
  done
fi
if [ "$DRY_RUN" = 1 ]; then revision="$sha_head (the release commit in a real run)"; else revision="$(git rev-parse HEAD)"; fi

# --- 6. build and push ONLY the released images, in parallel -------------------------------------
say "Images: $(release_list ', ') (builder $BUILDER, linux/amd64)"
logs="$(mktemp -d)"
declare -a pids=()
for i in "${!SVCS[@]}"; do
  svc="${SVCS[$i]}"; ver="${VERS[$i]}"
  if [ "${SKIPB[$i]:-0}" = 1 ]; then pids+=(""); continue; fi
  cmd=(docker buildx build --builder "$BUILDER" --platform linux/amd64 --provenance=false
    --build-arg "APP_VERSION=$ver"
    --label "org.opencontainers.image.version=$ver"
    --label "org.opencontainers.image.revision=$(git rev-parse HEAD)"
    -f "apps/$svc/Dockerfile" -t "$REGISTRY/$svc:v$ver" --push .)
  if [ "$DRY_RUN" = 1 ]; then
    printf '[dry-run] %s\n' "${cmd[*]}"
    pids+=("")
  else
    "${cmd[@]}" >"$logs/$svc.log" 2>&1 &
    pids+=("$!")
  fi
done
if [ "$DRY_RUN" != 1 ]; then
  failed=0
  for i in "${!SVCS[@]}"; do
    if [ -z "${pids[$i]}" ]; then continue; fi
    if wait "${pids[$i]}"; then say "built ${SVCS[$i]}"; else
      printf 'error: build of %s failed, last lines of %s/%s.log:\n' "${SVCS[$i]}" "$logs" "${SVCS[$i]}" >&2
      tail -n 20 "$logs/${SVCS[$i]}.log" >&2
      failed=1
    fi
  done
  [ "$failed" = 0 ] || die "image build failed; logs in $logs (the release commit and tags stay: rerun to resume, images already pushed are not rebuilt)"
  rm -rf "$logs"
else
  rmdir "$logs"
fi

# --- 7. CNPG backup when api migrations changed --------------------------------------------------
if [ "$need_backup" = 1 ]; then
  bname="pre-api-v${api_ver//./-}"
  say "CNPG backup $bname (cluster $DB_CLUSTER, namespace $DB_NAMESPACE)"
  manifest="apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: $bname
  namespace: $DB_NAMESPACE
spec:
  cluster:
    name: $DB_CLUSTER
  method: plugin
  pluginConfiguration:
    name: barman-cloud.cloudnative-pg.io"
  if [ "$DRY_RUN" = 1 ]; then
    printf '[dry-run] kubectl --context %s apply -f - <<EOF\n%s\nEOF\n' "$KUBE_CONTEXT" "$manifest"
    printf '[dry-run] then wait up to 15 min for .status.phase == completed\n'
  else
    if kubectl --context "$KUBE_CONTEXT" -n "$DB_NAMESPACE" get backup "$bname" >/dev/null 2>&1; then
      say "Backup $bname already exists: reusing it"
    else
      printf '%s\n' "$manifest" | kubectl --context "$KUBE_CONTEXT" apply -f -
    fi
    deadline=$((SECONDS + 900))
    while :; do
      phase="$(kubectl --context "$KUBE_CONTEXT" -n "$DB_NAMESPACE" get backup "$bname" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
      [ "$phase" = completed ] && break
      [ "$phase" = failed ] && die "backup $bname failed; release aborted before the GitOps bump"
      [ "$SECONDS" -lt "$deadline" ] || die "backup $bname not completed after 15 min (phase: ${phase:-none}); release aborted"
      sleep 10
    done
    say "Backup $bname completed"
  fi
fi

# --- 8. GitOps bump: only the released services, one commit ---------------------------------------
gitops_msg="chore(lightwake): pro $(release_list ', ')"
say "GitOps bump in $GITOPS_DIR"
[ -d "$GITOPS_DIR/.git" ] || { if [ "$DRY_RUN" = 1 ]; then printf '[dry-run] WOULD FAIL: GITOPS_DIR %s is not a git checkout\n' "$GITOPS_DIR"; else die "GITOPS_DIR '$GITOPS_DIR' is not a git checkout"; fi; }
if [ "$DRY_RUN" = 1 ]; then
  printf '[dry-run] git -C %s pull --rebase\n' "$GITOPS_DIR"
  for i in "${!SVCS[@]}"; do printf '[dry-run] set newTag: v%s for %s in %s\n' "${VERS[$i]}" "${SVCS[$i]}" "$GITOPS_FILE"; done
  printf '[dry-run] git -C %s commit -am "%s" && git push\n' "$GITOPS_DIR" "$gitops_msg"
else
  [ -z "$(git -C "$GITOPS_DIR" status --porcelain)" ] || die "GitOps checkout is not clean"
  git -C "$GITOPS_DIR" pull --rebase
  # The newTag line right after the image's name line.
  gitops_tag() { # svc -> its current newTag
    awk -v name="$REGISTRY/$1" '
      $0 ~ "- name: " name "$" { hit = 1; next }
      hit && /newTag:/ { sub(/.*newTag: */, ""); print; exit }' "$GITOPS_DIR/$GITOPS_FILE"
  }
  for i in "${!SVCS[@]}"; do
    svc="${SVCS[$i]}"; tag="v${VERS[$i]}"
    awk -v name="$REGISTRY/$svc" -v tag="$tag" '
      $0 ~ "- name: " name "$" { hit = 1; print; next }
      hit && /newTag:/ { sub(/newTag:.*/, "newTag: " tag); hit = 0 }
      { print }' "$GITOPS_DIR/$GITOPS_FILE" >"$GITOPS_DIR/$GITOPS_FILE.tmp"
    mv "$GITOPS_DIR/$GITOPS_FILE.tmp" "$GITOPS_DIR/$GITOPS_FILE"
    [ "$(gitops_tag "$svc")" = "$tag" ] || die "GitOps file does not have newTag: $tag for $svc; check it by hand"
  done
  if git -C "$GITOPS_DIR" diff --quiet; then
    say "GitOps already at these tags: nothing to commit"
  else
    git -C "$GITOPS_DIR" commit -am "$gitops_msg"
    git -C "$GITOPS_DIR" push
  fi
fi

# --- 9. verify the deploy: rollout in order api -> mcp -> worker -> web, released services only --
say "Rollout and public check"
ordered=()
for svc in "${ROLLOUT_ORDER[@]}"; do
  for i in "${!SVCS[@]}"; do [ "${SVCS[$i]}" = "$svc" ] && ordered+=("$i"); done
done
if [ "$DRY_RUN" = 1 ]; then
  for i in "${ordered[@]}"; do
    svc="${SVCS[$i]}"; ver="${VERS[$i]}"
    printf '[dry-run] wait for deploy/%s to run :v%s, kubectl --context %s -n %s rollout status deploy/%s --timeout=10m\n' "$svc" "$ver" "$KUBE_CONTEXT" "$NAMESPACE" "$svc"
    case "$svc" in
      api) printf '[dry-run] curl -fsS %s/api/healthz must report version %s\n' "$PUBLIC_URL" "$ver" ;;
      web) printf '[dry-run] curl -fsS %s/healthz must report version %s\n' "$PUBLIC_URL" "$ver" ;;
      *) printf '[dry-run] %s has no public healthz: the running image tag (kubectl jsonpath) must be :v%s\n' "$svc" "$ver" ;;
    esac
  done
  say "DRY RUN done: $tags_list would be released (nothing was changed)"
  exit 0
fi
check_version() { # url expected
  local deadline=$((SECONDS + 180)) got=""
  while [ "$SECONDS" -lt "$deadline" ]; do
    got="$(curl -fsS --max-time 10 "$1" 2>/dev/null | sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' || true)"
    [ "$got" = "$2" ] && return 0
    sleep 5
  done
  die "$1 reports version '${got:-none}', expected $2"
}
# Ask ArgoCD to look at the GitOps repo now instead of on its next poll (the migration PreSync hook
# still runs first). Best effort: without access to the Application the wait below still works.
kubectl --context "$KUBE_CONTEXT" -n "$ARGO_NAMESPACE" annotate application "$ARGO_APP" \
  argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 || true
for i in "${ordered[@]}"; do
  svc="${SVCS[$i]}"; ver="${VERS[$i]}"
  # ArgoCD syncs on its own schedule (poll + PreSync migration): wait until the Deployment's pod
  # template has the new image, otherwise `rollout status` would report the previous rollout.
  deadline=$((SECONDS + 1200))
  until kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get "deploy/$svc" \
    -o jsonpath='{.spec.template.spec.containers[*].image}' | grep -qE ":v${ver//./\\.}( |\$)"; do  # -E: BSD grep (macOS) has no alternation in basic regex
    [ "$SECONDS" -lt "$deadline" ] || die "deploy/$svc did not pick up v$ver within 20 min (is ArgoCD synced?)"
    sleep 10
  done
  kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" rollout status "deploy/$svc" --timeout=10m
  case "$svc" in
    api) check_version "$PUBLIC_URL/api/healthz" "$ver" ;;
    web) check_version "$PUBLIC_URL/healthz" "$ver" ;;
    *) # no public healthz: the running image tag is the proof (rollout status already waited)
      img="$(kubectl --context "$KUBE_CONTEXT" -n "$NAMESPACE" get "deploy/$svc" -o jsonpath='{.spec.template.spec.containers[*].image}')"
      printf '%s\n' "$img" | tr ' ' '\n' | grep -q ":v$ver\$" || die "deploy/$svc runs '$img', expected :v$ver" ;;
  esac
  say "$svc v$ver is live"
done
say "Released $tags_list | commit $(git rev-parse --short HEAD) | backup ${bname:-none} | rollout ok"
