"""
Test runner for TerraformLogParser tests
"""

import subprocess
import sys

def main():
    """Run the test suite"""
    print("Terraform Parser Test Suite Runner")
    print("=" * 50)
    
    try:
        # Run the test file
        result = subprocess.run([sys.executable, "parcer/test_terraform_parser.py"], 
                              capture_output=False, text=True)
        
        if result.returncode != 0:
            print("\n❌ Tests failed!")
            sys.exit(1)
        else:
            print("\n✅ All tests passed!")
            
    except FileNotFoundError:
        print("Error: test_terraform_parser.py not found")
        sys.exit(1)
    except Exception as e:
        print(f"Error running tests: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()