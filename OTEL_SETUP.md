# OpenTelemetry Auto-Instrumentation Setup

## Approach: No-Code Auto-Instrumentation

Using OpenTelemetry's auto-instrumentation instead of manual code integration to avoid dependency conflicts.

## Setup Steps

### 1. Install OpenTelemetry (Outside Docker)

```bash
pip install opentelemetry-distro opentelemetry-exporter-otlp
opentelemetry-bootstrap -a install
```

### 2. Configure Environment Variables

**Local (.env):**
```bash
OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
OTEL_SERVICE_NAME=contexq-api
```

**Docker (docker/.env):**
```bash
OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
OTEL_SERVICE_NAME=contexq-api
```

**SigNoz Cloud:**
```bash
OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=https://ingest.<region>.signoz.cloud:443
OTEL_EXPORTER_OTLP_HEADERS=signoz-ingestion-key=<your-key>
OTEL_SERVICE_NAME=contexq-api
```

### 3. Run with Auto-Instrumentation

**Local:**
```bash
opentelemetry-instrument uvicorn src.api.app:app --host 0.0.0.0 --port 8000
```

**Docker:** Update Dockerfile CMD:
```dockerfile
CMD ["opentelemetry-instrument", "uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
```

## Benefits

- ✅ No code changes required
- ✅ No dependency conflicts
- ✅ Automatic trace correlation
- ✅ Captures all logs, traces, metrics
- ✅ Works with FastAPI, Flask, Django automatically

## Disable Telemetry

Simply run without `opentelemetry-instrument`:
```bash
uvicorn src.api.app:app --host 0.0.0.0 --port 8000
```

## Current Status

- otel module is now a no-op stub
- @trace_function decorators do nothing
- To enable: install packages and use `opentelemetry-instrument` wrapper
