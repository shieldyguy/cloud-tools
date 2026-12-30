#!/bin/bash
# cloud/build-ngspice.sh [--arch x86_64|aarch64|both] [--out DIR] — the ngspice the tools ship, built in Docker
#
# ngspice 42, the version Ubuntu 24.04's apt carries, from the project's own release
# tarball with its checksum pinned below. Built in ubuntu:24.04 for batch use: no X,
# no readline, no OpenMP, no XSPICE (the decks here are ordinary devices and B
# sources), libgcc and libstdc++ linked statically, so the binary wants nothing on
# the machine but glibc and libm.
#
# Relocatable: nothing in the archive acts on where it was built. ngspice reads
# SPICE_LIB_DIR and SPICE_SCRIPTS from the environment, and the shim bootstrap writes
# sets both from its own path, so the tree runs from wherever it lands. (Upstream's
# spinit goes into the archive as it is. The build prefix appears in it twice, in the
# codemodel lines, which are commented out and inside `if $?xspice_enabled`, and in
# the osdi lines, which sit under spinit's own `unset osdi_enabled`: neither runs.)
#
# Writes OUT/ngspice-<ver>-linux-<arch>.tar.gz (default OUT: vendor/ngspice beside
# this repo's cloud/), deterministic: sorted names, no owners, no timestamps. The
# archive holds bin/ngspice and share/ngspice (spinit and its scripts), nothing else.
# COPYING from the source tree is written beside the archives as LICENSE.ngspice.
#
# Building both architectures on one machine needs Docker's emulation (Apple silicon
# runs linux/arm64 natively and linux/amd64 under Rosetta). Each build takes a few
# minutes. Nothing here runs at bootstrap time: this is how the committed archives
# were made, and how to make them again.

# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell

set -euo pipefail

VER=42
TARBALL=ngspice-$VER.tar.gz
URL=https://downloads.sourceforge.net/ngspice/$TARBALL
SHA256=737fe3846ab2333a250dfadf1ed6ebe1860af1d8a5ff5e7803c772cc4256e50a

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(dirname "$HERE")/vendor/ngspice
ARCH=both
while [ $# -gt 0 ]; do
  case "$1" in
    --arch) ARCH=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "build-ngspice: unknown argument $1"; exit 2 ;;
  esac
done
mkdir -p "$OUT"

build() {  # ARCH: the uname -m of the machine the archive is for
  local arch=$1 platform
  case "$arch" in
    x86_64) platform=linux/amd64 ;;
    aarch64) platform=linux/arm64 ;;
    *) echo "build-ngspice: no platform for $arch"; return 2 ;;
  esac
  echo "build-ngspice: ngspice $VER for $arch ($platform)"
  docker run --rm -i --platform "$platform" -v "$OUT:/out" -e VER="$VER" -e URL="$URL" \
    -e SHA256="$SHA256" -e TARBALL="$TARBALL" -e ARCH="$arch" ubuntu:24.04 bash -euo pipefail -s <<'IN'
export DEBIAN_FRONTEND=noninteractive
apt-get update -q > /dev/null
apt-get install -y -q --no-install-recommends build-essential bison flex curl ca-certificates > /dev/null
cd /tmp
curl -fsSL --retry 3 -o "$TARBALL" "$URL"
echo "$SHA256  $TARBALL" | sha256sum -c -
tar -xzf "$TARBALL"
cd "ngspice-$VER"
# One device model (hicum2) is C++, so configure puts a plain -lstdc++ in LIBS and the
# link runs through the gcc driver, where -static-libstdc++ does nothing. A directory
# holding libstdc++.a and no libstdc++.so, searched first, makes that -lstdc++ the
# static one; -static-libgcc does the rest. The binary then wants only libc and libm.
mkdir -p /opt/staticlibs
cp "$(gcc -print-file-name=libstdc++.a)" /opt/staticlibs/
# batch only: no X, no readline (no terminal here), no OpenMP, no XSPICE. --disable-debug
# is -O2 without -g. The prefix is where it is built, never where it is unpacked.
./configure --prefix=/ngspice --without-x --with-readline=no --disable-debug \
            CFLAGS="-O2" LDFLAGS="-static-libgcc -L/opt/staticlibs" > /dev/null
make -j"$(nproc)" > /dev/null
make install > /dev/null
strip /ngspice/bin/ngspice
/ngspice/bin/ngspice --version | head -2
ldd /ngspice/bin/ngspice
# which licensed parts the binary actually holds (COPYING lists the exceptions)
for d in src/osdi src/xspice src/tclspice src/frontend/numparam src/maths/sparse; do
  [ -n "$(find $d -name '*.o' 2>/dev/null | head -1)" ] && echo "compiled: $d"
done
cp COPYING /out/LICENSE.txt
cd /ngspice
# deterministic, and only what a run needs
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -cf - bin/ngspice share/ngspice | gzip -n -9 > "/out/ngspice-$VER-linux-$ARCH.tar.gz"
IN
  ls -l "$OUT/ngspice-$VER-linux-$arch.tar.gz"
}

case "$ARCH" in
  both) build x86_64; build aarch64 ;;
  *) build "$ARCH" ;;
esac
echo "build-ngspice: $OUT"
