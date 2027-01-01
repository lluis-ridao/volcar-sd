#!/bin/sh
# Prueba el paquete ya instalado: copia una carpeta de ejemplo, comprueba el resultado y abre la ventana.
set -eu
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
mkdir -p "$t/tarjeta/DCIM/100TEST" "$t/disco/Tarjetas-SD"
python3 - "$t/tarjeta/DCIM/100TEST" <<'FIN'
import sys
# Un JPEG vacío basta: solo importa la fecha
j = bytes.fromhex("ffd8ffda0008010100003f00ffd9")
for n in ("UNO.JPG", "DOS.JPG"):
    open(f"{sys.argv[1]}/{n}", "wb").write(j + n.encode())
open(f"{sys.argv[1]}/notas.txt", "w").write("hola")
FIN
exiftool -q -overwrite_original -DateTimeOriginal="2026:01:31 10:00:00" "$t/tarjeta/DCIM/100TEST/UNO.JPG"
exiftool -q -overwrite_original -DateTimeOriginal="2026:02:01 10:00:00" "$t/tarjeta/DCIM/100TEST/DOS.JPG"
antes=$(cd "$t/tarjeta" && find . -type f -exec sha256sum {} + | sort)

copia() { SD_GUI=0 SD_BASE="$t/disco/Tarjetas-SD" /usr/share/volcar-sd/volcar-sd.py "$t/tarjeta"; }
copia; copia
f="$t/disco/Fotos-ordenadas"
cmp "$t/tarjeta/DCIM/100TEST/UNO.JPG" "$f/2026/2026-01/2026-01-31/UNO.JPG"
cmp "$t/tarjeta/DCIM/100TEST/DOS.JPG" "$f/2026/2026-02/2026-02-01/DOS.JPG"
test "$(find "$f" -type f | wc -l)" = 2
grep -q "^COMPLETA" "$t"/disco/Tarjetas-SD/SD-01_*/ESTADO.txt
test "$antes" = "$(cd "$t/tarjeta" && find . -type f -exec sha256sum {} + | sort)"
echo "Copia: bien"

# La ventana tiene que seguir abierta a los 8 segundos (timeout la cierra y devuelve 124)
r=0
HOME="$t" XDG_CONFIG_HOME="$t/config" GSK_RENDERER=cairo LIBGL_ALWAYS_SOFTWARE=1 \
  dbus-run-session -- xvfb-run -a timeout 8 volcar-sd > "$t/ventana.log" 2>&1 || r=$?
cat "$t/ventana.log"
test "$r" = 124
if grep -q Traceback "$t/ventana.log"; then exit 1; fi
echo "Ventana: bien"
