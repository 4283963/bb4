import numpy as np
import sys
import os


def generate_normal_data(num_samples: int, base_pressure: float = 100.0, noise: float = 2.0) -> np.ndarray:
    t = np.arange(num_samples)
    pressure = base_pressure + noise * np.random.randn(num_samples)
    pressure += 5.0 * np.sin(2 * np.pi * 0.01 * t)
    return pressure


def generate_micro_leak_data(num_samples: int, base_pressure: float = 100.0) -> np.ndarray:
    t = np.arange(num_samples)
    pressure = base_pressure + 1.5 * np.random.randn(num_samples)
    pressure += 3.0 * np.sin(2 * np.pi * 0.01 * t)

    leak_start = num_samples // 2
    leak_duration = num_samples // 3
    leak_window = slice(leak_start, leak_start + leak_duration)

    pressure[leak_window] += 3.0 * np.random.randn(leak_duration)
    pressure[leak_window] -= 0.002 * np.arange(leak_duration)

    return pressure


def generate_small_leak_data(num_samples: int, base_pressure: float = 100.0) -> np.ndarray:
    t = np.arange(num_samples)
    pressure = base_pressure + 2.0 * np.random.randn(num_samples)
    pressure += 5.0 * np.sin(2 * np.pi * 0.01 * t)

    leak_start = num_samples // 3
    leak_duration = num_samples // 2
    leak_window = slice(leak_start, leak_start + leak_duration)

    pressure[leak_window] += 8.0 * np.random.randn(leak_duration)
    pressure[leak_window] += 4.0 * np.sin(2 * np.pi * 0.03 * np.arange(leak_duration))
    pressure[leak_window] -= 0.005 * np.arange(leak_duration)

    return pressure


def generate_medium_leak_data(num_samples: int, base_pressure: float = 100.0) -> np.ndarray:
    t = np.arange(num_samples)
    pressure = base_pressure + 2.0 * np.random.randn(num_samples)
    pressure += 5.0 * np.sin(2 * np.pi * 0.01 * t)

    leak_start = num_samples // 4
    leak_duration = num_samples // 2
    leak_window = slice(leak_start, leak_start + leak_duration)

    pressure[leak_window] += 15.0 * np.random.randn(leak_duration)
    pressure[leak_window] += 8.0 * np.sin(2 * np.pi * 0.04 * np.arange(leak_duration))
    pressure[leak_window] -= 0.02 * np.arange(leak_duration)

    return pressure


def generate_critical_leak_data(num_samples: int, base_pressure: float = 100.0) -> np.ndarray:
    t = np.arange(num_samples)
    pressure = base_pressure + 2.0 * np.random.randn(num_samples)
    pressure += 5.0 * np.sin(2 * np.pi * 0.01 * t)

    burst_start = num_samples // 2

    pressure[burst_start:] += 25.0 * np.random.randn(num_samples - burst_start)
    pressure[burst_start:] += 12.0 * np.sin(2 * np.pi * 0.08 * np.arange(num_samples - burst_start))

    drop_profile = np.linspace(0, -30, num_samples - burst_start)
    pressure[burst_start:] += drop_profile

    return pressure


def save_data(file_path: str, data: np.ndarray):
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    with open(file_path, 'w') as f:
        for i, pressure in enumerate(data):
            f.write(f"{i} {pressure:.6f}\n")
    print(f"Generated {len(data)} samples: {file_path}")
    print(f"  Mean: {np.mean(data):.4f}")
    print(f"  Variance: {np.var(data):.4f}")
    print(f"  StdDev: {np.std(data):.4f}")


def main():
    if len(sys.argv) < 3:
        print("Usage: python generate_test_data.py <type> <num_samples> [output_file]")
        print("  type:")
        print("    normal      - 正常运行数据")
        print("    micro       - 微小渗漏")
        print("    small       - 小型裂口")
        print("    medium      - 中型裂口")
        print("    critical    - 严重爆裂")
        print("    leak        - 通用泄漏 (旧版)")
        print("")
        print("Examples:")
        print("  python generate_test_data.py normal 10000 test_normal.txt")
        print("  python generate_test_data.py micro 50000 test_micro.txt")
        print("  python generate_test_data.py critical 100000 test_critical.txt")
        sys.exit(1)

    data_type = sys.argv[1]
    num_samples = int(sys.argv[2])
    output_file = sys.argv[3] if len(sys.argv) > 3 else f"test_{data_type}.txt"

    generators = {
        'normal': generate_normal_data,
        'micro': generate_micro_leak_data,
        'small': generate_small_leak_data,
        'medium': generate_medium_leak_data,
        'critical': generate_critical_leak_data,
        'leak': generate_medium_leak_data,
    }

    if data_type not in generators:
        print(f"Unknown type: {data_type}")
        print(f"Available types: {', '.join(generators.keys())}")
        sys.exit(1)

    print(f"\nGenerating test data: {data_type}")
    print(f"  Type description: {get_type_description(data_type)}")
    print("-" * 50)

    data = generators[data_type](num_samples)
    save_data(output_file, data)


def get_type_description(data_type: str) -> str:
    descriptions = {
        'normal': "正常运行，无泄漏",
        'micro': "微小渗漏，建议定期观察",
        'small': "小型裂口，建议补漏处理",
        'medium': "中型裂口，建议尽快维修",
        'critical': "严重爆裂，建议立刻更换管道",
        'leak': "通用泄漏场景",
    }
    return descriptions.get(data_type, "")


if __name__ == "__main__":
    main()
