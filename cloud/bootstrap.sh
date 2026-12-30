#!/bin/bash
# cloud/bootstrap.sh [--check] [--only STEP...] [--kicad10] [--geos] [--gmsh] — the whole hardware toolchain on a cloud Linux machine (Ubuntu 24.04), idempotent: a second run only checks
#
# The cloud environment's setup script
# runs this as root before a session starts; run it again inside a session, as whoever you are,
# to finish what the setup script could not reach (the private KiCad release, a repo attached
# later):   bash ~/tools/cloud/bootstrap.sh
# --check prints cloud/doctor's table and changes nothing.
#
# Three repos side by side, each saying what it is in its own CLAUDE.md: ~/tools (this),
# ~/kicad (the Braid build: its install.sh installs it), ~/parts (the PARTS library). Without
# ~/parts, else cloud-parts: ~/cloud-parts ($CLOUD_PARTS), its PDFs in ~/cloud-datasheets
# ($CLOUD_DATASHEETS, optional, never cloned here: 2 GB).
#
# Steps, the independent ones side by side, each logged to $HW/log/STEP.log:
#   repos   the attached repos where the tools look: ~/tools, ~/kicad, ~/parts (the
#           platform's clones when there are any, else shallow clones under $HW/repos; kicad's sparse: install.sh, .github and
#           the qa boards its check uses); a missing one is said and skipped. No ~/parts: cloud-parts
#           and cloud-datasheets when here, else cloud-parts from wherever it is on the machine.
#           cloud-spice (sim's models, optional) the same way: $CLOUD_SPICE, ~/cloud-spice, or
#           wherever it is on the machine
#   library no ~/parts: cloud-parts imported into $HW/cloud-view (`parts library import`, its
#           datasheets linked when cloud-datasheets is here); PARTS_REPO and PARTS_LIB point there
#   apt     rsvg-convert, ImageMagick (the sips shim), ngspice, zstd, fonts, gmsh's X libraries
#   ngspice the simulator sim runs: apt's when the machine has one, else the build the tools
#           carry (vendor/ngspice, one archive an architecture, built by cloud/build-ngspice.sh),
#           unpacked at $HW/ngspice and run through a shim in $HW/bin that points it at its
#           own spinit. Runs after apt, so an apt ngspice wins and the shim is taken away
#   venv    one venv ($HW/venv) for pcb, sch, sim, lcsc2kicad (tools/packages: the part
#           record too): wheels
#           from PyPI (shapely included, no GEOS compile); the repos join it by a .pth, so a
#           fresh clone in the same place needs nothing reinstalled
#   fork    the Braid build (bin/setup-kicad --no-source --no-apt: ~/kicad's install.sh, the
#           release of kicad-build's commit) into $HW/kicad-install: kicad-cli, kicad-python
#           with kipy. It is the only KiCad: no stock libraries (the parts library is the
#           library), no pcbnew Python (upstream removed it; kipy is the way in). The release
#           is private: without GitHub access to it, lay `gh release download build-<sha12> -R
#           shieldyguy/kicad -p manifest.json -p SHA256SUMS -p '*.tar.zst'` in $HW/kicad-release
#           ($HW_KICAD_RELEASE) and it installs from there, no network and no ~/kicad. The
#           release for kicad-build's pin, once installed, is kept without asking GitHub
#           (a second run offline)
#   astar   the house router (shieldyguy/astar-router, found or cloned; its own install.sh puts
#           astar in $HW/bin: built with cargo, else a release's binary through gh)
#   kicad10 OFF unless --kicad10 (or --only kicad10, or HW_KICAD10=1): KiCad 10.0.7's AppImage,
#           extracted, for the two things the Braid build cannot do: cleanup's snap and pcb
#           panel (KiKit), both on pcbnew's Python; with it KICAD_CLI is 10.0's (files a
#           release KiCad 10 opens) unless HW_KICAD_FORMAT=braid
#   kipy    OFF unless --only kipy: kipy built in a venv from the fork's api/proto by REST (the
#           old path, before the release carried kipy)
#   env     $HW/env.sh (KICAD_CLI, KICAD11_CLI, KIPY_PYTHON, PARTS_LIB, CLOUD_SPICE, LCSC_PART...; KICAD_PYTHON with kicad10),
#           sourced by /etc/profile.d/gs-tools.sh and ~/.bashrc; shims sips, kicad-python (schmcp is bin/schmcp);
#           $HW/library links to the library in use (~/parts or the cloud-parts view); the tools' skills (robbie)
#           linked into ~/.claude/skills
#
# Package managers unreachable: apt is skipped, the venv falls back to the system's
# site-packages, and the table says what is missing; --geos then compiles GEOS and shapely
# from GitHub (the recipe: cmake and ninja, a few minutes). A venv the no-PyPI run made is
# kept by the runs after it, so what --geos built into it stays.
# --gmsh adds gmsh to the venv (GPL-2.0-or-later, for `pcb outline ASSY.step` alone): off by
# default, because an image carrying it is handed on under the GPL.
# --only STEP... runs those steps (and env). HW (default /opt/hw, or ~/.hw when /opt is not
# writable) holds everything heavy, outside the repos, so a re-clone loses nothing.

# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Chris McDowell

set -uo pipefail

SELF=$(readlink -f "$0")
CLOUD=$(dirname "$SELF")
TOOLS=$(dirname "$CLOUD")
OWNER=${REPO_OWNER:-shieldyguy}
if [ -z "${HW:-}" ]; then
  if mkdir -p /opt/hw 2>/dev/null && [ -w /opt/hw ]; then HW=/opt/hw; else HW=$HOME/.hw; fi
fi
export HW
LOG=$HW/log; STATE=$HW/state
mkdir -p "$LOG" "$STATE" "$HW/bin" "$HW/repos"
ROOT=0; [ "$(id -u)" = 0 ] && ROOT=1
SUDO=""; [ $ROOT = 1 ] || { { sudo -n true 2>/dev/null || sudo -n apt-get --version >/dev/null 2>&1; } && SUDO="sudo -n"; }
NPROC=$(nproc 2>/dev/null || echo 2)
TOKEN=${GH_TOKEN:-${GITHUB_TOKEN:-}}

ONLY=""; GEOS=0; K10ON=${HW_KICAD10:-0}
while [ $# -gt 0 ]; do
  case "$1" in
    --check) exec "$CLOUD/doctor" ;;
    --only) shift; while [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; do ONLY="$ONLY $1"; shift; done; continue ;;
    --geos) GEOS=1 ;;
    --gmsh) HW_GMSH=1 ;;
    --kicad10) K10ON=1 ;;
    -h|--help) sed -n '2,/^set -uo/p' "$SELF" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "bootstrap: unknown argument $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done
want() { [ -z "$ONLY" ] || case " $ONLY " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
asked() { case " $ONLY " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }     # named in --only

say() { echo "bootstrap: $*"; }
now() { date +%s.%N; }
# Each step: STEP's output to its log, its outcome to $STATE/STEP as "ok|skip|fail SECONDS NOTE".
# A step says its outcome in its last "NOTE:" line; exit 0 ok, 3 skipped, anything else failed.
run() {
  local name=$1; shift
  local t0 rc note
  t0=$(now)
  ( "$@" ) > "$LOG/$name.log" 2>&1; rc=$?
  note=$(grep '^NOTE:' "$LOG/$name.log" | tail -1 | cut -c7-)
  case $rc in 0) st=ok ;; 3) st=skip ;; *) st=fail; [ -n "$note" ] || note="exit $rc, see $LOG/$name.log" ;; esac
  printf '%s %s %s\n' "$st" "$(awk -v a="$t0" -v b="$(now)" 'BEGIN{printf "%.0f", b-a}')" "$note" > "$STATE/$name"
}
note() { echo "NOTE: $*"; }

# ---------------------------------------------------------------- network
HOSTS="archive.ubuntu.com pypi.org files.pythonhosted.org github.com api.github.com release-assets.githubusercontent.com gitlab.com pcbparts.dev jlcpcb.com"
probe() {  # HOST -> its HTTP status (000: no answer)
  curl -sS -o /dev/null -m 8 -w '%{http_code}' "https://$1/" 2>/dev/null || true
}
net() {
  local h
  for h in $HOSTS; do (printf '%s %s\n' "$h" "$(probe "$h")" > "$STATE/net.$h") & done
  wait
  cat "$STATE"/net.* > "$STATE/net"; rm -f "$STATE"/net.*
}
up() { awk -v h="$1" '$1==h && $2!="000"{f=1} END{exit !f}' "$STATE/net"; }

# ---------------------------------------------------------------- repos
# A checkout of OWNER/NAME on this machine: the platform's clone first, ours under $HW/repos last.
find_repo() {
  local name=$1 d url real ours=""
  for d in "$HOME/$name" /home/*/"$name" /root/"$name" /workspace/"$name" /workspaces/"$name" /repos/"$name" \
           $(find / -xdev -maxdepth 4 -type d -name .git -path "*/$name/.git" -not -path '/proc/*' -not -path "$HW/*" 2>/dev/null | sed 's#/\.git$##') \
           "$HW/repos/$name"; do
    [ -e "$d/.git" ] || continue
    url=$(git -C "$d" remote get-url origin 2>/dev/null) || continue
    case "$url" in *"$OWNER/$name"|*"$OWNER/$name.git"|*"$OWNER/$name/") ;; *) continue ;; esac
    real=$(readlink -f "$d")
    case "$real" in "$HW/repos/"*) ours=$real; continue ;; esac
    echo "$real"; return 0
  done
  [ -n "$ours" ] && { echo "$ours"; return 0; }
  return 1
}
# LINK -> TARGET, unless LINK is a real folder (then it is left alone and said)
link() {
  local target=$1 l=$2
  mkdir -p "$(dirname "$l")"
  if [ -L "$l" ] || [ ! -e "$l" ]; then ln -sfn "$target" "$l"
  elif [ "$(readlink -f "$l")" != "$(readlink -f "$target")" ]; then echo "  $l is a real folder, left alone (not $target)"; fi
}
repo() {  # NAME LINK [clone|noclone]: find or shallow-clone OWNER/NAME, link it at LINK
  local name=$1 l=$2 d
  if d=$(find_repo "$name"); then echo "$name: $d"; link "$d" "$l"; return 0; fi
  [ "${3:-clone}" = clone ] || { echo "$name: not on this machine"; return 1; }
  up github.com || { echo "$name: not on this machine, and github.com does not answer: copy its folder in"; return 1; }
  echo "$name: not on this machine; cloning (shallow) into $HW/repos/$name"
  export GIT_TERMINAL_PROMPT=0
  rm -rf "${HW:?}/repos/$name.part"
  local how=(--depth 1)
  [ "$name" = kicad ] && how=(--depth 1 --filter=blob:none --sparse --branch "${KICAD_BRANCH:-gs-patches}")
  if timeout 240 git clone -q "${how[@]}" "https://github.com/$OWNER/$name.git" "$HW/repos/$name.part"; then
    [ "$name" = kicad ] && git -C "$HW/repos/$name.part" sparse-checkout set .github qa/data/pcbnew/field_test \
                             qa/data/eeschema/netlists/test_hier_no_connect qa/tests/pcbnew
    mv "$HW/repos/$name.part" "$HW/repos/$name"; link "$HW/repos/$name" "$l"; echo "$name: cloned"; return 0
  fi
  rm -rf "${HW:?}/repos/$name.part"
  echo "$name: clone failed (the repository is private and not reachable from here); copy its folder in instead"; return 1
}
REPOS="kicad=$HOME/kicad parts=$HOME/parts"
# cloud-parts, for a machine without ~/parts: NAME VAR [clone|noclone], VAR's folder first
public() {
  local name=$1 dir=${!2:-}
  if [ -n "$dir" ] && [ -d "$dir" ]; then echo "$name: $dir (\$$2)"; link "$(readlink -f "$dir")" "$HOME/$name"; return 0; fi
  [ -d "$HOME/$name" ] && { echo "$name: $HOME/$name"; return 0; }
  repo "$name" "$HOME/$name" "${3:-noclone}"
}
CP=$HOME/cloud-parts; CD=$HOME/cloud-datasheets; CS=$HOME/cloud-spice; VIEW=$HW/cloud-view
step_repos() {  # the checkouts already here, linked; the rest are the clone step's
  local r miss=""
  link "$TOOLS" "$HOME/tools"
  for r in $REPOS; do repo "${r%%=*}" "${r#*=}" noclone || miss="$miss ${r%%=*}"; done
  echo "$miss" > "$STATE/missing"
  case " $miss " in *" parts "*) public cloud-parts CLOUD_PARTS; public cloud-datasheets CLOUD_DATASHEETS ;; esac
  public cloud-spice CLOUD_SPICE    # sim's vendor models, with ~/parts here or not
  note "tools${miss:+; to clone:$miss}"
}
step_clone() {  # the repos not on this machine, shallow, beside the other steps
  local r miss=""
  for r in $REPOS; do
    case " $(cat "$STATE/missing" 2>/dev/null) " in *" ${r%%=*} "*) repo "${r%%=*}" "${r#*=}" clone || miss="$miss ${r%%=*}" ;; esac
  done
  # no ~/parts: cloud-parts stands in, from its folder on the machine or, with access, a clone;
  # its 2 GB of PDFs are never cloned
  case " $miss " in *" parts "*)
    if [ -f "$CP/selection.csv" ] || public cloud-parts CLOUD_PARTS clone; then
      miss=$(echo "$miss" | sed 's/ parts//'); echo "parts: cloud-parts stands in ($(readlink -f "$CP"))"
    fi ;;
  esac
  [ -z "$miss" ] || { note "missing:$miss (attach to the session, then run bootstrap again)"; return 1; }
  if [ -d "$HOME/parts" ]; then note "tools, kicad, parts in place"; else note "tools, kicad, cloud-parts in place (no ~/parts)"; fi
}

# ---------------------------------------------------------------- the parts library
step_library() {  # cloud-parts as a parts repo, when ~/parts is not here; idempotent, writes only what changed
  [ -d "$HOME/parts" ] && { note "~/parts"; return 0; }
  [ -f "$CP/selection.csv" ] || { note "no ~/parts and no cloud-parts: no parts library"; return 1; }
  [ -x "$V/bin/python" ] || { note "no venv: the import runs in sch's python"; return 1; }
  local ds=() said
  [ -d "$CD/datasheets" ] && ds=(--datasheets "$CD")
  TOOLS_VENV=$V "$TOOLS/bin/parts" library import "$CP" --into "$VIEW" ${ds[@]+"${ds[@]}"} --quiet || { note "import failed"; return 1; }
  said=$("$V/bin/python" -c '
import json, sys
r = json.load(open(sys.argv[1])); n = (r.get("datasheets") or {}).get("linked")
print("cloud-parts %s: %d parts into %s, %d skipped; %s" % ((r.get("commit") or "?")[:7], r["parts"], sys.argv[2],
      len(r["skipped"]), "%d datasheets linked" % n if n else "no datasheets (no cloud-datasheets here)"))' "$VIEW/import.json" "$VIEW")
  note "$said"
}

# ---------------------------------------------------------------- apt
APT_PKGS="librsvg2-bin imagemagick ngspice zstd fontconfig fonts-dejavu-core fonts-liberation libglu1-mesa libxcursor1 libxft2 libxinerama1 libxrender1 libgl1 squashfs-tools"
step_apt() {
  [ $ROOT = 1 ] || [ -n "$SUDO" ] || { note "not root and no sudo: skipped"; return 3; }
  local missing p
  missing=$(for p in $APT_PKGS; do dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "ok installed" || echo "$p"; done | tr '\n' ' ')
  [ -n "${missing// /}" ] || { note "all installed"; return 0; }
  up archive.ubuntu.com || { note "no Ubuntu mirror: skipped ($missing)"; return 3; }
  export DEBIAN_FRONTEND=noninteractive
  $SUDO apt-get update -q -o Acquire::Retries=2 > /dev/null || true
  if $SUDO apt-get install -y -q --no-install-recommends $missing; then note "installed $(echo $missing | wc -w) packages"; return 0; fi
  note "apt-get install failed for: $missing"; return 1
}

# ---------------------------------------------------------------- ngspice
# sim runs ngspice as a separate process. apt's is the one to have; where apt cannot be
# reached the tools carry their own build (vendor/ngspice/ngspice-VER-linux-ARCH.tar.gz,
# made by cloud/build-ngspice.sh: no X, no readline, libgcc and libstdc++ static, so it
# wants nothing but glibc). Nothing is downloaded here.
NG=$HW/ngspice
ng_version() {  # ngspice-42, out of the banner --version prints (its first line is stars)
  "$1" --version 2>/dev/null | sed -n 's/^\*\* \(ngspice-[0-9][0-9.]*\).*/\1/p' | head -1
}
step_ngspice() {
  local v tgz arch
  v=$(command -v ngspice 2>/dev/null); [ "$v" = "$HW/bin/ngspice" ] && v=""   # ours, not apt's
  if [ -n "$v" ]; then
    rm -f "$HW/bin/ngspice"                      # apt's wins: the shim would shadow it
    note "apt's $(ng_version "$v") ($v)"; return 0
  fi
  arch=$(uname -m)
  tgz=$(ls "$TOOLS"/vendor/ngspice/ngspice-*-linux-"$arch".tar.gz 2>/dev/null | head -1)
  [ -n "$tgz" ] || { note "no ngspice: apt has none here and the tools carry no build for $arch"; return 3; }
  if [ ! -x "$NG/bin/ngspice" ] || [ "$(cat "$NG/.gs-archive" 2>/dev/null)" != "$(basename "$tgz")" ]; then
    rm -rf "${NG:?}.part"; mkdir -p "$NG.part"
    tar -xzf "$tgz" -C "$NG.part" || { note "$tgz did not unpack"; return 1; }
    rm -rf "${NG:?}"; mv "$NG.part" "$NG"
    basename "$tgz" > "$NG/.gs-archive"
  fi
  # the shim: ngspice reads these two to find its spinit and scripts, so the tree runs
  # from wherever it was unpacked
  printf '#!/bin/sh\nSPICE_LIB_DIR=%s/share/ngspice\nSPICE_SCRIPTS=$SPICE_LIB_DIR/scripts\nexport SPICE_LIB_DIR SPICE_SCRIPTS\nexec %s/bin/ngspice "$@"\n' "$NG" "$NG" > "$HW/bin/ngspice"
  chmod +x "$HW/bin/ngspice"
  "$HW/bin/ngspice" --version > /dev/null 2>&1 || { note "the build in $(basename "$tgz") does not run here"; return 1; }
  note "the build the tools carry: $(ng_version "$HW/bin/ngspice"), unpacked at $NG"
}

# ---------------------------------------------------------------- venv
# gmsh is not here and is not installed by default: it is GPL-2.0-or-later, the tools are
# Apache-2.0, and `pcb outline ASSY.step` imports it into pcb's own process, so an image
# that carries both is a combined work under the GPL when it is handed on. Only `pcb
# outline` on a STEP file wants it, and it refuses in one line without it. --gmsh (or
# HW_GMSH=1) adds it, knowingly: the image then ships under the GPL.
PY_PKGS="numpy scipy shapely Pillow openpyxl mcp>=1.2 pytest requests pydantic boto3 click python-dotenv"
[ "${HW_GMSH:-0}" = 1 ] && PY_PKGS="$PY_PKGS gmsh"
V=$HW/venv
pip_into() {  # PYTHON PKGS...
  local py=$1; shift
  if command -v uv > /dev/null; then uv pip install -q --python "$py" "$@"; else "$py" -m pip install -q "$@"; fi
}
step_venv() {
  local stamp="$PY_PKGS $(python3 -V 2>&1)"
  if [ -x "$V/bin/python" ] && [ "$(cat "$V/.gs-stamp" 2>/dev/null)" = "$stamp" ]; then note "ready ($("$V/bin/python" -V))"; return 0; fi
  if up pypi.org; then
    rm -rf "${V:?}"
    if command -v uv > /dev/null; then uv venv -q --python "$(command -v python3)" "$V"; else python3 -m venv "$V"; fi || return 1
    pip_into "$V/bin/python" $PY_PKGS || { note "pip failed"; return 1; }
    echo "$stamp" > "$V/.gs-stamp"
    note "$("$V/bin/python" -V), $(echo $PY_PKGS | wc -w) packages from PyPI"
  else
    # No PyPI: the system's site-packages. The venv is made once and kept, so what a
    # --geos run compiled into it is still there on the runs after it.
    [ -x "$V/bin/python" ] || python3 -m venv --system-site-packages "$V" || return 1
    local m miss=""
    for m in numpy scipy shapely PIL openpyxl mcp requests pydantic click; do "$V/bin/python" -c "import $m" 2>/dev/null || miss="$miss $m"; done
    [ -n "$miss" ] || echo "$stamp" > "$V/.gs-stamp"
    note "no PyPI: system site-packages; missing:${miss:- nothing}"
    [ -z "$miss" ] || return 1
  fi
}
# The repos join the venv by path (a .pth), and the console scripts are written here: nothing
# points into a clone's own files, so a re-clone in the same place keeps working.
venv_join() {
  [ -x "$V/bin/python" ] || return 0
  # lcsc2kicad is tools' own (packages/lcsc2kicad), with the part record sch reads.
  local site
  site=$("$V/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  { printf '%s\n' "$HOME/tools/pcb" "$HOME/tools/sch" "$HOME/tools/sim" "$HOME/tools/lib" "$HOME/tools/packages/lcsc2kicad"; } > "$site/gs-tools.pth"
  local e eps="pcb=pcb.cli sch=sch.cli sim=sim.cli lcsc2kicad=lcsc2kicad.cli"
  for e in $eps; do
    printf '#!%s\nimport sys\nfrom %s import main\nsys.exit(main())\n' "$V/bin/python" "${e#*=}" > "$V/bin/${e%%=*}"
    chmod +x "$V/bin/${e%%=*}"
  done
  link "$V" "$HOME/tools/.venv"
}
step_geos() {  # the offline recipe: GEOS and shapely from source (cmake and ninja, a few minutes)
  "$V/bin/python" -c "import shapely" 2>/dev/null && { note "shapely already importable"; return 0; }
  mkdir -p "$HW/src" && cd "$HW/src" || return 1
  [ -d geos ] || git clone -q --depth 1 --branch 3.13.1 https://github.com/libgeos/geos.git || return 1
  [ -d cython ] || git clone -q --depth 1 --branch 3.1.6 https://github.com/cython/cython.git || return 1
  [ -d shapely ] || git clone -q --depth 1 --branch 2.1.1 https://github.com/shapely/shapely.git || return 1
  cmake -S geos -B geos/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DCMAKE_INSTALL_PREFIX=/usr/local > /dev/null || return 1
  nice ninja -C geos/build -j"$NPROC" install > /dev/null && { ldconfig 2>/dev/null || true; }
  (cd shapely && PYTHONPATH=$HW/src/cython GEOS_CONFIG=/usr/local/bin/geos-config "$V/bin/python" -m pip install -q --no-build-isolation --no-deps .) || return 1
  note "GEOS 3.13.1 and shapely 2.1.1 from source"
}

# ---------------------------------------------------------------- the KiCad fork (the Braid build)
KI=$HW/kicad-install
FORK_CLI=$KI/kicad-gs/kicad-cli
FORK_PY=$KI/kicad-gs/kicad-python
REL=${HW_KICAD_RELEASE:-$HW/kicad-release}
fork_sha() { sed -n 's/.*"sha": "\([0-9a-f]*\)".*/\1/p' "$1" 2>/dev/null | head -1; }
# A release laid down by hand (an image built offline, or a machine without the private repo's
# GitHub access): manifest.json, SHA256SUMS and the archive from `gh release download build-<sha12>`
fork_from_dir() {
  local d=$1 a="" f
  for f in $(python3 -c 'import json,sys; print(" ".join(json.load(open(sys.argv[1]))["archives"]))' "$d/manifest.json"); do
    case "$f" in *.zst) command -v zstd > /dev/null || continue ;; esac
    [ -f "$d/$f" ] && { a=$f; break; }
  done
  [ -n "$a" ] || { echo "no archive of $d/manifest.json's in $d (a .tar.zst needs zstd)"; return 1; }
  [ "$(awk -v f="$a" '$2==f || $2=="*"f {print $1}' "$d/SHA256SUMS")" = "$(sha256sum "$d/$a" | cut -d' ' -f1)" ] ||
    { echo "$a: checksum mismatch against $d/SHA256SUMS"; return 1; }
  rm -rf "${KI:?}/.new"; mkdir -p "$KI/.new"
  case "$a" in *.zst) zstd -dc "$d/$a" | tar -xf - -C "$KI/.new" ;; *) tar -xzf "$d/$a" -C "$KI/.new" ;; esac || return 1
  rm -rf "${KI:?}/kicad-gs"; mv "$KI/.new/kicad-gs" "$KI/kicad-gs"; rm -rf "${KI:?}/.new"
  cp "$d/manifest.json" "$KI/manifest.json"
  echo "installed $a from $d"
}
step_fork() {
  # ~/kicad's own install.sh, through setup-kicad (the tested commit from kicad-build). --no-source:
  # no release here means no KiCad, never the hours-long source build. The release for the pin
  # already installed is kept without asking GitHub (a second run offline); a release folder
  # ($HW_KICAD_RELEASE, default $HW/kicad-release) installs with no network and no ~/kicad.
  local pin; pin=$(awk '$1=="sha"{print $2}' "$TOOLS/kicad-build")
  local said='$(sed -n '"'"'s/.*"tag": "\(.*\)".*/\1/p'"'"' "$KI/manifest.json" | head -1) ($("$FORK_CLI" version | tail -1)), kipy in kicad-python'
  if [ "$(fork_sha "$KI/manifest.json")" = "$pin" ] && "$FORK_CLI" version > /dev/null 2>&1; then
    note "$(eval echo "\"$said\""), already installed for kicad-build's pin"; return 0
  fi
  if [ -f "$REL/manifest.json" ]; then
    [ "$(fork_sha "$REL/manifest.json")" = "$pin" ] || echo "$REL holds $(fork_sha "$REL/manifest.json"), not kicad-build's $pin: installing it anyway"
    fork_from_dir "$REL" && "$FORK_CLI" version > /dev/null && { note "$(eval echo "\"$said\""), from $REL"; return 0; }
  fi
  [ -f "$HOME/kicad/install.sh" ] || { note "no ~/kicad with install.sh (attach shieldyguy/kicad, then run bootstrap again)"; return 3; }
  KICAD_REPO_DIR=$HOME/kicad timeout "${HW_FORK_TIMEOUT:-280}" "$TOOLS/bin/setup-kicad" --no-apt --no-source --quick --dest "$KI" ||
    { note "install.sh failed or ran out of time (private release: gh auth or GH_TOKEN, or lay it in $REL)"; return 1; }
  note "$(eval echo "\"$said\"")"
}

# ---------------------------------------------------------------- astar (the house router)
step_astar() {  # shieldyguy/astar-router, found or cloned, and its own install.sh: astar into $HW/bin
  local a
  if ! a=$(find_repo astar-router); then
    repo astar-router "$HOME/astar-router" clone || { note "no astar-router on this machine and no clone: pcb astar has no router"; return 1; }
    a=$(find_repo astar-router) || return 1
  fi
  ( cd "$a" && bash ./install.sh --dest "$HW/bin" ) || { note "astar-router's install.sh failed ($a; it builds with cargo, else takes a release with gh)"; return 1; }
  note "astar $(git -C "$a" log -1 --format='%h %ad' --date=short 2>/dev/null || echo 'no git') in $HW/bin"
}

# ---------------------------------------------------------------- KiCad 10 (AppImage)
K10=$HW/kicad10
K10_TAG="10.0.7-2%402026-11-01_1793557860"
K10_FILE=KiCad-10.0.7-2-anylinux-x86_64.AppImage
step_kicad10() {
  [ -x "$K10/AppRun" ] && { note "KiCad 10 extracted at $K10"; return 0; }
  mkdir -p "$HW/dl" && cd "$HW/dl" || return 1
  local t0; t0=$(now)
  curl -fsSL --retry 2 -o "$K10_FILE" "https://github.com/pkgforge-dev/KiCad-AppImage/releases/download/$K10_TAG/$K10_FILE" || { note "download failed"; return 1; }
  chmod +x "$K10_FILE"
  echo "downloaded in $(awk -v a="$t0" -v b="$(now)" 'BEGIN{printf "%.0f", b-a}') s"
  rm -rf AppDir squashfs-root
  nice "./$K10_FILE" --appimage-extract > /dev/null || { note "extract failed"; return 1; }
  local root=squashfs-root; [ -d AppDir ] && root=AppDir
  rm -rf "${K10:?}"; mv "$root" "$K10"; rm -rf squashfs-root "$K10_FILE"
  note "KiCad 10.0.7 extracted at $K10"
}

# ---------------------------------------------------------------- kipy
KV=$HW/kipy-venv
KIPY_COMMIT=56285a2
step_kipy() {
  local repo sha auth=() P=$HW/kipy-src/proto C=$HW/kipy-src/kicad-python
  repo=$(awk '$1=="repo"{print $2}' "$TOOLS/kicad-build"); sha=$(awk '$1=="sha"{print $2}' "$TOOLS/kicad-build")
  if [ "$(cat "$KV/.gs-sha" 2>/dev/null)" = "$sha" ] && "$KV/bin/python" -c "import kipy.board" 2>/dev/null; then note "kipy ready for ${sha:0:12}"; return 0; fi
  up pypi.org || { note "no PyPI: skipped"; return 3; }
  [ -n "$TOKEN" ] && auth=(-H "Authorization: Bearer $TOKEN")
  curl -fsS -m 20 "${auth[@]}" "https://api.github.com/repos/$repo" -o /dev/null || { note "$repo not reachable (its api/proto builds kipy): attach it, run bootstrap again"; return 3; }
  rm -rf "${KV:?}" "${P:?}"; mkdir -p "$P"
  if command -v uv > /dev/null; then uv venv -q --python "$(command -v python3)" "$KV"; else python3 -m venv "$KV"; fi || return 1
  pip_into "$KV/bin/python" "protobuf>=5.29.6,<6" "pynng>=0.9,<0.10" "jsonschema>=4.23,<5" typing_extensions "zstandard>=0.25,<0.26" \
    "grpcio-tools>=1.66,<1.72" protoletariat || { note "pip failed"; return 1; }
  # the fork's api/proto at the pin, file by file through the REST API (the proxy's route)
  HW_AUTH="${TOKEN}" "$KV/bin/python" - "$repo" "$sha" "$P" <<'PY' || { echo "proto fetch failed"; exit 1; }
import json, os, sys, urllib.request
repo, sha, out = sys.argv[1:4]
tok = os.environ.get("HW_AUTH")
def get(url, raw=False):
    r = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json"})
    if tok: r.add_header("Authorization", "Bearer " + tok)
    return urllib.request.urlopen(r, timeout=30).read()
n = 0
def walk(path):
    global n
    for e in json.loads(get(f"https://api.github.com/repos/{repo}/contents/{path}?ref={sha}")):
        if e["type"] == "dir": walk(e["path"])
        elif e["name"].endswith(".proto"):
            dst = os.path.join(out, os.path.relpath(e["path"], "api/proto")); os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "wb").write(get(f"https://api.github.com/repos/{repo}/contents/{e['path']}?ref={sha}", raw=True)); n += 1
walk("api/proto")
print(f"{n} protos from {repo} at {sha[:12]}")
PY
  [ -d "$C/.git" ] || git clone -q --filter=blob:none https://gitlab.com/kicad/code/kicad-python.git "$C" || { note "kicad-python clone (gitlab.com) failed"; return 1; }
  git -C "$C" checkout -q -f "$KIPY_COMMIT" && git -C "$C" clean -qfdx kipy/proto || return 1
  local p
  for p in "$TOOLS"/vendor/kicad-patches/kipy-*.patch; do [ -f "$p" ] && git -C "$C" apply "$p" && echo "applied $(basename "$p")"; done
  find "$C/kipy/proto" -name '*_pb2.py*' -delete
  local src; src=$(cd "$P" && find . -name '*.proto' | sed 's#^\./##')
  (cd "$P" && "$KV/bin/python" -m grpc_tools.protoc --python_out="$C/kipy/proto" --proto_path=. --experimental_allow_proto3_optional \
     --include_imports --descriptor_set_out="$HW/kipy-src/protos.bin" $src) || { note "protoc failed"; return 1; }
  "$KV/bin/protol" --dont-create-package --in-place --exclude-google-imports --python-out "$C/kipy/proto" raw "$HW/kipy-src/protos.bin" || { note "protol failed"; return 1; }
  printf '# This file is automatically generated, do not modify it\nKICAD_API_VERSION = "%s"\n' "$sha" > "$C/kipy/kicad_api_version.py"
  local site; site=$("$KV/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
  rm -rf "${site:?}/kipy"; cp -r "$C/kipy" "$site/kipy"; find "$site/kipy" -name __pycache__ -prune -exec rm -rf {} +
  "$KV/bin/python" -c "import kipy.board, kipy.schematic" || { note "kipy import failed"; return 1; }
  echo "$sha" > "$KV/.gs-sha"
  note "kipy ($KIPY_COMMIT) on ${sha:0:12}'s protos: $(find "$site/kipy/proto" -name '*_pb2.py' | wc -l | tr -d ' ') modules"
}

# ---------------------------------------------------------------- env and shims
step_env() {
  venv_join
  [ -x "$FORK_CLI" ] && link "$KI" "$HOME/tools/vendor/kicad-install-linux"
  [ -x "$FORK_CLI" ] && "$TOOLS/bin/setup-kicad" --link-prefix --dest "$KI"   # /opt/kicad-gs: the 3D plugins a render draws parts with
  [ -x "$NG/bin/ngspice" ] && link "$NG" "$HOME/tools/vendor/ngspice-install"   # where sim looks without PATH
  [ -x "$KV/bin/python" ] && link "$KV" "$HOME/tools/vendor/kipy-venv"
  local b
  # The tools' own skills where a Claude Code session looks for them. robbie is the map of all this (the process, the
  # stage docs, which verb answers which question): a cloud session that never loads it works from --help alone and
  # misses what the docs would have told it (11/15: a night lost to a pin choice `sch pins --search` exists to make).
  mkdir -p "$HOME/.claude/skills"
  for b in "$TOOLS"/skills/*/; do [ -f "${b}SKILL.md" ] && link "${b%/}" "$HOME/.claude/skills/$(basename "$b")"; done
  if [ -x "$K10/AppRun" ]; then
    for b in kicad-cli kicad pcbnew eeschema; do
      printf '#!/bin/sh\nexport APPDIR=%s\nexec env ARGV0=%s %s/AppRun "$@"\n' "$K10" "$b" "$K10" > "$HW/bin/$b"
    done
    printf '#!/bin/sh\nexport APPDIR=%s\nexec env ARGV0=python3 %s/AppRun "$@"\n' "$K10" "$K10" > "$HW/bin/kicad10-python"
    ln -sf kicad10-python "$HW/bin/kicad-python"     # tools' old name for it; the fork's own kicad-python is ahead on PATH
  fi
  cat > "$HW/bin/sips" <<'EOF'
#!/bin/sh
# sips shim (macOS): the two forms the review packets use, by ImageMagick
case "$1" in
  -g) f="$3"; case "$2" in pixelWidth) v=$(identify -format %w "$f");; pixelHeight) v=$(identify -format %h "$f");; esac
      printf '%s\n  %s: %s\n' "$f" "$2" "$v";;
  -Z) m="$2"; f="$3"; o="$5"; [ -z "$o" ] && o="$f"; convert "$f" -resize "${m}x${m}>" "$o";;
  *) echo "sips shim: unsupported $*" >&2; exit 1;;
esac
EOF
  # schmcp is the repo's own (bin/schmcp, on PATH before $HW/bin): the copy this wrote until 12/28 goes
  rm -f "$HW/bin/schmcp"
  cp "$CLOUD/doctor" "$HW/bin/gs-doctor" 2>/dev/null || true
  chmod +x "$HW"/bin/*

  local S=$K10/usr/share/kicad; [ -d "$S" ] || S=$K10/share/kicad
  {
    echo "# written by ~/tools/cloud/bootstrap.sh; sourced by /etc/profile.d/gs-tools.sh and ~/.bashrc"
    echo "export HW=$HW"
    echo "case \":\$PATH:\" in *\":$HW/bin:\"*) ;; *) export PATH=\"\$HOME/tools/bin:$HW/bin:$V/bin:\$PATH\" ;; esac"
    echo "export TOOLS_VENV=$V"
    [ -x "$FORK_CLI" ] && { echo "export KICAD11_CLI=$FORK_CLI"; echo "case \":\$PATH:\" in *\":$KI/kicad-gs/path:\"*) ;; *) export PATH=\"$KI/kicad-gs/path:\$PATH\" ;; esac"; }
    # KICAD_CLI: the Braid build, the only KiCad here. With the optional KiCad 10 (--kicad10) and
    # the house format left at 10, 10.0's cli, so what a verb writes opens in a release KiCad 10.
    if [ -x "$K10/AppRun" ] && [ "${HW_KICAD_FORMAT:-10}" != braid ]; then echo "export KICAD_CLI=$HW/bin/kicad-cli"
    elif [ -x "$FORK_CLI" ]; then echo "export KICAD_CLI=$FORK_CLI"; fi
    if [ -x "$K10/AppRun" ]; then   # KiCad 10's pcbnew Python and stock libraries: snap and panel only
      echo "export KICAD_PYTHON=$HW/bin/kicad-python"
      [ -d "$S/footprints" ] && echo "export KICAD10_FOOTPRINT_DIR=$S/footprints"
      [ -d "$S/3dmodels" ] && { echo "export KICAD10_3DMODEL_DIR=$S/3dmodels"; echo "export KICAD_STOCK_3D=$S/3dmodels"; }
    fi
    [ -n "${HW_KICAD_FORMAT:-}" ] && echo "export HW_KICAD_FORMAT=$HW_KICAD_FORMAT"
    if [ -x "$FORK_PY" ]; then echo "export KIPY_PYTHON=$FORK_PY"
    elif [ -x "$KV/bin/python" ]; then echo "export KIPY_PYTHON=$KV/bin/python"; fi
    # the library: ~/parts when it is here, else the cloud-parts view the library step wrote.
    # $HW/library links to the same, one fixed path for the
    # environment's own variables, which reach processes that never read this file
    if [ -d "$HOME/parts" ]; then link "$HOME/parts" "$HW/library" > /dev/null
    elif [ -f "$VIEW/import.json" ]; then link "$VIEW" "$HW/library" > /dev/null; fi
    if [ -d "$HOME/parts" ] || [ ! -f "$VIEW/import.json" ]; then
      echo "export PARTS_REPO=\$HOME/parts"
      echo "export PARTS_LIB=\$HOME/parts/kicad"
    else
      echo "export PARTS_REPO=$VIEW"
      echo "export SCH_NO_FETCH=1"
      echo "export PARTS_LIB=$VIEW/kicad"
    fi
    [ -f "$CP/selection.csv" ] && echo "export CLOUD_PARTS=\$HOME/cloud-parts"
    [ -d "$CD/datasheets" ] && echo "export CLOUD_DATASHEETS=\$HOME/cloud-datasheets"
    [ -f "$CS/index.csv" ] && echo "export CLOUD_SPICE=\$HOME/cloud-spice"   # sim reads a part's model from it
    # the shim, written only where apt has no ngspice: sim then needs no PATH
    [ -x "$HW/bin/ngspice" ] && echo "export NGSPICE=$HW/bin/ngspice"
    echo "export LCSC_PART=$V/bin/lcsc-part LCSC2KICAD=$V/bin/lcsc2kicad"
  } > "$HW/env.sh"
  if [ $ROOT = 1 ]; then printf '. %s\n' "$HW/env.sh" > /etc/profile.d/gs-tools.sh; fi
  # ~/.bashrc: first line, ahead of its non-interactive return
  touch "$HOME/.bashrc"
  if ! grep -qF "$HW/env.sh" "$HOME/.bashrc"; then
    { printf '[ -f %s ] && . %s\n' "$HW/env.sh" "$HW/env.sh"; cat "$HOME/.bashrc"; } > "$HOME/.bashrc.gs" && mv "$HOME/.bashrc.gs" "$HOME/.bashrc"
  fi
  if [ -x "$FORK_CLI" ] && { [ -d "$HOME/parts/kicad" ] || [ -d "$VIEW/kicad" ]; }; then
    # KiCad writes kicad_common.json on first invocation (including doctor's `kicad-cli version`)
    # without PARTS_LIB; seed and register PARTS_LIB here so doctor, sch status, and pcb fab pass.
    "$FORK_CLI" version >/dev/null 2>&1 || true
    ( . "$HW/env.sh" && "$TOOLS/bin/parts" library register --gs-lib ) || true
  fi
  note "$HW/env.sh, sourced by $([ $ROOT = 1 ] && echo '/etc/profile.d/gs-tools.sh and ')~/.bashrc"
}

# ---------------------------------------------------------------- run
if [ "$(uname -s)" != Linux ] && [ -z "${HW_ANY_OS:-}" ]; then say "this is for the cloud's Linux machine; on $(uname -s) see bin/setup-kicad"; exit 0; fi
T0=$(now)
say "HW=$HW, as $(id -un), $NPROC cores; logs in $LOG"
net
say "network: $(awk '{printf "%s%s ", $1, ($2=="000"?" (no)":"")}' "$STATE/net")"
want repos && run repos step_repos
pids=()
# the fork's install reads ~/kicad, so it follows the clone step; a release folder ($REL) unpacks
# its .tar.zst with apt's zstd, so it waits for apt
LATE=0; [ -f "$REL/manifest.json" ] && LATE=1
if want repos; then { run clone step_clone; [ $LATE = 0 ] && want fork && run fork step_fork; } & pids+=($!)
elif want fork && [ $LATE = 0 ]; then { run fork step_fork; } & pids+=($!); fi
want apt && { run apt step_apt & pids+=($!); }
want venv && { run venv step_venv & pids+=($!); }
want astar && { run astar step_astar & pids+=($!); }
{ [ "$K10ON" = 1 ] || asked kicad10; } && { run kicad10 step_kicad10 & pids+=($!); }
asked kipy && { run kipy step_kipy & pids+=($!); }
for p in "${pids[@]}"; do wait "$p"; done
[ $LATE = 1 ] && want fork && run fork step_fork
[ $GEOS = 1 ] && run geos step_geos
want ngspice && run ngspice step_ngspice      # after apt: an apt ngspice is the one to use
want library && run library step_library      # after the clone (cloud-parts) and the venv (sch's python)
run env step_env

TOTAL=$(awk -v a="$T0" -v b="$(now)" 'BEGIN{printf "%.0f", b-a}')
echo "$TOTAL" > "$STATE/total"
say "steps (seconds, slowest first):"
for s in repos clone apt venv fork astar kicad10 kipy geos ngspice library env; do [ -f "$STATE/$s" ] && want "${s/clone/repos}" && printf '%s %s\n' "$s" "$(cat "$STATE/$s")"; done |
  sort -k3,3nr | awk '{printf "  %-8s %-4s %4ss  ", $1, $2, $3; $1=$2=$3=""; sub(/^ +/, ""); print}'
say "total ${TOTAL} s. Shells pick up $HW/env.sh; this one: . $HW/env.sh"
"$CLOUD/doctor" || true
exit 0
