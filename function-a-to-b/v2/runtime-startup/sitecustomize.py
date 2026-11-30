"""Configure the isolated V2 client before Driver or Runtime invokes yr.init."""

import ctypes
import os
from pathlib import Path


if "YR_V2_DS_SHIM" in os.environ:
    try:
        import yr.fnruntime

        sdk = Path(yr.fnruntime.__file__).resolve()
        if str(sdk) != os.environ["YR_V2_NATIVE_RUNTIME"]:
            raise RuntimeError("Runtime did not load the benchmark's reviewed binary")
        shim = ctypes.CDLL(os.environ["YR_V2_DS_SHIM"])
        configure = shim.yr_v2_configure_datasystem
        configure.argtypes = (ctypes.c_char_p, ctypes.c_char_p)
        configure.restype = None
        configure(os.fsencode(sdk), os.fsencode(os.environ["YR_V2_DS_LOG_DIR"]))
    except Exception:
        import traceback

        traceback.print_exc()
        os._exit(78)
