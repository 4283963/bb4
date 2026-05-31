package models

import (
	"time"
)

type TaskStatus string

const (
	StatusPending   TaskStatus = "pending"
	StatusRunning   TaskStatus = "running"
	StatusCompleted TaskStatus = "completed"
	StatusFailed    TaskStatus = "failed"
	StatusCancelled TaskStatus = "cancelled"
	StatusTimeout   TaskStatus = "timeout"
)

type Task struct {
	ID             string     `json:"id"`
	FileName       string     `json:"file_name"`
	FileSize       int64      `json:"file_size"`
	SensorID       string     `json:"sensor_id"`
	Status         TaskStatus `json:"status"`
	CreatedAt      time.Time  `json:"created_at"`
	StartedAt      *time.Time `json:"started_at,omitempty"`
	CompletedAt    *time.Time `json:"completed_at,omitempty"`
	LastHeartbeat  *time.Time `json:"last_heartbeat,omitempty"`
	Progress       int        `json:"progress"`
	Total          int        `json:"total"`
	RetryCount     int        `json:"retry_count"`
	MaxRetries     int        `json:"max_retries"`
	TimeoutSeconds int        `json:"timeout_seconds"`
	Error          string     `json:"error,omitempty"`
	Message        string     `json:"message,omitempty"`
}

type AnalysisResult struct {
	TaskID               string      `json:"task_id"`
	Variance             float64     `json:"variance"`
	Mean                 float64     `json:"mean"`
	StdDev               float64     `json:"std_dev"`
	DominantPeriod       float64     `json:"dominant_period"`
	PeakFrequency        float64     `json:"peak_frequency"`
	RiskLevel            string      `json:"risk_level"`
	RiskScore            float64     `json:"risk_score"`
	CrackSizeMM          float64     `json:"crack_size_mm"`
	CrackSeverity        string      `json:"crack_severity"`
	RepairRecommendation string      `json:"repair_recommendation"`
	Confidence           float64     `json:"confidence"`
	HighRiskPoints       []RiskPoint `json:"high_risk_points"`
	LeakPoints           []LeakPoint `json:"leak_points"`
	ReportPath           string      `json:"report_path"`
	ProcessedRows        int         `json:"processed_rows"`
	AnalysisTime         float64     `json:"analysis_time_seconds"`
}

type RiskPoint struct {
	Timestamp   int     `json:"timestamp"`
	Pressure    float64 `json:"pressure"`
	Variance    float64 `json:"variance"`
	RiskScore   float64 `json:"risk_score"`
	WindowIndex int     `json:"window_index"`
}

type LeakPoint struct {
	Timestamp            int     `json:"timestamp"`
	WindowIndex          int     `json:"window_index"`
	EstimatedCrackSizeMM float64 `json:"estimated_crack_size_mm"`
	CrackSeverity        string  `json:"crack_severity"`
	RiskScore            float64 `json:"risk_score"`
}

type TaskNotification struct {
	TaskID   string `json:"task_id"`
	FilePath string `json:"file_path"`
	SensorID string `json:"sensor_id"`
}

type Heartbeat struct {
	TaskID    string `json:"task_id"`
	Processed int    `json:"processed"`
	Total     int    `json:"total"`
	Status    string `json:"status"`
	Message   string `json:"message"`
}

type CancelRequest struct {
	TaskID string `json:"task_id"`
}

type RetryRequest struct {
	TaskID string `json:"task_id"`
}
