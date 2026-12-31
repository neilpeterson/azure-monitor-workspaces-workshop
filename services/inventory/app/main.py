from shared.telemetry import configure_telemetry

# Telemetry must be configured before FastAPI is imported so the Azure Monitor distro can instrument it.
configure_telemetry()

from app.api import create_app  # noqa: E402

app = create_app()
