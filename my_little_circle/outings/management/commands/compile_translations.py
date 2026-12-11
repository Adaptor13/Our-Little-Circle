"""Compile locale/*/LC_MESSAGES/django.po into .mo files, in pure Python.

Django's own ``compilemessages`` shells out to GNU gettext's ``msgfmt``, which
isn't installed on Windows dev machines or PythonAnywhere. The catalogs here
are small and hand-maintained, so this command reads the .po format directly
and writes the standard GNU .mo layout that Python's ``gettext`` (and so
Django) loads.

    manage.py compile_translations           # (re)write every .mo
    manage.py compile_translations --check   # exit 1 if any .mo is stale

Supported .po features: comments, ``#, fuzzy`` (skipped), ``msgctxt``,
``msgid_plural`` / ``msgstr[n]``, multi-line strings and C escapes. Entries
with an empty translation are left out, so gettext falls back to English.
"""

import ast
import struct
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class PoSyntaxError(ValueError):
    pass


def _unquote(token, path, line_no):
    token = token.strip()
    if len(token) < 2 or not (token.startswith('"') and token.endswith('"')):
        raise PoSyntaxError(f"{path}:{line_no}: expected a quoted string, got {token!r}")
    # A .po string is a C string literal; Python's literal syntax is a superset
    # for the escapes gettext emits (\n \t \" \\).
    try:
        return ast.literal_eval(token)
    except (SyntaxError, ValueError) as exc:
        raise PoSyntaxError(f"{path}:{line_no}: bad string {token!r}") from exc


def parse_po(text, path="<po>"):
    """Return a list of entries: dicts with msgctxt, msgid, msgid_plural, msgstr (list), fuzzy."""
    entries = []
    entry = None
    field = None  # (name, index) of the string the next continuation line extends
    fuzzy = False

    def finish():
        nonlocal entry, fuzzy
        if entry is not None and "msgid" in entry:
            entry["fuzzy"] = fuzzy
            entries.append(entry)
        entry, fuzzy = None, False

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            finish()
            field = None
            continue
        if line.startswith("#"):
            if entry is not None and "msgstr" in entry:
                finish()
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            continue
        if line.startswith('"'):
            if entry is None or field is None:
                raise PoSyntaxError(f"{path}:{line_no}: string continuation without a keyword")
            name, index = field
            value = _unquote(line, path, line_no)
            if index is None:
                entry[name] += value
            else:
                entry[name][index] += value
            continue
        keyword, _, rest = line.partition(" ")
        if keyword in ("msgctxt", "msgid") and entry is not None and "msgstr" in entry:
            finish()
        if entry is None:
            entry = {"msgctxt": None, "msgid_plural": None}
        if keyword in ("msgctxt", "msgid", "msgid_plural"):
            entry[keyword] = _unquote(rest, path, line_no)
            field = (keyword, None)
        elif keyword == "msgstr":
            entry["msgstr"] = [_unquote(rest, path, line_no)]
            field = ("msgstr", 0)
        elif keyword.startswith("msgstr[") and keyword.endswith("]"):
            index = int(keyword[7:-1])
            strings = entry.setdefault("msgstr", [])
            while len(strings) <= index:
                strings.append("")
            strings[index] = _unquote(rest, path, line_no)
            field = ("msgstr", index)
        else:
            raise PoSyntaxError(f"{path}:{line_no}: unknown keyword {keyword!r}")
    finish()
    for item in entries:
        if "msgstr" not in item:
            raise PoSyntaxError(f"{path}: entry {item['msgid']!r} has no msgstr")
    return entries


def build_mo(entries):
    """Serialise parsed entries to GNU .mo bytes (little-endian, revision 0)."""
    catalog = {}
    for item in entries:
        if item["fuzzy"] and item["msgid"]:
            continue
        strings = item["msgstr"]
        if item["msgid"] and not any(strings):
            continue  # untranslated: let gettext fall back to the msgid
        key = item["msgid"]
        if item["msgid_plural"] is not None:
            key += "\0" + item["msgid_plural"]
        if item["msgctxt"] is not None:
            key = item["msgctxt"] + "\x04" + key
        catalog[key.encode("utf-8")] = "\0".join(strings).encode("utf-8")

    keys = sorted(catalog)
    count = len(keys)
    header_size = 7 * 4
    originals_table = header_size
    translations_table = originals_table + count * 8
    data_start = translations_table + count * 8
    ids = b""
    strs = b""
    id_offsets = []
    str_offsets = []
    for key in keys:
        id_offsets.append((len(key), data_start + len(ids)))
        ids += key + b"\0"
    for key in keys:
        value = catalog[key]
        str_offsets.append((len(value), data_start + len(ids) + len(strs)))
        strs += value + b"\0"
    output = struct.pack("<7I", 0x950412DE, 0, count, originals_table, translations_table, 0, 0)
    for length, offset in id_offsets:
        output += struct.pack("<2I", length, offset)
    for length, offset in str_offsets:
        output += struct.pack("<2I", length, offset)
    return output + ids + strs


def po_files():
    for base in settings.LOCALE_PATHS:
        yield from sorted(Path(base).glob("*/LC_MESSAGES/*.po"))


class Command(BaseCommand):
    help = "Compile locale .po catalogs to .mo without GNU gettext."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Only report stale .mo files; exit 1 if any.")

    def handle(self, *args, check=False, **options):
        stale = []
        found = False
        for po_path in po_files():
            found = True
            try:
                data = build_mo(parse_po(po_path.read_text(encoding="utf-8"), po_path))
            except PoSyntaxError as exc:
                raise CommandError(str(exc)) from exc
            mo_path = po_path.with_suffix(".mo")
            current = mo_path.read_bytes() if mo_path.exists() else None
            if current == data:
                continue
            stale.append(mo_path)
            if not check:
                mo_path.write_bytes(data)
                self.stdout.write(f"Compiled {po_path.relative_to(settings.BASE_DIR)}")
        if not found:
            self.stdout.write("No .po files found.")
        elif check and stale:
            names = ", ".join(str(p.relative_to(settings.BASE_DIR)) for p in stale)
            raise CommandError(f"Out of date: {names}. Run manage.py compile_translations.")
        elif not stale:
            self.stdout.write("Translations are up to date.")
