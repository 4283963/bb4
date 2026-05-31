package handlers

import (
	"io"
	"net/http"

	"github.com/gin-gonic/gin"
	"water-pipeline-analyzer/models"
	"water-pipeline-analyzer/utils"
)

type APIHandler struct {
	taskManager *utils.TaskManager
}

func NewAPIHandler(tm *utils.TaskManager) *APIHandler {
	return &APIHandler{taskManager: tm}
}

func (h *APIHandler) UploadFile(c *gin.Context) {
	sensorID := c.PostForm("sensor_id")
	if sensorID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "sensor_id is required"})
		return
	}

	file, header, err := c.Request.FormFile("file")
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "failed to get file: " + err.Error()})
		return
	}
	defer file.Close()

	fileContent, err := io.ReadAll(file)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to read file"})
		return
	}

	task, err := h.taskManager.CreateTask(header.Filename, header.Size, sensorID)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to create task"})
		return
	}

	filePath, err := h.taskManager.SaveUploadedFile(fileContent, task.ID)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to save file"})
		return
	}

	h.taskManager.SetTaskFilePath(task.ID, filePath)

	go func() {
		h.taskManager.UpdateTaskStatus(task.ID, models.StatusRunning, "")

		if err := h.taskManager.NotifyPython(task.ID, filePath, sensorID); err != nil {
			h.taskManager.UpdateTaskStatus(task.ID, models.StatusFailed, err.Error())
		}
	}()

	c.JSON(http.StatusAccepted, gin.H{
		"task_id":          task.ID,
		"status":           task.Status,
		"file_name":        task.FileName,
		"file_size":        task.FileSize,
		"sensor_id":        sensorID,
		"timeout_seconds":  task.TimeoutSeconds,
		"max_retries":      task.MaxRetries,
		"message":          "File uploaded successfully, analysis started",
	})
}

func (h *APIHandler) GetTaskStatus(c *gin.Context) {
	taskID := c.Param("id")
	task, exists := h.taskManager.GetTask(taskID)
	if !exists {
		c.JSON(http.StatusNotFound, gin.H{"error": "task not found"})
		return
	}

	result, hasResult := h.taskManager.GetResult(taskID)

	response := gin.H{
		"task": task,
	}
	if hasResult {
		response["result"] = result
	}

	c.JSON(http.StatusOK, response)
}

func (h *APIHandler) ListTasks(c *gin.Context) {
	tasks := h.taskManager.GetAllTasks()
	c.JSON(http.StatusOK, gin.H{"tasks": tasks})
}

func (h *APIHandler) ReceiveResult(c *gin.Context) {
	var result models.AnalysisResult
	if err := c.ShouldBindJSON(&result); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	if result.TaskID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "task_id is required"})
		return
	}

	h.taskManager.SaveResult(&result)

	if result.RiskLevel == "ERROR" {
		errMsg := ""
		if result.ReportPath != "" {
			errMsg = result.ReportPath
		}
		h.taskManager.UpdateTaskStatus(result.TaskID, models.StatusFailed, errMsg)
	} else {
		h.taskManager.UpdateTaskStatus(result.TaskID, models.StatusCompleted, "")
	}

	c.JSON(http.StatusOK, gin.H{
		"status":  "success",
		"message": "Result received and saved",
	})
}

func (h *APIHandler) ReceiveHeartbeat(c *gin.Context) {
	var hb models.Heartbeat
	if err := c.ShouldBindJSON(&hb); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	if hb.TaskID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "task_id is required"})
		return
	}

	if err := h.taskManager.UpdateHeartbeat(&hb); err != nil {
		c.JSON(http.StatusNotFound, gin.H{"error": err.Error()})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"status":  "received",
		"task_id": hb.TaskID,
	})
}

func (h *APIHandler) CancelTask(c *gin.Context) {
	taskID := c.Param("id")

	if err := h.taskManager.CancelTask(taskID); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"status":  "cancelled",
		"task_id": taskID,
		"message": "Task cancellation requested",
	})
}

func (h *APIHandler) RetryTask(c *gin.Context) {
	taskID := c.Param("id")

	newTaskID, err := h.taskManager.RetryTask(taskID)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"status":     "retried",
		"task_id":    newTaskID,
		"message":    "Task retry initiated",
	})
}
