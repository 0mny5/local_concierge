package tui

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"os"
	"strings"

	"aicon/internal/application/dto"
	"aicon/internal/application/usecase"
)

func Run(ctx context.Context, app *usecase.App, args []string, in io.Reader, out io.Writer) error {
	if len(args) > 0 {
		return runCommand(ctx, app, args, in, out)
	}
	if input, ok := in.(*os.File); ok {
		if output, ok := out.(*os.File); ok && isTerminal(input) && isTerminal(output) {
			return runBubbleTea(ctx, app, input, output)
		}
	}
	return runREPL(ctx, app, in, out)
}

func runCommand(ctx context.Context, app *usecase.App, args []string, in io.Reader, out io.Writer) error {
	if len(args) == 0 {
		return fmt.Errorf("command is empty")
	}
	switch args[0] {
	case "health":
		if err := app.Health(ctx); err != nil {
			return err
		}
		fmt.Fprintln(out, "ai service: ok")
	case "add":
		return addInput(ctx, app, strings.Join(args[1:], " "), out)
	case "ask":
		return ask(ctx, app, strings.Join(args[1:], " "), out)
	case "chat":
		return chat(ctx, app, strings.Join(args[1:], " "), out)
	case "recent", "history":
		return history(ctx, app, out)
	case "delete", "del", "remove":
		return deleteEntry(ctx, app, args[1:], out)
	case "setup-llm":
		return setupLLM(ctx, app, args[1:], in, out)
	case "fix":
		return fix(ctx, app, args[1:], out)
	default:
		return fmt.Errorf("\u5b58\u5728\u3057\u306a\u3044\u30b3\u30de\u30f3\u30c9\u3067\u3059: %s", args[0])
	}
	return nil
}

func runREPL(ctx context.Context, app *usecase.App, in io.Reader, out io.Writer) error {
	fmt.Fprintln(out, "AI Concierge CLI / TUI")
	fmt.Fprintln(out, "Commands: add <memo>, recent, ask <question>, chat <message>, delete <number|last>, setup-llm, fix <number|last> <natural correction>, quit")
	scanner := bufio.NewScanner(in)
	for {
		fmt.Fprint(out, "aicon > ")
		if !scanner.Scan() {
			break
		}
		line := normalizeInputLine(scanner.Text())
		if line == "" {
			continue
		}
		if line == "quit" || line == "exit" {
			break
		}
		if err := runCommand(ctx, app, strings.Fields(line), in, out); err != nil {
			fmt.Fprintf(out, "error: %v\n", err)
		}
	}
	return scanner.Err()
}

func normalizeInputLine(line string) string {
	return strings.TrimSpace(strings.TrimPrefix(line, "\ufeff"))
}

func addInput(ctx context.Context, app *usecase.App, input string, out io.Writer) error {
	input = strings.TrimSpace(input)
	if input == "" {
		return fmt.Errorf("input is empty")
	}
	resp, err := app.LogKnowledge(ctx, input)
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "%s: [redacted]\n", resp.Message)
	printParsed(out, resp.Parsed)
	fmt.Fprintln(out, "tip: use fix last <correction> to revise this item, delete last to remove it, or recent to show numbered history")
	return nil
}

func history(ctx context.Context, app *usecase.App, out io.Writer) error {
	items, err := app.History(ctx, 10)
	if err != nil {
		return err
	}
	if len(items) == 0 {
		fmt.Fprintln(out, "recent: none")
		return nil
	}
	for _, item := range items {
		fmt.Fprintf(out, "%d. [%s] %s / %s\n", item.Index, item.Action, item.Summary, item.CreatedAt)
	}
	fmt.Fprintln(out, "Use: fix <number> <correction>, delete <number|last>")
	return nil
}

func ask(ctx context.Context, app *usecase.App, question string, out io.Writer) error {
	question = strings.TrimSpace(question)
	if question == "" {
		return fmt.Errorf("usage: ask <question>")
	}
	resp, err := app.Ask(ctx, question)
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "AI with memory (%s):\n%s\n", resp.Source, resp.Answer)
	if resp.TasksUsed > 0 || resp.KnowledgeUsed > 0 {
		fmt.Fprintf(out, "context: tasks=%d knowledge=%d\n", resp.TasksUsed, resp.KnowledgeUsed)
	}
	return nil
}

func chat(ctx context.Context, app *usecase.App, message string, out io.Writer) error {
	message = strings.TrimSpace(message)
	if message == "" {
		return fmt.Errorf("usage: chat <message>")
	}
	resp, err := app.Chat(ctx, message)
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "AI (%s):\n%s\n", resp.Source, resp.Answer)
	return nil
}

func setupLLM(ctx context.Context, app *usecase.App, args []string, in io.Reader, out io.Writer) error {
	if len(args) >= 2 && args[0] == "use" {
		selected, err := app.SetupLLM(ctx, false, args[1])
		if err != nil {
			return err
		}
		printLLMSetupResult(selected, out)
		return nil
	}

	installRequested := len(args) > 0 && (args[0] == "install" || args[0] == "--install" || args[0] == "--yes")
	result, err := app.SetupLLM(ctx, false, "")
	if err != nil {
		return err
	}
	printLLMSetupResult(result, out)
	if !result.Connected || result.ModelAvailable {
		return nil
	}
	if !installRequested {
		fmt.Fprintf(out, "Install %s now? [y/N]: ", result.Model)
		reader := bufio.NewReader(in)
		answer, err := reader.ReadString('\n')
		if err != nil && err != io.EOF {
			return err
		}
		answer = strings.TrimSpace(strings.ToLower(answer))
		if answer != "y" && answer != "yes" {
			fmt.Fprintln(out, "install skipped")
			return nil
		}
	}
	fmt.Fprintf(out, "installing %s...\n", result.Model)
	installed, err := app.SetupLLM(ctx, true, "")
	if err != nil {
		return err
	}
	printLLMSetupResult(installed, out)
	return nil
}

func printLLMSetupResult(result dto.LLMSetupResponse, out io.Writer) {
	fmt.Fprintf(out, "ollama_url: %s\n", result.ConfiguredURL)
	fmt.Fprintf(out, "model: %s\n", result.Model)
	if result.SelectedModel != "" {
		fmt.Fprintf(out, "selected_model: %s\n", result.SelectedModel)
	}
	fmt.Fprintf(out, "connected: %t\n", result.Connected)
	fmt.Fprintf(out, "model_available: %t\n", result.ModelAvailable)
	if len(result.AvailableModels) > 0 {
		fmt.Fprintf(out, "available_models: %s\n", strings.Join(result.AvailableModels, ", "))
	}
	fmt.Fprintf(out, "%s\n", result.Message)
	for _, step := range result.NextSteps {
		fmt.Fprintf(out, "- %s\n", step)
	}
}

func deleteEntry(ctx context.Context, app *usecase.App, args []string, out io.Writer) error {
	if len(args) < 1 {
		return fmt.Errorf("usage: delete <number|last>; run recent to see numbers")
	}
	resp, err := app.Delete(ctx, args[0])
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "deleted: %s\n", resp.Summary)
	fmt.Fprintln(out, "tip: run recent to see remaining numbered history")
	return nil
}
func fix(ctx context.Context, app *usecase.App, args []string, out io.Writer) error {
	if len(args) < 2 {
		return fmt.Errorf("usage: fix <number|last> <natural correction>; run recent to see numbers")
	}
	resp, err := app.FixPredictionNatural(ctx, args[0], strings.Join(args[1:], " "))
	if err != nil {
		return err
	}
	fmt.Fprintf(out, "fix saved: [redacted]\n")
	printParsed(out, resp.Parsed)
	fmt.Fprintln(out, "tip: run recent to see numbered history")
	return nil
}

func printParsed(out io.Writer, parsed dto.ParsedResult) {
	fmt.Fprintf(out, "type: %s\n", parsed.Type)
	switch parsed.Type {
	case "task":
		fmt.Fprintf(out, "title: %s\n", parsed.Title)
		if parsed.Target != "" {
			fmt.Fprintf(out, "target: %s\n", parsed.Target)
		}
		if parsed.DueDate != "" {
			fmt.Fprintf(out, "due_date: %s\n", parsed.DueDate)
		}
		if parsed.DueTime != "" {
			fmt.Fprintf(out, "due_time: %s\n", parsed.DueTime)
		}
		if parsed.StartDate != "" {
			fmt.Fprintf(out, "start_date: %s\n", parsed.StartDate)
		}
		if parsed.EndDate != "" {
			fmt.Fprintf(out, "end_date: %s\n", parsed.EndDate)
		}
	case "knowledge":
		fmt.Fprintf(out, "content: %s\n", parsed.Content)
	}
}