import logging
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import (
    AWS_EC2_INSTANCE_ID,
    AWS_REGION,
    CLOUDWATCH_LOOKBACK_MINUTES,
)

logger = logging.getLogger(__name__)


def collect_ec2_metrics() -> dict:
    metrics = {
        "aws_ec2_cpu_utilization_percent": None,
        "aws_ec2_status_check_failed": None,
        "aws_ec2_source_status": "not_configured",
    }
    if not AWS_EC2_INSTANCE_ID or not AWS_REGION:
        return metrics

    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=CLOUDWATCH_LOOKBACK_MINUTES)
    try:
        response = boto3.client(
            "cloudwatch",
            region_name=AWS_REGION,
        ).get_metric_data(
            StartTime=start_time,
            EndTime=end_time,
            MetricDataQueries=[
                {
                    "Id": "ec2_cpu",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/EC2",
                            "MetricName": "CPUUtilization",
                            "Dimensions": [
                                {
                                    "Name": "InstanceId",
                                    "Value": AWS_EC2_INSTANCE_ID,
                                }
                            ],
                        },
                        "Period": 60,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "ec2_status_check",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/EC2",
                            "MetricName": "StatusCheckFailed",
                            "Dimensions": [
                                {
                                    "Name": "InstanceId",
                                    "Value": AWS_EC2_INSTANCE_ID,
                                }
                            ],
                        },
                        "Period": 60,
                        "Stat": "Maximum",
                    },
                    "ReturnData": True,
                },
            ],
        )
    except (BotoCoreError, ClientError) as error:
        metrics["aws_ec2_source_status"] = "unavailable"
        logger.warning(
            "CloudWatch metric collection failed (%s)",
            type(error).__name__,
        )
        return metrics

    results_by_id = {
        item["Id"]: item
        for item in response.get("MetricDataResults", [])
    }

    def latest_value(metric_id: str) -> float | None:
        result = results_by_id.get(metric_id, {})
        values = result.get("Values", [])
        timestamps = result.get("Timestamps", [])
        if not values or len(values) != len(timestamps):
            return None
        latest_index = max(
            range(len(timestamps)),
            key=timestamps.__getitem__,
        )
        return float(values[latest_index])

    metrics["aws_ec2_cpu_utilization_percent"] = latest_value("ec2_cpu")
    metrics["aws_ec2_status_check_failed"] = latest_value(
        "ec2_status_check"
    )

    available_values = [
        value
        for key, value in metrics.items()
        if key != "aws_ec2_source_status" and value is not None
    ]
    if len(available_values) == 2:
        metrics["aws_ec2_source_status"] = "available"
    elif available_values:
        metrics["aws_ec2_source_status"] = "partial"
    else:
        metrics["aws_ec2_source_status"] = "no samples"
    return metrics
