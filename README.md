# Orca filaments

Change a setting across many OrcaSlicer filament presets at once, clone presets for new spools, and back everything up. Every change is shown before and after, and can be undone.

It exists because a side fan was warping PLA parts, nine presets needed the same number changed, and Orca wanted nine rounds of clicking.

- One Python file, nothing to install.
- Nothing is written until you add `--apply`, except by `--backup`, which only makes a copy.
- Presets that ship with Orca are read, never changed.

**Contents:** [Install](#install) · [First run](#first-run) · [Read the list](#read-the-list) · [Change settings](#change-settings) · [Clone a preset](#clone-a-preset) · [Back up and restore](#back-up-and-restore) · [Undo](#undo) · [Recipes](#recipes) · [All options](#all-options) · [Messages](#messages) · [How it works](#how-it-works) · [Limits](#limits)

## Install

You need Linux, Python 3.9 or newer, and OrcaSlicer with at least one filament preset of your own.

```bash
git clone https://github.com/notnullxyz/orcatools.git
cd orcatools
python3 orca_filaments.py
```

That last line lists your presets and changes nothing.

## First run

Every change follows the same four steps.

**1. Rehearse.** Say what to change and on which presets. Here, the auxiliary (side) fan goes to 20 % on every preset with "Black" in its name:

```
$ python3 orca_filaments.py --set aux-fan=20 --only Black
1 preset(s) match, 1 need changing.

Acme PLA Black
  aux-fan: 70, inherited -> 20 %
--- before: Acme PLA Black.json
+++ after:  Acme PLA Black.json
@@ -1,2 +1,5 @@
 {
+	"additional_cooling_fan_speed": [
+		"20"
+	],
 	"compatible_printers": [

Rehearsal only: 1 preset(s) would change. Nothing was written.
Add --apply to do it.
```

The second line of each preset says it in plain words. Below it are the exact lines of the file: `+` is added, `-` is removed.

**2. Quit OrcaSlicer.** It keeps presets in memory and could overwrite the change. The script refuses to write if it sees Orca running.

**3. Run the same command with `--apply`.** It backs up the whole preset folder, makes the change, reads each file back to check it, and shows the diff again:

```
Written: 1 of 1 preset(s).
This diff is saved in: /home/you/orca-preset-backups/2026-12-26_155904_756890/changes.diff
To undo it: python3 orca_filaments.py --undo --apply
Now start OrcaSlicer.
```

**4. Start OrcaSlicer** and check one of the presets.

## Read the list

```
$ python3 orca_filaments.py
Preset          Type       nozzle        bed    fan-min    fan-max    aux-fan   max-flow
Acme PETG Red   PETG         235         70^        40^        80^          -         8 
Acme PLA Black  PLA          205         48         95         95         70^         8 
Acme PLA Teal   PLA          205         48         95         95         70^        10 
Fast PLA White  PLA          220^        50^       100^       100^        80^        12 
```

| Mark | Meaning |
|---|---|
| none | Set in your own preset |
| `^` | Inherited from the preset yours is based on |
| `-` | Not set anywhere, so Orca's default applies |

Add `--type PLA` or `--only Black` to shorten the list.

## Change settings

```
python3 orca_filaments.py --set NAME=VALUE [NAME=VALUE ...] WHICH-PRESETS [--apply]
```

**The value**

| Write | Effect |
|---|---|
| `bed=55` | Sets it to 55 |
| `bed=+5` | Adds 5 to whatever each preset has now, inherited values included |
| `bed=-5` | Takes 5 off |

You can give several at once: `--set nozzle=215 bed=55 aux-fan=20`. Presets that already have the value are skipped.

**Which presets.** You have to say, so that a PLA temperature cannot end up on your PETG by accident.

| Write | Picks |
|---|---|
| `--type PLA` | Presets of exactly that material. Capitals don't matter. `PLA` does not include `PLA-CF` |
| `--only Black` | Presets with that text anywhere in the name. Capitals don't matter |
| `--type PLA --only Acme` | Presets that match both |
| `--all` | Every preset, whatever the material |

**The names**

| Name | What it is | Allowed |
|---|---|---|
| `nozzle` | Nozzle temperature after the first layer | 150 to 350 °C |
| `nozzle-first` | Nozzle temperature, first layer | 150 to 350 °C |
| `bed` | Textured PEI plate after the first layer | 0 to 130 °C |
| `bed-first` | Textured PEI plate, first layer | 0 to 130 °C |
| `smooth-bed` | Smooth plate after the first layer | 0 to 130 °C |
| `smooth-bed-first` | Smooth plate, first layer | 0 to 130 °C |
| `fan-min` | Part cooling fan on slow layers | 0 to 100 % |
| `fan-max` | Part cooling fan on quick layers | 0 to 100 % |
| `fan-off-layers` | No cooling for this many first layers | 0 to 1000 |
| `fan-full-layer` | Layer at which the part cooling fan reaches full speed | 0 to 1000 |
| `overhang-fan` | Part cooling fan on overhangs and external bridges | 0 to 100 % |
| `aux-fan` | Auxiliary (side) fan | 0 to 100 % |
| `slow-layer-time` | Layers quicker than this are slowed down | 0 to 1000 s |
| `min-speed` | Slowing down stops at this speed | 0 to 1000 mm/s |
| `flow` | Flow ratio | 0.5 to 1.5 |
| `max-flow` | Maximum volumetric speed | 0.1 to 200 mm³/s |
| `cost` | Price per kg | 0 to 1000000 |

`--settings` prints this list with Orca's own names beside it. The limits catch typing errors. They do not know what your printer or filament can take.

You also get a warning, but no refusal, when a nozzle temperature falls outside the range stored in the preset, or `fan-min` ends up above `fan-max`:

```
Acme PLA Teal
  nozzle: 205 -> 240 °C
  Warning: nozzle 240 °C is outside this preset's own range, 190 to 220 °C
```

**A setting is missing?** Add a line to `SETTINGS` near the top of the script: a short name, Orca's own name for it, the lowest and highest value, the unit, and a description. It has to be a number. If Orca stores it as a whole number, add the short name to `WHOLE` as well.

## Clone a preset

For a new spool that is nearly the same as an old one:

```
$ python3 orca_filaments.py --clone "Acme PLA Black" --to "Acme PLA Red" --colour "#C01020" --set nozzle=+5
Acme PLA Red: cloned from Acme PLA Black
  nozzle: 205 -> 210 °C
  colour: #C01020
new file: Acme PLA Red.json
new file: Acme PLA Red.info

Rehearsal only: 1 preset(s) would change. Nothing was written.
Add --apply to do it.
```

- `--clone` takes the full name, or any part of it that matches just one preset.
- `--to` is the new name. It has to be unused, and cannot contain `< > [ ] : / \ | ? * "`.
- `--colour` is optional. Keep the quotes: without them the shell treats `#` as a comment.
- `--set` is optional and works as described above.

The original is not changed.

## Back up and restore

Every `--apply` makes a backup first, so you only need `--backup` for a copy at a moment you choose, such as before an Orca update.

```bash
python3 orca_filaments.py --backup       # make one; works at any time
python3 orca_filaments.py --backups      # list them
```

```
2026-12-26_155904_756890  4 presets, before a run
2026-12-26_155905_509428  4 presets, made with --backup
```

To put one back:

| Command | Puts back |
|---|---|
| `--restore` | The newest backup |
| `--restore 2026-12-26_155904` | That one. The start of the name is enough; if several match, the newest of them is used |
| `--restore 2026-12-26_155904 --only Black` | Only the presets with "Black" in the name |

These rehearse too. Add `--apply` when the list looks right. Presets that you deleted come back. Presets that you made after the backup stay as they are.

Backups are ordinary folders in `~/orca-preset-backups/`:

```
2026-12-26_155904_756890/
├── filament/       copy of the whole preset folder from before the run
├── changes.diff    what the run changed
└── changed.json    which files it touched, for --undo
```

A backup made with `--backup` has only the `filament` folder. Old backups are never deleted for you. They are small, and you can delete the folders by hand.

## Undo

```bash
python3 orca_filaments.py --undo            # see what would be reversed
python3 orca_filaments.py --undo --apply    # reverse it
```

This reverses the most recent run, and only the files that run touched. Undoing a clone removes the clone.

- An undo is a run of its own, so undoing twice brings the change back. To go further into the past, use `--restore` with a backup name.
- If you edited one of those presets in Orca after the run, that edit goes too. The rehearsal shows it first.

**Undo or restore?** Undo for "that last change was wrong". Restore for "put things back the way they were on Tuesday".

## Recipes

```bash
# Large flat PLA parts lift on the side fan's side
python3 orca_filaments.py --set aux-fan=20 --type PLA

# One brand prints better a little hotter
python3 orca_filaments.py --set nozzle=+5 nozzle-first=+5 --only Acme

# First layers don't stick: warmer plate for the first layer only
python3 orca_filaments.py --set bed-first=+5 --type PLA

# PETG with less part cooling
python3 orca_filaments.py --set fan-min=20 fan-max=50 --type PETG

# The price went up
python3 orca_filaments.py --set cost=340 --only "Acme PLA"

# Before an Orca update
python3 orca_filaments.py --backup
```

The numbers are examples, not advice. Try a change on one preset with `--only` and print something before you give it to all of them.

## All options

| Option | Does |
|---|---|
| none | Lists the presets |
| `--settings` | Lists the names that `--set` knows |
| `--set NAME=VALUE ...` | Changes settings. Needs `--type`, `--only` or `--all` |
| `--clone PRESET --to NAME` | Copies a preset. Can take `--colour` and `--set` |
| `--backup` | Copies all presets to the backup folder |
| `--backups` | Lists the backups |
| `--restore [BACKUP]` | Puts a backup back. Can take `--only` |
| `--undo` | Reverses the most recent run |
| `--type MATERIAL` | Only this material |
| `--only TEXT` | Only presets with this text in the name |
| `--all` | Every preset |
| `--apply` | Really writes. Without it, `--set`, `--clone`, `--restore` and `--undo` only rehearse |
| `--folder PATH` | Which preset folder to use, if it is not found by itself |
| `--help` | Short version of this table |

`--color` works as well as `--colour`.

## Messages

| Message | What to do |
|---|---|
| `OrcaSlicer is running. Quit it first` | Close every Orca window and run the command again. Nothing was written |
| `Found 0 preset folders` | Orca keeps its files somewhere else, or you have no filament presets of your own yet. Give the folder with `--folder`; it ends in `user/<name>/filament` |
| `Found 2 preset folders` | Orca has one for `default` and one for each account you signed in to. Pick one of those listed with `--folder` |
| `Unsure, left alone` | The preset is based on one the script cannot find, so it cannot know the material or the current values. Change that preset in Orca |
| `Could not read Something.opc` | That file is damaged, or your Orca version packs its presets in a new way. Presets based on it show as "Unsure" |
| `matches 3 presets. It has to match exactly one` | Use more of the name with `--clone` |
| `... is not valid JSON` | One of your preset files is damaged. Restore it from a backup |
| `0 preset(s) match` | Run the list without options and check the names and types |

**The change does not show in Orca.** Restart Orca. If you opened a project file (`.3mf`), it can carry its own filament settings from when it was saved, so choose the preset again and check the number before you slice.

## How it works

A user preset stores only what differs from the preset it is based on. If you never touched the side fan, your preset does not mention it, and the value comes from a preset that shipped with Orca, or from that one's own parent. This is why searching your preset files for the setting can find nothing.

The script follows that chain to find the value in use, then writes the new one into your preset, where it takes priority. That is what happens when you change it in Orca and save.

Recent Orca versions pack the shipped presets into `system/<vendor>.opc`. The script reads those directly, checks them for damage, and refuses a layout it does not know. Where there is no `.opc` file, it reads the loose `.json` files that older versions use.

Files are written beside the original and swapped in, so a power cut cannot leave half a preset. Orca deletes preset files that it cannot read, so this is worth the trouble.

## Limits

- Linux only. The check for a running Orca relies on `/proc`.
- Filament presets only, not process or printer presets.
- Changing the side fan on nine presets has been confirmed in OrcaSlicer 2.5.4 itself, using the first version of this script. Everything else, cloning included, has been tested on copies of real presets but not yet checked inside Orca.
- The loose `.json` files of older Orca versions have only had a brief test, not a real older install.
- Presets synced to an Orca cloud account are untested. Make a backup first.
- `bed` and `smooth-bed` cover the textured PEI and smooth plates. Cool and engineering plates are not included.

## Licence

MIT. See [LICENSE](LICENSE).

Marlon van der Linde, Bureau of Empirical Praxis, marlon@arid-forge.online
