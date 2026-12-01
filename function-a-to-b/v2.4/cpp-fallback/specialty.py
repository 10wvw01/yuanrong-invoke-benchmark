"""Resolve C++ and Go specialty probes against the exact capture binaries."""

import hashlib
import re
import subprocess


def output(*args):
    return subprocess.check_output(args, text=True)


def symbol(path, name):
    listing = output("nm", "-D", "-C", "--defined-only", str(path))
    matches = [int(line.split()[0], 16) for line in listing.splitlines()
               if line.split(maxsplit=2)[2].startswith(name)]
    if len(matches) != 1:
        raise RuntimeError(f"expected one ELF symbol for {name}: {matches}")
    return matches[0]


def elf_offset(path, address):
    headers = output("objdump", "-h", str(path))
    match = re.search(r"^\s*\d+\s+\.text\s+([0-9a-f]+)\s+([0-9a-f]+)\s+[0-9a-f]+\s+([0-9a-f]+)",
                      headers, re.MULTILINE)
    size, base, offset = [int(field, 16) for field in match.groups()]
    if not base <= address < base + size:
        raise RuntimeError(f"{address:x} outside {path} ELF text")
    return address - base + offset


def call_sites(path):
    start = symbol(path, "FunctionB(")
    lines = output("objdump", "-dC", f"--start-address={start}", f"--stop-address={start + 300}", str(path))
    for label, target in (("get", "YR::Get<"), ("go", "V24Transform@plt"), ("put", "YR::Put<")):
        hits = [int(match[1], 16) for line in lines.splitlines() if target in line
                and (match := re.match(r"^\s*([0-9a-f]+):\s+e8 (?:[0-9a-f]{2} ){3}[0-9a-f]{2}\s+call", line))]
        if len(hits) != 1:
            raise RuntimeError(f"expected one rel32 call to {target}")
        yield f"{label}_start", hits[0]
        yield f"{label}_end", hits[0] + 5


def probes(args):
    if args.profile == "basic":
        return []
    result = []

    def add(name, path, address, kind="p", fields=""):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result.append(dict(name=name, path=str(path.resolve()), sha256=digest,
                           offset=hex(elf_offset(path, address)), kind=kind, fields=fields))

    if args.profile == "function-system":
        for mark, target in (("cpp_recv", "YR::Libruntime::FSIntfImpl::RecvCallRequest("),
                             ("cpp_dispatch", "YR::Libruntime::InvokeAdaptor::CallHandler("),
                             ("cpp_exec", "YR::internal::FunctionExecutor::ExecuteFunction("),
                             ("cpp_lookup", "YR::internal::FunctionExecutor::ExecNormalFunction("),
                             ("cpp_init", "YR::Libruntime::LibruntimeManager::Init(")):
            add(mark, args.cpp_library, symbol(args.cpp_library, target))
    if args.profile == "data-system":
        for mark, address in call_sites(args.worker):
            add(mark, args.worker, address)
        text = output("objdump", "-d", "--disassemble=main.V24Transform", str(args.go_library))
        lines = [(int(match[1], 16), match[2]) for line in text.splitlines()
                 if (match := re.match(r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{2} )+\s+(\S.*)", line))]
        tests = [index for index, (_, insn) in enumerate(lines) if re.search(r"cmp.*\$0x4e20", insn)]
        if len(tests) != 1:
            raise RuntimeError("missing 20000-iteration loop comparison")
        index = tests[0]
        test = lines[index][0]
        branches = [address for address, insn in lines[:index] if re.search(rf"jmp\s+{test:x}\b", insn)]
        if len(branches) != 1 or not lines[index + 1][1].startswith("jle"):
            raise RuntimeError("unexpected optimized Go loop control flow")
        add("loop_start", args.go_library, branches[0])
        add("loop_end", args.go_library, lines[index + 2][0])
    if args.profile == "completion":
        for mark, target in (("b_return_call", "YR::Libruntime::FSIntf::ReturnCallResult("),
                             ("b_result", "YR::Libruntime::FSIntfImpl::CallResultAsync(")):
            add(mark, args.cpp_library, symbol(args.cpp_library, target))
        spec = args.sdk_spec
        for mark in ("r3", "wait_end", "get_end"):
            kind, offset, *fields = spec[mark]
            with args.sdk.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            result.append(dict(name="a_result" if mark == "r3" else mark, path=str(args.sdk.resolve()), sha256=digest,
                               offset=hex(offset), kind=kind, fields=" ".join(map(str, fields))))
    return result
