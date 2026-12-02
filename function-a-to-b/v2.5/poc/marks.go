package poc

import (
	"encoding/binary"
	"fmt"
	"os"
	"sync/atomic"
	"unsafe"

	"golang.org/x/sys/unix"
)

const recordSize = 32

type Marks struct {
	data []byte
}

func MapMarks(path string, count int) (*Marks, error) {
	if path == "" {
		return nil, nil
	}
	flags := os.O_RDWR
	if count > 0 {
		flags |= os.O_CREATE | os.O_EXCL
	}
	file, err := os.OpenFile(path, flags, 0600)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	if count > 0 {
		if err := file.Truncate(int64(8 + count*recordSize)); err != nil {
			return nil, err
		}
	}
	stat, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if stat.Size() < 8+recordSize || (stat.Size()-8)%recordSize != 0 {
		return nil, fmt.Errorf("invalid mmap length: %d", stat.Size())
	}
	data, err := unix.Mmap(int(file.Fd()), 0, int(stat.Size()), unix.PROT_READ|unix.PROT_WRITE, unix.MAP_SHARED)
	if err != nil {
		return nil, err
	}
	return &Marks{data: data}, nil
}

func (m *Marks) Close() error {
	if m == nil {
		return nil
	}
	return unix.Munmap(m.data)
}

func (m *Marks) Select(sequence uint64) {
	atomic.StoreUint64((*uint64)(unsafe.Pointer(&m.data[0])), sequence)
}

func (m *Marks) record(sequence uint64) ([]byte, error) {
	if sequence >= uint64((len(m.data)-8)/recordSize) {
		return nil, fmt.Errorf("mmap sequence out of bounds: %d", sequence)
	}
	offset := 8 + sequence*recordSize
	return m.data[offset : offset+recordSize], nil
}

func (m *Marks) Publish(p3, p4 int64) error {
	sequence := atomic.LoadUint64((*uint64)(unsafe.Pointer(&m.data[0])))
	record, err := m.record(sequence)
	if err != nil {
		return err
	}
	binary.LittleEndian.PutUint64(record, sequence)
	binary.LittleEndian.PutUint64(record[8:], uint64(p3))
	binary.LittleEndian.PutUint64(record[16:], uint64(p4))
	atomic.StoreUint64((*uint64)(unsafe.Pointer(&record[24])), 1)
	return nil
}

func (m *Marks) Read(sequence uint64) (int64, int64, error) {
	record, err := m.record(sequence)
	if err != nil {
		return 0, 0, err
	}
	if atomic.LoadUint64((*uint64)(unsafe.Pointer(&record[24]))) != 1 ||
		binary.LittleEndian.Uint64(record) != sequence {
		return 0, 0, fmt.Errorf("mmap record %d incomplete", sequence)
	}
	return int64(binary.LittleEndian.Uint64(record[8:])), int64(binary.LittleEndian.Uint64(record[16:])), nil
}

func (m *Marks) Sequence() uint64 {
	return atomic.LoadUint64((*uint64)(unsafe.Pointer(&m.data[0])))
}
