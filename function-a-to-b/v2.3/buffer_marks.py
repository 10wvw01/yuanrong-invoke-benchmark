"""One fixed-width record per serial call, exported by the Driver after T1."""
import mmap
import struct

RECORD = struct.Struct("<12Q")
B_FIELDS = "sample b_tid p3 get_start get_end loop_start loop_end append_start append_end put_start put_end p4".split()
buffer = None


def open_buffer(path):
    global buffer
    if buffer is None:
        with open(path, "r+b") as stream:
            buffer = mmap.mmap(stream.fileno(), 0)
    return buffer
