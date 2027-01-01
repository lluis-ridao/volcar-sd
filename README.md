# Volcar tarjeta SD

Programa para Linux (GNOME) que copia tarjetas de cámara a un disco, comprueba la copia y ordena las fotos por año, mes y día.

<p align="center">
  <img src="imagenes/ventana.png" width="380" alt="Ventana con una tarjeta detectada y el botón Copiar">
  <img src="imagenes/copiando.png" width="380" alt="La misma ventana durante una copia, con la barra de progreso">
</p>

<p align="center"><em>Capturas con datos de ejemplo.</em></p>

- **Nunca escribe en la tarjeta ni borra nada de ella.**
- Copia cada foto directamente a su carpeta de año, mes y día. Un solo archivo, sin enlaces ni duplicados.
- Comprueba cada archivo releyéndolo del disco (SHA-256).
- Si se corta, al repetir sigue donde estaba.
- Ordena por la fecha que grabó la cámara o, si falta, por la del archivo.
- Si dos fotos distintas del mismo día se llaman igual, conserva las dos.

## Cómo quedan las carpetas

```
Fotos-ordenadas/2026/2026-01/2026-01-31/DSCF0001.RAF    las fotos y los vídeos
Tarjetas-SD/SD-01_2026-01-31_128GB/                     el registro de cada tarjeta
Tarjetas-SD/SD-01_2026-01-31_128GB/otros/               lo que no son fotos ni vídeos
```

El registro guarda qué había en la tarjeta, dónde está cada archivo y su huella; sirve para seguir donde estaba.
Si vuelves a copiar una tarjeta, las fotos que hayas editado no se tocan, pero las que hayas borrado o movido se copian otra vez.

Una carpeta por mes, con una por día dentro:

![Carpetas por mes dentro de 2026](imagenes/meses.png)

Y en cada día, sus fotos:

![Fotos RAF de un mismo día](imagenes/fotos.png)

## Instalar

En Ubuntu 24.04 o posterior y en Debian 13, descarga el `.deb` de la [última versión](https://github.com/lluis-ridao/volcar-sd/releases/latest)
y ábrelo con el instalador de programas, o instálalo desde la terminal:

```bash
sudo apt install ./volcar-sd_*_all.deb
```

Aparece en tus aplicaciones como «Volcar tarjeta SD». La primera vez, pulsa **Cambiar…** para elegir la carpeta de las fotos.

## Requisitos sin el instalador

El `.deb` ya instala lo que hace falta. Si prefieres usar el código directamente, en Ubuntu o Debian:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libimage-exiftool-perl zenity
```

GTK 4.12 o posterior. En el disco de destino siempre queda espacio libre: el 2 % del disco,
con un máximo de 200 GB (`RESERVA`, en `volcar-sd.py`).

## Elegir la carpeta

En la ventana, **Cambiar…** elige dónde se guardan las fotos. Queda guardado para las próximas veces en
`~/.config/volcar-sd/config.json`. Cada carpeta lleva su propio registro de tarjetas, en la subcarpeta oculta `.tarjetas-sd`,
y su propia numeración. Las fotos ya copiadas no se mueven al cambiar de carpeta.

Si defines `SD_BASE`, al abrir manda esa variable y no la carpeta guardada.

## Uso

Para empezar con una carpeta concreta sin usar el botón, créala e indícala con `SD_BASE`:

```bash
mkdir -p /ruta/al/disco/Tarjetas-SD
```

```bash
SD_BASE=/ruta/al/disco/Tarjetas-SD python3 ventana.py
```

Para tener un icono, cambia las dos rutas de `volcar-sd.desktop` y cópialo a `~/.local/share/applications/`.

`volcar-sd.py` también funciona sin la ventana principal, y con una carpeta como argumento copia esa carpeta.

| Variable | Qué es | Por defecto |
|---|---|---|
| `SD_BASE` | Dónde se guarda el registro de cada tarjeta | `~/Tarjetas-SD` |
| `SD_FOTOS` | Dónde se guardan las fotos | `Fotos-ordenadas`, junto a `SD_BASE` |
| `SD_GUI` | `0` para usar `volcar-sd.py` sin avisos en ventanas | `1` |

## Licencia

Copyright (C) 2026 lluis-ridao. [GPL v3](LICENSE) o posterior: puedes usarlo, cambiarlo y compartirlo, pero si distribuyes
una versión modificada tienes que hacerlo con esta misma licencia y ofrecer su código. Se ofrece sin ninguna garantía.
