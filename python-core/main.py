import os
import sys
import logging
import asyncio
import signal
import traceback
from contextlib import asynccontextmanager
from typing import Dict, Optional

from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel
import httpx

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(project_root, 'python-core'))

from analyzer import WaveformAnalyzer

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class TaskNotification(BaseModel):
    task_id: str
    file_path: str
    sensor_id: str


class Heartbeat(BaseModel):
    task_id: str
    processed: int
    total: int
    status: str
    message: str


class CancelRequest(BaseModel):
    task_id: str


class ActiveTask:
    def __init__(self, task: TaskNotification, analyzer: WaveformAnalyzer):
        self.task = task
        self.analyzer = analyzer
        self.start_time = asyncio.get_event_loop().time()
        self.last_heartbeat = 0.0


class AnalysisService:
    def __init__(self):
        max_memory = int(os.getenv('MAX_MEMORY_MB', '2048'))
        self.analyzer_config = {
            'window_size': 1000,
            'overlap': 500,
            'chunk_size': 10000,
            'max_memory_mb': max_memory,
            'heartbeat_interval': 10
        }
        self.go_service_url = os.getenv('GO_URL', 'http://localhost:8000')
        self.report_dir = os.path.join(project_root, 'shared', 'reports')
        self.active_tasks: Dict[str, ActiveTask] = {}
        self._task_lock = asyncio.Lock()

    async def send_heartbeat_to_go(self, heartbeat: Heartbeat):
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.go_service_url}/heartbeat",
                    json=heartbeat.model_dump()
                )
                if response.status_code != 200:
                    logger.warning(f"Heartbeat rejected by Go: {response.status_code}")
        except Exception as e:
            logger.debug(f"Failed to send heartbeat: {e}")

    async def send_result_to_go(self, result: dict):
        max_retries = 3
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    response = await client.post(
                        f"{self.go_service_url}/results",
                        json=result
                    )
                    response.raise_for_status()
                    logger.info(f"Result sent to Go service for task {result['task_id']}")
                    return True
            except Exception as e:
                logger.error(f"Failed to send result (attempt {attempt+1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
        return False

    def _create_heartbeat_callback(self, task_id: str):
        def heartbeat(processed: int, total: int, message: str):
            hb = Heartbeat(
                task_id=task_id,
                processed=processed,
                total=total,
                status="running",
                message=message
            )
            asyncio.create_task(self.send_heartbeat_to_go(hb))
        return heartbeat

    async def process_task(self, task: TaskNotification):
        task_id = task.task_id
        logger.info(f"Starting analysis for task {task_id}")

        analyzer = WaveformAnalyzer(**self.analyzer_config)
        heartbeat_cb = self._create_heartbeat_callback(task_id)
        analyzer.set_heartbeat_callback(heartbeat_cb)

        async with self._task_lock:
            self.active_tasks[task_id] = ActiveTask(task, analyzer)

        try:
            result = await asyncio.to_thread(
                analyzer.analyze,
                task.file_path,
                task_id,
                self.report_dir
            )

            logger.info(f"Analysis completed for task {task_id}")
            logger.info(f"Risk level: {result['risk_level']}, Score: {result['risk_score']:.2f}")

            await self.send_result_to_go(result)

        except MemoryError as e:
            logger.error(f"Memory error for task {task_id}: {e}")
            error_result = self._build_error_result(task_id, f"Memory limit exceeded: {e}")
            await self.send_result_to_go(error_result)

        except RuntimeError as e:
            if "cancelled" in str(e).lower():
                logger.info(f"Task {task_id} was cancelled")
                error_result = self._build_error_result(task_id, "Task cancelled by user")
                await self.send_result_to_go(error_result)
            else:
                raise

        except Exception as e:
            logger.error(f"Analysis failed for task {task_id}: {e}")
            logger.error(traceback.format_exc())
            error_result = self._build_error_result(task_id, str(e))
            await self.send_result_to_go(error_result)

        finally:
            async with self._task_lock:
                if task_id in self.active_tasks:
                    del self.active_tasks[task_id]

    def _build_error_result(self, task_id: str, error_msg: str) -> dict:
        return {
            'task_id': task_id,
            'error': error_msg,
            'risk_level': 'ERROR',
            'risk_score': 0,
            'variance': 0,
            'mean': 0,
            'std_dev': 0,
            'dominant_period': 0,
            'peak_frequency': 0,
            'high_risk_points': [],
            'report_path': '',
            'processed_rows': 0,
            'analysis_time_seconds': 0
        }

    async def cancel_task(self, task_id: str) -> bool:
        async with self._task_lock:
            if task_id in self.active_tasks:
                self.active_tasks[task_id].analyzer.cancel()
                logger.info(f"Cancel requested for task {task_id}")
                return True
            return False

    def get_active_tasks(self) -> list:
        return [
            {
                'task_id': at.task.task_id,
                'sensor_id': at.task.sensor_id,
                'duration': asyncio.get_event_loop().time() - at.start_time
            }
            for at in self.active_tasks.values()
        ]


analysis_service: Optional[AnalysisService] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global analysis_service
    analysis_service = AnalysisService()
    logger.info("Python analysis service started")
    logger.info(f"Go service URL: {analysis_service.go_service_url}")
    logger.info(f"Report directory: {analysis_service.report_dir}")
    logger.info(f"Max memory: {analysis_service.analyzer_config['max_memory_mb']}MB")

    def handle_shutdown(signum, frame):
        logger.info(f"Received signal {signum}, shutting down gracefully...")
        for task_id in list(analysis_service.active_tasks.keys()):
            analysis_service.active_tasks[task_id].analyzer.cancel()
        sys.exit(0)

    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    yield
    logger.info("Python analysis service shutdown")


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def root():
    return {
        "service": "Water Pipeline Waveform Analysis Engine",
        "status": "running",
        "version": "2.0.0",
        "features": [
            "streaming file processing",
            "memory monitoring",
            "heartbeat reporting",
            "task cancellation",
            "Welford incremental statistics"
        ]
    }


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "active_tasks": len(analysis_service.active_tasks) if analysis_service else 0
    }


@app.get("/tasks/active")
async def list_active_tasks():
    if not analysis_service:
        raise HTTPException(status_code=503, detail="Service not ready")
    return {"active_tasks": analysis_service.get_active_tasks()}


@app.post("/analyze", status_code=202)
async def analyze_task(task: TaskNotification, background_tasks: BackgroundTasks):
    if not analysis_service:
        raise HTTPException(status_code=503, detail="Service not ready")

    if not os.path.exists(task.file_path):
        raise HTTPException(status_code=404, detail=f"Data file not found: {task.file_path}")

    file_size = os.path.getsize(task.file_path)
    logger.info(f"Received task {task.task_id}: {file_size/1024/1024:.2f}MB file")

    background_tasks.add_task(analysis_service.process_task, task)

    return {
        "status": "accepted",
        "task_id": task.task_id,
        "file_size_mb": round(file_size / 1024 / 1024, 2),
        "message": "Analysis task queued"
    }


@app.post("/cancel", status_code=200)
async def cancel_task(request: CancelRequest):
    if not analysis_service:
        raise HTTPException(status_code=503, detail="Service not ready")

    cancelled = await analysis_service.cancel_task(request.task_id)
    if cancelled:
        return {"status": "cancelled", "task_id": request.task_id}
    else:
        return {"status": "not_found", "task_id": request.task_id, "message": "Task not active"}


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv('PYTHON_PORT', '8001'))
    uvicorn.run(app, host="0.0.0.0", port=port)
