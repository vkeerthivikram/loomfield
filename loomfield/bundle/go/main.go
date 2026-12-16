package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"reflect"
	"strings"
	"sync"
	"time"
)

type toolDefinition struct {
	Kind        string `json:"kind"`
	Description string `json:"description"`
	URL         string `json:"url"`
	Method      string `json:"method"`
	Secret      string `json:"secret"`
}
type step struct {
	ID           string   `json:"id"`
	Kind         string   `json:"kind"`
	Instructions *string  `json:"instructions"`
	Tool         string   `json:"tool"`
	Tools        []string `json:"tools"`
	Field        string   `json:"field"`
	Equals       any      `json:"equals"`
	Yes          []step   `json:"yes"`
	No           []step   `json:"no"`
	Body         []step   `json:"body"`
	Paths        [][]step `json:"paths"`
	Limit        int      `json:"limit"`
}
type project struct {
	Instructions string                    `json:"instructions"`
	Tools        map[string]toolDefinition `json:"tools"`
	Steps        []step                    `json:"steps"`
	Model        struct {
		ID string `json:"model"`
	} `json:"model"`
}
type runtime struct {
	project project
	allowed map[string]bool
}

func trace(event string, fields map[string]any) {
	fields["event"] = event
	fields["time"] = float64(time.Now().UnixMilli()) / 1000
	data, _ := json.Marshal(fields)
	fmt.Fprintln(os.Stderr, "LOOMFIELD_EVENT "+string(data))
}

func field(value any, key string) any {
	if key == "" {
		return value
	}
	for _, name := range strings.Split(key, ".") {
		if fields, ok := value.(map[string]any); ok {
			value = fields[name]
		} else {
			return nil
		}
	}
	return value
}

func (r runtime) sequence(ctx context.Context, steps []step, value any) (any, error) {
	for _, step := range steps {
		start := map[string]any{"step": step.ID, "kind": step.Kind}
		finish := map[string]any{"step": step.ID}
		inspect := os.Getenv("LOOMFIELD_INSPECT") == "1"
		if inspect {
			start["input"] = value
		}
		trace("step_started", start)
		marker := ".pause-" + step.ID
		if _, err := os.Stat(marker); err == nil {
			trace("paused", map[string]any{"step": step.ID})
			for err == nil {
				time.Sleep(100 * time.Millisecond)
				_, err = os.Stat(marker)
			}
			trace("resumed", map[string]any{"step": step.ID})
		}
		result, err := r.evaluate(ctx, step, value)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", step.ID, err)
		}
		if inspect {
			finish["output"] = result
		}
		trace("step_finished", finish)
		value = result
	}
	return value, nil
}

func (r runtime) evaluate(ctx context.Context, step step, value any) (any, error) {
	switch step.Kind {
	case "tool":
		return r.runTool(ctx, step.Tool, value)
	case "agent":
		return r.runADK(ctx, step, value)
	case "branch":
		if reflect.DeepEqual(field(value, step.Field), step.Equals) {
			return r.sequence(ctx, step.Yes, value)
		}
		return r.sequence(ctx, step.No, value)
	case "loop":
		for index := 0; index < step.Limit && reflect.DeepEqual(field(value, step.Field), step.Equals); index++ {
			var err error
			value, err = r.sequence(ctx, step.Body, value)
			if err != nil {
				return nil, err
			}
		}
		if reflect.DeepEqual(field(value, step.Field), step.Equals) {
			return nil, fmt.Errorf("loop reached its configured limit")
		}
		return value, nil
	case "parallel":
		results := make([]any, len(step.Paths))
		failures := make([]error, len(step.Paths))
		var group sync.WaitGroup
		for index, path := range step.Paths {
			group.Go(func() { results[index], failures[index] = r.sequence(ctx, path, value) })
		}
		group.Wait()
		for _, err := range failures {
			if err != nil {
				return nil, err
			}
		}
		return results, nil
	default:
		return nil, fmt.Errorf("unsupported step type %s", step.Kind)
	}
}

func run() error {
	input := flag.String("input", "sample.json", "JSON file, or - for standard input")
	allowed := make(map[string]bool)
	flag.Func("allow", "Permit an exact operation", func(operation string) error { allowed[operation] = true; return nil })
	flag.Parse()
	var spec project
	if err := json.Unmarshal([]byte(projectJSON), &spec); err != nil {
		return err
	}
	var data []byte
	var err error
	if *input == "-" {
		data, err = io.ReadAll(os.Stdin)
	} else {
		data, err = os.ReadFile(*input)
	}
	if err != nil {
		return err
	}
	var value any
	if err = json.Unmarshal(data, &value); err != nil {
		return err
	}
	engine := runtime{project: spec, allowed: allowed}
	output, err := engine.sequence(context.Background(), spec.Steps, value)
	if err != nil {
		return err
	}
	encoded, err := json.Marshal(output)
	if err != nil {
		return err
	}
	fmt.Println("LOOMFIELD_RESULT " + string(encoded))
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
