#!/usr/bin/python3
# Copyright (C) 2026 lluis-ridao
# SPDX-License-Identifier: GPL-3.0-or-later
"""Vuelca cada tarjeta SD a su propia carpeta y comprueba la copia.
Nunca escribe en la tarjeta ni borra nada de ella. Si se corta, al repetirlo sigue donde estaba.
Uso normal: sin argumentos (icono del escritorio). Prueba: volcar-sd.py /carpeta"""
import fcntl, hashlib, json, os, re, subprocess, sys, threading, time
from datetime import datetime

BASE = os.environ.get("SD_BASE", os.path.expanduser("~/Tarjetas-SD"))
FOTOS = os.environ.get("SD_FOTOS", os.path.dirname(BASE) + "/Fotos-ordenadas")
GUI = os.environ.get("SD_GUI", "1") == "1"
TITULO = "Volcar tarjeta SD"
BLOQUE = 4 << 20
RESERVA = 200 * 10**9          # espacio que siempre se deja libre


class Corte(Exception):
    """El lector ha desaparecido o se ha cancelado."""


def aviso(tipo, texto):
    print(f"[{tipo}] {texto}", flush=True)
    if GUI:
        subprocess.run(["zenity", f"--{tipo}", "--title", TITULO, "--no-markup",
                        "--width=460", "--text", texto], stderr=subprocess.DEVNULL)


class Barra:
    def __init__(self, texto):
        self.texto, self.pct, self.ultimo, self.fin = texto, 0, time.monotonic(), False
        self.p = None
        if GUI:
            self.p = subprocess.Popen(["zenity", "--progress", "--title", TITULO, "--width=460",
                                       "--text", texto], stdin=subprocess.PIPE, text=True,
                                      stderr=subprocess.DEVNULL)
            threading.Thread(target=self._pinta, daemon=True).start()

    def _pinta(self):
        while not self.fin and self.p.poll() is None:
            t = self.texto
            if time.monotonic() - self.ultimo > 90:
                t = "El lector no responde. Desenchúfalo, enchúfalo en otro puerto y repite."
            try:
                self.p.stdin.write(f"{min(self.pct, 99)}\n# {t}\n")
                self.p.stdin.flush()
            except OSError:
                return
            time.sleep(1)

    def pon(self, pct, texto):
        self.pct, self.texto, self.ultimo = int(pct), texto, time.monotonic()
        if self.p and self.p.poll() is not None:
            raise Corte("Lo has cancelado.")

    def cierra(self):
        self.fin = True
        if self.p and self.p.poll() is None:
            self.p.terminate()
            self.p.wait()


def lee(ruta):
    with open(ruta) as f:
        return f.read().strip()


def tarjetas():
    """Tarjetas montadas: solo discos extraíbles de menos de 2,2 TB (los discos grandes quedan fuera)."""
    res = []
    for linea in open("/proc/self/mounts"):
        dev, punto = linea.split()[:2]
        m = re.fullmatch(r"/dev/(sd[a-z]+|mmcblk\d+)(p?\d+)?", dev)
        if not m:
            continue
        try:
            extraible = m[1].startswith("mmcblk") or lee(f"/sys/block/{m[1]}/removable") == "1"
            tam = int(lee(f"/sys/block/{m[1]}/size")) * 512
        except OSError:
            continue
        punto = re.sub(r"\\(\d{3})", lambda x: chr(int(x[1], 8)), punto)
        if extraible and 0 < tam < 22 * 10**11 and punto.startswith(("/media/", "/run/media/")):
            res.append((dev, punto, tam))
    return res


def uuid_de(dev):
    d = "/dev/disk/by-uuid"
    for n in os.listdir(d) if dev else []:
        if os.path.realpath(f"{d}/{n}") == dev:
            return n
    return ""


def lista(origen):
    """[(ruta relativa, tamaño, fecha)] y errores al leer carpetas."""
    ficheros, errores = [], []
    for raiz, _, nombres in os.walk(origen, onerror=lambda e: errores.append(f"{e.filename}: {e.strerror}")):
        for n in nombres:
            r = os.path.join(raiz, n)
            try:
                s = os.lstat(r)
                if os.path.isfile(r) and not os.path.islink(r):
                    ficheros.append((os.path.relpath(r, origen), s.st_size, int(s.st_mtime)))
            except OSError as e:
                errores.append(f"{r}: {e.strerror}")
    return sorted(ficheros), errores


def carpeta_para(uuid, ficheros, tam):
    """La carpeta de un volcado anterior de esta misma tarjeta, o una nueva numerada."""
    mapa = {f: (t, m) for f, t, m in ficheros}
    numeros = [0]
    for n in sorted(os.listdir(BASE)):
        m = re.match(r"SD-(\d+)_", n)
        if not m:
            continue
        numeros.append(int(m[1]))
        try:
            with open(f"{BASE}/{n}/tarjeta.json") as f:
                antes = json.load(f)
        except (OSError, ValueError):
            continue
        previo = {f: (t, x) for f, t, x in antes["ficheros"]}
        comunes = previo.keys() & mapa.keys()
        if antes["uuid"] == uuid and comunes and all(previo[c] == mapa[c] for c in comunes):
            return f"{BASE}/{n}"
    gb = f"_{round(tam / 1e9)}GB" if tam else ""
    d = f"{BASE}/SD-{max(numeros) + 1:02d}_{datetime.now():%Y-%m-%d}{gb}"
    os.makedirs(d + "/contenido")
    return d


def guarda(ruta, texto):
    with open(ruta + ".tmp", "w") as f:
        f.write(texto)
        f.flush()
        os.fsync(f.fileno())
    os.replace(ruta + ".tmp", ruta)


def copia(o, d, avanza):
    h = hashlib.sha256()
    os.makedirs(os.path.dirname(d), exist_ok=True)
    s = os.stat(o)
    with open(o, "rb") as fo, open(d + ".parcial", "wb") as fd:
        while b := fo.read(BLOQUE):
            fd.write(b)
            h.update(b)
            avanza(len(b))
        fd.flush()
        os.fsync(fd.fileno())
        if fd.tell() != s.st_size:
            raise OSError(5, "se ha leído incompleto")
    os.utime(d + ".parcial", ns=(s.st_atime_ns, s.st_mtime_ns))
    os.replace(d + ".parcial", d)
    return h.hexdigest()


def huella_disco(d, avanza):
    h = hashlib.sha256()
    with open(d, "rb") as f:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)   # leer del disco, no de la memoria
        while b := f.read(BLOQUE):
            h.update(b)
            avanza(len(b))
    return h.hexdigest()


MEDIOS = {".raf", ".nef", ".cr3", ".cr2", ".arw", ".dng", ".orf", ".rw2", ".jpg", ".jpeg", ".heic", ".hif",
          ".tif", ".tiff", ".png", ".mov", ".mp4", ".avi", ".mts", ".m4v"}


def ordena(destino, ficheros):
    """Fotos-ordenadas/AÑO/AÑO-MES/AÑO-MES-DÍA según la fecha de la foto. Son enlaces: no ocupan espacio."""
    cont, sd = destino + "/contenido", os.path.basename(destino).split("_")[0]
    fechas = {f: datetime.fromtimestamp(m).strftime("%Y-%m-%d") for f, _, m in ficheros}
    medios = [f for f in fechas if os.path.splitext(f)[1].lower() in MEDIOS]
    p = subprocess.run(["exiftool", "-fast2", "-json", "-d", "%Y-%m-%d", "-DateTimeOriginal", "-CreateDate",
                        "-charset", "filename=utf8", "-@", "-"], input="\n".join(f"{cont}/{f}" for f in medios),
                       capture_output=True, text=True)
    for d in json.loads(p.stdout or "[]"):
        for c in ("DateTimeOriginal", "CreateDate"):
            v = str(d.get(c, ""))
            if re.fullmatch(r"(19[89]|20)\d+-\d\d-\d\d", v) and v[5:7] != "00" and v[8:] != "00":
                fechas[os.path.relpath(d["SourceFile"], cont)] = v
                break
    aux = {}
    for f in fechas:                       # ediciones que acompañan a una foto (foto.NEF.rrdata, foto.NEF.xmp)
        if f not in medios:
            aux.setdefault(os.path.splitext(f)[0], []).append(f)
    for f in sorted(medios):
        dia = fechas[f]
        carpeta = f"{FOTOS}/{dia[:4]}/{dia[:7]}/{dia}"
        os.makedirs(carpeta, exist_ok=True)
        base, ext = os.path.splitext(os.path.basename(f))
        n = 0
        while True:                        # dos fotos distintas con el mismo nombre: se conservan las dos
            nombre = base + ("" if n == 0 else f"_{sd}" if n == 1 else f"_{sd}_{n}") + ext
            try:
                os.link(f"{cont}/{f}", f"{carpeta}/{nombre}")
                break
            except FileExistsError:
                if os.path.samefile(f"{cont}/{f}", f"{carpeta}/{nombre}"):
                    break
                n += 1
        for a in aux.get(f, []):
            try:
                os.link(f"{cont}/{a}", f"{carpeta}/{nombre}{os.path.splitext(a)[1]}")
            except FileExistsError:
                pass
    return len(medios)


def vuelca(dev, origen, tam):
    if not os.path.isdir(origen + "/DCIM") and GUI:
        r = subprocess.run(["zenity", "--question", "--title", TITULO, "--no-markup", "--text",
                            f"«{os.path.basename(origen)}» no parece de cámara (no tiene carpeta DCIM). "
                            "¿La vuelco igualmente?"], stderr=subprocess.DEVNULL)
        if r.returncode:
            return
    barra = Barra("Mirando qué hay en la tarjeta…")
    try:
        ficheros, errores = lista(origen)
        if not ficheros and not errores:
            barra.cierra()
            return aviso("warning", "Esta tarjeta está vacía. No he copiado nada.")
        destino = carpeta_para(uuid_de(dev), ficheros, tam)
        nombre = os.path.basename(destino)
        cont = destino + "/contenido"
        total = sum(t for _, t, _ in ficheros)
        huellas = {}
        reg = destino + "/huellas.sha256"
        if os.path.exists(reg):
            for l in open(reg):
                if l.endswith("\n") and len(l) > 67:
                    huellas[json.loads(l[66:])] = l[:64]
        try:
            with open(destino + "/tarjeta.json") as f:
                previos = {tuple(x) for x in json.load(f)["ficheros"]}
        except (OSError, ValueError):
            previos = set()
        libre = os.statvfs(BASE)
        libre = libre.f_bavail * libre.f_frsize
        pendientes = []
        for f, t, m in ficheros:
            try:
                s = os.stat(f"{cont}/{f}")
                if f in huellas and s.st_size == t and int(s.st_mtime) == m:
                    continue
            except OSError:
                pass
            pendientes.append((f, t, m))
        falta = sum(t for _, t, _ in pendientes)
        if falta + RESERVA > libre:
            barra.cierra()
            if not previos and not os.listdir(cont):   # carpeta recién creada y vacía
                os.rmdir(cont)
                os.rmdir(destino)
            return aviso("error", f"No cabe: faltan {falta/1e9:.0f} GB y en el disco quedan {libre/1e9:.0f} GB. "
                                  "No he copiado nada.")
        guarda(destino + "/tarjeta.json", json.dumps(
            {"uuid": uuid_de(dev), "ficheros": sorted(previos | set(ficheros))}, ensure_ascii=False))
        guarda(destino + "/ESTADO.txt", "SIN TERMINAR. Vuelve a poner la tarjeta y repite.\n")

        hecho, t0 = 0, time.monotonic()

        def avanza_copia(n):
            nonlocal hecho
            hecho += n
            seg = time.monotonic() - t0
            queda = (falta - hecho) * seg / hecho / 60 if hecho else 0
            barra.pon(85 * hecho / max(falta, 1), f"{nombre}: copiando {hecho/1e9:.1f} de {falta/1e9:.1f} GB, "
                                                  f"quedan unos {queda + 1:.0f} min")

        with open(reg, "a") as r:
            for f, t, m in pendientes:
                antes = hecho
                try:
                    huellas[f] = copia(f"{origen}/{f}", f"{cont}/{f}", avanza_copia)
                    r.write(f"{huellas[f]}  {json.dumps(f, ensure_ascii=False)}\n")
                    r.flush()
                except OSError as e:
                    hecho = antes + t
                    if (dev and not os.path.exists(dev)) or not os.path.ismount(origen) and dev or not os.path.isdir(origen):
                        raise Corte("El lector se ha desconectado.")
                    if e.errno == 28:
                        raise Corte("El disco se ha llenado.")
                    errores.append(f"{f}: {e.strerror}")
            os.fsync(r.fileno())

        # Segunda lectura: lo guardado en el disco contra lo leído de la tarjeta
        visto = 0

        def avanza_comp(n):
            nonlocal visto
            visto += n
            barra.pon(85 + 14 * visto / max(total, 1), f"{nombre}: comprobando {visto/1e9:.1f} de {total/1e9:.1f} GB")

        bien = 0
        for f, t, m in ficheros:
            if f not in huellas:
                continue
            try:
                igual = huella_disco(f"{cont}/{f}", avanza_comp) == huellas[f]
            except OSError as e:
                igual = False
            if igual:
                bien += 1
            else:
                errores.append(f"{f}: la copia no coincide")
                try:                       # apartada, para que al repetir se copie otra vez
                    os.replace(f"{cont}/{f}", f"{cont}/{f}.mal")
                except OSError:
                    pass
    except Corte as e:
        barra.cierra()
        return aviso("error", f"{e}\n\nLa tarjeta NO está copiada entera. Vuelve a ponerla y repite: "
                              "sigue donde estaba.")
    barra.cierra()
    if errores:
        guarda(destino + "/ESTADO.txt", f"CON ERRORES: {bien} de {len(ficheros)} bien.\n" + "\n".join(errores) + "\n")
        return aviso("error", f"{nombre}: {bien} de {len(ficheros)} archivos bien, {len(errores)} con problemas.\n\n"
                              "Aparta esta tarjeta y no la borres. La lista está en ESTADO.txt.")
    guarda(destino + "/ESTADO.txt", f"COMPLETA Y COMPROBADA {datetime.now():%Y-%m-%d %H:%M}: "
                                    f"{bien} archivos, {total/1e9:.1f} GB\n")
    barra = Barra(f"{nombre}: ordenando las fotos por mes y día…")
    try:
        orden = f"{ordena(destino, ficheros)} fotos y vídeos ordenados por mes y día en Fotos-ordenadas."
    except Exception as e:
        orden = f"Pero no he podido ordenarlas por fecha ({e}). La copia está bien."
    barra.cierra()
    suelta = True
    if dev:
        try:
            suelta = subprocess.run(["udisksctl", "unmount", "--no-user-interaction", "-b", dev],
                                    capture_output=True, timeout=60).returncode == 0
        except subprocess.TimeoutExpired:
            suelta = False
    aviso("info", f"{nombre}: copiada y comprobada. {bien} archivos, {total/1e9:.1f} GB.\n{orden}\n\n"
                  + ("Ya puedes sacar la tarjeta. " if suelta else "Expúlsala desde Archivos antes de sacarla. ")
                  + f"Márcala con el número {nombre[3:].split('_')[0]} y NO la borres todavía.")


def main():
    if not os.path.isdir(BASE):
        return aviso("error", "No encuentro la carpeta Tarjetas-SD en el disco de destino.")
    cierre = open(BASE + "/.en-uso", "w")
    try:
        fcntl.flock(cierre, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return aviso("warning", "Ya hay una tarjeta copiándose. Espera a que termine.")
    if len(sys.argv) > 1:
        return vuelca("", os.path.abspath(sys.argv[1]), 0)
    ts = tarjetas()
    if not ts:
        return aviso("warning", "No veo ninguna tarjeta. Métela, espera a que salga en Archivos y repite.\n\n"
                                "Si no sale, cambia el lector a otro puerto USB.")
    for t in ts:
        vuelca(*t)


if __name__ == "__main__":
    main()
