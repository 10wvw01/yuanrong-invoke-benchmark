package m01trace

import "testing"

var clockResult int64

func BenchmarkRawClock(b *testing.B) {
	for b.Loop() {
		clockResult = timestamp()
	}
}

func BenchmarkRecordWrite(b *testing.B) {
	record := make([]byte, recordSize)
	for b.Loop() {
		store(record, clockResult, 1, 1, 0)
	}
}

func BenchmarkEnterExit(b *testing.B) {
	mapping = make([]byte, events*recordSize)
	Select(1)
	b.Cleanup(func() { mapping = nil; Select(0) })
	for b.Loop() {
		Record(SDK, false)
		Record(SDK, true)
	}
}
