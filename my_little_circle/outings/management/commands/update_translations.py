"""Collect every translatable string into locale/*/LC_MESSAGES/django.po.

The pure-Python counterpart of ``makemessages`` (which needs GNU gettext):

    manage.py update_translations           # add new strings (empty), drop unused ones
    manage.py update_translations --check   # exit 1 if anything is missing or unused

Existing translations are kept. New entries have an empty ``msgstr``: fill
them in, then run ``compile_translations``. Templates are read with Django's
own ``templatize``; Python files with ``ast``, so only real calls count.

Besides the gettext family this recognises the notification helpers
(``notice``, ``notice_plural``, ``Term``, ``Day``; see outings/notifications.py).
"""

import ast
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import templatize

from .compile_translations import parse_po, po_files

#: Function name -> positions of (context, singular, plural).
KEYWORDS = {
    "_": (None, 0, None),
    "gettext": (None, 0, None),
    "gettext_lazy": (None, 0, None),
    "gettext_noop": (None, 0, None),
    "ngettext": (None, 0, 1),
    "ngettext_lazy": (None, 0, 1),
    "pgettext": (0, 1, None),
    "pgettext_lazy": (0, 1, None),
    "npgettext": (0, 1, 2),
    "npgettext_lazy": (0, 1, 2),
    "notice": (None, 0, None),
    "notice_plural": (None, 0, 1),
    "Term": (None, 0, None),
    "Day": (None, 1, None),
}

_STRING = r"""u?(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
_TEMPLATE_CALL = re.compile(
    rf"(?<![\w.])(n?p?gettext|_)\(({_STRING}(?:\s*,\s*{_STRING})*)", re.S
)


class ExtractionError(ValueError):
    pass


def extract_python(source, name="<python>"):
    """``[(context, msgid, plural)]`` for every translation call in ``source``."""
    found = []
    for node in ast.walk(ast.parse(source, filename=str(name))):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if called not in KEYWORDS:
            continue
        values = []
        for position in KEYWORDS[called]:
            argument = node.args[position] if position is not None and len(node.args) > position else None
            if isinstance(argument, (ast.JoinedStr, ast.BinOp)) or (
                isinstance(argument, ast.Call)
                and isinstance(argument.func, ast.Attribute)
                and argument.func.attr == "format"
            ):
                # The catalog could never contain the finished sentence.
                raise ExtractionError(
                    f"{name}:{node.lineno}: {called}() needs a plain string; "
                    "format it after translating."
                )
            is_text = isinstance(argument, ast.Constant) and isinstance(argument.value, str)
            values.append(argument.value if is_text else None)
        if values[1]:  # a variable (already extracted elsewhere) has no literal
            found.append(tuple(values))
    return found


def extract_template(source, name="<template>"):
    found = []
    for match in _TEMPLATE_CALL.finditer(templatize(source, origin=str(name))):
        literals = [ast.literal_eval(text) for text in re.findall(_STRING, match[2], re.S)]
        context, singular, plural = KEYWORDS[match[1]]
        pick = lambda index: literals[index] if index is not None and index < len(literals) else None  # noqa: E731
        if pick(singular):
            found.append((pick(context), pick(singular), pick(plural)))
    return found


def source_files():
    """Our own templates and Python (no tests, migrations or admin commands)."""
    base = Path(settings.BASE_DIR)
    for folder in (base / "templates", base / "outings" / "templates"):
        yield from (p for p in sorted(folder.rglob("*")) if p.suffix in (".html", ".txt"))
    for path in sorted((base / "outings").rglob("*.py")):
        if not {"tests", "migrations"} & set(path.relative_to(base).parts):
            yield path


def collect():
    """``{(context, msgid): {"plural": str|None, "files": [..]}}`` in file order."""
    entries = {}
    for path in source_files():
        name = path.relative_to(settings.BASE_DIR).as_posix()
        text = path.read_text(encoding="utf-8")
        found = extract_python(text, name) if path.suffix == ".py" else extract_template(text, name)
        for context, msgid, plural in found:
            entry = entries.setdefault((context, msgid), {"plural": None, "files": []})
            entry["plural"] = entry["plural"] or plural
            if name not in entry["files"]:
                entry["files"].append(name)
    return entries


def quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def split_header(text):
    """The comment block and the ``msgid ""`` entry, kept exactly as written."""
    return re.split(r"\n\s*\n", text, maxsplit=1)[0]


def build_po(header, collected, existing):
    blocks = [header]
    for (context, msgid), info in collected.items():
        old = existing.get((context, msgid))
        lines = [f"#: {name}" for name in info["files"]]
        if old and old["fuzzy"]:
            lines.append("#, fuzzy")
        if context is not None:
            lines.append(f"msgctxt {quote(context)}")
        lines.append(f"msgid {quote(msgid)}")
        strings = old["msgstr"] if old else [""]
        if info["plural"]:
            lines.append(f"msgid_plural {quote(info['plural'])}")
            lines += [f"msgstr[{index}] {quote(text)}" for index, text in enumerate(strings)]
        else:
            lines.append(f"msgstr {quote(strings[0])}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class Command(BaseCommand):
    help = "Extract translatable strings into the .po catalogs without GNU gettext."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Only report; exit 1 if a catalog needs work.")

    def handle(self, *args, check=False, **options):
        try:
            collected = collect()
        except ExtractionError as exc:
            raise CommandError(str(exc)) from exc
        problems = []
        for path in po_files():
            text = path.read_text(encoding="utf-8")
            existing = {
                (item["msgctxt"], item["msgid"]): item
                for item in parse_po(text, path) if item["msgid"]
            }
            new = [key for key in collected if key not in existing]
            unused = [key for key in existing if key not in collected]
            empty = [
                key for key, item in existing.items()
                if key in collected and (item["fuzzy"] or not all(item["msgstr"]))
            ]
            name = path.relative_to(settings.BASE_DIR).as_posix()
            self.stdout.write(
                f"{name}: {len(collected)} strings, {len(new)} new, {len(unused)} unused, "
                f"{len(new) + len(empty)} to translate."
            )
            if check:
                for label, keys in (("new", new), ("unused", unused), ("untranslated", empty)):
                    problems += [f"{name}: {label}: {msgid!r}" for _context, msgid in keys]
                continue
            path.write_text(
                build_po(split_header(text), collected, existing), encoding="utf-8", newline="\n"
            )
        if problems:
            raise CommandError("\n".join(problems))
