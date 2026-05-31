import requests
import sys
import time


def upload_file(file_path, sensor_id, go_url="http://localhost:8000"):
    print(f"Uploading file: {file_path}")
    print(f"Sensor ID: {sensor_id}")
    
    with open(file_path, 'rb') as f:
        files = {'file': f}
        data = {'sensor_id': sensor_id}
        
        response = requests.post(f"{go_url}/upload", files=files, data=data)
    
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.json()}")
    
    if response.status_code == 202:
        task_id = response.json()['task_id']
        print(f"\nTask ID: {task_id}")
        print(f"Timeout: {response.json()['timeout_seconds']}s, Max Retries: {response.json()['max_retries']}")
        print("Waiting for analysis to complete...")
        print("-" * 60)
        print(f"{'Poll':<6} {'Status':<12} {'Progress':<18} {'Message'}")
        print("-" * 60)
        
        for i in range(60):
            time.sleep(2)
            status_response = requests.get(f"{go_url}/tasks/{task_id}")
            result = status_response.json()
            task = result['task']
            status = task['status']
            
            progress = ""
            if task.get('total', 0) > 0:
                pct = (task['progress'] / task['total']) * 100
                progress = f"{task['progress']}/{task['total']} ({pct:.1f}%)"
            
            msg = task.get('message', '')
            print(f"  [{i+1:<4}] {status:<12} {progress:<18} {msg}")
            
            if status == 'completed':
                print("\n" + "=" * 60)
                print("Analysis completed successfully!")
                print("=" * 60)
                if 'result' in result:
                    r = result['result']
                    if r.get('risk_level') == 'ERROR':
                        print(f"Error during analysis: {r.get('error', 'Unknown error')}")
                    else:
                        print(f"  Risk Level:      {r['risk_level']}")
                        print(f"  Risk Score:      {r['risk_score']:.2f}")
                        print(f"  Variance:        {r['variance']:.4f}")
                        print(f"  Mean Pressure:   {r['mean']:.4f}")
                        print(f"  Std Dev:         {r['std_dev']:.4f}")
                        print(f"  Dominant Period: {r['dominant_period']:.4f}s")
                        
                        print("\n" + "-" * 60)
                        print("🔧 裂口大小估算")
                        print("-" * 60)
                        print(f"  裂口严重程度:   {r.get('crack_severity', 'UNKNOWN')}")
                        print(f"  估算裂口尺寸:   {r.get('crack_size_mm', 0):.2f} mm")
                        print(f"  检测置信度:     {r.get('confidence', 0) * 100:.1f}%")
                        print(f"  维修建议:       {r.get('repair_recommendation', '')}")
                        
                        leak_points = r.get('leak_points', [])
                        if leak_points:
                            print(f"\n📍 疑似漏水点 ({len(leak_points)}个):")
                            for j, lp in enumerate(leak_points[:3], 1):
                                print(f"   {j}. 时间索引={lp['timestamp']}, "
                                      f"裂口尺寸={lp.get('estimated_crack_size_mm', 0):.2f}mm, "
                                      f"严重度={lp.get('crack_severity', 'UNKNOWN')}")
                        
                        print(f"\n📄 报告路径:     {r['report_path']}")
                        print(f"  Analysis Time:   {r['analysis_time_seconds']:.2f}s")
                        print(f"  Rows Processed:  {r['processed_rows']}")
                        
                        if r['high_risk_points']:
                            print("\nTop 5 High Risk Points:")
                            for j, pt in enumerate(r['high_risk_points'][:5], 1):
                                print(f"   {j}. Index={pt['timestamp']}, Pressure={pt['pressure']:.2f}, "
                                      f"Variance={pt['variance']:.2f}, Risk={pt['risk_score']:.1f}")
                break
            elif status in ('failed', 'timeout', 'cancelled'):
                print("\n" + "=" * 60)
                if status == 'failed':
                    print("Analysis failed!")
                elif status == 'timeout':
                    print("Analysis timed out!")
                else:
                    print("Analysis cancelled!")
                print("=" * 60)
                error = task.get('error', 'Unknown error')
                print(f"  Error: {error}")
                print(f"  Retry Count: {task.get('retry_count', 0)}/{task.get('max_retries', 3)}")
                
                if task.get('retry_count', 0) < task.get('max_retries', 3):
                    print(f"\nYou can retry with: python test_upload.py retry {task_id}")
                break
        
    return response.json()


def retry_task(task_id, go_url="http://localhost:8000"):
    print(f"Retrying task: {task_id}")
    response = requests.post(f"{go_url}/tasks/{task_id}/retry")
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.json()}")
    return response.json()


def cancel_task(task_id, go_url="http://localhost:8000"):
    print(f"Cancelling task: {task_id}")
    response = requests.post(f"{go_url}/tasks/{task_id}/cancel")
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.json()}")
    return response.json()


def list_tasks(go_url="http://localhost:8000"):
    response = requests.get(f"{go_url}/tasks")
    tasks = response.json()['tasks']
    print(f"\nTotal Tasks: {len(tasks)}")
    print("-" * 80)
    print(f"{'ID':<40} {'Status':<12} {'Sensor':<15} {'File':<20}")
    print("-" * 80)
    for task in tasks:
        print(f"{task['id']:<40} {task['status']:<12} {task['sensor_id']:<15} {task['file_name']:<20}")


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  Upload & analyze:  python test_upload.py upload <data_file> [sensor_id]")
        print("  Retry failed task:    python test_upload.py retry <task_id>")
        print("  Cancel running task: python test_upload.py cancel <task_id>")
        print("  List all tasks:     python test_upload.py list")
        print("\nExamples:")
        print("  python test_upload.py upload test_data.txt SENSOR_001")
        print("  python test_upload.py retry 550e8400-e29b-41d4-a716-446655440000")
        sys.exit(1)
    
    command = sys.argv[1]
    
    if command == 'list':
        list_tasks()
    elif command == 'upload':
        if len(sys.argv) < 3:
            print("Error: data_file required")
            sys.exit(1)
        file_path = sys.argv[2]
        sensor_id = sys.argv[3] if len(sys.argv) > 3 else "SENSOR_001"
        upload_file(file_path, sensor_id)
    elif command == 'retry':
        if len(sys.argv) < 3:
            print("Error: task_id required")
            sys.exit(1)
        task_id = sys.argv[2]
        retry_task(task_id)
    elif command == 'cancel':
        if len(sys.argv) < 3:
            print("Error: task_id required")
            sys.exit(1)
        task_id = sys.argv[2]
        cancel_task(task_id)
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
