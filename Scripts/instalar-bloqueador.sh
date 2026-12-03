#!/bin/bash
# Compila el helper Bloqueador (bloqueo de Apple Music) dentro de la app y la vuelve a firmar (ad-hoc).
# Uso: Scripts/instalar-bloqueador.sh "/Applications/🌌 Videoteca Original.app"
set -euo pipefail
APP="${1:-/Applications/🌌 Videoteca Original.app}"
SRC="$(cd "$(dirname "$0")/.." && pwd)/Bloqueador"
H="$APP/Contents/Resources/Bloqueador.app"
rm -rf "$H"; mkdir -p "$H/Contents/MacOS"
cp "$SRC/Info.plist" "$H/Contents/Info.plist"
swiftc -O -o "$H/Contents/MacOS/Bloqueador" "$SRC/main.swift"
codesign --force --sign - "$H"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP" && echo "OK: $H"
