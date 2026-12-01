package main

import (
	"fmt"
	"os"
)

func Hello() string {
	return fmt.Sprintf("hello from Go pid=%d instance=%s runtime=%s", os.Getpid(), os.Getenv("INSTANCE_ID"), os.Getenv("YR_RUNTIME_ID"))
}
