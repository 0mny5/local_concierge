package main

import (
	"context"
	"fmt"
	"os"

	"aicon/internal/application/usecase"
	"aicon/internal/infrastructure/config"
	"aicon/internal/infrastructure/llm"
	"aicon/internal/infrastructure/notify"
	"aicon/internal/infrastructure/runtime"
	"aicon/internal/presentation/tui"
)

func main() {
	ctx := context.Background()
	cfg := config.Load()
	managedAI, err := runtime.EnsureAIService(ctx, cfg)
	if err != nil {
		notify.ShowError("AI Concierge", "AI\u30a8\u30f3\u30b8\u30f3\u306e\u8d77\u52d5\u306b\u5931\u6557\u3057\u307e\u3057\u305f\u3002\n"+err.Error())
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
	defer managedAI.Stop()

	client := llm.NewClient(cfg.APIURL)
	app := usecase.NewApp(client)

	if !isLLMSetupCommand(os.Args[1:]) {
		setup, err := app.SetupLLM(ctx, false, "")
		if err != nil {
			notify.ShowError("AI Concierge", llmReadinessMessage(false))
			fmt.Fprintf(os.Stderr, "error: failed to check LLM readiness: %v\n", err)
			os.Exit(1)
		}
		if !setup.Connected || !setup.ModelAvailable {
			notify.ShowError("AI Concierge", llmReadinessMessage(setup.Connected))
			fmt.Fprintln(os.Stderr, "error: LLM is required but not ready.")
			fmt.Fprintf(os.Stderr, "model: %s\n", setup.Model)
			fmt.Fprintf(os.Stderr, "%s\n", setup.Message)
			for _, step := range setup.NextSteps {
				fmt.Fprintf(os.Stderr, "- %s\n", step)
			}
			os.Exit(1)
		}
	}

	if err := tui.Run(ctx, app, os.Args[1:], os.Stdin, os.Stdout); err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
}

func isLLMSetupCommand(args []string) bool {
	return len(args) > 0 && args[0] == "setup-llm"
}

func llmReadinessMessage(connected bool) string {
	if !connected {
		return "ollama\u304c\u30a4\u30f3\u30b9\u30c8\u30fc\u30eb\u3055\u308c\u3066\u3044\u307e\u305b\u3093\u3002\u5148\u306bollama\u3092\u30a4\u30f3\u30b9\u30c8\u30fc\u30eb\u3057\u3066\u304f\u3060\u3055\u3044\u3002"
	}
	return "\u4f7f\u7528\u3059\u308bLLM\u30e2\u30c7\u30eb\u304c\u9078\u629e\u307e\u305f\u306f\u30a4\u30f3\u30b9\u30c8\u30fc\u30eb\u3055\u308c\u3066\u3044\u307e\u305b\u3093\u3002\u5148\u306baicon.exe setup-llm\u3092\u5b9f\u884c\u3057\u3066\u304f\u3060\u3055\u3044\u3002"
}