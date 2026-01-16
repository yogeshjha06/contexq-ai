

# Contexq - Agentic Data Intelligence Platform

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-009688?logo=fastapi)
![Docker](https://img.shields.io/badge/Docker-Container-blue?logo=docker)
![LangChain](https://img.shields.io/badge/LangChain-AI-green?logo=langchain)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic)
![AI](https://img.shields.io/badge/AI-Agent-orange)
![Agent](https://img.shields.io/badge/Agentic-AI-purple)
![Ray](https://img.shields.io/badge/Ray-Distributed-0288D1?logo=ray)
![Kubernetes](https://img.shields.io/badge/Kubernetes-Orchestration-326CE5?logo=kubernetes)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Observability-3A6FF0?logo=opentelemetry)
![SigNoz](https://img.shields.io/badge/SigNoz-Monitoring-0A1AFF?logo=signoz)


> ContexQ-AI Intelligence — (POC)
>
> This repository contains an experimental Agentic Data Intelligence platform. It's a POC intended for evaluation and development.

## Contents

- [Quick Links](#quick-links)
- [Quick Start](#-quick-start)
- [Objective](#objective)
- [Business Problem](#business-problem)
- [Solution Statement](#solution-statement)
- [Features](#features)
- [Setup (Local)](#setup-local)
- [OpenTelemetry (OTEL) Setup](#opentelemetry-otel-setup)
- [Future Enhancements](#future-enhancements)
- [Sponsor & Contact](#sponsor--contact)
- [Architecture](#-architecture)
- [Project Structure](#-project-structure)
- [Configuration](#-configuration)
- [Troubleshooting](#-troubleshooting)
- [Documentation & References](#documentation--references)
- [Cleanup](#-cleanup)

## Quick Links

- Run deploy script: [docker/deploy.ps1](docker/deploy.ps1)
- Agent instructions: [Instruction.md](Instruction.md)
- Kubernetes guides: [k8s/README.md](k8s/README.md)

## 🚀 Quick Start

### Option 1: Docker Compose (Recommended)

```powershell
# Deploy the full stack (local POC)
cd docker
./deploy.ps1 up -Build
```

### Option 2: Kubernetes

```bash
# Manual deployment
kubectl apply -f k8s/all-services.yaml
```

**Access:**
- **Mission Control UI**: http://localhost:8080
- **Milvus Console (Attu)**: http://localhost:8000
- **MinIO Console**: http://localhost:9001

## Objective

Design and implement an automated, agent-driven data ecosystem that ingests CSV sources, performs agentic entity resolution and enrichment, and persists a versioned canonical dataset into Apache Iceberg for downstream analytics and ML.

## Business Problem

Organizations must reconcile disparate corporate data (supply chain, financials) containing inconsistent naming and partial records. Traditional fuzzy matching fails on ambiguous or context-dependent cases, causing missed joins, duplicated entities, and poor analytics.

## Solution Statement

ContexQ uses an LLM-powered Agent to reason across records (addresses, suppliers, context) to resolve entities, enrich them with market intelligence, and persist reconciled results into Iceberg tables. Ray provides distributed orchestration for enrichment and model training, while OpenTelemetry instruments the agent "thought process" for observability.

## Features

- Agentic Entity Resolution with reasoning-based prompts and confidence scoring.
- Enrichment pipeline (market intelligence / adverse media lookups).
- Versioned MERGE INTO Apache Iceberg as the Source of Truth.
- Distributed orchestration and training using Ray (Ray Data + Ray Train).
- MLflow model registration and training metadata capture.
- OpenTelemetry traces for agent reasoning and Ray worker operations.
- Self-healing Alert Agent for data contract drift and low-confidence detection.

## Setup (Local)

1. Clone the repository and change directory to the project root:

```powershell
cd contexq-ai
```

2. Start the full stack (Docker Compose):

```powershell
.\docker\deploy.ps1 -Action up -Build
```

Notes:
- The above POC deployment will bring up core services (API, Milvus, MinIO, Ollama/Others) used by the platform.
- For Kubernetes-based deployments see [k8s/README.md](k8s/README.md).

## OpenTelemetry (OTEL) Setup

This repository uses OpenTelemetry for tracing the Agent reasoning and Ray tasks. A lightweight tracing backend (SigNoz) can be used locally:

```bash
# clone SigNoz
git clone https://github.com/SigNoz/signoz.git
cd signoz/deploy/docker
docker-compose up -d
# Access SigNoz UI at http://localhost:3301 (default)
```

Instrument Ray workers and agent steps using OpenTelemetry SDKs as implemented in the `src/` instrumentation helpers. See [Instruction.md](Instruction.md) for more details on tracing configuration.

## Future Enhancements

- Add automated integration tests for the full Ray + Agent pipeline.
- Improve agent prompt engineering and incorporate human-in-the-loop review UI.
- Add cloud-backed Iceberg Catalog and production-grade secret management.
- Add RBAC and authentication for Mission Control UI.

## Sponsor & Contact

Sponsored by ContexQ.

- LinkedIn: https://www.linkedin.com/in/yogeshjha06/
- Buy Me A Coffee: https://buymeacoffee.com/yogeshjha06?new=1
- Email: mailto:yogeshjha0707@gmail.com

## 🏗️ Architecture

```
CSV Files → Entity Resolution (LLM) → Enrichment (Tavily) → Vector DB (Milvus) → Iceberg Storage
```

## 📁 Project Structure

```
e:\contexq\
├── docker/                 # Main Deployment (Docker Compose)
│   ├── deploy.ps1          # Unified deployment script
│   └── docker-compose.yml  # Multi-service stack
├── k8s/                    # Kubernetes manifests
├── src/                    # Python source code
│   ├── api/                # FastAPI & Worker
│   │   ├── app.py          # Mission Control API
│   │   └── worker.py       # Waterfall Pipeline logic
│   ├── agents/             # LLM agents (Quinn, Enrichment)
│   ├── ingestion/          # Data context & versioning
│   └── storage/            # PostreSQL, Milvus, Iceberg
├── data/                   # Data Lake (Parquet & CSV)
└── Dockerfile.unified      # Production API image
```

## 🔧 Configuration

Edit `.env` file:

```env
ENVIRONMENT=dev  # dev=Ollama, prod=Groq

# API Keys
GROQ_API_KEY=your_key_here
TAVILY_API_KEY=your_key_here

# Service URLs (auto-configured by deploy script)
MILVUS_HOST=localhost
MILVUS_PORT=31953  # K8s NodePort
OLLAMA_BASE_URL=http://localhost:31143
ICEBERG_REST_URI=http://localhost:30818
```

## 🐛 Troubleshooting

### Milvus DNS Error
```bash
# Kubernetes
kubectl logs -f deployment/milvus -n contexq
kubectl rollout restart deployment/milvus -n contexq

# Docker Compose
docker-compose restart milvus etcd
```

### Ollama Model Not Downloaded
```bash
# Kubernetes
kubectl logs job/ollama-setup -n contexq
kubectl delete job ollama-setup -n contexq
kubectl apply -f k8s/all-services.yaml

# Docker Compose
docker logs contexq-ollama-setup
docker-compose restart ollama-setup
```

## 📚 Documentation & References

- [Instruction.md](Instruction.md)
- [Kubernetes Deployment Guide](k8s/README.md)
- [Phase 1 README](PHASE1_README.md)
- [Implementation Plan](implementation_plan.md)

## 🧹 Cleanup

```bash
# Kubernetes
kubectl delete namespace contexq

# Docker Compose
docker-compose down -v
```
