// Package m03trace records the serial Go callback in Worker B.
package m03trace

import (
	"encoding/binary"
	"fmt"
	"os"
	"sync/atomic"
	"unsafe"

	"golang.org/x/sys/unix"
)

const Samples = 1030
const stride = 320

const (
	Callback = iota
	Metadata
	InvokeType
	Arguments
	Returns
	POSIX
	Handler
	Business
)

var records, selection []byte
var pid uint32

func Create(path string) error {
	file, err := os.OpenFile(path+".m03", os.O_RDWR|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer file.Close()
	return file.Truncate(stride * Samples)
}

func Open(path string) error {
	file, err := os.Open(path)
	if err != nil {
		return err
	}
	defer file.Close()
	selection, err = unix.Mmap(int(file.Fd()), 0, 8, unix.PROT_READ, unix.MAP_SHARED)
	if err != nil {
		return err
	}
	output, err := os.OpenFile(path+".m03", os.O_RDWR, 0)
	if err != nil {
		return err
	}
	defer output.Close()
	info, err := output.Stat()
	if err != nil {
		return err
	}
	if info.Size() != stride*Samples {
		return fmt.Errorf("invalid M03 mmap length %d", info.Size())
	}
	records, err = unix.Mmap(int(output.Fd()), 0, stride*Samples, unix.PROT_READ|unix.PROT_WRITE, unix.MAP_SHARED)
	if err != nil {
		return err
	}
	pid = uint32(os.Getpid())
	for offset := 0; offset < len(records); offset += os.Getpagesize() {
		records[offset] = 0
	}
	return nil
}

func slot() []byte {
	if records == nil {
		return nil
	}
	index := atomic.LoadUint64((*uint64)(unsafe.Pointer(&selection[0])))
	if index >= Samples {
		return nil
	}
	return records[index*stride : (index+1)*stride]
}

func Mark(span int, exit bool) {
	record := slot()
	if record == nil {
		return
	}
	offset := 24 + span*32
	if exit {
		offset += 16
	}
	var clock unix.Timespec
	if unix.ClockGettime(unix.CLOCK_MONOTONIC_RAW, &clock) != nil {
		return
	}
	binary.LittleEndian.PutUint64(record[offset:], uint64(clock.Nano()))
	binary.LittleEndian.PutUint32(record[offset+8:], pid)
	binary.LittleEndian.PutUint32(record[offset+12:], uint32(unix.Gettid()))
}

func Request(completion string) {
	record := slot()
	if record != nil && len(completion) == 20 && completion[18:] == "00" {
		copy(record[:18], completion[:18])
	}
}
