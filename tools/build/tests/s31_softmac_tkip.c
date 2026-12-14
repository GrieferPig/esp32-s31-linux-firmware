/* SPDX-License-Identifier: BSD-2-Clause */
/* cc -std=c11 -Wall -Wextra -Werror -I firmware/radio \\
 *   -I "$S31_KERNEL_DIR/include" tools/build/tests/s31_softmac_tkip.c -o tkip-fixture
 */
#include <assert.h>
#include "s31_softmac_tkip.h"

int main(void)
{
	struct s31_wifi_control req = {
		.operation = S31_WIFI_SOFTMAC_RX_KEY_ADD,
		.total = S31_SOFTMAC_KEY_RX_TKIP,
		.field = 1, .offset = 1, .length = S31_SOFTMAC_TKIP_TK_LEN,
		.beacon_interval = 1, .mac = { 2, 0, 0, 0, 0, 1 },
	};
	uint8_t frame[64] = {
		[0] = 0x08, [1] = 0x42, [4] = 1, [10] = 2, [15] = 1,
		[24] = 0x11, [25] = 0x31, [26] = 0x13, [27] = 0x60,
	};
	const unsigned int length = 44;
	const unsigned int sig_len = length + S31_SM_TKIP_ICV + S31_SM_FCS;

	assert(s31_sm_tkip_key_request(&req));
	req.beacon_interval = 255;
	assert(s31_sm_tkip_key_request(&req));
	req.beacon_interval++;
	assert(!s31_sm_tkip_key_request(&req));
	req.beacon_interval = 0;
	assert(!s31_sm_tkip_key_request(&req));
	req.beacon_interval = 2;
	req.total |= S31_SOFTMAC_KEY_TX_CCMP;
	assert(!s31_sm_tkip_key_request(&req));
	req.total = S31_SOFTMAC_KEY_RX_TKIP;
	req.field = req.offset = 4;
	assert(!s31_sm_tkip_key_request(&req));
	req.field = req.offset = 2;
	req.length++;
	assert(!s31_sm_tkip_key_request(&req));
	req.length--;
	assert(s31_sm_tkip_key_request(&req));

	assert(s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, true,
				 1, req.mac) == length);
	assert(!s31_sm_tkip_rx_len(frame, length - 1, sig_len, sig_len, 0, 0, true,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len + 4, 0, 0, true,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len - 4, 0, 0, true,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 1, 0, true,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 1, true,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, false,
				  1, req.mac));
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, true,
				  2, req.mac));
	req.mac[5]++;
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, true,
				  1, req.mac));
	req.mac[5]--;
	frame[22] = 2;
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, true,
				  1, req.mac));
	frame[22] = 0;
	frame[25] = 0;
	assert(!s31_sm_tkip_rx_len(frame, length, sig_len, sig_len, 0, 0, true,
				  1, req.mac));

	/* QoS + HT control, and a frame too short for the complete Michael MIC. */
	frame[0] = 0x88;
	frame[1] = 0xc2;
	frame[30] = 0x11; frame[31] = 0x31;
	frame[32] = 0x13; frame[33] = 0x60;
	assert(s31_sm_tkip_rx_len(frame, length + 2, sig_len + 2, sig_len + 2,
				 0, 0, true, 1, req.mac) == length + 2);
	assert(!s31_sm_tkip_rx_len(frame, length + 1, sig_len + 1, sig_len + 1,
				  0, 0, true, 1, req.mac));
	return 0;
}
