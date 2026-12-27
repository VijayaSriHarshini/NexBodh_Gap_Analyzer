"""Machine Learning engine for Nexbodh.

Uses scikit-learn for:
1. RandomForestClassifier: predicts next-assessment risk tier (At Risk / Needs Focus / On Track)
   trained leak-free on historical quiz sequences (prior features -> latest score tier).
2. Ridge Regressor: forecasts next assessment score from prior history & attendance.
3. KMeans Clustering: segments students into dynamic learning profiles from cohort metrics.
4. TF-IDF + Cosine Similarity: recommends personalized engineering learning resources
   aligned with each student's exact topic-level learning gaps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import Ridge
from sklearn.metrics import f1_score, mean_absolute_error
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.preprocessing import StandardScaler

from .database import db_session

FEATURE_NAMES = [
    "avg_score",
    "recent_avg",
    "trend_slope",
    "score_std",
    "attendance_pct",
    "low_score_ratio",
    "avg_time_mins",
    "difficulty_index",
]

FEATURE_LABELS = {
    "avg_score": "Historical Mean Score",
    "recent_avg": "Recent Weighted Average",
    "trend_slope": "Score Velocity (Trend)",
    "score_std": "Consistency (Score Std Dev)",
    "attendance_pct": "Class Attendance Rate",
    "low_score_ratio": "Low-Score Frequency (<60%)",
    "avg_time_mins": "Avg Assessment Duration",
    "difficulty_index": "Avg Topic Difficulty",
}

RISK_CLASSES = ["At Risk", "Needs Focus", "On Track"]


def _score_to_tier(pct: float) -> str:
    if pct < 56.0:
        return "At Risk"
    if pct < 75.0:
        return "Needs Focus"
    return "On Track"


def _compute_slope(values: List[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x = np.arange(n, dtype=float)
    y = np.asarray(values, dtype=float)
    x_mean = x.mean()
    y_mean = y.mean()
    denom = float(np.sum((x - x_mean) ** 2))
    if denom == 0.0:
        return 0.0
    return float(np.sum((x - x_mean) * (y - y_mean)) / denom)


def _weighted_recent_avg(values: List[float]) -> float:
    if not values:
        return 0.0
    # Exponentially emphasize recent quizzes
    weights = np.array([1.25 ** i for i in range(len(values))], dtype=float)
    return float(np.average(np.asarray(values, dtype=float), weights=weights))


def _extract_feature_vector(
    scores: List[float],
    attendances: List[float],
    times: List[float],
    difficulties: List[int],
) -> List[float]:
    avg_s = float(np.mean(scores))
    rec_s = _weighted_recent_avg(scores)
    slope = _compute_slope(scores)
    std_s = float(np.std(scores)) if len(scores) > 1 else 0.0
    att = float(np.mean(attendances)) if attendances else 80.0
    low_ratio = float(sum(1 for s in scores if s < 60.0) / max(1, len(scores)))
    avg_t = float(np.mean(times)) if times else 22.0
    diff_idx = float(np.mean(difficulties)) if difficulties else 2.0
    return [avg_s, rec_s, slope, std_s, att, low_ratio, avg_t, diff_idx]


def _difficulty_label(mastery_pct: float) -> str:
    if mastery_pct < 56.0:
        return "Foundational"
    if mastery_pct < 75.0:
        return "Intermediate"
    return "Advanced"


@dataclass
class ModelBundle:
    classifier: RandomForestClassifier
    regressor: Ridge
    reg_scaler: StandardScaler
    cluster_model: KMeans
    cluster_scaler: StandardScaler
    cluster_labels: Dict[int, Dict[str, str]]
    tfidf_vectorizer: TfidfVectorizer
    resource_matrix: Any
    resource_ids: List[int]
    metrics: Dict[str, Any]
    trained_at: str


class LearnPulseML:
    """Self-contained ML service trained directly on SQLite data."""

    def __init__(self) -> None:
        self.bundle: Optional[ModelBundle] = None

    def _fetch_all_data(self) -> Tuple[List[Dict], List[Dict], List[Dict], List[Dict]]:
        with db_session() as conn:
            students = [dict(r) for r in conn.execute("SELECT * FROM students ORDER BY name").fetchall()]
            subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects ORDER BY code").fetchall()]
            quizzes = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT q.*, t.name AS topic_name, t.difficulty_level, t.key_concepts,
                           t.prerequisites, s.code AS subject_code, s.name AS subject_name,
                           s.short_name AS subject_short
                    FROM quiz_scores q
                    JOIN topics t ON q.topic_id = t.id
                    JOIN subjects s ON q.subject_id = s.id
                    ORDER BY q.taken_date ASC, q.id ASC
                    """
                ).fetchall()
            ]
            resources = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT r.*, t.name AS topic_name, t.key_concepts,
                           s.code AS subject_code, s.name AS subject_name, s.short_name AS subject_short
                    FROM resources r
                    JOIN topics t ON r.topic_id = t.id
                    JOIN subjects s ON r.subject_id = s.id
                    ORDER BY r.id
                    """
                ).fetchall()
            ]
        return students, subjects, quizzes, resources

    def train(self) -> Dict[str, Any]:
        students, _subjects, quizzes, resources = self._fetch_all_data()

        # Group quizzes by (student_id, subject_id) to create leak-free sequential training samples
        grouped: Dict[Tuple[int, int], List[Dict]] = {}
        by_student: Dict[int, List[Dict]] = {s["id"]: [] for s in students}
        for q in quizzes:
            grouped.setdefault((q["student_id"], q["subject_id"]), []).append(q)
            by_student.setdefault(q["student_id"], []).append(q)

        X_rows: List[List[float]] = []
        y_cls: List[str] = []
        y_reg: List[float] = []

        # Expanding window over each (student, subject) history:
        # prior assessments [0..k] -> target assessment [k+1]
        for (_sid, _subid), history in grouped.items():
            if len(history) < 2:
                continue
            for k in range(1, len(history)):
                prior = history[:k]
                target = history[k]
                vec = _extract_feature_vector(
                    [p["percentage"] for p in prior],
                    [p["attendance_at_quiz"] for p in prior],
                    [p["time_spent_mins"] for p in prior],
                    [p["difficulty_level"] for p in prior],
                )
                X_rows.append(vec)
                y_reg.append(float(target["percentage"]))
                y_cls.append(_score_to_tier(float(target["percentage"])))

        # Minimal safety fallback if DB was just cleared by a user
        used_synthetic_bootstrap = False
        if len(X_rows) < 20 or len(set(y_cls)) < 2:
            used_synthetic_bootstrap = True
            rng = np.random.default_rng(7)
            for _ in range(90):
                base = rng.uniform(30, 95)
                slope = rng.uniform(-3.0, 3.0)
                att = np.clip(base + rng.normal(5, 10), 45, 99)
                std = rng.uniform(2, 16)
                low_r = np.clip((65 - base) / 45.0 + rng.normal(0, 0.1), 0.0, 1.0)
                time_m = rng.uniform(14, 38)
                diff_i = rng.uniform(1.0, 3.0)
                next_score = float(np.clip(base + slope * 1.4 - (diff_i - 2) * 3.5 + rng.normal(0, 6), 15, 99))
                X_rows.append([base, base + slope * 0.6, slope, std, att, low_r, time_m, diff_i])
                y_reg.append(next_score)
                y_cls.append(_score_to_tier(next_score))

        X = np.asarray(X_rows, dtype=float)
        y_cls_arr = np.asarray(y_cls)
        y_reg_arr = np.asarray(y_reg, dtype=float)

        # 1. Train RandomForestClassifier
        clf = RandomForestClassifier(
            n_estimators=180,
            max_depth=6,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=42,
        )
        clf.fit(X, y_cls_arr)

        # Cross-validated evaluation metrics
        min_class_count = int(min(np.sum(y_cls_arr == c) for c in np.unique(y_cls_arr)))
        n_splits = max(2, min(5, min_class_count))
        cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
        cv_preds = cross_val_predict(clf, X, y_cls_arr, cv=cv)
        cv_acc = float(np.mean(cv_preds == y_cls_arr))
        cv_f1 = float(f1_score(y_cls_arr, cv_preds, average="macro", zero_division=0))

        # Feature importances
        importances = [
            {
                "feature": name,
                "label": FEATURE_LABELS[name],
                "importance": round(float(imp), 4),
            }
            for name, imp in sorted(
                zip(FEATURE_NAMES, clf.feature_importances_),
                key=lambda item: item[1],
                reverse=True,
            )
        ]

        # 2. Train Ridge Regressor for next-score forecasting
        reg_scaler = StandardScaler()
        X_scaled = reg_scaler.fit_transform(X)
        reg = Ridge(alpha=3.0)
        reg.fit(X_scaled, y_reg_arr)
        reg_preds_cv = np.zeros_like(y_reg_arr)
        for tr_idx, te_idx in cv.split(X_scaled, y_cls_arr):
            tmp = Ridge(alpha=3.0)
            tmp.fit(X_scaled[tr_idx], y_reg_arr[tr_idx])
            reg_preds_cv[te_idx] = np.clip(tmp.predict(X_scaled[te_idx]), 0.0, 100.0)
        reg_mae = float(mean_absolute_error(y_reg_arr, reg_preds_cv))

        # 3. Train K-Means clustering on student-level profiles
        cluster_features = []
        valid_student_ids = []
        for s in students:
            qs = by_student.get(s["id"], [])
            if not qs:
                continue
            scores = [q["percentage"] for q in qs]
            slope = _compute_slope(scores[-12:])
            std_s = float(np.std(scores)) if len(scores) > 1 else 0.0
            cluster_features.append([float(np.mean(scores)), slope, float(s["attendance_pct"]), std_s])
            valid_student_ids.append(s["id"])

        n_clusters = min(4, max(1, len(valid_student_ids)))
        c_scaler = StandardScaler()
        if cluster_features:
            C_scaled = c_scaler.fit_transform(np.asarray(cluster_features, dtype=float))
            kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
            kmeans.fit(C_scaled)
            centers = c_scaler.inverse_transform(kmeans.cluster_centers_)
        else:
            c_scaler.fit(np.array([[70.0, 0.0, 80.0, 10.0]]))
            kmeans = KMeans(n_clusters=1, random_state=42, n_init=10)
            kmeans.fit(c_scaler.transform(np.array([[70.0, 0.0, 80.0, 10.0]])))
            centers = np.array([[70.0, 0.0, 80.0, 10.0]])

        cluster_labels = self._label_clusters(centers)

        # 4. Fit TF-IDF Vectorizer on resource catalog
        corpus = [
            f"{r['subject_name']} {r['subject_short']} {r['topic_name']} {r['key_concepts']} {r['tags']} {r['title']} {r['summary']} {r['difficulty']}"
            for r in resources
        ]
        vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        res_matrix = vectorizer.fit_transform(corpus) if corpus else None
        res_ids = [r["id"] for r in resources]

        # Class distribution
        class_counts = {c: int(np.sum(y_cls_arr == c)) for c in RISK_CLASSES}
        trained_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        metrics = {
            "training_samples": int(len(X)),
            "used_bootstrap": used_synthetic_bootstrap,
            "cv_folds": int(n_splits),
            "classifier_name": "RandomForestClassifier (180 trees, balanced)",
            "classifier_accuracy": round(cv_acc * 100.0, 1),
            "classifier_macro_f1": round(cv_f1, 3),
            "regressor_name": "Ridge Regression (standardized features)",
            "regressor_mae": round(reg_mae, 2),
            "clustering_name": f"K-Means ({n_clusters} learning profiles)",
            "recommender_name": "TF-IDF + Cosine Similarity + Gap Urgency Blend",
            "vocabulary_size": int(len(vectorizer.vocabulary_)) if corpus else 0,
            "resource_catalog_size": int(len(resources)),
            "class_distribution": class_counts,
            "feature_importances": importances,
            "clusters": [
                {
                    "id": int(cid),
                    "label": meta["label"],
                    "description": meta["description"],
                    "color": meta["color"],
                    "avg_score": round(float(centers[cid][0]), 1),
                    "avg_trend": round(float(centers[cid][1]), 2),
                    "avg_attendance": round(float(centers[cid][2]), 1),
                }
                for cid, meta in sorted(cluster_labels.items())
            ],
            "trained_at": trained_at,
        }

        self.bundle = ModelBundle(
            classifier=clf,
            regressor=reg,
            reg_scaler=reg_scaler,
            cluster_model=kmeans,
            cluster_scaler=c_scaler,
            cluster_labels=cluster_labels,
            tfidf_vectorizer=vectorizer,
            resource_matrix=res_matrix,
            resource_ids=res_ids,
            metrics=metrics,
            trained_at=trained_at,
        )
        return metrics

    @staticmethod
    def _label_clusters(centers: np.ndarray) -> Dict[int, Dict[str, str]]:
        """Assign clear, human-readable personas to K-Means centroids."""
        labels: Dict[int, Dict[str, str]] = {}
        order_by_score = list(np.argsort(centers[:, 0]))  # low -> high avg score
        n = len(centers)

        if n == 1:
            return {0: {"label": "Cohort Baseline", "description": "Single active cohort group.", "color": "#0F5C56"}}

        used_personas = set()
        for rank, cid in enumerate(order_by_score):
            avg_s, trend, att, _std = centers[cid]
            if rank == 0 and avg_s < 64:
                persona = ("Needs Intervention", "Lower scores and declining velocity; prioritize early support.", "#C04A3A")
            elif rank == n - 1 and avg_s >= 78:
                persona = ("Fast Trackers", "Consistently strong mastery with high attendance.", "#2E7D5B")
            elif trend > 0.7 and "Rising Improvers" not in used_personas:
                persona = ("Rising Improvers", "Strong upward score momentum across recent assessments.", "#2B6CB0")
            elif avg_s >= 66 and "Steady Performers" not in used_personas:
                persona = ("Steady Performers", "Balanced grasp with targeted single-topic gaps.", "#B7791F")
            elif "Concept Builders" not in used_personas:
                persona = ("Concept Builders", "Developing foundations; responsive to guided practice.", "#5B7B8C")
            else:
                persona = (f"Group {cid + 1}", f"Average {avg_s:.0f}% with attendance {att:.0f}%.", "#5B7B8C")

            used_personas.add(persona[0])
            labels[int(cid)] = {"label": persona[0], "description": persona[1], "color": persona[2]}
        return labels

    def ensure_trained(self) -> ModelBundle:
        if self.bundle is None:
            self.train()
        assert self.bundle is not None
        return self.bundle

    def predict_profile(
        self,
        scores: List[float],
        attendances: List[float],
        times: List[float],
        difficulties: List[int],
    ) -> Dict[str, Any]:
        bundle = self.ensure_trained()
        if not scores:
            return {
                "risk_tier": "Needs Focus",
                "predicted_next_score": 65.0,
                "probabilities": {"At Risk": 0.2, "Needs Focus": 0.6, "On Track": 0.2},
                "trend_slope": 0.0,
                "confidence": 0.6,
            }

        vec = _extract_feature_vector(scores, attendances, times, difficulties)
        X_in = np.asarray([vec], dtype=float)
        probs_raw = bundle.classifier.predict_proba(X_in)[0]
        prob_map = {c: 0.0 for c in RISK_CLASSES}
        for cls_name, p in zip(bundle.classifier.classes_, probs_raw):
            prob_map[str(cls_name)] = round(float(p), 3)

        risk_tier = max(prob_map.items(), key=lambda kv: kv[1])[0]
        pred_next = float(np.clip(bundle.regressor.predict(bundle.reg_scaler.transform(X_in))[0], 10.0, 99.0))
        # Blend slightly with recent actual trend when sample size is very small
        if len(scores) >= 2:
            slope = vec[2]
            blended_next = float(np.clip(0.65 * pred_next + 0.35 * (vec[1] + slope * 0.8), 10.0, 99.0))
        else:
            slope = 0.0
            blended_next = round(0.5 * pred_next + 0.5 * vec[0], 1)

        return {
            "risk_tier": risk_tier,
            "predicted_next_score": round(blended_next, 1),
            "probabilities": prob_map,
            "trend_slope": round(slope, 2),
            "confidence": round(max(prob_map.values()), 3),
        }

    def assign_cluster(self, avg_score: float, trend_slope: float, attendance_pct: float, score_std: float) -> Dict[str, Any]:
        bundle = self.ensure_trained()
        pt = np.asarray([[avg_score, trend_slope, attendance_pct, score_std]], dtype=float)
        cid = int(bundle.cluster_model.predict(bundle.cluster_scaler.transform(pt))[0])
        meta = bundle.cluster_labels.get(cid, {"label": "Cohort Member", "description": "", "color": "#0F5C56"})
        return {"id": cid, **meta}

    def analyze_student(self, student_id: int) -> Dict[str, Any]:
        """Produce full personalized progress report & gap analysis for a single student."""
        bundle = self.ensure_trained()
        with db_session() as conn:
            student_row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
            if not student_row:
                raise ValueError(f"Student {student_id} not found")
            student = dict(student_row)

            subjects = [dict(r) for r in conn.execute("SELECT * FROM subjects ORDER BY code").fetchall()]
            topics = [dict(r) for r in conn.execute("SELECT * FROM topics ORDER BY subject_id, difficulty_level, id").fetchall()]
            quizzes = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT q.*, t.name AS topic_name, t.difficulty_level, t.prerequisites, t.key_concepts,
                           s.code AS subject_code, s.name AS subject_name, s.short_name AS subject_short
                    FROM quiz_scores q
                    JOIN topics t ON q.topic_id = t.id
                    JOIN subjects s ON q.subject_id = s.id
                    WHERE q.student_id = ?
                    ORDER BY q.taken_date ASC, q.id ASC
                    """,
                    (student_id,),
                ).fetchall()
            ]
            practice_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT ps.*, t.name AS topic_name, s.short_name AS subject_short
                    FROM practice_sessions ps
                    JOIN topics t ON ps.topic_id = t.id
                    JOIN subjects s ON ps.subject_id = s.id
                    WHERE ps.student_id = ?
                    ORDER BY ps.created_at DESC LIMIT 10
                    """,
                    (student_id,),
                ).fetchall()
            ]
            progress_map = {
                r["resource_id"]: r["status"]
                for r in conn.execute(
                    "SELECT resource_id, status FROM resource_progress WHERE student_id = ?",
                    (student_id,),
                ).fetchall()
            }

        # Subject-level breakdowns
        subj_quizzes: Dict[int, List[Dict]] = {s["id"]: [] for s in subjects}
        topic_quizzes: Dict[int, List[Dict]] = {t["id"]: [] for t in topics}
        for q in quizzes:
            subj_quizzes.setdefault(q["subject_id"], []).append(q)
            topic_quizzes.setdefault(q["topic_id"], []).append(q)

        subject_summaries = []
        subject_lookup = {s["id"]: s for s in subjects}
        for s in subjects:
            qs = subj_quizzes.get(s["id"], [])
            if not qs:
                subject_summaries.append(
                    {
                        "subject_id": s["id"],
                        "code": s["code"],
                        "short_name": s["short_name"],
                        "name": s["name"],
                        "credits": s["credits"],
                        "quiz_count": 0,
                        "avg_score": None,
                        "recent_avg": None,
                        "min_score": None,
                        "max_score": None,
                        "trend_slope": None,
                        "predicted_next_score": None,
                        "risk_tier": "Not Assessed",
                        "probabilities": {},
                        "sparkline": [],
                        "has_data": False,
                    }
                )
                continue

            scores = [q["percentage"] for q in qs]
            atts = [q["attendance_at_quiz"] for q in qs]
            times = [q["time_spent_mins"] for q in qs]
            diffs = [q["difficulty_level"] for q in qs]
            pred = self.predict_profile(scores, atts, times, diffs)
            avg_score = round(float(np.mean(scores)), 1)
            rec_avg = round(_weighted_recent_avg(scores), 1)
            subject_summaries.append(
                {
                    "subject_id": s["id"],
                    "code": s["code"],
                    "short_name": s["short_name"],
                    "name": s["name"],
                    "credits": s["credits"],
                    "quiz_count": len(qs),
                    "avg_score": avg_score,
                    "recent_avg": rec_avg,
                    "min_score": round(min(scores), 1),
                    "max_score": round(max(scores), 1),
                    "trend_slope": pred["trend_slope"] if len(qs) > 1 else None,
                    "predicted_next_score": pred["predicted_next_score"],
                    "risk_tier": pred["risk_tier"],
                    "probabilities": pred["probabilities"],
                    "sparkline": [round(x, 1) for x in scores[-8:]],
                    "has_data": True,
                }
            )

        # Topic-level gap scoring (ONLY for topics the student actually assessed!)
        topic_gaps = []
        for t in topics:
            qs = topic_quizzes.get(t["id"], [])
            if not qs:
                continue
            s = subject_lookup[t["subject_id"]]
            scores = [q["percentage"] for q in qs]
            mastery = round(_weighted_recent_avg(scores), 1)
            raw_avg = round(float(np.mean(scores)), 1)
            slope = round(_compute_slope(scores), 2) if len(scores) > 1 else 0.0
            deficit = max(0.0, student["target_score"] - mastery)
            diff_boost = (t["difficulty_level"] - 1) * 4.5
            decline_boost = max(0.0, -slope * 3.0)
            urgency = round(min(100.0, deficit * 1.65 + diff_boost + decline_boost), 1)
            status = "Critical Gap" if mastery < 56.0 else ("Needs Review" if mastery < 74.0 else "Strong")
            recommended_diff = _difficulty_label(mastery)
            from .youtube_lectures import youtube_lecture_url
            yt_url = youtube_lecture_url(t["name"], s["name"], student.get("program") or "")
            topic_gaps.append(
                {
                    "topic_id": t["id"],
                    "subject_id": s["id"],
                    "subject_code": s["code"],
                    "subject_short": s["short_name"],
                    "subject_name": s["name"],
                    "topic_name": t["name"],
                    "difficulty_level": t["difficulty_level"],
                    "prerequisites": t["prerequisites"],
                    "key_concepts": t["key_concepts"],
                    "youtube_url": yt_url,
                    "attempts": len(qs),
                    "avg_score": raw_avg,
                    "mastery_score": mastery,
                    "latest_score": round(scores[-1], 1),
                    "trend_slope": slope,
                    "urgency_score": urgency,
                    "status": status,
                    "recommended_difficulty": recommended_diff,
                    "last_assessed": qs[-1]["taken_date"],
                }
            )

        topic_gaps.sort(key=lambda x: (-x["urgency_score"], x["mastery_score"]))
        weak_topics = [g for g in topic_gaps if g["mastery_score"] < 74.0]
        strong_topics = sorted([g for g in topic_gaps if g["mastery_score"] >= 74.0], key=lambda x: -x["mastery_score"])

        # Overall metrics (truthfully null when student has 0 assessments!)
        has_assessments = len(quizzes) > 0
        subjects_assessed_count = sum(1 for s in subject_summaries if s["has_data"])
        if has_assessments:
            all_scores = [q["percentage"] for q in quizzes]
            overall_avg = round(float(np.mean(all_scores)), 1)
            overall_recent = round(_weighted_recent_avg(all_scores[-18:]), 1)
            overall_slope = round(_compute_slope([q["percentage"] for q in quizzes[-15:]]), 2) if len(quizzes) > 1 else None
            overall_std = round(float(np.std(all_scores)), 1) if len(all_scores) > 1 else 0.0
            overall_pred = self.predict_profile(
                all_scores[-18:],
                [q["attendance_at_quiz"] for q in quizzes[-18:]],
                [q["time_spent_mins"] for q in quizzes[-18:]],
                [q["difficulty_level"] for q in quizzes[-18:]],
            )
            cluster = self.assign_cluster(overall_avg, overall_slope or 0.0, float(student["attendance_pct"]), overall_std)
            target_gap = round(max(0.0, student["target_score"] - overall_avg), 1)
            predicted_next = overall_pred["predicted_next_score"]
            risk_tier = overall_pred["risk_tier"]
            risk_probs = overall_pred["probabilities"]
        else:
            overall_avg = None
            overall_recent = None
            overall_slope = None
            overall_std = None
            target_gap = None
            predicted_next = None
            risk_tier = "Not Assessed"
            risk_probs = {}
            cluster = {"id": -1, "label": "New Student", "description": "Waiting for first assessment.", "color": "#6B7880"}

        timeline = [
            {
                "date": q["taken_date"],
                "title": q["assessment_title"],
                "subject_short": q["subject_short"],
                "subject_code": q["subject_code"],
                "topic_name": q["topic_name"],
                "assessment_type": q["assessment_type"],
                "percentage": round(float(q["percentage"]), 1),
                "score": q["score"],
                "max_score": q["max_score"],
            }
            for q in quizzes
        ]

        weak_subjects = [s for s in subject_summaries if s["has_data"] and s["avg_score"] < 72.0]
        weak_subjects.sort(key=lambda s: s["avg_score"])
        ai_summary = self._compose_diagnostic_summary(
            student=student,
            assessment_count=len(quizzes),
            overall_avg=overall_avg,
            overall_slope=overall_slope,
            predicted_next=predicted_next,
            risk_tier=risk_tier,
            cluster_label=cluster["label"],
            weak_topics=weak_topics[:3],
            weak_subjects=weak_subjects[:2],
        )

        with db_session() as conn:
            check_rows = conn.execute(
                "SELECT topic_id, completed FROM study_plan_checks WHERE student_id = ?",
                (student_id,),
            ).fetchall()
            check_map = {r["topic_id"]: bool(r["completed"]) for r in check_rows}

        study_plan = []
        for idx, gap in enumerate(weak_topics[:6], start=1):
            est_mins = 45 if gap["status"] == "Critical Gap" else 30
            study_plan.append(
                {
                    "priority": idx,
                    "subject_short": gap["subject_short"],
                    "topic_id": gap["topic_id"],
                    "topic_name": gap["topic_name"],
                    "mastery_score": gap["mastery_score"],
                    "target_mastery": round(min(92.0, student["target_score"]), 0),
                    "recommended_difficulty": gap["recommended_difficulty"],
                    "estimated_mins": est_mins,
                    "youtube_url": gap.get("youtube_url", ""),
                    "completed": check_map.get(gap["topic_id"], False),
                    "action": (
                        f"Rebuild core intuition in {gap['prerequisites']} before practicing {gap['recommended_difficulty'].lower()} drills."
                        if gap["status"] == "Critical Gap"
                        else f"Review {gap['key_concepts'].split(',')[0].strip()} and complete a 5-question adaptive quiz."
                    ),
                }
            )

        recommendations = self.recommend_resources(
            student_id=student_id,
            topic_gaps=topic_gaps,
            progress_map=progress_map,
            limit=12,
        )

        student.pop("password_hash", None)
        student["is_demo"] = bool(student.get("is_demo", 0))
        student["syllabus_confirmed"] = bool(student.get("syllabus_confirmed", 0))
        student["year_of_study"] = int(student.get("year_of_study") or 2)
        student["college_name"] = student.get("college_name") or ""
        student["regulation"] = student.get("regulation") or ""

        return {
            "student": student,
            "summary": {
                "has_assessments": has_assessments,
                "subjects_assessed_count": subjects_assessed_count,
                "overall_avg": overall_avg,
                "recent_avg": overall_recent,
                "target_score": student["target_score"],
                "target_gap": target_gap,
                "total_assessments": len(quizzes),
                "practice_sessions_count": len(practice_rows),
                "trend_slope": overall_slope,
                "score_std": overall_std,
                "predicted_next_score": predicted_next,
                "risk_tier": risk_tier,
                "risk_probabilities": risk_probs,
                "cluster": cluster,
                "weak_topics_count": len(weak_topics),
                "critical_gaps_count": sum(1 for g in weak_topics if g["status"] == "Critical Gap"),
                "strong_topics_count": len(strong_topics),
                "completed_resources_count": sum(1 for v in progress_map.values() if v == "completed"),
                "bookmarked_resources_count": sum(1 for v in progress_map.values() if v == "bookmarked"),
                "study_plan_completed": sum(1 for p in study_plan if p["completed"]),
                "study_plan_total": len(study_plan),
            },
            "ai_summary": ai_summary,
            "subjects": subject_summaries,
            "weak_topics": weak_topics,
            "strong_topics": strong_topics,
            "all_topic_gaps": topic_gaps,
            "study_plan": study_plan,
            "timeline": timeline,
            "recommendations": recommendations,
            "recent_practice": practice_rows,
            "model_trained_at": bundle.trained_at,
        }

    def recommend_resources(
        self,
        student_id: int,
        topic_gaps: Optional[List[Dict[str, Any]]] = None,
        progress_map: Optional[Dict[int, str]] = None,
        limit: int = 12,
    ) -> List[Dict[str, Any]]:
        bundle = self.ensure_trained()
        with db_session() as conn:
            resources = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT r.*, t.name AS topic_name, t.key_concepts,
                           s.code AS subject_code, s.name AS subject_name, s.short_name AS subject_short
                    FROM resources r
                    JOIN topics t ON r.topic_id = t.id
                    JOIN subjects s ON r.subject_id = s.id
                    ORDER BY r.id
                    """
                ).fetchall()
            ]
            if progress_map is None:
                progress_map = {
                    r["resource_id"]: r["status"]
                    for r in conn.execute(
                        "SELECT resource_id, status FROM resource_progress WHERE student_id = ?",
                        (student_id,),
                    ).fetchall()
                }

        if not resources or bundle.resource_matrix is None:
            return []

        if topic_gaps is None:
            report = self.analyze_student(student_id)
            topic_gaps = report["all_topic_gaps"]

        has_gaps = len(topic_gaps) > 0
        gap_by_topic = {g["topic_id"]: g for g in topic_gaps}
        top_gaps = topic_gaps[:6]
        query_text = " ".join(
            f"{g['subject_name']} {g['topic_name']} {g['key_concepts']} {g['recommended_difficulty']}"
            for g in top_gaps
        ) or "foundational engineering computer science fundamentals"

        q_vec = bundle.tfidf_vectorizer.transform([query_text])
        sims = cosine_similarity(q_vec, bundle.resource_matrix)[0]
        sim_by_id = {rid: float(sim) for rid, sim in zip(bundle.resource_ids, sims)}

        ranked = []
        for r in resources:
            tfidf_score = sim_by_id.get(r["id"], 0.0)
            gap = gap_by_topic.get(r["topic_id"])
            if not has_gaps:
                # Brand-new user: surface clean Foundational starter guides with zero fake gap score
                is_found = r["difficulty"] == "Foundational"
                match_score_val = None
                reason = "Recommended starter guide while you complete your first diagnostic"
                urgency_val = 0.0
                mastery_val = None
                gap_status = "Starter Guide"
                sort_key = (0 if is_found else 1, r["duration_mins"])
            elif gap:
                urgency_norm = gap["urgency_score"] / 100.0
                diff_match = 1.0 if r["difficulty"] == gap["recommended_difficulty"] else 0.55
                raw_match = (0.50 * urgency_norm) + (0.30 * min(1.0, tfidf_score * 2.2)) + (0.20 * diff_match)
                match_score_val = round(min(99.0, max(12.0, raw_match * 100.0)), 0)
                reason = (
                    f"Targets {gap['topic_name']} ({gap['mastery_score']}% mastery, {gap['status']})"
                    if gap["mastery_score"] < 74.0
                    else f"Reinforces {gap['topic_name']} ({gap['mastery_score']}% mastery)"
                )
                urgency_val = gap["urgency_score"]
                mastery_val = gap["mastery_score"]
                gap_status = gap["status"]
                sort_key = (-match_score_val, -urgency_val, r["duration_mins"])
            else:
                raw_match = 0.25 * min(1.0, tfidf_score * 2.2)
                match_score_val = round(min(99.0, max(12.0, raw_match * 100.0)), 0)
                reason = "Matches your overall engineering curriculum profile"
                urgency_val = 0.0
                mastery_val = None
                gap_status = "Curriculum"
                sort_key = (-match_score_val, 0.0, r["duration_mins"])

            ranked.append(
                {
                    "id": r["id"],
                    "subject_id": r["subject_id"],
                    "subject_code": r["subject_code"],
                    "subject_short": r["subject_short"],
                    "subject_name": r["subject_name"],
                    "topic_id": r["topic_id"],
                    "topic_name": r["topic_name"],
                    "title": r["title"],
                    "provider": r["provider"],
                    "resource_type": r["resource_type"],
                    "difficulty": r["difficulty"],
                    "duration_mins": r["duration_mins"],
                    "url": r["url"],
                    "summary": r["summary"],
                    "tags": r["tags"],
                    "match_score": match_score_val,
                    "tfidf_similarity": round(tfidf_score, 3),
                    "urgency_score": urgency_val,
                    "topic_mastery": mastery_val,
                    "gap_status": gap_status,
                    "reason": reason,
                    "progress_status": progress_map.get(r["id"]),
                    "_sort": sort_key,
                }
            )

        ranked.sort(key=lambda x: x["_sort"])
        for item in ranked:
            item.pop("_sort", None)

        # For custom private syllabi, synthesize targeted free study links matching student's exact topics
        with db_session() as conn:
            st_row = conn.execute(
                "SELECT syllabus_id, college_name, regulation FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
            custom_syllabus_id = st_row["syllabus_id"] if st_row else None
            custom_topics = []
            if custom_syllabus_id is not None:
                custom_topics = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT t.id AS topic_id, t.name AS topic_name, t.difficulty_level,
                               s.id AS subject_id, s.code AS subject_code,
                               s.short_name AS subject_short, s.name AS subject_name
                        FROM topics t JOIN subjects s ON t.subject_id = s.id
                        WHERE s.syllabus_id = ?
                        ORDER BY s.code, t.id
                        """,
                        (custom_syllabus_id,),
                    ).fetchall()
                ]
                saved_yt_rows = conn.execute(
                    """
                    SELECT r.id, r.topic_id, r.url, rp.status
                    FROM resources r
                    JOIN subjects s ON r.subject_id = s.id
                    LEFT JOIN resource_progress rp ON rp.resource_id = r.id AND rp.student_id = ?
                    WHERE s.syllabus_id = ? AND r.resource_type = 'Video'
                    """,
                    (student_id, custom_syllabus_id),
                ).fetchall()
                saved_yt_map = {int(sr["topic_id"]): dict(sr) for sr in saved_yt_rows}
                p_row = conn.execute("SELECT COALESCE(program, '') FROM students WHERE id = ?", (student_id,)).fetchone()
                prog_name = str(p_row[0]) if p_row else ""

        if custom_syllabus_id is not None and custom_topics:
            from .youtube_lectures import youtube_lecture_url
            gap_by_tid = {int(g["topic_id"]): g for g in topic_gaps}
            # Prioritize assessed weak topics first, then include EVERY remaining syllabus topic
            ordered_topics = []
            seen_tids = set()
            for g in topic_gaps:
                tid = int(g["topic_id"])
                ordered_topics.append(g)
                seen_tids.add(tid)
            for ct in custom_topics:
                tid = int(ct["topic_id"])
                if tid not in seen_tids:
                    ordered_topics.append(ct)
                    seen_tids.add(tid)

            dynamic_cards = []
            for g in ordered_topics:
                tid = int(g["topic_id"])
                is_assessed = tid in gap_by_tid and has_gaps and g.get("mastery_score") is not None
                saved_yt = saved_yt_map.get(tid)
                yt_url = (saved_yt or {}).get("url") or youtube_lecture_url(g["topic_name"], g["subject_name"], prog_name)
                diff = g.get("recommended_difficulty") or (
                    "Foundational" if int(g.get("difficulty_level", 1) or 1) == 1
                    else ("Intermediate" if int(g.get("difficulty_level", 1) or 1) == 2 else "Advanced")
                )
                reason = (
                    f"Targets {g['topic_name']} ({g['mastery_score']}% mastery, {g['status']})"
                    if is_assessed
                    else f"From your syllabus ({g['subject_code']})"
                )
                dynamic_cards.append(
                    {
                        "id": int(saved_yt["id"]) if saved_yt else -(tid * 10 + 1),
                        "subject_id": g["subject_id"],
                        "subject_code": g["subject_code"],
                        "subject_short": g["subject_short"],
                        "subject_name": g["subject_name"],
                        "topic_id": tid,
                        "topic_name": g["topic_name"],
                        "title": f"{g['topic_name']} — YouTube Lecture",
                        "provider": "YouTube",
                        "resource_type": "Video",
                        "difficulty": diff,
                        "duration_mins": 30,
                        "url": yt_url,
                        "summary": f"Watch curated YouTube lectures covering {g['topic_name']} in {g['subject_name']}.",
                        "tags": f"{g['subject_short']}, YouTube, {g['topic_name']}",
                        "match_score": round(min(98.0, g.get("urgency_score", 0.0)), 0) if is_assessed else None,
                        "tfidf_similarity": 1.0,
                        "urgency_score": g.get("urgency_score", 0.0),
                        "topic_mastery": g.get("mastery_score"),
                        "gap_status": g.get("status", "Your Syllabus"),
                        "reason": reason,
                        "progress_status": (saved_yt or {}).get("status"),
                        "is_external_search": not bool(saved_yt),
                    }
                )
            combined = dynamic_cards
            return combined[:limit] if limit > 0 else combined

        return ranked[:limit] if limit > 0 else ranked

    @staticmethod
    def _compose_diagnostic_summary(
        student: Dict[str, Any],
        assessment_count: int,
        overall_avg: Optional[float],
        overall_slope: Optional[float],
        predicted_next: Optional[float],
        risk_tier: str,
        cluster_label: str,
        weak_topics: List[Dict[str, Any]],
        weak_subjects: List[Dict[str, Any]],
    ) -> str:
        first_name = student["name"].split()[0]
        if assessment_count == 0 or overall_avg is None:
            return (
                f"Welcome, {first_name}! You haven't logged any assessments yet. "
                "Take the 6-question diagnostic quiz or record your first quiz score to unlock your personalized topic mastery map, forecast, and recovery plan."
            )

        if assessment_count == 1 or overall_slope is None:
            lead = (
                f"{first_name}, you've logged {assessment_count} assessment so far averaging {overall_avg}% "
                f"(initial estimate: ~{predicted_next}% on your next quiz). Complete a few more topics for sharper trend predictions."
            )
        else:
            trend_phrase = (
                "improving steadily"
                if overall_slope > 0.45
                else ("slipping across recent quizzes" if overall_slope < -0.45 else "holding steady")
            )
            lead = (
                f"{first_name} averages {overall_avg}% and is {trend_phrase}, "
                f"with the Random Forest model forecasting ~{predicted_next}% on the next assessment ({risk_tier})."
            )

        if weak_topics:
            topic_names = ", ".join(f"{t['topic_name']} ({t['subject_short']}: {t['mastery_score']}%)" for t in weak_topics)
            gap_line = f" Highest-priority learning gaps: {topic_names}."
        else:
            gap_line = " No topic gaps detected below 74% across your assessed topics so far — great momentum!"

        if weak_subjects:
            focus_line = f" Focusing your next study session on {weak_subjects[0]['name']} yields the fastest projected score gain."
        else:
            focus_line = ""
        return lead + gap_line + focus_line

    def get_cohort_overview(self) -> Dict[str, Any]:
        """Compute cohort-wide analytics, heatmap matrix, clusters, and early-warning alerts."""
        bundle = self.ensure_trained()
        students, subjects, quizzes, _resources = self._fetch_all_data()

        by_student: Dict[int, List[Dict]] = {s["id"]: [] for s in students}
        by_subject: Dict[int, List[Dict]] = {s["id"]: [] for s in subjects}
        for q in quizzes:
            by_student.setdefault(q["student_id"], []).append(q)
            by_subject.setdefault(q["subject_id"], []).append(q)

        student_rows = []
        risk_counts = {c: 0 for c in RISK_CLASSES}
        cluster_counts: Dict[str, Dict[str, Any]] = {}
        heatmap = []

        for s in students:
            qs = by_student.get(s["id"], [])
            scores = [q["percentage"] for q in qs]
            avg_s = round(float(np.mean(scores)), 1) if scores else 0.0
            slope = round(_compute_slope(scores[-15:]), 2) if len(scores) > 1 else 0.0
            std_s = round(float(np.std(scores)), 1) if len(scores) > 1 else 0.0
            pred = self.predict_profile(
                scores[-18:],
                [q["attendance_at_quiz"] for q in qs[-18:]],
                [q["time_spent_mins"] for q in qs[-18:]],
                [q["difficulty_level"] for q in qs[-18:]],
            )
            cluster = self.assign_cluster(avg_s, slope, float(s["attendance_pct"]), std_s)
            risk_counts[pred["risk_tier"]] += 1

            c_entry = cluster_counts.setdefault(
                cluster["label"],
                {"id": cluster["id"], "label": cluster["label"], "color": cluster["color"], "description": cluster["description"], "count": 0, "students": []},
            )
            c_entry["count"] += 1
            c_entry["students"].append({"id": s["id"], "name": s["name"], "avg_score": avg_s, "attendance_pct": s["attendance_pct"]})

            # Per-subject avg for heatmap + weakest subject
            subj_avgs = {}
            weakest_subj = None
            weakest_val = 101.0
            for subj in subjects:
                s_qs = [q["percentage"] for q in qs if q["subject_id"] == subj["id"]]
                val = round(float(np.mean(s_qs)), 1) if s_qs else None
                subj_avgs[subj["short_name"]] = val
                if val is not None and val < weakest_val:
                    weakest_val = val
                    weakest_subj = subj["short_name"]

            # Find weakest topic quickly
            topic_scores: Dict[Tuple[str, str], List[float]] = {}
            for q in qs:
                topic_scores.setdefault((q["topic_name"], q["subject_short"]), []).append(q["percentage"])
            weakest_topic = None
            if topic_scores:
                wt_key, wt_vals = min(topic_scores.items(), key=lambda kv: _weighted_recent_avg(kv[1]))
                weakest_topic = {
                    "topic_name": wt_key[0],
                    "subject_short": wt_key[1],
                    "mastery": round(_weighted_recent_avg(wt_vals), 1),
                }

            student_rows.append(
                {
                    "id": s["id"],
                    "roll_no": s["roll_no"],
                    "name": s["name"],
                    "department": s["department"],
                    "semester": s["semester"],
                    "attendance_pct": s["attendance_pct"],
                    "target_score": s["target_score"],
                    "avg_score": avg_s,
                    "predicted_next_score": pred["predicted_next_score"],
                    "trend_slope": slope,
                    "risk_tier": pred["risk_tier"],
                    "cluster": cluster,
                    "assessments_count": len(qs),
                    "weakest_subject": weakest_subj,
                    "weakest_topic": weakest_topic,
                    "subject_scores": subj_avgs,
                }
            )
            heatmap.append(
                {
                    "student_id": s["id"],
                    "name": s["name"],
                    "roll_no": s["roll_no"],
                    "risk_tier": pred["risk_tier"],
                    "scores": subj_avgs,
                }
            )

        # Sort students so At Risk students appear first in early warning alerts
        priority_map = {"At Risk": 0, "Needs Focus": 1, "On Track": 2}
        student_rows.sort(key=lambda r: (priority_map.get(r["risk_tier"], 3), r["avg_score"]))

        # Subject-level cohort stats
        subject_stats = []
        for subj in subjects:
            qs = by_subject.get(subj["id"], [])
            scores = [q["percentage"] for q in qs]
            at_risk_in_subj = sum(1 for r in student_rows if (r["subject_scores"].get(subj["short_name"]) or 100) < 56.0)
            subject_stats.append(
                {
                    "id": subj["id"],
                    "code": subj["code"],
                    "short_name": subj["short_name"],
                    "name": subj["name"],
                    "avg_score": round(float(np.mean(scores)), 1) if scores else 0.0,
                    "min_score": round(min(scores), 1) if scores else 0.0,
                    "max_score": round(max(scores), 1) if scores else 0.0,
                    "quiz_count": len(qs),
                    "struggling_students": at_risk_in_subj,
                }
            )
        subject_stats.sort(key=lambda x: x["avg_score"])

        cohort_avg = round(float(np.mean([q["percentage"] for q in quizzes])), 1) if quizzes else 0.0
        cohort_att = round(float(np.mean([s["attendance_pct"] for s in students])), 1) if students else 0.0

        return {
            "kpis": {
                "total_students": len(students),
                "total_subjects": len(subjects),
                "total_assessments": len(quizzes),
                "cohort_avg_score": cohort_avg,
                "cohort_avg_attendance": cohort_att,
                "at_risk_count": risk_counts["At Risk"],
                "needs_focus_count": risk_counts["Needs Focus"],
                "on_track_count": risk_counts["On Track"],
            },
            "risk_distribution": [
                {"label": "At Risk", "count": risk_counts["At Risk"], "color": "#C04A3A"},
                {"label": "Needs Focus", "count": risk_counts["Needs Focus"], "color": "#B7791F"},
                {"label": "On Track", "count": risk_counts["On Track"], "color": "#2E7D5B"},
            ],
            "subjects": subject_stats,
            "students": student_rows,
            "heatmap": heatmap,
            "heatmap_columns": [s["short_name"] for s in subjects],
            "clusters": list(cluster_counts.values()),
            "model_summary": {
                "accuracy": bundle.metrics["classifier_accuracy"],
                "mae": bundle.metrics["regressor_mae"],
                "training_samples": bundle.metrics["training_samples"],
                "trained_at": bundle.trained_at,
            },
        }


ml_engine = LearnPulseML()
