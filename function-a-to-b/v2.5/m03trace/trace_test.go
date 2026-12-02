package m03trace

import (
	"testing"

	"golang.org/x/sys/unix"
)

func BenchmarkRawClock(b *testing.B) {
	var clock unix.Timespec
	for b.Loop() {
		if err := unix.ClockGettime(unix.CLOCK_MONOTONIC_RAW, &clock); err != nil {
			b.Fatal(err)
		}
	}
}

func BenchmarkSpan(b *testing.B) {
	records, selection = make([]byte, stride), make([]byte, 8)
	b.Cleanup(func() { records, selection = nil, nil })
	for b.Loop() {
		Mark(Callback, false)
		Mark(Callback, true)
	}
}
