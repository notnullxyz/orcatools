#!/usr/bin/env python3
"""
Title:       Orca filaments
Author:      Marlon van der Linde, Bureau of Empirical Praxis
Email:       marlon@arid-forge.online
Licence:     MIT, see LICENSE
Revision:    1 (2026-12-26)
Description: Changes settings across many OrcaSlicer filament presets at once, clones
             presets, and backs them up. Shows every change as a diff. Orca should do
             this. Orca does not.
Slicer:      OrcaSlicer 2.5.4 on Linux, user filament presets. System presets are read,
             never written.

Usage:
  orca_filaments.py                                      list presets and main settings
  orca_filaments.py --settings                           list the settings it can change
  orca_filaments.py --set aux-fan=20 --type PLA          rehearse a change
  orca_filaments.py --set bed=+5 nozzle=215 --only Black rehearse two changes on some presets
  orca_filaments.py --clone "BMA PLA Black" --to "BMA PLA Red" --colour "#C01020"
  orca_filaments.py --backup                             copy all presets somewhere safe
  orca_filaments.py --backups                            list the backups
  orca_filaments.py --restore                            put the newest backup back
  orca_filaments.py --undo                               reverse the most recent run

--set, --clone, --restore and --undo only rehearse until you add --apply.
Quit OrcaSlicer before --apply, and start it again afterwards.
"""
import argparse
import datetime
import difflib
import json
import os
import re
import shutil
import struct
import sys
import zlib
from pathlib import Path

ORCA = Path.home() / ".config/OrcaSlicer"
BACKUPS = Path.home() / "orca-preset-backups"

# Short name: (Orca's own key, lowest, highest, unit, what it is).
# To add a setting, add a line. The key must be spelled the way Orca spells it.
SETTINGS = {
    "nozzle":          ("nozzle_temperature", 150, 350, "°C", "nozzle, after the first layer"),
    "nozzle-first":    ("nozzle_temperature_initial_layer", 150, 350, "°C", "nozzle, first layer"),
    "bed":             ("textured_plate_temp", 0, 130, "°C", "textured PEI plate, after the first layer"),
    "bed-first":       ("textured_plate_temp_initial_layer", 0, 130, "°C", "textured PEI plate, first layer"),
    "smooth-bed":      ("hot_plate_temp", 0, 130, "°C", "smooth plate, after the first layer"),
    "smooth-bed-first": ("hot_plate_temp_initial_layer", 0, 130, "°C", "smooth plate, first layer"),
    "fan-min":         ("fan_min_speed", 0, 100, "%", "part cooling fan, slow layers"),
    "fan-max":         ("fan_max_speed", 0, 100, "%", "part cooling fan, quick layers"),
    "fan-off-layers":  ("close_fan_the_first_x_layers", 0, 1000, "layers", "no cooling for the first layers"),
    "fan-full-layer":  ("full_fan_speed_layer", 0, 1000, "layer", "part cooling fan reaches full speed here"),
    "overhang-fan":    ("overhang_fan_speed", 0, 100, "%", "part cooling fan on overhangs and bridges"),
    "aux-fan":         ("additional_cooling_fan_speed", 0, 100, "%", "auxiliary (side) fan"),
    "slow-layer-time": ("slow_down_layer_time", 0, 1000, "s", "layers quicker than this are slowed down"),
    "min-speed":       ("slow_down_min_speed", 0, 1000, "mm/s", "never slow down below this"),
    "flow":            ("filament_flow_ratio", 0.5, 1.5, "", "flow ratio"),
    "max-flow":        ("filament_max_volumetric_speed", 0.1, 200, "mm³/s", "maximum volumetric speed"),
    "cost":            ("filament_cost", 0, 1000000, "per kg", "price"),
}
# Orca stores these as whole numbers. 215.5 °C is optimism.
WHOLE = {"nozzle", "nozzle-first", "bed", "bed-first", "smooth-bed", "smooth-bed-first",
         "fan-off-layers", "fan-full-layer", "overhang-fan", "aux-fan"}
LISTED = ("nozzle", "bed", "fan-min", "fan-max", "aux-fan", "max-flow")


# Reading the presets that ship with Orca.
#
# A user preset stores only what differs from its parent, so the rest has to be looked up.
# Newer Orca versions pack the shipped presets into system/<vendor>.opc. Older ones keep
# them as .json files. The .opc layout below was checked against OrcaSlicer 2.5.4.

class PackedFile:
    """Reads the values in an .opc file one after another, in the order Orca wrote them."""

    LAYOUT = 2  # Orca raises this number when the layout changes. Any other value is refused.

    def __init__(self, blob):
        magic, layout, size, checksum = struct.unpack_from("<IIQI", blob)
        self.body, self.at = blob[20:], 0
        if magic != 0x4F52435A or layout != self.LAYOUT:
            raise ValueError("packed in a layout this script does not know")
        if size != len(self.body) or checksum != zlib.crc32(self.body):
            raise ValueError("damaged file")

    def number(self, code):
        value, = struct.unpack_from("<" + code, self.body, self.at)
        self.at += struct.calcsize(code)
        return value

    def text(self):
        size = self.number("Q")
        if size > len(self.body) - self.at:
            raise ValueError("text runs past the end of the file")
        self.at += size
        return self.body[self.at - size:self.at].decode("utf-8", "replace")

    def many(self, read_one, count="Q"):
        return [read_one() for _ in range(self.number(count))]

    def scalar(self, kind):
        """One value of an Orca option type. The numbers are Orca's own.
        Orca's "not set" comes out as nan or a huge number. None of SETTINGS can be "not set"."""
        if kind in (1, 4):                                       # float, percent
            return f"{self.number('d'):.10g}"
        if kind == 2:                                            # whole number
            return str(self.number("i"))
        if kind == 3:                                            # text
            return self.text()
        if kind == 5:                                            # float or percent
            value = f"{self.number('d'):.10g}"
            return value + "%" if self.number("B") else value
        if kind in (6, 7):                                       # points
            return [self.number("d") for _ in range(2 if kind == 6 else 3)]
        if kind == 8:                                            # yes or no
            return str(self.number("B"))
        if kind == 10:                                           # list of points
            return self.many(lambda: self.scalar(6))
        if kind == 11:                                           # list of whole numbers
            return self.many(lambda: self.scalar(2))
        raise ValueError(f"unknown value type {kind}")

    def config(self, keys, kinds, choices):
        """The settings of one preset."""
        def choice():
            index = self.number("H")
            return choices[index] if index else str(self.number("i"))

        found = {}
        for _ in range(self.number("I")):
            index = self.number("H")
            kind, is_list = kinds[index] & 0x3FFF, kinds[index] & 0x4000
            if kind == 9:                                        # pick from a list
                value = self.many(choice, "I")
            elif is_list:
                value = self.many(lambda: self.scalar(kind))
            else:
                value = self.scalar(kind)
            found[keys[index]] = value
        return found

    def filaments(self):
        """Every filament preset in the file."""
        self.number("I")                                         # layout number again
        self.text(), self.text()                                 # vendor name and version
        keys = self.many(self.text)
        kinds = self.many(lambda: self.number("H"))
        choices = self.many(self.text)
        for _ in range(self.number("Q")):                        # vendors: read past them
            for _ in range(6):
                self.text()
            for _ in range(self.number("Q")):                    # printer models
                for _ in range(3):
                    self.text()
                self.number("B")
                self.text()
                for _ in range(3):
                    self.many(self.text)
                for _ in range(9):
                    self.text()
            self.many(self.text), self.many(self.text)
        for section in ("process", "filament"):
            presets = []
            for _ in range(self.number("I")):
                preset = {"name": self.text()}
                self.text()                                      # path of the original file
                preset["settings"] = self.config(keys, kinds, choices)
                preset["inherits"] = self.text()
                preset["include"] = self.many(self.text)
                for _ in range(4):                               # description and ids
                    self.text()
                preset["renamed_from"] = self.many(self.text)
                presets.append(preset)
        return presets


class Shipped:
    """The presets that came with Orca, and what their settings add up to."""

    def __init__(self, system):
        self.vendors, self.problems = {}, []
        for path in sorted(system.glob("*.opc")):
            try:
                self.add(path.stem, PackedFile(path.read_bytes()).filaments())
            except (ValueError, IndexError, struct.error) as error:
                self.problems.append(f"Could not read {path.name}: {error}")
        for folder in sorted(system.glob("*/filament")):
            if folder.parent.name not in self.vendors:
                self.add(folder.parent.name, self.loose_files(folder))

    def loose_files(self, folder):
        for path in folder.rglob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                self.problems.append(f"Could not read {path.name}")
                continue
            include = data.get("include", [])
            yield {"name": data.get("name", path.stem), "settings": data,
                   "inherits": data.get("inherits", ""),
                   "include": [include] if isinstance(include, str) else include,
                   "renamed_from": data.get("renamed_from", "").split(";")}

    def add(self, vendor, presets):
        names = self.vendors[vendor] = {}
        renamed = {}
        for preset in presets:
            names[preset["name"]] = preset
            for old in preset["renamed_from"]:
                if old.strip():
                    renamed[old.strip()] = preset
        for old, preset in renamed.items():
            names.setdefault(old, preset)

    def settings(self, name, vendor=None, depth=0):
        """All settings of a shipped preset, its own parents included. None if unknown."""
        places = [vendor, "OrcaFilamentLibrary"] if vendor else list(self.vendors)
        for place in places:
            preset = self.vendors.get(place, {}).get(name)
            if preset and depth < 20:
                total = {}
                for parent in [preset["inherits"], *preset["include"]]:
                    if parent:
                        inherited = self.settings(parent, place, depth + 1)
                        if inherited is None:
                            return None
                        total.update(inherited)
                total.update(preset["settings"])
                return total
        return None

    def knows(self, name):
        return any(name.lower() == n.lower() for names in self.vendors.values() for n in names)


# Your own presets.

class Presets:
    """The user presets in one folder, with inherited settings worked out."""

    def __init__(self, folder):
        self.folder = folder
        self.shipped = Shipped(folder.parents[2] / "system")
        self.text, self.data = {}, {}
        for path in sorted(folder.glob("*.json")):
            try:
                self.text[path.stem] = read(path)
                self.data[path.stem] = json.loads(self.text[path.stem])
            except ValueError as error:
                sys.exit(f"{path.name} is not valid JSON ({error}). Nothing was written.")

    def settings(self, name, seen=()):
        """All settings of a user preset, or None if a parent cannot be found."""
        if name not in self.data:
            return self.shipped.settings(name)
        if name in seen:
            return None
        parent = self.data[name].get("inherits", "")
        inherited = self.settings(parent, (*seen, name)) if parent else {}
        return None if inherited is None else {**inherited, **self.data[name]}


def first(value):
    """Orca wraps most values in a one-item list. Unwrap it."""
    return value[0] if isinstance(value, list) and value else value


def same(a, b):
    """True if two values are equal as numbers, so 95 and 95.0 are not a change."""
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return a == b


def parse_changes(items):
    """Turn "bed=+5" into (short name, amount, is it a nudge)."""
    changes = []
    for item in items:
        name, equals, value = item.partition("=")
        if name not in SETTINGS or not equals:
            sys.exit(f"Do not know \"{item}\". It should look like aux-fan=20. "
                     "Run with --settings to see the names.")
        if not re.fullmatch(r"[+-]?\d+(\.\d+)?", value):
            sys.exit(f"\"{value}\" is not a number I can use in {item}.")
        amount = float(value)
        if name in WHOLE and amount != int(amount):
            sys.exit(f"{name} takes whole numbers only.")
        if name in [c[0] for c in changes]:
            sys.exit(f"{name} is given twice. Pick one.")
        changes.append((name, amount, value[0] in "+-"))
    return changes


def change(preset, settings, changes, label):
    """Return a changed copy of the preset's data, and a line of plain words per change."""
    data, words = dict(preset), []
    for name, amount, nudge in changes:
        key, low, high, unit, _ = SETTINGS[name]
        before = first(settings.get(key))
        if nudge:
            try:
                amount = float(before) + amount
            except (TypeError, ValueError):
                sys.exit(f"{label}: {name} has no number to add to or subtract from. Nothing was written.")
        if not low <= amount <= high:
            sys.exit(f"{label}: {name} would become {amount:g}. "
                     f"The limits here are {low} to {high}. Nothing was written.")
        if same(before, amount):
            continue
        after = f"{round(amount, 6):.10g}"
        # One value per extruder variant, the way the preset already does it.
        pattern = data.get(key) or data.get("filament_extruder_variant")
        data[key] = [after] * (len(pattern) if isinstance(pattern, list) else 1)
        origin = "" if key in preset else ", inherited"
        words.append(f"  {name}: {'not set' if before is None else before}{origin} -> {after} {unit}".rstrip())
    return data, words


def warnings(settings):
    """Things that are allowed but probably not what anyone wants."""
    def value(key):
        try:
            return float(first(settings.get(key)))
        except (TypeError, ValueError):
            return None

    found = []
    low, high = value("nozzle_temperature_range_low"), value("nozzle_temperature_range_high")
    for name in ("nozzle", "nozzle-first"):
        heat = value(SETTINGS[name][0])
        if None not in (heat, low, high) and not low <= heat <= high:
            found.append(f"  Warning: {name} {heat:g} °C is outside this preset's own range, {low:g} to {high:g} °C")
    slow, quick = value("fan_min_speed"), value("fan_max_speed")
    if None not in (slow, quick) and slow > quick:
        found.append(f"  Warning: fan-min ({slow:g} %) is above fan-max ({quick:g} %)")
    return found


def as_text(data, like):
    """Write preset data in the same layout as the text it came from."""
    lines = like.splitlines()
    second = lines[1] if len(lines) > 1 else "\t"
    indent = second[: len(second) - len(second.lstrip())] or "\t"
    ending = like[len(like.rstrip()):]
    return json.dumps(data, indent=indent, ensure_ascii=False, sort_keys=True) + ending


# Files: reading, writing, backing up, undoing.

def read(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def read_or_none(path):
    return read(path) if path.exists() else None


def put(path, text):
    """Write or remove one file. Written beside it, then swapped in, so a power cut
    cannot leave half a preset. Orca deletes presets it cannot read, so this matters."""
    if text is None:
        path.unlink()
        return
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    if path.exists():
        shutil.copymode(path, temporary)
    os.replace(temporary, path)


def diff(old, new, name):
    """Before and after of one file: minus for lines that go, plus for lines that come."""
    if old is None or new is None:
        return f"{'new file' if old is None else 'removed'}: {name}"
    return "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), f"before: {name}",
                                          f"after:  {name}", lineterm="", n=1))


def orca_is_running():
    """True if any running program is called orca-slicer or orcaslicer-something."""
    for process in Path("/proc").glob("[0-9]*"):
        names = []
        try:
            names.append((process / "comm").read_text())
            names.append(os.path.basename(os.readlink(process / "exe")))
        except OSError:
            pass  # it exited, or it belongs to someone else
        if any(re.sub("[-_]", "", n.lower()).startswith("orcaslicer") for n in names):
            return True
    return False


def back_up(folder):
    backup = BACKUPS / datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    shutil.copytree(folder, backup / "filament")
    print(f"Backup of the whole folder: {backup}\n")
    return backup


def carry_out(folder, plan, apply):
    """Show a plan, and with apply also do it. A plan is a list of
    (heading, [(file name, old text, new text)]), where None means "no such file"."""
    def show(heading, files):
        return "\n".join([heading, *(diff(old, new, name) for name, old, new in files), ""])

    if not plan:
        print("Nothing to change.")
        return
    if not apply:
        print("\n".join(show(*step) for step in plan))
        print(f"Rehearsal only: {len(plan)} preset(s) would change. Nothing was written.")
        print("Add --apply to do it.")
        return
    if orca_is_running():
        sys.exit("OrcaSlicer is running. Quit it first, then run this again. Nothing was written.")

    backup = back_up(folder)
    names = [name for _, files in plan for name, _, _ in files]
    (backup / "changed.json").write_text(json.dumps(names, indent=1, ensure_ascii=False), encoding="utf-8")
    done = []
    try:
        for heading, files in plan:
            for name, _, new in files:
                put(folder / name, new)
                if read_or_none(folder / name) != new:
                    raise OSError(f"{name} did not read back as written")
            done.append(show(heading, files))
    finally:
        text = "\n".join(done)
        (backup / "changes.diff").write_text(text, encoding="utf-8")
        print(text)
        print(f"Written: {len(done)} of {len(plan)} preset(s).")
        print(f"This diff is saved in: {backup / 'changes.diff'}")
        print(f"To undo it: python3 {sys.argv[0]} --undo --apply")
    print("Now start OrcaSlicer.")


def put_back(folder, backup, names, apply):
    """Return the named files to the way they are in a backup."""
    plan = {}
    for name in names:
        now, before = read_or_none(folder / name), read_or_none(backup / "filament" / name)
        if now != before:
            plan.setdefault(Path(name).stem, []).append((name, now, before))
    print(f"From backup: {backup}\n")
    carry_out(folder, [(f"{preset}: {'put back' if files[0][2] is not None else 'removed again'}", files)
                       for preset, files in plan.items()], apply)


# The jobs.

def matching(presets, args):
    """The presets that --type and --only pick, and those whose material is a mystery."""
    chosen, unsure = [], []
    for name in presets.data:
        if args.only and args.only.lower() not in name.lower():
            continue
        settings = presets.settings(name)
        if settings is None:
            unsure.append(name)
        elif not args.type or str(first(settings.get("filament_type"))).upper() == args.type.upper():
            chosen.append((name, settings))
    return chosen, unsure


def report_unsure(presets, unsure):
    for name in unsure:
        print(f"Unsure, left alone: {name} (cannot find its parent \"{presets.data[name].get('inherits')}\")")
    for problem in presets.shipped.problems:
        print(problem)
    if unsure or presets.shipped.problems:
        print()


def list_presets(presets, args):
    chosen, unsure = matching(presets, args)
    width = max([len(name) for name, _ in chosen] + [6])
    print("  ".join(["Preset".ljust(width), "Type".ljust(6), *(n.rjust(9) for n in LISTED)]))
    for name, settings in chosen:
        cells = []
        for setting in LISTED:
            key = SETTINGS[setting][0]
            value = first(settings.get(key))
            cells.append(("-" if value is None else f"{value}{' ' if key in presets.data[name] else '^'}").rjust(9))
        print("  ".join([name.ljust(width), str(first(settings.get("filament_type"))).ljust(6), *cells]))
    print("\n^ inherited from the parent preset.  - not set anywhere, so Orca's default applies.\n")
    report_unsure(presets, unsure)


def list_settings():
    for name, (key, low, high, unit, meaning) in SETTINGS.items():
        print(f"{name:<17} {meaning}, {low} to {high} {unit}".rstrip() + f"  [{key}]")
    print("\nUse them as aux-fan=20 to set a value, or bed=+5 and bed=-5 to nudge it.")


def set_presets(presets, args):
    changes = parse_changes(args.set)
    chosen, unsure = matching(presets, args)
    report_unsure(presets, unsure)
    plan = []
    for name, settings in chosen:
        if presets.data[name].get("from") != "User":
            print(f"Not marked as a user preset, left alone: {name}")
            continue
        data, words = change(presets.data[name], settings, changes, name)
        if words:
            heading = "\n".join([name, *words, *warnings({**settings, **data})])
            plan.append((heading, [(f"{name}.json", presets.text[name], as_text(data, presets.text[name]))]))
    print(f"{len(chosen)} preset(s) match, {len(plan)} need changing.\n")
    carry_out(presets.folder, plan, args.apply)


def clone_preset(presets, args):
    matches = [n for n in presets.data if n == args.clone] or \
              [n for n in presets.data if args.clone.lower() in n.lower()]
    if len(matches) != 1:
        sys.exit(f"\"{args.clone}\" matches {len(matches)} presets. It has to match exactly one."
                 + "".join(f"\n  {n}" for n in matches))
    source, new = matches[0], args.to
    if new != new.strip() or not new or new[0] == "." or re.search(r'[<>\[\]:/\\|?*"\x00-\x1f]', new):
        sys.exit("The new name has a character, a leading dot or an outer space that a preset name cannot have.")
    if new.lower() in (n.lower() for n in presets.data) or presets.shipped.knows(new):
        sys.exit(f"There is already a preset called \"{new}\". Pick another name.")
    if args.colour and not re.fullmatch(r"#[0-9A-Fa-f]{6}", args.colour):
        sys.exit("The colour should look like \"#C01020\", with the quotes.")

    data, words = dict(presets.data[source]), []
    if args.set:
        settings = presets.settings(source)
        if settings is None:
            sys.exit(f"Cannot find the parent of \"{source}\", so --set cannot be used with this clone.")
        data, words = change(data, settings, parse_changes(args.set), new)
        words += warnings({**settings, **data})
    data["name"], data["filament_settings_id"], data["from"] = new, [new], "User"
    if args.colour:
        data["default_filament_colour"] = [args.colour.upper()]
        words.append(f"  colour: {args.colour.upper()}")
    files = [(f"{new}.json", None, as_text(data, presets.text[source]))]

    # The .info file ties a preset to Orca's cloud. The clone must not claim to be the original.
    info = read_or_none(presets.folder / f"{source}.info")
    if info is not None:
        info = re.sub(r"(?m)^setting_id = .*$", "setting_id = ", info)
        info = re.sub(r"(?m)^updated_time = .*$", "updated_time = 0", info)
        files.append((f"{new}.info", None, info))
    carry_out(presets.folder, [("\n".join([f"{new}: cloned from {source}", *words]), files)], args.apply)


def list_backups():
    found = sorted(BACKUPS.glob("*/filament"))
    for folder in found:
        run = folder.parent / "changed.json"
        what = "before a run" if run.exists() else "made with --backup"
        print(f"{folder.parent.name}  {len(list(folder.glob('*.json')))} presets, {what}")
    print(f"\n{len(found)} backup(s) in {BACKUPS}")


def restore(folder, args):
    """Put every preset in a backup back. Presets made since then are left alone."""
    found = sorted(b.parent for b in BACKUPS.glob("*/filament") if b.parent.name.startswith(args.restore))
    if not found:
        sys.exit("No such backup. Run with --backups to see them.")
    names = [p.name for p in sorted((found[-1] / "filament").iterdir())
             if p.suffix in (".json", ".info") and args.only.lower() in p.stem.lower()]
    put_back(folder, found[-1], names, args.apply)


def undo(folder, args):
    """Reverse the most recent run. Only the files that run touched are changed."""
    runs = sorted(BACKUPS.glob("*/changed.json"))
    if not runs:
        sys.exit(f"No runs to undo in {BACKUPS}.")
    put_back(folder, runs[-1].parent, json.loads(runs[-1].read_text(encoding="utf-8")), args.apply)


def find_folder(given):
    """The filament preset folder. It is called "default" unless you are signed in to Orca."""
    if given:
        folder = given.expanduser().resolve()
    else:
        found = [f for f in sorted(ORCA.glob("user/*/filament")) if any(f.glob("*.json"))]
        if len(found) != 1:
            sys.exit(f"Found {len(found)} preset folders in {ORCA}/user. Say which one with --folder."
                     + "".join(f"\n  {f}" for f in found))
        folder = found[0].resolve()
    if not folder.is_dir():
        sys.exit(f"Preset folder not found: {folder}")
    if folder.name != "filament" or folder.parents[1].name != "user":
        sys.exit(f"{folder} is not a user filament folder. It should end in user/<name>/filament.")
    return folder


def main():
    parser = argparse.ArgumentParser(description="Change, clone and back up OrcaSlicer filament presets.",
                                     epilog="Nothing is written without --apply, except by --backup.")
    job = parser.add_argument_group("what to do (nothing given: list the presets)")
    job.add_argument("--set", nargs="+", metavar="NAME=VALUE", help="change settings, for example aux-fan=20 bed=+5")
    job.add_argument("--clone", metavar="PRESET", help="copy a preset; needs --to, can take --colour and --set")
    job.add_argument("--backup", action="store_true", help="copy all presets to the backup folder")
    job.add_argument("--backups", action="store_true", help="list the backups")
    job.add_argument("--restore", nargs="?", const="", metavar="BACKUP", help="put a backup back; newest if not named")
    job.add_argument("--undo", action="store_true", help="reverse the most recent run")
    job.add_argument("--settings", action="store_true", help="list the settings that --set knows")
    pick = parser.add_argument_group("which presets")
    pick.add_argument("--type", default="", metavar="MATERIAL", help="only this material, for example PLA")
    pick.add_argument("--only", default="", metavar="TEXT", help="only presets with TEXT in the name")
    pick.add_argument("--all", action="store_true", help="every preset, whatever the material")
    more = parser.add_argument_group("details")
    more.add_argument("--apply", action="store_true", help="really write the changes")
    more.add_argument("--to", metavar="NAME", help="name of the clone")
    more.add_argument("--colour", "--color", metavar="#RRGGBB", help="colour of the clone")
    more.add_argument("--folder", type=Path, help="preset folder, if it is not found by itself")
    args = parser.parse_args()

    jobs = [args.set and not args.clone, args.clone, args.backup, args.backups,
            args.restore is not None, args.undo, args.settings]
    if sum(map(bool, jobs)) > 1:
        parser.error("one job at a time, please")
    if bool(args.clone) != (args.to is not None):
        parser.error("--clone and --to go together")
    if args.colour and not args.clone:
        parser.error("--colour only works with --clone")
    if args.clone and (args.type or args.only or args.all):
        parser.error("--clone takes one preset, so --type, --only and --all do not apply")
    if args.set and not args.clone and not (args.type or args.only or args.all):
        parser.error("say which presets: --type PLA, --only TEXT, or --all if you mean it")
    if args.all and (args.type or args.only):
        parser.error("--all does not go with --type or --only")
    if args.type and args.restore is not None:
        parser.error("--restore can use --only, but not --type")
    if args.undo and (args.type or args.only):
        parser.error("--undo reverses the whole run, so it takes no --type or --only")
    if args.apply and not (args.set or args.clone or args.restore is not None or args.undo):
        parser.error("--apply needs something to apply")

    if args.settings:
        return list_settings()
    if args.backups:
        return list_backups()
    folder = find_folder(args.folder)
    if args.backup:
        back_up(folder)
    elif args.restore is not None:
        restore(folder, args)
    elif args.undo:
        undo(folder, args)
    elif args.clone:
        clone_preset(Presets(folder), args)
    elif args.set:
        set_presets(Presets(folder), args)
    else:
        list_presets(Presets(folder), args)


if __name__ == "__main__":
    main()
