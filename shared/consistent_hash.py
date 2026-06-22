"""Consistent hashing ring.

This is the heart of the distributed design and the #1 viva topic. Read the
comments carefully so you can whiteboard it.

WHY consistent hashing instead of `hash(key) % N`?
    With modulo, changing N (adding/removing a shard) remaps almost EVERY key,
    causing a mass cache miss / data reshuffle. With a hash ring, adding or
    removing a node only moves the keys in ONE arc of the ring (~1/N of keys).

WHY virtual nodes (vnodes)?
    If each physical node sat at a single point on the ring, the arcs between
    them would be wildly uneven -> one shard owns way more keys. Placing each
    node at many points (vnodes) averages this out so load is balanced.
"""

import bisect
import hashlib


class HashRing:
    def __init__(self, nodes=None, vnodes: int = 150):
        self.vnodes = vnodes
        self._sorted_hashes: list[int] = []   # ring positions, kept sorted
        self._hash_to_node: dict[int, str] = {}  # position -> physical node id
        for node in (nodes or []):
            self.add(node)

    @staticmethod
    def _hash(key: str) -> int:
        # md5 is fine here: we want a fast, uniform, deterministic hash, not a
        # cryptographic guarantee. Full 128-bit hex -> int for a large ring space.
        return int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16)

    def add(self, node: str) -> None:
        for i in range(self.vnodes):
            h = self._hash(f"{node}#{i}")
            self._hash_to_node[h] = node
            bisect.insort(self._sorted_hashes, h)

    def remove(self, node: str) -> None:
        for i in range(self.vnodes):
            h = self._hash(f"{node}#{i}")
            self._hash_to_node.pop(h, None)
            idx = bisect.bisect_left(self._sorted_hashes, h)
            if idx < len(self._sorted_hashes) and self._sorted_hashes[idx] == h:
                self._sorted_hashes.pop(idx)

    def get(self, key: str) -> str | None:
        """Return the node that owns `key`: hash the key, then walk CLOCKWISE to
        the first vnode position >= hash (wrapping around at the end)."""
        if not self._sorted_hashes:
            return None
        h = self._hash(key)
        idx = bisect.bisect(self._sorted_hashes, h)
        if idx == len(self._sorted_hashes):  # past the last position -> wrap to first
            idx = 0
        return self._hash_to_node[self._sorted_hashes[idx]]
