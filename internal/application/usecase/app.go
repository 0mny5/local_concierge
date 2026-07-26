package usecase

import (
	"context"

	"aicon/internal/application/dto"
)

type AIClient interface {
	Ingest(ctx context.Context, input string) (dto.EntryResponse, error)
	FixNatural(ctx context.Context, ref string, instruction string) (dto.EntryResponse, error)
	Delete(ctx context.Context, ref string) (dto.DeleteResponse, error)
	History(ctx context.Context, limit int) ([]dto.HistoryItem, error)
	Ask(ctx context.Context, question string) (dto.AIAnswerResponse, error)
	Chat(ctx context.Context, message string) (dto.AIAnswerResponse, error)
	SetupLLM(ctx context.Context, install bool, model string) (dto.LLMSetupResponse, error)
	Health(ctx context.Context) error
}

type App struct {
	client AIClient
}

func NewApp(client AIClient) *App {
	return &App{client: client}
}

func (a *App) LogKnowledge(ctx context.Context, input string) (dto.EntryResponse, error) {
	return a.client.Ingest(ctx, input)
}

func (a *App) FixPredictionNatural(ctx context.Context, ref string, instruction string) (dto.EntryResponse, error) {
	return a.client.FixNatural(ctx, ref, instruction)
}

func (a *App) Delete(ctx context.Context, ref string) (dto.DeleteResponse, error) {
	return a.client.Delete(ctx, ref)
}

func (a *App) History(ctx context.Context, limit int) ([]dto.HistoryItem, error) {
	return a.client.History(ctx, limit)
}

func (a *App) Ask(ctx context.Context, question string) (dto.AIAnswerResponse, error) {
	return a.client.Ask(ctx, question)
}

func (a *App) Chat(ctx context.Context, message string) (dto.AIAnswerResponse, error) {
	return a.client.Chat(ctx, message)
}

func (a *App) SetupLLM(ctx context.Context, install bool, model string) (dto.LLMSetupResponse, error) {
	return a.client.SetupLLM(ctx, install, model)
}

func (a *App) Health(ctx context.Context) error {
	return a.client.Health(ctx)
}