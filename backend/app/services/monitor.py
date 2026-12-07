
import psutil
from datetime import datetime

from prometheus_client import Gauge


# Prometheus Metrics
CPU_USAGE = Gauge(
    "cloudpilot_cpu_usage_percent",
    "Current CPU usage percentage"
)

MEMORY_USAGE = Gauge(
    "cloudpilot_memory_usage_percent",
    "Current RAM usage percentage"
)

DISK_USAGE = Gauge(
    "cloudpilot_disk_usage_percent",
    "Current disk usage percentage"
)


def get_system_metrics():

    cpu_usage = psutil.cpu_percent(interval=1)

    memory = psutil.virtual_memory()

    disk = psutil.disk_usage("/")

    # Update Prometheus metrics
    CPU_USAGE.set(cpu_usage)
    MEMORY_USAGE.set(memory.percent)
    DISK_USAGE.set(disk.percent)

    return {
        "timestamp": datetime.now().isoformat(),
        "cpu_usage_percent": cpu_usage,
        "memory_usage_percent": memory.percent,
        "memory_total_gb": round(
            memory.total / (1024 ** 3), 2
        ),
        "disk_usage_percent": disk.percent,
        "status": "healthy"
    }
