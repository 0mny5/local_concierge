package tui

import (
	"bytes"
	"context"
	"testing"

	"aicon/internal/application/dto"
	"aicon/internal/application/usecase"
)

type fakeClient struct{}

func (fakeClient) Ingest(context.Context, string) (dto.EntryResponse, error) {
	return dto.EntryResponse{
		ID:         "task-1",
		LearningID: "log-1",
		Message:    "task saved",
		Parsed:     dto.ParsedResult{Type: "task", Title: "write docs", DueDate: "2026-04-12"},
	}, nil
}
func (fakeClient) FixNatural(context.Context, string, string) (dto.EntryResponse, error) {
	return dto.EntryResponse{LearningID: "log-3", Parsed: dto.ParsedResult{Type: "task", Title: "natural fixed"}}, nil
}
func (fakeClient) History(context.Context, int) ([]dto.HistoryItem, error) {
	return []dto.HistoryItem{{Index: 1, Action: "added", Summary: "task: write docs / due:2026-04-12", CreatedAt: "2026-04-01T00:00:00Z"}}, nil
}
func (fakeClient) Delete(context.Context, string) (dto.DeleteResponse, error) {
	return dto.DeleteResponse{ID: "task-1", LearningID: "log-1", Message: "deleted", DeletedType: "task", Summary: "task: write docs"}, nil
}

func (fakeClient) Ask(context.Context, string) (dto.AIAnswerResponse, error) {
	return dto.AIAnswerResponse{Answer: "ask answer", Source: "test", TasksUsed: 1}, nil
}
func (fakeClient) Chat(context.Context, string) (dto.AIAnswerResponse, error) {
	return dto.AIAnswerResponse{Answer: "chat answer", Source: "test"}, nil
}
func (fakeClient) SetupLLM(context.Context, bool, string) (dto.LLMSetupResponse, error) {
	return dto.LLMSetupResponse{ConfiguredURL: "http://localhost:11434", Model: "gemma3:4b", Connected: true, ModelAvailable: true}, nil
}
func (fakeClient) Health(context.Context) error { return nil }

func TestAddCommandRedactsSavedInput(t *testing.T) {
	app := usecase.NewApp(fakeClient{})
	var out bytes.Buffer
	if err := Run(context.Background(), app, []string{"add", "secret", "memo"}, bytes.NewReader(nil), &out); err != nil {
		t.Fatal(err)
	}
	got := out.String()
	if !bytes.Contains([]byte(got), []byte("task saved: [redacted]")) {
		t.Fatalf("expected redacted save message, got %q", got)
	}
	if bytes.Contains([]byte(got), []byte("secret memo")) {
		t.Fatalf("input leaked in output: %q", got)
	}
}
func TestUnknownCommandDoesNotFallbackToAdd(t *testing.T) {
	app := usecase.NewApp(fakeClient{})
	var out bytes.Buffer
	err := Run(context.Background(), app, []string{"unknown", "memo"}, bytes.NewReader(nil), &out)
	if err == nil {
		t.Fatal("expected unknown command error")
	}
	if !bytes.Contains([]byte(err.Error()), []byte("\u5b58\u5728\u3057\u306a\u3044\u30b3\u30de\u30f3\u30c9\u3067\u3059")) {
		t.Fatalf("expected unknown command message, got %q", err.Error())
	}
	if bytes.Contains(out.Bytes(), []byte("task saved")) {
		t.Fatalf("unknown command fell back to add: %q", out.String())
	}
}

func TestREPLBareTextIsUnknownCommand(t *testing.T) {
	app := usecase.NewApp(fakeClient{})
	input := bytes.NewBufferString("hello\nquit\n")
	var out bytes.Buffer
	if err := Run(context.Background(), app, nil, input, &out); err != nil {
		t.Fatal(err)
	}
	got := out.String()
	if !bytes.Contains([]byte(got), []byte("\u5b58\u5728\u3057\u306a\u3044\u30b3\u30de\u30f3\u30c9\u3067\u3059")) {
		t.Fatalf("expected unknown command message, got %q", got)
	}
	if bytes.Contains([]byte(got), []byte("task saved")) {
		t.Fatalf("bare text fell back to add: %q", got)
	}
}

func TestDeleteCommandUsesHistoryReference(t *testing.T) {
	app := usecase.NewApp(fakeClient{})
	var out bytes.Buffer
	if err := Run(context.Background(), app, []string{"delete", "1"}, bytes.NewReader(nil), &out); err != nil {
		t.Fatal(err)
	}
	got := out.String()
	if !bytes.Contains([]byte(got), []byte("deleted: task: write docs")) {
		t.Fatalf("expected delete message, got %q", got)
	}
}