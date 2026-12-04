#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Use real RV32 relocations to check the XIP role dependency analysis."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.build.radio_image import Elf
from tools.build.radio_partition import make_plan
from tools.build.radio_split_image import build, CRC_OFF, HEADER, PAGE

CC = os.environ.get('S31_RISCV_CC', 'riscv32-esp-elf-gcc')
ASM = r'''
.option norelax
.macro fn name
.section .text.\name, "ax", @progbits
.globl \name
.type \name, @function
\name:
.endm
fn start
        call shared
        ret
fn wifi
        call shared
        la a0, wifi_const
        call wifi_private
        ret
fn wifi_private
        call kernel_adapter
        ret
fn bluetooth
        call shared
        ret
fn wpan
        call shared
        ret
fn shared
        la a0, scratch
        ret
.section .bss.shared, "aw", @nobits
scratch:
        .zero 32
.section .rodata.wifi, "a", @progbits
wifi_const:
        .long 0x12345678
'''


@unittest.skipUnless(shutil.which(CC), 'requires an RV32 cross compiler')
class PartitionTest(unittest.TestCase):
    def make_elf(self, asm):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[3]) as work:
            obj = Path(work) / 'fixture.o'
            subprocess.run([CC, '-c', '-march=rv32imafc', '-mabi=ilp32f',
                            '-x', 'assembler', '-o', str(obj), '-'],
                           input=asm, text=True, check=True, capture_output=True)
            return Elf(obj)

    def test_shared_bss_and_imports_kept_once(self):
        plan = make_plan(self.make_elf(ASM), {'common': ['start'], 'wifi': ['wifi'],
                                             'bt': ['bluetooth'], 'wpan': ['wpan']})
        self.assertTrue(plan['independent'], plan)
        parts = plan['parts']
        self.assertEqual(parts['common']['bss_bytes'], 32)
        self.assertEqual(parts['bt']['bss_bytes'] + parts['wifi']['bss_bytes'], 0)
        self.assertEqual(parts['wifi']['required_imports'], ['kernel_adapter'])
        self.assertNotIn('kernel_adapter', parts['common']['imports'])

    def test_early_feature_dependency_is_rejected_with_path(self):
        asm = ASM.replace('fn start\n', 'fn start\n        call wifi\n')
        plan = make_plan(self.make_elf(asm), {'common': ['start'], 'wifi': ['wifi'],
                                             'bt': ['bluetooth'], 'wpan': ['wpan_missing']})
        self.assertFalse(plan['independent'])
        self.assertEqual(plan['missing_roots'], ['wpan:wpan_missing'])
        self.assertEqual(plan['collapsed_roots'], [
            dict(root='wifi:wifi', reached_from='common', path=['.text.start', '.text.wifi'])])

    def test_link_and_emit_a_single_generation(self):
        roots = {'common': ['start'], 'wifi': ['wifi'],
                 'bt': ['bluetooth'], 'wpan': ['wpan']}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[3]) as work:
            work = Path(work)
            obj = work / 'fixture.o'
            obj.write_bytes(self.make_elf(ASM).data)
            prefix = str(Path(shutil.which(CC))).removesuffix('gcc')
            out = work / 'images'
            result = build(prefix, obj, 0x80100000, roots, (), {'kernel_adapter'}, out)
            self.assertEqual(set(result['images']), set(roots))
            self.assertGreater(result['images']['common']['segments']['bss'][2], 0)
            for role, record in result['images'].items():
                image = (out / ('radio-' + role + '.xip')).read_bytes()
                header = bytearray(image[:PAGE])
                fields = HEADER.unpack_from(header)
                self.assertEqual(fields[0], b'S31P')
                self.assertEqual(fields[-1].hex(), result['generation'])
                self.assertEqual(fields[3], len(image))
                self.assertEqual(fields[5], zlib.crc32(image[PAGE:]))
                struct.pack_into('<I', header, CRC_OFF, 0)
                self.assertEqual(fields[4], zlib.crc32(header))
                self.assertEqual(record['segments']['text'][0], PAGE)
                self.assertTrue(record['segments']['text'][2])
            self.assertEqual(set(result['images']['common']['imports']), {'kernel_adapter'})
            self.assertFalse(result['images']['wifi']['imports'])
            off, vma, size = result['images']['wifi']['segments']['rodata']
            self.assertEqual((off % PAGE, vma % PAGE, size), (0, 0, 4))
            self.assertGreaterEqual(off, 2 * PAGE)
            self.assertEqual((out / 'radio-wifi.xip').read_bytes()[off:off + size],
                             b'\x78\x56\x34\x12')
            self.assertEqual(result, build(prefix, obj, 0x80100000, roots, (),
                                           {'kernel_adapter'}, out))

    def test_controller_anchor_cannot_leak_to_common(self):
        roots = {'common': ['start'], 'wifi': ['wifi'],
                 'bt': ['bluetooth'], 'wpan': ['wpan']}
        asm = ASM.replace('fn start\n', 'fn start\n        call wifi_private\n')
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[3]) as work:
            work = Path(work)
            obj = work / 'fixture.o'
            obj.write_bytes(self.make_elf(asm).data)
            prefix = str(Path(shutil.which(CC))).removesuffix('gcc')
            out = work / 'images'
            with self.assertRaisesRegex(ValueError, 'wifi:wifi_private'):
                build(prefix, obj, 0x80100000, roots, (), {'kernel_adapter'}, out,
                      controllers={'wifi': ['wifi_private']})
            self.assertFalse(out.exists())

    def test_empty_libc_clock_array_is_not_a_kernel_import(self):
        roots = {'common': ['start'], 'wifi': ['wifi'],
                 'bt': ['bluetooth'], 'wpan': ['wpan']}
        clock = {'_esp_libc_clock_array_start', '_esp_libc_clock_array_end'}
        asm = ASM.replace('fn start\n', 'fn start\n' + ''.join(
            f'        la a0, {name}\n' for name in sorted(clock)))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[3]) as work:
            work = Path(work)
            obj = work / 'fixture.o'
            obj.write_bytes(self.make_elf(asm).data)
            prefix = str(Path(shutil.which(CC))).removesuffix('gcc')
            result = build(prefix, obj, 0x80100000, roots, (), clock | {'kernel_adapter'}, work / 'images')
            self.assertEqual(set(result['images']['common']['imports']), {'kernel_adapter'})


if __name__ == '__main__':
    unittest.main()
