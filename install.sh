#!/usr/bin/env bash
# Install only the application files. Never import a checkout's local state.
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ $EUID == 0 ]]; then
    echo "Run as the desktop user. Only the optional package installation uses sudo." >&2
    exit 1
fi
case "${1:-}" in
    "") packages=(python3-gi python3-pil python3-pyqt6 gir1.2-gtk-4.0
        gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire
        gstreamer1.0-plugins-base gstreamer1.0-plugins-good xdg-desktop-portal
        xdg-desktop-portal-gnome xwayland tesseract-ocr fonts-dejavu-core
        fonts-urw-base35 libglib2.0-bin desktop-file-utils)
        missing=()
        for pkg in "${packages[@]}"; do
            if ! dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'ok installed'; then
                missing+=("$pkg")
            fi
        done
        if (( ${#missing[@]} )); then
            echo "Installing missing distribution packages with apt."
            sudo apt-get install "${missing[@]}"
        fi ;;
    --no-deps) ;;
    *) echo "Usage: ./install.sh [--no-deps]" >&2; exit 2 ;;
esac
umask 077
base="$HOME/.local/share/opensky-wayland"
bin="$HOME/.local/bin"
apps="$HOME/.local/share/applications"
config="$HOME/.config/opensky-wayland"
mkdir -p "$base" "$bin" "$apps" "$config"
for name in actions agent bridge targeting desktop ink memory models monitors overlay opensky voice workspace private_exec private_launch private_settings private_view private_worker preferences preferences_ui pixel_grid telegram_panel telegram_desktop; do
    install -m 600 "app/$name.py" "$base/$name.py"
done
install -m 600 app/{rc.xml,icon.svg,style.css,models.example.json} skills/opensky-wayland/SKILL.md "$base/"
if [[ ! -e "$config/models.json" ]]; then
    install -m 600 app/models.example.json "$config/models.json"
fi
for name in opensky agent telegram_panel; do
    filename=opensky-wayland
    if [[ "$name" == agent ]]; then filename=opensky-wayland-agent; fi
    if [[ "$name" == telegram_panel ]]; then filename=opensky-wayland-telegram; fi
    cat > "$bin/$filename" <<END
#!/bin/sh
exec /usr/bin/python3 -EsB "\$HOME/.local/share/opensky-wayland/$name.py" "\$@"
END
    chmod 700 "$bin/$filename"
done
file="$apps/io.github.DRawson5570.OpenSkyWayland.desktop"
cat > "$file" <<END
[Desktop Entry]
Type=Application
Name=OpenSky Wayland
Comment=Work with a vision model on the GNOME desktop
Exec="$bin/opensky-wayland"
Icon=$base/icon.svg
Categories=Utility;GTK;
Terminal=false
Actions=NewWindow;Stop;

[Desktop Action NewWindow]
Name=New controller
Exec="$bin/opensky-wayland" --new

[Desktop Action Stop]
Name=Stop desktop control
Exec=/usr/bin/gapplication action io.github.DRawson5570.OpenSkyWayland stop
END
desktop-file-validate "$file"
telegram="$apps/io.github.DRawson5570.OpenSkyWayland.Hermes.desktop"
cat > "$telegram" <<END
[Desktop Entry]
Type=Application
Name=OpenSky Telegram
Comment=Supervise a private desktop for a Hermes Telegram conversation
Exec="$bin/opensky-wayland-telegram"
Icon=$base/icon.svg
Terminal=false
Categories=Utility;GTK;
Keywords=Hermes;Telegram;OpenSky;
END
desktop-file-validate "$telegram"
printf 'Installed %s\nConfigure %s and launch OpenSky Wayland from the application menu.\n' "$bin/opensky-wayland" "$config/models.json"
