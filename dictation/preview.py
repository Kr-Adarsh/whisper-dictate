"""Non-focusing live transcript window; runs under system Python/GTK."""
import json
import sys


def main():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    if not Gtk.init_check()[0]:
        raise RuntimeError("No desktop display is available for the live preview")
    window = Gtk.Window(title="Dictation preview")
    window.set_decorated(False)
    window.set_accept_focus(False)
    window.set_focus_on_map(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
    window.set_default_size(560, 90)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.set_border_width(14)
    caption = Gtk.Label(label="Listening · live preview", xalign=0)
    caption.get_style_context().add_class("dim-label")
    text = Gtk.Label(label="Speak to begin…", xalign=0)
    text.set_line_wrap(True)
    text.set_max_width_chars(75)
    box.pack_start(caption, False, False, 0)
    box.pack_start(text, True, True, 0)
    window.add(box)

    def receive(source, condition):
        line = sys.stdin.readline()
        if not line:
            Gtk.main_quit()
            return False
        try:
            request = json.loads(line)
            if request["command"] == "begin":
                window.show_all()
                display = Gdk.Display.get_default()
                monitor = display.get_primary_monitor() or display.get_monitor(0)
                if monitor:
                    area = monitor.get_workarea()
                    width, height = window.get_size()
                    window.move(area.x + max(0, (area.width - width) // 2), area.y + area.height - height - 40)
            elif request["command"] == "replace":
                value = request["text"].strip()
                text.set_text(("…" + value[-220:]) if len(value) > 220 else value or "Listening…")
            else:
                raise ValueError("Unknown preview command")
            response = {"ok": True}
        except Exception as error:
            response = {"ok": False, "error": str(error)}
        print(json.dumps(response), flush=True)
        return True

    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, receive)
    Gtk.main()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}), flush=True)
