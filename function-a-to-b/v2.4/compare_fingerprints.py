import re
import subprocess
import sys

def hashes(path):
    symbols = subprocess.check_output(["objdump", "-T", path], text=True)
    sections = subprocess.check_output(["readelf", "-WS", path], text=True)
    base, offset = [int(x, 16) for x in re.search(r"\.rodata\s+PROGBITS\s+(\w+)\s+(\w+)", sections).groups()]
    with open(path, "rb") as binary:
        for address, name in re.findall(r"^(\w+).*go:link.pkghashbytes\.(\S+)", symbols, re.M):
            binary.seek(int(address, 16) - base + offset)
            yield name, binary.read(8).hex()

runtime, plugin = (dict(hashes(path)) for path in sys.argv[1:])
for name in sorted(runtime.keys() & plugin.keys()):
    if runtime[name] != plugin[name]:
        print(name, runtime[name], plugin[name])
