package llm

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"aicon/internal/application/dto"
)

type Client struct {
	baseURL string
	http    *http.Client
}

func NewClient(baseURL string) *Client {
	return &Client{
		baseURL: strings.TrimRight(baseURL, "/"),
		http: &http.Client{
			Timeout: 8 * time.Second,
		},
	}
}

func (c *Client) Health(ctx context.Context) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.baseURL+"/health", nil)
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return fmt.Errorf("ai service returned %s", resp.Status)
	}
	return nil
}

func (c *Client) Ingest(ctx context.Context, input string) (dto.EntryResponse, error) {
	var out dto.EntryResponse
	err := c.postWithTimeout(ctx, "/entries", map[string]string{"input": input}, &out, 45*time.Second)
	return out, err
}

func (c *Client) FixNatural(ctx context.Context, ref string, instruction string) (dto.EntryResponse, error) {
	var out dto.EntryResponse
	body := map[string]any{
		"ref":         ref,
		"instruction": instruction,
	}
	err := c.postWithTimeout(ctx, "/fix", body, &out, 45*time.Second)
	return out, err
}

func (c *Client) Delete(ctx context.Context, ref string) (dto.DeleteResponse, error) {
	var out dto.DeleteResponse
	err := c.postWithTimeout(ctx, "/delete", map[string]string{"ref": ref}, &out, 15*time.Second)
	return out, err
}
func (c *Client) History(ctx context.Context, limit int) ([]dto.HistoryItem, error) {
	var out []dto.HistoryItem
	path := "/history"
	if limit > 0 {
		path += "?limit=" + url.QueryEscape(fmt.Sprint(limit))
	}
	err := c.get(ctx, path, &out)
	return out, err
}

func (c *Client) Ask(ctx context.Context, question string) (dto.AIAnswerResponse, error) {
	var out dto.AIAnswerResponse
	err := c.postWithTimeout(ctx, "/ask", map[string]string{"question": question}, &out, 45*time.Second)
	return out, err
}

func (c *Client) Chat(ctx context.Context, message string) (dto.AIAnswerResponse, error) {
	var out dto.AIAnswerResponse
	err := c.postWithTimeout(ctx, "/chat", map[string]string{"message": message}, &out, 45*time.Second)
	return out, err
}

func (c *Client) SetupLLM(ctx context.Context, install bool, model string) (dto.LLMSetupResponse, error) {
	var out dto.LLMSetupResponse
	if install || model != "" {
		body := map[string]any{"install": install}
		if model != "" {
			body["model"] = model
		}
		err := c.postWithTimeout(ctx, "/llm/setup", body, &out, 15*time.Minute)
		return out, err
	}
	err := c.get(ctx, "/llm/setup", &out)
	return out, err
}

func (c *Client) get(ctx context.Context, path string, out any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.baseURL+path, nil)
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return decodeResponse(resp, out)
}

func (c *Client) postWithTimeout(ctx context.Context, path string, body any, out any, timeout time.Duration) error {
	payload, err := json.Marshal(body)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.baseURL+path, bytes.NewReader(payload))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	client := &http.Client{Timeout: timeout}
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return decodeResponse(resp, out)
}

func decodeResponse(resp *http.Response, out any) error {
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode >= 300 {
		return fmt.Errorf("ai service returned %s: %s", resp.Status, string(data))
	}
	if out == nil {
		return nil
	}
	return json.Unmarshal(data, out)
}