# ESP32-S31 split radio XIP development

Wi-Fi, Bluetooth and IEEE 802.15.4 are separate firmware components of one
radio image set, not three full firmware configurations. A fourth, internal
file holds code and state shared by multiple protocols (such as PHY,
coexistence, RTOS and kernel adapters). It belongs to the shared radio kernel
module, not a dedicated loader.

Build the pinned ESP-IDF archives as for the native radio build. In the same
radio build directory use `radio-split-plan` to link the protocol entry
closures and examine their ownership; it fails if any entry is missing or if
one feature still directly reaches another feature's entry. In particular,
the published pre-WPAN combined ELF is not a suitable input. The old
combined command dispatcher is not a root of the split link.

The top-level `radio-linux-split-payload` target also creates the paired
kernel import assembly and symbol whitelist in `generated/radio-split/`.
Build the consumer kernel and modules with these inputs before packing.

For an engineering-only Buildroot handoff, build the standalone producer's
split payload, LP firmware and S31 boot images, capture provenance with
`tools/build/firmware_package.py provenance`, and pass that JSON to
`firmware_package.py create --schema 2`. Nothing in this workflow publishes
vendor code. Verify/unpack with the **same explicit** `--schema 2` and a
trusted archive SHA-256. The consumer needs ordinary Python and its cross
toolchain, not ESP-IDF. The archive's `source/tools/build/radio_split_image.py`
is the packer; `radio/linux_radio.partition.o`, its paired kernel import
assembly/whitelist and `source/firmware/radio/wifi_sram_symbols.txt` are
inputs. The schema verifies the SDK/compiler build identity, every input
hash and the role graph before staging. It never accepts a prelinked
`radio.bin` or the schema-1 monolithic archive on this path.

Run `make radio-split-xip S31_SPLIT_VMLINUX=/path/to/vmlinux` to pack the
resulting `linux_radio.partition.o` with a matching kernel, the firmware's
linked import allowlist and the SRAM placement manifest. The packer links
the four pieces together once so cross-references to the common piece and
writable SRAM have final addresses, then writes four distinct files without
duplicating the common code. Every file starts with a one-page header and has
separately page-aligned executable and non-executable read-only extents.
The remaining bytes are initialization templates to copy into RAM, not
additional Flash code to map executable.

The split keeps the producer's measured SRAM placement list, including the
Bluetooth routines in that list. It does not claim that the WPAN interrupt
path can run with Flash/cache disabled: the exact SDK's WPAN handler reaches
more code and read-only data than the current executable-IRAM reservation
can accommodate.

The little-endian header starts with `S31P`, format version, role (common,
Wi-Fi, Bluetooth, 802.15.4, in that order), file size, header CRC32 (with
the CRC field zeroed), body CRC32, export/import counts, common vector table
address (zero otherwise), and a 32-byte set generation. This is followed by
five triples of 32-bit values (file offset, absolute VMA, byte length) for
.text, .rodata, executable IRAM template, initialized writable data, and
zero-filled writable data. The remaining records have an absolute VMA and
a 48-byte NUL-terminated symbol name, with exports first. Only the common
part has host import records. The packer writes a JSON report alongside the
files so system-image tooling can bind and verify exact bytes. CRC detects
corruption and the set generation detects mixing builds; neither replaces
the authenticated system image boundary.

Deployment also needs a Linux consumer of this image format and genuinely
direct, contiguous, aligned NOR extents from the CramFS image packer. Resolve
that placement before installing any executable mapping; do not use ordinary
firmware file reads as XIP. Firmware entry points must run in the native
radio service context and the common state is initialized once. A protocol
frontend detaching does not make unpublished interrupt handlers, ROM
callbacks or queued work safe to unmap: drain them before releasing the
mapping, or retain the map until complete shared radio shutdown.

With Wi-Fi present at initial startup, preserve the IDF binding order:
common prepare, Wi-Fi prepare (PSA/ROM/OSI), common coexistence init, then
Wi-Fi controller start. Bringing Wi-Fi into an already active coexistence
runtime is a different sequence and needs separate hardware validation.
