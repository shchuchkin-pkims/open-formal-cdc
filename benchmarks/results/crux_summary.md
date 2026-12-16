# Public crux/OpenTitan cases

| Case | Labeled bugs found | M4 | Other formal outcomes | Additional structural paths | Seconds |
|---|---|---|---|---|---:|
| small | 4/4 | hazard_usb_mask_sync1=cex | hs_dma_req=cex, glitch_usb_mask_sync1=cex, conv_usb_mask_synced=cex, en_dma_data__dma_data_out=cex, gray_u_fifo_ptr_gray_q=proven | gpio_in->cpu_status | 5.39 |
| b1 | 1/1 | hazard_ack_sync1=cex | glitch_ack_sync1=cex | state_q->fsm_err_o, token_hash_req->state_q | 9.33 |
| b3 | 1/1 | hazard_err_sync1=cex | glitch_err_sync1=cex, conv_error_flag=cex | none | 65.94 |

Total sequential time: 80.66 s.
Source: `https://github.com/jyrj/crux`, commit `692460bd3c562415ca4e1a33fa85274d26880609`.
The small case has a two-line compatibility copy: redundant declarations of `per_usb_flag` and `aon_error_latch` are removed because they are already declared as output registers.
Safe structural labels are not treated as formal proofs. Counterexamples under the stated input environment remain visible in the table; clock periods are constrained where recorded.

Small safe-path IDs preserved by elaboration: S1, S2, S3, S6, S7.
Unused chains absent after elaboration: S4, S5, S8; these are not counted as passed formal checks.
The `hs_dma_req` and `en_dma_data__dma_data_out` counterexamples show that the safe handshake label needs a protocol assumption; they are not counted as additional confirmed bugs.
