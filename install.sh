#!/bin/sh
# Installs or updates Neon Ash on Android (Termux), Linux and macOS, then starts it:
#
#   curl -fsSL https://raw.githubusercontent.com/dtrail/Neon-Ash/main/install.sh | sh
#
# Gets Python if it is missing, puts the game into ~/neon-ash and creates the command "neon-ash". With a desktop there is an icon too.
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

in_path() { case ":$PATH:" in *":$1:"*) return 0 ;; esac; return 1; }

# Where the command goes: a folder the shell looks into, so that "neon-ash" works from everywhere.
command_folder() {
    if [ -n "${NEON_ASH_BIN:-}" ]; then echo "$NEON_ASH_BIN"; return; fi
    if [ -n "${TERMUX_VERSION:-}" ] && [ -n "${PREFIX:-}" ]; then echo "$PREFIX/bin"; return; fi
    if [ "$(id -u)" = 0 ]; then echo /usr/local/bin; return; fi  # /usr/bin belongs to the package manager
    for d in "$HOME/.local/bin" /opt/homebrew/bin /usr/local/bin; do
        if in_path "$d" && { [ "$d" = "$HOME/.local/bin" ] || [ -w "$d" ]; }; then echo "$d"; return; fi
    done
    echo "$HOME/.local/bin"
}

# One click: an icon where there is a desktop. $1 = the command. Without an icon the game works all the same.
icons() {
    [ -z "${TERMUX_VERSION:-}" ] || return 0
    if [ "$(uname)" = Darwin ]; then
        [ -d "$HOME/Desktop" ] || return 0
        icon="$HOME/Desktop/Neon Ash.command"
        printf '#!/bin/sh\nexec "%s" --background\n' "$1" >"$icon" && chmod +x "$icon" && say "Icon on the desktop: Neon Ash"
        return 0
    fi
    desk=$(xdg-user-dir DESKTOP 2>/dev/null) || desk=
    [ -n "$desk" ] || desk=$HOME/Desktop
    [ "$desk" != "$HOME" ] && [ "$desk" != "$HOME/" ] || desk=  # no desktop folder: xdg-user-dir names the home folder
    [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || { [ -n "$desk" ] && [ -d "$desk" ]; } || return 0  # no desktop here
    menu=${XDG_DATA_HOME:-$HOME/.local/share}/applications
    mkdir -p "$menu"
    printf '[Desktop Entry]\nType=Application\nName=Neon Ash\nComment=Text RPG in your browser\nExec="%s" --background\nIcon=applications-games\nTerminal=false\nCategories=Game;RolePlaying;\n' "$1" >"$menu/neon-ash.desktop"
    say "In the app menu: Neon Ash"
    if [ -n "$desk" ] && [ -d "$desk" ]; then
        cp "$menu/neon-ash.desktop" "$desk/neon-ash.desktop" && chmod +x "$desk/neon-ash.desktop"
        gio set "$desk/neon-ash.desktop" metadata::trusted true >/dev/null 2>&1 || true  # GNOME asks otherwise
        say "Icon on the desktop: Neon Ash"
    fi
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
        # which version this is, for "neon-ash update"
        python3 -c 'import sys, tarfile; t = tarfile.open(sys.argv[1]); t.next(); print(t.pax_headers.get("comment", ""))' "$DIR.new/game.tar.gz" >"$DIR.new/.version" 2>/dev/null || true
        rm "$DIR.new/game.tar.gz"
        [ -f "$DIR.new/start.py" ] || die "The download is incomplete, nothing was changed."
        if [ -e "$DIR" ]; then  # the version before stays in neon-ash.old
            python3 "$DIR/start.py" --stop >/dev/null 2>&1 && sleep 1 || true
            rm -rf "$DIR.old"
            mv "$DIR" "$DIR.old"
        fi
        mv "$DIR.new" "$DIR"
    fi

    bin=$(command_folder)
    mkdir -p "$bin"
    printf '#!/bin/sh\nexec python3 "%s/start.py" "$@"\n' "$DIR" >"$bin/neon-ash"
    chmod +x "$bin/neon-ash"
    say ""
    icons "$bin/neon-ash" || say "No icon could be created, the command works without it."
    if in_path "$bin"; then say "Ready. Start it any time with: neon-ash"; say "Get a newer version with: neon-ash update"
    else say "Ready. Start it any time with: $bin/neon-ash"
    fi
    [ -n "${NEON_ASH_NO_START:-}" ] || exec python3 "$DIR/start.py"
}

main
