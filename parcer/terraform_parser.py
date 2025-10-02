import json
import re
import sys
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List, Tuple
from collections import Counter, defaultdict
import redis
import logging

class TerraformLogParser:
    # Define patterns as class attributes so they're accessible without instantiation
    timestamp_pattern = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}')
    
    # Log pattern matching
    log_patterns = {
        'error': [
            r'\berror\b', r'\bfailed\b', r'\bfailure\b', r'\bfatal\b', r'\bpanic\b',
            r'\bcannot\b', r'can\'t', r'\bunable to\b', r'\binvalid\b', r'\bnot found\b',
            r'\bpermission denied\b', r'\baccess denied\b', r'\bunauthorized\b',
            r'\btimeout\b', r'\bdeadline exceeded\b', r'\bcancelled\b',
            r'\brollback\b', r'\brevert\b', r'\babort\b', r'\bcrash\b', r'\bsegmentation fault\b'
        ],
        'warn': [
            r'\bwarn\b', r'\bwarning\b', r'\bdeprecated\b', r'\bdeprecation\b',
            r'\bwill be removed\b', r'\bfuture version\b', r'\bexperimental\b',
            r'\bnot recommended\b', r'\bconsider using\b', r'\bmay cause\b',
            r'\bpotential\b', r'\bpossible issue\b', r'\bshould be\b', r'\badvised\b'
        ],
        'info': [
            r'\binfo\b', r'\bterraform version\b', r'\bgo runtime\b',
            r'\bcli args\b', r'\bstarting\b', r'\bcomplete\b', r'\bfinished\b',
            r'\bcreated\b', r'\bupdated\b', r'\bdestroyed\b', r'\bapplied\b',
            r'\bplan:\b', r'\bapply:\b', r'\bdestroy:\b', r'\binitialized\b',
            r'\bread\.\.\.\b', r'\bconfiguring\.\.\.\b', r'\binitializing\.\.\.\b',
            r'\bsuccessfully\b', r'\bcompleted\b', r'\badding\b', r'\bchanged\b'
        ],
        'debug': [
            r'\bdebug\b', r'\busing\b', r'\bchecking\b', r'\bloading\b',
            r'\bparsing\b', r'\bprocessing\b', r'\bgenerating\b',
            r'\.go:\d+',  # Go file references
            r'\/.*\.tf',  # Terraform file paths
            r'\[TRACE\]', r'\[DEBUG\]',  # Explicit level markers
            r'\bbackend\b', r'\bstate\b', r'\block\b', r'\bplugin\b',
            r'\bprovider\b', r'\bschema\b'
        ],
        'trace': [
            r'\btrace\b', r'\bstdout\b', r'\bstderr\b', r'\bstdin\b',
            r'\blocking\b', r'\bunlocking\b', r'\bacquisition\b',
            r'\bgrpc\b', r'\brpc\b', r'\bprotocol\b',
            r'\bwaiting\b', r'\bsleeping\b', r'\bretrying\b',
            r'[\w_]+\.go:\d+:\s+trace',  # Go trace patterns
            r'\bterminal\b', r'\bwidth\b', r'\bheight\b', r'\bmtls\b'
        ]
    }

    # Update module context patterns to be more flexible
    module_context_patterns = {
        'provider': r'provider[\"\\s\.]+([\w\.\/\-]+)',
        'resource': r'(\w+_\w+)\.[\w\-]+:',  # Matches resource_type.resource_name:
        'module': r'module[\"\\s\.]+([\w_]+)',
        'data': r'data[\"\\s\.]+([\w_]+)'
    }

    def __init__(self, redis_host='localhost', redis_port=6379, redis_db=0):
        self.redis_client = redis.Redis(
            host=redis_host, 
            port=redis_port, 
            db=redis_db,
            decode_responses=True
        )
        self.setup_logging()
        self.parsed_logs = []
        
        # Compile patterns for efficiency (instance-specific)
        self.compiled_patterns = {}
        for level, patterns in self.log_patterns.items():
            self.compiled_patterns[level] = [re.compile(p, re.IGNORECASE) for p in patterns]
        
        self.compiled_context_patterns = {
            k: re.compile(v, re.IGNORECASE) for k, v in self.module_context_patterns.items()
        }

    def setup_logging(self):
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s'
        )
        self.logger = logging.getLogger(__name__)
    
    def parse_log_line(self, line: str) -> Optional[Dict[str, Any]]:
        """Parse a single Terraform log line without interpolation."""
        try:
            log_data = json.loads(line.strip())
            
            log_level = log_data.get('@level')  # Don't predict yet
            timestamp = log_data.get('@timestamp')
            message = log_data.get('@message', '')
            
            body = {k: v for k, v in log_data.items() 
                   if k not in ['@level', '@message', '@timestamp']}
            
            parsed_log = {
                'log_level': log_level,
                'timestamp': timestamp,
                'message': message,
                'body': body,
                'original_line': line.strip(),
                'index': len(self.parsed_logs)  # Track position for context
            }
            
            return parsed_log
            
        except json.JSONDecodeError as e:
            self.logger.warning(f"Failed to parse JSON line: {line.strip()}. Error: {e}")
            return None
        except Exception as e:
            self.logger.error(f"Unexpected error parsing line: {line.strip()}. Error: {e}")
            return None

    def parse_from_file(self, file_path: str, store_to_redis: bool = True) -> Dict[str, Any]:
        """
        Parse Terraform logs from a file with optional Redis storage.
        """
        self.parsed_logs = []
        stats = {
            'total_lines': 0,
            'successful_parses': 0,
            'failed_parses': 0,
            'missing_timestamps': 0,
            'missing_log_levels': 0,
            'interpolated_timestamps': 0,
            'predicted_log_levels': 0,
            'redis_stores': 0,
            'redis_failures': 0,
            'file_path': file_path
        }
        
        try:
            self.logger.info(f"Starting to parse log file: {file_path}")
            
            # First pass: parse all logs
            with open(file_path, 'r', encoding='utf-8') as file:
                for i, line in enumerate(file):
                    stats['total_lines'] += 1
                    
                    parsed_log = self.parse_log_line(line)
                    if parsed_log:
                        stats['successful_parses'] += 1
                        if not parsed_log['timestamp']:
                            stats['missing_timestamps'] += 1
                        if not parsed_log['log_level']:
                            stats['missing_log_levels'] += 1
                        parsed_log['index'] = i
                        self.parsed_logs.append(parsed_log)
                    else:
                        stats['failed_parses'] += 1
            
            self.logger.info(f"Parsed {stats['successful_parses']} logs, {stats['failed_parses']} failed")
            
            # Second pass: interpolate missing values
            if stats['missing_log_levels'] > 0:
                self.logger.info(f"Predicting {stats['missing_log_levels']} missing log levels")
                self.interpolate_log_levels()
                stats['predicted_log_levels'] = stats['missing_log_levels']
            
            if stats['missing_timestamps'] > 0:
                self.logger.info(f"Interpolating {stats['missing_timestamps']} missing timestamps")
                self.interpolate_timestamps()
                stats['interpolated_timestamps'] = stats['missing_timestamps']
            
            # Third pass: store in Redis if requested
            if store_to_redis and self.parsed_logs:
                self.logger.info(f"Storing {len(self.parsed_logs)} logs in Redis")
                for parsed_log in self.parsed_logs:
                    if self.store_in_redis(parsed_log):
                        stats['redis_stores'] += 1
                    else:
                        stats['redis_failures'] += 1
            
            self.logger.info("File parsing completed successfully")
            
            # Return both stats and the parsed logs for further processing
            stats['parsed_logs'] = self.parsed_logs
            return stats
            
        except FileNotFoundError:
            error_msg = f"Log file not found: {file_path}"
            self.logger.error(error_msg)
            stats['error'] = error_msg
            return stats
        except PermissionError:
            error_msg = f"Permission denied reading file: {file_path}"
            self.logger.error(error_msg)
            stats['error'] = error_msg
            return stats
        except UnicodeDecodeError as e:
            error_msg = f"Encoding error in file {file_path}: {e}"
            self.logger.error(error_msg)
            stats['error'] = error_msg
            return stats
        except Exception as e:
            error_msg = f"Unexpected error reading file {file_path}: {e}"
            self.logger.error(error_msg)
            stats['error'] = error_msg
            return stats

    def parse_multiple_files(self, file_paths: List[str], store_to_redis: bool = True) -> Dict[str, Any]:
        """
        Parse multiple Terraform log files in sequence.
        """
        all_parsed_logs = []
        combined_stats = {
            'total_files': len(file_paths),
            'processed_files': 0,
            'failed_files': 0,
            'total_lines': 0,
            'total_successful_parses': 0,
            'total_failed_parses': 0,
            'file_results': []
        }
        
        for file_path in file_paths:
            self.logger.info(f"Processing file: {file_path}")
            
            # Parse individual file
            file_result = self.parse_from_file(file_path, store_to_redis)
            
            # Update combined statistics
            combined_stats['total_lines'] += file_result.get('total_lines', 0)
            combined_stats['total_successful_parses'] += file_result.get('successful_parses', 0)
            combined_stats['total_failed_parses'] += file_result.get('failed_parses', 0)
            
            if 'error' in file_result:
                combined_stats['failed_files'] += 1
            else:
                combined_stats['processed_files'] += 1
                
            # Collect all parsed logs
            if 'parsed_logs' in file_result:
                all_parsed_logs.extend(file_result['parsed_logs'])
            
            combined_stats['file_results'].append({
                'file_path': file_path,
                'stats': file_result
            })
        
        combined_stats['total_parsed_logs'] = len(all_parsed_logs)
        combined_stats['parsed_logs'] = all_parsed_logs
        
        self.logger.info(
            f"Batch processing complete: {combined_stats['processed_files']}/"
            f"{combined_stats['total_files']} files processed successfully"
        )
        
        return combined_stats

    
    def predict_log_level(self, log_entry: Dict[str, Any]) -> str:
        """
        Predict log level using multiple heuristics:
        1. Context from neighboring logs
        2. Message content patterns
        3. Module/operation context
        4. Statistical analysis of similar messages
        """
        message = log_entry['message']
        index = log_entry['index']
        
        # Heuristic 1: Check for explicit level markers in message
        explicit_level = self._detect_explicit_level(message)
        if explicit_level:
            return explicit_level
        
        # Heuristic 2: Analyze message content with patterns
        content_based = self._analyze_message_content(message)
        
        # Heuristic 3: Use context from neighboring logs
        context_based = self._analyze_log_context(index)
        
        # Heuristic 4: Module/operation specific patterns
        module_based = self._analyze_module_context(message)
        
        # Combine predictions with weights
        predictions = []
        weights = []
        
        if content_based:
            predictions.append(content_based)
            weights.append(0.4)  # Content is fairly important
        
        if context_based:
            predictions.append(context_based)
            weights.append(0.3)  # Context is important
        
        if module_based:
            predictions.append(module_based)
            weights.append(0.2)  # Module context is somewhat important
        
        if explicit_level:
            predictions.append(explicit_level)
            weights.append(0.1)  # Explicit markers are rare but reliable
        
        # If we have predictions, use weighted voting
        if predictions:
            return self._weighted_vote(predictions, weights)
        
        # Final fallback: statistical analysis of similar messages
        return self._statistical_fallback(message)
    
    def _detect_explicit_level(self, message: str) -> Optional[str]:
        """Detect explicit log level markers in message."""
        level_indicators = {
            'error': [r'\[ERROR\]', r'\[ERR\]', r'level=error'],
            'warn': [r'\[WARN\]', r'\[WARNING\]', r'level=warn'],
            'info': [r'\[INFO\]', r'level=info'],
            'debug': [r'\[DEBUG\]', r'level=debug'],
            'trace': [r'\[TRACE\]', r'level=trace']
        }
        
        for level, patterns in level_indicators.items():
            for pattern in patterns:
                if re.search(pattern, message, re.IGNORECASE):
                    return level
        return None
    
    def _analyze_message_content(self, message: str) -> Optional[str]:
        """
        Analyze message content using multiple pattern matching strategies.
        Returns the level with the highest confidence score.
        """
        scores = defaultdict(float)
        message_lower = message.lower()
        
        # Strategy 1: Pattern matching with compiled regex
        for level, patterns in self.compiled_patterns.items():
            for pattern in patterns:
                if pattern.search(message_lower):
                    # Different weights for different pattern types
                    if level == 'error':
                        scores[level] += 0.3  # Errors are high priority
                    elif level == 'warn':
                        scores[level] += 0.25
                    else:
                        scores[level] += 0.2
        
        # Strategy 2: Structural analysis with higher weights for clear indicators
        if re.search(r'\berror:\b', message_lower) or re.search(r'\berror\b', message_lower):
            scores['error'] += 0.8
        if re.search(r'\bwarn:\b', message_lower) or re.search(r'\bwarning:\b', message_lower):
            scores['warn'] += 0.7
        
        # Strategy 3: Message length and complexity
        words = message.split()
        if len(message) > 150 and any(word in message_lower for word in ['failed', 'error', 'panic']):
            scores['error'] += 0.4
        elif len(message) < 30 and any(word in message_lower for word in ['using', 'checking', 'loading']):
            scores['debug'] += 0.3
        
        # Strategy 4: Stack trace or file reference patterns
        if re.search(r'\.go:\d+', message) or re.search(r'\.tf:\d+', message):
            if any(word in message_lower for word in ['error', 'failed', 'panic']):
                scores['error'] += 0.5
            else:
                scores['debug'] += 0.4
        
        # Strategy 5: Terraform-specific operation patterns
        if any(op in message_lower for op in ['applying configuration', 'plan complete', 'apply complete']):
            scores['info'] += 0.6
        if any(op in message_lower for op in ['refreshing state', 'reading state', 'backend configuration']):
            scores['debug'] += 0.5
        
        # Return level with highest score if above threshold
        if scores:
            best_level = max(scores.items(), key=lambda x: x[1])
            if best_level[1] > 0.2:  # Lower confidence threshold
                return best_level[0]
        
        return None
    
    def _analyze_log_context(self, current_index: int) -> Optional[str]:
        """
        Analyze neighboring logs to predict level based on context.
        Looks at logs before and after the current position.
        """
        if not self.parsed_logs:
            return None
        
        # Look at nearby logs (5 before, 2 after)
        context_logs = []
        window_before = 5
        window_after = 2
        
        start = max(0, current_index - window_before)
        end = min(len(self.parsed_logs), current_index + window_after + 1)
        
        for i in range(start, end):
            if i != current_index and self.parsed_logs[i]['log_level']:
                context_logs.append(self.parsed_logs[i]['log_level'])
        
        if not context_logs:
            return None
        
        # Use most common level in context, but weight recent logs higher
        counter = Counter(context_logs)
        
        # Apply temporal weighting (more recent = higher weight)
        weights = {}
        for i in range(start, end):
            if i != current_index and self.parsed_logs[i]['log_level']:
                level = self.parsed_logs[i]['log_level']
                # Weight decreases with distance from current index
                distance = abs(i - current_index)
                weight = 1.0 / (distance + 1)
                weights[level] = weights.get(level, 0) + weight
        
        # Return level with highest weighted frequency
        if weights:
            return max(weights.items(), key=lambda x: x[1])[0]
        
        return counter.most_common(1)[0][0]
    
    def _analyze_module_context(self, message: str) -> Optional[str]:
        """
        Predict level based on which module/operation is being performed.
        Different modules have different typical log level patterns.
        """
        # Detect module/operation type with improved patterns
        module_type = 'info'
        for context_type, pattern in self.compiled_context_patterns.items():
            if pattern.search(message):
                module_type = context_type
                break
        
        # Also check for common resource patterns
        if not module_type and re.search(r'(\w+_\w+)\.\w+:', message):
            module_type = 'resource'
        
        # Default level expectations by module/operation
        module_level_expectations = {
            'provider': 'debug',  # Provider operations are often debug
            'resource': 'info',   # Resource changes are typically info
            'data': 'debug',      # Data source reads are often debug
            'module': 'info'      # Module operations are typically info
        }
        
        # Special cases based on message content with improved matching
        message_lower = message.lower()
        if any(word in message_lower for word in ['initializing', 'configuring', 'loading']):
            return 'debug'
        elif any(word in message_lower for word in ['applying', 'creating', 'updating', 'destroying']):
            return 'info'
        elif any(word in message_lower for word in ['planning', 'refreshing', 'validating']):
            return 'debug'
        elif any(word in message_lower for word in ['complete', 'finished', 'successfully']):
            return 'info'
        
        return module_level_expectations.get(module_type)
    
    def _weighted_vote(self, predictions: List[str], weights: List[float]) -> str:
        """Combine multiple predictions using weighted voting."""
        scores = defaultdict(float)
        for pred, weight in zip(predictions, weights):
            scores[pred] += weight
        
        # Return prediction with highest score
        return max(scores.items(), key=lambda x: x[1])[0]
    
    def _statistical_fallback(self, message: str) -> str:
        """
        Final fallback using statistical analysis of similar messages.
        """
        message_lower = message.lower()
        
        # Improved rule-based fallback with better patterns
        if any(op in message_lower for op in ['terraform init', 'terraform apply', 'terraform plan', 'terraform destroy']):
            return 'info'
        elif any(op in message_lower for op in ['backend', 'state', 'lock', 'provider', 'plugin']):
            return 'debug'
        elif any(op in message_lower for op in ['resource', 'data source', 'module']):
            return 'info'
        elif any(word in message_lower for word in ['error', 'failed', 'panic']):
            return 'error'
        elif any(word in message_lower for word in ['warn', 'warning', 'deprecated']):
            return 'warn'
        
        # Default based on message characteristics
        words = message.split()
        if len(message) < 40:
            return 'debug'  # Short messages are often debug
        elif ':' in message and len(message.split(':')) > 2:
            return 'info'   # Structured messages are often info
        elif len(words) > 8:
            return 'info'   # Longer messages are often info
        
        return 'info'  # Final default
    
    def interpolate_log_levels(self) -> None:
        """Predict missing log levels using multiple heuristics."""
        for i, log in enumerate(self.parsed_logs):
            if not log['log_level']:
                predicted_level = self.predict_log_level(log)
                log['log_level'] = predicted_level
                self.logger.debug(f"Predicted level '{predicted_level}' for: {log['message'][:100]}...")
    
    def interpolate_timestamps(self) -> None:
        """Use neighboring timestamps to interpolate missing timestamps."""
        if not self.parsed_logs:
            return
        
        known_timestamps = []
        for i, log in enumerate(self.parsed_logs):
            if log['timestamp']:
                try:
                    dt = datetime.fromisoformat(log['timestamp'].replace('Z', '+00:00'))
                    known_timestamps.append((i, dt, log['timestamp']))
                except ValueError as e:
                    self.logger.warning(f"Failed to parse timestamp {log['timestamp']}: {e}")
        
        if not known_timestamps:
            self.logger.warning("No valid timestamps found in log file")
            self._fallback_timestamps()
            return
        
        for i, log in enumerate(self.parsed_logs):
            if not log['timestamp']:
                interpolated_ts = self._interpolate_timestamp(i, known_timestamps)
                if interpolated_ts:
                    log['timestamp'] = interpolated_ts
                else:
                    log['timestamp'] = self._fallback_timestamp(i)
    
    def _interpolate_timestamp(self, target_index: int, known_timestamps: List[tuple]) -> Optional[str]:
        """Interpolate timestamp using neighboring known timestamps."""
        prev_ts = None
        next_ts = None
        
        for idx, dt, original in known_timestamps:
            if idx < target_index:
                prev_ts = (idx, dt, original)
            elif idx > target_index:
                next_ts = (idx, dt, original)
                break
        
        if prev_ts and next_ts:
            prev_idx, prev_dt, _ = prev_ts
            next_idx, next_dt, _ = next_ts
            
            total_gap = next_idx - prev_idx
            time_gap = next_dt - prev_dt
            position = target_index - prev_idx
            
            if total_gap > 0 and time_gap.total_seconds() > 0:
                time_per_entry = time_gap / total_gap
                interpolated_dt = prev_dt + (time_per_entry * position)
                return interpolated_dt.isoformat()
        
        elif prev_ts:
            return self._extrapolate_forward(target_index, prev_ts, known_timestamps)
        
        elif next_ts:
            return self._extrapolate_backward(target_index, next_ts, known_timestamps)
        
        return None
    
    def _extrapolate_forward(self, target_index: int, prev_ts: tuple, known_timestamps: List[tuple]) -> str:
        """Extrapolate timestamp forward using average time between logs."""
        prev_idx, prev_dt, _ = prev_ts
        
        time_deltas = []
        for i in range(1, len(known_timestamps)):
            idx1, dt1, _ = known_timestamps[i-1]
            idx2, dt2, _ = known_timestamps[i]
            if idx2 > idx1:
                time_gap = (dt2 - dt1).total_seconds()
                index_gap = idx2 - idx1
                if index_gap > 0:
                    time_deltas.append(time_gap / index_gap)
        
        avg_time_per_entry = sum(time_deltas) / len(time_deltas) if time_deltas else 0.001
        time_diff = (target_index - prev_idx) * avg_time_per_entry
        interpolated_dt = prev_dt + timedelta(seconds=time_diff)
        return interpolated_dt.isoformat()
    
    def _extrapolate_backward(self, target_index: int, next_ts: tuple, known_timestamps: List[tuple]) -> str:
        """Extrapolate timestamp backward using average time between logs."""
        next_idx, next_dt, _ = next_ts
        
        time_deltas = []
        for i in range(1, len(known_timestamps)):
            idx1, dt1, _ = known_timestamps[i-1]
            idx2, dt2, _ = known_timestamps[i]
            if idx2 > idx1:
                time_gap = (dt2 - dt1).total_seconds()
                index_gap = idx2 - idx1
                if index_gap > 0:
                    time_deltas.append(time_gap / index_gap)
        
        avg_time_per_entry = sum(time_deltas) / len(time_deltas) if time_deltas else 0.001
        time_diff = (next_idx - target_index) * avg_time_per_entry
        interpolated_dt = next_dt - timedelta(seconds=time_diff)
        return interpolated_dt.isoformat()
    
    def _fallback_timestamps(self):
        """Fallback when no timestamps are available."""
        start_time = datetime.now().replace(microsecond=0)
        for i, log in enumerate(self.parsed_logs):
            log_time = start_time + timedelta(milliseconds=i)
            log['timestamp'] = log_time.isoformat()
    
    def _fallback_timestamp(self, index: int) -> str:
        """Fallback for single timestamp when interpolation fails."""
        base_time = datetime.now().replace(microsecond=0)
        log_time = base_time + timedelta(milliseconds=index)
        return log_time.isoformat()
    
    def extract_timestamp_from_message(self, message: str) -> Optional[str]:
        """
        Try to extract timestamp from message content using regex.
        This is a secondary heuristic for messages that might contain timestamps.
        """
        match = self.timestamp_pattern.search(message)
        if match:
            # Found something that looks like a timestamp
            # We'd need more context to parse it properly, but this is a start
            return match.group(0)
        return None
    
    def store_in_redis(self, parsed_log: Dict[str, Any]) -> bool:
        """Store parsed log in Redis."""
        try:
            # Create a unique key for each log entry
            timestamp_key = parsed_log['timestamp'].replace(':', '-').replace('+', '-')
            log_key = f"terraform:log:{timestamp_key}"
            
            # Store as Redis hash
            self.redis_client.hset(log_key, mapping={
                'log_level': parsed_log['log_level'],
                'timestamp': parsed_log['timestamp'],
                'message': parsed_log['message'],
                'body': json.dumps(parsed_log['body'])
            })
            
            # Add to sorted set for time-based queries
            timestamp_float = datetime.fromisoformat(parsed_log['timestamp'].replace('Z', '+00:00')).timestamp()
            self.redis_client.zadd('terraform:logs:timeline', {log_key: timestamp_float})
            
            # Add to level-based sets for filtering
            self.redis_client.sadd(f"terraform:logs:level:{parsed_log['log_level']}", log_key)
            
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to store log in Redis: {e}")
            return False
    
    def parse_log_file(self, file_path: str) -> Dict[str, Any]:
        """Parse an entire Terraform log file with intelligent interpolation."""
        self.parsed_logs = []
        stats = {
            'total_lines': 0,
            'successful_parses': 0,
            'failed_parses': 0,
            'missing_timestamps': 0,
            'missing_log_levels': 0,
            'interpolated_timestamps': 0,
            'predicted_log_levels': 0,
            'redis_stores': 0,
            'redis_failures': 0
        }
        
        try:
            # First pass: parse all logs
            with open(file_path, 'r', encoding='utf-8') as file:
                for i, line in enumerate(file):
                    stats['total_lines'] += 1
                    
                    parsed_log = self.parse_log_line(line)
                    if parsed_log:
                        stats['successful_parses'] += 1
                        if not parsed_log['timestamp']:
                            stats['missing_timestamps'] += 1
                        if not parsed_log['log_level']:
                            stats['missing_log_levels'] += 1
                        parsed_log['index'] = i
                        self.parsed_logs.append(parsed_log)
                    else:
                        stats['failed_parses'] += 1
            
            # Interpolate missing values
            self.interpolate_log_levels()
            self.interpolate_timestamps()
            
            stats['predicted_log_levels'] = stats['missing_log_levels']
            stats['interpolated_timestamps'] = stats['missing_timestamps']
            
            # Store in Redis
            for parsed_log in self.parsed_logs:
                if self.store_in_redis(parsed_log):
                    stats['redis_stores'] += 1
                else:
                    stats['redis_failures'] += 1
                        
        except FileNotFoundError:
            self.logger.error(f"Log file not found: {file_path}")
        except Exception as e:
            self.logger.error(f"Error reading log file: {e}")
        
        return stats
