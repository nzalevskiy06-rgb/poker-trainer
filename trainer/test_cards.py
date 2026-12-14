"""Verify eval7 against an independent brute-force 5-card evaluator."""
import random
from itertools import combinations
from trainer.cards import eval7, card, describe, equity, equity_vs_random


def slow5(cs):
    ranks = sorted([c >> 2 for c in cs], reverse=True)
    suits = [c & 3 for c in cs]
    flush = len(set(suits)) == 1
    uniq = sorted(set(ranks), reverse=True)
    straight_hi = -1
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_hi = uniq[0]
        elif uniq == [12, 3, 2, 1, 0]:
            straight_hi = 3
    from collections import Counter
    cnt = Counter(ranks)
    groups = sorted(cnt.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    pattern = [g[1] for g in groups]
    order = [g[0] for g in groups]
    if flush and straight_hi >= 0:
        return (8, [straight_hi])
    if pattern == [4, 1]:
        return (7, order)
    if pattern == [3, 2]:
        return (6, order)
    if flush:
        return (5, ranks)
    if straight_hi >= 0:
        return (4, [straight_hi])
    if pattern == [3, 1, 1]:
        return (3, order)
    if pattern == [2, 2, 1]:
        return (2, order)
    if pattern == [2, 1, 1, 1]:
        return (1, order)
    return (0, ranks)


def slow7(cs):
    return max(slow5(c) for c in combinations(cs, 5))


def main():
    rng = random.Random(1)
    n = 40000
    for i in range(n):
        deck = list(range(52))
        rng.shuffle(deck)
        a, b = deck[:7], deck[7:14]
        fa, fb = eval7(a), eval7(b)
        sa, sb = slow7(a), slow7(b)
        assert (fa >> 20) == sa[0], (a, describe(fa), sa)
        cmp_fast = (fa > fb) - (fa < fb)
        cmp_slow = (sa > sb) - (sa < sb)
        assert cmp_fast == cmp_slow, (a, b, fa, fb, sa, sb)
    print("eval7 ok on", n, "random pairs")
    # known equities
    aa = [card("As"), card("Ad")]
    kk = [card("Ks"), card("Kd")]
    e = equity(aa, [kk], [], n=20000)
    print("AA vs KK preflop ~0.82:", round(e, 3))
    assert 0.79 < e < 0.85
    e = equity_vs_random(aa, [], 1, n=20000)
    print("AA vs random ~0.85:", round(e, 3))
    assert 0.83 < e < 0.87
    import time
    cs = deck[:7]
    t = time.perf_counter()
    for _ in range(100000):
        eval7(cs)
    dt = time.perf_counter() - t
    print(f"eval7 speed: {100000/dt/1000:.0f}k evals/s")


if __name__ == "__main__":
    main()
