/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef S31_SOFTMAC_TKIP_H
#define S31_SOFTMAC_TKIP_H

#include <linux/esp32s31-radio-control.h>
#include <stdbool.h>
#include <string.h>

/* Pinned vendor .data.tkip: private cipher 2, 8-byte IV, 12-byte
 * total trailer, of which 8 bytes are the software Michael MIC. */
#define S31_SM_TKIP_ALG 2U
#define S31_SM_TKIP_IV 8U
#define S31_SM_TKIP_MIC 8U
#define S31_SM_TKIP_ICV 4U
#define S31_SM_FCS 4U

static inline bool s31_sm_tkip_key_request(const struct s31_wifi_control *req)
{
	return req->operation == S31_WIFI_SOFTMAC_RX_KEY_ADD &&
	       req->total == S31_SOFTMAC_KEY_RX_TKIP &&
	       req->field < S31_SOFTMAC_GTK_SLOTS && req->offset == req->field &&
	       req->length == S31_SOFTMAC_TKIP_TK_LEN && req->beacon_interval &&
	       req->beacon_interval <= S31_SOFTMAC_TKIP_TOKEN_MAX &&
	       !(req->mac[0] & 1) &&
	       (req->mac[0] | req->mac[1] | req->mac[2] |
		req->mac[3] | req->mac[4] | req->mac[5]);
}

/* Accept only the expected successful MAC-offload descriptor. The pinned
 * sniffer raw dump includes four extra bytes after sig_len; a native
 * TKIP dump without the ICV is therefore dump_len==sig_len. No CRC-error
 * layout, unverified raw frame, truncated tail or unowned GTK can be marked
 * decrypted. Keep the IV (TSC) and Michael MIC for mac80211 to verify. */
static inline unsigned int s31_sm_tkip_rx_len(const uint8_t *frame,
		unsigned int capacity, unsigned int sig_len, unsigned int dump_len,
		unsigned int rx_state, unsigned int rxend_state, bool rxmatch,
		unsigned int keyidx, const uint8_t ta[6])
{
	unsigned int fc, hdr, length;
	const uint8_t *iv;

	if (rx_state || rxend_state || !rxmatch ||
	    dump_len != sig_len || capacity < 24 ||
	    sig_len < 24 + S31_SM_TKIP_IV + S31_SM_TKIP_MIC +
		      S31_SM_TKIP_ICV + S31_SM_FCS)
		return 0;
	fc = frame[0] | ((unsigned int)frame[1] << 8);
	/* Protected FromDS multicast data only, no null data or fragments. */
	if ((fc & 0x470fU) != 0x4208U || (fc & 0x0040U) ||
	    !(frame[4] & 1) || (frame[22] & 15) ||
	    memcmp(frame + 10, ta, 6))
		return 0;

	hdr = 24 + ((fc & 0x0080U) ? ((fc & 0x8000U) ? 6 : 2) : 0);
	length = sig_len - S31_SM_TKIP_ICV - S31_SM_FCS;
	if (length > capacity || length < hdr + S31_SM_TKIP_IV + S31_SM_TKIP_MIC)
		return 0;
	iv = frame + hdr;
	if ((iv[3] & 0x3fU) != 0x20U || (iv[3] >> 6) != keyidx ||
	    iv[1] != ((iv[0] | 0x20U) & 0x7fU))
		return 0;
	return length;
}
#endif
