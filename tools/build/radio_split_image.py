#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Link S31 radio roles together, then emit lazily mappable XIP files."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.build.radio_image import (EMPTY_CLOCK_IMPORTS, Elf, RAM_SIZE,
                                     WIFI_IRAM_BASE, WIFI_IRAM_CAPACITY,
                                     import_trampoline_source, run,
                                     select_iram_sections)
from tools.build.radio_partition import (SHT_NOBITS, SHF_ALLOC, SHF_EXECINSTR,
                                         SHF_WRITE, make_plan)
from tools.build.radio_split_roots import CONTROLLERS, ROOTS, reachable_roots

PAGE = 4096
MAGIC = b'S31P'
VERSION = 1
WINDOWS = {
    'common': (0xbe000000, 0xbe100000),
    'wifi': (0xbe100000, 0xbe220000),
    'bt': (0xbe220000, 0xbe380000),
    'wpan': (0xbe380000, 0xbe400000),
}
# ZB MAC DMA writes raw addresses and requires identity-mapped HP SRAM.
WPAN_RAM_BASE = 0x2f07b000
WPAN_RAM_SIZE = 0x1000
SEGMENTS = ('text', 'rodata', 'iram', 'data', 'bss')
CRC_OFF = 16
HEADER = struct.Struct('<4s8I32s')
ENTRY_NAME_SIZE = 48
ENTRY = struct.Struct(f'<I{ENTRY_NAME_SIZE}s')
SEGMENT = struct.Struct('<III')
SPECIAL_IMPORTS = frozenset(('_mtvt_table', '_esp_err_msg_tbl_start', '_esp_err_msg_tbl_end'))
NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]*\Z')


def align(number, boundary=PAGE):
    return (number + boundary - 1) & -boundary


def rename_sections(image, sections):
    """Name assigned sections by index, including duplicate vendor names."""
    data = bytearray(image.data)
    section_table = struct.unpack_from('<I', data, 32)[0]
    names_index = struct.unpack_from('<H', data, 50)[0]
    names_sec = image.sections[names_index]
    names = bytearray(data[names_sec[4]:names_sec[4] + names_sec[5]])
    for index, name in sorted(sections.items()):
        struct.pack_into('<I', data, section_table + index * 40, len(names))
        names += name.encode() + b'\0'
    struct.pack_into('<II', data, section_table + names_index * 40 + 16,
                     len(data), len(names))
    return bytes(data + names)


def section_class(section, to_iram):
    flags = section[2]
    if to_iram:
        return 'iram'
    if flags & SHF_EXECINSTR:
        return 'text'
    if flags & SHF_WRITE:
        return 'bss' if section[1] == SHT_NOBITS else 'data'
    return 'rodata'


def link_layout(plan, image, iram, ram):
    groups = defaultdict(list)
    names = {}
    for role, part in plan['parts'].items():
        for record in part['sections']:
            idx = record['index']
            name = f'.s31.input.{idx}'
            names[idx] = name
            groups[role, section_class(image.sections[idx], idx in iram)].append(name)

    # Host import function veneers have always executed from IRAM. They and
    # their writable vector/slot table belong to the one shared core image.
    groups['common', 'iram'].insert(0, '.s31.host.iram')
    groups['common', 'data'].extend(('.xip_import_slots', '.xip_vectors'))
    script = ['SECTIONS {', f'  next_iram = {WIFI_IRAM_BASE};', f'  next_ram = {ram};']
    for role, (lo, hi) in WINDOWS.items():
        ram_base = str(WPAN_RAM_BASE) if role == 'wpan' else 'ALIGN(next_ram, 16)'
        addresses = {
            'text': str(lo),
            'rodata': f'ALIGN(end_{role}_text, {PAGE})',
            'iram': 'ALIGN(next_iram, 16)',
            'data': ram_base,
            'bss': f'ALIGN(end_{role}_data, 16)',
        }
        for kind in SEGMENTS:
            name = f'{role}_{kind}'
            patterns = '\n'.join(f'    *({value})' for value in groups[role, kind])
            noload = ' (NOLOAD)' if kind == 'bss' else ''
            script += [f'  .{name} {addresses[kind]}{noload} : {{',
                       f'    begin_{name} = .;', patterns, f'    end_{name} = .;', '  }']
        script += [f'  ASSERT(end_{role}_rodata <= {hi}, "{role} XIP range overflow")',
                   f'  next_iram = end_{role}_iram;']
        if role == 'wpan':
            script.append(f'  ASSERT(end_wpan_bss <= {WPAN_RAM_BASE + WPAN_RAM_SIZE}, "wpan SRAM overflow")')
        else:
            script.append(f'  next_ram = end_{role}_bss;')
    script += [
        f'  ASSERT(next_iram <= {WIFI_IRAM_BASE + WIFI_IRAM_CAPACITY}, "radio IRAM overflow")',
        f'  ASSERT(next_ram <= {ram + RAM_SIZE}, "radio RAM arena overflow")',
        '  /DISCARD/ : { *(*) }',
        '}',
    ]
    return names, '\n'.join(script) + '\n'


def include_iram(image, names):
    selected = select_iram_sections(image, names) if names else []
    index = {name: i for i, name in enumerate(image.section_names)}
    return {index[record['section']] for record in selected}


def symbol(image, name):
    return image.symbols[name][0]


def pack_role(image, role, generation, roots, imports):
    payload = bytearray(PAGE)
    segments = {}
    for kind in SEGMENTS:
        label = f'{role}_{kind}'
        begin, end = symbol(image, 'begin_' + label), symbol(image, 'end_' + label)
        length = end - begin
        offset = 0
        if length and kind != 'bss':
            padding = align(len(payload), PAGE if kind in ('text', 'rodata') else 16)
            payload.extend(b'\0' * (padding - len(payload)))
            offset = len(payload)
            section = image.sections[image.section_names.index('.' + label)]
            if section[3] != begin or section[5] != length or section[1] == SHT_NOBITS:
                raise ValueError(f'unexpected linked section layout: {label}')
            payload.extend(image.data[section[4]:section[4] + length])
            if kind in ('text', 'rodata'):
                payload.extend(b'\0' * (align(len(payload)) - len(payload)))
        segments[kind] = (offset, begin, length)

    if not segments['text'][2]:
        raise ValueError(f'empty executable section for {role}')
    exports = [(symbol(image, name), name) for name in roots]
    binds = ([(symbol(image, '__xip_import_slots') + i * 4, name)
              for i, name in enumerate(imports)] if role == 'common' else [])
    vectors = symbol(image, '_mtvt_table') if role == 'common' else 0
    header = HEADER.pack(MAGIC, VERSION, tuple(WINDOWS).index(role), len(payload), 0,
                         zlib.crc32(payload[PAGE:]), len(exports), len(binds), vectors,
                         generation)
    table = b''.join(SEGMENT.pack(*seg) for seg in segments.values())
    for address, name in exports + binds:
        if not NAME.fullmatch(name) or len(name) >= ENTRY_NAME_SIZE:
            raise ValueError(f'invalid manifest entry: {name}')
        table += ENTRY.pack(address, name.encode())
    if len(header) + len(table) > PAGE:
        raise ValueError(f'{role} metadata exceeds header page')
    payload[:len(header) + len(table)] = header + table
    struct.pack_into('<I', payload, CRC_OFF, zlib.crc32(payload[:PAGE]))
    return payload, dict(segments=segments, exports=dict((name, addr) for addr, name in exports),
                         imports=dict((name, addr) for addr, name in binds),
                         sha256=hashlib.sha256(payload).hexdigest(), image_bytes=len(payload))


def build(prefix, elf, ram, roots, manifest, allowlist, output, binding=b'', controllers=None):
    image = Elf(elf)
    if ram % PAGE:
        raise ValueError('shared writable arena must be page aligned')
    plan = make_plan(image, reachable_roots(roots, controllers or {}))
    if not plan['independent']:
        raise ValueError(json.dumps({k: plan[k] for k in ('missing_roots', 'collapsed_roots')}))
    wanted_iram = include_iram(image, manifest)
    assigned = {section['index'] for part in plan['parts'].values() for section in part['sections']}
    if not wanted_iram <= assigned:
        raise ValueError('unreachable entries in the SRAM manifest')
    for item in plan['uncategorized']:
        if image.sections[item['index']][1] in (14, 15, 16):
            raise ValueError(f'unclassified initializer array: {item["name"]}')
    imports = {n for part in plan['parts'].values() for n in part['imports']}
    required = {n for part in plan['parts'].values() for n in part['required_imports']}
    missing = required - allowlist - SPECIAL_IMPORTS - EMPTY_CLOCK_IMPORTS
    if missing:
        raise ValueError('missing kernel imports: ' + ', '.join(sorted(missing)))
    # These sentinel addresses describe an empty libc clock table in the
    # native Linux payload. Even a broad symbol allowlist must not turn
    # them into executable veneers or require a real kernel binding.
    funcs = sorted((imports & allowlist) - SPECIAL_IMPORTS - EMPTY_CLOCK_IMPORTS)
    if not all(NAME.fullmatch(n) for n in imports):
        raise ValueError('invalid import symbol')
    nullable = sorted((imports - set(funcs) - {'_mtvt_table'}) | (SPECIAL_IMPORTS - {'_mtvt_table'}))

    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        names, script = link_layout(plan, image, wanted_iram, ram)
        selected = work / 'selected.o'
        selected.write_bytes(rename_sections(image, names))
        linker_script = work / 'radio.ld'
        linker_script.write_text(script)
        source, host = work / 'host.S', work / 'host.o'
        source.write_text('\n'.join(import_trampoline_source(funcs, '.s31.host.iram')) + '\n')
        run(prefix + 'gcc', '-c', '-march=rv32imafc_zicsr_zifencei', '-mabi=ilp32f',
            source, '-o', host)
        linked = work / 'linked.elf'
        run(prefix + 'ld', '--no-relax', '-static', '-T', linker_script, '-o', linked,
            *['--defsym=' + name + '=0' for name in nullable], host, selected)
        linked_image = Elf(linked)
        digest = hashlib.sha256(linked_image.data + binding).digest()
        valid_sections = {f'.{role}_{kind}' for role in WINDOWS for kind in SEGMENTS}
        for name, sec in zip(linked_image.section_names, linked_image.sections):
            if sec[2] & SHF_ALLOC and sec[5] and name not in valid_sections:
                raise ValueError(f'unclassified allocatable output section: {name}')
        images = {role: pack_role(linked_image, role, digest, roots[role], funcs)
                  for role in WINDOWS}

    result = {'generation': digest.hex(), 'format': VERSION,
              'kernel_vmlinux_sha256': binding.hex() if binding else None,
              'images': {role: record for role, (_, record) in images.items()}}
    for role, (payload, _) in images.items():
        (output / f'radio-{role}.xip').write_bytes(payload)
    (output / 'radio-split.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def lines(path):
    return {n for line in path.read_text().splitlines() if (n := line.partition('#')[0].strip())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--kernel', required=True, type=Path)
    parser.add_argument('--payload', required=True, type=Path)
    parser.add_argument('--imports', required=True, type=Path)
    parser.add_argument('--iram', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    kernel = Elf(args.kernel)
    ram, size, *_ = kernel.symbols['esp32s31_radio_xip_ram']
    if size != RAM_SIZE:
        parser.error('kernel radio arena size mismatch')
    result = build(args.prefix, args.payload, ram, ROOTS, lines(args.iram),
                   lines(args.imports), args.output, hashlib.sha256(kernel.data).digest(),
                   CONTROLLERS)
    print(json.dumps({name: image['image_bytes'] for name, image in result['images'].items()}))


if __name__ == '__main__':
    main()
