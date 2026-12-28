#!/bin/bash
# Install Kdenlive 26.12.0 (with its own MLT and FFmpeg) on the Sprite from the official AppImage.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
A=/opt/sagit/kdenlive
URL=https://download.kde.org/stable/kdenlive/26.12/linux/kdenlive-26.12.0-x86_64.AppImage
SUM=a0efae4698e10fff8dbbeba62c233ef0a401274ead6f66d09a205a014d32ae94
if [ "$(id -u)" = 0 ]; then S=; else S=sudo; fi
$S mkdir -p /opt/sagit; $S chown "$(id -u)" /opt/sagit; cd /opt/sagit
if [ ! -d "$A" ]; then
  curl -fsSL --retry 5 --retry-all-errors -o k.AppImage "$URL"
  echo "$SUM  k.AppImage" | sha256sum -c -
  chmod +x k.AppImage; ./k.AppImage --appimage-extract >/dev/null; mv squashfs-root "$A"; rm k.AppImage
fi
$S apt-get update -qq; $S apt-get install -y -qq --no-install-recommends libopengl0 libegl1 libgl1 dbus python3-numpy gcc libc6-dev >/dev/null
gcc -shared -fPIC -w -o /opt/sagit/messages.so "$HERE/messages.c"
mkdir -p bin home run; chmod 700 run
# These programs open files that may be damaged or hostile. They get no network, no way to gain rights, no access to the
# Sprite's own control socket and a limit on file size.
cat > bin/contained <<'X'
#!/bin/bash
exec unshare --map-root-user --mount --net -- /bin/sh -c 'mount -t tmpfs none /.sprite && exec unshare --user --map-user=1000 --map-group=1000 -- \
  setpriv --no-new-privs prlimit --fsize=4294967296 -- "$@"' sh "$@"
X
chmod +x bin/contained
for t in kdenlive melt ffmpeg ffprobe; do cat > bin/$t <<X
#!/bin/bash
[ -n "\${SAGIT_CONTAINED:-}" ] || SAGIT_CONTAINED=1 exec /opt/sagit/bin/contained "\$0" "\$@"
export LD_LIBRARY_PATH=$A/usr/lib QT_PLUGIN_PATH=$A/usr/plugins QT_QPA_PLATFORM=offscreen XDG_DATA_DIRS=$A/usr/share:/usr/share
export MLT_REPOSITORY=$A/usr/lib/mlt-7/ MLT_DATA=$A/usr/share/mlt-7/ MLT_PROFILES_PATH=$A/usr/share/mlt-7/profiles/
export MLT_PRESETS_PATH=$A/usr/share/mlt-7/presets/ MLT_ROOT_DIR=$A/usr/ MLT_APPDIR=$A/usr/ FREI0R_PATH=$A/usr/lib/frei0r-1
export PACKAGE_TYPE=appimage PATH=$A/usr/bin:\$PATH HOME=/opt/sagit/home XDG_RUNTIME_DIR=/opt/sagit/run
[ -n "\${SAGIT_MESSAGES:-}" ] && export LD_PRELOAD=/opt/sagit/messages.so
exec $A/usr/bin/$t "\$@"
X
chmod +x bin/$t; done
cat > env.sh <<X
export SAGIT_KDENLIVE="dbus-run-session|--|/opt/sagit/bin/kdenlive" SAGIT_MELT=/opt/sagit/bin/melt
export SAGIT_PROFILES="$A/usr/share/mlt-7/profiles$([ -d $A/usr/share/kdenlive/profiles ] && echo "|$A/usr/share/kdenlive/profiles")"
export SAGIT_PYTHON=/usr/bin/python3 PATH=/opt/sagit/bin:\$PATH PYTHONDONTWRITEBYTECODE=1
X
bin/kdenlive --version; bin/melt --version 2>&1 | head -1; bin/ffmpeg -version | head -1; /usr/bin/python3 -c "import numpy; print('numpy', numpy.__version__)"
