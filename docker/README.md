# ContexQ Docker Deployment

Simple Docker Compose deployment for local development with Docker Desktop.

## Quick Start

```powershell
# Start the entire stack
.\docker\deploy.ps1 -Action up -Build

# Or using docker compose directly
cd docker
docker compose up -d --build
```

## Services

All services defined in the Kubernetes deployment are available:

- **PostgreSQL** (port 5432) - Database
- **MinIO** (ports 9000, 9001) - Object storage
- **Milvus** (port 19530) - Vector database
- **Iceberg REST** (port 8181) - Data lakehouse catalog
- **ContexQ API** (port 8080) - Web UI and API

## Access URLs

- 🌐 **ContexQ API**: http://localhost:8080
- 📦 **MinIO Console**: http://localhost:9001 (admin/password123)
- 🗄️ **PostgreSQL**: localhost:5432 (iceberg/iceberg123)
- 🔍 **Milvus**: localhost:19530
- ❄️ **Iceberg REST**: http://localhost:8181

## Commands

```powershell
# Start stack
.\docker\deploy.ps1 -Action up -Build

# Stop stack
.\docker\deploy.ps1 -Action down

# View logs
.\docker\deploy.ps1 -Action logs

# View logs for specific service
.\docker\deploy.ps1 -Action logs -Service contexq-api

# Check status
.\docker\deploy.ps1 -Action status

# Restart services
.\docker\deploy.ps1 -Action restart

# Rebuild images
.\docker\deploy.ps1 -Action build

# Clean everything (removes volumes)
.\docker\deploy.ps1 -Action clean
```

## Environment Variables

The stack uses environment variables from your `.env` file in the root directory:

```env
GROQ_API_KEY=your_key_here
TAVILY_API_KEY=your_key_here
POSTGRES_USER=iceberg
POSTGRES_PASSWORD=iceberg123
POSTGRES_DB=iceberg_catalog
MINIO_ACCESS_KEY=admin
MINIO_SECRET_KEY=password123
```

## Features

✅ **Automatic initialization** - MinIO buckets and Iceberg schema created on first run
✅ **Health checks** - All services have proper health monitoring
✅ **Dependency management** - Services start in correct order
✅ **Volume persistence** - Data persists across restarts
✅ **Hot reload** - Mount local data directory for development

## Troubleshooting

### Services not starting

```powershell
# Check logs
.\docker\deploy.ps1 -Action logs

# Check specific service
docker compose logs postgres
docker compose logs minio
```

### Reset everything

```powershell
# Stop and remove everything
.\docker\deploy.ps1 -Action clean

# Start fresh
.\docker\deploy.ps1 -Action up -Build
```

### Port conflicts

If ports are already in use, modify `docker-compose.yml`:

```yaml
ports:
  - "8081:8080"  # Change 8080 to 8081
```

## Differences from Kubernetes

- **Simpler** - No need for kubectl, minikube, or cluster management
- **Faster startup** - Services start in seconds, not minutes
- **Easier debugging** - Direct access to logs and containers
- **Development focused** - Hot reload and volume mounts
- **Single machine** - All services run on localhost

## Production Deployment

For production, use the Kubernetes deployment in `/k8s` folder:

```powershell
.\k8s\deploy-fixed.ps1 -Action deploy -BuildImage
```
