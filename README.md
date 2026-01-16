# <div align="center">🚀 ContexQ — Agentic Data Intelligence Platform (POC)</div>

<div align="center">
  
![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-009688?logo=fastapi)
![Docker](https://img.shields.io/badge/Docker-Container-blue?logo=docker)
![LangChain](https://img.shields.io/badge/LangChain-AI-green?logo=langchain)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic)
![Ray](https://img.shields.io/badge/Ray-Distributed-0288D1?logo=ray)
![Kubernetes](https://img.shields.io/badge/Kubernetes-Orchestration-326CE5?logo=kubernetes)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Observability-3A6FF0?logo=opentelemetry)
![SigNoz](https://img.shields.io/badge/SigNoz-Monitoring-0A1AFF?logo=signoz)

</div>

> **ContexQ-AI Intelligence — Proof of Concept (POC)**  
> An experimental, agentic data platform that combines LLM reasoning, distributed processing, and modern data infrastructure to create a reliable, observable, and scalable “source of truth” for enterprise data.

<img width="1906" height="868" alt="Mission Control UI" src="https://github.com/user-attachments/assets/ddf7829e-a97c-42d3-ad14-cabdba49201d" />

## 🔗 Quick Links

- **Mission Control UI:** http://localhost:8080  
- **Milvus Console (Attu):** http://localhost:8000  
- **MinIO Console:** http://localhost:9001  


## 🚀 Quick Start

### Option 1 — Docker Compose (Recommended)

```powershell
cd contexq-ai
.\docker\deploy.ps1 -Action up -Build
````

### Option 2 — Kubernetes

```bash
kubectl apply -f k8s/all-services.yaml
```

## 🎯 Objective

Build an automated, agent-driven data ecosystem that:

* Ingests messy CSV data
* Performs LLM-based entity resolution
* Enriches records with external intelligence
* Persists a **versioned canonical dataset in Apache Iceberg**
* Enables reliable analytics and ML downstream

## 🧠 Business Problem

Enterprises struggle with:

* Inconsistent company names
* Duplicate entities
* Partial or missing records
* Broken joins across datasets

Traditional fuzzy matching is brittle and fails in ambiguous, context-dependent scenarios — leading to poor data quality and unreliable analytics.

## 💡 Solution Statement

ContexQ introduces an **Agentic Data Pipeline** where an LLM:

* Reasons over records (names, addresses, suppliers, context)
* Resolves entities intelligently
* Enriches data via external intelligence (Tavily + lookups)
* Stores reconciled results in **Apache Iceberg using MERGE INTO**

Ray provides distributed orchestration, while OpenTelemetry gives full observability into agent reasoning.


## ✨ Features

* 🤖 **Agentic Entity Resolution** with confidence scores
* 🌐 **Market Intelligence Enrichment**
* 🧊 **Apache Iceberg as Source of Truth**
* ⚡ **Distributed Processing with Ray**
* 📦 **MLflow Model Registry**
* 🔍 **Full OpenTelemetry Tracing**
* 🚨 **Self-Healing Alert Agent** for schema drift and low confidence records


## 🔭 OpenTelemetry Setup


<img width="1912" height="857" alt="image" src="https://github.com/user-attachments/assets/2b018473-ab42-4201-9978-2b00943e9b91" />

Run SigNoz locally/sidecar for tracing:

```bash
git clone https://github.com/SigNoz/signoz.git
cd signoz/deploy/docker
docker-compose up -d
```

Access OTEL UI: **[http://localhost:8080](http://localhost:8080)**

Tracing is integrated across:

* Agent reasoning steps
* Ray worker lifecycle
* Iceberg MERGE operations

## 🚀 Future Enhancements

* End-to-end integration tests
* Human-in-the-loop review UI
* Cloud-native Iceberg catalog
* Production-grade secrets management
* Authentication + RBAC for Mission Control

## 🏗️ Architecture

<img width="8192" height="4063" alt="architecture" src="https://github.com/user-attachments/assets/1fd6e863-6732-423d-a8c0-bd267eff7174" />


## 📁 Project Structure

```
contexq/
├── docker/                 # Docker Compose stack
│   ├── deploy.ps1          
│   └── docker-compose.yml  
├── k8s/                    # Kubernetes manifests
├── src/                    # Python source code
│   ├── api/                # FastAPI & Worker
│   │   ├── app.py          
│   │   └── worker.py       
│   ├── agents/             # LLM agents
│   ├── ingestion/          # Data pipeline
│   └── storage/            # Postgres, Milvus, Iceberg
├── data/                   # Sample datasets
└── Dockerfile.unified      
```

## 🔧 Configuration (.env)

```env
ENVIRONMENT=dev  # dev=Ollama, prod=Groq

GROQ_API_KEY=your_key_here
TAVILY_API_KEY=your_key_here

MILVUS_HOST=localhost
MILVUS_PORT=31953
OLLAMA_BASE_URL=http://localhost:31143
ICEBERG_REST_URI=http://localhost:30818
```

---

## 📚 Documentation & References

* [Instruction.md](Instruction.md)
* [Kubernetes Deployment Guide](k8s/README.md)
* [Phase 1 README](PHASE1_README.md)
* [Implementation Plan](implementation_plan.md)

## 🧹 Cleanup

```bash
kubectl delete namespace contexq
docker-compose down -v
```

## 📬 Contact
<div align="center">

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Yogesh%20Jha-blue?logo=linkedin)](https://www.linkedin.com/in/yogeshjha06/)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20Me-yellow?logo=buymeacoffee)](https://buymeacoffee.com/yogeshjha06)
📧 **Email:** `yogeshjha0707@gmail.com`

</div>

