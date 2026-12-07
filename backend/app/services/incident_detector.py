
def detect_incidents(metrics):

    incidents = []

    if metrics["cpu_usage_percent"] > 80:
        incidents.append({
            "type": "HIGH_CPU_USAGE",
            "severity": "WARNING",
            "message": "CPU usage is above 80%"
        })

    if metrics["memory_usage_percent"] > 85:
        incidents.append({
            "type": "HIGH_MEMORY_USAGE",
            "severity": "CRITICAL",
            "message": "Memory usage is above 85%"
        })

    if metrics["disk_usage_percent"] > 90:
        incidents.append({
            "type": "HIGH_DISK_USAGE",
            "severity": "CRITICAL",
            "message": "Disk usage is above 90%"
        })

    ec2_cpu = metrics.get("aws_ec2_cpu_utilization_percent")
    if ec2_cpu is not None and ec2_cpu > 80:
        incidents.append({
            "type": "HIGH_EC2_CPU_USAGE",
            "severity": "WARNING",
            "message": "AWS EC2 CPU utilization is above 80%",
        })

    if metrics.get("aws_ec2_status_check_failed") == 1:
        incidents.append({
            "type": "EC2_STATUS_CHECK_FAILED",
            "severity": "CRITICAL",
            "message": "AWS EC2 instance status checks are failing.",
        })

    return incidents
