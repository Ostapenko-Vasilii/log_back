from parcer.terraform_parser import TerraformLogParser
import json
import os
import redis

def main():
    """
    Clears Redis, then parses a single log file and stores it in Redis.
    """
    log_file = "logs/1. plan_test-k801vip_tflog.json"

    # Connect to Redis
    try:
        redis_client = redis.Redis(decode_responses=True)
        # Ping the server to check the connection.
        redis_client.ping()
        print("--- Successfully connected to Redis ---")
    except redis.exceptions.ConnectionError as e:
        print(f"--- Could not connect to Redis: {e} ---")
        print("Please ensure Redis is running.")
        return

    # Clear the entire database
    print("--- Clearing Redis database (FLUSHDB) ---")
    redis_client.flushdb()
    print("--- Redis database cleared ---\n")

    # Create a parser instance
    parser = TerraformLogParser()

    if not os.path.exists(log_file):
        print(f"--- Log file not found: {log_file} ---\n")
        return

    print(f"--- Parsing {log_file} and storing in Redis ---")
    try:
        # Call the parse method and enable Redis storage
        stats = parser.parse_from_file(log_file, store_to_redis=True)

        if 'error' in stats and stats['error']:
            print(f"Error parsing {log_file}: {stats['error']}")
        else:
            print(f"Successfully parsed and stored {stats.get('redis_stores', 0)} log entries.")
            if stats.get('redis_failures', 0) > 0:
                print(f"Failed to store {stats.get('redis_failures', 0)} entries.")

    except Exception as e:
        print(f"An unexpected error occurred while parsing {log_file}: {e}")

    print(f"--- Finished processing {log_file} ---\n")

if __name__ == "__main__":
    main()
