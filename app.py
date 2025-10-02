from dotenv import load_dotenv
load_dotenv()

from flask import Flask, jsonify, request
from flask_socketio import SocketIO, emit
import redis
import json
import os
from flasgger import Swagger
from datetime import datetime

# Initialize Flask app and SocketIO
app = Flask(__name__)
# Secret key for session management. In production, use a secure, environment-specific key.
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'a_secure_development_secret_key')
swagger = Swagger(app)
socketio = SocketIO(app, cors_allowed_origins="*")

# Redis configuration
# Reads connection details from environment variables or uses sensible defaults.
REDIS_HOST = os.environ.get('REDIS_HOST', 'localhost')
REDIS_PORT = int(os.environ.get('REDIS_PORT', 6379))

# Establish a connection to the Redis server.
db = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

# --- Constants ---
LOGS_PER_PAGE = 150

# --- Helper Functions ---

def get_log_keys_from_redis():
    """Retrieve a sorted list of log keys from the Redis timeline."""
    return db.zrange('terraform:logs:timeline', 0, -1)

def format_log_for_frontend(log_data):
    """Format a raw log entry from Redis into the desired structure for the frontend."""
    return {
        'Level': log_data.get('log_level', 'N/A'),
        'Timestamp': log_data.get('timestamp', 'N/A'),
        'body': json.loads(log_data.get('body', '{}'))
    }

def filter_and_paginate_logs(logs, page, log_level_filter, search_term, date_str):
    """Filters and paginates a list of logs based on optional criteria."""
    filtered_logs = []
    for log in logs:
        # Level filtering (optional)
        if log_level_filter and log['Level'].lower() != log_level_filter.lower():
            continue

        # Search term filtering (optional)
        if search_term and search_term.lower() not in json.dumps(log['body']).lower():
            continue

        # Date filtering (optional)
        if date_str:
            try:
                # Compare only the date part of the timestamp
                filter_date = datetime.fromisoformat(date_str).date()
                log_date = datetime.fromisoformat(log['Timestamp']).date()
                if log_date != filter_date:
                    continue
            except (ValueError, TypeError):
                # Ignore log if its timestamp is invalid or date_str is malformed
                continue

        filtered_logs.append(log)

    # Paginate the filtered logs
    total_logs = len(filtered_logs)
    total_pages = (total_logs + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE
    
    start_index = (page - 1) * LOGS_PER_PAGE
    end_index = start_index + LOGS_PER_PAGE

    paginated_logs = filtered_logs[start_index:end_index]
    
    return {
        'logs': paginated_logs,
        'page': page,
        'total_pages': total_pages
    }

# --- Flask Routes ---
@app.route('/logs', methods=['GET'])
def get_logs():
    """
    Get paginated and filtered logs.
    ---
    parameters:
      - name: page
        in: query
        type: integer
        default: 1
      - name: log_level
        in: query
        type: string
      - name: search_term
        in: query
        type: string
      - name: date
        in: query
        type: string
        format: date
        description: "Filter by date (YYYY-MM-DD)."
    responses:
      200:
        description: A paginated list of logs.
    """
    page = request.args.get('page', 1, type=int)
    log_level = request.args.get('log_level')
    search_term = request.args.get('search_term')
    date = request.args.get('date')

    log_keys = get_log_keys_from_redis()
    pipeline = db.pipeline()
    for key in log_keys:
        pipeline.hgetall(key)
    raw_logs = pipeline.execute()
    
    all_logs = [format_log_for_frontend(log) for log in raw_logs if log]
    
    result = filter_and_paginate_logs(all_logs, page, log_level, search_term, date)
    
    return jsonify(result)

# --- SocketIO Event Handlers ---

@socketio.on('connect')
def handle_connect():
    """Handle a new client connection."""
    try:
        log_keys = get_log_keys_from_redis()
        total_logs = len(log_keys)
        total_pages = (total_logs + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE
        emit('pagination_info', {'total_pages': total_pages, 'total_logs': total_logs})
        send_log_page(1, log_keys)
        print(f"Client connected. Total pages: {total_pages}")
    except Exception as e:
        print(f"Error on connect: {e}")
        emit('server_error', {'message': 'Could not connect to the log database.'})

@socketio.on('request_page')
def handle_page_request(data):
    """Handle a client's request for a specific page of logs."""
    page = data.get('page', 1)
    log_keys = get_log_keys_from_redis()
    send_log_page(page, log_keys)

@socketio.on('search_logs')
def handle_search_logs(data):
    """Handle a client's request to search and filter logs."""
    page = data.get('page', 1)
    log_level = data.get('log_level')
    search_term = data.get('search_term')
    date = data.get('date')

    try:
        log_keys = get_log_keys_from_redis()
        pipeline = db.pipeline()
        for key in log_keys:
            pipeline.hgetall(key)
        raw_logs = pipeline.execute()
        
        all_logs = [format_log_for_frontend(log) for log in raw_logs if log]
        
        result = filter_and_paginate_logs(all_logs, page, log_level, search_term, date)
        
        # Emit the results back to the client
        emit('log_page', result)
        print(f"Search request completed. Found {len(result['logs'])} logs on page {page}.")
        
    except Exception as e:
        print(f"Error during log search: {e}")
        emit('server_error', {'message': 'An error occurred during the search.'})


def send_log_page(page, log_keys):
    """Fetch and send a specific page of logs to the client."""
    total_logs = len(log_keys)
    start_index = (page - 1) * LOGS_PER_PAGE
    end_index = start_index + LOGS_PER_PAGE

    if start_index >= total_logs:
        emit('log_page', {'logs': [], 'page': page, 'total_pages': (total_logs + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE})
        return

    page_keys = log_keys[start_index:end_index]
    pipeline = db.pipeline()
    for key in page_keys:
        pipeline.hgetall(key)
    raw_logs = pipeline.execute()
    
    formatted_logs = [format_log_for_frontend(log) for log in raw_logs if log]

    emit('log_page', {
        'logs': formatted_logs,
        'page': page,
        'total_pages': (total_logs + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE
    })
