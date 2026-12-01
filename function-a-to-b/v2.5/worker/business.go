package main

import (
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"os"

	"yuanrong.org/kernel/runtime/libruntime/api"
	"yuanrong.org/kernel/runtime/libruntime/common/uuid"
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

func BusinessA(args []api.Arg) (_ []byte, err error) {
	if len(args) == 2 && string(args[1].Data) == "ready" {
		return poc.Encode(poc.Result{Worker: identity()})
	}
	randData := make([]byte, 7680)
	if _, err := rand.Read(randData); err != nil {
		return nil, err
	}
	input := make([]byte, payloadSize)
	base64.StdEncoding.Encode(input, randData)
	ref1, err := put(input)
	if err != nil {
		return nil, err
	}
	defer func() { err = errors.Join(err, release(ref1)) }()
	fmt.Printf("GO_REF1 id=%s bytes=%d\n", ref1, len(input))
	arg := api.Arg{Type: api.Value, Data: []byte(ref1), NestedObjectIDs: []string{ref1}}
	var bounds [2]int64
	result, completion, err := poc.Invoke(rt, poc.B+"-data", "BusinessBCompat", os.Getenv("LD_LIBRARY_PATH"), "v25-data-b-"+ref1, &bounds, arg)
	if err != nil {
		return nil, err
	}
	if !(bounds[0] <= result.P3 && result.P3 <= result.P4 && result.P4 <= bounds[1]) || bounds[0] <= 0 {
		return nil, fmt.Errorf("inconsistent CLOCK_MONOTONIC_RAW boundaries: %v %d %d", bounds, result.P3, result.P4)
	}
	fmt.Printf("GO_CLOCK completion=%s T0=%d P3=%d P4=%d T1=%d\n", completion, bounds[0], result.P3, result.P4, bounds[1])
	if result.Ref2 == ref1 || result.Ref2 == completion || result.Ref2 == "" || result.LoopTotal != 200010000 {
		return nil, fmt.Errorf("invalid B outcome: %+v", result)
	}
	if _, err := rt.GIncreaseRef([]string{result.Ref2}); err != nil {
		return nil, err
	}
	defer func() { err = errors.Join(err, release(result.Ref2)) }()
	output, err := get(result.Ref2, 2*payloadSize)
	if err != nil {
		return nil, err
	}
	original, err := get(ref1, payloadSize)
	if err != nil {
		return nil, err
	}
	if !bytes.Equal(original, input) || !bytes.Equal(output[:payloadSize], input) ||
		!bytes.Equal(output[payloadSize:], bytes.Repeat([]byte{'B'}, payloadSize)) {
		return nil, fmt.Errorf("object data mismatch")
	}
	fmt.Printf("GO_VERIFIED ref1=%s ref2=%s completion=%s input=%d output=%d total=%d\n",
		ref1, result.Ref2, completion, len(original), len(output), result.LoopTotal)
	return poc.Encode(poc.Result{Worker: identity(), Child: &result.Worker, ChildCompletion: completion,
		Ref2: result.Ref2, LoopTotal: result.LoopTotal})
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
	p3, err := poc.RawClock()
	if err != nil {
		return nil, nil, err
	}
	if len(args) != 2 || len(args[1].Data) == 0 {
		return nil, nil, fmt.Errorf("expected POSIX metadata and input reference payload")
	}
	ref1 := string(args[1].Data)
	input, err := get(ref1, payloadSize)
	if err != nil {
		return nil, nil, err
	}
	for _, value := range input {
		if value >= 128 {
			return nil, nil, fmt.Errorf("non-ASCII input")
		}
	}
	total := loopTotal()
	output := make([]byte, 2*payloadSize)
	copy(output, input)
	for i := payloadSize; i < len(output); i++ {
		output[i] = 'B'
	}
	ref2, err := put(output)
	if err != nil {
		return nil, nil, err
	}
	p4, err := poc.RawClock()
	if err != nil {
		return nil, []string{ref2}, err
	}
	fmt.Printf("GO_REF2 id=%s bytes=%d loop_total=%d\n", ref2, len(output), total)
	frame, err := poc.Encode(poc.Result{Worker: identity(), Ref2: ref2, LoopTotal: total, P3: p3, P4: p4})
	return frame, []string{ref2}, err
}
