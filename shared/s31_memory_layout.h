/* SPDX-License-Identifier: GPL-2.0-only OR Apache-2.0 */
#ifndef S31_MEMORY_LAYOUT_H
#define S31_MEMORY_LAYOUT_H

/* Cached PSRAM base shared by both HP harts (SPL maps 16/32/64 MiB dynamically). */
#define S31_PSRAM_BASE                 0x50000000U
#define S31_PSRAM_SIZE                 0x01000000U

/*
 * Contiguous HP SRAM layout (0x2F000000..0x2F07FFFF, 512 KiB):
 *   0x2F000000..0x2F00CFFF ( 52 KiB) OpenSBI RW (.data/.bss, 2x4 KiB stacks, 32 KiB heap)
 *   0x2F00D000..0x2F01387F ( 26 KiB) Linux DMA descriptors (AXI/AHB GDMA, USB local, UHCI)
 *   0x2F013880..0x2F0143FF (2.9 KiB) Radio synchronous-exception stack & guard
 *   0x2F015000..0x2F026FFF ( 72 KiB) Wi-Fi IRAM (4 KiB aligned, mapped at 0xBE420000)
 *   0x2F027000..0x2F062FFF (240 KiB) Radio contiguous main heap
 *   0x2F063000..0x2F07CFAF (~104 KiB) Contiguous free HP SRAM at end
 *   0x2F07CFB0..0x2F07FFFF (~12 KiB) ROM stack & legacy data (reserved)
 */
#define S31_OPENSBI_RW_BASE            0x2F000000U
#define S31_OPENSBI_RW_END             0x2F00D000U
#define S31_OPENSBI_RW_SIZE            (S31_OPENSBI_RW_END - S31_OPENSBI_RW_BASE)

#define S31_AXI_DESC_BASE              0x2F00D000U
#define S31_AXI_DESC_SIZE              0x00003000U
#define S31_AHB_DESC_BASE              0x2F010000U
#define S31_AHB_DESC_SIZE              0x00001000U
#define S31_USB_LOCAL_BASE             0x2F011000U
#define S31_USB_LOCAL_SIZE             0x00000040U
#define S31_UART_DMA_BASE              0x2F011080U
#define S31_UART_DMA_SIZE              0x00002800U
#define S31_LINUX_DMA_END              (S31_UART_DMA_BASE + S31_UART_DMA_SIZE)

#define S31_RADIO_EXC_BASE             0x2F013880U
#define S31_RADIO_EXC_END              0x2F014400U
#define S31_WIFI_IRAM_BASE             0x2F015000U
#define S31_WIFI_IRAM_SIZE             0x00012000U

#define S31_RADIO_HEAP_BASE            0x2F027000U
#define S31_RADIO_HEAP_END             0x2F063000U
#define S31_RADIO_HEAP_SIZE            (S31_RADIO_HEAP_END - S31_RADIO_HEAP_BASE)

/* Contiguous free HP SRAM at the end below SOC_ROM_STACK_START (0x2F07CFB0). */
#define S31_HP_FREE_BASE               0x2F063000U
#define S31_HP_FREE_END                0x2F07CFB0U
#define S31_HP_FREE_SIZE               (S31_HP_FREE_END - S31_HP_FREE_BASE)

#if S31_OPENSBI_RW_END != S31_AXI_DESC_BASE
#error "OpenSBI RW and AXI descriptors must be contiguous"
#endif

#if S31_AXI_DESC_BASE + S31_AXI_DESC_SIZE != S31_AHB_DESC_BASE
#error "AXI and AHB descriptor regions must be contiguous"
#endif

#if S31_AHB_DESC_BASE + S31_AHB_DESC_SIZE != S31_USB_LOCAL_BASE
#error "AHB descriptors must end at USB local SRAM"
#endif

#if S31_LINUX_DMA_END != S31_RADIO_EXC_BASE
#error "Linux DMA region and radio exception stack must be contiguous"
#endif

#if S31_WIFI_IRAM_BASE + S31_WIFI_IRAM_SIZE != S31_RADIO_HEAP_BASE
#error "Wi-Fi IRAM and radio main heap must be contiguous"
#endif

#if S31_RADIO_HEAP_END != S31_HP_FREE_BASE
#error "Radio heap must end at the trailing free HP SRAM region"
#endif

#endif /* S31_MEMORY_LAYOUT_H */
