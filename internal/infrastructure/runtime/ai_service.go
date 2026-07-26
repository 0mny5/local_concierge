package runtime

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"aicon/internal/infrastructure/config"
)

type ManagedAI struct {
	cmd     *exec.Cmd
	logFile *os.File
}

func EnsureAIService(ctx context.Context, cfg config.Config) (*ManagedAI, error) {
	if !cfg.AutoStartAI {
		return &ManagedAI{}, nil
	}
	if healthOK(ctx, cfg.APIURL, 500*time.Millisecond) {
		if serviceCompatible(ctx, cfg.APIURL, 500*time.Millisecond) {
			return &ManagedAI{}, nil
		}
		return nil, fmt.Errorf("AI engine at %s is running but does not support this app version; stop the old aicon-ai.exe process and start aicon.exe again", cfg.APIURL)
	}
	aiExePath, err := resolveAIExePath(cfg.AIExePath)
	if err != nil {
		return nil, err
	}

	if err := os.MkdirAll(cfg.LogDir, 0755); err != nil {
		return nil, err
	}
	logPath := filepath.Join(cfg.LogDir, "aicon-ai.log")
	logFile, err := os.OpenFile(logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil {
		return nil, err
	}

	cmd := exec.CommandContext(ctx, aiExePath)
	cmd.Stdout = logFile
	cmd.Stderr = logFile
	cmd.Env = aiEnv(cfg.APIURL)
	if err := cmd.Start(); err != nil {
		_ = logFile.Close()
		return nil, err
	}

	managed := &ManagedAI{cmd: cmd, logFile: logFile}
	if err := waitForHealth(ctx, cfg.APIURL, 30*time.Second); err != nil {
		managed.Stop()
		return nil, err
	}
	return managed, nil
}

func resolveAIExePath(configuredPath string) (string, error) {
	if _, err := os.Stat(configuredPath); err == nil {
		return configuredPath, nil
	}
	embedded := embeddedAIBytes()
	if len(embedded) == 0 {
		return "", fmt.Errorf("AI engine is not running and bundled engine was not found at %s", configuredPath)
	}
	extractedPath, err := embeddedAIPath()
	if err != nil {
		return "", err
	}
	if shouldWriteEmbeddedAI(extractedPath, embedded) {
		if err := os.MkdirAll(filepath.Dir(extractedPath), 0755); err != nil {
			return "", err
		}
		if err := os.WriteFile(extractedPath, embedded, 0755); err != nil {
			return "", err
		}
	}
	return extractedPath, nil
}

func shouldWriteEmbeddedAI(path string, expected []byte) bool {
	existing, err := os.ReadFile(path)
	return err != nil || !bytes.Equal(existing, expected)
}

func embeddedAIPath() (string, error) {
	cacheDir, err := os.UserCacheDir()
	if err != nil {
		cacheDir, err = os.UserConfigDir()
		if err != nil {
			return "", err
		}
	}
	return filepath.Join(cacheDir, "aicon", "runtime", "aicon-ai.exe"), nil
}

func (m *ManagedAI) Stop() {
	if m == nil {
		return
	}
	defer m.closeLogFile()
	if m.cmd == nil || m.cmd.Process == nil {
		return
	}
	done := make(chan struct{})
	go func() {
		_ = m.cmd.Wait()
		close(done)
	}()

	pid := m.cmd.Process.Pid
	if pid > 0 && os.PathSeparator == '\\' {
		_ = exec.Command("taskkill", "/PID", fmt.Sprint(pid), "/T", "/F").Run()
	} else {
		_ = m.cmd.Process.Kill()
	}

	select {
	case <-done:
		return
	case <-time.After(2 * time.Second):
		_ = m.cmd.Process.Kill()
	}

	select {
	case <-done:
	case <-time.After(1 * time.Second):
	}
}

func (m *ManagedAI) closeLogFile() {
	if m.logFile == nil {
		return
	}
	_ = m.logFile.Close()
	m.logFile = nil
}

func waitForHealth(ctx context.Context, apiURL string, timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if healthOK(ctx, apiURL, time.Second) && serviceCompatible(ctx, apiURL, time.Second) {
			return nil
		}
		time.Sleep(250 * time.Millisecond)
	}
	return fmt.Errorf("AI engine did not become ready or compatible at %s", apiURL)
}

func healthOK(ctx context.Context, apiURL string, timeout time.Duration) bool {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, apiURL+"/health", nil)
	if err != nil {
		return false
	}
	client := &http.Client{Timeout: timeout}
	resp, err := client.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode < 300
}

func serviceCompatible(ctx context.Context, apiURL string, timeout time.Duration) bool {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, apiURL+"/capabilities", nil)
	if err != nil {
		return false
	}
	client := &http.Client{Timeout: timeout}
	resp, err := client.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return false
	}
	var payload struct {
		Features []string `json:"features"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return false
	}
	for _, feature := range payload.Features {
		if feature == "delete" {
			return true
		}
	}
	return false
}

func apiPort(apiURL string) string {
	parsed, err := url.Parse(apiURL)
	if err != nil {
		return ""
	}
	return parsed.Port()
}
func aiEnv(apiURL string) []string {
	env := os.Environ()
	if os.Getenv("AICON_DB_PATH") == "" {
		env = append(env, "AICON_DB_PATH="+defaultDBPath())
	}
	if port := apiPort(apiURL); port != "" {
		env = setEnv(env, "AICON_AI_PORT", port)
	}
	return env
}

func setEnv(env []string, key string, value string) []string {
	prefix := key + "="
	filtered := make([]string, 0, len(env)+1)
	for _, item := range env {
		if !strings.HasPrefix(item, prefix) {
			filtered = append(filtered, item)
		}
	}
	return append(filtered, prefix+value)
}
func defaultDBPath() string {
	configDir, err := os.UserConfigDir()
	if err != nil {
		return "aicon.db"
	}
	return filepath.Join(configDir, "aicon", "aicon.db")
}