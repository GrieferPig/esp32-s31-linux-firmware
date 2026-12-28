#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Entry points retained in the single prelink input for split S31 XIP."""

ROOTS = {
    'common': (
        's31_radio_fw_abi_version',
        's31_radio_common_prepare', 's31_radio_common_coex_init',
        's31_radio_coex_status', 's31_radio_security_feature_control_task',
        's31_radio_sha256_compress',
        's31_rtos_init', 's31_rtos_tick', 's31_linux_timer_next_deadline_ns',
        's31_rtos_hard_tick', 's31_rtos_free', 's31_rtos_task_release',
        'xTaskCreatePinnedToCore', 's31_rtos_isr_depth',
    ),
    'wifi': (
        's31_radio_wifi_feature_prepare', 's31_radio_wifi_feature_start',
        's31_radio_wifi_feature_deinit',
        's31_radio_wifi_feature_control_task', 's31_radio_wifi_scan_task',
        's31_radio_wifi_connect_task', 's31_radio_wifi_disconnect_task',
        's31_radio_wifi_try_send_interface', 's31_radio_wifi_read_mac',
        's31_radio_wifi_clock_enable', 's31_radio_wifi_clock_disable',
        's31_radio_wifi_try_send',
    ),
    'bt': (
        's31_radio_bt_feature_init', 's31_radio_bt_feature_deinit',
        's31_radio_bt_enable_task', 's31_radio_bt_disable_task', 's31_radio_vhci_try_send',
    ),
    'wpan': (
        's31_radio_wpan_feature_control_task',
        'esp_ieee802154_transmit',
    ),
}

# A protocol controller must not shift into the common image merely because
# the firmware adapter already has a different exported entry around it.
# These are dependency checks, not Linux-callable exports. Also retain the
# PHY override anchored explicitly by the captured boot linker flags.
CONTROLLERS = {
    'common': ('include_esp_phy_override',
               # The production IRAM manifest intentionally retains native
               # IPC, interrupt and RTOS hooks outside the ordinary call graph.
               'ipc_task', 'esp_intr_enable_source', 'esp_intr_disable_source',
               'ulTaskGenericNotifyTake', 'xQueueCreateMutexStatic'),
    'wifi': ('esp_wifi_init', 'esp_wifi_deinit'),
    'bt': ('esp_bt_controller_init', 'esp_bt_controller_deinit'),
    'wpan': ('esp_ieee802154_enable', 'esp_ieee802154_disable'),
}


def reachable_roots(exports, controllers):
    return {name: tuple(entries) + tuple(controllers.get(name, ()))
            for name, entries in exports.items()}


if __name__ == '__main__':
    for group in ROOTS.values():
        print(*group)
