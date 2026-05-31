#!/usr/bin/env python3
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'python-core'))

from analyzer import WaveformAnalyzer


def test_analysis(file_path):
    analyzer = WaveformAnalyzer(window_size=1000, overlap=500)
    
    print("=" * 70)
    print("Testing Waveform Analyzer with Crack Size Estimation")
    print("=" * 70)
    print(f"File: {file_path}")
    print("-" * 70)
    
    result = analyzer.analyze(
        file_path=file_path,
        task_id="test_local",
        report_dir="/tmp"
    )
    
    print("\n✅ Analysis completed!")
    print("-" * 70)
    print(f"  Risk Level:        {result['risk_level']}")
    print(f"  Risk Score:        {result['risk_score']:.2f}")
    print(f"  Crack Size:        {result['crack_size_mm']:.2f} mm")
    print(f"  Crack Severity:    {result['crack_severity']}")
    print(f"  Confidence:        {result['confidence'] * 100:.1f}%")
    print(f"\n  🔧 Repair Recommendation:")
    print(f"     {result['repair_recommendation']}")
    
    if result['leak_points']:
        print(f"\n📍 Detected Leak Points ({len(result['leak_points'])}):")
        for i, lp in enumerate(result['leak_points'][:5], 1):
            print(f"   {i}. Index={lp['timestamp']}, "
                  f"Size={lp['estimated_crack_size_mm']:.2f}mm, "
                  f"Severity={lp['crack_severity']}")
    
    print(f"\n📄 Report saved to: {result['report_path']}")
    print("-" * 70)
    
    if result['crack_severity'] in ('CRITICAL', 'MEDIUM'):
        print("\n" + "⚠️" * 20)
        print("   【紧急提醒】检测到严重管道问题！")
        print("   报告开头已添加加急提示字样")
        print("⚠️" * 20)
    
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python test_crack_estimation.py <data_file>")
        sys.exit(1)
    
    test_analysis(sys.argv[1])
