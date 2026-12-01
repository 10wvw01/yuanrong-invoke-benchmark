package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"syscall"
	"time"
)

var groups = []string{"G0", "G2", "Control", "G3", "Control-G3", "G4", "G5", "Control-G5"}

func hasProbes(profile string) bool {
	return slices.Contains([]string{"G1", "G2", "G3", "G4", "G5"}, profile)
}

type groupCapture struct {
	Group  string `json:"group"`
	Round  int    `json:"round"`
	Cold   int    `json:"cold"`
	Hot    int    `json:"hot"`
	Warmup int    `json:"warmup,omitempty"`
}

func runMatrix(server, ds, library, probe, root string, smoke, resume bool) error {
	if probe == "" {
		return fmt.Errorf("matrix requires --probe-runner")
	}
	path := filepath.Join(root, "completed.jsonl")
	var completed []groupCapture
	flags := os.O_WRONLY | os.O_CREATE | os.O_EXCL
	if resume {
		if smoke {
			return fmt.Errorf("cannot resume a smoke run")
		}
		file, err := os.Open(path)
		if err != nil {
			return err
		}
		decoder := json.NewDecoder(file)
		for {
			var group groupCapture
			if err := decoder.Decode(&group); errors.Is(err, io.EOF) {
				break
			} else if err != nil {
				file.Close()
				return err
			}
			completed = append(completed, group)
		}
		if err := file.Close(); err != nil {
			return err
		}
		if len(completed) > 3*len(groups) {
			return fmt.Errorf("completed manifest exceeds formal schedule")
		}
		flags = os.O_WRONLY | os.O_APPEND
	} else if err := os.Mkdir(root, 0700); err != nil {
		return err
	}
	manifest, err := os.OpenFile(path, flags, 0600)
	if err != nil {
		return err
	}
	defer manifest.Close()
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	rounds := 3
	if smoke {
		rounds = 1
	}
	enc := json.NewEncoder(manifest)
	scheduled := 0
	for round := 1; round <= rounds; round++ {
		order := slices.Clone(groups)
		if round%2 == 0 {
			slices.Reverse(order)
		}
		for _, profile := range order {
			cold, hot := groupCounts(smoke)
			warmup := 0
			if !smoke {
				warmup = 50
			}
			plan := groupCapture{profile, round, cold, hot, warmup}
			if scheduled < len(completed) {
				if completed[scheduled] != plan {
					return fmt.Errorf("completed manifest does not match schedule at group %d", scheduled)
				}
				scheduled++
				continue
			}
			scheduled++
			directory := filepath.Join(root, fmt.Sprintf("round-%d", round), profile)
			if resume {
				if _, err := os.Stat(directory); err == nil {
					retained := directory + ".interrupted-" + strconv.FormatInt(time.Now().UnixNano(), 10) + ".failed"
					if err := os.Rename(directory, retained); err != nil {
						return err
					}
				} else if !errors.Is(err, os.ErrNotExist) {
					return err
				}
			}
			if err := os.MkdirAll(directory, 0700); err != nil {
				return err
			}
			fmt.Printf("GO_MATRIX_START round=%d group=%s\n", round, profile)
			for attempt := 1; ; attempt++ {
				arguments := []string{exe, "--server", server, "--data-system", ds, "--library", library,
					"--capture-group", profile, "--output", directory}
				if smoke {
					arguments = append(arguments, "--smoke")
				}
				if hasProbes(profile) {
					arguments = append([]string{probe, filepath.Join(library, "libcpplibruntime.so"), directory}, arguments...)
				}
				cmd := exec.Command(arguments[0], arguments[1:]...)
				cmd.Env = append(os.Environ(), "YR_V25_PROBE_GROUP="+profile)
				err := runLogged(cmd, filepath.Join(directory, "capture.log"))
				if err == nil && hasProbes(profile) {
					err = verifyPerf(directory, profile)
				}
				if err == nil {
					break
				}
				if attempt == 12 || smoke {
					return fmt.Errorf("round %d group %s: %w", round, profile, err)
				}
				failed := fmt.Sprintf("%s.attempt-%02d-%d.failed", directory, attempt, time.Now().UnixNano())
				if moveErr := os.Rename(directory, failed); moveErr != nil {
					return errors.Join(err, moveErr)
				}
				if mkErr := os.Mkdir(directory, 0700); mkErr != nil {
					return mkErr
				}
				fmt.Printf("GO_MATRIX_RETRY round=%d group=%s error=%v\n", round, profile, err)
			}
			if err := enc.Encode(plan); err != nil {
				return err
			}
			fmt.Printf("GO_MATRIX_COMPLETE round=%d group=%s cold=%d hot=%d\n", round, profile, cold, hot)
		}
	}
	return nil
}

func groupCounts(smoke bool) (int, int) {
	if smoke {
		return 1, 2
	}
	return 10, 1000
}

func runLogged(cmd *exec.Cmd, path string) error {
	log, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer log.Close()
	cmd.Stdout, cmd.Stderr = log, log
	return cmd.Run()
}

func captureGroup(server, ds, library, profile, root string, smoke bool) error {
	if !slices.Contains(groups, profile) {
		return fmt.Errorf("unknown capture group %q", profile)
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	cold, hot := groupCounts(smoke)
	seenIDs := map[string]bool{}
	seenWorkers := map[int]bool{}
	for index := 1; index <= cold; index++ {
		dir := filepath.Join(root, fmt.Sprintf("job-%02d", index))
		hotCount := 0
		if index == cold {
			hotCount = hot
		}
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
		args := []string{"--server", server, "--data-system", ds,
			"--library", library, "--profile", profile, "--path-job", dir, "--hot-count", strconv.Itoa(hotCount)}
		if !smoke {
			args = append(args, "--fixed-warmup")
		}
		cmd := exec.CommandContext(ctx, exe, args...)
		cmd.Env = append(os.Environ(), "YR_V25_WORKLOAD_PROFILE="+profile)
		err := runLogged(cmd, dir+".log")
		cancel()
		if err != nil {
			return fmt.Errorf("job %d: %w", index, err)
		}
		workers, err := auditJob(dir, hotCount, !smoke, seenIDs, seenWorkers)
		if err != nil {
			return err
		}
		if err := waitForWorkers(workers); err != nil {
			return err
		}
	}
	return nil
}

func auditJob(dir string, hot int, fixedWarmup bool, seenIDs map[string]bool, seenWorkers map[int]bool) ([]int, error) {
	data, err := os.Open(filepath.Join(dir, "samples.jsonl"))
	if err != nil {
		return nil, err
	}
	defer data.Close()
	dec := json.NewDecoder(data)
	counts := map[string]int{}
	var workers []int
	for {
		var row pathSample
		if err := dec.Decode(&row); errors.Is(err, io.EOF) {
			break
		} else if err != nil {
			return nil, err
		}
		if row.State == "cold" {
			workers = []int{row.Data.Worker.PID, row.Data.Child.PID}
			for _, pid := range workers {
				if seenWorkers[pid] {
					return nil, fmt.Errorf("job reused worker PID %d", pid)
				}
				seenWorkers[pid] = true
			}
		}
		for _, id := range []string{row.DriverCompletion, row.Data.ChildCompletion, row.Data.Ref1, row.Data.Ref2} {
			if id == "" || seenIDs[id] {
				return nil, fmt.Errorf("job reused object ID %q", id)
			}
			seenIDs[id] = true
		}
		counts[row.State]++
	}
	minimum := 20
	if fixedWarmup {
		minimum = 50
	}
	if counts["cold"] != 1 || counts["hot"] != hot || (hot > 0 && (counts["warmup"] < minimum || counts["warmup"] > 50)) {
		return nil, fmt.Errorf("unexpected job sample counts: %v", counts)
	}
	return workers, nil
}

func waitForWorkers(workers []int) error {
	deadline := time.Now().Add(15 * time.Second)
	for _, pid := range workers {
		for {
			err := syscall.Kill(pid, 0)
			if errors.Is(err, syscall.ESRCH) {
				break
			}
			if err != nil {
				return err
			}
			if time.Now().After(deadline) {
				return fmt.Errorf("worker %d remained after Driver finalization", pid)
			}
			time.Sleep(50 * time.Millisecond)
		}
	}
	return nil
}
