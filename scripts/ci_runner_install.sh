#!/usr/bin/env bash
# Installs self-hosted GitHub Actions runners on a Linux host (Ubuntu 24.04, amd64) over SSH.
#
#   scripts/ci_runner_install.sh <ssh-host> <label> <owner/repo>=<count> [<owner/repo>=<count> ...]
#   Needs a CPU with AVX2 (x86-64-v3): ty and some web tooling die with SIGILL on older CPUs
#   (in a VM, use CPU type "host" on a modern node).
#   e.g. scripts/ci_runner_install.sh ci-runner mc-ci martincollado/lightwake=4 martincollado/lightwake-cloud=2
#
# Then set the repository variable RUNNER to <label> (`gh variable set RUNNER -b <label> -R owner/repo`):
# every workflow uses `runs-on: ${{ vars.RUNNER || 'ubuntu-24.04' }}`, so deleting the variable goes
# back to GitHub-hosted runners.
#
# Runs here: asks GitHub for short-lived registration tokens with your `gh` login (repo admin) and
# sends them to the host on SSH stdin, never on a command line. Runs there (as root through sudo):
# Docker, the tools GitHub's images ship and the workflows expect (git, jq, gh, psql, python3, ffmpeg,
# Pango), a `gha` user and one systemd service per runner. Re-running adds missing runners and
# leaves registered ones alone.
set -euo pipefail

if [[ $# -lt 3 ]]; then
  sed -n '2,8p' "$0" >&2
  exit 2
fi
host=$1 label=$2
shift 2

specs=""
for spec in "$@"; do
  repo=${spec%%=*} count=${spec##*=}
  [[ $repo == */* && $count =~ ^[0-9]+$ ]] || { echo "bad spec: $spec (want owner/repo=count)" >&2; exit 2; }
  token=$(gh api -X POST "repos/$repo/actions/runners/registration-token" -q .token)
  specs+="$repo $count $token"$'\n'
done

# The host gets one script on SSH stdin: the label and the specs (tokens included) as variables,
# then the installer. `config.sh` needs the token as an argument on the host (the runner's installer
# has no other way); it is short-lived, single-purpose and never on this machine's command line.
{
  printf 'set -euo pipefail\nlabel=%q\nspecs=%q\n' "$label" "$specs"
  cat <<'REMOTE'
export DEBIAN_FRONTEND=noninteractive
# A VM that boots with little memory and hot-plugs the rest computes a tiny kernel.threads-max
# (~1000) at boot; parallel jobs then die with EAGAIN. Pin generous limits.
printf 'kernel.threads-max = 1000000\nkernel.pid_max = 4194304\nvm.max_map_count = 1048576\n' \
  > /etc/sysctl.d/90-ci-runner.conf
sysctl -q --system
ulimit -u unlimited
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
if ! command -v gh >/dev/null; then
  install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli.gpg
  echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/githubcli.gpg] https://cli.github.com/packages stable main" \
    > /etc/apt/sources.list.d/github-cli.list
fi
apt-get update -q
apt-get install -y -q --no-install-recommends git jq gh curl unzip zip python3 postgresql-client ffmpeg \
  libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core build-essential ca-certificates
id gha >/dev/null 2>&1 || useradd -m -s /bin/bash gha
usermod -aG docker gha
# The workflows install extra packages with `sudo apt-get`; nothing else gets sudo.
echo 'gha ALL=(root) NOPASSWD: /usr/bin/apt-get' > /etc/sudoers.d/gha-apt
chmod 0440 /etc/sudoers.d/gha-apt

version=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | sed 's/^v//')
tarball=/opt/actions-runner-$version.tar.gz
[[ -f $tarball ]] || curl -fsSL -o "$tarball" \
  "https://github.com/actions/runner/releases/download/v$version/actions-runner-linux-x64-$version.tar.gz"

while read -r repo count token; do
  [[ -n ${repo:-} ]] || continue
  slug=${repo//\//-}
  for i in $(seq 1 "$count"); do
    dir=/opt/runners/$slug-$i
    if [[ -f $dir/.runner ]]; then
      echo "already registered: $dir"
      continue
    fi
    install -d -o gha -g gha "$dir"
    sudo -u gha tar -xzf "$tarball" -C "$dir"
    sudo -u gha "$dir/config.sh" --unattended --url "https://github.com/$repo" --token "$token" \
      --name "$(hostname)-$slug-$i" --labels "$label" --work _work --replace
    # One cache per runner: uv and pnpm hardlink out of their caches, and two jobs sharing one cache
    # fail with "failed to hardlink file". The runner reads .env at start.
    install -d -o gha -g gha "$dir/_cache"
    # pnpm 11 reads pnpm_config_*, not npm_config_*. uv's own Pythons are per runner too, so one job
    # installing or replacing an interpreter cannot break another project's.
    printf 'UV_CACHE_DIR=%s\nUV_PYTHON_INSTALL_DIR=%s\npnpm_config_store_dir=%s\n' \
      "$dir/_cache/uv" "$dir/_cache/uv-python" "$dir/_cache/pnpm" >> "$dir/.env"
    # Its own global git config: they all share the user `gha`, and a rule one job writes with
    # `git config --global` (an insteadOf, say) would break the checkouts of every other project.
    printf 'GIT_CONFIG_GLOBAL=%s\n' "$dir/.gitconfig" >> "$dir/.env"
    touch "$dir/.gitconfig"
    chown gha:gha "$dir/.env" "$dir/.gitconfig"
    (cd "$dir" && ./svc.sh install gha)
    # systemd's default TasksMax (~160) is too low for test suites that spawn threads (ffmpeg, pytest).
    unit=$(cat "$dir/.service")
    install -d "/etc/systemd/system/$unit.d"
    printf '[Service]\nTasksMax=infinity\nLimitNOFILE=1048576\nLimitNPROC=infinity\n' \
      > "/etc/systemd/system/$unit.d/limits.conf"
    systemctl daemon-reload
    (cd "$dir" && ./svc.sh start)
  done
done <<<"$specs"
# Service containers leave anonymous volumes, and image builds leave cache: on a busy host that fills
# the disk within a day (a Postgres service then dies with "No space left on device"). Every 30 min.
cat > /usr/local/sbin/ci-docker-hygiene <<'HYG'
#!/bin/sh
docker volume prune -f >/dev/null 2>&1
docker builder prune -f --keep-storage 30GB >/dev/null 2>&1
docker image prune -af --filter until=48h >/dev/null 2>&1
HYG
chmod 0755 /usr/local/sbin/ci-docker-hygiene
echo "*/30 * * * * root /usr/local/sbin/ci-docker-hygiene" > /etc/cron.d/ci-docker-hygiene
rm -f /etc/cron.daily/docker-prune
echo "runners ready with label $label"
REMOTE
} | ssh "$host" 'f=$(mktemp) && chmod 600 "$f" && cat > "$f" && sudo bash "$f"; rc=$?; rm -f "$f"; exit $rc'
