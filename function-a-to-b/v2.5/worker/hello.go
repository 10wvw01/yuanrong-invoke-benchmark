package main

import (
	"fmt"
	"os"
	"strings"

	"yuanrong.org/kernel/runtime/libruntime/api"
	"yuanrong.org/kernel/runtime/m01trace"
	"yuanrong.org/kernel/runtime/m03trace"
	"yuanrong.org/kernel/runtime/poc"
)

var rt api.LibruntimeAPI
var marks *poc.Marks
var timed bool
var detailed bool

func identity() poc.Identity {
	return poc.Identity{PID: os.Getpid(), InstanceID: os.Getenv("INSTANCE_ID"), RuntimeID: os.Getenv("YR_RUNTIME_ID")}
}

func Init(_ []api.Arg, sdk api.LibruntimeAPI) ([]byte, error) {
	rt = sdk
	markFile := os.Getenv("YR_V25_MARK_FILE")
	timed = markFile != "-"
	detailed = os.Getenv("YR_V25_WORKLOAD_PROFILE") == "G4"
	if timed {
		var err error
		marks, err = poc.MapMarks(markFile, 0)
		if err != nil {
			return nil, err
		}
	}
	if os.Getenv("YR_V25_WORKLOAD_PROFILE") == "DebugM01" && os.Getenv("CALL_HANDLER") == "hello.BusinessA" {
		if err := m01trace.Open(markFile + ".m01"); err != nil {
			return nil, err
		}
	}
	if os.Getenv("YR_V25_WORKLOAD_PROFILE") == "DebugM03" && os.Getenv("CALL_HANDLER") == "hello.BusinessBCompat" {
		if err := m03trace.Open(markFile); err != nil {
			return nil, err
		}
	}
	id := identity()
	fmt.Printf("GO_INIT %+v\n", id)
	exe, err := os.Readlink("/proc/self/exe")
	if err != nil {
		return nil, err
	}
	fmt.Printf("GO_EXE %s\n", exe)
	maps, err := os.ReadFile("/proc/self/maps")
	if err != nil {
		return nil, err
	}
	for _, mapping := range strings.Split(string(maps), "\n") {
		if strings.Contains(mapping, "libcpplibruntime.so") || strings.Contains(mapping, "/hello.so") {
			fmt.Println("GO_MAP", mapping)
		}
	}
	return nil, nil
}

func HelloA(_ []api.Arg) ([]byte, error) {
	id := identity()
	fmt.Printf("GO_HELLO_A %+v\n", id)
	child, completion, err := poc.Invoke(rt, poc.B, "HelloB", os.Getenv("LD_LIBRARY_PATH"), "v25-hello-b", "", nil)
	if err != nil {
		return nil, err
	}
	return poc.Encode(poc.Result{Worker: id, Child: &child.Worker, ChildCompletion: completion})
}

func HelloB(_ []api.Arg) ([]byte, error) {
	id := identity()
	fmt.Printf("GO_HELLO_B %+v\n", id)
	return poc.Encode(poc.Result{Worker: id})
}
