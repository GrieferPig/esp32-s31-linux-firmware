# ESP32-P4 universal (rev1.3 and rev3.x). The consumer packs U-Boot proper into
# its Linux FIT. Console selection is compile-time, so each variant has its own
# output directory and configure stamp.
P4_UBOOT_CONSOLE ?= uart
ifeq ($(filter $(P4_UBOOT_CONSOLE),uart usb),)
$(error P4_UBOOT_CONSOLE must be 'uart' or 'usb')
endif
P4_UBOOT_OUT := $(BUILD_DIR)/u-boot-p4-$(P4_UBOOT_CONSOLE)
P4_CROSS_COMPILE ?= $(ESP_TOOLS)/bin/riscv32-esp-elf-
P4_ESPTOOL ?= esptool
P4_UBOOT_PROPER := $(P4_UBOOT_OUT)/u-boot.bin
P4_SPL_PAYLOAD := $(P4_UBOOT_OUT)/spl/u-boot-spl-dtb.bin
P4_SPL_IMAGE := $(P4_UBOOT_OUT)/spl-p4-$(P4_UBOOT_CONSOLE).bin
# TRM ch.9 System and Memory: middle 256 KiB HP SRAM (0x4ff40000..0x4ff80000)
# is outside the 256 KiB L2 cache window on both rev1.3 and rev3.x.
P4_SPL_ENTRY := 0x4ff6b000
P4_UBOOT_ENTRY := 0x4ff40000
P4_CONSOLE_FRAGMENT :=
ifeq ($(P4_UBOOT_CONSOLE),usb)
P4_CONSOLE_FRAGMENT := --fragment "$(ROOT)/configs/uboot-usbconsole.config"
endif

.PHONY: p4-uboot p4-uboot-all
p4-uboot: | $(IMAGES_DIR)
	@echo "--- ESP32-P4 universal SPL + U-Boot proper ($(P4_UBOOT_CONSOLE) console) ---"
	@test -f "$(UBOOT_DIR)/configs/espressif_esp32p4_defconfig" || { \
		echo 'ERROR: run git submodule update --init --depth 1 u-boot-esp32-s31' >&2; exit 1; }
	command -v "$(P4_CROSS_COMPILE)gcc"
	command -v "$(P4_ESPTOOL)"
	python3 "$(ROOT)/tools/build/configure.py" native --kind uboot \
		--source "$(UBOOT_DIR)" --output "$(P4_UBOOT_OUT)" \
		--defconfig espressif_esp32p4_defconfig \
		--fragment "$(UBOOT_DIR)/board/espressif/esp32p4/psram-auto.config" \
		$(P4_CONSOLE_FRAGMENT) \
		--compiler "$$(command -v "$(P4_CROSS_COMPILE)gcc")" --cross "$(P4_CROSS_COMPILE)"
	grep -Fx 'CONFIG_ESP32P4_SPL_PSRAM_AUTOSPEED=y' "$(P4_UBOOT_OUT)/.config"
	grep -Fx 'CONFIG_BOOTDELAY=1' "$(P4_UBOOT_OUT)/.config"
ifeq ($(P4_UBOOT_CONSOLE),usb)
	grep -Fx 'CONFIG_ESP_USB_SERIAL_JTAG_CONSOLE=y' "$(P4_UBOOT_OUT)/.config"
else
	grep -Fx '# CONFIG_ESP_USB_SERIAL_JTAG_CONSOLE is not set' "$(P4_UBOOT_OUT)/.config"
endif
	PYTHONPATH="$(UBOOT_PYTHONPATH)$${PYTHONPATH:+:$$PYTHONPATH}" \
		python3 "$(ROOT)/tools/build/host_python.py" --python "$(HOST_PYTHON)" \
		--shim "$(P4_UBOOT_OUT)/.host-python" -- \
		$(MAKE) -C "$(UBOOT_DIR)" O="$(P4_UBOOT_OUT)" ARCH=riscv \
		CROSS_COMPILE="$(P4_CROSS_COMPILE)" PYTHON="$(HOST_PYTHON)" \
		PYTHON3="$(HOST_PYTHON)" -j$(JOBS)
	@set -eu; \
	for entry in "$(P4_UBOOT_ENTRY):u-boot" "$(P4_SPL_ENTRY):spl/u-boot-spl"; do \
		address=$${entry%%:*}; elf="$(P4_UBOOT_OUT)/$${entry#*:}"; \
		actual=$$("$(P4_CROSS_COMPILE)nm" "$$elf" | awk '$$3 == "_start" {print "0x" $$1}'); \
		if [ "$$actual" != "$$address" ]; then \
			echo "ERROR: $$elf entry $$actual differs from $$address" >&2; exit 1; \
		fi; \
	done
	"$(P4_CROSS_COMPILE)objcopy" -I binary -O elf32-littleriscv -B riscv \
		"$(P4_SPL_PAYLOAD)" "$(P4_UBOOT_OUT)/p4-spl-payload.elf"
	"$(P4_CROSS_COMPILE)objcopy" --change-section-address ".data=$(P4_SPL_ENTRY)" \
		--rename-section .data=.text,alloc,load,readonly,code,contents \
		--set-start "$(P4_SPL_ENTRY)" "$(P4_UBOOT_OUT)/p4-spl-payload.elf" \
		"$(P4_UBOOT_OUT)/p4-spl-rom.elf"
	"$(P4_ESPTOOL)" --chip esp32p4 elf2image --flash-mode qio --flash-freq 80m \
		--flash-size 16MB --min-rev-full 103 --max-rev-full 399 \
		--output "$(P4_SPL_IMAGE)" "$(P4_UBOOT_OUT)/p4-spl-rom.elf"
	python3 "$(ROOT)/tools/checks/p4_boot.py" "$(P4_SPL_IMAGE)" "$(P4_UBOOT_PROPER)"
	cp "$(P4_SPL_IMAGE)" "$(IMAGES_DIR)/spl-p4-$(P4_UBOOT_CONSOLE).bin"
	cp "$(P4_UBOOT_PROPER)" "$(IMAGES_DIR)/uboot-p4-$(P4_UBOOT_CONSOLE).bin"

# Build both board console variants from the same pinned U-Boot source.
p4-uboot-all:
	$(MAKE) -C "$(ROOT)" p4-uboot P4_UBOOT_CONSOLE=uart
	$(MAKE) -C "$(ROOT)" p4-uboot P4_UBOOT_CONSOLE=usb
