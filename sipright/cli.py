"""The sipright command (SIPright): one subcommand per step. Each reads and writes CSV, so every
step can be checked, and corrected by hand, before the next.

    sipright inventory FOLDER -o inventory.csv [--previous old.csv] [--md5]
    sipright check inventory.csv --spec profiles/meap/spec.yaml -o issues.csv
        [--metadata sheet.csv --map map.yaml]   (when the rules depend on the material)
    sipright dupes inventory.csv -o duplicates.csv
    sipright match inventory.csv --metadata sheet.xlsx --map profiles/meap/map.yaml
    sipright apply FOLDER duplicates.csv [--do] [--delete]
    sipright package FOLDER --metadata sheet.xlsx --map profiles/meap/map.yaml -o packages/
        [--as manifests|archivematica] [--base-url https://server/packages/]
    sipright fix FOLDER --inventory inventory.csv --spec spec.yaml [--metadata --map]
    sipright fix FOLDER --apply fixes.csv [--metadata --map] [--do]
    sipright baseline set inventory.csv [--note ...]   then later:
    sipright baseline compare inventory.csv   and   sipright baseline record changes.csv
    sipright profile list | show DIR | duplicate PROFILE --as NAME | pin PROFILE DIR [--reason]
    sipright outstanding DIR   (the issues in check's results, and how each will be resolved)
    sipright decide ISSUE --dir DIR --as producer|fix|decision --reason "..."
        | --accept --reason "..." | --recommended | --split FILE...
    sipright request DIR [--sent] [--remind-on YYYY-MM-DD]
    sipright producer list | add ID --name "..." | edit ID | retire ID --reason "..."
    sipright submission DIR [--producer ID] [--contact ...] [--origin ...] [--reviewer ...]
    sipright app [--port 8765] [--no-browser]   (the same, in a page in your browser)

Where a step takes --spec or --map, --profile NAME gives both from a policy profile; and a
results folder with a pinned profile (sipright profile pin) always uses that one.
"""

import argparse
import sys
from pathlib import Path

from sipright import __version__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="sipright",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"sipright {__version__}")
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
    p.add_argument("--spec", type=Path)
    p.add_argument("--profile", help="a policy profile's name or folder, in place of --spec")
    p.add_argument(
        "--metadata",
        type=Path,
        help="the metadata sheet, for profiles whose rules depend on the material",
    )
    p.add_argument("--map", type=Path, help="the column map that reads that sheet")  # fmt: skip
    p.add_argument("--producer", help="who sent it: an ID from the producers list")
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
    p.add_argument("--profile", help="a policy profile's name or folder, in place of --map")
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
        "package",
        help="objects for Merritt (zips, or object manifests, with METS and MODS), or as "
        "Archivematica transfers",
    )
    p.add_argument("folder", type=Path)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--map", type=Path)
    p.add_argument("--profile", help="a policy profile's name or folder, in place of --map")
    p.add_argument("--inventory", type=Path, help="reuse its checksums and formats")
    p.add_argument(
        "--base-url", help="the web address the packages will be served from, for the manifests"
    )
    p.add_argument("-o", "--out", type=Path, default=Path("packages"))
    p.add_argument(
        "--as",
        dest="form",
        choices=["zips", "manifests", "archivematica"],
        default="zips",
        help="zips (default), or a folder and object manifest per object, so Merritt checks "
        "every file's checksum on ingest; or archivematica: a standard transfer per object, "
        "with Dublin Core, checksums and the history as PREMIS for Archivematica to import",
    )
    p.add_argument(
        "--override",
        metavar="REASON",
        default="",
        help="package objects on hold (open issues in outstanding.csv) anyway, for this reason",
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
    p.add_argument("--profile", help="a policy profile's name or folder, for --spec and --map")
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

    p = sub.add_parser(
        "profile",
        help="policy profiles: a spec and column map, bundled, and pinned to a batch",
        description="list: the profiles there are. show DIR: the profile a results folder is "
        "pinned to, and whether it has changed since. duplicate PROFILE --as NAME: a copy to "
        "change, in your profiles folder. pin PROFILE DIR: hold the batch whose results are in "
        "DIR to this profile from now on (changing profiles needs --reason).",
    )
    p.add_argument("action", choices=["list", "show", "duplicate", "pin"])
    p.add_argument("args", nargs="*", help="show: DIR; duplicate: PROFILE; pin: PROFILE DIR")
    p.add_argument("--as", dest="name", help="duplicate: the new profile's name")
    p.add_argument("--reason", default="", help="pin: why the batch is changing profiles")

    p = sub.add_parser(
        "outstanding",
        help="the issues check found, grouped, and how each will be resolved",
        description="Writes outstanding.csv in DIR (check's results): one row per file per "
        "issue, each issue resolved by a request to the producer, a safe fix, or a curatorial "
        "decision. While outstanding.csv is there, package holds every object with an open "
        "issue.",
    )
    p.add_argument("dir", type=Path, help="the results folder (issues.csv, fixes.csv...)")
    p.add_argument("--spec", type=Path, help="the spec (default: the pinned profile's)")
    p.add_argument("--profile", help="a policy profile's name or folder, in place of --spec")
    p.add_argument("-o", "--out", type=Path)

    p = sub.add_parser("decide", help="record a decision about an issue in outstanding.csv")
    p.add_argument("issue")
    p.add_argument("--dir", type=Path, default=Path("."), help="the results folder")
    p.add_argument("--as", dest="as_", choices=["producer", "fix", "decision"],
                   help="change how the issue is resolved (needs --reason)")  # fmt: skip
    p.add_argument("--accept", action="store_true", help="accept it as it is (needs --reason)")
    p.add_argument("--recommended", action="store_true", help="take the recommended option")
    p.add_argument("--split", nargs="+", default=[], metavar="FILE",
                   help="move these files into an issue of their own")  # fmt: skip
    p.add_argument("--file", dest="files", action="append", default=[],
                   help="only for this file of the issue (again for more)")  # fmt: skip
    p.add_argument("--reason", default="")
    p.add_argument("--by", default="", help="who decided (default: the submission's reviewer)")
    p.add_argument("--spec", type=Path)
    p.add_argument("--profile")

    p = sub.add_parser(
        "request",
        help="draft the requests to the content producer, for you to send",
        description="Writes request.md in DIR from the open issues resolved by the producer. "
        "SIPright doesn't send it: send it yourself, then run again with --sent to record "
        "that it went.",
    )
    p.add_argument("dir", type=Path)
    p.add_argument("--sent", action="store_true", help="record that the request was sent")
    p.add_argument("--remind-on", metavar="YYYY-MM-DD", help="when to follow up")
    p.add_argument("-o", "--out", type=Path)
    p.add_argument("--by", default="")
    p.add_argument("--spec", type=Path)
    p.add_argument("--profile")

    p = sub.add_parser("producer", help="the producers list: stable IDs for who sends what")
    p.add_argument("action", choices=["list", "add", "edit", "retire"])
    p.add_argument("id", nargs="?")
    p.add_argument("--name", help="the preferred name")
    p.add_argument("--other-name", action="append", default=[], help="another name it goes by")
    p.add_argument("--contact")
    p.add_argument("--notes")
    p.add_argument("--reason", default="", help="retire: why")

    p = sub.add_parser("submission", help="a submission's record: producer, reviewer, status")
    p.add_argument("dir", type=Path)
    p.add_argument("--producer", help="an ID from the producers list")
    p.add_argument("--contact", help="who to write to, if not the producer's contact")
    p.add_argument("--origin", help="where it came from: a delivery, a drive, a transfer")
    p.add_argument("--reviewer")

    p = sub.add_parser("app", help="the steps in a page in your browser, on this computer")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="print the address; don't open it")

    a = ap.parse_args(argv)
    try:
        return _run(a)
    except FileNotFoundError as exc:
        print(f"sipright: can't find {exc.filename}", file=sys.stderr)
    except PermissionError as exc:
        print(f"sipright: not allowed to read or write {exc.filename}", file=sys.stderr)
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"sipright: {exc}", file=sys.stderr)
    return 2


def _rules(a, folder=None) -> None:
    """--spec and --map from --profile; or, when the results folder has a pinned profile,
    from that, since a batch is held to the rules it started with."""
    from sipright import profiles

    if getattr(a, "profile", None):
        prof = profiles.find(a.profile)
        if hasattr(a, "spec") and not a.spec:
            a.spec = prof.spec
        if hasattr(a, "map") and not a.map:
            a.map = prof.map
    pinned, meta = profiles.pinned(folder) if folder is not None else (None, None)
    if pinned is None:
        return
    given = [getattr(a, k, None) for k in ("spec", "map")]
    if any(g and Path(g).resolve().parent != pinned.path for g in given):
        print(f"sipright: {folder} is pinned to {meta['name']} v{meta['version']}; using "
              "that (see sipright profile show)", file=sys.stderr)  # fmt: skip
    if hasattr(a, "spec"):
        a.spec = pinned.spec
    if hasattr(a, "map"):
        a.map = pinned.map


def _results(a) -> Path | None:
    """The folder a step's results are kept in, where a pinned profile would be."""
    if a.command in ("check", "match"):
        return a.inventory.parent
    if a.command == "package":
        return a.inventory.parent if a.inventory else None
    if a.command == "fix":
        src = a.apply or a.inventory
        return src.parent if src else None
    if a.command == "outstanding":
        return a.dir
    if a.command in ("decide", "request"):
        return a.dir
    return None


def _run(a) -> int:
    if a.command in ("check", "match", "package", "fix", "outstanding", "decide", "request"):
        _rules(a, _results(a))
    if a.command == "inventory":
        from sipright import inventory

        if not a.folder.is_dir():
            raise FileNotFoundError(2, "no such folder", str(a.folder))
        inventory.run(a.folder, a.out, a.previous, a.md5, a.no_hash)
    elif a.command == "check":
        from sipright import check

        if not a.spec:
            raise ValueError("check needs --spec or --profile")
        if a.producer:
            from sipright import submission

            submission.update(a.out.parent, producer=a.producer)
        counts = check.run(a.inventory, a.spec, a.out, metadata=a.metadata, map_path=a.map)
        return 1 if any(sev == "error" for sev, _ in counts) else 0
    elif a.command == "dupes":
        from sipright import dupes

        dupes.run(a.inventory, a.out)
    elif a.command == "match":
        from sipright import match

        if not (a.column or a.map):
            raise ValueError("match needs --column or --map")
        match.run(
            a.inventory, a.metadata, a.column, a.out, a.ignore_extension, a.kind, map_path=a.map
        )
    elif a.command == "apply":
        from sipright import apply

        stamp = __import__("datetime").datetime.now().strftime("%Y%m%d-%H%M%S")
        log = a.log or a.decisions.with_name(f"{a.decisions.stem}.applied-{stamp}.csv")
        result = apply.run(a.folder, a.decisions, log, do=a.do, delete=a.delete)
        return 1 if result["failed"] else 0
    elif a.command == "package":
        from sipright import package

        if not a.map:
            raise ValueError("package needs --map, or a --profile with a column map")
        hold, results = None, a.inventory.parent if a.inventory else None
        if results and (results / "outstanding.csv").is_file():
            from sipright import resolve

            hold = resolve.hold(resolve.gather(results, resolve.spec_for(results)))
        elif a.override:
            raise ValueError("--override needs --inventory, in a results folder with "
                             "outstanding.csv")  # fmt: skip
        r = package.run(a.folder, a.metadata, a.map, a.out, a.inventory, a.base_url,
                        form=a.form, hold=hold, override=a.override)  # fmt: skip
        if r.get("overridden"):
            from sipright import submission

            for o in r["overridden"]:
                for issue in o["issues"]:
                    submission.decide(results, issue, "override", reason=a.override,
                                      detail=f"packaged {o['object']}")  # fmt: skip
    elif a.command == "fix":
        from sipright import fixes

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
        from sipright import baseline
        from sipright.csvio import read as csvio_read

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
                  f"baseline of {result['meta']['set_at']}: {c['verified']} made by SIPright, "
                  f"{c['reported']} described, {c['observed']} recorded without a description, "
                  f"{c['unrecorded']} not recorded; see {out}")  # fmt: skip
            return 1 if c["unrecorded"] else 0
        else:
            rows = [r for r in csvio_read(a.csv) if r.get("status") == "unrecorded"]
            n = baseline.record(rows, history)
            print(f"{n} change{'s' if n != 1 else ''} recorded in {history}")
    elif a.command == "profile":
        return _profile(a)
    elif a.command == "outstanding":
        from sipright import resolve

        rows = resolve.run(a.dir, a.spec, a.out)
        return 1 if any(r["status"] in resolve.OPEN for r in rows) else 0
    elif a.command == "decide":
        from sipright import resolve

        d = resolve.decide(a.dir, a.issue, as_=a.as_, accept=a.accept,
                           recommended=a.recommended, split=a.split, files=a.files,
                           reason=a.reason, by=a.by, spec_path=a.spec)  # fmt: skip
        what = {
            "resolution": f"now resolved by {d['resolution']}",
            "accept": "accepted as it is",
            "recommended": "recommended option taken",
            "split": f"split: {d['files'].replace(';', ', ')} now {d['detail']}",
        }[d["action"]]
        print(f"{a.issue}: {what}; recorded in {a.dir / 'decisions.csv'}")
        resolve.run(a.dir, a.spec, log=lambda *_: None)
    elif a.command == "request":
        from sipright import resolve

        resolve.request(a.dir, a.out, sent=a.sent, remind_on=a.remind_on, by=a.by,
                        spec_path=a.spec)  # fmt: skip
        if (a.dir / "outstanding.csv").is_file():
            resolve.run(a.dir, a.spec, log=lambda *_: None)
    elif a.command == "producer":
        return _producer(a)
    elif a.command == "submission":
        from sipright import submission

        rec = submission.update(a.dir, producer=a.producer, contact=a.contact, origin=a.origin,
                                reviewer=a.reviewer)  # fmt: skip
        for k in submission.KEYS:
            if rec.get(k):
                print(f"{k:13} {rec[k]}")
    elif a.command == "app":
        from sipright import app

        return app.main(a.port, open_browser=not a.no_browser)
    return 0


def _producer(a) -> int:
    from sipright import producers

    if a.action != "list" and not a.id:
        raise ValueError(f"producer {a.action} needs an ID")
    if a.action == "list":
        known = producers.load()
        for pid, e in sorted(known.items()):
            flag = "  (retired)" if e.get("retired") else ""
            others = f"  also {', '.join(e['other_names'])}" if e.get("other_names") else ""
            print(f"{pid:20}  {e.get('name', '')}{others}{flag}")
        print(f"{len(known)} producer{'s' if len(known) != 1 else ''}, in {producers.path()}")
        return 0
    if a.action == "add":
        e = producers.add(a.id, a.name, a.other_name, a.contact or "", a.notes or "")
    elif a.action == "edit":
        e = producers.edit(a.id, name=a.name, other_names=a.other_name, contact=a.contact,
                           notes=a.notes)  # fmt: skip
    else:
        e = producers.retire(a.id, a.reason)
    print(f"{e['id']}: {e.get('name', '')}" + ("  (retired)" if e.get("retired") else ""))
    return 0


def _profile(a) -> int:
    from sipright import profiles

    need = {"list": 0, "show": 1, "duplicate": 1, "pin": 2}[a.action]
    if len(a.args) != need:
        raise ValueError(f"profile {a.action} takes {need} argument{'s' if need != 1 else ''}")
    if a.action == "list":
        problems: list = []
        for p in profiles.available(problems):
            kind = "built in" if p.builtin else "yours"
            print(f"{p.label():48}  {kind:8}  {p.path}")
        for folder, why in problems:
            print(f"Can't use {folder}: {why}", file=sys.stderr)
        print(f"Your profiles are kept in {profiles.user_dir()}")
        return 1 if problems else 0
    elif a.action == "show":
        st = profiles.status(Path(a.args[0]))
        if st is None:
            print(f"No profile is pinned in {a.args[0]}")
            return 1
        print(f"{st['name']} v{st['version']}, pinned {st['pinned_at']} by {st['pinned_by']}")
        print(f"  from {st['source']}")
        notes = {
            "same": "  unchanged since it was pinned",
            "changed": f"  it has changed since (now v{(st['latest'] or {}).get('version')}); "
            "pin it again, with a reason, to use the new rules",
            "missing": "  the profile it came from is no longer there; the pinned copy is used",
            "unreadable": "  the profile it came from can no longer be read",
            "altered": "  the pinned copy has been edited by hand since it was pinned",
        }
        print(notes[st["state"]])
    elif a.action == "duplicate":
        if not a.name:
            raise ValueError("profile duplicate needs --as NAME")
        new = profiles.duplicate(profiles.find(a.args[0]), a.name)
        print(f"{new.label()}, based on {new.based_on}, is in\n  {new.path}")
        print(f"Your profiles are kept in {profiles.user_dir()}, apart from the built-in ones; "
              "edit its spec.yaml and map.yaml there.")  # fmt: skip
    else:
        out = Path(a.args[1])
        profiles.pin(profiles.find(a.args[0]), out, history=out / "history.csv", reason=a.reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
