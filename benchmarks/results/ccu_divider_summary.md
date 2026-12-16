# OpenSPARC ccu_divider modes

| div | Result | Generated clock cells | Domains | Warnings | Seconds |
|---:|---|---:|---|---|---:|
| 0 | ok | 1 | a | 0 | 2.14 |
| 1 | ok | 1 | a | 0 | 1.99 |
| 2 | ok | 1 | a | 0 | 1.96 |
| 3 | ok | 1 | a | 0 | 2.04 |
| 4 | ok | 1 | a | 0 | 2.15 |
| 5 | ok | 1 | a | 0 | 1.99 |
| 6 | ok | 1 | a | 0 | 2.04 |
| 7 | ok | 1 | a | 0 | 2.79 |
| 8 | ok | 1 | a | 0 | 2.04 |
| 9 | ok | 1 | a | 0 | 2.10 |
| 10 | ok | 1 | a | 0 | 2.11 |
| 11 | ok | 1 | a | 0 | 1.84 |
| 12 | ok | 1 | a | 0 | 2.03 |
| 13 | ok | 1 | a | 0 | 1.97 |
| 14 | ok | 1 | a | 0 | 2.28 |
| 15 | ok | 1 | a | 0 | 2.22 |
| 16 | ok | 1 | a | 0 | 2.01 |
| 17 | ok | 1 | a | 0 | 2.22 |
| 18 | ok | 1 | a | 0 | 3.01 |
| 19 | ok | 1 | a | 0 | 1.97 |
| 20 | ok | 1 | a | 0 | 2.68 |
| 21 | ok | 1 | a | 0 | 2.28 |
| 22 | ok | 1 | a | 0 | 2.79 |
| 23 | ok | 1 | a | 0 | 2.13 |
| 24 | ok | 1 | a | 0 | 2.01 |
| 25 | ok | 1 | a | 0 | 2.10 |
| 26 | ok | 1 | a | 0 | 2.16 |
| 27 | ok | 1 | a | 0 | 1.97 |
| 28 | ok | 1 | a | 0 | 1.98 |
| 29 | ok | 1 | a | 0 | 2.07 |
| 30 | ok | 1 | a | 0 | 2.05 |
| 31 | ok | 1 | a | 0 | 2.39 |

Recognized: 32/32 modes without domain warnings. Total sequential time: 69.51 s.

Source: `mballance/sveditor-ref-designs`, commit `e41d2c5a8138bd0e981e0ccbaca91eeeea7cd1ca`, OpenSPARC T2 `ccu_divider.v` and `ccu_aux.v` (GPLv2). External sources remain in the ignored fetch cache.

`ccu_divider_probe.sv` fixes `DIV` for each mode and adds one observable flip-flop clocked by `clkout`; the upstream RTL is unchanged. Every mode has one recognized generated-clock source, only domain `a`, no crossings, and no warnings.

This is structural clock-mode recognition, not a formal proof of the division ratio or output duty cycle.
