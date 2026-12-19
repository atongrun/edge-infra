#!/usr/bin/env bash
set -Eeuo pipefail
root=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d /tmp/edge-failures.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT

for scenario in command checksum final success; do
  rc=0
  bash -s -- "$root" "$work/$scenario" "$scenario" <<'SCRIPT' || rc=$?
EDGE_INFRA_SOURCE_ONLY=1 source "$1/bin/edge-infra"
BACKUP_ROOT=$2
scenario=$3
ASSUME_YES=1
STATE_FILE=$BACKUP_ROOT/phase
require_root() { :; }
acquire_lock() { :; }
preflight_internal() { :; }
systemctl() { return 1; }
snapshot_host() { mkdir -p "$BACKUP_DIR"; }
write_state() { echo "$INSTALL_PHASE" >"$STATE_FILE"; }
rollback_internal() { echo "$1" >>"$BACKUP_ROOT/rolled-back"; }
install_packages() { :; }
install_project_tooling() { :; }
install_sing_box() {
  case $scenario in
    command) return 42 ;;
    checksum) die 'simulated checksum failure' ;;
  esac
}
generate_and_render() { SUB_DOMAIN=example.org; SUBSCRIPTION_FILE=test.yaml; }
add_acme_ufw_rule() { :; }
configure_certificate_and_nginx() { :; }
add_service_ufw_rules() { :; }
start_services() { :; }
write_manifest() { :; }
verify_internal() {
  [[ $1 == verifying && $(cat "$STATE_FILE") == verifying ]] || exit 99
  if [[ $scenario == final ]]; then die 'simulated final check failure'; fi
}
install_cmd
SCRIPT
  if [[ $scenario == success ]]; then
    [[ $rc == 0 && ! -e $work/$scenario/rolled-back && $(cat "$work/$scenario/phase") == complete ]]
  else
    if [[ $scenario == command ]]; then [[ $rc == 42 ]]; else [[ $rc == 1 ]]; fi
    [[ $(cat "$work/$scenario/rolled-back") == 1 && $(cat "$work/$scenario/phase") != complete ]]
  fi
done

for scenario in failure success; do
  dir=$work/publish-$scenario
  mkdir "$dir"
  printf 'original\n' > "$dir/live"
  printf 'old state\n' > "$dir/state.env"
  printf 'candidate\n' > "$dir/subscription.candidate.yaml"
  rc=0
  bash -s -- "$root" "$dir" "$scenario" <<'SCRIPT' || rc=$?
source "$1/scripts/extra-overlay.sh"
STATE_DIR=$2; STATE_FILE=$STATE_DIR/state.env
scenario=$3
SUBSCRIPTION_FILE=$STATE_DIR/live
SUBSCRIPTION_UID=$(id -u); SUBSCRIPTION_GID=$(id -g); SUBSCRIPTION_MODE=600
BASELINE_SUBSCRIPTION_SHA256=$(sha256_file "$SUBSCRIPTION_FILE")
ASSUME_YES=1
require_root() { :; }
acquire_lock() { :; }
load_state() { :; }
chown() { :; }
check_extra_subscription() { grep -qx candidate "$1"; }
write_state() { echo 'new state' > "$STATE_FILE"; }
verify_overlay() {
  [[ $(cat "$SUBSCRIPTION_FILE") == candidate && $(cat "$STATE_FILE") == 'new state' ]] || exit 99
  if [[ $scenario == failure ]]; then die 'simulated post-publish failure'; fi
}
publish_overlay
SCRIPT
  if [[ $scenario == success ]]; then
    [[ $rc == 0 && $(cat "$dir/live") == candidate && ! -e $dir/subscription.candidate.yaml ]]
  else
    [[ $rc == 1 && $(cat "$dir/live") == original && $(cat "$dir/state.env") == 'old state' ]]
    [[ $(cat "$dir/subscription.candidate.yaml") == candidate ]]
  fi
done

echo 'test-install-transactions: passed'
