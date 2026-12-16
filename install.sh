#!/bin/sh
# Installs or updates Neon Ash on Android (Termux), Linux and macOS, then starts it:
#
#   curl -fsSL https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.sh | sh
#
# Gets Python if it is missing, puts the game into ~/neon-ash and creates the command "neon-ash".
# Your save is in ~/neon-ash-save, this script never touches it.
set -eu

SOURCE=${NEON_ASH_SOURCE:-https://github.com/dtrail/Neon-Ash/archive/refs/heads/main.tar.gz}
DIR=${NEON_ASH_DIR:-$HOME/neon-ash}

say() { printf '%s\n' "$*"; }
die() { say "$*" >&2; exit 1; }

python_ok() { python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; }

as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif command -v sudo >/dev/null; then sudo "$@"
    else die "Python 3.9 or newer is missing. Please install it, then start this again."
    fi
}

get_python() {
    say "Installing Python ..."
    if [ -n "${TERMUX_VERSION:-}" ]; then pkg install -y python
    elif command -v apt-get >/dev/null; then as_root apt-get update -q; as_root apt-get install -y python3 python3-venv
    elif command -v dnf >/dev/null; then as_root dnf install -y python3
    elif command -v pacman >/dev/null; then as_root pacman -Sy --noconfirm python
    elif command -v zypper >/dev/null; then as_root zypper --non-interactive install python3
    elif command -v apk >/dev/null; then as_root apk add python3
    elif command -v brew >/dev/null; then brew install python
    elif [ "$(uname)" = Darwin ]; then die "Python is missing. Install it from https://www.python.org/downloads/ and start this again."
    else die "Python 3.9 or newer is missing. Please install it, then start this again."
    fi
}

fetch() {
    if command -v curl >/dev/null; then curl -fsSL "$1" -o "$2"; else wget -qO "$2" "$1"; fi
}

main() {
    python_ok || get_python </dev/null  # the rest of this script may be waiting on stdin
    python_ok || die "Python 3.9 or newer is needed, this is $(python3 --version 2>&1)."

    if [ -e "$DIR/.git" ]; then
        say "$DIR is a git folder: updating it with git."
        git -C "$DIR" pull --ff-only
    else
        [ ! -e "$DIR" ] || [ -f "$DIR/start.py" ] || die "$DIR exists and is not Neon Ash. Choose another folder: NEON_ASH_DIR=~/games/neon-ash"
        say "Downloading Neon Ash ..."
        rm -rf "$DIR.new"
        mkdir -p "$DIR.new"
        fetch "$SOURCE" "$DIR.new/game.tar.gz" || die "The download failed: $SOURCE"
        tar -xzf "$DIR.new/game.tar.gz" -C "$DIR.new" --strip-components=1
        rm "$DIR.new/game.tar.gz"
        [ -f "$DIR.new/start.py" ] || die "The download is incomplete, nothing was changed."
        if [ -e "$DIR" ]; then  # the version before stays in neon-ash.old
            python3 "$DIR/start.py" --stop >/dev/null 2>&1 && sleep 1 || true
            rm -rf "$DIR.old"
            mv "$DIR" "$DIR.old"
        fi
        mv "$DIR.new" "$DIR"
    fi

    bin=${PREFIX:-}/bin
    [ -n "${TERMUX_VERSION:-}" ] || bin=$HOME/.local/bin
    mkdir -p "$bin"
    printf '#!/bin/sh\nexec python3 "%s/start.py" "$@"\n' "$DIR" >"$bin/neon-ash"
    chmod +x "$bin/neon-ash"
    say ""
    case ":$PATH:" in
        *":$bin:"*) say "Ready. Start it any time with: neon-ash" ;;
        *) say "Ready. Start it any time with: $bin/neon-ash" ;;
    esac
    [ -n "${NEON_ASH_NO_START:-}" ] || exec python3 "$DIR/start.py"
}

main
