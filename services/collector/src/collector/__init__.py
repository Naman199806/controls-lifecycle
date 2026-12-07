"""On-prem collector. Read-only toward plant systems; outbound HTTPS to the API only."""
from collector.config import Config, load_config
from collector.errors import CollectorConfigError, CollectorError, CollectorUploadError

__all__ = ["Config", "load_config", "CollectorError", "CollectorConfigError", "CollectorUploadError"]
__version__ = "0.1.0"
