#!/usr/bin/python3
"""Launch Ghostty with a new-tab button immediately after its narrow tabs.

GTK CSS cannot reparent widgets. GLib resource overlays let us adjust the
installed UI templates without rebuilding Ghostty or modifying system files.
Extract the installed templates each launch so package updates are picked up.
"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


GHOSTTY = "/usr/bin/ghostty"
ADWAITA = "/usr/lib/libadwaita-1.so.0"
# Ghostty versions its UI templates (ui/1.4/window.ui, ui/1.5/...), and the
# overlay must name the exact path the binary loads, so it is looked up.
WINDOW_UI_PATTERN = re.compile(r"/com/mitchellh/ghostty/ui/(\d+(?:\.\d+)*)/window\.ui")
TAB_BAR_UI = "/org/gnome/Adwaita/ui/adw-tab-bar.ui"


def extract(binary, resource):
    return ET.fromstring(subprocess.check_output(
        ["gresource", "extract", binary, resource], text=True,
    ))


def window_ui():
    listing = subprocess.check_output(["gresource", "list", GHOSTTY], text=True)
    found = [(tuple(int(part) for part in match.group(1).split(".")), match.group(0))
             for match in map(WINDOW_UI_PATTERN.fullmatch, listing.split()) if match]
    if not found:
        raise ValueError(f"no window.ui template in {GHOSTTY}")
    return max(found)[1]


def property_value(widget, name, value):
    prop = widget.find(f"property[@name='{name}']")
    if prop is None:
        prop = ET.SubElement(widget, "property", {"name": name})
    prop.text = value


def write_overlay(root, target):
    ET.indent(root)
    content = ET.tostring(root, encoding="unicode", xml_declaration=True)
    if target.exists() and target.read_text() == content:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as file:
        file.write(content)
        temporary = Path(file.name)
    temporary.replace(target)


def prepare_overlays():
    window_resource = window_ui()
    window = extract(GHOSTTY, window_resource)
    bar = window.find(".//object[@id='tab_bar']")
    start = bar.find("child[@type='start']/object")
    end = bar.find("child[@type='end']/object")
    for child in list(start.findall("child")):
        if child.find("object[@class='AdwSplitButton']") is not None:
            start.remove(child)

    new_tab = ET.Element("child")
    button = ET.SubElement(new_tab, "object", {"class": "GtkButton"})
    style = ET.SubElement(button, "style")
    for name in ("flat", "new-tab-button"):
        ET.SubElement(style, "class", {"name": name})
    for name, value in {
        "icon-name": "list-add-symbolic",
        "tooltip-text": "New Tab",
        "action-name": "win.new-tab",
        "can-focus": "false",
        "focus-on-click": "false",
    }.items():
        property_value(button, name, value)

    # The spacer expands after '+', leaving the existing menu at the far right.
    spacer = ET.Element("child")
    property_value(ET.SubElement(spacer, "object", {"class": "GtkBox"}), "hexpand", "True")
    first_child = list(end).index(end.find("child"))
    end.insert(first_child, new_tab)
    end.insert(first_child + 1, spacer)

    adwaita = extract(ADWAITA, TAB_BAR_UI)
    scroller = adwaita.find(".//object[@id='scrolled_window']")
    property_value(scroller, "hexpand", "False")
    property_value(scroller, "propagate-natural-width", "True")

    cache_root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = cache_root / "ghostty" / "tabbar-overlays"
    cache.mkdir(parents=True, exist_ok=True)
    window_path = cache / "window.ui"
    adwaita_path = cache / "adw-tab-bar.ui"
    write_overlay(window, window_path)
    write_overlay(adwaita, adwaita_path)
    return f"{window_resource}={window_path}:{TAB_BAR_UI}={adwaita_path}"


def main():
    args = sys.argv[1:]
    if args and (args[0].startswith("+") or args[0] in ("--help", "--version")):
        os.execv(GHOSTTY, [GHOSTTY, *args])
    env = os.environ.copy()
    inherited_overlays = env.get("G_RESOURCE_OVERLAYS", "")
    try:
        overlays = prepare_overlays()
    except (OSError, subprocess.SubprocessError, ET.ParseError, AttributeError, ValueError) as error:
        print(f"Ghostty tab layout unavailable; using the standard layout: {error}", file=sys.stderr)
        os.execv(GHOSTTY, [GHOSTTY, *args])
    if args == ["--prepare-only"]:
        print(overlays)
        return
    env["G_RESOURCE_OVERLAYS"] = ":".join(filter(None, (overlays, inherited_overlays)))
    # Keep this app's layout overrides out of shells and programs they launch.
    os.execve(GHOSTTY, [GHOSTTY, f"--env=G_RESOURCE_OVERLAYS={inherited_overlays}", *args], env)


if __name__ == "__main__":
    main()
