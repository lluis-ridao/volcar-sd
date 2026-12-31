#!/usr/bin/python3
# Copyright (C) 2026 lluis-ridao
# SPDX-License-Identifier: GPL-3.0-or-later
"""Copia cada foto de la tarjeta SD a su carpeta de año, mes y día, y comprueba la copia.
Nunca escribe en la tarjeta ni borra nada de ella. Si se corta, al repetirlo sigue donde estaba.
Uso normal: sin argumentos (icono del escritorio). Prueba: volcar-sd.py /carpeta"""
import fcntl, hashlib, json, os, re, subprocess, sys, threading, time
from datetime import datetime

BASE = os.environ.get("SD_BASE", os.path.expanduser("~/Tarjetas-SD"))
FOTOS = os.environ.get("SD_FOTOS", os.path.dirname(BASE) + "/Fotos-ordenadas")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "volcar-sd", "config.json")
DE_FABRICA = (BASE, FOTOS)
GUI = os.environ.get("SD_GUI", "1") == "1"
TITULO = "Volcar tarjeta SD"
BLOQUE = 4 << 20
RESERVA = 200 * 10**9          # espacio que siempre se deja libre (como mucho, el 2 % del disco)


class Corte(Exception):
    """El lector ha desaparecido o se ha cancelado."""


def usa_carpeta(carpeta):
    """Las fotos van a `carpeta`; el registro de las tarjetas, a una subcarpeta oculta suya."""
    global BASE, FOTOS
    if carpeta == DE_FABRICA[1]:
        BASE, FOTOS = DE_FABRICA
    else:
        BASE, FOTOS = os.path.join(carpeta, ".tarjetas-sd"), carpeta


def elige_carpeta(carpeta):
    """Cambia de carpeta y lo recuerda para las próximas veces. Lanza ValueError si no sirve."""
    carpeta = os.path.abspath(carpeta)
    for _, punto, _ in tarjetas():
        if carpeta == punto or carpeta.startswith(punto + "/"):
            raise ValueError("Esa carpeta está en una tarjeta o en un pendrive. Elige una de un disco.")
    if not os.path.isdir(carpeta) or not os.access(carpeta, os.W_OK | os.X_OK):
        raise ValueError("En esa carpeta no puedo escribir. Elige otra.")
    antes = BASE, FOTOS
    usa_carpeta(carpeta)
    try:
        os.makedirs(BASE, exist_ok=True)
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        guarda(CONFIG, json.dumps({"carpeta": carpeta}, ensure_ascii=False) + "\n")
    except OSError as e:
        globals().update(BASE=antes[0], FOTOS=antes[1])
        raise ValueError(f"No puedo usar esa carpeta: {e.strerror}.")


def carga_config():
    if "SD_BASE" in os.environ:
        return
    try:
        with open(CONFIG) as f:
            usa_carpeta(json.load(f)["carpeta"])
    except (OSError, ValueError, KeyError, TypeError):
        pass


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
    os.makedirs(d)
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
    try:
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
    except BaseException:
        try:
            os.unlink(d + ".parcial")
        except OSError:
            pass
        raise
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


def es_medio(f):
    return os.path.splitext(f)[1].lower() in MEDIOS


def fechas_de(raiz, ficheros, avanza):
    """El día de cada foto: el que grabó la cámara o, si falta, el del archivo."""
    fechas = {f: datetime.fromtimestamp(m).strftime("%Y-%m-%d") for f, _, m in ficheros}
    nombres = list(fechas)
    for i in range(0, len(nombres), 50):
        avanza(i, len(nombres))
        try:
            p = subprocess.run(["exiftool", "-fast2", "-json", "-d", "%Y-%m-%d", "-DateTimeOriginal", "-CreateDate",
                                "-charset", "filename=utf8", "-@", "-"], capture_output=True, text=True, timeout=80,
                               input="\n".join(f"{raiz}/{f}" for f in nombres[i:i + 50]))
        except FileNotFoundError:
            raise Corte("Falta el programa exiftool, que lee la fecha de las fotos.")
        except subprocess.TimeoutExpired:
            raise Corte("El lector no responde.")
        for d in json.loads(p.stdout or "[]"):
            for c in ("DateTimeOriginal", "CreateDate"):
                v = str(d.get(c, ""))
                if re.fullmatch(r"(19[89]|20)\d+-\d\d-\d\d", v) and v[5:7] != "00" and v[8:] != "00":
                    fechas[os.path.relpath(d["SourceFile"], raiz)] = v
                    break
    return fechas


class Registro:
    """Lo que se sabe de una tarjeta: huella de cada archivo, dónde está y si ya se ha comprobado."""

    def __init__(self, destino):
        self.destino, self.sd = destino, os.path.basename(destino).split("_")[0]
        self.huellas, self.donde, self.bien = {}, {}, set()
        for l in self._lineas("huellas.sha256"):
            if len(l) > 67:
                self.huellas[json.loads(l[66:])] = l[:64]
        for l in self._lineas("donde.txt"):
            f, d = json.loads(l)
            self.donde[f] = d
        for l in self._lineas("comprobadas.txt"):
            self.bien.add(json.loads(l))

    def _lineas(self, n):
        try:
            with open(f"{self.destino}/{n}") as f:
                return [l for l in f if l.endswith("\n")]
        except FileNotFoundError:
            return []

    def _apunta(self, n, texto):
        with open(f"{self.destino}/{n}", "a") as f:
            f.write(texto + "\n")

    def pon_huella(self, f, h):
        self.huellas[f] = h
        self.bien.discard(f)
        self._apunta("huellas.sha256", f"{h}  {json.dumps(f, ensure_ascii=False)}")

    def pon_bien(self, f):
        self.bien.add(f)
        self._apunta("comprobadas.txt", json.dumps(f, ensure_ascii=False))

    def pon_donde(self, f, d):
        self.donde[f] = d
        self._apunta("donde.txt", json.dumps([f, d], ensure_ascii=False))

    def sitio(self, f, dia, mismo=None):
        """Elige dónde guardar f. Nunca un nombre ocupado por otro archivo (salvo que sea `mismo`)."""
        if es_medio(f):
            carpeta, nombre = f"{FOTOS}/{dia[:4]}/{dia[:7]}/{dia}", os.path.basename(f)
        else:
            foto = self.donde.get(os.path.splitext(f)[0])     # foto.NEF.rrdata va al lado de foto.NEF
            if foto:
                carpeta, nombre = os.path.dirname(foto), os.path.basename(foto) + os.path.splitext(f)[1]
            else:
                carpeta, nombre = os.path.split(f"{self.destino}/otros/{f}")
        base, ext = os.path.splitext(nombre)
        cogidos, n = {d for x, d in self.donde.items() if x != f}, 0
        while True:
            d = f"{carpeta}/{base}" + ("" if n == 0 else f"_{self.sd}" if n == 1 else f"_{self.sd}_{n}") + ext
            if d not in cogidos and (not os.path.lexists(d) or mismo and os.path.samefile(mismo, d)):
                self.pon_donde(f, d)
                return d
            n += 1


def convierte(destino, avanza):
    """Volcados de la versión anterior: deja cada foto solo en su carpeta por fecha, sin copia en «contenido»."""
    cont = destino + "/contenido"
    if not os.path.isdir(cont):
        return
    reg = Registro(destino)
    try:
        with open(destino + "/tarjeta.json") as f:
            ficheros = [tuple(x) for x in json.load(f)["ficheros"]]
        completa = lee(destino + "/ESTADO.txt").startswith("COMPLETA")
    except (OSError, ValueError):
        return
    hay = []
    for f, t, m in ficheros:
        try:
            s = os.stat(f"{cont}/{f}")
        except OSError:
            continue
        if f in reg.huellas and s.st_size == t and int(s.st_mtime) == m:
            hay.append((f, t, m))
    hay.sort(key=lambda x: not es_medio(x[0]))
    fechas = fechas_de(cont, [x for x in hay if es_medio(x[0])], avanza)
    for f, _, _ in hay:
        d = reg.sitio(f, fechas.get(f), f"{cont}/{f}")
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if os.path.lexists(d):             # es el mismo archivo con dos nombres: sobra el de «contenido»
            os.unlink(f"{cont}/{f}")
        else:
            os.rename(f"{cont}/{f}", d)
        if completa:
            reg.pon_bien(f)
    for raiz, _, nombres in os.walk(cont, topdown=False):
        for n in nombres:
            if n.endswith(".parcial"):
                os.unlink(f"{raiz}/{n}")
        try:
            os.rmdir(raiz)
        except OSError:
            pass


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
        convierte(destino, lambda i, n: barra.pon(0, f"{nombre}: ordenando lo ya copiado, {i} de {n}"))
        reg = Registro(destino)
        total = sum(t for _, t, _ in ficheros)
        try:
            with open(destino + "/tarjeta.json") as f:
                previos = {tuple(x) for x in json.load(f)["ficheros"]}
        except (OSError, ValueError):
            previos = set()
        os.makedirs(FOTOS, exist_ok=True)
        libre = os.statvfs(FOTOS)
        reserva = min(RESERVA, libre.f_blocks * libre.f_frsize // 50)
        libre = libre.f_bavail * libre.f_frsize
        pendientes = []
        for f, t, m in ficheros:
            try:
                s = os.stat(reg.donde[f])
                if f in reg.bien:          # ya comprobada; si la has editado, no se toca
                    continue
                if s.st_size == t and abs(s.st_mtime - m) <= 2:     # hay discos que redondean la hora
                    if f in reg.huellas:
                        continue
                else:                      # ahí hay otra cosa: se copiará con otro nombre
                    del reg.donde[f]
            except (KeyError, OSError):
                pass
            pendientes.append((f, t, m))
        falta = sum(t for _, t, _ in pendientes)
        if falta + reserva > libre:
            barra.cierra()
            if not os.listdir(destino):    # carpeta recién creada y vacía
                os.rmdir(destino)
            return aviso("error", f"No cabe: hay que copiar {falta/1e9:.1f} GB y en el disco quedan {libre/1e9:.0f} GB, "
                                  f"de los que {reserva/1e9:.0f} se dejan siempre libres. "
                                  "No he copiado nada.")
        guarda(destino + "/tarjeta.json", json.dumps(
            {"uuid": uuid_de(dev), "ficheros": sorted(previos | set(ficheros))}, ensure_ascii=False))
        guarda(destino + "/ESTADO.txt", "SIN TERMINAR. Vuelve a poner la tarjeta y repite.\n")

        pendientes.sort(key=lambda x: not es_medio(x[0]))     # primero las fotos: lo demás va a su lado
        fechas = fechas_de(origen, [x for x in pendientes if es_medio(x[0]) and x[0] not in reg.donde],
                           lambda i, n: barra.pon(0, f"{nombre}: mirando la fecha de las fotos, {i} de {n}"))
        hecho, t0 = 0, time.monotonic()

        def avanza_copia(n):
            nonlocal hecho
            hecho += n
            seg = time.monotonic() - t0
            queda = (falta - hecho) * seg / hecho / 60 if hecho else 0
            barra.pon(85 * hecho / max(falta, 1), f"{nombre}: copiando {hecho/1e9:.1f} de {falta/1e9:.1f} GB, "
                                                  f"quedan unos {queda + 1:.0f} min")

        for f, t, m in pendientes:
            antes = hecho
            try:
                d = reg.donde.get(f) or reg.sitio(f, fechas.get(f))
                reg.pon_huella(f, copia(f"{origen}/{f}", d, avanza_copia))
            except OSError as e:
                hecho = antes + t
                if (dev and not os.path.exists(dev)) or not os.path.ismount(origen) and dev or not os.path.isdir(origen):
                    raise Corte("El lector se ha desconectado.")
                if e.errno == 28:
                    raise Corte("El disco se ha llenado.")
                errores.append(f"{f}: {e.strerror}")

        # Segunda lectura: lo guardado en el disco contra lo leído de la tarjeta
        visto, mirar = 0, sum(t for f, t, _ in ficheros if f not in reg.bien)

        def avanza_comp(n):
            nonlocal visto
            visto += n
            barra.pon(85 + 14 * visto / max(mirar, 1), f"{nombre}: comprobando {visto/1e9:.1f} de {mirar/1e9:.1f} GB")

        bien = 0
        for f, t, m in ficheros:
            if f in reg.bien:
                bien += 1
                continue
            if f not in reg.huellas or f not in reg.donde:
                continue
            try:
                igual = huella_disco(reg.donde[f], avanza_comp) == reg.huellas[f]
            except OSError as e:
                igual = False
            if igual:
                bien += 1
                reg.pon_bien(f)
            else:
                errores.append(f"{f}: la copia no coincide")
                try:                       # apartada, para que al repetir se copie otra vez
                    os.replace(reg.donde[f], reg.donde[f] + ".mal")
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
    suelta = True
    if dev:
        try:
            suelta = subprocess.run(["udisksctl", "unmount", "--no-user-interaction", "-b", dev],
                                    capture_output=True, timeout=60).returncode == 0
        except subprocess.TimeoutExpired:
            suelta = False
    aviso("info", f"{nombre}: copiada y comprobada. {bien} archivos, {total/1e9:.1f} GB.\nLas fotos están en {FOTOS}, por año, mes y día.\n\n"
                  + ("Ya puedes sacar la tarjeta. " if suelta else "Expúlsala desde Archivos antes de sacarla. ")
                  + f"Márcala con el número {nombre[3:].split('_')[0]} y NO la borres todavía.")


def main():
    if not os.path.isdir(BASE):
        return aviso("error", "No encuentro la carpeta de las fotos. Comprueba que el disco está encendido.")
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


carga_config()
if __name__ == "__main__":
    main()
