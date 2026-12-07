#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""w3xmpq command-line interface.

Exit codes: 0 = ok, 1 = partial (some files failed), 2 = fatal error.
"""

import argparse
import json
import os
import sys

from . import __version__
from .core.extract import (extract_archive, load_listfile, open_archive,
                           scan_archive)
from .core.layered import load_profile, resolve_member
from .core.diff import diff_archives
from .core.batch import batch_extract
from .core.mpq_write import rebuild_map
from .core.w3x_header import is_w3x, parse_header
from .core.report import build_report, render_report
from .core.safety import scan_safety, render_safety
from .core.mdx2fbx import (DEFAULT_MAX_GEOSETS, DEFAULT_MAX_INDICES,
                           DEFAULT_MAX_VERTICES, Mdx2FbxError,
                           convert_mdx_to_fbx, read_archive_member)

FLAGS_SHORT = [(0x80000000, "E"),      # EXISTS
               (0x00000200, "Z"),      # COMPRESS
               (0x00010000, "K"),      # ENCRYPTED
               (0x01000000, "S"),      # SINGLE_UNIT
               (0x04000000, "C"),      # SECTOR_CRC
               (0x00040000, "P")]      # SPARSE


def _flags_str(flags):
    return "".join(c for bit, c in FLAGS_SHORT if flags & bit) or "-"


def _die(e):
    print("error: %s" % e, file=sys.stderr)
    sys.exit(2)


def _print_json(obj):
    print(json.dumps(obj, indent=1))


def _archive_meta(arch, path):
    h = arch.header
    return dict(path=os.path.abspath(path),
                format_version=h['format_version'],
                sector_size=512 << h['sector_size_shift'],
                hash_table_entries=h['hash_table_entries'],
                block_table_entries=h['block_table_entries'])


def cmd_open(args):
    try:
        arch = open_archive(args.archive)
    except Exception as e:
        _die(e)
    meta = _archive_meta(arch, args.archive)
    meta['files_existing'] = sum(1 for b in arch.block_table
                                 if b.flags & 0x80000000 and b.archived_size)
    arch.file.close()
    if args.json:
        _print_json(meta)
        return 0
    print("MPQ archive: %s" % args.archive)
    print("  format version      %d" % meta['format_version'])
    print("  sector size         %d bytes" % meta['sector_size'])
    print("  hash table entries  %d" % meta['hash_table_entries'])
    print("  block table entries %d" % meta['block_table_entries'])
    print("  files (existing)    %d" % meta['files_existing'])
    return 0


def cmd_resolve(args):
    """Resolve one path through an ordered stack of archives and folders."""
    sources = []
    if args.profile:
        try:
            profile = load_profile(args.profile)
        except Exception as e:
            _die(e)
        sources.extend(profile['sources'])
    sources.extend(args.source or [])
    if not sources:
        _die("resolve needs at least one --source or a --profile")

    try:
        report = resolve_member(args.member, sources, all_hits=args.all,
                                include_data=bool(args.out))
    except Exception as e:
        _die(e)

    if args.out and report['resolved']:
        data = report['resolved'].pop('data', None)
        if data is not None:
            outdir = os.path.dirname(os.path.abspath(args.out))
            if outdir and not os.path.isdir(outdir):
                os.makedirs(outdir, exist_ok=True)
            with open(args.out, 'wb') as handle:
                handle.write(data)

    printable = dict(report)
    printable['hits'] = [
        {k: v for k, v in hit.items() if k != 'data'}
        for hit in report['hits']]
    if printable['resolved'] is not None:
        printable['resolved'] = {
            k: v for k, v in printable['resolved'].items() if k != 'data'}

    if args.json:
        _print_json(printable)
    elif printable['resolved']:
        hit = printable['resolved']
        print("%s -> source[%d] %s (%s, %d bytes)"
              % (printable['member'], hit['source_index'], hit['source'],
                 hit['kind'], hit['size']))
        print("sha256 %s" % hit['sha256'])
        if args.all and len(printable['hits']) > 1:
            print("other hits:")
            for other in printable['hits'][1:]:
                print("  source[%d] %s" % (other['source_index'], other['source']))
    else:
        print("%s not found in %d sources"
              % (printable['member'], printable['source_count']))
    return 0 if printable['found'] else 1


def cmd_list(args):
    try:
        entries = scan_archive(args.archive)
    except Exception as e:
        _die(e)
    rows = [dict(block=e['block'], name=e['name'], size=e['size'],
                 archived=e['archived_size'], flags=_flags_str(e['flags']),
                 sha256=e['sha256'], status=e['status'],
                 name_source=e.get('name_source'),
                 key_method=e.get('key_method'))
            for e in entries
            if args.failed or e['status'] == 'ok']
    if args.json:
        _print_json(rows)
        return 0
    print("%-6s %-20s %10s %10s %-5s %-7s %-7s %s"
          % ("BLOCK", "NAME", "SIZE", "ARCHIVED", "FLAGS", "NAME-SRC",
             "KEY", "SHA256[:12]"))
    for r in rows:
        print("%-6d %-20s %10d %10d %-5s %-7s %-7s %s"
              % (r['block'], (r['name'] or "?")[:20], r['size'],
                 r['archived'], r['flags'],
                 (r['name_source'] or "-")[:7],
                 (r['key_method'] or "-")[:7],
                 (r['sha256'] or "")[:12]))
    return 0


def _banner(path):
    """One-line map header banner for .w3x files (empty for plain MPQs)."""
    if not is_w3x(path):
        return
    try:
        h = parse_header(path)
    except Exception:
        return
    size = os.path.getsize(path)
    print("target : %s (%.2f MB)" % (os.path.basename(path),
                                     size / 1048576.0))
    print('header : "%s" by %s · %s · %dx%d tiles'
          % (h['name'] or "?", h['author'] or "?", h['tileset_name'],
             h['width'], h['height']))
    print()


def cmd_extract(args):
    if not args.quiet:
        _banner(args.archive)
    listfile = load_listfile(args.listfile) if args.listfile else None
    try:
        manifest = extract_archive(args.archive, args.outdir,
                                   pattern=args.filter,
                                   verbose=not args.quiet,
                                   listfile=listfile)
    except Exception as e:
        _die(e)
    ok = sum(1 for m in manifest if m['status'] == 'ok')
    failed = sum(1 for m in manifest if m['status'] == 'FAILED')
    if args.quiet:
        print("%d/%d" % (ok, len(manifest)))
    if args.json:
        _print_json(manifest)
    return 1 if failed else 0


def cmd_diff(args):
    try:
        result = diff_archives(args.archive_a, args.archive_b)
    except Exception as e:
        _die(e)
    if args.json:
        _print_json(result)
        return 0
    ma, mb = result['meta_a'], result['meta_b']
    print("A: %s  (%d ok, %d failed)" % (ma['path'], ma['ok'], ma['failed']))
    print("B: %s  (%d ok, %d failed)" % (mb['path'], mb['ok'], mb['failed']))
    print()
    print("identical files : %d" % result['common'])
    print("changed         : %d" % len(result['changed']))
    for c in result['changed'][:20]:
        print("   ~ %-20s %9d -> %9d bytes"
              % (c['name'][:20], c['size_a'], c['size_b']))
    print("only in A       : %d" % len(result['only_a']))
    for e in result['only_a'][:20]:
        print("   - %-20s %9d bytes  %s"
              % ((e['name'] or "?")[:20], e['size'], e['sha256'][:12]))
    print("only in B       : %d" % len(result['only_b']))
    for e in result['only_b'][:20]:
        print("   + %-20s %9d bytes  %s"
              % ((e['name'] or "?")[:20], e['size'], e['sha256'][:12]))
    return 0


def cmd_batch(args):
    try:
        index = batch_extract(args.root, args.outdir, pattern=args.filter)
    except Exception as e:
        _die(e)
    ok = sum(1 for r in index if r['status'] == 'ok')
    partial = sum(1 for r in index if r['status'] == 'partial')
    errors = sum(1 for r in index if r['status'] == 'error')
    if args.json:
        _print_json(index)
    else:
        print("\nBatch complete: %d archives (%d ok, %d partial, %d errors)"
              % (len(index), ok, partial, errors))
        print("index: %s" % os.path.join(args.outdir, 'index.csv'))
    return 1 if (partial or errors) else 0


def cmd_rebuild(args):
    try:
        names = rebuild_map(args.archive, args.out)
    except Exception as e:
        _die(e)
    print("Rebuilt %s — %d files, standard unencrypted MPQ" %
          (args.out, len(names)))
    print("World Editor should now be able to open it.")
    return 0


def cmd_report(args):
    try:
        rep = build_report(args.archive)
    except Exception as e:
        _die(e)
    if args.json:
        _print_json(rep)
    else:
        print(render_report(rep))
    return 0


def cmd_scan(args):
    try:
        res = scan_safety(args.archive)
    except Exception as e:
        _die(e)
    if args.json:
        _print_json(res)
    else:
        print(render_safety(res))
    return 0


def cmd_blp(args):
    """Convert a Warcraft III texture to an image file."""
    from .core.blp import BlpError, open_blp
    try:
        with open(args.texture, "rb") as fh:
            blp = open_blp(fh.read())
    except (OSError, BlpError) as e:
        _die(e)
    out = args.out
    ext = os.path.splitext(out)[1].lower()
    try:
        if blp.is_jpeg:
            if ext in (".jpg", ".jpeg"):
                # The JPEG flavour is stored as a real JPEG stream once
                # the split frame header is stitched back together.
                blob = blp.jpeg_bytes(args.level)
            else:
                blob = _jpeg_to_png(blp.jpeg_bytes(args.level), args.level)
        else:
            blob = blp.png_bytes(args.level)
        with open(out, "wb") as fh:
            fh.write(blob)
    except (OSError, BlpError, ValueError) as e:
        _die(e)
    mip = blp.mipmaps[args.level] if blp.mipmaps else None
    size = "%dx%d" % (mip.width, mip.height) if mip else "?"
    print("Wrote %s — %s, %d mipmap level(s), %s encoding"
          % (out, size, len(blp.mipmaps), blp.kind.upper()))
    return 0


def cmd_objects(args):
    """Decode a war3map object-data file (w3u/w3t/w3a/w3b/w3d/w3q/w3h)."""
    from .core.objectdata import (KIND_LABELS, ObjectDataError,
                                  parse_object_data)
    try:
        with open(args.file, "rb") as fh:
            data = fh.read()
    except OSError as e:
        _die(e)
    try:
        od = parse_object_data(data, kind=args.kind, name=args.file)
    except ObjectDataError as e:
        _die(e)

    info = od.verify()
    if args.verify:
        if args.json:
            _print_json(info)
        else:
            print("%s — %s, version %d"
                  % (args.file, KIND_LABELS[od.kind], od.version))
            print("  original objects : %d" % info["original_objects"])
            print("  custom objects   : %d" % info["custom_objects"])
            print("  modifications    : %d" % info["modifications"])
            print("  trailing bytes   : %d" % info["trailing_bytes"])
            print("  complete         : %s" % ("yes" if info["complete"] else "NO"))
        return 0 if info["complete"] else 1

    objects = od.find(args.id) if args.id else od.objects
    if args.limit:
        objects = objects[:args.limit]

    names = {}
    if args.metadata:
        from .core.slk import SlkError, load_field_names, load_westrings
        try:
            strings = load_westrings(
                os.path.join(args.metadata, "UI", "WorldEditStrings.txt"))
            names = load_field_names(args.metadata, od.kind, strings=strings)
        except SlkError as e:
            _die(e)
        if not names:
            print("warning: no field names found under %s" % args.metadata,
                  file=sys.stderr)

    if args.json:
        if names:
            for obj in objects:
                for mod in obj["mods"]:
                    mod["field"] = names.get(mod["id"])
        _print_json(dict(info, objects=objects))
        return 0

    print("%s — %s, version %d" % (args.file, KIND_LABELS[od.kind], od.version))
    print("%d original + %d custom object(s), %d modification(s)"
          % (info["original_objects"], info["custom_objects"],
             info["modifications"]))
    if not info["complete"]:
        print("warning: %d trailing byte(s) were not consumed"
              % info["trailing_bytes"])
    for obj in objects:
        label = obj["original_id"]
        if obj["custom_id"]:
            label = "%s -> %s" % (label, obj["custom_id"])
        print()
        print("%s  (%d modification%s)"
              % (label, len(obj["mods"]), "" if len(obj["mods"]) == 1 else "s"))
        for mod in obj["mods"]:
            prefix = ""
            if mod["level"] is not None:
                prefix = "lvl %-2d " % mod["level"]
                if mod["column"]:
                    prefix += "col %-2d " % mod["column"]
            name = names.get(mod["id"], "")
            if len(name) > 36:
                name = name[:35] + "\u2026"
            print("   %-4s %-36s %-6s %s= %s"
                  % (mod["id"], name, mod["type"], prefix,
                     _fmt_value(mod["value"])))
    if not objects:
        print("no object matched %r" % args.id)
        return 1
    return 0


def _default_fbx_output(source, member):
    base = str(member or source).replace("\\", "/").rsplit("/", 1)[-1]
    stem = os.path.splitext(base)[0] or "model"
    return os.path.join(os.getcwd(), stem + ".fbx")


def cmd_mdx2fbx(args):
    """Export bounded static MDX geometry to FBX plus a JSON sidecar."""
    texture_map = None
    if args.texture_map:
        try:
            with open(args.texture_map, "r", encoding="utf-8") as fh:
                texture_map = json.load(fh)
        except (OSError, ValueError) as e:
            _die("bad --texture-map: %s" % e)
        if not isinstance(texture_map, dict):
            _die("--texture-map must be a JSON object")

    source_info = {}
    try:
        if args.member:
            data, member = read_archive_member(args.source, args.member)
            if data is None:
                _die("model member not found in %s: %s"
                     % (args.source, args.member))
            source_info = {"kind": "archive-member",
                           "archive": args.source,
                           "member": member}
        else:
            with open(args.source, "rb") as fh:
                data = fh.read()
            source_info = {"kind": "file", "file": args.source}
    except (OSError, Mdx2FbxError) as e:
        _die(e)

    out = args.out or _default_fbx_output(args.source, args.member)
    write_sidecar = not args.no_sidecar
    sidecar = args.sidecar or (out + ".json") if write_sidecar else None
    try:
        report = convert_mdx_to_fbx(
            data, out, sidecar_path=sidecar, texture_map=texture_map,
            max_vertices=args.max_vertices, max_indices=args.max_indices,
            max_geosets=args.max_geosets, write_sidecar=write_sidecar,
            source_info=source_info)
    except (OSError, Mdx2FbxError, ValueError) as e:
        _die(e)

    if args.json:
        _print_json(report)
        return 0
    model = report["model"]
    print("Wrote %s — %d geoset(s), %d vertices, %d triangles"
          % (out, model["included_geosets"], model["vertex_count"],
             model["triangle_count"]))
    if sidecar:
        print("Sidecar: %s" % sidecar)
    if report["truncated"]:
        print("warning: model exceeded export limits; see sidecar",
              file=sys.stderr)
    return 0


def _fmt_value(value):
    if isinstance(value, str):
        text = value.replace("\r", "\\r").replace("\n", "\\n")
        if len(text) > 96:
            text = text[:93] + "..."
        return '"%s"' % text
    if isinstance(value, float):
        return ("%.6g" % value)
    return str(value)


def _jpeg_to_png(jpeg_bytes, level=0):
    """Convert a JPEG stream to PNG (needs Pillow)."""
    try:
        import io
        from PIL import Image
    except ImportError:
        raise ValueError(
            "converting this texture to PNG needs Pillow "
            "(pip install Pillow) — or save it as .jpg instead")
    im = Image.open(io.BytesIO(jpeg_bytes))
    if im.mode == "CMYK":
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def build_parser():
    ap = argparse.ArgumentParser(
        prog="w3xmpq",
        description="w3xmpq — open any MPQ archive or Warcraft III map. "
                    "Recovers encrypted files without a listfile or keys, "
                    "and exports static MDX models to FBX.")
    ap.add_argument("--version", action="version",
                    version="w3xmpq %s" % __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    po = sub.add_parser("open", help="print archive info (no extraction)")
    po.add_argument("archive")
    po.add_argument("--json", action="store_true", help="machine output")
    po.set_defaults(func=cmd_open)

    pres = sub.add_parser(
        "resolve",
        help="resolve one path through an ordered stack of archives/folders",
        description="Read one logical path through sources in order. The first "
                    "hit wins and every hit reports its source and SHA-256.")
    pres.add_argument("member", help="logical WC3 path, e.g. Scripts\\common.j")
    pres.add_argument("--source", action="append", metavar="PATH",
                      help="archive or folder; repeat to build a stack")
    pres.add_argument("--profile", metavar="JSON",
                      help="reusable source stack; --source entries are "
                           "appended after it")
    pres.add_argument("--all", action="store_true",
                      help="report every hit instead of stopping at the first")
    pres.add_argument("-o", "--out", metavar="FILE",
                      help="write the resolved bytes to FILE")
    pres.add_argument("--json", action="store_true", help="machine output")
    pres.set_defaults(func=cmd_resolve)

    pl = sub.add_parser("list", help="list recovered files (no writing)")
    pl.add_argument("archive")
    pl.add_argument("--json", action="store_true")
    pl.add_argument("--failed", action="store_true",
                    help="include FAILED entries")
    pl.set_defaults(func=cmd_list)

    pe = sub.add_parser("extract", help="extract every recoverable file")
    pe.add_argument("archive")
    pe.add_argument("-o", "--outdir", default="w3xmpq_out",
                    help="output directory (default: ./w3xmpq_out)")
    pe.add_argument("-f", "--filter", metavar="REGEX",
                    help="extract only files whose name matches")
    pe.add_argument("-q", "--quiet", action="store_true",
                    help="only print the final count")
    pe.add_argument("--json", action="store_true",
                    help="print manifest as JSON")
    pe.add_argument("--listfile", metavar="FILE",
                    help="extra known filenames (one per line) for "
                         "hash-probing non-WC3 archives")
    pe.set_defaults(func=cmd_extract)

    pd = sub.add_parser("diff", help="compare two archives by content")
    pd.add_argument("archive_a")
    pd.add_argument("archive_b")
    pd.add_argument("--json", action="store_true")
    pd.set_defaults(func=cmd_diff)

    pb = sub.add_parser("batch", help="extract every archive under a folder")
    pb.add_argument("root")
    pb.add_argument("-o", "--outdir", default="w3xmpq_batch_out")
    pb.add_argument("-f", "--filter", metavar="REGEX")
    pb.add_argument("--json", action="store_true")
    pb.set_defaults(func=cmd_batch)

    pr = sub.add_parser("report",
                        help="deprotection report: how is this map locked?")
    pr.add_argument("archive")
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=cmd_report)

    ps = sub.add_parser("scan",
                        help="map safety scan: JASS stats + suspicious "
                             "patterns (for review, not a verdict)")
    ps.add_argument("archive")
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_scan)

    pb2 = sub.add_parser("rebuild",
                         help="rewrite a (protected) map as a standard, "
                              "unencrypted MPQ World Editor can open")
    pb2.add_argument("archive")
    pb2.add_argument("-o", "--out", required=True,
                     help="output .w3x path")
    pb2.set_defaults(func=cmd_rebuild)

    pblp = sub.add_parser("blp",
                          help="convert a Warcraft III .blp texture to PNG/JPEG")
    pblp.add_argument("texture", help="path to a .blp file")
    pblp.add_argument("-o", "--out", required=True,
                      help="output image path (.png or .jpg)")
    pblp.add_argument("--level", type=int, default=0,
                      help="mipmap level to export (0 = full size)")
    pblp.set_defaults(func=cmd_blp)

    pm = sub.add_parser(
        "mdx2fbx",
        help="export static MDX geometry to FBX + JSON sidecar",
        description="Convert one Warcraft III .mdx to ASCII FBX 7.4 with "
                    "rest-pose geometry, normals, first UV set and texture "
                    "path references. Animation and skinning are not applied.",
        epilog=(
            "Agent examples:\n"
            "  w3xmpq mdx2fbx Footman.mdx -o Footman.fbx --json\n"
            "  w3xmpq mdx2fbx War3.mpq \"Units\\Human\\Footman\\Footman.mdx\" \\\n"
            "      -o Footman.fbx --json\n"
            "  w3xmpq mdx2fbx Footman.mdx -o Footman.fbx \\\n"
            "      --texture-map textures.json --json\n"
            "\n"
            "textures.json maps MDX paths to exported image paths, e.g.:\n"
            "  {\"Textures\\\\footman.blp\": \"textures/footman.png\"}\n"
            "\n"
            "Every run writes <out>.fbx.json with counts, hashes and an "
            "explicit unresolved[] list."),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    pm.add_argument("source",
                    help="loose .mdx file, or MPQ/.w3x archive when MEMBER is given")
    pm.add_argument("member", nargs="?",
                    help="MPQ member path inside SOURCE "
                         "(e.g. Units\\Human\\Footman\\Footman.mdx)")
    pm.add_argument("-o", "--out", help="output .fbx path (default: <model>.fbx)")
    pm.add_argument("--sidecar", metavar="FILE",
                    help="JSON report path (default: <out>.fbx.json)")
    pm.add_argument("--no-sidecar", action="store_true",
                    help="do not write the JSON sidecar")
    pm.add_argument("--texture-map", metavar="JSON",
                    help="JSON object mapping MDX texture paths to exported "
                         "image paths")
    pm.add_argument("--max-vertices", type=int, default=DEFAULT_MAX_VERTICES,
                    help="vertex budget (default: %(default)s)")
    pm.add_argument("--max-indices", type=int, default=DEFAULT_MAX_INDICES,
                    help="index budget (default: %(default)s)")
    pm.add_argument("--max-geosets", type=int, default=DEFAULT_MAX_GEOSETS,
                    help="geoset budget (default: %(default)s)")
    pm.add_argument("--json", action="store_true",
                    help="print the report as JSON instead of a summary")
    pm.set_defaults(func=cmd_mdx2fbx)

    pg = sub.add_parser("gui",
                        help="launch the graphical interface (needs PySide6)")
    pg.add_argument("archive", nargs="?", help="archive to open on start")
    pg.set_defaults(func=cmd_gui)

    pobj = sub.add_parser(
        "objects",
        help="decode a war3map object-data file (w3u/w3t/w3a/w3b/w3d/w3q/w3h)")
    pobj.add_argument("file", help="an extracted war3map.w3a / .w3u / ...")
    pobj.add_argument("--kind", choices=sorted(("w3u", "w3t", "w3a", "w3b",
                                               "w3d", "w3q", "w3h")),
                      help="override the kind inferred from the file name")
    pobj.add_argument("--id", help="only show objects with this fourcc id")
    pobj.add_argument("--limit", type=int, default=0,
                      help="stop after N objects (0 = all)")
    pobj.add_argument("--json", action="store_true", help="machine output")
    pobj.add_argument("--metadata", metavar="DIR",
                      help="folder holding Units/ and Doodads/ metadata .slk "
                           "files (extracted from War3x.mpq); resolves field "
                           "ids to English names")
    pobj.add_argument("--verify", action="store_true",
                      help="only report counts and whether the file parsed "
                           "completely")
    pobj.set_defaults(func=cmd_objects)

    return ap


def cmd_gui(args):
    try:
        from .gui.main_window import main as gui_main
    except ImportError:
        _die("the GUI needs PySide6:  pip install PySide6")
    argv = [args.archive] if args.archive else []
    return gui_main(argv)


def _no_args_welcome():
    """Friendly screen when launched without arguments (e.g. double-click).

    Instead of argparse's error + instant exit (the console window just
    flashes), show what the tool can do and pause so the window stays open.
    """
    print("w3xmpq %s — open any MPQ archive or Warcraft III map" % __version__)
    print("No listfile, no keys, no editor required.")
    print()
    print("This is a command-line tool. Open a terminal (cmd or PowerShell),")
    print("then run it from that folder, for example:")
    print()
    print('  w3xmpq open   "C:\\path\\to\\map.w3x"          # archive info')
    print('  w3xmpq resolve Scripts\\common.j --source map.w3x '
          '--source War3.mpq  # layered lookup')
    print('  w3xmpq list   "C:\\path\\to\\map.w3x"          # file table')
    print('  w3xmpq extract "C:\\path\\to\\map.w3x" -o out/  # extract all')
    print('  w3xmpq report "C:\\path\\to\\map.w3x"          # how is it locked?')
    print('  w3xmpq scan   "C:\\path\\to\\map.w3x"          # safety scan')
    print('  w3xmpq diff   old.w3x new.w3x               # compare versions')
    print('  w3xmpq objects war3map.w3a                 # decode ability data')
    print('  w3xmpq mdx2fbx Footman.mdx -o Footman.fbx  # static model export')
    print('  w3xmpq batch  "C:\\path\\to\\maps\\" -o out/     # bulk extraction')
    print('  w3xmpq gui    "C:\\path\\to\\map.w3x"          # graphical UI')
    print()
    print("Prefer a window over a terminal? Get the GUI binary from the")
    print("releases page (w3xmpq-gui.exe) or run:  w3xmpq gui")
    print("Or drag a .w3x/.mpq file onto w3xmpq.exe in File Explorer while")
    print("holding nothing — Windows passes the file path as an argument.")
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            input("Press Enter to exit...")
    except Exception:
        pass
    return 0


def main(argv=None):
    if argv is None and len(sys.argv) == 1:
        return _no_args_welcome()
    args = build_parser().parse_args(argv)
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
