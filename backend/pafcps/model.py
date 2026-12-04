"""Interpretable anomaly model: standardized logistic regression (feature schema v1).

Kept deliberately simple so every score can be explained as per-feature
contributions (weight x standardized value). Parameters are plain JSON so they
can be hashed, versioned, aggregated and rolled back.
"""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np

from .features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION


def artifact_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()


def fit_scaler(X: np.ndarray) -> dict:
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std[std < 1e-9] = 1.0
    return {"mean": mean.round(8).tolist(), "std": std.round(8).tolist()}


def standardize(X: np.ndarray, scaler: dict) -> np.ndarray:
    return (X - np.array(scaler["mean"])) / np.array(scaler["std"])


def predict_proba(params: dict, X: np.ndarray) -> np.ndarray:
    Z = standardize(np.asarray(X, dtype=float), params["scaler"])
    logits = Z @ np.array(params["weights"]) + params["bias"]
    return 1 / (1 + np.exp(-np.clip(logits, -30, 30)))


def contributions(params: dict, x: list[float]) -> list[tuple[str, float]]:
    z = standardize(np.asarray([x], dtype=float), params["scaler"])[0]
    c = z * np.array(params["weights"])
    return sorted(zip(FEATURE_NAMES, c.round(4).tolist()), key=lambda t: -abs(t[1]))


def train_logreg(X: np.ndarray, y: np.ndarray, scaler: dict, init: dict | None = None,
                 epochs: int = 200, lr: float = 0.1, l2: float = 1e-3) -> dict:
    """Full-batch gradient descent with class weighting (events are rare)."""
    Z = standardize(X, scaler)
    w = np.array(init["weights"], dtype=float) if init else np.zeros(Z.shape[1])
    b = float(init["bias"]) if init else 0.0
    pos = max(1, int(y.sum()))
    neg = max(1, len(y) - pos)
    sw = np.where(y == 1, len(y) / (2 * pos), len(y) / (2 * neg))
    for _ in range(epochs):
        p = 1 / (1 + np.exp(-np.clip(Z @ w + b, -30, 30)))
        g = (p - y) * sw
        w -= lr * (Z.T @ g / len(y) + l2 * w)
        b -= lr * g.mean()
    return {"weights": w.round(8).tolist(), "bias": round(b, 8), "scaler": scaler,
            "feature_names": FEATURE_NAMES, "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "threshold": 0.5}


def evaluate(params: dict, X: np.ndarray, y: np.ndarray) -> dict:
    p = predict_proba(params, X)
    yhat = (p >= params.get("threshold", 0.5)).astype(int)
    tp = int(((yhat == 1) & (y == 1)).sum())
    fp = int(((yhat == 1) & (y == 0)).sum())
    fn = int(((yhat == 0) & (y == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    # Expected calibration error over 10 bins
    bins = np.clip((p * 10).astype(int), 0, 9)
    ece = 0.0
    for k in range(10):
        m = bins == k
        if m.any():
            ece += m.mean() * abs(p[m].mean() - y[m].mean())
    hours = len(y) / 60
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
            "false_positives": fp, "false_positives_per_hour": round(fp / hours, 4) if hours else None,
            "calibration_error": round(float(ece), 4), "n": int(len(y)), "positives": int(y.sum())}


def vec(params: dict) -> np.ndarray:
    return np.array(params["weights"] + [params["bias"]], dtype=float)


def from_vec(v: np.ndarray, template: dict) -> dict:
    out = dict(template)
    out["weights"] = v[:-1].round(8).tolist()
    out["bias"] = round(float(v[-1]), 8)
    return out


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-max(-30, min(30, x))))
