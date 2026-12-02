package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"

	"yuanrong.org/kernel/runtime/libruntime/api"
	"yuanrong.org/kernel/runtime/libruntime/libruntimesdkimpl"
	"yuanrong.org/kernel/runtime/m01trace"
	"yuanrong.org/kernel/runtime/m03trace"
	"yuanrong.org/kernel/runtime/poc"
)

type clockAnchor struct {
	RawBefore int64
	Wall      int64
	RawAfter  int64
}

type sequenceTiming struct {
	DriverStart  int64
	DriverResult int64
	Before       clockAnchor
	After        clockAnchor
}

func anchorClock() (clockAnchor, error) {
	var best clockAnchor
	for range 5 {
		before, err := poc.RawClock()
		if err != nil {
			return clockAnchor{}, err
		}
		wall := time.Now().UnixNano()
		after, err := poc.RawClock()
		if err != nil {
			return clockAnchor{}, err
		}
		if best.Wall == 0 || after-before < best.RawAfter-best.RawBefore {
			best = clockAnchor{before, wall, after}
		}
	}
	return best, nil
}

type pathSample struct {
	Timing           *sequenceTiming `json:"timing,omitempty"`
	State            string          `json:"state"`
	Index            int             `json:"index"`
	StartTicks       int64           `json:"b_start_ticks"`
	ClockHz          int64           `json:"clock_hz"`
	Sequence         uint64          `json:"sequence"`
	DriverCompletion string          `json:"driver_completion"`
	Data             poc.Result      `json:"data"`
}

func startTicks(id poc.Identity, runtimeExe, nativeLibrary string) (int64, error) {
	proc := fmt.Sprintf("/proc/%d", id.PID)
	executable, err := os.Readlink(proc + "/exe")
	if err != nil {
		return 0, err
	}
	environment, err := os.ReadFile(proc + "/environ")
	if err != nil {
		return 0, err
	}
	env := strings.Split(string(environment), "\x00")
	maps, err := os.ReadFile(proc + "/maps")
	if err != nil {
		return 0, err
	}
	if executable != runtimeExe || !strings.Contains(string(maps), nativeLibrary+"\n") ||
		!slices.Contains(env, "INSTANCE_ID="+id.InstanceID) || !slices.Contains(env, "YR_RUNTIME_ID="+id.RuntimeID) {
		return 0, fmt.Errorf("worker identity mismatch: %+v", id)
	}
	for _, ns := range []string{"pid", "time"} {
		mine, ownErr := os.Readlink("/proc/self/ns/" + ns)
		theirs, workerErr := os.Readlink(proc + "/ns/" + ns)
		if err := errors.Join(ownErr, workerErr); err != nil {
			return 0, err
		}
		if mine != theirs {
			return 0, fmt.Errorf("worker namespace mismatch: %s", ns)
		}
	}
	stat, err := os.ReadFile(proc + "/stat")
	if err != nil {
		return 0, err
	}
	columns := strings.Fields(string(stat)[strings.LastIndexByte(string(stat), ')')+1:])
	if len(columns) < 20 {
		return 0, fmt.Errorf("invalid process stat for worker %d", id.PID)
	}
	return strconv.ParseInt(columns[19], 10, 64)
}

func stableWarmup(values []int64) bool {
	orderedMedian := func(values []int64) float64 {
		sorted := slices.Clone(values)
		slices.Sort(sorted)
		middle := len(sorted) / 2
		if len(sorted)%2 != 0 {
			return float64(sorted[middle])
		}
		return float64(sorted[middle-1]+sorted[middle]) / 2
	}
	recent := values[len(values)-10:]
	before, after := orderedMedian(recent[:5]), orderedMedian(recent[5:])
	median := orderedMedian(recent)
	if after < before*0.95 || after > before*1.05 {
		return false
	}
	for _, value := range recent {
		if v := float64(value); v < median/2 || v > median*2 {
			return false
		}
	}
	return true
}

func pathJob(library, dir string, hotCount int, profile string, fixedWarmup bool) error {
	if hotCount < 0 || hotCount > 1000 {
		return fmt.Errorf("invalid hot sample count: %d", hotCount)
	}
	if err := os.Mkdir(dir, 0700); err != nil {
		return err
	}
	path := "-"
	if hasProbes(profile) {
		path = filepath.Join(dir, "marks.bin")
	}
	m03 := profile == "DebugM03"
	debug := profile == "DebugM01" || m03
	if m03 {
		path = filepath.Join(dir, "marks.bin")
		if err := m03trace.Create(path); err != nil {
			return err
		}
	} else if debug {
		path = filepath.Join(dir, "marks.bin")
		if err := m01trace.Create(path + ".m01"); err != nil {
			return err
		}
	}
	var marks *poc.Marks
	var err error
	if path != "-" {
		marks, err = poc.MapMarks(path, 1+50+hotCount)
	}
	if err != nil {
		return err
	}
	defer marks.Close()
	rows, err := os.OpenFile(filepath.Join(dir, "samples.jsonl"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer rows.Close()
	enc := json.NewEncoder(rows)
	clockTicks, err := exec.Command("getconf", "CLK_TCK").Output()
	if err != nil {
		return err
	}
	hz, err := strconv.ParseInt(strings.TrimSpace(string(clockTicks)), 10, 64)
	if err != nil || hz <= 0 {
		return fmt.Errorf("invalid CLK_TCK: %q", clockTicks)
	}

	rt := libruntimesdkimpl.NewLibruntimeSDKImpl()
	const handler = "BusinessA"
	target := poc.A + "-data"
	ready, readyCompletion, err := poc.Invoke(rt, target, handler, library, "v25-path-ready", path, nil, api.Arg{Data: []byte("ready")})
	if err != nil {
		return err
	}
	exe := filepath.Join(library, "goruntime")
	lib := filepath.Join(library, "libcpplibruntime.so")
	aTicks, err := startTicks(ready.Worker, exe, lib)
	if err != nil {
		return err
	}
	if _, err := rt.GDecreaseRef([]string{readyCompletion}); err != nil {
		return err
	}
	fmt.Printf("GO_PATH_A_READY %+v\n", ready.Worker)
	var b poc.Identity
	var sequence uint64
	var bTicks int64
	seen := map[string]bool{}
	call := func(state string, index int) (_ int64, err error) {
		if marks != nil {
			marks.Select(sequence)
		}
		var timing *sequenceTiming
		if os.Getenv("YR_V25_WORKLOAD_PROFILE") == "Sequence" {
			timing = &sequenceTiming{}
			timing.Before, err = anchorClock()
			if err != nil {
				return 0, err
			}
			timing.DriverStart, err = poc.RawClock()
			if err != nil {
				return 0, err
			}
		}
		trace := fmt.Sprintf("v25-path-%d-%s-%d", os.Getpid(), state, index)
		result, completion, err := poc.Invoke(rt, target, handler, library, trace, path, nil)
		if err != nil {
			return 0, err
		}
		if timing != nil {
			timing.DriverResult, err = poc.RawClock()
			if err != nil {
				return 0, err
			}
			timing.After, err = anchorClock()
			if err != nil {
				return 0, err
			}
		}
		defer func() {
			_, cleanupErr := rt.GDecreaseRef([]string{completion})
			err = errors.Join(err, cleanupErr)
		}()
		if result.Worker != ready.Worker || result.Child == nil || result.Child.PID == result.Worker.PID ||
			result.Child.InstanceID == result.Worker.InstanceID || result.Child.RuntimeID == result.Worker.RuntimeID ||
			result.LoopTotal != 200010000 {
			return 0, fmt.Errorf("unexpected worker result: %+v", result)
		}
		if sequence == 0 {
			b = *result.Child
			ticks, err := startTicks(b, exe, lib)
			if err != nil {
				return 0, err
			}
			bTicks = ticks
			if ticks < result.BeforeBoot*hz/1e9 {
				return 0, fmt.Errorf("B existed before cold submission: %d", b.PID)
			}
		} else if *result.Child != b {
			return 0, fmt.Errorf("B instance changed: %+v", result.Child)
		}
		if debug {
			for _, worker := range []struct {
				id    poc.Identity
				ticks int64
			}{{ready.Worker, aTicks}, {b, bTicks}} {
				ticks, err := startTicks(worker.id, exe, lib)
				if err != nil || ticks != worker.ticks {
					return 0, fmt.Errorf("worker changed during sample %d: %+v start=%d expected=%d: %v",
						index, worker.id, ticks, worker.ticks, err)
				}
			}
		}
		for _, id := range []string{result.Ref1, result.Ref2, result.ChildCompletion, completion} {
			if id == "" || seen[id] {
				return 0, fmt.Errorf("invalid or repeated object ID %q", id)
			}
			seen[id] = true
		}
		if result.T0 <= 0 || result.T1 <= result.T0 {
			return 0, fmt.Errorf("invalid end-to-end clock interval")
		}
		if marks != nil {
			p3, p4, err := marks.Read(sequence)
			if err != nil {
				return 0, err
			}
			if p3 != result.P3 || p4 != result.P4 || !(result.T0 < p3 && p3 < p4 && p4 < result.T1) {
				return 0, fmt.Errorf("inconsistent clock or mmap record")
			}
		} else if result.P3 != 0 || result.P4 != 0 {
			return 0, fmt.Errorf("unexpected worker timing in control")
		}
		if _, err := rt.GIncreaseRef([]string{result.Ref2}); err != nil {
			return 0, err
		}
		if _, err := rt.GDecreaseRef([]string{result.Ref2}); err != nil {
			return 0, err
		}
		if err := enc.Encode(pathSample{timing, state, index, bTicks, hz, sequence, completion, result}); err != nil {
			return 0, err
		}
		sequence++
		return result.T1 - result.T0, nil
	}
	if debug {
		if err := writeJSON(filepath.Join(dir, "driver-identity.json"), map[string]any{
			"driver_pid": os.Getpid(), "a": ready.Worker, "a_start_ticks": aTicks, "library": lib,
		}); err != nil {
			return err
		}
		for i := 1; i <= m01trace.Samples; i++ {
			state := "formal"
			if i <= 30 {
				state = "warmup"
			}
			if _, err := call(state, i); err != nil {
				return fmt.Errorf("%s sample %d: %w", profile, i, err)
			}
			if m03 && i == 1 {
				if err := attachM03(dir, ready.Worker, b, aTicks, bTicks); err != nil {
					return err
				}
			}
			if m03 {
				if err := checkM03Proxy(); err != nil {
					return err
				}
			}
		}
		return nil
	}
	if _, err := call("cold", 1); err != nil {
		return err
	}
	if hotCount == 0 {
		return nil
	}
	warm := make([]int64, 0, 50)
	warmStable := false
	for len(warm) < 50 {
		duration, err := call("warmup", len(warm)+1)
		if err != nil {
			return err
		}
		warm = append(warm, duration)
		if !fixedWarmup && len(warm) >= 20 && stableWarmup(warm) {
			warmStable = true
			break
		}
	}
	if fixedWarmup {
		warmStable = stableWarmup(warm)
	}
	fmt.Printf("GO_PATH_WARMUP count=%d stable=%t\n", len(warm), warmStable)
	if fixedWarmup && !warmStable {
		return fmt.Errorf("warmup did not stabilize at sample 50")
	}
	for i := 1; i <= hotCount; i++ {
		if _, err := call("hot", i); err != nil {
			return err
		}
	}
	return nil
}
