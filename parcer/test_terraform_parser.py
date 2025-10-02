"""
Comprehensive test suite for TerraformLogParser
Tests all edge cases for log level prediction and timestamp interpolation
"""

import json
import sys
import os
from datetime import datetime, timedelta
from terraform_parser import TerraformLogParser

def create_test_parser():
    """Create a test parser that doesn't require Redis"""
    class TestTerraformLogParser(TerraformLogParser):
        def __init__(self):
            # Skip Redis initialization for tests
            self.setup_logging()  # Initialize logger
            self.parsed_logs = []
            
            # Compile patterns for efficiency (instance-specific)
            self.compiled_patterns = {}
            for level, patterns in TerraformLogParser.log_patterns.items():
                self.compiled_patterns[level] = [re.compile(p, re.IGNORECASE) for p in patterns]
            
            self.compiled_context_patterns = {
                k: re.compile(v, re.IGNORECASE) for k, v in TerraformLogParser.module_context_patterns.items()
            }
            
        def store_in_redis(self, parsed_log):
            # Mock Redis storage for tests
            return True
    
    return TestTerraformLogParser()

def test_basic_parsing():
    """Test basic JSON parsing functionality"""
    print("=== Test 1: Basic JSON Parsing ===")
    parser = create_test_parser()
    
    test_logs = [
        '{"@level":"info","@message":"Test message","@timestamp":"2025-09-09T11:05:01.000000+03:00"}',
        '{"@level":"error","@message":"Error occurred","@timestamp":"2025-09-09T11:05:02.000000+03:00","extra":"field"}',
    ]
    
    for line in test_logs:
        result = parser.parse_log_line(line)
        assert result is not None, f"Failed to parse valid JSON: {line}"
        assert 'log_level' in result
        assert 'timestamp' in result
        assert 'message' in result
        assert 'body' in result
    
    print("✓ Basic parsing works correctly")

def test_malformed_json():
    """Test handling of malformed JSON"""
    print("\n=== Test 2: Malformed JSON Handling ===")
    parser = create_test_parser()
    
    malformed_logs = [
        '{"incomplete": json',
        'not json at all',
        '{@level: "info"}',  # Invalid JSON
        '',  # Empty line
        '   ',  # Whitespace only
    ]
    
    for line in malformed_logs:
        result = parser.parse_log_line(line)
        assert result is None, f"Should have failed to parse: {line}"
    
    print("✓ Malformed JSON handled gracefully")

def test_missing_timestamp_interpolation():
    """Test timestamp interpolation with various scenarios"""
    print("\n=== Test 3: Timestamp Interpolation ===")
    parser = create_test_parser()
    
    test_logs = [
        # Known timestamps at start, middle, and end
        '{"@level":"info","@message":"Start","@timestamp":"2025-09-09T11:05:01.000000+03:00"}',
        '{"@level":"debug","@message":"Missing timestamp 1"}',  # Should be interpolated
        '{"@level":"debug","@message":"Missing timestamp 2"}',  # Should be interpolated  
        '{"@level":"info","@message":"Middle","@timestamp":"2025-09-09T11:05:03.000000+03:00"}',
        '{"@level":"debug","@message":"Missing timestamp 3"}',  # Should be interpolated
        '{"@level":"debug","@message":"Missing timestamp 4"}',  # Should be interpolated
        '{"@level":"info","@message":"End","@timestamp":"2025-09-09T11:05:05.000000+03:00"}',
    ]
    
    # Parse all logs
    for i, line in enumerate(test_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    # Interpolate timestamps
    parser.interpolate_timestamps()
    
    # Check all logs have timestamps
    for i, log in enumerate(parser.parsed_logs):
        assert log['timestamp'] is not None, f"Log {i} has no timestamp after interpolation"
        print(f"  {i}: {log['timestamp']} - {log['message']}")
    
    # Verify interpolation is reasonable
    timestamps = [log['timestamp'] for log in parser.parsed_logs]
    assert timestamps == sorted(timestamps), "Timestamps should be in chronological order"
    
    print("✓ Timestamp interpolation works correctly")

def test_edge_case_timestamps():
    """Test timestamp edge cases"""
    print("\n=== Test 4: Timestamp Edge Cases ===")
    parser = create_test_parser()
    
    edge_case_logs = [
        # No timestamps at all
        '{"@level":"info","@message":"No timestamp 1"}',
        '{"@level":"debug","@message":"No timestamp 2"}',
        '{"@level":"error","@message":"No timestamp 3"}',
    ]
    
    for i, line in enumerate(edge_case_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    parser.interpolate_timestamps()
    
    # All should have fallback timestamps
    for log in parser.parsed_logs:
        assert log['timestamp'] is not None
        # Should be parseable as ISO format
        datetime.fromisoformat(log['timestamp'].replace('Z', '+00:00'))
    
    print("✓ Edge case timestamps handled")

def test_log_level_prediction():
    """Test comprehensive log level prediction"""
    print("\n=== Test 5: Log Level Prediction ===")
    parser = create_test_parser()
    
    prediction_test_logs = [
        # Explicit error patterns
        ('{"@message":"ERROR: Failed to deploy resource"}', 'error'),
        ('{"@message":"fatal error: segmentation fault"}', 'error'),
        ('{"@message":"panic: runtime error"}', 'error'),
        ('{"@message":"unauthorized access denied"}', 'error'),
        
        # Warning patterns  
        ('{"@message":"WARNING: deprecated feature used"}', 'warn'),
        ('{"@message":"this will be removed in future version"}', 'warn'),
        ('{"@message":"experimental feature enabled"}', 'warn'),
        
        # Info patterns
        ('{"@message":"Terraform v1.5.0 initialized"}', 'info'),
        ('{"@message":"Apply complete! Resources: 1 added"}', 'info'),
        ('{"@message":"Plan: 2 to add, 1 to change"}', 'info'),
        
        # Debug patterns
        ('{"@message":"backend configuration loaded"}', 'debug'),
        ('{"@message":"/path/to/file.go:123: processing"}', 'debug'),
        ('{"@message":"[DEBUG] plugin started"}', 'debug'),
        
        # Trace patterns
        ('{"@message":"acquiring state lock"}', 'trace'),
        ('{"@message":"stdout is a terminal"}', 'trace'),
        ('{"@message":"grpc connection established"}', 'trace'),
        
        # Ambiguous cases that need context
        ('{"@message":"starting operation"}', 'info'),  # Could be info or debug
        ('{"@message":"processing complete"}', 'info'),  # Could be info or debug
    ]
    
    # First, create context with known levels
    context_logs = [
        '{"@level":"info","@message":"Context start","@timestamp":"2025-09-09T11:05:01.000000+03:00"}',
        '{"@level":"debug","@message":"Context debug","@timestamp":"2025-09-09T11:05:02.000000+03:00"}',
    ]
    
    for i, line in enumerate(context_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    # Now test prediction cases
    correct_predictions = 0
    total_predictions = len(prediction_test_logs)
    
    for i, (log_line, expected_level) in enumerate(prediction_test_logs):
        parsed = parser.parse_log_line(log_line)
        if parsed:
            parsed['index'] = len(parser.parsed_logs)  # Continue index sequence
            parser.parsed_logs.append(parsed)
            
            # Predict level
            predicted = parser.predict_log_level(parsed)
            
            if predicted == expected_level:
                correct_predictions += 1
                print(f"  ✓ '{parsed['message'][:50]}...' -> {predicted}")
            else:
                print(f"  ✗ '{parsed['message'][:50]}...' -> {predicted} (expected {expected_level})")
    
    accuracy = correct_predictions / total_predictions
    print(f"Prediction accuracy: {accuracy:.1%} ({correct_predictions}/{total_predictions})")
    assert accuracy >= 0.7, f"Prediction accuracy too low: {accuracy:.1%}"
    
    print("✓ Log level prediction works reasonably")

def test_module_context_prediction():
    """Test log level prediction based on module context"""
    print("\n=== Test 6: Module Context Prediction ===")
    parser = create_test_parser()
    
    module_test_cases = [
        # Provider operations (usually debug)
        ('{"@message":"provider.aws: configuring..."}', 'debug'),
        ('{"@message":"initializing provider registry..."}', 'debug'),
        
        # Resource operations (usually info)  
        ('{"@message":"aws_instance.web: creating..."}', 'info'),
        ('{"@message":"resource.kubernetes_pod.test: updating..."}', 'info'),
        
        # Data source operations (usually debug)
        ('{"@message":"data.aws_ami.ubuntu: reading..."}', 'debug'),
        ('{"@message":"data source aws_vpc.default..."}', 'debug'),
        
        # Module operations (usually info)
        ('{"@message":"module.network: applying..."}', 'info'),
        ('{"@message":"calling module.vpc..."}', 'info'),
    ]
    
    correct = 0
    for log_line, expected in module_test_cases:
        parsed = parser.parse_log_line(log_line)
        if parsed:
            predicted = parser._analyze_module_context(parsed['message'])
            if predicted == expected:
                correct += 1
                print(f"  ✓ {parsed['message'][:40]}... -> {predicted}")
            else:
                print(f"  ✗ {parsed['message'][:40]}... -> {predicted} (expected {expected})")
    
    accuracy = correct / len(module_test_cases)
    print(f"Module context accuracy: {accuracy:.1%}")
    assert accuracy >= 0.7, "Module context prediction should be reliable"
    
    print("✓ Module context prediction works well")

def test_consecutive_missing_values():
    """Test handling of consecutive logs with missing values"""
    print("\n=== Test 7: Consecutive Missing Values ===")
    parser = create_test_parser()
    
    consecutive_missing_logs = [
        '{"@message":"Missing both 1"}',
        '{"@message":"Missing both 2"}', 
        '{"@message":"Missing both 3"}',
        '{"@message":"Missing both 4"}',
        '{"@message":"Missing both 5"}',
        '{"@level":"info","@message":"Anchor","@timestamp":"2025-09-09T11:05:10.000000+03:00"}',
        '{"@message":"Missing both 6"}',
        '{"@message":"Missing both 7"}',
    ]
    
    for i, line in enumerate(consecutive_missing_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    # Both interpolations should handle this case
    parser.interpolate_log_levels()
    parser.interpolate_timestamps()
    
    # Check all logs have values
    for i, log in enumerate(parser.parsed_logs):
        assert log['log_level'] is not None, f"Log {i} missing level"
        assert log['timestamp'] is not None, f"Log {i} missing timestamp"
        print(f"  {i}: {log['log_level']} - {log['timestamp']} - {log['message']}")
    
    print("✓ Consecutive missing values handled")

def test_realistic_terraform_sequence():
    """Test with a realistic Terraform log sequence"""
    print("\n=== Test 8: Realistic Terraform Sequence ===")
    parser = create_test_parser()
    
    realistic_logs = [
        '{"@level":"info","@message":"Terraform v1.5.0","@timestamp":"2025-09-09T11:05:01.000000+03:00"}',
        '{"@level":"info","@message":"Initializing provider plugins...","@timestamp":"2025-09-09T11:05:02.000000+03:00"}',
        '{"@message":"- Finding latest version of hashicorp/aws..."}',  # Missing level
        '{"@message":"- Installing hashicorp/aws v4.0.0..."}',  # Missing level
        '{"@level":"info","@message":"Terraform has been successfully initialized!","@timestamp":"2025-09-09T11:05:05.000000+03:00"}',
        '{"@level":"info","@message":"Planning...","@timestamp":"2025-09-09T11:05:06.000000+03:00"}',
        '{"@message":"aws_instance.web: Refreshing state..."}',  # Missing level
        '{"@level":"info","@message":"Plan: 1 to add, 0 to change, 0 to destroy.","@timestamp":"2025-09-09T11:05:08.000000+03:00"}',
        '{"@level":"info","@message":"Applying...","@timestamp":"2025-09-09T11:05:09.000000+03:00"}',
        '{"@message":"aws_instance.web: Creating..."}',  # Missing level
        '{"@level":"error","@message":"Error: Instance creation failed","@timestamp":"2025-09-09T11:05:10.000000+03:00"}',
        '{"@message":"  on main.tf line 10:"}',  # Missing level
        '{"@message":"  10: resource \\"aws_instance\\" \\"web\\" {"}',  # Missing level
    ]
    
    for i, line in enumerate(realistic_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    parser.interpolate_log_levels()
    parser.interpolate_timestamps()
    
    print("Realistic sequence results:")
    for log in parser.parsed_logs:
        print(f"  {log['log_level']:6} {log['timestamp'][11:19]} - {log['message'][:60]}...")
    
    # Verify the sequence makes sense
    levels = [log['log_level'] for log in parser.parsed_logs]
    assert 'error' in levels, "Should have detected error"
    assert levels.count('info') >= 4, "Should have multiple info logs"
    
    print("✓ Realistic sequence handled correctly")

def test_performance_large_file():
    """Test performance with a large number of logs"""
    print("\n=== Test 9: Performance with Large Files ===")
    parser = create_test_parser()
    
    # Generate a large test file
    large_logs = []
    base_time = datetime(2025, 9, 9, 11, 5, 0)
    
    for i in range(1000):  # 1000 logs
        log_time = base_time + timedelta(seconds=i)
        # Every 10th log is missing level, every 20th is missing timestamp
        level = None if i % 10 == 0 else "info"
        timestamp = None if i % 20 == 0 else log_time.isoformat()
        
        log = {
            "@level": level,
            "@message": f"Log entry {i:04d} - processing configuration",
            "@timestamp": timestamp
        }
        large_logs.append(json.dumps(log))
    
    import time
    start_time = time.time()
    
    # Parse all logs
    for i, line in enumerate(large_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
    
    # Interpolate
    parser.interpolate_log_levels()
    parser.interpolate_timestamps()
    
    end_time = time.time()
    processing_time = end_time - start_time
    
    print(f"Processed {len(parser.parsed_logs)} logs in {processing_time:.2f} seconds")
    print(f"Rate: {len(parser.parsed_logs)/processing_time:.1f} logs/second")
    
    # Verify all logs have values
    missing_levels = sum(1 for log in parser.parsed_logs if not log['log_level'])
    missing_timestamps = sum(1 for log in parser.parsed_logs if not log['timestamp'])
    
    assert missing_levels == 0, f"{missing_levels} logs missing levels"
    assert missing_timestamps == 0, f"{missing_timestamps} logs missing timestamps"
    
    print("✓ Large file processing successful")

def test_error_recovery():
    """Test parser recovery after errors"""
    print("\n=== Test 10: Error Recovery ===")
    parser = create_test_parser()
    
    mixed_logs = [
        '{"@level":"info","@message":"Good log 1","@timestamp":"2025-09-09T11:05:01.000000+03:00"}',
        'bad json here',  # Malformed
        '{"@level":"debug","@message":"Good log 2","@timestamp":"2025-09-09T11:05:02.000000+03:00"}',
        '{"invalid": "json",}',  # Malformed
        '{"@message":"Missing values"}',  # Valid but missing fields
        '{"@level":"error","@message":"Good log 3","@timestamp":"2025-09-09T11:05:03.000000+03:00"}',
    ]
    
    good_count = 0
    for i, line in enumerate(mixed_logs):
        parsed = parser.parse_log_line(line)
        if parsed:
            parsed['index'] = i
            parser.parsed_logs.append(parsed)
            good_count += 1
    
    # Should process good logs despite bad ones
    assert good_count == 4, f"Should have parsed 4 good logs, got {good_count}"
    
    # Interpolation should work on the good ones
    parser.interpolate_log_levels()
    parser.interpolate_timestamps()
    
    for log in parser.parsed_logs:
        assert log['log_level'] is not None
        assert log['timestamp'] is not None
    
    print("✓ Error recovery works correctly")

def run_all_tests():
    """Run all test cases"""
    print("Running Comprehensive Terraform Parser Tests")
    print("=" * 60)
    
    tests = [
        test_basic_parsing,
        test_malformed_json,
        test_missing_timestamp_interpolation,
        test_edge_case_timestamps,
        test_log_level_prediction,
        test_module_context_prediction,
        test_consecutive_missing_values,
        test_realistic_terraform_sequence,
        test_performance_large_file,
        test_error_recovery,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            failed += 1
            print(f"❌ Test failed: {test.__name__}")
            print(f"   Error: {e}")
            import traceback
            traceback.print_exc()
    
    print("\n" + "=" * 60)
    print(f"Test Results: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("🎉 All tests passed!")
    else:
        print(f"❌ {failed} tests failed")
        sys.exit(1)

if __name__ == "__main__":
    # Make sure we can import the parser
    import re  # Import here since we use it in create_test_parser
    
    run_all_tests()