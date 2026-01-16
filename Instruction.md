# Agentic Data Intelligence & Observability Platform

## Objective
Design and implement an automated data ecosystem that ingests, resolves, and enriches corporate data. You will replace traditional heuristic-based matching with an Agentic Entity Resolution workflow and utilize Ray for distributed processing and machine learning. The final output must be stored in an Apache Iceberg table(s) with an OpenTelemetry observability stack.


## 1. Data Ingestion (CSV Sources)
The pipeline must ingest two distinct corporate datasets provided in CSV format. These files contain overlapping entities with inconsistent naming conventions:
	(a) Source 1: (Supply Chain - supply_chain.csv): corporate_name_s1, physical_address, activity_regions, top_suppliers.
	(b) Source 2: (Financials - financial_data.csv): corporate_name_s2, main_customers, annual_revenue, net_profit.

You can add fields that you think would be relevant for any specific use case that you have in mind.​
​
Constraint: The sample CSV files used for your solution should include at least five "tricky" cases (e.g., “International Business Machines” vs. “IBM Corp”) to test the agent's reasoning.

## 2. Agentic Entity Resolution & Enrichment
You implement a data pipeline that reads from data sources, perform entity resolution and store the result into Apache Iceberg table(s). To overcome traditional fuzzy matching limitation in data harmonization, you implement an LLM-based Agent or equivalent to handle the "Brain" of this process:
	(a) Reasoning-based Matching: Use an Agent (via LangChain) to compare records from Source 1 and Source 2. The agent should be able to reason that "Alphabet Inc." in Source 2 is the same as "Google" in Source 1 based on address and context.​
	(b) External Market Intelligence: As part of the pipeline, the agent should search/simulate a lookup for "Adverse Media News" or "Market Sentiment" for the resolved entities.​
	(c) Transactional Merge: Perform a MERGE INTO an Apache Iceberg table with new information. The table should act as the "Source of Truth," maintaining a history of agent-derived insights.​ New information include:
		1.​ New corporate financial data or updates suppliers lists
		2. New corporations discovered in updated / additional CSVs.
		3. Add a column for agent_confidence_score and resolution_reasoning.
	(d) Iceberg Metastore: To host your Iceberg table, you can set up a catalog using a lightweight metastore of your choice (e.g., AWS Glue Catalog, local REST Catalog etc…).

## 3. Distributed AI & ML with Ray
Leverage the Ray Framework for both orchestration and model training to handle the heterogeneous nature of LLM calls and compute:
1. Ray Data: Load the enriched records from the Iceberg table.
2. Ray Train: Train a model to predict a business outcome (e.g., "Supplier Risk Rating" or "Growth Potential").
3. Scalability: Demonstrate how Ray handles the high-concurrency requirements of making multiple LLM API calls during the enrichment phase.
4. Model Management: Register the final model and its training metadata (including the version of the LLM used for enrichment) into MLflow.

## 4. Observability-as-Code & SRE
The system should provide the following visibility:
(a) OpenTelemetry Instrumentation: Instrument both the Ray workers and the Agentic reasoning steps. We want to see races that show the "thought process" of the agent during entity resolution.
(b)​ Self-Healing Logic: Implement a data contract check. If the incoming data schema drifts or the LLM confidence score is too low, trigger an autonomous "Alert Agent" to summarize the issue in the logs.

## 5. CI/CD & Deployment
(a)​ Automated Testing: Use pytest to validate the Agent’s matching logic using a small "golden
dataset."
(b) Infrastructure as Code (IaC): Provide a Terraform template to deploy the required environment
(S3 buckets, Iceberg Catalog, and a Ray Cluster).
(c) Containerization: All components must be Dockerized and ready for a Kubernetes environment.

## Expected Deliverables
1. Git Repository: Containing the Ray-based ETL/ML code and Agent logic.
2. Sample Data: The Source 1 and Source 2 files (include the 5 "tricky" naming inconsistencies).
3. README.md: Architecture diagram of the Agentic flow.
4. Instructions on how to view the OpenTelemetry Traces.
5. Documentation on the "Reasoning Prompt" used for the Entity Resolution Agent.

# Kubernetes Requirnments 
| Requirement               | Where it happens        |
| ------------------------- | ----------------------- |
| CSV ingestion             | Ray Jobs                |
| Agentic Entity Resolution | Ray Tasks + LangChain   |
| Iceberg MERGE             | Ray → Iceberg REST      |
| Adverse media             | Tavily tool             |
| Distributed LLM calls     | Ray workers             |
| ML training               | Ray Train               |
| Model registry            | MLflow (add later)      |
| Observability             | OpenTelemetry + Jaeger  |
| Self-healing              | Alert Agent as Ray task |
| Kubernetes ready          | ✅                       |