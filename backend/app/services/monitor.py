
import psutil
import os
from datetime import datetime, timezone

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

EC2_CPU_USAGE = Gauge(
    "cloudpilot_ec2_cpu_utilization_percent",
    "Latest AWS EC2 CPU utilization percentage",
)

EC2_STATUS_CHECK_FAILED = Gauge(
    "cloudpilot_ec2_status_check_failed",
    "Latest AWS EC2 status check failure indicator",
)


def get_system_metrics():

    cpu_usage = psutil.cpu_percent(interval=1)

    memory = psutil.virtual_memory()

    disk = psutil.disk_usage(os.path.abspath(os.sep))

    # Update Prometheus metrics
    CPU_USAGE.set(cpu_usage)
    MEMORY_USAGE.set(memory.percent)
    DISK_USAGE.set(disk.percent)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu_usage_percent": cpu_usage,
        "memory_usage_percent": memory.percent,
        "memory_total_gb": round(
            memory.total / (1024 ** 3), 2
        ),
        "disk_usage_percent": disk.percent,
        "status": "healthy"
    }


def publish_ec2_metrics(metrics: dict) -> None:
    cpu_usage = metrics.get("aws_ec2_cpu_utilization_percent")
    status_check_failed = metrics.get("aws_ec2_status_check_failed")
    EC2_CPU_USAGE.set(
        cpu_usage if cpu_usage is not None else float("nan")
    )
    EC2_STATUS_CHECK_FAILED.set(
        status_check_failed
        if status_check_failed is not None
        else float("nan")
    )
