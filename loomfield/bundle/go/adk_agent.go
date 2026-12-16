package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"

	"google.golang.org/adk/v2/agent"
	"google.golang.org/adk/v2/agent/llmagent"
	"google.golang.org/adk/v2/model/openaimodel"
	"google.golang.org/adk/v2/runner"
	"google.golang.org/adk/v2/tool"
	"google.golang.org/adk/v2/tool/functiontool"
	"google.golang.org/genai"
)

type toolInput struct {
	Payload map[string]any `json:"payload"`
}

func (r runtime) runADK(ctx context.Context, step step, value any) (any, error) {
	key := os.Getenv("OPENAI_API_KEY")
	if key == "" {
		return nil, errors.New("connect OPENAI_API_KEY or set it in your environment")
	}
	model, err := openaimodel.NewModel(ctx, r.project.Model.ID, &openaimodel.ClientConfig{
		APIKey: key, BaseURL: os.Getenv("OPENAI_BASE_URL"), API: openaimodel.APIChatCompletions,
	})
	if err != nil {
		return nil, err
	}
	tools := make([]tool.Tool, 0, len(step.Tools))
	for _, name := range step.Tools {
		definition := r.project.Tools[name]
		wrapped, err := functiontool.New(functiontool.Config{Name: name, Description: definition.Description},
			func(ctx agent.Context, input toolInput) (map[string]any, error) {
				result, err := r.runTool(ctx, name, input.Payload)
				return map[string]any{"result": result}, err
			})
		if err != nil {
			return nil, err
		}
		tools = append(tools, wrapped)
	}
	instruction := r.project.Instructions
	if step.Instructions != nil {
		instruction = *step.Instructions
	}
	instance, err := llmagent.New(llmagent.Config{Name: step.ID, Instruction: instruction, Model: model, Tools: tools})
	if err != nil {
		return nil, err
	}
	engine, err := runner.NewInMemory("loomfield", instance)
	if err != nil {
		return nil, err
	}
	data, err := json.Marshal(value)
	if err != nil {
		return nil, err
	}
	message := genai.NewContentFromText(string(data), genai.RoleUser)
	var output []string
	for event, err := range engine.Run(ctx, "local", "project", message, agent.RunConfig{MaxLLMCalls: 12}) {
		if err != nil {
			return nil, err
		}
		if event.IsFinalResponse() && event.Content != nil {
			for _, part := range event.Content.Parts {
				if part.Text != "" && !part.Thought {
					output = append(output, part.Text)
				}
			}
		}
	}
	return strings.Join(output, "\n"), nil
}
