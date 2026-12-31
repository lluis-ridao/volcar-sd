#!/usr/bin/python3
# Copyright (C) 2026 lluis-ridao
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ventana de «Volcar tarjeta SD». La copia la hace volcar-sd.py, que está en esta misma carpeta."""
import fcntl, importlib.util, os, subprocess, sys, threading, time
from datetime import datetime
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

_s = importlib.util.spec_from_file_location("volcar", os.path.join(os.path.dirname(os.path.abspath(__file__)), "volcar-sd.py"))
v = importlib.util.module_from_spec(_s)
_s.loader.exec_module(v)
v.GUI = False
MESES = "ene feb mar abr may jun jul ago sep oct nov dic".split()


def dia(d):
    return f"{d.day} {MESES[d.month - 1]} {d.year}"


def resumen(origen):
    ficheros, errores = v.lista(origen)
    fotos = [f for f in ficheros if os.path.splitext(f[0])[1].lower() in v.MEDIOS]
    dias = sorted({datetime.fromtimestamp(m).date() for _, _, m in fotos})
    t = f"{len(fotos)} fotos y vídeos · {sum(x[1] for x in ficheros)/1e9:.1f} GB"
    if dias:
        t += f"\n{len(dias)} días distintos, del {dia(dias[0])} al {dia(dias[-1])}" if len(dias) > 1 else f"\n{dia(dias[0])}"
    if errores:
        t += f"\n{len(errores)} carpetas o archivos no se pueden leer"
    return t


class Ventana(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Volcar tarjeta SD", default_width=580, default_height=720)
        self.copiando = self.cancelar = False
        self.latido, self.texto, self.filas, self.hechas, self.mensajes = 0, "", {}, None, []
        caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, margin_top=18, margin_bottom=24,
                       margin_start=12, margin_end=12)

        self.g_tarjetas = Adw.PreferencesGroup(title="Tarjeta")
        self.vacia = Adw.ActionRow(title="No hay ninguna tarjeta", subtitle="Métela en el lector y aparecerá aquí sola.")
        self.vacia.add_prefix(Gtk.Image(icon_name="media-flash-symbolic"))
        self.g_tarjetas.add(self.vacia)
        caja.append(self.g_tarjetas)

        self.b_copiar = Gtk.Button(label="Copiar", halign=Gtk.Align.CENTER, sensitive=False)
        self.b_copiar.add_css_class("pill")
        self.b_copiar.add_css_class("suggested-action")
        self.b_copiar.connect("clicked", self.copia)
        caja.append(self.b_copiar)

        self.p_caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, visible=False)
        self.p_texto = Gtk.Label(wrap=True, xalign=0)
        self.p_barra = Gtk.ProgressBar(show_text=True)
        self.b_cancelar = Gtk.Button(label="Cancelar", halign=Gtk.Align.CENTER)
        self.b_cancelar.add_css_class("pill")
        self.b_cancelar.connect("clicked", self.cancela)
        for w in (self.p_texto, self.p_barra, self.b_cancelar):
            self.p_caja.append(w)
        caja.append(self.p_caja)

        self.r_texto = Gtk.Label(wrap=True, xalign=0, selectable=True, visible=False)
        caja.append(self.r_texto)

        g = Adw.PreferencesGroup(title="Dónde se guardan")
        self.f_carpeta = Adw.ActionRow(title="Carpeta de las fotos", use_markup=False)
        abrir = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Abrir la carpeta", valign=Gtk.Align.CENTER)
        abrir.add_css_class("flat")
        abrir.connect("clicked", lambda *_: self.abre(v.FOTOS))
        self.b_cambiar = Gtk.Button(label="Cambiar…", valign=Gtk.Align.CENTER)
        self.b_cambiar.connect("clicked", self.pide_carpeta)
        self.f_carpeta.add_suffix(abrir)
        self.f_carpeta.add_suffix(self.b_cambiar)
        g.add(self.f_carpeta)
        self.f_disco = Adw.ActionRow(title="Espacio libre")
        g.add(self.f_disco)
        caja.append(g)

        self.g_hechas = Adw.PreferencesGroup(title="Tarjetas copiadas")
        self.l_hechas = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.l_hechas.add_css_class("boxed-list")
        self.g_hechas.add(self.l_hechas)
        caja.append(self.g_hechas)

        vista = Adw.ToolbarView()
        vista.add_top_bar(Adw.HeaderBar())
        vista.set_content(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                             child=Adw.Clamp(maximum_size=560, child=caja)))
        self.avisos = Adw.ToastOverlay(child=vista)
        self.set_content(self.avisos)
        self.connect("close-request", self.cierra)
        self.refresca()
        GLib.timeout_add_seconds(2, self.refresca)

    def abre(self, ruta):
        if os.path.isdir(ruta):
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(ruta).get_uri(), None)
        else:
            self.avisos.add_toast(Adw.Toast(title="Esa carpeta todavía no existe"))

    def pide_carpeta(self, *_):
        d = Gtk.FileDialog(title="Elige dónde guardar las fotos", accept_label="Usar esta carpeta")
        if os.path.isdir(v.FOTOS):
            d.set_initial_folder(Gio.File.new_for_path(v.FOTOS))
        d.select_folder(self, None, self.carpeta_elegida)

    def carpeta_elegida(self, d, res):
        try:
            ruta = d.select_folder_finish(res).get_path()
        except GLib.Error:                     # ha cerrado sin elegir
            return
        self.usa(ruta)

    def usa(self, ruta):
        if self.copiando:
            return
        try:
            if not ruta:
                raise ValueError("Esa carpeta no está en un disco de este ordenador.")
            v.elige_carpeta(ruta)
        except ValueError as e:
            self.avisos.add_toast(Adw.Toast(title=str(e), use_markup=False, timeout=8))
            return
        self.hechas = None
        self.r_texto.set_visible(False)
        self.refresca()
        self.avisos.add_toast(Adw.Toast(title="Carpeta guardada para las próximas veces"))

    def cierra(self, *_):
        if self.copiando:
            self.avisos.add_toast(Adw.Toast(title="Se está copiando. Pulsa Cancelar antes de cerrar."))
        return self.copiando

    # --- lo que se ve ---
    def refresca(self):
        if self.copiando:
            if time.monotonic() - self.latido > 90 and self.b_cancelar.get_sensitive():
                self.p_texto.set_text("El lector no responde. Desenchúfalo, enchúfalo en otro puerto y repite.")
            return True
        hay = {t[1]: t for t in v.tarjetas()}
        for p in [p for p in self.filas if p not in hay]:
            self.g_tarjetas.remove(self.filas.pop(p)["fila"])
        for p, t in hay.items():
            if p not in self.filas:
                self.nueva(p, t)
        self.vacia.set_visible(not self.filas)
        disco = os.path.isdir(v.BASE)
        self.f_carpeta.set_subtitle(v.FOTOS)
        if disco:
            s = os.statvfs(v.BASE)
            self.f_disco.set_subtitle(f"{s.f_bavail * s.f_frsize / 1e12:.1f} TB de {s.f_blocks * s.f_frsize / 1e12:.1f} TB")
        else:
            self.f_disco.set_subtitle("No encuentro la carpeta. Comprueba que el disco está encendido o elige otra.")
        self.pinta_hechas(disco)
        self.pon_boton()
        return True

    def pon_boton(self):
        n = sum(f["marca"].get_active() for f in self.filas.values())
        self.b_copiar.set_label(f"Copiar {n} tarjetas" if n > 1 else "Copiar")
        self.b_copiar.set_sensitive(n > 0 and os.path.isdir(v.BASE) and not self.copiando)

    def nueva(self, punto, t):
        camara = os.path.isdir(punto + "/DCIM")
        fila = Adw.ActionRow(title=os.path.basename(punto), subtitle="Mirando qué hay…", use_markup=False)
        marca = Gtk.CheckButton(active=camara, valign=Gtk.Align.CENTER)
        marca.connect("toggled", lambda *_: self.pon_boton())
        fila.add_prefix(marca)
        fila.set_activatable_widget(marca)
        self.g_tarjetas.add(fila)
        self.filas[punto] = {"fila": fila, "marca": marca, "t": t}
        self.r_texto.set_visible(False)

        def mira():
            try:
                txt = resumen(punto)
            except Exception as e:
                txt = f"No la puedo leer: {e}"
            if not camara:
                txt += "\nNo parece de cámara: márcala si la quieres copiar."
            GLib.idle_add(fila.set_subtitle, txt)
        threading.Thread(target=mira, daemon=True).start()

    def pinta_hechas(self, disco):
        datos = []
        for n in sorted(os.listdir(v.BASE), reverse=True) if disco else []:
            if n.startswith("SD-"):
                try:
                    datos.append((n, v.lee(f"{v.BASE}/{n}/ESTADO.txt").split("\n")[0]))
                except OSError:
                    datos.append((n, "Sin datos"))
        if datos == self.hechas:
            return
        self.hechas = datos
        self.l_hechas.remove_all()
        for n, e in datos or [("Ninguna todavía", "")]:
            fila = Adw.ActionRow(title=n, use_markup=False)
            if e:
                bien = e.startswith("COMPLETA")
                fila.set_subtitle(e.replace("COMPLETA Y COMPROBADA", "Completa y comprobada el") if bien
                                  else "Sin terminar: vuelve a ponerla y copia otra vez" if e.startswith("SIN TERMINAR")
                                  else e.capitalize())
                fila.add_prefix(Gtk.Image(icon_name="emblem-ok-symbolic" if bien else "dialog-warning-symbolic"))
                fila.set_activatable(True)
                fila.connect("activated", lambda *_: self.abre(v.FOTOS))
            self.l_hechas.append(fila)

    # --- la copia ---
    def cancela(self, *_):
        self.cancelar = True
        self.b_cancelar.set_sensitive(False)
        self.p_texto.set_text("Cancelando…")

    def progreso(self, pct, texto):
        if not self.cancelar:
            self.p_barra.set_fraction(min(pct, 100) / 100)
            self.p_barra.set_text(f"{int(pct)} %")
            self.p_texto.set_text(texto)
            self.b_cancelar.set_sensitive(True)

    def copia(self, *_):
        elegidas = [f["t"] for f in self.filas.values() if f["marca"].get_active()]
        if not elegidas or self.copiando:
            return
        self.copiando, self.cancelar, self.latido, self.mensajes = True, False, time.monotonic(), []
        self.b_copiar.set_visible(False)
        self.g_tarjetas.set_sensitive(False)
        self.b_cambiar.set_sensitive(False)
        self.r_texto.set_visible(False)
        self.p_caja.set_visible(True)
        self.progreso(0, "Empezando…")
        threading.Thread(target=self.trabaja, args=(elegidas,), daemon=True).start()

    def trabaja(self, elegidas):
        yo = self

        class Barra:
            def __init__(self, texto):
                yo.latido, self.t = time.monotonic(), 0
                GLib.idle_add(yo.progreso, 0, texto)

            def pon(self, pct, texto):
                yo.latido = time.monotonic()
                if yo.cancelar:
                    raise v.Corte("Lo has cancelado.")
                if yo.latido - self.t > 0.2:
                    self.t = yo.latido
                    GLib.idle_add(yo.progreso, pct, texto)

            def cierra(self):
                pass

        v.Barra = Barra
        v.aviso = lambda tipo, texto: self.mensajes.append((tipo, texto))
        despierto = None
        try:                                   # que el ordenador no se duerma mientras copia
            despierto = subprocess.Popen(["systemd-inhibit", "--what=sleep:idle", "--why=Volcado de tarjeta SD", "cat"],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
        try:
            with open(v.BASE + "/.en-uso", "a") as cierre:
                fcntl.flock(cierre, fcntl.LOCK_EX | fcntl.LOCK_NB)
                for t in elegidas:
                    if self.cancelar:
                        break
                    v.vuelca(*t)
        except BlockingIOError:
            v.aviso("warning", "Ya hay una tarjeta copiándose. Espera a que termine.")
        except Exception as e:
            v.aviso("error", f"Ha fallado: {e}\n\nNo borres la tarjeta. Vuelve a copiarla: sigue donde estaba.")
        if despierto:
            despierto.stdin.close()
            despierto.wait()
        GLib.idle_add(self.termina)

    def termina(self):
        self.copiando = False
        self.p_caja.set_visible(False)
        self.b_copiar.set_visible(True)
        self.g_tarjetas.set_sensitive(True)
        self.b_cambiar.set_sensitive(True)
        self.hechas = None
        self.refresca()
        self.r_texto.set_text("\n\n".join(("✅ " if t == "info" else "⚠️ ") + x for t, x in self.mensajes))
        self.r_texto.set_visible(True)
        if not self.is_active():
            n = Gio.Notification.new("Volcar tarjeta SD")
            n.set_body(self.mensajes[-1][1] if self.mensajes else "Terminado")
            self.get_application().send_notification("fin", n)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="local.volcarsd.VolcarSD")

    def do_activate(self):
        (self.get_active_window() or Ventana(self)).present()


if __name__ == "__main__":
    sys.exit(App().run())
