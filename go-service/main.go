package main

import (
	"log"
	"os"
	"path/filepath"

	"github.com/gin-gonic/gin"
	"water-pipeline-analyzer/handlers"
	"water-pipeline-analyzer/utils"
)

func main() {
	projectRoot, _ := filepath.Abs("..")
	sharedDir := filepath.Join(projectRoot, "shared")
	pythonURL := getEnv("PYTHON_URL", "http://localhost:8001")
	port := getEnv("GO_PORT", "8000")

	taskManager := utils.NewTaskManager(sharedDir, pythonURL)
	apiHandler := handlers.NewAPIHandler(taskManager)

	r := gin.Default()

	r.Use(CORS())

	r.POST("/upload", apiHandler.UploadFile)
	r.GET("/tasks", apiHandler.ListTasks)
	r.GET("/tasks/:id", apiHandler.GetTaskStatus)
	r.POST("/results", apiHandler.ReceiveResult)
	r.POST("/heartbeat", apiHandler.ReceiveHeartbeat)
	r.POST("/tasks/:id/cancel", apiHandler.CancelTask)
	r.POST("/tasks/:id/retry", apiHandler.RetryTask)

	log.Printf("Go service starting on port %s...", port)
	log.Printf("Shared directory: %s", sharedDir)
	log.Printf("Python service URL: %s", pythonURL)

	if err := r.Run(":" + port); err != nil {
		log.Fatalf("Failed to start server: %v", err)
	}
}

func getEnv(key, defaultValue string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return defaultValue
}

func CORS() gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Writer.Header().Set("Access-Control-Allow-Origin", "*")
		c.Writer.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
		c.Writer.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization")

		if c.Request.Method == "OPTIONS" {
			c.AbortWithStatus(204)
			return
		}

		c.Next()
	}
}
