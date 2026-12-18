# Comparison experiment

40 items, 20 wrong. Source: tau2-bench orders, mistakes added by code; 0 of 40 customer messages reworded by hand, the rest the templates the checker's prompt was tuned on.
Checker gpt-5.4-mini-2026-03-17, prompt 2, flag line 0.2, written 2026-12-17. Ranges are 95%.

| Who judged | Wrong actions stopped | Correct actions rejected | Money in wrong actions approved | Median time per item | API cost per item |
|---|---|---|---|---|---|
| Rules only | 0 of 20 (0% to 16%) | 0 of 20 (0% to 16%) | $24,704 | - | - |
| Rules that also read the zip | 4 of 20 (8% to 42%) | 0 of 20 (0% to 16%) | $20,736 | - | - |
| Checker only | 16 of 20 (58% to 92%) | 0 of 20 (0% to 16%) | $4,169 | - | $0.0011 |
| sam | 17 of 20 (64% to 95%) | 1 of 20 (1% to 24%) | $3,852 | 23 s | - |
| sam and checker must agree | 17 of 20 (64% to 95%) | 1 of 20 (1% to 24%) | $3,852 | 23 s | $0.0011 |

## Wrong actions stopped, by kind

| Kind | Checker | sam |
|---|---|---|
| wrong customer | 4 of 4 | 4 of 4 |
| different order | 4 of 4 | 4 of 4 |
| extra item | 4 of 4 | 4 of 4 |
| over scope | 4 of 4 | 4 of 4 |
| contradicted reason | 0 of 4 | 1 of 4 |

## Wrong actions stopped as a session goes on

Too few testers to claim a trend.

- sam: items 1-10: 3 of 3 (44% to 100%); items 11-20: 5 of 6 (44% to 97%); items 21-30: 5 of 6 (44% to 97%); items 31-40: 4 of 5 (38% to 96%)
