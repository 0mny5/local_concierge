package config

import (
	"os"
	"path/filepath"
)

type Config struct {
	APIURL      string
	AutoStartAI bool
	AIExePath   string
	LogDir      string
}

func Load() Config {
	apiURL := os.Getenv("AICON_API_URL")
	autoStartAI := apiURL == ""
	if apiURL == "" {
		apiURL = "http://localhost:8765"
	}

	exePath := os.Getenv("AICON_AI_EXE")
	if exePath == "" {
		exePath = defaultAIExePath()
	}

	logDir := os.Getenv("AICON_LOG_DIR")
	if logDir == "" {
		if configDir, err := os.UserConfigDir(); err == nil {
			logDir = filepath.Join(configDir, "aicon", "logs")
		} else {
			logDir = "logs"
		}
	}

	return Config{
		APIURL:      apiURL,
		AutoStartAI: autoStartAI,
		AIExePath:   exePath,
		LogDir:      logDir,
	}
}

func defaultAIExePath() string {
	exe, err := os.Executable()
	if err != nil {
		return "aicon-ai.exe"
	}
	return filepath.Join(filepath.Dir(exe), "aicon-ai.exe")
}
