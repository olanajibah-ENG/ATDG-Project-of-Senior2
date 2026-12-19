from celery import shared_task
from django.conf import settings

from core_ai.services.affected_tests.publication import PublicationError
from core_ai.services.affected_tests.runner import run_fixture, run_general
from core_ai.services.affected_tests.generation_adapter import GenerationPending


@shared_task(bind=True, name="core_ai.f4.fixture_stage", max_retries=40, default_retry_delay=30)
def fixture_stage(self, handoff):
    fixture = handoff["project_id"] == settings.F4_FIXTURE_PROJECT_ID and settings.F4_FIXTURE_RECORD_ID
    if not fixture and not settings.F4_GENERAL_EXECUTION_ENABLED:
        return "fixture_unavailable"
    try:
        return run_fixture(handoff) if fixture else run_general(handoff)
    except GenerationPending:
        raise self.retry()
    except PublicationError as exc:
        if exc.code in ("stale_branch_sequence", "stale_attempt", "invalid_transition", "stale_claim_generation"):
            return exc.code
        raise self.retry(exc=exc)


@shared_task(name="core_ai.f4.sweep_staging", queue="test_sandbox")
def sweep_staging_payloads():
    from core_ai.services.affected_tests.publication import sweep_staging
    return sweep_staging()


from celery.signals import worker_ready


@worker_ready.connect
def schedule_f4_staging_cleanup(sender, **kwargs):
    if any(queue.name == "test_sandbox" for queue in sender.task_consumer.queues):
        sender.timer.call_repeatedly(3600, sweep_staging_payloads.apply_async, kwargs={"expires": 3600})
