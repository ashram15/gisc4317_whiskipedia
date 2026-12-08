#!/usr/bin/env bash
# (Re)install the double-click launcher for this app folder.
# Run it again after moving/renaming the folder so shortcuts keep working.
set -eu
APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
ENTRY="$APP_DIR/Whiskipedia.desktop"

cat > "$ENTRY" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=GISC Whiskipedia
GenericName=Recipe Cookbook
Comment=Launch the GISC 4317 Whiskipedia cookbook app
Exec=$APP_DIR/launch-whiskipedia.sh
Path=$APP_DIR
Icon=$APP_DIR/whiskipedia.svg
Terminal=false
Categories=Education;
Keywords=whiskipedia;recipes;cookbook;gisc;
StartupNotify=true
DESKTOP

chmod +x "$ENTRY" "$APP_DIR/launch-whiskipedia.sh"
mkdir -p "$HOME/.local/share/applications"
cp "$ENTRY" "$HOME/Desktop/Whiskipedia.desktop"
cp "$ENTRY" "$HOME/.local/share/applications/whiskipedia.desktop"
chmod +x "$HOME/Desktop/Whiskipedia.desktop" "$HOME/.local/share/applications/whiskipedia.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$HOME/.local/share/applications" || true
echo "Launcher installed for: $APP_DIR"
echo "  desktop icon : $HOME/Desktop/Whiskipedia.desktop"
echo "  app menu     : $HOME/.local/share/applications/whiskipedia.desktop"
