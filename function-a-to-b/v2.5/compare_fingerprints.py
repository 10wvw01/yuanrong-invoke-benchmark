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
shared = sorted(runtime.keys() & plugin.keys())
if not shared:
    raise SystemExit("No shared Go package fingerprints found")
different = [name for name in shared if runtime[name] != plugin[name]]
print(f"Shared: {len(shared)}, mismatched: {len(different)}")
for name in different:
    print(name, runtime[name], plugin[name])
raise SystemExit(bool(different))
