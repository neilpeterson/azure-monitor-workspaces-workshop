import logging
import os

logger = logging.getLogger(__name__)


def configure_telemetry() -> None:
    """Configure logging and, when a connection string is set, export OpenTelemetry data to Application Insights.

    Call this before importing FastAPI so the Azure Monitor distro can instrument it.
    """
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

    if not os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        logger.info("APPLICATIONINSIGHTS_CONNECTION_STRING is not set; telemetry export is disabled")
        return

    from azure.monitor.opentelemetry import configure_azure_monitor
    from azure.identity import DefaultAzureCredential, WorkloadIdentityCredential

    credential = WorkloadIdentityCredential() if os.getenv("AZURE_FEDERATED_TOKEN_FILE") else DefaultAzureCredential()
    configure_azure_monitor(credential=credential, sampling_ratio=1.0, storage_directory="/tmp/azure-monitor")


def telemetry_enabled() -> bool:
    return bool(os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"))
