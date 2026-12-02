// Package m01trace records the serial BusinessA submission into an mmap file.
package m01trace

import (
	"encoding/binary"
	"fmt"
	"os"

	"golang.org/x/sys/unix"
)

const (
	Samples    = 1030
	recordSize = 24
	events     = 12
)
const (
	SDK = iota
	Invoke
	FunctionMeta
	Args
	Options
	Cgo
)

var mapping []byte
var sample int
var pid uint32

func Create(path string) error {
	file, err := os.OpenFile(path, os.O_RDWR|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer file.Close()
	return file.Truncate(Samples * events * recordSize)
}

func Open(path string) error {
	file, err := os.OpenFile(path, os.O_RDWR, 0)
	if err != nil {
		return err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return err
	}
	if info.Size() != Samples*events*recordSize {
		return fmt.Errorf("unexpected M01 mmap size %d", info.Size())
	}
	mapping, err = unix.Mmap(int(file.Fd()), 0, int(info.Size()), unix.PROT_READ|unix.PROT_WRITE, unix.MAP_SHARED)
	pid = uint32(os.Getpid())
	// Populate writable pages before the first measured call.
	for offset := 0; offset < len(mapping); offset += os.Getpagesize() {
		mapping[offset] = 0
	}
	return err
}

func Select(index int) { sample = index }
func Enabled() bool    { return mapping != nil }

func timestamp() int64 {
	var clock unix.Timespec
	if unix.ClockGettime(unix.CLOCK_MONOTONIC_RAW, &clock) != nil {
		return 0
	}
	return clock.Nano()
}

func store(record []byte, ns int64, tid uint32, index, event int) {
	binary.LittleEndian.PutUint64(record, uint64(ns))
	binary.LittleEndian.PutUint32(record[8:], pid)
	binary.LittleEndian.PutUint32(record[12:], tid)
	binary.LittleEndian.PutUint32(record[16:], uint32(index))
	binary.LittleEndian.PutUint32(record[20:], uint32(event))
}

// Record is called only by the serial invocation in BusinessA.
func Record(span int, exit bool) {
	index := sample
	if index < 1 || index > Samples {
		return
	}
	event := 2 * span
	if exit {
		event++
	}
	offset := ((index-1)*events + event) * recordSize
	tid := uint32(unix.Gettid())
	store(mapping[offset:offset+recordSize], timestamp(), tid, index, event)
}
