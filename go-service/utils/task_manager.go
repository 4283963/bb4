package utils

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/google/uuid"
	"water-pipeline-analyzer/models"
)

type TaskManager struct {
	tasks        map[string]*models.Task
	taskFilePaths map[string]string
	results      map[string]*models.AnalysisResult
	mu           sync.RWMutex
	sharedDir    string
	pythonURL    string
	timeoutSec   int
	maxRetries   int
}

func NewTaskManager(sharedDir, pythonURL string) *TaskManager {
	tm := &TaskManager{
		tasks:         make(map[string]*models.Task),
		taskFilePaths: make(map[string]string),
		results:       make(map[string]*models.AnalysisResult),
		sharedDir:     sharedDir,
		pythonURL:     pythonURL,
		timeoutSec:    600,
		maxRetries:    3,
	}

	go tm.startTimeoutChecker()

	return tm
}

func (tm *TaskManager) CreateTask(filename string, fileSize int64, sensorID string) (*models.Task, error) {
	taskID := uuid.New().String()

	timeoutSec := tm.timeoutSec
	if fileSize > 100*1024*1024 {
		timeoutSec = tm.timeoutSec * 3
	}

	task := &models.Task{
		ID:             taskID,
		FileName:       filename,
		FileSize:       fileSize,
		SensorID:       sensorID,
		Status:         models.StatusPending,
		CreatedAt:      time.Now(),
		MaxRetries:     tm.maxRetries,
		RetryCount:     0,
		TimeoutSeconds: timeoutSec,
	}

	tm.mu.Lock()
	tm.tasks[taskID] = task
	tm.mu.Unlock()

	return task, nil
}

func (tm *TaskManager) GetTask(taskID string) (*models.Task, bool) {
	tm.mu.RLock()
	defer tm.mu.RUnlock()
	task, exists := tm.tasks[taskID]
	return task, exists
}

func (tm *TaskManager) GetAllTasks() []*models.Task {
	tm.mu.RLock()
	defer tm.mu.RUnlock()
	tasks := make([]*models.Task, 0, len(tm.tasks))
	for _, task := range tm.tasks {
		tasks = append(tasks, task)
	}
	return tasks
}

func (tm *TaskManager) GetResult(taskID string) (*models.AnalysisResult, bool) {
	tm.mu.RLock()
	defer tm.mu.RUnlock()
	result, exists := tm.results[taskID]
	return result, exists
}

func (tm *TaskManager) SetTaskFilePath(taskID, filePath string) {
	tm.mu.Lock()
	defer tm.mu.Unlock()
	tm.taskFilePaths[taskID] = filePath
}

func (tm *TaskManager) GetTaskFilePath(taskID string) (string, bool) {
	tm.mu.RLock()
	defer tm.mu.RUnlock()
	path, exists := tm.taskFilePaths[taskID]
	return path, exists
}

func (tm *TaskManager) UpdateTaskStatus(taskID string, status models.TaskStatus, errMsg string) error {
	tm.mu.Lock()
	defer tm.mu.Unlock()

	task, exists := tm.tasks[taskID]
	if !exists {
		return fmt.Errorf("task not found: %s", taskID)
	}

	task.Status = status
	now := time.Now()

	if status == models.StatusRunning {
		task.StartedAt = &now
		task.LastHeartbeat = &now
	} else if status == models.StatusCompleted || status == models.StatusFailed ||
		status == models.StatusCancelled || status == models.StatusTimeout {
		task.CompletedAt = &now
		if errMsg != "" {
			task.Error = errMsg
		}
	}

	return nil
}

func (tm *TaskManager) UpdateHeartbeat(hb *models.Heartbeat) error {
	tm.mu.Lock()
	defer tm.mu.Unlock()

	task, exists := tm.tasks[hb.TaskID]
	if !exists {
		return fmt.Errorf("task not found: %s", hb.TaskID)
	}

	if task.Status != models.StatusRunning && task.Status != models.StatusPending {
		return fmt.Errorf("task is not running: %s", task.Status)
	}

	now := time.Now()
	task.LastHeartbeat = &now
	task.Progress = hb.Processed
	task.Total = hb.Total
	task.Message = hb.Message

	return nil
}

func (tm *TaskManager) SaveResult(result *models.AnalysisResult) {
	tm.mu.Lock()
	defer tm.mu.Unlock()
	tm.results[result.TaskID] = result
}

func (tm *TaskManager) NotifyPython(taskID, filePath, sensorID string) error {
	notification := models.TaskNotification{
		TaskID:   taskID,
		FilePath: filePath,
		SensorID: sensorID,
	}

	jsonData, err := json.Marshal(notification)
	if err != nil {
		return fmt.Errorf("failed to marshal notification: %w", err)
	}

	resp, err := http.Post(
		fmt.Sprintf("%s/analyze", tm.pythonURL),
		"application/json",
		bytes.NewBuffer(jsonData),
	)
	if err != nil {
		return fmt.Errorf("failed to notify python: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusAccepted {
		return fmt.Errorf("python service returned status: %d", resp.StatusCode)
	}

	return nil
}

func (tm *TaskManager) CancelPythonTask(taskID string) error {
	cancelReq := models.CancelRequest{
		TaskID: taskID,
	}

	jsonData, err := json.Marshal(cancelReq)
	if err != nil {
		return fmt.Errorf("failed to marshal cancel request: %w", err)
	}

	resp, err := http.Post(
		fmt.Sprintf("%s/cancel", tm.pythonURL),
		"application/json",
		bytes.NewBuffer(jsonData),
	)
	if err != nil {
		return fmt.Errorf("failed to send cancel: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("python service returned status: %d", resp.StatusCode)
	}

	return nil
}

func (tm *TaskManager) CancelTask(taskID string) error {
	task, exists := tm.GetTask(taskID)
	if !exists {
		return fmt.Errorf("task not found: %s", taskID)
	}

	if task.Status == models.StatusRunning {
		if err := tm.CancelPythonTask(taskID); err != nil {
			log.Printf("Warning: failed to notify Python to cancel task %s: %v", taskID, err)
		}
	}

	return tm.UpdateTaskStatus(taskID, models.StatusCancelled, "User cancelled")
}

func (tm *TaskManager) RetryTask(taskID string) (string, error) {
	tm.mu.Lock()
	task, exists := tm.tasks[taskID]
	tm.mu.Unlock()

	if !exists {
		return "", fmt.Errorf("task not found: %s", taskID)
	}

	if task.RetryCount >= task.MaxRetries {
		return "", fmt.Errorf("max retries (%d) exceeded", task.MaxRetries)
	}

	filePath, exists := tm.GetTaskFilePath(taskID)
	if !exists {
		return "", fmt.Errorf("task file path not found, cannot retry")
	}

	tm.mu.Lock()
	task.RetryCount++
	task.Status = models.StatusPending
	task.StartedAt = nil
	task.CompletedAt = nil
	task.LastHeartbeat = nil
	task.Error = ""
	task.Progress = 0
	task.Total = 0
	task.Message = ""
	tm.mu.Unlock()

	delete(tm.results, taskID)

	go func() {
		tm.UpdateTaskStatus(taskID, models.StatusRunning, "")

		if err := tm.NotifyPython(taskID, filePath, task.SensorID); err != nil {
			tm.UpdateTaskStatus(taskID, models.StatusFailed,
				fmt.Sprintf("Retry failed to notify Python: %v", err))
		}
	}()

	return taskID, nil
}

func (tm *TaskManager) startTimeoutChecker() {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()

	for range ticker.C {
		tm.checkTimeouts()
	}
}

func (tm *TaskManager) checkTimeouts() {
	tm.mu.RLock()
	now := time.Now()
	var timeoutTasks []string

	for taskID, task := range tm.tasks {
		if task.Status != models.StatusRunning {
			continue
		}

		if task.LastHeartbeat == nil {
			continue
		}

		timeoutDuration := time.Duration(task.TimeoutSeconds) * time.Second
		timeSinceHeartbeat := now.Sub(*task.LastHeartbeat)

		if timeSinceHeartbeat > timeoutDuration {
			timeoutTasks = append(timeoutTasks, taskID)
		}
	}
	tm.mu.RUnlock()

	for _, taskID := range timeoutTasks {
		log.Printf("Task %s timed out, no heartbeat received", taskID)
		tm.handleTimeout(taskID)
	}
}

func (tm *TaskManager) handleTimeout(taskID string) {
	tm.mu.Lock()
	task, exists := tm.tasks[taskID]
	if !exists {
		tm.mu.Unlock()
		return
	}

	if task.RetryCount < task.MaxRetries {
		task.RetryCount++
		task.Status = models.StatusPending
		task.StartedAt = nil
		task.LastHeartbeat = nil
		task.Error = ""
		filePath := tm.taskFilePaths[taskID]
		sensorID := task.SensorID
		tm.mu.Unlock()

		log.Printf("Retrying task %s (attempt %d/%d)", taskID, task.RetryCount, task.MaxRetries)

		go func() {
			time.Sleep(5 * time.Second)
			tm.UpdateTaskStatus(taskID, models.StatusRunning, "")
			if err := tm.NotifyPython(taskID, filePath, sensorID); err != nil {
				tm.UpdateTaskStatus(taskID, models.StatusFailed,
					fmt.Sprintf("Retry failed: %v", err))
			}
		}()
	} else {
		task.Status = models.StatusTimeout
		now := time.Now()
		task.CompletedAt = &now
		task.Error = fmt.Sprintf("Task timed out after %d retries", task.MaxRetries)
		tm.mu.Unlock()

		log.Printf("Task %s failed after %d retries due to timeout", taskID, task.MaxRetries)

		errorResult := &models.AnalysisResult{
			TaskID:    taskID,
			RiskLevel: "ERROR",
		}
		tm.SaveResult(errorResult)
	}
}

func (tm *TaskManager) SaveUploadedFile(fileContent []byte, taskID string) (string, error) {
	uploadDir := filepath.Join(tm.sharedDir, "uploads")
	if err := os.MkdirAll(uploadDir, 0755); err != nil {
		return "", fmt.Errorf("failed to create upload dir: %w", err)
	}

	filePath := filepath.Join(uploadDir, fmt.Sprintf("%s.txt", taskID))
	if err := os.WriteFile(filePath, fileContent, 0644); err != nil {
		return "", fmt.Errorf("failed to write file: %w", err)
	}

	return filePath, nil
}
