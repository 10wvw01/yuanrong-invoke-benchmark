package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

type nativeEvent struct {
	ns      int64
	request string
	object  string
}

type nativeKey struct {
	pid  int
	name string
}

var eventLine = regexp.MustCompile(`^\s*(\d+)/\d+\s+(\d+)\.(\d{9}):\s+yr25_\w+:(\w+): .*?`)
var requestField = regexp.MustCompile(`\brequest="([a-f0-9]{18})"`)
var objectField = regexp.MustCompile(`\bobject="([^"]+)"`)

func verifyPerf(directory, profile string) error {
	attributes, err := os.ReadFile(filepath.Join(directory, "perf-attributes.log"))
	if err != nil {
		return err
	}
	inventory, err := os.ReadFile(filepath.Join(directory, "probe-inventory.txt"))
	if err != nil {
		return err
	}
	registered := strings.Fields(string(inventory))
	var count int
	for _, line := range strings.Split(string(attributes), "\n") {
		if strings.HasPrefix(line, "yr25_") {
			count++
			if !strings.Contains(line, "use_clockid: 1, clockid: 4") {
				return fmt.Errorf("native perf clock mismatch")
			}
		}
	}
	if count != len(registered) {
		return fmt.Errorf("native probe count mismatch")
	}
	remaining, err := os.ReadFile(filepath.Join(directory, "remaining-probes.txt"))
	if err != nil || len(remaining) != 0 {
		return fmt.Errorf("probe cleanup missing or incomplete")
	}
	raw, err := os.Open(filepath.Join(directory, "perf-decoded.log"))
	if err != nil {
		return err
	}
	defer raw.Close()
	events := map[nativeKey][]nativeEvent{}
	hits := map[string]int{}
	scan := bufio.NewScanner(raw)
	for scan.Scan() {
		line := scan.Text()
		if strings.Contains(strings.ToLower(line), "lost") {
			return fmt.Errorf("perf reported lost events: %s", line)
		}
		match := eventLine.FindStringSubmatch(line)
		if match == nil {
			continue
		}
		pid, _ := strconv.Atoi(match[1])
		sec, _ := strconv.ParseInt(match[2], 10, 64)
		ns, _ := strconv.ParseInt(match[3], 10, 64)
		event := nativeEvent{ns: sec*1e9 + ns}
		if req := requestField.FindStringSubmatch(line); req != nil {
			event.request = req[1]
		}
		if obj := objectField.FindStringSubmatch(line); obj != nil {
			event.object = obj[1]
		}
		key := nativeKey{pid, match[4]}
		events[key] = append(events[key], event)
		hits[key.name]++
	}
	if err := scan.Err(); err != nil {
		return err
	}
	paths, err := filepath.Glob(filepath.Join(directory, "job-*", "samples.jsonl"))
	if err != nil || len(paths) == 0 {
		return fmt.Errorf("missing raw group samples: %w", err)
	}
	out, err := os.Create(filepath.Join(directory, "audited-samples.jsonl"))
	if err != nil {
		return err
	}
	defer out.Close()
	enc := json.NewEncoder(out)
	linked := 0
	for _, path := range paths {
		samples, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		for _, line := range strings.Split(strings.TrimSpace(string(samples)), "\n") {
			var sample pathSample
			if err := json.Unmarshal([]byte(line), &sample); err != nil {
				return err
			}
			stamps, err := matchEvents(events, sample, profile)
			if err != nil {
				return fmt.Errorf("%s %s %d: %w", path, sample.State, sample.Index, err)
			}
			linked += len(stamps)
			if err := enc.Encode(struct {
				pathSample
				Native map[string]int64 `json:"native"`
			}{sample, stamps}); err != nil {
				return err
			}
		}
	}
	return writeJSON(filepath.Join(directory, "capture.json"), map[string]any{
		"physical_probes": count, "lost_events": 0, "hits": hits, "linked": linked,
		"clock": "CLOCK_MONOTONIC_RAW", "probes_clean": true,
	})
}

func matchEvents(events map[nativeKey][]nativeEvent, sample pathSample, profile string) (map[string]int64, error) {
	row := sample.Data
	a, b := row.Worker.PID, row.Child.PID
	request := strings.TrimSuffix(row.ChildCompletion, "00")
	stamps := map[string]int64{}
	var checkErr error
	pick := func(label string, pid int, name string, from, to int64, id string) {
		count := 0
		for _, event := range events[nativeKey{pid, name}] {
			if event.ns < from || event.ns > to || (id != "" && event.request != id && event.object != id) {
				continue
			}
			count++
			stamps[label] = event.ns
		}
		if count != 1 && checkErr == nil {
			checkErr = fmt.Errorf("%s expected one event, got %d", label, count)
		}
	}
	pick("p1", a, "p1", row.T0, row.P3, request)
	pick("p2", a, "p2", row.T0, row.P3, request)
	if checkErr != nil {
		return nil, checkErr
	}
	if !(row.T0 < stamps["p1"] && stamps["p1"] < stamps["p2"] && stamps["p2"] < row.P3 &&
		row.P3 < row.P4 && row.P4 < row.T1) {
		return nil, fmt.Errorf("six timestamps are unordered")
	}
	switch profile {
	case "G3":
		if sample.State == "cold" {
			pick("init", b, "init", row.T0, stamps["p2"], "")
			pick("init_end", b, "init_end", row.T0, stamps["p2"], "")
		}
		pick("callback", b, "callback", stamps["p2"], row.P3, "")
	case "G4":
		if len(row.BusinessMarks) != 5 || row.BusinessMarks[0] < row.P3 || row.BusinessMarks[4] > row.P4 ||
			!slices.IsSorted(row.BusinessMarks) {
			return nil, fmt.Errorf("invalid Go business subintervals")
		}
		pick("get", b, "get", row.P3, row.P4, row.Ref1)
		pick("get_end", b, "get_end", row.P3, row.P4, "")
		pick("put", b, "put", row.P3, row.P4, row.Ref2)
		pick("put_end", b, "put_end", row.P3, row.P4, "")
	case "G5":
		if !(row.P4 < row.GetReturn && row.GetReturn < row.RefRestore && row.RefRestore < row.T1) {
			return nil, fmt.Errorf("invalid Go completion subintervals")
		}
		pick("get_completion", a, "get", row.T0, row.T1, row.ChildCompletion)
		pick("get_completion_end", a, "get_end", row.P4, row.T1, "")
		pick("put_completion", b, "put", row.P4, row.T1, row.ChildCompletion)
		pick("put_completion_end", b, "put_end", row.P4, row.T1, "")
		pick("recover_ref2", a, "incref", row.P4, row.T1, row.Ref2)
	}
	return stamps, checkErr
}

func writeJSON(path string, value any) error {
	body, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(body, '\n'), 0600)
}
