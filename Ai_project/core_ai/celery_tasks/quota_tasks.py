from celery import shared_task
from celery.signals import worker_ready

from core_ai.ai_engine.counters import QuotaCounters
from core_ai.ai_engine.quota_alert_delivery import QuotaAlertDelivery


_RECOVERY_INTERVAL_SECONDS = 30


@shared_task(name="core_ai.quota.sweep_expired", ignore_result=True)
def sweep_expired_quota_reservations():
    return QuotaCounters().sweep_expired()


@shared_task(name="core_ai.quota.deliver_alerts", ignore_result=True)
def deliver_quota_alerts():
    return QuotaAlertDelivery().run()


@worker_ready.connect
def schedule_quota_recovery(sender, **kwargs):
    default_queue = sender.app.conf.task_default_queue
    if not any(queue.name == default_queue for queue in sender.task_consumer.queues):
        return
    for task in (sweep_expired_quota_reservations, deliver_quota_alerts):
        sender.timer.call_repeatedly(
            _RECOVERY_INTERVAL_SECONDS,
            task.apply_async,
            kwargs={"queue": default_queue, "expires": _RECOVERY_INTERVAL_SECONDS},
        )
