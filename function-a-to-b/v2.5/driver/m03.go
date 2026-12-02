package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"yuanrong.org/kernel/runtime/poc"
)

var m03ProxyIdentity string

func checkM03Proxy() error {
	pid := os.Getenv("YR_V25_M03_PROXY_PID")
	prefix := "/proc/" + pid
	exe, err := os.Readlink(prefix + "/exe")
	if err != nil || exe != os.Getenv("YR_V25_M03_PROXY_EXE") {
		return fmt.Errorf("proxy executable: %s: %v", exe, err)
	}
	for _, namespace := range []string{"time", "pid"} {
		ours, err := os.Readlink("/proc/self/ns/" + namespace)
		theirs, workerErr := os.Readlink(prefix + "/ns/" + namespace)
		if err != nil || workerErr != nil || ours != theirs {
			return fmt.Errorf("proxy namespace mismatch: %s", namespace)
		}
	}
	stat, err := os.ReadFile(prefix + "/stat")
	if err != nil {
		return err
	}
	fields := strings.Fields(string(stat)[strings.LastIndexByte(string(stat), ')')+1:])
	if len(fields) <= 19 {
		return fmt.Errorf("invalid proxy proc stat")
	}
	if m03ProxyIdentity != "" && fields[19] != m03ProxyIdentity {
		return fmt.Errorf("proxy process was replaced")
	}
	m03ProxyIdentity = fields[19]
	return nil
}

func attachM03(dir string, a, b poc.Identity, aTicks, bTicks int64) error {
	if err := checkM03Proxy(); err != nil {
		return err
	}
	proxy, err := strconv.Atoi(os.Getenv("YR_V25_M03_PROXY_PID"))
	if err != nil || proxy <= 0 || proxy == a.PID || proxy == b.PID {
		return fmt.Errorf("invalid proxy PID: %d", proxy)
	}
	if err := writeJSON(filepath.Join(dir, "process-identities.json"), map[string]any{
		"a": a, "b": b, "proxy_pid": proxy, "proxy_start_ticks": m03ProxyIdentity,
		"a_start_ticks": aTicks, "b_start_ticks": bTicks, "driver_pid": os.Getpid(),
	}); err != nil {
		return err
	}
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		if _, err := os.Stat(filepath.Join(dir, "perf-active")); err == nil {
			return nil
		}
		time.Sleep(20 * time.Millisecond)
	}
	return fmt.Errorf("M02/M03 perf did not acknowledge attach")
}
