"""Compact, non-focusing transcript overlay; runs under system Python/GTK."""
import json
import os
from pathlib import Path
import signal
import sys


PROJECT_DIR = Path(__file__).resolve().parents[1]
POSITION_FILE = PROJECT_DIR / ".local" / "run" / "preview-position.json"


def main():
    sys.path.insert(0, str(PROJECT_DIR))
    from config import config
    # Wayland compositors like GNOME Mutter ignore keep-above/placement hints
    # on native clients; XWayland lets the preview stay floating and pinned.
    if os.environ.get("DISPLAY") and "GDK_BACKEND" not in os.environ:
        os.environ["GDK_BACKEND"] = "x11"
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Pango
    if not Gtk.init_check()[0]:
        raise RuntimeError("No desktop display is available for the live preview")
    display = Gdk.Display.get_default()
    is_x11 = display.__gtype__.name == "GdkX11Display"
    saved_position = None
    if is_x11:
        try:
            value = json.loads(POSITION_FILE.read_text())
            if len(value) == 2 and all(type(coordinate) is int for coordinate in value):
                saved_position = value
        except (OSError, ValueError, TypeError):
            pass

    window = Gtk.Window(title="Dictation preview")
    window.set_name("dictation-preview")
    window.set_decorated(False)
    window.set_resizable(False)
    window.set_accept_focus(False)
    window.set_focus_on_map(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_type_hint(Gdk.WindowTypeHint.UTILITY)
    screen = window.get_screen()
    visual = screen.get_rgba_visual()
    transparent = visual is not None and screen.is_composited()
    if transparent:
        window.set_visual(visual)
    background = "rgba(26, 29, 34, 0.72)" if transparent else "#1a1d22"
    glass_background = f"rgba(8, 8, 8, {config.preview_opacity})" if transparent else "#080808"
    css = Gtk.CssProvider()
    css.load_from_data(("""
        #dictation-preview { background: %s; border: 1px solid rgba(255,255,255,0.16); border-radius: 12px; }
        #dictation-preview label { color: #f0f3f6; font-size: 14px; }
        #dictation-preview .grip { color: #99a5af; padding: 2px; }
        #dictation-preview.speaking {
            background-color: %s;
            background-image: linear-gradient(140deg, rgba(255,255,255,0.045), rgba(255,255,255,0) 48%%, rgba(255,255,255,0.015));
            border-color: rgba(255,255,255,0.22);
            border-radius: 16px;
            box-shadow: inset 0 1px 0 rgba(255,255,255,0.10), inset 0 -1px 0 rgba(0,0,0,0.16);
        }
        #dictation-preview.speaking label { text-shadow: 0 1px 2px rgba(0,0,0,0.65); }
    """ % (background, glass_background)).encode())
    Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    box.set_border_width(10)
    handle = Gtk.EventBox()
    handle.set_visible_window(False)
    handle.set_tooltip_text("Drag preview")
    handle.add_events(
        Gdk.EventMask.BUTTON_PRESS_MASK
        | Gdk.EventMask.BUTTON_RELEASE_MASK
        | Gdk.EventMask.POINTER_MOTION_MASK
    )
    grip = Gtk.Label(label="⠿")
    grip.get_style_context().add_class("grip")
    handle.add(grip)
    text = Gtk.Label(label="Listening…", xalign=0, yalign=0)
    text.set_line_wrap(True)
    text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    text.set_ellipsize(Pango.EllipsizeMode.START)
    text.set_lines(3)
    text.set_max_width_chars(48)
    box.pack_start(handle, False, False, 0)
    box.pack_start(text, False, False, 0)
    window.add(box)
    dragged = False
    drag_offset = None
    save_source = idle_source = None
    last_value = ""

    def fit():
        size = window.get_preferred_size()[1]
        window.resize(size.width, size.height)
        return False

    def place(widget, allocation):
        if not is_x11 or dragged:
            return
        monitor = display.get_monitor_at_point(*saved_position) if saved_position else display.get_primary_monitor()
        monitor = monitor or display.get_monitor(0)
        if monitor:
            area = monitor.get_workarea()
            x, y = saved_position or (area.x + (area.width - allocation.width) // 2,
                                      area.y + (area.height - allocation.height) // 2)
            window.move(max(area.x, min(x, area.x + area.width - allocation.width)),
                        max(area.y, min(y, area.y + area.height - allocation.height)))

    def save_position():
        nonlocal save_source
        save_source = None
        if dragged and is_x11:
            try:
                POSITION_FILE.parent.mkdir(parents=True, exist_ok=True)
                POSITION_FILE.write_text(json.dumps(list(window.get_position())))
            except OSError:
                pass
        return False

    def moved(widget, event):
        nonlocal save_source
        if dragged and is_x11:
            if save_source:
                GLib.source_remove(save_source)
            save_source = GLib.timeout_add(250, save_position)

    def drag(widget, event):
        nonlocal dragged, drag_offset
        if event.button == 1:
            dragged = True
            if is_x11:
                wx, wy = window.get_position()
                drag_offset = (int(event.x_root) - wx, int(event.y_root) - wy)
            else:
                window.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
            return True
        return False

    def drag_motion(widget, event):
        if drag_offset is not None and is_x11:
            dx, dy = drag_offset
            window.move(int(event.x_root) - dx, int(event.y_root) - dy)
            return True
        return False

    def drag_end(widget, event):
        nonlocal drag_offset
        if event.button == 1 and drag_offset is not None:
            drag_offset = None
            return True
        return False

    def idle():
        nonlocal idle_source
        idle_source = None
        window.get_style_context().remove_class("speaking")
        text.set_width_chars(0)
        text.set_text("Listening…")
        GLib.idle_add(fit)
        return False

    handle.connect("button-press-event", drag)
    handle.connect("motion-notify-event", drag_motion)
    handle.connect("button-release-event", drag_end)
    window.connect("size-allocate", place)
    window.connect("configure-event", moved)

    def finish():
        Gtk.main_quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, finish)

    def receive(source, condition):
        nonlocal idle_source, last_value
        line = sys.stdin.readline()
        if not line:
            Gtk.main_quit()
            return False
        try:
            request = json.loads(line)
            if request["command"] == "begin":
                window.show_all()
                window.set_keep_above(True)
                GLib.idle_add(fit)
            elif request["command"] == "replace":
                value = request["text"].strip()
                if value != last_value:
                    last_value = value
                    if value:
                        window.get_style_context().add_class("speaking")
                    else:
                        window.get_style_context().remove_class("speaking")
                    text.set_width_chars(42 if value else 0)
                    text.set_text(value[-360:] if value else "Listening…")
                    if idle_source:
                        GLib.source_remove(idle_source)
                    idle_source = GLib.timeout_add(2000, idle) if value else None
                    GLib.idle_add(fit)
            else:
                raise ValueError("Unknown preview command")
            response = {"ok": True}
        except Exception as error:
            response = {"ok": False, "error": str(error)}
        print(json.dumps(response), flush=True)
        return True

    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, receive)
    try:
        Gtk.main()
    finally:
        save_position()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}), flush=True)
