#!/bin/sh
set -eu

repo_dir=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_dir"

for file in install.sh bin/edge-infra lib/common.sh scripts/*.sh tests/*.sh templates/letsencrypt/*; do
  bash -n "$file"
done

grep -q 'hop-interval: 20' templates/mihomo/edge.yaml
grep -q 'disable-mtu-discovery: true' templates/mihomo/edge.yaml
grep -q 'name: 主链路' templates/mihomo/edge.yaml
grep -q 'unified-delay: true' templates/mihomo/edge.yaml
grep -q 'tcp-concurrent: true' templates/mihomo/edge.yaml
grep -q 'enhanced-mode: fake-ip' templates/mihomo/edge.yaml
grep -q '  - DediOne-Trojan' templates/mihomo/edge.yaml
grep -q '  - DediOne-HY2' templates/mihomo/edge.yaml
grep -q '  - DediOne-HY2-Hop' templates/mihomo/edge.yaml
if grep -Eq 'name: (Edge-|PROXY|Proxies|OpenAI)' templates/mihomo/edge.yaml; then
  echo 'legacy proxy group found' >&2
  exit 1
fi
grep -q 'install.sh' install.sh
grep -q 'table inet edge_infra_hy2_hopping' templates/nftables/hy2-port-hopping.nft
grep -Eq '^SING_BOX_VERSION=[0-9]+\.[0-9]+\.[0-9]+$' versions.env
grep -Eq '^SING_BOX_AMD64_SHA256=[a-f0-9]{64}$' versions.env
grep -Eq '^SING_BOX_ARM64_SHA256=[a-f0-9]{64}$' versions.env
git ls-files --error-unmatch versions.env >/dev/null
grep -q '^MIT License$' LICENSE

if git ls-files | grep -E '(^|/)[^/]*\.env$|(^|/)secrets\.[^/]+$' | grep -vE '\.example$|^versions\.env$'; then
  echo 'Tracked runtime environment or secret file found' >&2
  exit 1
fi

# Check publishable content, including staged-only changes and new source.
# Private, ignored working files are deliberately outside the release tree.
# Never echo a match, even on a failed build.
pattern='(BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY|gh[opsu]_[A-Za-z0-9]{20,}|Bearer[[:space:]]+[A-Za-z0-9._-]{20,}|api[_-]?token[[:space:]]*[:=][[:space:]]*[A-Za-z0-9._-]{16,}|188\.255\.|edge\.atong\.run|sub\.atong\.run)'
check_files() {
  if git grep --quiet -I -E "$@" -e "$pattern" -- .; then
    echo 'Potential secret in staged or publishable files' >&2
    exit 1
  else
    rc=$?
    [ "$rc" -eq 1 ] || exit "$rc"
  fi
}
check_files --cached
check_files --untracked --exclude-standard
history=$(git log --all -1 --format=%H -G "$pattern" -- .)
if [ -n "$history" ]; then
  echo 'Potential secret in Git history' >&2
  exit 1
fi

echo 'Repository and secret checks passed'
