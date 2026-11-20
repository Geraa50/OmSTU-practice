#!/bin/sh
set -eu

[ -n "${FAKEROOTKEY:-}" ] || {
    echo "This helper must run inside fakeroot, not as root." >&2
    exit 1
}
[ "$#" = 2 ] || exit 1
[ -d "$1" ] && [ -f "$2" ] && [ ! -L "$2" ] || exit 1

# fakeroot records ownership for mkfs without changing real filesystem owners.
chown -hR 0:0 "$1"
mkfs.ext4 -q -F -L EV3ROOT -O ^metadata_csum,^64bit \
    -E lazy_itable_init=0,lazy_journal_init=0 -d "$1" "$2"
