# Generated benchmark tables

Source: 19 raw runs under results/raw/.

## Protocols
| tag | warm-up s | measure s | cooldown s |
|---|---|---|---|
| core-fast | 10 | 30 | 3 |

## Tag `core-fast`

VUs=50, workers=1. Cells are per-run or median across repeats; RPS min–max in parentheses.

| mode | candidate | n | RPS total (min–max) | RPS 2xx | RPS 429 | 2xx share | p50 2xx ms | p95 2xx ms | p99 2xx ms | p95 429 ms | app CPU % | loop p99 ms | pool max | Redis usec/call |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| off | baseline | 1 | 888 (888–888) | 888 | 0 | 100% | 54.6 | 85.4 | 103.5 | 0.0 | 99 | 28.7 | 20 | – |
| minimal | redis_sdk | 1 | 767 (767–767) | 767 | 0 | 100% | 62.2 | 108.1 | 143.9 | 0.0 | 98 | 32.6 | 20 | increx 2.34us, pttl 0.25us |
| minimal | slowapi | 1 | 707 (707–707) | 707 | 0 | 100% | 68.9 | 103.3 | 126.7 | 0.0 | 86 | 25.1 | 20 | evalsha 6.73us, expire 5.09us, incrby 0.91us |
| minimal | limits_direct | 1 | 899 (899–899) | 899 | 0 | 100% | 52.1 | 101.0 | 138.6 | 0.0 | 99 | 24.0 | 20 | evalsha 5.33us, expire 2.43us, incrby 0.67us |
| ip | redis_sdk | 1 | 769 (769–769) | 765 | 4 | 100% | 61.6 | 109.7 | 154.0 | 13.0 | 98 | 35.6 | 20 | increx 1.79us, pttl 0.22us |
| ip | slowapi | 1 | 726 (726–726) | 726 | 0 | 100% | 67.5 | 99.9 | 121.0 | 0.0 | 85 | 27.1 | 20 | evalsha 5.82us, expire 3.19us, incrby 0.80us |
| ip | limits_direct | 1 | 1918 (1918–1918) | 702 | 1217 | 37% | 52.3 | 100.7 | 133.2 | 23.7 | 99 | 26.8 | 20 | evalsha 7.05us, expire 3.07us, incrby 0.81us |
| user | redis_sdk | 1 | 3533 (3533–3533) | 100 | 3433 | 3% | 66.4 | 163.9 | 254.8 | 29.0 | 98 | 30.6 | 20 | increx 1.46us, pttl 0.28us |
| user | slowapi | 1 | 1684 (1684–1684) | 95 | 1589 | 6% | 67.5 | 102.1 | 122.2 | 33.9 | 68 | 31.2 | 20 | evalsha 7.68us, expire 3.49us, incrby 0.91us |
| user | limits_direct | 1 | 5515 (5515–5515) | 33 | 5482 | 1% | 52.2 | 103.7 | 132.8 | 23.5 | 99 | 23.4 | 20 | evalsha 8.47us, expire 3.01us, incrby 0.93us |
| dual | redis_sdk | 1 | 6027 (6027–6027) | 94 | 5933 | 2% | 64.7 | 92.1 | 106.2 | 15.9 | 98 | 25.8 | 20 | increx 1.03us, pttl 0.22us |
| dual | slowapi | 1 | 1304 (1304–1304) | 138 | 1166 | 11% | 81.5 | 125.9 | 152.3 | 42.7 | 66 | 36.8 | 20 | evalsha 5.85us, expire 2.64us, incrby 0.72us |
| dual | limits_direct | 1 | 4851 (4851–4851) | 64 | 4787 | 1% | 58.7 | 85.3 | 98.1 | 24.5 | 99 | 24.4 | 20 | evalsha 7.07us, expire 2.87us, incrby 0.79us |
| endpoint | redis_sdk | 1 | 738 (738–738) | 738 | 0 | 100% | 64.7 | 110.8 | 143.6 | 0.0 | 98 | 32.2 | 20 | increx 1.42us, pttl 0.16us |
| endpoint | slowapi | 1 | 672 (672–672) | 672 | 0 | 100% | 72.9 | 107.9 | 131.4 | 0.0 | 82 | 30.6 | 20 | evalsha 5.52us, expire 2.13us, incrby 0.89us |
| endpoint | limits_direct | 1 | 875 (875–875) | 875 | 0 | 100% | 56.0 | 89.3 | 111.1 | 0.0 | 99 | 24.2 | 20 | evalsha 5.32us, expire 2.18us, incrby 0.79us |
| high | redis_sdk | 1 | 780 (780–780) | 780 | 0 | 100% | 61.9 | 102.0 | 129.1 | 0.0 | 99 | 30.4 | 20 | increx 1.32us, pttl 0.16us |
| high | slowapi | 1 | 671 (671–671) | 671 | 0 | 100% | 73.3 | 106.7 | 128.7 | 0.0 | 82 | 32.1 | 20 | evalsha 5.57us, expire 2.13us, incrby 0.88us |
| high | limits_direct | 1 | 874 (874–874) | 874 | 0 | 100% | 56.0 | 89.2 | 111.6 | 0.0 | 99 | 25.2 | 20 | evalsha 5.39us, expire 1.82us, incrby 0.78us |

## Database / Redis impact

### Database / Redis snapshot (selected VU=50 runs, 2xx+429 during full k6 run)

| candidate | mode | orders added | DB size MiB | Redis peak MiB | Redis top commands (calls, us/call) | top PG statements by total exec ms (calls, mean ms) |
|---|---|---|---|---|---|---|
| baseline | off | 3850 | 19.6 | 7.0 | – | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (13316, 0.19); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (5830, 0.18); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (3850, 0.09); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (3850, 0.07) |
| redis_sdk | minimal | 3333 | 19.4 | 7.0 | pttl 33075/0.25, increx 33075/2.34 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (11476, 0.21); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (5026, 0.18); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (3333, 0.09); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (3333, 0.07) |
| redis_sdk | endpoint | 3307 | 19.6 | 7.0 | pttl 45080/0.16, increx 45080/1.42 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (11428, 0.16); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (4821, 0.14); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (3307, 0.07); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (3307, 0.06) |
| slowapi | ip | 3066 | 19.3 | 7.0 | incrby 32929/0.80, evalsha 32929/5.82, expire 101/3.19 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (10298, 0.13); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (4538, 0.13); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (3066, 0.07); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (3066, 0.05) |
| limits_direct | ip | 2934 | 19.3 | 7.0 | incrby 83458/0.81, evalsha 83458/7.05, expire 101/3.07 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (10423, 0.15); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (4562, 0.12); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (2934, 0.06); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (2934, 0.05) |
| redis_sdk | ip | 3043 | 19.6 | 7.0 | pttl 50273/0.22, increx 50273/1.79 | SELECT count(*) AS count_1 FROM products WHERE products.status = $1::V (10457, 0.22); SELECT products.name, sum(order_items.quantity) AS sum_1, sum(order_it (4492, 0.17); INSERT INTO order_items (order_id, product_id, quantity, unit_price) S (3043, 0.10); INSERT INTO orders (user_id, status, total, created_at) VALUES ($1::IN (3043, 0.08) |

