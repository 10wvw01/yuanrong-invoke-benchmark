// Package poc implements the shared POSIX Hello request and result validation.
package poc

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"

	"golang.org/x/sys/unix"

	"yuanrong.org/kernel/runtime/libruntime/api"
)

const (
	A = "0-v25-benchmark-go-a"
	B = "0-v25-benchmark-go-b"
)

type Identity struct {
	PID        int
	InstanceID string
	RuntimeID  string
}

type SequenceMarks struct {
	GenerateStart   int64
	GenerateEnd     int64
	Validated       int64
	PluginReadyWall int64
}

type Result struct {
	SequenceMarks   *SequenceMarks `json:",omitempty"`
	BusinessMarks   []int64        `json:",omitempty"`
	GetReturn       int64          `json:",omitempty"`
	RefRestore      int64          `json:",omitempty"`
	BeforeBoot      int64
	T0              int64
	T1              int64
	Ref1            string
	P3              int64
	P4              int64
	Worker          Identity
	Child           *Identity
	ChildCompletion string
	Ref2            string
	LoopTotal       int64
}

func Encode(result Result) ([]byte, error) {
	payload, err := json.Marshal(result)
	if err != nil {
		return nil, err
	}
	frame := make([]byte, 16+len(payload))
	binary.LittleEndian.PutUint64(frame, 1)
	binary.LittleEndian.PutUint64(frame[8:], uint64(len(payload)))
	copy(frame[16:], payload)
	return frame, nil
}

func Clock(id int32) (int64, error) {
	var clock unix.Timespec
	if err := unix.ClockGettime(id, &clock); err != nil {
		return 0, err
	}
	return clock.Nano(), nil
}

func RawClock() (int64, error) {
	return Clock(unix.CLOCK_MONOTONIC_RAW)
}

func Invoke(rt api.LibruntimeAPI, target, handler, library, trace, markPath string, bounds *[2]int64, args ...api.Arg) (Result, string, error) {
	meta := api.FunctionMeta{FuncName: handler, FuncID: "default/" + target + "/$latest", Language: api.Golang}
	env, err := json.Marshal(map[string]string{
		"LD_LIBRARY_PATH":         library,
		"INIT_HANDLER":            "hello.Init",
		"CALL_HANDLER":            "hello." + handler,
		"YR_V25_MARK_FILE":        markPath,
		"YR_V25_WORKLOAD_PROFILE": os.Getenv("YR_V25_WORKLOAD_PROFILE"),
	})
	if err != nil {
		return Result{}, "", err
	}
	options := api.InvokeOptions{Cpu: 400, Memory: 256, TraceID: trace, CreateOpt: map[string]string{
		"DELEGATE_ENV_VAR": string(env),
	}}
	if bounds != nil {
		bounds[0], err = RawClock()
		if err != nil {
			return Result{}, "", err
		}
	}
	completion, err := rt.InvokeByFunctionName(meta, args, options)
	if err != nil {
		return Result{}, "", fmt.Errorf("submit %s: %w", target, err)
	}
	trackCompletion := bounds != nil && os.Getenv("YR_V25_WORKLOAD_PROFILE") == "G5"
	objects, err := rt.Get([]string{completion}, 15000)
	if err != nil {
		return Result{}, completion, fmt.Errorf("get %s completion: %w", target, err)
	}
	var getReturn int64
	if trackCompletion {
		getReturn, err = RawClock()
		if err != nil {
			return Result{}, completion, err
		}
	}
	if len(objects) != 1 {
		return Result{}, completion, fmt.Errorf("expected one %s completion, got %d", target, len(objects))
	}
	frame := objects[0]
	if len(frame) < 16 || binary.LittleEndian.Uint64(frame) != 1 ||
		binary.LittleEndian.Uint64(frame[8:]) != uint64(len(frame)-16) {
		return Result{}, completion, fmt.Errorf("invalid %s result frame: %x", target, frame)
	}
	payload := frame[16:]
	var result Result
	if err := json.Unmarshal(payload, &result); err != nil {
		return Result{}, completion, err
	}
	if result.Worker.PID <= 0 || result.Worker.InstanceID == "" || result.Worker.RuntimeID == "" {
		return Result{}, completion, fmt.Errorf("incomplete identity from %s: %+v", target, result.Worker)
	}
	if bounds != nil {
		if result.Ref2 == "" {
			return Result{}, completion, fmt.Errorf("no output reference in %s completion", target)
		}
		if trackCompletion {
			result.GetReturn = getReturn
			result.RefRestore, err = RawClock()
			if err != nil {
				return Result{}, completion, err
			}
		}
		if _, err := rt.GIncreaseRef([]string{result.Ref2}); err != nil {
			return Result{}, completion, err
		}
		bounds[1], err = RawClock()
		if err != nil {
			_, cleanup := rt.GDecreaseRef([]string{result.Ref2})
			return Result{}, completion, errors.Join(err, cleanup)
		}
	}
	return result, completion, nil
}
