"""The backlog-kit command: one subcommand per step. Each reads and writes CSV, so every
step can be checked, and corrected by hand, before the next.

    backlog-kit inventory FOLDER -o inventory.csv [--previous old.csv] [--md5]
    backlog-kit check inventory.csv --spec specs/meap-example.yaml -o issues.csv
    backlog-kit dupes inventory.csv -o duplicates.csv
    backlog-kit match inventory.csv --metadata sheet.xlsx --map maps/meap-example.yaml
    backlog-kit apply FOLDER duplicates.csv [--do] [--delete]
    backlog-kit package FOLDER --metadata sheet.xlsx --map maps/meap-example.yaml -o packages/
        [--as manifests] [--base-url https://server/packages/]
    backlog-kit fix FOLDER --inventory inventory.csv --spec spec.yaml [--metadata --map]
    backlog-kit fix FOLDER --apply fixes.csv [--metadata --map] [--do]
    backlog-kit baseline set inventory.csv [--note ...]   then later:
    backlog-kit baseline compare inventory.csv   and   backlog-kit baseline record changes.csv
    backlog-kit app [--port 8765] [--no-browser]   (the same, in a page in your browser)
"""

import argparse
import sys
from pathlib import Path

from backlog_kit import __version__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="backlog-kit",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"backlog-kit {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inventory", help="every file in a folder, in a CSV")
    p.add_argument("folder", type=Path)
    p.add_argument("-o", "--out", type=Path, default=Path("inventory.csv"))
    p.add_argument(
        "--previous",
        type=Path,
        help="an earlier inventory: unchanged files keep their hashes instead of being read again",
    )
    p.add_argument("--md5", action="store_true", help="MD5 as well as SHA-256")
    p.add_argument("--no-hash", action="store_true", help="skip checksums (a quick look)")

    p = sub.add_parser("check", help="an inventory against a spec")
    p.add_argument("inventory", type=Path)
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("-o", "--out", type=Path, default=Path("issues.csv"))

    p = sub.add_parser("dupes", help="files with the same contents")
    p.add_argument("inventory", type=Path)
    p.add_argument("-o", "--out", type=Path, default=Path("duplicates.csv"))

    p = sub.add_parser("match", help="an inventory against a metadata spreadsheet")
    p.add_argument("inventory", type=Path)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--column", help="the column naming each row's file(s)")
    p.add_argument(
        "--map", type=Path, help="a column map: the file column, file count and object naming"
    )
    p.add_argument("--ignore-extension", action="store_true")
    p.add_argument("--kind", action="append", help="only these kinds (image, audio, video...)")
    p.add_argument("-o", "--out", type=Path, default=Path("orphans.csv"))

    p = sub.add_parser("apply", help="carry out reviewed decisions (dry run unless --do)")
    p.add_argument("folder", type=Path)
    p.add_argument("decisions", type=Path)
    p.add_argument("--do", action="store_true", help="actually do it")
    p.add_argument(
        "--delete", action="store_true", help="delete removals instead of moving them to _removed/"
    )
    p.add_argument("--log", type=Path, help="where to write the log (default: next to the CSV)")

    p = sub.add_parser(
        "package", help="objects for Merritt: zips, or object manifests, with METS and MODS"
    )
    p.add_argument("folder", type=Path)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--map", type=Path, required=True)
    p.add_argument("--inventory", type=Path, help="reuse its checksums and formats")
    p.add_argument(
        "--base-url", help="the web address the packages will be served from, for the manifests"
    )
    p.add_argument("-o", "--out", type=Path, default=Path("packages"))
    p.add_argument(
        "--as",
        dest="form",
        choices=["zips", "manifests"],
        default="zips",
        help="zips (default), or a folder and object manifest per object, so Merritt checks "
        "every file's checksum on ingest",
    )

    p = sub.add_parser(
        "fix",
        help="fixes for what check found: propose them, then apply the ones you approve",
        description="Without --apply: writes fixes.csv, the fixes that can be made safely, the "
        "ones needing a tool, and what to do by hand. Put yes in the approve column of the "
        "fixes you want, then run again with --apply fixes.csv (a dry run until you add --do). "
        "Every change is recorded in history.csv as a PREMIS event.",
    )
    p.add_argument("folder", type=Path, help="the batch folder")
    p.add_argument("--inventory", type=Path, help="the inventory check was run on")
    p.add_argument("--spec", type=Path, help="the spec check was run against")
    p.add_argument("--metadata", type=Path, help="the metadata sheet, for page numbers and names")
    p.add_argument("--map", type=Path, help="the column map for the sheet")
    p.add_argument("-o", "--out", type=Path, default=Path("fixes.csv"))
    p.add_argument("--apply", type=Path, metavar="FIXES_CSV", help="apply the approved fixes")
    p.add_argument("--history", type=Path, help="where to record changes (default: beside "
                   "the fixes CSV)")  # fmt: skip
    p.add_argument("--do", action="store_true", help="make the changes; without it, a dry run")

    p = sub.add_parser(
        "baseline",
        help="the state a batch started from, and every change since, accounted for",
        description="set: freeze an inventory as the batch's baseline (a new one needs "
        "--reason; the old one is kept). compare: every change since, and whether the history "
        "accounts for it, into changes.csv. record: the changes in changes.csv described in "
        "its type, description and program columns go into the history (undescribed ones as "
        "observed).",
    )
    p.add_argument("action", choices=["set", "compare", "record"])
    p.add_argument("csv", type=Path, help="an inventory (set, compare) or changes.csv (record)")
    p.add_argument("--dir", type=Path, help="where the baseline and history are kept "
                   "(default: the CSV's folder)")  # fmt: skip
    p.add_argument("--note", default="", help="set: what this state is")
    p.add_argument("--reason", default="", help="set: why a new baseline (if there is one)")
    p.add_argument("-o", "--out", type=Path, help="compare: where to write the changes")

    p = sub.add_parser("app", help="the steps in a page in your browser, on this computer")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="print the address; don't open it")

    a = ap.parse_args(argv)
    try:
        return _run(a)
    except FileNotFoundError as exc:
        print(f"backlog-kit: can't find {exc.filename}", file=sys.stderr)
    except PermissionError as exc:
        print(f"backlog-kit: not allowed to read or write {exc.filename}", file=sys.stderr)
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"backlog-kit: {exc}", file=sys.stderr)
    return 2


def _run(a) -> int:
    if a.command == "inventory":
        from backlog_kit import inventory

        if not a.folder.is_dir():
            raise FileNotFoundError(2, "no such folder", str(a.folder))
        inventory.run(a.folder, a.out, a.previous, a.md5, a.no_hash)
    elif a.command == "check":
        from backlog_kit import check

        counts = check.run(a.inventory, a.spec, a.out)
        return 1 if any(sev == "error" for sev, _ in counts) else 0
    elif a.command == "dupes":
        from backlog_kit import dupes

        dupes.run(a.inventory, a.out)
    elif a.command == "match":
        from backlog_kit import match

        if not (a.column or a.map):
            raise ValueError("match needs --column or --map")
        match.run(
            a.inventory, a.metadata, a.column, a.out, a.ignore_extension, a.kind, map_path=a.map
        )
    elif a.command == "apply":
        from backlog_kit import apply

        stamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
        log = a.log or a.decisions.with_name(f"{a.decisions.stem}.applied-{stamp}.csv")
        result = apply.run(a.folder, a.decisions, log, do=a.do, delete=a.delete)
        return 1 if result["failed"] else 0
    elif a.command == "package":
        from backlog_kit import package

        package.run(a.folder, a.metadata, a.map, a.out, a.inventory, a.base_url, form=a.form)
    elif a.command == "fix":
        from backlog_kit import fixes

        if a.apply:
            history = a.history or a.apply.parent / "history.csv"
            r = fixes.apply(a.folder, a.apply, history, do=a.do, sheet=a.metadata,
                            map_path=a.map, out_dir=a.apply.parent)  # fmt: skip
            if not a.do:
                print(f"A dry run: nothing changed. Run again with --do to make "
                      f"{r['would do']} change{'s' if r['would do'] != 1 else ''}.")  # fmt: skip
            return 1 if r["failed"] else 0
        if not (a.inventory and a.spec):
            raise ValueError("fix needs --inventory and --spec (or --apply FIXES_CSV)")
        fixes.propose(a.inventory, a.spec, a.out, sheet=a.metadata, map_path=a.map)
    elif a.command == "baseline":
        from backlog_kit import baseline
        from backlog_kit.csvio import read as csvio_read

        where = a.dir or a.csv.parent
        history = where / "history.csv"
        if a.action == "set":
            baseline.establish(a.csv, where, note=a.note, reason=a.reason, history=history)
        elif a.action == "compare":
            result = baseline.reconcile(where, a.csv, history)
            if result is None:
                raise ValueError(f"there's no baseline in {where}: set one first")
            out = a.out or where / "changes.csv"
            baseline.write_changes(result, out)
            c = result["counts"]
            print(f"{result['total']} change{'s' if result['total'] != 1 else ''} since the "
                  f"baseline of {result['meta']['set_at']}: {c['verified']} made by backlog-kit, "
                  f"{c['reported']} described, {c['observed']} recorded without a description, "
                  f"{c['unrecorded']} not recorded; see {out}")  # fmt: skip
            return 1 if c["unrecorded"] else 0
        else:
            rows = [r for r in csvio_read(a.csv) if r.get("status") == "unrecorded"]
            n = baseline.record(rows, history)
            print(f"{n} change{'s' if n != 1 else ''} recorded in {history}")
    elif a.command == "app":
        from backlog_kit import app

        return app.main(a.port, open_browser=not a.no_browser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
