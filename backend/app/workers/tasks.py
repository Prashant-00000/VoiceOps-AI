"""Celery task definitions for asynchronous background jobs.

Covers all 4 required background workloads:
1. Batch conversation simulations / experiments (`run_experiment_task`)
2. Single conversation hybrid evaluation (`evaluate_conversation_task`)
3. Individual failed scenario retry (`retry_experiment_run_task`)
4. Report generation (`generate_report_task`)
"""

from __future__ import annotations

import logging

from app.db.session import SessionLocal
from app.evaluation.evaluator import EvaluationEngine
from app.workers.celery_app import celery_app
from app.workers.job_runner import (
    create_placeholder_report_job,
    execute_single_run,
    refresh_experiment_counters,
    run_experiment_batch,
)

logger = logging.getLogger("voiceops.celery")


@celery_app.task(
    bind=True,
    name="voiceops.run_experiment",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
)
def run_experiment_task(self, experiment_id: str) -> dict:
    db = SessionLocal()
    try:
        exp = run_experiment_batch(db, experiment_id, dispatch_mode="celery")
        return {
            "experiment_id": exp.id,
            "status": exp.status,
            "completed": exp.completed_scenarios,
            "failed": exp.failed_scenarios,
            "total": exp.total_scenarios,
            "task_id": self.request.id,
        }
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="voiceops.evaluate_conversation",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def evaluate_conversation_task(self, conversation_id: str, mock_mode: bool | None = None) -> dict:
    db = SessionLocal()
    try:
        ev, _ = EvaluationEngine().evaluate_conversation(db, conversation_id, mock_mode=mock_mode)
        return {
            "conversation_id": conversation_id,
            "evaluation_id": ev.id,
            "overall_passed": ev.overall_passed,
            "average_score": ev.average_score,
            "task_id": self.request.id,
        }
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="voiceops.retry_experiment_run",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=2,
)
def retry_experiment_run_task(self, experiment_id: str, run_id: int) -> dict:
    db = SessionLocal()
    try:
        run = execute_single_run(db, run_id)
        exp = refresh_experiment_counters(db, experiment_id)
        return {
            "experiment_id": experiment_id,
            "run_id": run_id,
            "run_status": run.status if run else "missing",
            "experiment_status": exp.status,
            "task_id": self.request.id,
        }
    finally:
        db.close()


@celery_app.task(bind=True, name="voiceops.generate_report")
def generate_report_task(self, experiment_id: str, title: str | None = None) -> dict:
    db = SessionLocal()
    try:
        report = create_placeholder_report_job(db, experiment_id, title=title)
        return {
            "report_id": report.id,
            "experiment_id": experiment_id,
            "task_id": self.request.id,
        }
    finally:
        db.close()
