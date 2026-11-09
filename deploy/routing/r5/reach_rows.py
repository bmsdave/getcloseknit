"""The England reach matrix's sparse rows file (docs/reach-map.md section 12), stdlib only: R5's pack step, the street
modes and the loader all read or write it.

England has 33,755 LSOAs, so a dense band would be 3.4 GB and mostly "over 120 min". A file lists, for each destination,
only the origins that reach it within the cap:

    header   b"CKR1", 12 ascii bytes of the order's hash, u32 N (the order's length)
    record   u32 destination index, u32 count, count x u16 origin index (strictly ascending),
             then count bytes each of p10, p50 and p90

Integers are little-endian; an index points into the England order (every England LSOA, ascending by byte value). A pair
is listed when p10 is under the cap; p50 and p90 may still read 255. A pair not listed is over the cap, has no trip, or
was not computed: the loader keeps the tiles' origins to tell those apart. Records are ascending by destination.
"""
from __future__ import annotations

import array
import hashlib
import struct
import sys
from typing import BinaryIO, Iterator, NamedTuple

MAGIC = b"CKR1"
CAP = 120
UNREACHABLE = 255
MAX_ORDER = 65535  # origin indices are u16
_HEADER = struct.Struct("<4s12sI")
_RECORD = struct.Struct("<II")


class Row(NamedTuple):
    destination: int
    origins: array.array  # 'H'
    p10: bytes
    p50: bytes
    p90: bytes


def order_hash(order: list[str]) -> str:
    return hashlib.sha256("\n".join(order).encode()).hexdigest()[:12]


def write_header(out: BinaryIO, order: list[str]) -> None:
    if len(order) > MAX_ORDER:
        raise ValueError(f"order of {len(order)} ids does not fit u16 origin indices")
    out.write(_HEADER.pack(MAGIC, order_hash(order).encode(), len(order)))


def write_row(out: BinaryIO, destination: int, origins: list[int], p10: bytes, p50: bytes, p90: bytes) -> None:
    indices = array.array("H", origins)
    if sys.byteorder != "little":
        indices.byteswap()
    out.write(_RECORD.pack(destination, len(origins)))
    out.write(indices.tobytes())
    out.write(bytes(p10) + bytes(p50) + bytes(p90))


def read_header(source: BinaryIO) -> tuple[str, int]:
    magic, hashed, n = _HEADER.unpack(source.read(_HEADER.size))
    if magic != MAGIC:
        raise ValueError(f"not a reach rows file: magic {magic!r}")
    return hashed.decode(), n


def read_rows(source: BinaryIO) -> Iterator[Row]:
    while head := source.read(_RECORD.size):
        destination, count = _RECORD.unpack(head)
        origins = array.array("H")
        origins.frombytes(source.read(2 * count))
        if sys.byteorder != "little":
            origins.byteswap()
        values = source.read(3 * count)
        if len(values) != 3 * count:
            raise ValueError(f"truncated record for destination {destination}")
        yield Row(destination, origins, values[:count], values[count:2 * count], values[2 * count:])


def to_byte(minutes: float | int | None) -> int:
    if minutes is None or round(minutes) > CAP:
        return UNREACHABLE
    return round(minutes)
