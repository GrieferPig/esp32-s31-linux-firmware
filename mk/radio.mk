# The IDF closure precedes relocatable payload, then Linux precedes final XIP.
S31_RADIO_KSYMS := $(GENERATED_DIR)/radio-kernel-symbols.txt
.PHONY: idf-check radio-idf-deps radio-linux-payload radio-linux-payload-incremental radio-linux-split-payload radio-split-xip
idf-check:
	@test -f "$(IDF_EXPORT)" || { echo "ESP-IDF export.sh missing; set IDF_EXPORT in local.mk" >&2; exit 1; }
	python3 $(ROOT)/tools/checks/versions.py --idf "$(dir $(IDF_EXPORT))" $(if $(filter 1,$(S31_ALLOW_UNPINNED)),--allow-unpinned)
radio-idf-deps: idf-check | $(GENERATED_DIR)
	bash -c 'source "$(IDF_EXPORT)" >/dev/null && IDF_SKIP_CHECK_SUBMODULES=1 python3 "$(ROOT)/tools/build/configure.py" idf --source "$(RADIO_IDF_DEPS_DIR)" --output "$(RADIO_IDF_BUILD)" --jobs "$(JOBS)" --link-list "$(ROOT)/firmware/radio/boot_link.txt"'
radio-linux-payload: radio-idf-deps | $(RADIO_OUT) $(GENERATED_DIR)
	$(MAKE) -C $(RADIO_OUT) -f $(ROOT)/firmware/radio/Makefile O=$(RADIO_OUT) IDF_ROOT="$(IDF_ROOT)" IDF_EXPORT="$(IDF_EXPORT)" \
		ESP_TOOLS="$(ESP_TOOLS)" S31_ALLOW_UNPINNED="$(S31_ALLOW_UNPINNED)" \
		IDF_DEPS_DIR="$(RADIO_IDF_DEPS_DIR)" RADIO_BUILD="$(RADIO_IDF_BUILD)" \
		LINUX_RADIO_FW="$(GENERATED_DIR)/esp32s31-radio-fw-v1.o" LINUX_RADIO_IMPORTS="$(GENERATED_DIR)/esp32s31-radio-imports.S" \
		linux-kbuild
	python3 $(ROOT)/tools/build/configure.py radio-exports --nm "$(CROSS_COMPILE)nm" --payload "$(RADIO_OUT)/linux_radio.localized.o" --output "$(S31_RADIO_KSYMS)"

# One native IDF closure generates independent protocol XIP components. The
# final link is paired with the consumer kernel just like the existing XIP.
S31_SPLIT_GENERATED := $(GENERATED_DIR)/radio-split
radio-linux-split-payload: radio-idf-deps | $(RADIO_OUT) $(GENERATED_DIR)
	$(MAKE) -C $(RADIO_OUT) -f $(ROOT)/firmware/radio/Makefile O=$(RADIO_OUT) IDF_ROOT="$(IDF_ROOT)" IDF_EXPORT="$(IDF_EXPORT)" \
		ESP_TOOLS="$(ESP_TOOLS)" S31_ALLOW_UNPINNED="$(S31_ALLOW_UNPINNED)" \
		IDF_DEPS_DIR="$(RADIO_IDF_DEPS_DIR)" RADIO_BUILD="$(RADIO_IDF_BUILD)" radio-split-plan
	python3 $(ROOT)/tools/build/radio_imports.py \
		--nm "$(ESP_TOOLS)/bin/riscv32-esp-elf-nm" \
		--linked-symbols "$(ROOT)/firmware/radio/linux-radio-linked-imports.txt" \
		"$(RADIO_OUT)/linux_radio.partition.o" "$(S31_SPLIT_GENERATED)/esp32s31-radio-imports.S"
	python3 $(ROOT)/tools/build/configure.py radio-exports --nm "$(ESP_TOOLS)/bin/riscv32-esp-elf-nm" \
		--payload "$(RADIO_OUT)/linux_radio.partition.o" --output "$(S31_SPLIT_GENERATED)/radio-kernel-symbols.txt"
	python3 $(ROOT)/tools/build/firmware_package.py record-split --output "$(BUILD_DIR)"

radio-split-xip: radio-linux-split-payload | $(IMAGES_DIR)
	@test -f "$(S31_SPLIT_VMLINUX)" || { echo 'Set S31_SPLIT_VMLINUX to the paired S31 kernel vmlinux' >&2; exit 1; }
	python3 $(ROOT)/tools/build/radio_split_image.py \
		--prefix "$(ESP_TOOLS)/bin/riscv32-esp-elf-" --kernel "$(S31_SPLIT_VMLINUX)" \
		--payload "$(RADIO_OUT)/linux_radio.partition.o" \
		--imports "$(ROOT)/firmware/radio/linux-radio-linked-imports.txt" \
		--iram "$(ROOT)/firmware/radio/wifi_sram_symbols.txt" --output "$(IMAGES_DIR)/s31-radio"
