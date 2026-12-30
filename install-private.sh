#!/bin/bash
# Install only the private window manager, never register a host desktop.
set -euo pipefail
umask 077
base="$HOME/.local/share/opensky-desktops"
mkdir -p "$base"
if [[ -x "$base/openbox/usr/bin/openbox" ]]; then exit 0; fi
stage=$(mktemp -d "$base/.setup-XXXXXXXX")
if (( $# == 1 )); then
    cd "$1"
else
    cd "$stage"
    /usr/bin/apt-get download openbox libobt2 libobrender32
fi
for name in openbox libobt2 libobrender32; do
    files=("$name"_*.deb)
    [[ ${#files[@]} == 1 && -f "${files[0]}" ]]
    dpkg-deb --extract "${files[0]}" "$stage/packages"
done
test -x "$stage/packages/usr/bin/openbox"
mv -T "$stage/packages" "$base/openbox"
if (( $# == 0 )); then
    mv "$stage" "$base/package-cache"
else
    rmdir "$stage"
fi
