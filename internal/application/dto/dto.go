package dto

type ParsedResult struct {
	Type     string         `json:"type"`
	Target   string         `json:"target,omitempty"`
	Title    string         `json:"title,omitempty"`
	DueDate  string         `json:"due_date,omitempty"`
	DueTime  string         `json:"due_time,omitempty"`
	StartDate string        `json:"start_date,omitempty"`
	EndDate   string        `json:"end_date,omitempty"`
	Content  string         `json:"content,omitempty"`
	Raw      string         `json:"raw,omitempty"`
	Entities map[string]any `json:"entities,omitempty"`
}

type EntryResponse struct {
	ID         string       `json:"id"`
	LearningID string       `json:"learning_id"`
	Message    string       `json:"message"`
	Parsed     ParsedResult `json:"parsed"`
}

type HistoryItem struct {
	Index     int          `json:"index"`
	ID        string       `json:"id"`
	Action    string       `json:"action"`
	Input     string       `json:"input"`
	Intent    string       `json:"intent"`
	Parsed    ParsedResult `json:"parsed"`
	Summary   string       `json:"summary"`
	CreatedAt string       `json:"created_at"`
}


type DeleteResponse struct {
	ID          string `json:"id"`
	LearningID  string `json:"learning_id"`
	Message     string `json:"message"`
	DeletedType string `json:"deleted_type"`
	Summary     string `json:"summary"`
}
type LLMSetupResponse struct {
	ConfiguredURL    string   `json:"configured_url"`
	Model            string   `json:"model"`
	SelectedModel    string   `json:"selected_model"`
	Connected        bool     `json:"connected"`
	ModelAvailable   bool     `json:"model_available"`
	InstallAttempted bool     `json:"install_attempted"`
	AvailableModels  []string `json:"available_models"`
	Message          string   `json:"message"`
	NextSteps        []string `json:"next_steps"`
}

type AIAnswerResponse struct {
	Answer        string `json:"answer"`
	Source        string `json:"source"`
	TasksUsed     int    `json:"tasks_used"`
	KnowledgeUsed int    `json:"knowledge_used"`
}