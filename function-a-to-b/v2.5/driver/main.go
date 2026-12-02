package main

import (
	"flag"
	"fmt"
	"log"
	"os"

	"yuanrong.org/kernel/runtime/libruntime/api"
	"yuanrong.org/kernel/runtime/libruntime/libruntimesdkimpl"
	"yuanrong.org/kernel/runtime/poc"
	"yuanrong.org/kernel/runtime/yr"
)

func run() error {
	server := flag.String("server", "", "Function Proxy driver gRPC address")
	ds := flag.String("data-system", "", "Data System worker address")
	library := flag.String("library", "", "Worker native library directory")
	initOnly := flag.Bool("init-only", false, "Stop after Driver initialization")
	job := flag.String("path-job", "", "Output directory for a single isolated path verification job")
	debugM01 := flag.String("debug-m01", "", "Collect one 30+1000 M01 session")
	debugM03 := flag.String("debug-m03", "", "Collect one M02 and M03 session")
	hotCount := flag.Int("hot-count", 0, "Path verification hot samples for the final job")
	matrix := flag.String("matrix", "", "Collect the repaired experimental matrix in this directory")
	resume := flag.Bool("resume", false, "Resume the validated formal schedule")
	verifyCapture := flag.String("verify-capture", "", "Verify a captured group directory offline")
	capture := flag.String("capture-group", "", "Collect one isolated group")
	probe := flag.String("probe-runner", "", "Absolute path to the native probe runner")
	output := flag.String("output", "", "Group output path")
	profile := flag.String("profile", "G1", "Experimental profile")
	smoke := flag.Bool("smoke", false, "Run one short job per profile")
	fixedWarmup := flag.Bool("fixed-warmup", false, "Require stable warmup after exactly 50 calls")
	business := flag.Bool("business", false, "Run the patched ObjectRef PoC after Hello")
	flag.Parse()
	if *verifyCapture != "" {
		return verifyPerf(*verifyCapture, *profile)
	}
	if *server == "" || *ds == "" || (!*initOnly && *library == "") {
		return fmt.Errorf("server and data-system are required, and Hello requires library")
	}
	switch {
	case *matrix != "":
		return runMatrix(*server, *ds, *library, *probe, *matrix, *smoke, *resume)
	case *capture != "":
		return captureGroup(*server, *ds, *library, *capture, *output, *smoke)
	}
	const urn = "sn:cn:yrk:default:function:" + poc.A + ":$latest"
	_, err := yr.InitWithFlags(&yr.Config{Mode: yr.ClusterMode, InCluster: true, ServerAddr: *server, DataSystemAddr: *ds, FunctionUrn: urn, LogLevel: "INFO"}, &yr.FlagsConfig{LogPath: os.Getenv("YR_LOG_PATH")})
	if err != nil {
		return fmt.Errorf("initialize Go Driver: %w", err)
	}
	defer yr.Finalize(false)
	fmt.Printf("GO_DRIVER pid=%d is_driver=%t\n", os.Getpid(), yr.GetConfigManager().IsDriver)
	if *initOnly {
		return nil
	}
	if *debugM03 != "" {
		return pathJob(*library, *debugM03, 1000, "DebugM03", false)
	}
	if *debugM01 != "" {
		return pathJob(*library, *debugM01, 1000, "DebugM01", false)
	}
	if *job != "" {
		return pathJob(*library, *job, *hotCount, *profile, *fixedWarmup)
	}
	if err := hello(*library, "HelloA"); err != nil {
		return err
	}
	if *business {
		return verifyBusiness(*library)
	}
	return nil
}

func hello(library, handler string) error {
	rt := libruntimesdkimpl.NewLibruntimeSDKImpl()
	result, completion, err := poc.Invoke(rt, poc.A, handler, library, "v25-"+handler, "", nil)
	if err != nil {
		return err
	}
	return verifyPair(handler, result, completion)
}

func verifyPair(handler string, result poc.Result, completion string) error {
	if result.Child == nil || result.ChildCompletion == "" || result.ChildCompletion == completion ||
		result.Worker.PID == os.Getpid() || result.Child.PID == os.Getpid() ||
		result.Worker.PID == result.Child.PID || result.Worker.InstanceID == result.Child.InstanceID ||
		result.Worker.RuntimeID == result.Child.RuntimeID {
		return fmt.Errorf("unexpected Hello identities: A=%+v B=%+v", result.Worker, result.Child)
	}
	if handler == "BusinessA" && (result.LoopTotal != 200010000 || result.Ref2 == "") {
		return fmt.Errorf("invalid business result: %+v", result)
	}
	fmt.Printf("GO_RESULT handler=%s A=%+v B=%+v A_completion=%s B_completion=%s ref2=%s total=%d\n", handler, result.Worker, result.Child, completion, result.ChildCompletion, result.Ref2, result.LoopTotal)
	return nil
}

func verifyBusiness(library string) error {
	rt := libruntimesdkimpl.NewLibruntimeSDKImpl()
	const target = poc.A + "-data"
	const handler = "BusinessA"
	ready, _, err := poc.Invoke(rt, target, handler, library, "v25-a-ready", "", nil, api.Arg{Data: []byte("ready")})
	if err != nil {
		return err
	}
	fmt.Printf("GO_A_READY %+v\n", ready.Worker)
	var first poc.Result
	for _, phase := range []string{"first", "reuse"} {
		result, completion, err := poc.Invoke(rt, target, handler, library, "v25-data-a-"+phase, "", nil)
		if err != nil {
			return err
		}
		if err := verifyPair(handler, result, completion); err != nil {
			return err
		}
		if result.Worker != ready.Worker {
			return fmt.Errorf("A instance was replaced after readiness")
		}
		if phase == "first" {
			first = result
		} else if *first.Child != *result.Child || first.Ref2 == result.Ref2 || first.ChildCompletion == result.ChildCompletion {
			return fmt.Errorf("expected B reuse with fresh objects and completion")
		}
	}
	fmt.Println("GO_REUSE_VERIFIED")
	return nil
}

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}
