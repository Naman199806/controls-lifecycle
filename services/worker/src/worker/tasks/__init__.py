"""Worker task modules added per brief (108: bulletins, 114: partner_sync). Each module registers its Celery tasks on
import; add it to the worker app's `include` list to run it under Celery."""
