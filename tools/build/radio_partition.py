#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check whether a relocatable S31 firmware closure can be mapped by role."""

from __future__ import annotations

import argparse
from collections import defaultdict, deque
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.build.radio_image import Elf
from tools.build.radio_split_roots import CONTROLLERS, ROOTS, reachable_roots


ROLES = ('common', 'wifi', 'bt', 'wpan')
SHF_ALLOC = 2
SHF_WRITE = 1
SHF_EXECINSTR = 4
SHT_SYMTAB = 2
SHT_RELA = 4
SHT_NOBITS = 8
SHT_REL = 9
SHT_INIT_ARRAY = 14


def section_graph(image):
    if struct.unpack_from('<H', image.data, 16)[0] != 1:
        raise ValueError('the split requires a relocatable ELF')
    edges = defaultdict(set)
    imports = defaultdict(set)
    tables = {}

    def symbol_table(index):
        if index not in tables:
            section = image.sections[index]
            if section[1] != SHT_SYMTAB or section[5] % 16 or section[9] != 16:
                raise ValueError('invalid relocation symbol table')
            strings = image.sections[section[6]]
            names = image.data[strings[4]:strings[4] + strings[5]]
            entries = []
            for pos in range(section[4], section[4] + section[5], 16):
                start, _, _, info, _, target = struct.unpack_from('<IIIBBH', image.data, pos)
                end = names.find(b'\0', start)
                if end == -1:
                    raise ValueError('invalid relocation symbol name')
                entries.append((names[start:end].decode(), info >> 4, target))
            tables[index] = entries
        return tables[index]

    for section in image.sections:
        if section[1] not in (SHT_REL, SHT_RELA):
            continue
        source = section[7]
        if not image.sections[source][2] & SHF_ALLOC:
            continue
        entry_fmt = '<IIi' if section[1] == SHT_RELA else '<II'
        entry_size = struct.calcsize(entry_fmt)
        if section[9] != entry_size or section[5] % entry_size:
            raise ValueError('invalid relocation section')
        symbols = symbol_table(section[6])
        begin, end = section[4], section[4] + section[5]
        for pos in range(begin, end, entry_size):
            _, info, *_ = struct.unpack_from(entry_fmt, image.data, pos)
            symbol_index = info >> 8
            if not symbol_index:
                continue
            name, binding, target = symbols[symbol_index]
            if target == 0:
                imports[source].add((name, binding == 2))
            elif target < len(image.sections):
                if not image.sections[target][2] & SHF_ALLOC:
                    raise ValueError(f'{image.section_names[source]} references non-allocated {name}')
                if target != source:
                    edges[source].add(target)
            elif target != 0xfff1:  # Unallocated SHN_COMMON is not a fixed address.
                raise ValueError(f'unsupported section index for {name}: 0x{target:x}')
    return edges, imports


def walk(edges, roots):
    parent = {index: None for index in roots}
    todo = deque(roots)
    while todo:
        source = todo.popleft()
        for target in sorted(edges[source]):
            if target not in parent:
                parent[target] = source
                todo.append(target)
    return parent


def make_plan(image, roles):
    edges, imports = section_graph(image)
    roots = {}
    missing = []
    for role, names in roles.items():
        roots[role] = {}
        for name in names:
            sym = image.symbols.get(name)
            if not sym or not 0 < sym[3] < len(image.sections) or not image.sections[sym[3]][2] & SHF_ALLOC:
                missing.append(f'{role}:{name}')
            else:
                roots[role][name] = sym[3]
    # The original producer keeps the IDF constructors in writable data
    # even without an ordinary relocation *to* the constructor table.
    # Their callbacks must not refer to a protocol that isn't mapped yet.
    for i, sec in enumerate(image.sections):
        if sec[1] == SHT_INIT_ARRAY and sec[2] & SHF_ALLOC and sec[5]:
            roots['common'][f'{image.section_names[i]}[{i}]'] = i
    reachable = {role: walk(edges, list(entries.values())) for role, entries in roots.items()}
    users = defaultdict(set)
    for role, paths in reachable.items():
        for index in paths:
            users[index].add(role)
    owner = {index: 'common' if 'common' in seen or len(seen) > 1 else next(iter(seen))
             for index, seen in users.items()}
    collapsed = []
    for role, entries in roots.items():
        if role == 'common':
            continue
        for name, index in entries.items():
            if owner[index] == role:
                continue
            for other in sorted(users[index] - {role}):
                path = [index]
                while (parent := reachable[other][path[-1]]) is not None:
                    path.append(parent)
                collapsed.append({'root': f'{role}:{name}', 'reached_from': other,
                                  'path': [image.section_names[i] for i in reversed(path)]})
    parts = {}
    for role in ROLES:
        members = [i for i in sorted(owner) if owner[i] == role]
        selected_imports = {v for index in members for v in imports[index]}
        part = {'rx_bytes': 0, 'ro_bytes': 0, 'data_bytes': 0, 'bss_bytes': 0,
                'sections': [{'index': i, 'name': image.section_names[i]} for i in members],
                'imports': sorted(name for name, _ in selected_imports),
                'required_imports': sorted(name for name, weak in selected_imports if not weak)}
        for i in members:
            _, kind, flags, _, _, size, *_ = image.sections[i]
            if flags & SHF_EXECINSTR:
                if flags & SHF_WRITE:
                    raise ValueError(f'writable executable section: {image.section_names[i]}')
                part['rx_bytes'] += size
            elif flags & SHF_WRITE:
                part['bss_bytes' if kind == SHT_NOBITS else 'data_bytes'] += size
            else:
                part['ro_bytes'] += size
        parts[role] = part
    uncategorized = [{'index': i, 'name': image.section_names[i], 'size': sec[5]}
                     for i, sec in enumerate(image.sections)
                     if sec[2] & SHF_ALLOC and sec[5] and i not in owner]
    return {'parts': parts, 'missing_roots': missing, 'collapsed_roots': collapsed,
            'uncategorized': uncategorized, 'independent': not (missing or collapsed)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('elf', type=Path)
    root_options = p.add_mutually_exclusive_group(required=True)
    root_options.add_argument('--root', action='append', metavar='ROLE:SYMBOL')
    root_options.add_argument('--producer', action='store_true', help='use the S31 producer contract')
    p.add_argument('--summary', action='store_true', help='omit section and import lists')
    args = p.parse_args()
    roots = reachable_roots(ROOTS, CONTROLLERS) if args.producer else {name: [] for name in ROLES}
    for spec in args.root or ():
        role, sep, name = spec.partition(':')
        if role not in roots or not sep or not name:
            p.error(f'invalid root {spec!r}')
        roots[role].append(name)
    if not all(roots.values()):
        p.error('supply at least one entry for common, wifi, bt and wpan')
    plan = make_plan(Elf(args.elf), roots)
    if args.summary:
        for part in plan['parts'].values():
            part['section_count'] = len(part.pop('sections'))
            part['import_count'] = len(part.pop('imports'))
            del part['required_imports']
        plan['uncategorized_count'] = len(plan.pop('uncategorized'))
    print(json.dumps(plan, indent=2))
    return 0 if plan['independent'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
