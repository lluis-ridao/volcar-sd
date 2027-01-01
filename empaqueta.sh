#!/bin/sh
# Copyright (C) 2026 lluis-ridao
# SPDX-License-Identifier: GPL-3.0-or-later
# Crea el paquete .deb para Ubuntu y Debian. Uso: ./empaqueta.sh 1.0.0
set -eu
version=${1:?Falta la versión, por ejemplo: ./empaqueta.sh 1.0.0}
cd "$(dirname "$0")"
umask 022
p=$(mktemp -d)
trap 'rm -rf "$p"' EXIT
chmod 755 "$p"

install -Dm644 ventana.py "$p/usr/share/volcar-sd/ventana.py"
install -Dm755 volcar-sd.py "$p/usr/share/volcar-sd/volcar-sd.py"
install -Dm644 README.md "$p/usr/share/doc/volcar-sd/README.md"

install -d "$p/usr/bin" "$p/usr/share/applications" "$p/DEBIAN"
cat > "$p/usr/bin/volcar-sd" <<'FIN'
#!/bin/sh
exec /usr/bin/python3 /usr/share/volcar-sd/ventana.py "$@"
FIN
chmod 755 "$p/usr/bin/volcar-sd"

# El nombre coincide con el identificador de la aplicación, para que GNOME le ponga su icono
sed 's|^Exec=.*|Exec=volcar-sd|' volcar-sd.desktop > "$p/usr/share/applications/local.volcarsd.VolcarSD.desktop"

cat > "$p/usr/share/doc/volcar-sd/copyright" <<'FIN'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: volcar-sd
Source: https://github.com/lluis-ridao/volcar-sd

Files: *
Copyright: 2026 lluis-ridao
License: GPL-3.0-or-later
 Puedes usarlo, cambiarlo y compartirlo según la GPL, versión 3 o posterior.
 Se ofrece sin ninguna garantía.
 El texto completo está en /usr/share/common-licenses/GPL-3.
FIN

cat > "$p/DEBIAN/control" <<FIN
Package: volcar-sd
Version: $version
Section: graphics
Priority: optional
Architecture: all
Installed-Size: $(du -sk "$p/usr" | cut -f1)
Depends: python3 (>= 3.8), python3-gi, gir1.2-gtk-4.0 (>= 4.12), gir1.2-adw-1 (>= 1.4), libimage-exiftool-perl, zenity
Recommends: udisks2
Maintainer: Lluís Ridao <hola@lluisridao.com>
Homepage: https://github.com/lluis-ridao/volcar-sd
Description: Copia tarjetas SD de cámara y ordena las fotos por fecha
 Copia cada foto a su carpeta de año, mes y día, y comprueba la copia
 releyéndola del disco. Nunca escribe en la tarjeta ni borra nada de ella.
FIN

dpkg-deb --root-owner-group --build "$p" "volcar-sd_${version}_all.deb"
