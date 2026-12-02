package main

import (
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"time"

	"golang.org/x/sys/unix"

	"yuanrong.org/kernel/runtime/libruntime/api"
	"yuanrong.org/kernel/runtime/libruntime/common/uuid"
	"yuanrong.org/kernel/runtime/m01trace"
	"yuanrong.org/kernel/runtime/m03trace"
	"yuanrong.org/kernel/runtime/poc"
)

const payloadSize = 10240

func put(data []byte) (string, error) {
	id := "yr-api-obj-" + uuid.New().String()
	if _, err := rt.GIncreaseRef([]string{id}); err != nil {
		return "", err
	}
	if err := rt.Put(id, data, api.PutParam{}); err != nil {
		_, cleanup := rt.GDecreaseRef([]string{id})
		return "", errors.Join(err, cleanup)
	}
	return id, nil
}

func get(id string, size int) ([]byte, error) {
	data, err := rt.Get([]string{id}, 5000)
	if err != nil {
		return nil, err
	}
	if len(data) != 1 || len(data[0]) != size {
		return nil, fmt.Errorf("object %s: expected %d bytes", id, size)
	}
	return data[0], nil
}

func release(id string) error {
	_, err := rt.GDecreaseRef([]string{id})
	return err
}

var sequencePluginReady = func() int64 {
	if os.Getenv("YR_V25_WORKLOAD_PROFILE") == "Sequence" {
		return time.Now().UnixNano()
	}
	return 0
}()

func BusinessA(args []api.Arg) (_ []byte, nested []string, err error) {
	if len(args) == 2 && string(args[1].Data) == "ready" {
		frame, err := poc.Encode(poc.Result{Worker: identity()})
		return frame, nil, err
	}
	var points *poc.SequenceMarks
	if sequencePluginReady != 0 {
		points = &poc.SequenceMarks{}
		points.GenerateStart, err = poc.RawClock()
		if err != nil {
			return nil, nil, err
		}
	}
	randData := make([]byte, 7680)
	if _, err := rand.Read(randData); err != nil {
		return nil, nil, err
	}
	input := make([]byte, payloadSize)
	base64.StdEncoding.Encode(input, randData)
	if points != nil {
		points.GenerateEnd, err = poc.RawClock()
		if err != nil {
			return nil, nil, err
		}
	}
	ref1, err := put(input)
	if err != nil {
		return nil, nil, err
	}
	defer func() { err = errors.Join(err, release(ref1)) }()
	arg := api.Arg{Type: api.Value, Data: []byte(ref1), NestedObjectIDs: []string{ref1}}
	beforeBoot, err := poc.Clock(unix.CLOCK_BOOTTIME)
	if err != nil {
		return nil, nil, err
	}
	if m01trace.Enabled() {
		m01trace.Select(int(marks.Sequence()) + 1)
		defer m01trace.Select(0)
	}
	var bounds [2]int64
	result, completion, err := poc.Invoke(rt, poc.B+"-data", "BusinessBCompat", os.Getenv("LD_LIBRARY_PATH"), "v25-data-b-"+ref1, os.Getenv("YR_V25_MARK_FILE"), &bounds, arg)
	if completion != "" {
		defer func() { err = errors.Join(err, release(completion)) }()
	}
	if err != nil {
		return nil, nil, err
	}
	defer func() {
		if len(nested) == 0 {
			err = errors.Join(err, release(result.Ref2))
		}
	}()
	if timed && !(bounds[0] <= result.P3 && result.P3 <= result.P4 && result.P4 <= bounds[1]) {
		return nil, nil, fmt.Errorf("inconsistent CLOCK_MONOTONIC_RAW boundaries: %v %d %d", bounds, result.P3, result.P4)
	}

	if result.Ref2 == ref1 || result.Ref2 == completion || result.Ref2 == "" || result.LoopTotal != 200010000 {
		return nil, nil, fmt.Errorf("invalid B outcome: %+v", result)
	}
	output, err := get(result.Ref2, 2*payloadSize)
	if err != nil {
		return nil, nil, err
	}
	original, err := get(ref1, payloadSize)
	if err != nil {
		return nil, nil, err
	}
	if !bytes.Equal(original, input) || !bytes.Equal(output[:payloadSize], input) ||
		!bytes.Equal(output[payloadSize:], bytes.Repeat([]byte{'B'}, payloadSize)) {
		return nil, nil, fmt.Errorf("object data mismatch")
	}

	if points != nil {
		if result.SequenceMarks == nil {
			return nil, nil, fmt.Errorf("missing sequence markers from B")
		}
		points.PluginReadyWall = result.SequenceMarks.PluginReadyWall
		points.Validated, err = poc.RawClock()
		if err != nil {
			return nil, nil, err
		}
	}
	frame, err := poc.Encode(poc.Result{SequenceMarks: points, Worker: identity(), Child: &result.Worker, ChildCompletion: completion,
		Ref1: ref1, Ref2: result.Ref2, LoopTotal: result.LoopTotal,
		BusinessMarks: result.BusinessMarks, GetReturn: result.GetReturn, RefRestore: result.RefRestore,
		BeforeBoot: beforeBoot, T0: bounds[0], T1: bounds[1], P3: result.P3, P4: result.P4})
	if err != nil {
		return nil, nil, err
	}
	return frame, []string{result.Ref2}, nil
}

//go:noinline
func loopTotal() int64 {
	var total int64
	for i := int64(1); i <= 20000; i++ {
		total += i
	}
	return total
}

// BusinessBCompat is loaded by the independent nested-completion patch only.
func BusinessBCompat(args []api.Arg) ([]byte, []string, error) {
	m03trace.Mark(m03trace.Business, false)
	defer m03trace.Mark(m03trace.Business, true)
	var p3, p4 int64
	var err error
	if timed {
		p3, err = poc.RawClock()
		if err != nil {
			return nil, nil, err
		}
	}
	if len(args) != 2 || len(args[1].Data) == 0 {
		return nil, nil, fmt.Errorf("expected POSIX metadata and input reference payload")
	}
	ref1 := string(args[1].Data)
	var businessMarks []int64
	stamp := func() error {
		value, err := poc.RawClock()
		if err != nil {
			return err
		}
		businessMarks = append(businessMarks, value)
		return nil
	}
	if detailed {
		businessMarks = make([]int64, 0, 5)
	}
	if detailed {
		if err := stamp(); err != nil {
			return nil, nil, err
		}
	}
	input, err := get(ref1, payloadSize)
	if err != nil {
		return nil, nil, err
	}
	if detailed {
		if err := stamp(); err != nil {
			return nil, nil, err
		}
	}
	for _, value := range input {
		if value >= 128 {
			return nil, nil, fmt.Errorf("non-ASCII input")
		}
	}
	if detailed {
		if err := stamp(); err != nil {
			return nil, nil, err
		}
	}
	total := loopTotal()
	if detailed {
		if err := stamp(); err != nil {
			return nil, nil, err
		}
	}
	output := make([]byte, 2*payloadSize)
	copy(output, input)
	for i := payloadSize; i < len(output); i++ {
		output[i] = 'B'
	}
	if detailed {
		if err := stamp(); err != nil {
			return nil, nil, err
		}
	}
	ref2, err := put(output)
	if err != nil {
		return nil, nil, err
	}
	if timed {
		p4, err = poc.RawClock()
		if err != nil {
			return nil, []string{ref2}, err
		}
	}
	if marks != nil {
		if err := marks.Publish(p3, p4); err != nil {
			return nil, []string{ref2}, err
		}
	}
	var points *poc.SequenceMarks
	if sequencePluginReady != 0 {
		points = &poc.SequenceMarks{PluginReadyWall: sequencePluginReady}
	}
	frame, err := poc.Encode(poc.Result{SequenceMarks: points, Worker: identity(), Ref2: ref2, LoopTotal: total, P3: p3, P4: p4, BusinessMarks: businessMarks})
	return frame, []string{ref2}, err
}
