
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

    return incidents
