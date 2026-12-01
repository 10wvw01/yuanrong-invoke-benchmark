package main

import (
	"encoding/binary"
	"fmt"
	"os"
	"time"

	"yuanrong.org/kernel/runtime/libruntime/api"
)

func Init(args []api.Arg, rt api.LibruntimeAPI) ([]byte, error) {
	return nil, nil
}

func Hello(args []api.Arg) ([]byte, error) {
	fmt.Printf("GO_HELLO pid=%d instance=%s runtime=%s args=%d\n", os.Getpid(), os.Getenv("INSTANCE_ID"), os.Getenv("YR_RUNTIME_ID"), len(args))
	for _, arg := range args {
		fmt.Printf("GO_ARG type=%d id=%q data_bytes=%d nested=%v\n", arg.Type, arg.ObjectID, len(arg.Data), arg.NestedObjectIDs)
	}
	time.Sleep(time.Second)
	payload := []byte{0xa5, 'h', 'e', 'l', 'l', 'o'}
	result := make([]byte, 16+len(payload))
	binary.LittleEndian.PutUint64(result, 1)
	binary.LittleEndian.PutUint64(result[8:], uint64(len(payload)))
	copy(result[16:], payload)
	return result, nil
}
