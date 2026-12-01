"""Resolve the reviewed offsets against the active fnruntime ELF."""
from bisect import bisect_right
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent


def catalog(library):
    output = subprocess.check_output(["nm","-nC",str(library)],text=True)
    entries = []
    for line in output.splitlines():
        match = re.match(r"^([0-9a-f]+) [tTwW] (.+)", line)
        if match:
            entries.append((int(match[1],16),match[2]))
    addresses = [offset for offset,_ in entries]
    result = {}
    for table in (HERE.parents[1]/"v2.1/probes/spec.json", HERE/"extra.json"):
        for name,(mode,offset,*fields) in json.loads(table.read_text()).items():
            address,symbol = entries[bisect_right(addresses,offset)-1]
            result[name] = dict(offset=hex(offset),symbol=symbol,fetch_args=fields,
                                position="return" if mode=="r" else f"+0x{offset-address:x}")
    return result
