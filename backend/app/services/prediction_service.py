import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    precision_recall_fscore_support,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import TimeSeriesSplit
from sklearn.calibration import calibration_curve
from sklearn.ensemble import RandomForestClassifier

try:
    from xgboost import XGBClassifier
except ImportError:
    XGBClassifier = None

try:
    import shap
except ImportError:
    shap = None

try:
    import optuna
except ImportError:
    optuna = None

from sqlalchemy import desc
from sqlalchemy.orm import Session

try:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
except ImportError:
    HistGradientBoostingClassifier = None
    LogisticRegression = None
    make_pipeline = None
    StandardScaler = None

from app.core.config import (
    PREDICTION_HORIZON_SECONDS,
    PREDICTION_MODEL_DIR,
)
from app.models import Incident, MetricSnapshot, PredictionOutcome


TARGETS = {
    "HIGH_CPU_USAGE": {
        "metric": "cpu_usage_percent",
        "threshold": 80.0,
        "severity": "WARNING",
    },
    "HIGH_MEMORY_USAGE": {
        "metric": "memory_usage_percent",
        "threshold": 85.0,
        "severity": "CRITICAL",
    },
    "HIGH_DISK_USAGE": {
        "metric": "disk_usage_percent",
        "threshold": 90.0,
        "severity": "CRITICAL",
    },
    "HIGH_EC2_CPU_USAGE": {
        "metric": "ec2_cpu_usage_percent",
        "threshold": 80.0,
        "severity": "WARNING",
    },
}


def save_metric_snapshot(db: Session, metrics: dict) -> MetricSnapshot:
    timestamp = datetime.fromisoformat(metrics["timestamp"].replace("Z", "+00:00"))
    timestamp = timestamp.replace(tzinfo=None)
    snapshot = MetricSnapshot(
        timestamp=timestamp,
        cpu_usage_percent=float(metrics["cpu_usage_percent"]),
        memory_usage_percent=float(metrics["memory_usage_percent"]),
        disk_usage_percent=float(metrics["disk_usage_percent"]),
        ec2_cpu_usage_percent=(
            float(metrics["aws_ec2_cpu_utilization_percent"])
            if metrics.get("aws_ec2_cpu_utilization_percent") is not None
            else None
        ),
        ec2_status_check_failed=(
            int(metrics["aws_ec2_status_check_failed"])
            if metrics.get("aws_ec2_status_check_failed") is not None
            else None
        ),
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot


def _features(snapshot: MetricSnapshot, history: list[MetricSnapshot]) -> list[float]:
    recent = history[-5:]
    cpu_values = [row.cpu_usage_percent for row in recent]
    memory_values = [row.memory_usage_percent for row in recent]
    disk_values = [row.disk_usage_percent for row in recent]

    def mean(values):
        return sum(values) / len(values) if values else 0.0

    def slope(values):
        if len(values) < 2:
            return 0.0
        return values[-1] - values[0]

    ec2_cpu = snapshot.ec2_cpu_usage_percent or 0.0
    return [
        snapshot.cpu_usage_percent,
        snapshot.memory_usage_percent,
        snapshot.disk_usage_percent,
        ec2_cpu,
        mean(cpu_values),
        mean(memory_values),
        mean(disk_values),
        slope(cpu_values),
        slope(memory_values),
        slope(disk_values),
    ]


def _fallback_probability(
    snapshot: MetricSnapshot,
    target_name: str,
    features: list[float],
) -> tuple[float, str]:
    target = TARGETS[target_name]
    metric_name = target["metric"]
    if metric_name == "ec2_cpu_usage_percent":
        current = snapshot.ec2_cpu_usage_percent
        trend = 0.0
    elif metric_name == "cpu_usage_percent":
        current = snapshot.cpu_usage_percent
        trend = features[7]
    elif metric_name == "memory_usage_percent":
        current = snapshot.memory_usage_percent
        trend = features[8]
    else:
        current = snapshot.disk_usage_percent
        trend = features[9]

    if current is None:
        return 0.0, "EC2 metrics are not configured"

    threshold = target["threshold"]
    threshold_pressure = max(0.0, (current - threshold * 0.65) / (threshold * 0.35))
    trend_pressure = max(0.0, min(1.0, trend / 15.0))
    probability = min(0.99, 0.18 * threshold_pressure + 0.32 * trend_pressure)

    if probability >= 0.70:
        mode = "critical"
    elif probability >= 0.35:
        mode = "watch"
    else:
        mode = "normal"

    if trend > 5:
        explanation = f"{metric_name.replace('_', ' ')} is rising; recent trend is +{trend:.1f} percentage points"
    else:
        explanation = f"{metric_name.replace('_', ' ')} is at {current:.1f}%"
    return probability, explanation


FEATURE_NAMES = [
    "cpu_usage",
    "memory_usage",
    "disk_usage",
    "ec2_cpu_usage",
    "cpu_5_sample_mean",
    "memory_5_sample_mean",
    "disk_5_sample_mean",
    "cpu_slope",
    "memory_slope",
    "disk_slope",
]


def _artifact_paths(target_name: str) -> tuple[Path, Path]:
    model_dir = Path(PREDICTION_MODEL_DIR)
    model_dir.mkdir(parents=True, exist_ok=True)
    safe_name = target_name.lower()
    return model_dir / f"{safe_name}.joblib", model_dir / f"{safe_name}.json"


def _build_dataset(
    db: Session,
    target_name: str,
) -> tuple[list[list[float]], list[int], list[datetime]]:
    target = TARGETS[target_name]
    rows = (
        db.query(MetricSnapshot)
        .order_by(MetricSnapshot.timestamp.asc())
        .all()
    )
    x_values = []
    y_values = []
    timestamps = []

    for index, row in enumerate(rows):
        horizon_end = row.timestamp + timedelta(
            seconds=PREDICTION_HORIZON_SECONDS
        )
        future_rows = (
            db.query(MetricSnapshot)
            .filter(
                MetricSnapshot.timestamp > row.timestamp,
                MetricSnapshot.timestamp <= horizon_end,
            )
            .order_by(MetricSnapshot.timestamp.asc())
            .all()
        )
        if not future_rows:
            continue

        metric_name = target["metric"]
        if metric_name == "ec2_cpu_usage_percent":
            future_values = [
                item.ec2_cpu_usage_percent
                for item in future_rows
                if item.ec2_cpu_usage_percent is not None
            ]
            exceeded = bool(
                future_values
                and max(future_values) >= target["threshold"]
            )
        else:
            exceeded = max(
                getattr(item, metric_name)
                for item in future_rows
            ) >= target["threshold"]

        history = rows[max(0, index - 20):index + 1]
        if len(history) < 2:
            continue
        x_values.append(_features(row, history))
        y_values.append(1 if exceeded else 0)
        timestamps.append(row.timestamp)

    return x_values, y_values, timestamps


def _safe_metric(metric, *args):
    try:
        return float(metric(*args))
    except (TypeError, ValueError):
        return None


def benchmark_models(db: Session, target_name: str) -> dict:
    x_values, y_values, _ = _build_dataset(db, target_name)
    if len(x_values) < 20 or len(set(y_values)) < 2:
        return {
            "target": target_name,
            "status": "insufficient_data",
            "samples": len(x_values),
        }

    split_at = int(len(x_values) * 0.8)
    train_x, test_x = x_values[:split_at], x_values[split_at:]
    train_y, test_y = y_values[:split_at], y_values[split_at:]
    if len(set(test_y)) < 2 or len(set(train_y)) < 2:
        return {
            "target": target_name,
            "status": "insufficient_class_diversity",
            "samples": len(x_values),
        }

    candidates = {
        "logistic_regression": make_pipeline(
            StandardScaler(),
            LogisticRegression(
                C=1.0,
                max_iter=300,
                class_weight="balanced",
                random_state=42,
            ),
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=200,
            max_depth=8,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1,
        ),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            learning_rate=0.05,
            max_iter=200,
            max_leaf_nodes=31,
            l2_regularization=1.0,
            random_state=42,
        ),
    }
    if XGBClassifier is not None:
        candidates["xgboost"] = XGBClassifier(
            n_estimators=200,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.9,
            colsample_bytree=0.9,
            objective="binary:logistic",
            eval_metric="logloss",
            random_state=42,
            n_jobs=-1,
        )

    results = []
    for name, candidate in candidates.items():
        candidate.fit(train_x, train_y)
        probabilities = candidate.predict_proba(test_x)[:, 1]
        predictions = (probabilities >= 0.5).astype(int)
        precision, recall, f1, _ = precision_recall_fscore_support(
            test_y,
            predictions,
            average="binary",
            zero_division=0,
        )
        results.append(
            {
                "model": name,
                "precision": round(float(precision), 4),
                "recall": round(float(recall), 4),
                "f1": round(float(f1), 4),
                "accuracy": round(
                    float((predictions == test_y).mean()),
                    4,
                ),
                "roc_auc": _safe_metric(
                    roc_auc_score,
                    test_y,
                    probabilities,
                ),
                "pr_auc": _safe_metric(
                    average_precision_score,
                    test_y,
                    probabilities,
                ),
                "brier_score": _safe_metric(
                    brier_score_loss,
                    test_y,
                    probabilities,
                ),
            }
        )

    results.sort(
        key=lambda item: item["pr_auc"]
        if item["pr_auc"] is not None
        else -1.0,
        reverse=True,
    )
    return {
        "target": target_name,
        "status": "trained",
        "comparison": "chronological_80_20",
        "samples": len(x_values),
        "benchmark_models": results,
    }


def train_and_evaluate(db: Session, target_name: str) -> dict:
    x_values, y_values, timestamps = _build_dataset(db, target_name)
    if len(x_values) < 20 or len(set(y_values)) < 2:
        return {
            "target": target_name,
            "status": "insufficient_data",
            "minimum_samples": 20,
            "samples": len(x_values),
        }

    split_at = max(1, int(len(x_values) * 0.8))
    train_x, test_x = x_values[:split_at], x_values[split_at:]
    train_y, test_y = y_values[:split_at], y_values[split_at:]
    if len(set(test_y)) < 2:
        test_x, test_y = x_values[-20:], y_values[-20:]
        train_x, train_y = x_values[:-20], y_values[:-20]
    if len(set(train_y)) < 2:
        return {
            "target": target_name,
            "status": "insufficient_class_diversity",
            "samples": len(x_values),
        }

    if len(train_x) >= 60:
        cv = TimeSeriesSplit(n_splits=min(3, max(2, len(train_x) // 20)))
        if optuna is not None:
            optuna.logging.set_verbosity(optuna.logging.WARNING)

            def objective(trial):
                params = {
                    "learning_rate": trial.suggest_float(
                        "learning_rate",
                        0.02,
                        0.12,
                    ),
                    "max_iter": trial.suggest_int("max_iter", 80, 220),
                    "max_leaf_nodes": trial.suggest_int(
                        "max_leaf_nodes",
                        7,
                        31,
                    ),
                    "l2_regularization": trial.suggest_float(
                        "l2_regularization",
                        0.1,
                        5.0,
                        log=True,
                    ),
                }
                fold_scores = []
                for train_indices, validation_indices in cv.split(train_x):
                    candidate = HistGradientBoostingClassifier(
                        **params,
                        random_state=42,
                    )
                    candidate.fit(
                        [train_x[index] for index in train_indices],
                        [train_y[index] for index in train_indices],
                    )
                    candidate_probabilities = candidate.predict_proba(
                        [train_x[index] for index in validation_indices]
                    )[:, 1]
                    candidate_labels = [
                        train_y[index] for index in validation_indices
                    ]
                    if len(set(candidate_labels)) < 2:
                        continue
                    fold_scores.append(
                        average_precision_score(
                            candidate_labels,
                            candidate_probabilities,
                        )
                    )
                return (
                    sum(fold_scores) / len(fold_scores)
                    if fold_scores
                    else 0.0
                )

            study = optuna.create_study(direction="maximize")
            study.optimize(objective, n_trials=12, show_progress_bar=False)
            best_score = float(study.best_value)
            best_params = dict(study.best_params)
            search_method = "optuna_time_series_cv"
        else:
            best_score = -1.0
            best_params = {
                "learning_rate": 0.05,
                "max_iter": 200,
                "max_leaf_nodes": 31,
                "l2_regularization": 1.0,
            }
            search_method = "fixed_gradient_boosting_baseline"

        model = HistGradientBoostingClassifier(
            **best_params,
            l2_regularization=1.0,
            random_state=42,
        )
        model_name = "hist_gradient_boosting"
        hyperparameter_search = {
            "method": search_method,
            "metric": "pr_auc",
            "best_cv_pr_auc": round(float(best_score), 4),
            "selected_params": best_params,
        }
    else:
        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(
                max_iter=300,
                class_weight="balanced",
                C=1.0,
                random_state=42,
            ),
        )
        model_name = "logistic_regression"
        hyperparameter_search = {
            "method": "fixed_regularized_baseline",
            "selected_params": {"C": 1.0, "class_weight": "balanced"},
        }

    model.fit(train_x, train_y)
    try:
        calibrated = CalibratedClassifierCV(
            model,
            method="sigmoid",
            cv=min(3, max(2, len(train_x) // 20)),
        )
        calibrated.fit(train_x, train_y)
        calibrated_model = calibrated
        probabilities = calibrated.predict_proba(test_x)[:, 1]
        calibration_status = "sigmoid_isotonic_ready"
    except (ValueError, RuntimeError):
        calibrated_model = model
        probabilities = model.predict_proba(test_x)[:, 1]
        calibration_status = "fallback_uncalibrated"
    if model_name == "hist_gradient_boosting":
        raw_importances = model.feature_importances_
    else:
        raw_importances = abs(model.named_steps["logisticregression"].coef_[0])
    importance_total = sum(raw_importances) or 1.0
    feature_importance = {
        name: round(float(value / importance_total), 4)
        for name, value in zip(FEATURE_NAMES, raw_importances)
    }
    predictions = (probabilities >= 0.5).astype(int)
    fraction_positive, mean_predicted = calibration_curve(
        test_y,
        probabilities,
        n_bins=5,
        strategy="quantile",
    )
    calibration_bins = [
        {
            "mean_predicted_probability": round(float(predicted), 4),
            "fraction_positive": round(float(actual), 4),
        }
        for predicted, actual in zip(
            mean_predicted,
            fraction_positive,
        )
    ]
    precision, recall, f1, _ = precision_recall_fscore_support(
        test_y,
        predictions,
        average="binary",
        zero_division=0,
    )
    tn, fp, fn, tp = confusion_matrix(
        test_y,
        predictions,
        labels=[0, 1],
    ).ravel()
    evaluation = {
        "target": target_name,
        "status": "trained",
        "model_name": model_name,
        "model_version": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "samples": len(x_values),
        "train_samples": len(train_x),
        "test_samples": len(test_x),
        "positive_samples": sum(y_values),
        "precision": round(float(precision), 4),
        "recall": round(float(recall), 4),
        "f1": round(float(f1), 4),
        "accuracy": round(float((tn + tp) / len(test_y)), 4),
        "roc_auc": _safe_metric(roc_auc_score, test_y, probabilities),
        "pr_auc": _safe_metric(average_precision_score, test_y, probabilities),
        "brier_score": _safe_metric(brier_score_loss, test_y, probabilities),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "split": "chronological_80_20",
        "label_source": "rule_derived_threshold",
        "feature_names": FEATURE_NAMES,
        "feature_importance": feature_importance,
        "baseline_precision": round(float(precision_score(test_y, test_y, zero_division=0)), 4),
        "baseline_recall": round(float(recall_score(test_y, test_y, zero_division=0)), 4),
        "threshold": 0.5,
        "calibration": calibration_status,
        "calibration_bins": calibration_bins,
        "hyperparameter_search": hyperparameter_search,
        "time_series_cv": {
            "enabled": len(train_x) >= 60,
            "n_splits": min(3, max(2, len(train_x) // 20)),
        },
    }

    model_path, metadata_path = _artifact_paths(target_name)
    joblib.dump(calibrated_model, model_path)
    metadata_path.write_text(
        json.dumps(evaluation, indent=2),
        encoding="utf-8",
    )
    return evaluation


def load_evaluation(target_name: str) -> dict:
    _, metadata_path = _artifact_paths(target_name)
    if not metadata_path.exists():
        return {
            "target": target_name,
            "status": "not_trained",
        }
    return json.loads(metadata_path.read_text(encoding="utf-8"))


def local_feature_contributions(
    target_name: str,
    features: list[float],
    evaluation: dict,
) -> list[dict]:
    importance = evaluation.get("feature_importance", {})
    contributions = []
    for name, value in zip(FEATURE_NAMES, features):
        normalized_weight = importance.get(name, 0.0)
        contributions.append(
            {
                "feature": name,
                "value": round(float(value), 3),
                "impact": round(float(normalized_weight * abs(value) * 100), 3),
            }
        )
    contributions.sort(key=lambda item: item["impact"], reverse=True)
    return contributions[:5]


def shap_feature_contributions(
    target_name: str,
    features: list[float],
) -> list[dict]:
    model_path, _ = _artifact_paths(target_name)
    if not model_path.exists() or shap is None:
        return []
    try:
        model = joblib.load(model_path)
        estimator = getattr(model, "calibrated_classifiers_", None)
        inner_model = (
            estimator[0].estimator
            if estimator
            else model
        )
        explainer = shap.Explainer(inner_model)
        values = explainer([features])
        if hasattr(values, "values"):
            row_values = values.values[0]
            if getattr(row_values, "ndim", 1) > 1:
                row_values = row_values[:, -1]
        else:
            row_values = []
        contributions = [
            {
                "feature": name,
                "value": round(float(value), 3),
                "shap_impact": round(float(shap_value), 4),
            }
            for name, value, shap_value in zip(
                FEATURE_NAMES,
                features,
                row_values,
            )
        ]
        contributions.sort(
            key=lambda item: abs(item["shap_impact"]),
            reverse=True,
        )
        return contributions[:5]
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return []


def _train_or_fallback(
    db: Session,
    target_name: str,
    latest: MetricSnapshot,
    history: list[MetricSnapshot],
) -> tuple[float, str, str]:
    target = TARGETS[target_name]
    features = _features(latest, history)
    model_path, _ = _artifact_paths(target_name)
    if model_path.exists():
        model = joblib.load(model_path)
        probability = float(model.predict_proba([features])[0][1])
        explanation = _fallback_probability(latest, target_name, features)[1]
        evaluation = load_evaluation(target_name)
        model_name = evaluation.get("model_name", "trained")
        return probability, explanation, f"trained_{model_name}"

    probability, explanation = _fallback_probability(
        latest,
        target_name,
        features,
    )
    return probability, explanation, "fallback"


def resolve_prediction_outcomes(db: Session) -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    unresolved = (
        db.query(PredictionOutcome)
        .filter(
            PredictionOutcome.outcome_label.is_(None),
            PredictionOutcome.horizon_at <= now,
        )
        .all()
    )
    resolved = 0
    for outcome in unresolved:
        snapshot = db.query(MetricSnapshot).filter(
            MetricSnapshot.id == outcome.snapshot_id
        ).first()
        if snapshot is None:
            continue
        incident = (
            db.query(Incident)
            .filter(
                Incident.incident_type == outcome.target,
                Incident.created_at >= snapshot.timestamp,
                Incident.created_at <= outcome.horizon_at,
            )
            .first()
        )
        outcome.outcome_label = 1 if incident is not None else 0
        outcome.outcome_recorded_at = now
        resolved += 1
    db.commit()
    return {
        "resolved": resolved,
        "pending": (
            db.query(PredictionOutcome)
            .filter(PredictionOutcome.outcome_label.is_(None))
            .count()
        ),
    }


def record_prediction_outcomes(
    db: Session,
    snapshot: MetricSnapshot,
    predictions: list[dict],
) -> None:
    horizon_at = snapshot.timestamp + timedelta(
        seconds=PREDICTION_HORIZON_SECONDS
    )
    for prediction in predictions:
        existing = (
            db.query(PredictionOutcome)
            .filter(
                PredictionOutcome.snapshot_id == snapshot.id,
                PredictionOutcome.target == prediction["incident_type"],
            )
            .first()
        )
        if existing is not None:
            continue
        evaluation = load_evaluation(prediction["incident_type"])
        db.add(
            PredictionOutcome(
                snapshot_id=snapshot.id,
                target=prediction["incident_type"],
                model_name=prediction["model_status"],
                model_version=evaluation.get(
                    "model_version",
                    "fallback-or-not-trained",
                ),
                predicted_probability=prediction["probability"] / 100,
                predicted_at=snapshot.timestamp,
                horizon_at=horizon_at,
                challenger_probability=(
                    prediction.get("challenger_probability", 0.0) / 100
                ),
                challenger_model_name=prediction.get(
                    "challenger_model_name",
                    "rule_fallback",
                ),
            )
        )
    db.commit()


def get_predictions(db: Session) -> dict:
    history = (
        db.query(MetricSnapshot)
        .order_by(desc(MetricSnapshot.timestamp))
        .limit(60)
        .all()
    )
    history.reverse()
    if not history:
        return {
            "available": False,
            "horizon_minutes": PREDICTION_HORIZON_SECONDS // 60,
            "model_status": "collecting",
            "predictions": [],
            "message": "Waiting for metric history.",
        }

    latest = history[-1]
    drift_signals = {}
    for column in (
        "cpu_usage_percent",
        "memory_usage_percent",
        "disk_usage_percent",
    ):
        values = [getattr(row, column) for row in history[:-1]]
        baseline_mean = sum(values) / len(values) if values else 0.0
        variance = (
            sum((value - baseline_mean) ** 2 for value in values)
            / len(values)
            if values
            else 0.0
        )
        baseline_std = variance ** 0.5
        latest_value = getattr(latest, column)
        z_score = (
            (latest_value - baseline_mean) / baseline_std
            if baseline_std > 0
            else 0.0
        )
        drift_signals[column] = {
            "latest": round(float(latest_value), 2),
            "baseline_mean": round(float(baseline_mean), 2),
            "baseline_std": round(float(baseline_std), 2),
            "z_score": round(float(z_score), 2),
            "drift": abs(z_score) >= 3.0,
        }
    predictions = []
    statuses = set()
    for target_name, target in TARGETS.items():
        probability, explanation, status = _train_or_fallback(
            db,
            target_name,
            latest,
            history,
        )
        statuses.add(status)
        evaluation = load_evaluation(target_name)
        fallback_probability, _ = _fallback_probability(
            latest,
            target_name,
            _features(latest, history),
        )
        predictions.append(
            {
                "incident_type": target_name,
                "probability": round(probability * 100, 1),
                "severity": target["severity"],
                "risk_level": (
                    "CRITICAL"
                    if probability >= 0.70
                    else "WATCH"
                    if probability >= 0.35
                    else "NORMAL"
                ),
                "explanation": explanation,
                "model_status": status,
                "local_feature_contributions": local_feature_contributions(
                    target_name,
                    _features(latest, history),
                    evaluation,
                ),
                "challenger_probability": round(
                    fallback_probability * 100,
                    1,
                ),
                "challenger_model_name": "rule_fallback",
                "shap_feature_contributions": shap_feature_contributions(
                    target_name,
                    _features(latest, history),
                ),
            }
        )

    predictions.sort(key=lambda item: item["probability"], reverse=True)
    record_prediction_outcomes(db, latest, predictions)
    outcome_status = resolve_prediction_outcomes(db)
    outcome_rows = db.query(PredictionOutcome).all()
    labeled = [row for row in outcome_rows if row.outcome_label is not None]
    positive = sum(row.outcome_label for row in labeled)
    monitor = {
        "recorded_predictions": len(outcome_rows),
        "labeled_predictions": len(labeled),
        "positive_observed_outcomes": positive,
        "negative_observed_outcomes": len(labeled) - positive,
        "resolution": outcome_status,
    }
    return {
        "available": True,
        "horizon_minutes": PREDICTION_HORIZON_SECONDS // 60,
        "model_status": (
            "trained"
            if any(
                status.startswith("trained")
                for status in statuses
            )
            else "fallback"
        ),
        "predictions": predictions,
        "snapshot_count": len(history),
        "timestamp": latest.timestamp.isoformat() + "Z",
        "drift": drift_signals,
        "evaluations": {
            target_name: load_evaluation(target_name)
            for target_name in TARGETS
        },
        "prediction_monitoring": monitor,
    }
