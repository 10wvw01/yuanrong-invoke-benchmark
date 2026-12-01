package main

/*
#include <stdint.h>
*/
import "C"

import "unsafe"

const size = 10240

//export V24Hello
func V24Hello() C.int {
	return 24
}

//export V24Transform
func V24Transform(input *C.uint8_t, inputLength C.int, output *C.uint8_t, outputLength C.int, total *C.int64_t) C.int {
	if input == nil || output == nil || total == nil || inputLength != size || outputLength != 2*size {
		return 1
	}
	source := unsafe.Slice((*byte)(input), size)
	for _, value := range source {
		if value > 127 {
			return 2
		}
	}

	var sum int64
	for i := int64(1); i <= 20000; i++ {
		sum += i
	}
	*total = C.int64_t(sum)

	target := unsafe.Slice((*byte)(output), 2*size)
	copy(target, source)
	for i := size; i < len(target); i++ {
		target[i] = 'B'
	}
	return 0
}

func main() {}
