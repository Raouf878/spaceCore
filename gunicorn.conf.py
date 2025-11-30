import os

# Bind to Railway's PORT
bind = f"0.0.0.0:{os.getenv('PORT', '8080')}"

# Uvicorn workers for async support
worker_class = "uvicorn.workers.UvicornWorker"

# Number of workers
workers = int(os.getenv("WEB_CONCURRENCY", "4"))

# Timeout
timeout = 120
graceful_timeout = 30

# Keep alive
keepalive = 5

# Restart workers periodically
max_requests = 1000
max_requests_jitter = 50

# Logging
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("LOG_LEVEL", "info")

# Process name
proc_name = "crop-monitoring-api"

# Preload app
preload_app = True

# Worker tmp dir
worker_tmp_dir = "/dev/shm"
