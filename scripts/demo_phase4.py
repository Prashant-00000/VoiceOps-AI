"""Phase 4 demonstration: 24-borrower mock batch experiment, mid-batch interruption,
stale-worker recovery, and idempotent resume without duplicate conversations.

Explicitly reports whether live Redis/Celery distributed workers are available;
never disguises local_sync execution as distributed Celery execution.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'voiceops_dev.db'}")

from app.config import get_settings  # noqa: E402
from app.db.models import Conversation, ExperimentRun  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.workers.celery_app import inspect_worker_health  # noqa: E402
from app.workers.job_runner import (  # noqa: E402
    create_experiment,
    prepare_resume,
    run_experiment_batch,
)


def main() -> None:
    settings = get_settings()
    health = inspect_worker_health(timeout=1.0)
    print("=== VoiceOps AI Phase 4 Batch & Recovery Demo ===")
    print(f"Distributed Celery Ready: {health['distributed_ready']}")
    print(f"Redis Status: {health['redis']['status']} ({health['redis']['error'] or 'ok'})")
    print(f"Celery Workers: {health['workers']['status']} (count={health['workers']['count']})")
    print("NOTE: Demo uses explicit dispatch_mode='local_sync' (NOT distributed Celery)")
    print("      and MOCK_LLM=true (NOT real Groq LLM).\n")

    db = SessionLocal()
    try:
        exp = create_experiment(
            db,
            name="Phase 4 Demo — 24 Dev Borrowers (Mock Recovery Test)",
            prompt_version_id="v1",
            dataset_split="dev",
            sample_size=24,
            seed=42,
            mock_mode=True,
            run_evaluation=True,
            settings=settings,
        )
        print(f"Created Experiment: {exp.id} | total_scenarios={exp.total_scenarios}")

        # Pass 1: run 10 scenarios then simulate abrupt interruption
        exp = run_experiment_batch(
            db,
            exp.id,
            dispatch_mode="local_sync",
            max_scenarios_this_pass=10,
            settings=settings,
        )
        print(
            f"After Interruption: status={exp.status} | completed={exp.completed_scenarios} | "
            f"failed={exp.failed_scenarios}"
        )

        # Simulate a crashed worker leaving one scenario stuck in 'running'
        stuck_run = db.execute(
            select(ExperimentRun)
            .where(ExperimentRun.experiment_id == exp.id, ExperimentRun.status == "pending")
            .limit(1)
        ).scalar_one()
        stuck_run.status = "running"
        stuck_run.started_at = datetime.now(UTC) - timedelta(minutes=15)
        db.commit()
        print(
            f"Simulated crashed worker on run_id={stuck_run.id} (borrower={stuck_run.borrower_id})"
        )

        # Snapshot completed conversation IDs before resume
        pre_conv_ids = {
            r.conversation_id
            for r in db.execute(
                select(ExperimentRun).where(
                    ExperimentRun.experiment_id == exp.id,
                    ExperimentRun.status == "completed",
                )
            )
            .scalars()
            .all()
        }

        # Recover stale run & resume without rerunning completed scenarios
        prepare_resume(db, exp.id, stale_after_seconds=60)
        exp = run_experiment_batch(
            db,
            exp.id,
            dispatch_mode="local_sync",
            stale_after_seconds=60,
            settings=settings,
        )

        post_conv_ids = {
            r.conversation_id
            for r in db.execute(
                select(ExperimentRun).where(
                    ExperimentRun.experiment_id == exp.id,
                    ExperimentRun.status == "completed",
                )
            )
            .scalars()
            .all()
        }
        total_convs = db.execute(
            select(func.count(Conversation.id)).where(Conversation.experiment_id == exp.id)
        ).scalar_one()
        distinct_borrowers = db.execute(
            select(func.count(func.distinct(Conversation.borrower_id))).where(
                Conversation.experiment_id == exp.id
            )
        ).scalar_one()
        print(
            f"After Resume: status={exp.status} | completed={exp.completed_scenarios}/"
            f"{exp.total_scenarios} | failed={exp.failed_scenarios} | retries={exp.retry_count}"
        )
        print(
            f"Duplicate Check: total_convs={total_convs} | distinct_borrowers={distinct_borrowers} "
            f"| pre_completed_preserved={pre_conv_ids.issubset(post_conv_ids)}"
        )
        print(
            f"Usage Tracked: requests={exp.config_json.get('requests_used')} | "
            f"tokens={exp.config_json.get('tokens_used')}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
