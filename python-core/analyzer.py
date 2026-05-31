import numpy as np
from scipy.fft import fft, fftfreq
import time
import os
import sys
import gc
from typing import List, Dict, Any, Tuple, Optional, Callable
from collections import deque
from dataclasses import dataclass, field

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False


@dataclass
class LeakEstimate:
    crack_size_mm: float = 0.0
    crack_severity: str = "NONE"
    pressure_drop_rate: float = 0.0
    max_drop_in_window: float = 0.0
    avg_drop_rate: float = 0.0
    sustained_drop_duration: int = 0
    repair_recommendation: str = ""
    confidence: float = 0.0


@dataclass
class StreamingStats:
    n: int = 0
    mean: float = 0.0
    M2: float = 0.0
    max_val: float = float('-inf')
    min_val: float = float('inf')
    sum_vals: float = 0.0

    def update(self, value: float):
        self.n += 1
        self.sum_vals += value
        delta = value - self.mean
        self.mean += delta / self.n
        delta2 = value - self.mean
        self.M2 += delta * delta2
        if value > self.max_val:
            self.max_val = value
        if value < self.min_val:
            self.min_val = value

    @property
    def variance(self) -> float:
        return self.M2 / self.n if self.n > 1 else 0.0

    @property
    def std_dev(self) -> float:
        return np.sqrt(self.variance)

    def merge(self, other: 'StreamingStats'):
        if other.n == 0:
            return
        if self.n == 0:
            self.n = other.n
            self.mean = other.mean
            self.M2 = other.M2
            self.sum_vals = other.sum_vals
            self.max_val = other.max_val
            self.min_val = other.min_val
            return

        total_n = self.n + other.n
        delta = other.mean - self.mean
        self.mean = (self.n * self.mean + other.n * other.mean) / total_n
        self.M2 += other.M2 + delta * delta * self.n * other.n / total_n
        self.n = total_n
        self.sum_vals += other.sum_vals
        self.max_val = max(self.max_val, other.max_val)
        self.min_val = min(self.min_val, other.min_val)


class WaveformAnalyzer:
    def __init__(self, 
                 window_size: int = 1000, 
                 overlap: int = 500,
                 chunk_size: int = 10000,
                 max_memory_mb: int = 512,
                 heartbeat_interval: int = 10):
        self.window_size = window_size
        self.overlap = overlap
        self.chunk_size = chunk_size
        self.max_memory_mb = max_memory_mb
        self.heartbeat_interval = heartbeat_interval
        self.step = window_size - overlap
        
        self.risk_thresholds = {
            'variance_high': 50.0,
            'variance_critical': 100.0,
            'period_anomaly': 0.5
        }
        
        self.crack_size_thresholds = {
            'micro': 5.0,
            'small': 15.0,
            'medium': 30.0,
            'large': 45.0
        }
        
        self._cancel_flag = False
        self._heartbeat_callback: Optional[Callable] = None
        self._progress_callback: Optional[Callable[[int, int], None]] = None

    def set_heartbeat_callback(self, callback: Callable):
        self._heartbeat_callback = callback

    def set_progress_callback(self, callback: Callable[[int, int], None]):
        self._progress_callback = callback

    def cancel(self):
        self._cancel_flag = True

    def _check_memory(self) -> bool:
        if not HAS_PSUTIL:
            return True
        process = psutil.Process(os.getpid())
        mem_mb = process.memory_info().rss / (1024 * 1024)
        if mem_mb > self.max_memory_mb:
            gc.collect()
            mem_mb = process.memory_info().rss / (1024 * 1024)
            if mem_mb > self.max_memory_mb * 0.95:
                return False
        return True

    def _send_heartbeat(self, processed: int, total: int, message: str = "processing"):
        if self._heartbeat_callback:
            try:
                self._heartbeat_callback(processed, total, message)
            except Exception as e:
                pass

    def _read_file_chunked(self, file_path: str):
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Data file not found: {file_path}")

        chunk = []
        with open(file_path, 'r') as f:
            for line_num, line in enumerate(f, 1):
                if self._cancel_flag:
                    break
                
                line = line.strip()
                if not line:
                    continue
                
                try:
                    parts = line.split()
                    if len(parts) >= 2:
                        pressure = float(parts[1])
                    else:
                        pressure = float(line)
                    chunk.append(pressure)
                    
                    if len(chunk) >= self.chunk_size:
                        yield np.array(chunk, dtype=np.float32), line_num
                        chunk = []
                        
                        if not self._check_memory():
                            raise MemoryError(
                                f"Memory usage exceeded {self.max_memory_mb}MB limit. "
                                "Consider reducing window size or processing smaller files."
                            )
                        
                except (ValueError, IndexError):
                    continue

        if chunk and not self._cancel_flag:
            yield np.array(chunk, dtype=np.float32), line_num

    def _estimate_total_lines(self, file_path: str) -> int:
        try:
            with open(file_path, 'rb') as f:
                num_lines = sum(1 for _ in f)
            return num_lines
        except Exception:
            return 0

    def calculate_variance(self, data: np.ndarray) -> float:
        return float(np.var(data))

    def calculate_mean(self, data: np.ndarray) -> float:
        return float(np.mean(data))

    def calculate_std_dev(self, data: np.ndarray) -> float:
        return float(np.std(data))

    def find_dominant_period(self, data: np.ndarray, sample_rate: float = 1.0) -> Tuple[float, float]:
        n = len(data)
        if n < 2:
            return 0.0, 0.0

        yf = fft(data)
        xf = fftfreq(n, 1.0 / sample_rate)

        positive_mask = xf > 0
        xf_positive = xf[positive_mask]
        yf_positive = np.abs(yf[positive_mask])

        if len(yf_positive) == 0:
            return 0.0, 0.0

        peak_idx = np.argmax(yf_positive)
        peak_freq = float(xf_positive[peak_idx])

        dominant_period = 1.0 / peak_freq if peak_freq > 0 else 0.0

        return dominant_period, peak_freq

    def calculate_pressure_drop_rate(self, window: np.ndarray) -> Tuple[float, float]:
        if len(window) < 2:
            return 0.0, 0.0

        differences = np.diff(window)
        drops = differences[differences < 0]

        if len(drops) == 0:
            return 0.0, 0.0

        avg_drop_rate = float(np.mean(np.abs(drops)))
        max_drop = float(np.max(np.abs(drops)))

        return avg_drop_rate, max_drop

    def estimate_crack_size(self, avg_drop_rate: float, max_drop: float, 
                            variance: float, std_dev: float,
                            sustained_drop_count: int = 0) -> LeakEstimate:
        estimate = LeakEstimate()
        
        estimate.pressure_drop_rate = avg_drop_rate
        estimate.max_drop_in_window = max_drop
        estimate.sustained_drop_duration = sustained_drop_count

        baseline_drop = 0.5
        baseline_variance = 15.0

        effective_drop = max(0, avg_drop_rate - baseline_drop)
        effective_variance = max(0, variance - baseline_variance)

        drop_factor = effective_drop * 0.7 + max(max(0, max_drop - 2.0), 0) * 0.3
        variance_factor = effective_variance / 30.0
        
        raw_size = (drop_factor * 1.2 + variance_factor * 0.8)
        
        if sustained_drop_count < 5:
            raw_size *= 0.3
        elif sustained_drop_count < 20:
            raw_size *= 0.6
        elif sustained_drop_count < 50:
            raw_size *= 0.8
        
        estimate.crack_size_mm = max(0.1, raw_size)
        estimate.crack_size_mm = min(estimate.crack_size_mm, 50.0)

        thresholds = self.crack_size_thresholds
        if estimate.crack_size_mm < thresholds['micro']:
            estimate.crack_severity = "NONE"
            estimate.repair_recommendation = "管道运行正常，建议定期巡检"
            estimate.confidence = 0.8
        elif estimate.crack_size_mm < thresholds['small']:
            estimate.crack_severity = "MICRO"
            estimate.repair_recommendation = "检测到微小渗漏，建议定期观察，下次检修时一并处理"
            estimate.confidence = 0.7
        elif estimate.crack_size_mm < thresholds['medium']:
            estimate.crack_severity = "SMALL"
            estimate.repair_recommendation = "存在小型裂口，建议安排维修人员进行补漏处理"
            estimate.confidence = 0.75
        elif estimate.crack_size_mm < thresholds['large']:
            estimate.crack_severity = "MEDIUM"
            estimate.repair_recommendation = "存在中型裂口，建议尽快安排维修，避免裂口扩大"
            estimate.confidence = 0.85
        else:
            estimate.crack_severity = "CRITICAL"
            estimate.repair_recommendation = "【紧急】检测到严重裂口，建议立刻更换管道！裂口较大可能导致爆管风险！"
            estimate.confidence = 0.95

        if sustained_drop_count > 50:
            estimate.confidence = min(1.0, estimate.confidence + 0.1)

        estimate.avg_drop_rate = avg_drop_rate
        
        return estimate

    def analyze_crack_in_windows(self, window_results: List[Dict[str, Any]]) -> Tuple[LeakEstimate, List[Dict[str, Any]]]:
        if not window_results:
            return LeakEstimate(), []

        sustained_drop_count = 0
        max_sustained = 0
        leak_windows = []

        for i, result in enumerate(window_results):
            variance = result.get('variance', 0)
            avg_drop = result.get('avg_drop_rate', 0)
            max_drop = result.get('max_drop', 0)

            if avg_drop > 0.5 or variance > 30:
                sustained_drop_count += 1
                max_sustained = max(max_sustained, sustained_drop_count)
                
                if sustained_drop_count > 10:
                    leak_windows.append({
                        'window_index': result['window_index'],
                        'timestamp': result['timestamp'],
                        'avg_drop_rate': avg_drop,
                        'max_drop': max_drop,
                        'variance': variance,
                        'risk_score': result['risk_score'],
                        'sustained_length': sustained_drop_count
                    })
            else:
                sustained_drop_count = max(0, sustained_drop_count - 2)

        avg_drop_overall = float(np.mean([r.get('avg_drop_rate', 0) for r in window_results]))
        max_drop_overall = float(np.max([r.get('max_drop', 0) for r in window_results]))
        avg_variance = float(np.mean([r.get('variance', 0) for r in window_results]))
        avg_std = float(np.mean([r.get('std_dev', 0) for r in window_results]))

        overall_estimate = self.estimate_crack_size(
            avg_drop_overall, max_drop_overall,
            avg_variance, avg_std,
            max_sustained
        )

        for lw in leak_windows:
            local_estimate = self.estimate_crack_size(
                lw['avg_drop_rate'], lw['max_drop'],
                lw['variance'], np.sqrt(lw['variance']),
                lw['sustained_length']
            )
            lw['estimated_crack_size'] = local_estimate.crack_size_mm
            lw['crack_severity'] = local_estimate.crack_severity

        return overall_estimate, leak_windows

    def _calculate_window_stats(self, window: np.ndarray, window_index: int) -> Dict[str, Any]:
        variance = self.calculate_variance(window)
        mean = self.calculate_mean(window)
        std_dev = self.calculate_std_dev(window)
        period, freq = self.find_dominant_period(window)
        avg_drop_rate, max_drop = self.calculate_pressure_drop_rate(window)
        risk_score = self._calculate_risk_score(variance, std_dev, period)
        peak_idx = np.argmax(np.abs(window - mean))

        return {
            'window_index': window_index,
            'timestamp': window_index,
            'mean_pressure': mean,
            'variance': variance,
            'std_dev': std_dev,
            'dominant_period': period,
            'peak_frequency': freq,
            'avg_drop_rate': avg_drop_rate,
            'max_drop': max_drop,
            'risk_score': risk_score,
            'pressure_at_peak': float(window[peak_idx])
        }

    def _calculate_risk_score(self, variance: float, std_dev: float, period: float) -> float:
        variance_score = min(variance / self.risk_thresholds['variance_critical'], 1.0)
        std_dev_score = min(std_dev / 20.0, 1.0)
        risk_score = (variance_score * 0.6 + std_dev_score * 0.4) * 100
        return risk_score

    def determine_risk_level(self, risk_score: float) -> str:
        if risk_score >= 80:
            return "CRITICAL"
        elif risk_score >= 60:
            return "HIGH"
        elif risk_score >= 40:
            return "MEDIUM"
        elif risk_score >= 20:
            return "LOW"
        else:
            return "NORMAL"

    def find_high_risk_points(self, window_results: List[Dict[str, Any]], 
                               threshold: float = 60.0, 
                               max_points: int = 10) -> List[Dict[str, Any]]:
        high_risk = [r for r in window_results if r['risk_score'] >= threshold]
        high_risk.sort(key=lambda x: x['risk_score'], reverse=True)
        return high_risk[:max_points]

    def streaming_sliding_window_analysis(
        self, 
        file_path: str, 
        progress_callback: Optional[Callable[[int, int], None]] = None
    ) -> Tuple[List[Dict[str, Any]], StreamingStats, int]:
        total_estimate = self._estimate_total_lines(file_path)
        global_stats = StreamingStats()
        window_results: List[Dict[str, Any]] = []
        
        rolling_buffer = deque(maxlen=self.window_size)
        current_position = 0
        last_heartbeat = time.time()
        last_window_index = -1

        for chunk, line_num in self._read_file_chunked(file_path):
            if self._cancel_flag:
                break

            for value in chunk:
                global_stats.update(float(value))
                rolling_buffer.append(float(value))
                current_position += 1

                if len(rolling_buffer) == self.window_size:
                    window_index = current_position - self.window_size
                    
                    if window_index > last_window_index and (window_index % self.step == 0):
                        window_array = np.array(rolling_buffer, dtype=np.float32)
                        result = self._calculate_window_stats(window_array, window_index)
                        window_results.append(result)
                        last_window_index = window_index

                        if time.time() - last_heartbeat > self.heartbeat_interval:
                            self._send_heartbeat(current_position, total_estimate, "processing")
                            if progress_callback:
                                progress_callback(current_position, total_estimate)
                            last_heartbeat = time.time()

            del chunk
            gc.collect()

        self._send_heartbeat(current_position, total_estimate, "completed")
        return window_results, global_stats, current_position

    def generate_report(self, task_id: str, 
                        global_stats: StreamingStats,
                        overall_period: float,
                        overall_freq: float,
                        window_results: List[Dict[str, Any]],
                        high_risk_points: List[Dict[str, Any]],
                        leak_estimate: LeakEstimate,
                        leak_windows: List[Dict[str, Any]],
                        report_dir: str, 
                        analysis_time: float,
                        processed_rows: int) -> str:
        overall_variance = global_stats.variance
        overall_mean = global_stats.mean
        overall_std = global_stats.std_dev

        avg_risk_score = float(np.mean([r['risk_score'] for r in window_results])) if window_results else 0
        max_risk_score = float(max([r['risk_score'] for r in window_results])) if window_results else 0
        risk_level = self.determine_risk_level(max_risk_score)

        is_critical = leak_estimate.crack_severity in ('CRITICAL', 'MEDIUM') or risk_level in ('CRITICAL', 'HIGH')

        os.makedirs(report_dir, exist_ok=True)
        report_path = os.path.join(report_dir, f"report_{task_id}.txt")

        with open(report_path, 'w') as f:
            f.write("=" * 70 + "\n")
            
            if is_critical:
                f.write("""
!!!!!!!!  【紧急报告】  !!!!!!!!
!!  检测到严重管道问题，请立即处理！  !!
""")
                f.write("=" * 70 + "\n")
            
            f.write("       城市供水管网爆管风险分析报告\n")
            f.write("=" * 70 + "\n\n")
            f.write(f"任务ID: {task_id}\n")
            f.write(f"分析时间: {analysis_time:.2f} 秒\n")
            f.write(f"处理数据行数: {processed_rows}\n\n")

            f.write("-" * 70 + "\n")
            f.write("一、整体波形统计\n")
            f.write("-" * 70 + "\n")
            f.write(f"  平均压力:     {overall_mean:.4f}\n")
            f.write(f"  方差:         {overall_variance:.4f}\n")
            f.write(f"  标准差:       {overall_std:.4f}\n")
            f.write(f"  最大值:       {global_stats.max_val:.4f}\n")
            f.write(f"  最小值:       {global_stats.min_val:.4f}\n")
            f.write(f"  主周期:       {overall_period:.4f} 秒\n")
            f.write(f"  峰值频率:     {overall_freq:.4f} Hz\n\n")

            f.write("-" * 70 + "\n")
            f.write("二、风险评估\n")
            f.write("-" * 70 + "\n")
            f.write(f"  最高风险分数: {max_risk_score:.2f}\n")
            f.write(f"  平均风险分数: {avg_risk_score:.2f}\n")
            f.write(f"  风险等级:     {risk_level}\n")
            f.write(f"  分析窗口数:   {len(window_results)}\n\n")

            f.write("-" * 70 + "\n")
            f.write("三、裂口大小估算与维修建议\n")
            f.write("-" * 70 + "\n")
            f.write(f"  裂口严重程度: {leak_estimate.crack_severity}\n")
            f.write(f"  估算裂口尺寸: {leak_estimate.crack_size_mm:.2f} mm\n")
            f.write(f"  检测置信度:   {leak_estimate.confidence * 100:.1f}%\n")
            f.write(f"  平均跌落速率: {leak_estimate.avg_drop_rate:.4f} 压力单位/采样\n")
            f.write(f"  最大跌落值:   {leak_estimate.max_drop_in_window:.4f} 压力单位\n")
            f.write(f"  持续跌落窗口: {leak_estimate.sustained_drop_duration} 个\n")
            f.write(f"\n  【维修建议】\n")
            f.write(f"    {leak_estimate.repair_recommendation}\n\n")

            if leak_windows:
                f.write("-" * 70 + "\n")
                f.write("四、疑似漏水点位置 (Top 5)\n")
                f.write("-" * 70 + "\n")
                for i, lw in enumerate(leak_windows[:5], 1):
                    f.write(f"\n  漏水点 #{i}:\n")
                    f.write(f"    时间索引:     {lw['timestamp']}\n")
                    f.write(f"    窗口索引:     {lw['window_index']}\n")
                    f.write(f"    估算裂口尺寸: {lw.get('estimated_crack_size', 0):.2f} mm\n")
                    f.write(f"    裂口严重度:   {lw.get('crack_severity', 'UNKNOWN')}\n")
                    f.write(f"    平均跌落速率: {lw['avg_drop_rate']:.4f}\n")
                    f.write(f"    持续窗口数:   {lw['sustained_length']}\n")
                    f.write(f"    风险分数:     {lw['risk_score']:.2f}\n")

            f.write("\n")
            f.write("-" * 70 + "\n")
            f.write("五、高风险点详情 (Top 10)\n")
            f.write("-" * 70 + "\n")
            for i, point in enumerate(high_risk_points, 1):
                f.write(f"\n  高风险点 #{i}:\n")
                f.write(f"    时间索引:   {point['timestamp']}\n")
                f.write(f"    窗口索引:   {point['window_index']}\n")
                f.write(f"    压力值:     {point['pressure_at_peak']:.4f}\n")
                f.write(f"    方差:       {point['variance']:.4f}\n")
                f.write(f"    标准差:     {point['std_dev']:.4f}\n")
                f.write(f"    主周期:     {point['dominant_period']:.4f}\n")
                f.write(f"    风险分数:   {point['risk_score']:.2f}\n")

            f.write("\n" + "=" * 70 + "\n")
            
            if is_critical:
                f.write("""
!!!!!!!!  【紧急提示】  !!!!!!!!
!!  本报告检测到严重管道问题，请立即采取行动！  !!
""")
            
            f.write("                      报告结束\n")
            f.write("=" * 70 + "\n")

        return report_path

    def _sample_for_fft(self, file_path: str, target_samples: int = 100000) -> np.ndarray:
        total = self._estimate_total_lines(file_path)
        if total <= target_samples:
            data = []
            for chunk, _ in self._read_file_chunked(file_path):
                data.extend(chunk)
            return np.array(data, dtype=np.float32)
        
        step = max(total // target_samples, 1)
        sampled = []
        count = 0
        
        for chunk, line_num in self._read_file_chunked(file_path):
            for value in chunk:
                if count % step == 0:
                    sampled.append(float(value))
                count += 1
                if len(sampled) >= target_samples:
                    return np.array(sampled, dtype=np.float32)
        
        return np.array(sampled, dtype=np.float32)

    def analyze(self, file_path: str, task_id: str, report_dir: str,
                progress_callback: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
        if self._cancel_flag:
            raise RuntimeError("Analysis cancelled")

        start_time = time.time()

        self._send_heartbeat(0, 0, "starting")

        window_results, global_stats, processed_rows = self.streaming_sliding_window_analysis(
            file_path, progress_callback
        )

        if self._cancel_flag:
            raise RuntimeError("Analysis cancelled")

        if processed_rows == 0:
            raise ValueError("No valid data found in file")

        self._send_heartbeat(processed_rows, processed_rows, "computing_global_stats")

        sampled_data = self._sample_for_fft(file_path)
        overall_period, overall_freq = self.find_dominant_period(sampled_data)
        del sampled_data
        gc.collect()

        high_risk_points = self.find_high_risk_points(window_results)

        self._send_heartbeat(processed_rows, processed_rows, "analyzing_crack_size")
        leak_estimate, leak_windows = self.analyze_crack_in_windows(window_results)

        max_risk_score = float(max([r['risk_score'] for r in window_results])) if window_results else 0
        risk_level = self.determine_risk_level(max_risk_score)

        analysis_time = time.time() - start_time

        self._send_heartbeat(processed_rows, processed_rows, "generating_report")

        report_path = self.generate_report(
            task_id, global_stats, overall_period, overall_freq,
            window_results, high_risk_points, leak_estimate, leak_windows,
            report_dir, analysis_time, processed_rows
        )

        return {
            'task_id': task_id,
            'variance': global_stats.variance,
            'mean': global_stats.mean,
            'std_dev': global_stats.std_dev,
            'dominant_period': overall_period,
            'peak_frequency': overall_freq,
            'risk_level': risk_level,
            'risk_score': max_risk_score,
            'crack_size_mm': leak_estimate.crack_size_mm,
            'crack_severity': leak_estimate.crack_severity,
            'repair_recommendation': leak_estimate.repair_recommendation,
            'confidence': leak_estimate.confidence,
            'high_risk_points': [
                {
                    'timestamp': p['timestamp'],
                    'pressure': p['pressure_at_peak'],
                    'variance': p['variance'],
                    'risk_score': p['risk_score'],
                    'window_index': p['window_index']
                }
                for p in high_risk_points
            ],
            'leak_points': [
                {
                    'timestamp': lw['timestamp'],
                    'window_index': lw['window_index'],
                    'estimated_crack_size_mm': lw.get('estimated_crack_size', 0),
                    'crack_severity': lw.get('crack_severity', 'UNKNOWN'),
                    'risk_score': lw['risk_score']
                }
                for lw in leak_windows[:10]
            ],
            'report_path': report_path,
            'processed_rows': processed_rows,
            'analysis_time_seconds': analysis_time,
            'window_count': len(window_results)
        }
